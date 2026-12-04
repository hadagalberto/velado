"""Scan normalized text and project ranked matches into the original text."""

import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date
from itertools import pairwise

from ._checksums import CHECKSUMS
from ._formats import (
    GAP,
    boleto_shape,
    card_prefix,
    cnpj_candidates,
    formatted_candidates,
    has_explicit_country,
    phone_value,
)
from ._normalization import normalize
from ._types import Entity, Finding

_DIGIT_GROUP = re.compile(r"[0-9]+")
_WORD = re.compile(r"\w")
_GAP = re.compile(GAP)
_TIGHT_GAP = frozenset("./-")
_DATE = re.compile(r"([0-9]{2})/([0-9]{2})/([0-9]{4})")
_LABELS = {
    Entity.CPF: "cpf",
    Entity.CNPJ: "cnpj",
    Entity.CNH: r"cnh|carteira de habilita[cç][aã]o",
    Entity.PIS: "pis(?:/pasep)?|pasep|nis|nit",
    Entity.TITULO_ELEITOR: r"t[ií]tulo (?:de eleitor|eleitoral)",
    Entity.RENAVAM: "renavam",
    Entity.CNS: r"cns|cart[aã]o(?: do)? sus",
    Entity.CREDIT_CARD: r"pan|cart[aã]o de cr[eé]dito",
    Entity.CEP: "cep",
    Entity.PHONE: r"telefone|tel\.?|celular|whatsapp|fone",
    Entity.PLATE: "placa",
    Entity.BOLETO: r"boleto|conv[eê]nio|linha digit[aá]vel",
}
_LABEL = re.compile(
    r"(?<!\w)(?:"
    + "|".join(f"(?P<{entity.value}>{pattern})" for entity, pattern in _LABELS.items())
    + r")(?: ?[:=#-] ?| )$",
    re.IGNORECASE,
)
_MASKS = {
    Entity.CPF: re.compile(r"[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}"),
    Entity.CNPJ: re.compile(
        r"[0-9A-Za-z]{2}\.[0-9A-Za-z]{3}\.[0-9A-Za-z]{3}/[0-9A-Za-z]{4}-[0-9]{2}"
    ),
    Entity.CNH: re.compile(r"[0-9]{9}-[0-9]{2}"),
    Entity.PIS: re.compile(r"[0-9]{3}\.[0-9]{5}\.[0-9]{2}-[0-9]"),
    Entity.RENAVAM: re.compile(r"(?:[0-9]{10}|[0-9]{8})-[0-9]"),
    Entity.CEP: re.compile(r"[0-9]{5}-[0-9]{3}"),
    Entity.PHONE: re.compile(r"(?:55)?[0-9]{6,7}-[0-9]{4}"),
    Entity.BOLETO: re.compile(
        r"[0-9]{5}\.[0-9]{5}[0-9]{5}\.[0-9]{6}[0-9]{5}\.[0-9]{6}[0-9]{15}"
        r"|(?:[0-9]{11}-[0-9]){4}"
    ),
}
_NUMERIC_LENGTHS = {
    Entity.CPF: (11,),
    Entity.CNPJ: (14,),
    Entity.CNH: (11,),
    Entity.PIS: (11,),
    Entity.TITULO_ELEITOR: tuple(range(5, 13)),
    Entity.RENAVAM: (9, 11),
    Entity.CNS: (15,),
    Entity.CREDIT_CARD: tuple(range(12, 20)),
    Entity.CEP: (8,),
    Entity.PHONE: (10, 11, 12, 13),
    Entity.BOLETO: (47, 48),
}


@dataclass(frozen=True, slots=True)
class _Candidate:
    start: int
    end: int
    entity: Entity
    value: str
    evidence: int
    quality: int

    @property
    def rank(self) -> tuple[int, int, int]:
        return self.evidence, self.quality, len(self.value)


def _label_before(text: str, start: int) -> Entity | None:
    label = _LABEL.search(text, max(start - 40, 0), start)
    if label and label.lastgroup:
        return Entity(label.lastgroup)
    return None


def _numeric_windows(text: str, lengths: set[int]) -> Iterator[tuple[int, int, str, bool]]:
    """Walk whole digit groups, with at most 48 digits per search window."""
    limit = max(lengths)
    groups = list(_DIGIT_GROUP.finditer(text))
    joins = [
        _GAP.fullmatch(text, left.end(), right.start()) is not None
        for left, right in pairwise(groups)
    ]
    for index, first in enumerate(groups):
        start = first.start()
        if start and _WORD.match(text, start - 1):
            continue
        if (
            index
            and joins[index - 1]
            and text[start - 1] in _TIGHT_GAP
            and (groups[index - 1].end() == start - 1)
        ):
            continue
        digits = ""
        for last_index in range(index, min(index + limit, len(groups))):
            if last_index > index and not joins[last_index - 1]:
                break
            last = groups[last_index]
            if len(digits) + last.end() - last.start() > limit:
                break
            digits += last[0]
            end = last.end()
            if _WORD.match(text, end):
                break
            has_next = last_index < len(joins) and joins[last_index]
            if has_next and groups[last_index + 1].start() == end + 1 and (text[end] in _TIGHT_GAP):
                continue
            if len(digits) in lengths:
                whole_run = (index == 0 or not joins[index - 1]) and not has_next
                yield start, end, digits, whole_run


def _numeric_value(entity: Entity, digits: str, label: Entity | None, display: str) -> str | None:
    if entity is Entity.TITULO_ELEITOR:
        if len(digits) != 12 and label is not entity:
            return None
        digits = digits.zfill(12)
        if not 1 <= int(digits[8:10]) <= 28:
            return None
    elif entity is Entity.RENAVAM:
        digits = digits.zfill(11)
    elif entity is Entity.CNS and digits[0] not in "12789":
        return None
    elif entity is Entity.CEP:
        if digits == "00000000":
            return None
        calendar = _DATE.fullmatch(display.replace(" ", ""))
        if calendar and label is not entity:
            day, month, year = map(int, calendar.groups())
            try:
                date(year, month, day)
            except ValueError:
                pass
            else:
                return None
    elif entity is Entity.CREDIT_CARD and not card_prefix(digits):
        return None
    elif entity is Entity.BOLETO and not boleto_shape(digits):
        return None
    return phone_value(digits) if entity is Entity.PHONE else digits


def _evidence(entity: Entity, label: Entity | None, display: str, whole_run: bool) -> int:
    # Exact labels and conventional masks outrank bare or partially split values.
    if label is entity:
        return 5
    mask = _MASKS.get(entity)
    if mask and mask.fullmatch(display.replace(" ", "")):
        return 3
    if whole_run or (display.isascii() and display.isalnum()):
        return 2
    return 1


def _candidate(start: int, end: int, entity: Entity, value: str, evidence: int) -> _Candidate:
    checksum = CHECKSUMS.get(entity)
    if checksum is None:
        quality = 1
    else:
        # Repdigits can accidentally satisfy the modular equations.
        quality = 2 if len(set(value)) > 1 and checksum(value) else 0
    return _Candidate(start, end, entity, value, evidence, quality)


def _candidates(text: str, entities: frozenset[Entity]) -> Iterator[_Candidate]:
    for start, end, entity, value in formatted_candidates(text, entities):
        evidence = 4
        if entity is Entity.PLATE and text.count(" ", start, end) > 1:
            evidence = 5 if _label_before(text, start) is entity else 1
        yield _Candidate(start, end, entity, value, evidence, 1)

    if Entity.CNPJ in entities:
        for start, end, value in cnpj_candidates(text):
            evidence = _evidence(Entity.CNPJ, _label_before(text, start), text[start:end], False)
            yield _candidate(start, end, Entity.CNPJ, value, evidence)

    by_length: dict[int, list[Entity]] = {}
    for entity, lengths in _NUMERIC_LENGTHS.items():
        if entity in entities:
            for length in lengths:
                by_length.setdefault(length, []).append(entity)
    if not by_length:
        return

    for start, end, digits, whole_run in _numeric_windows(text, set(by_length)):
        label = _label_before(text, start)
        display = text[start:end]
        for entity in by_length[len(digits)]:
            if entity is Entity.PHONE and has_explicit_country(text, start):
                continue
            canonical = _numeric_value(entity, digits, label, display)
            if canonical is None:
                continue
            evidence = _evidence(entity, label, display, whole_run)
            yield _candidate(start, end, entity, canonical, evidence)


def _select(candidates: Iterable[_Candidate], length: int) -> list[_Candidate]:
    # Rank has a fixed number of possible values because candidate widths are bounded.
    by_rank: dict[tuple[int, int, int], list[_Candidate]] = defaultdict(list)
    for candidate in candidates:
        by_rank[candidate.rank].append(candidate)
    occupied = bytearray(length)
    accepted: dict[int, list[_Candidate]] = {}
    for rank in sorted(by_rank, reverse=True):
        for candidate in by_rank[rank]:
            left, right = candidate.start, candidate.end
            if left in accepted:
                previous = accepted[left][0]
                if previous.end == right and previous.rank == rank:
                    accepted[left].append(candidate)
            elif not any(occupied[left:right]):
                accepted[left] = [candidate]
                occupied[left:right] = b"\1" * (right - left)
    return [
        candidate
        for start in range(length)
        if start in accepted
        for candidate in sorted(accepted[start], key=lambda match: match.entity)
    ]


def detect(
    text: str,
    *,
    entities: Iterable[Entity] | None = None,
    report_invalid: bool = True,
    invalid_confidence: float = 0.3,
) -> list[Finding]:
    """Find deterministic identifiers and return exact original-text slices.

    Restrict the scan with *entities*. Shape matches with invalid check digits
    receive *invalid_confidence*, or are omitted if *report_invalid* is false.
    Equally ranked identifiers occupying the same span can both be returned.
    """
    if not 0 <= invalid_confidence < 1:
        raise ValueError("invalid_confidence must be in [0, 1)")
    enabled = frozenset(Entity if entities is None else entities)
    if not enabled or not text:
        return []
    search = normalize(text)
    findings = []
    for candidate in _select(_candidates(search.text, enabled), len(search.text)):
        if not candidate.quality and not report_invalid:
            continue
        span = search.original_span(candidate.start, candidate.end)
        findings.append(
            Finding(
                span.start,
                span.end,
                candidate.entity,
                text[span.start : span.end],
                candidate.value,
                1.0 if candidate.quality else invalid_confidence,
                candidate.entity.value,
            )
        )
    return findings
