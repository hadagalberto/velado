"""Scan normalized text and project ranked matches into the original text."""

import re
from collections.abc import Iterable, Iterator
from dataclasses import replace
from itertools import chain, pairwise

from ._candidates import Candidate, Evidence, select
from ._checksums import CHECKSUMS
from ._contextual import contextual
from ._formats import (
    DROP_SEPARATORS,
    GAP,
    boleto_shape,
    card_prefix,
    cnpj_candidates,
    formatted_candidates,
    has_explicit_country,
    phone_value,
)
from ._names import names
from ._normalization import NormalizedText, normalize
from ._types import Entity, Finding
from .ner import NERDetector

_DIGIT_GROUP = re.compile(r"[0-9]+")
_WORD = re.compile(r"\w")
_GAP = re.compile(GAP)
_DASHES = frozenset("\u2013\u2014\u2015")
# A slash also separates alternatives, as in "123.456.789-09/12.345.678/0001-95".
_TIGHT_GAP = frozenset(".-")
# Check digits outweigh the slash of a process or invoice number for these.
_SLASH_CHECKED = frozenset({Entity.CPF, Entity.CNPJ, Entity.CREDIT_CARD})
_FRACTION = re.compile(r"[0-9]/#|#/[0-9]")
_DATE_LIKE = re.compile(r"[0-9]{2}([./-])[0-9]{2}\1[0-9]{4}|[0-9]{4}-[0-9]{2}-[0-9]{2}")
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
_LABEL_NAMES = "|".join(f"(?P<{entity.value}>{pattern})" for entity, pattern in _LABELS.items())
_LABEL = re.compile(rf"(?<!\w)(?:{_LABEL_NAMES})(?: ?[:=#-] ?| |\0+)?$", re.IGNORECASE)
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


# Words that precede a year, a law or a quantity in ordinary text. Followed by
# four digits they have the old plate shape LLLNNNN: "dez 2023", "Lei 8080".
_MONTHS = frozenset("jan fev mar abr mai jun jul ago set out nov dez".split())
_PROSE_TRIGRAMS = frozenset(
    """
    ano art ate com cep das dia dos ela ele fim iso lei mes nas nbr rfc nos num ona oab per por pos
    pre pro qtd que ref reg res rua sao sem ser seu sob sua tem ter tel uma vez via voo
    """.split()
)
_YEAR = re.compile(r"(?:19|20)[0-9]{2}")
_CNPJ_GROUPS = (2, 3, 3, 4, 2)


def _prose_plate(display: str) -> bool:
    """Tell whether an unlabelled plate shape reads as ordinary words and a number."""
    value = display.translate(DROP_SEPARATORS)
    letters, digits = value[:3], value[3:]
    if not display.startswith((letters, " ".join(letters))):
        return True  # The letters come from two words: "o de 2023".
    if not digits.isdecimal():
        return False
    key = letters.casefold()
    if key in _MONTHS and _YEAR.fullmatch(digits):
        return True
    return key in _PROSE_TRIGRAMS and display.count(" ") == 1


def _prose_cnpj(display: str, valid: bool) -> bool:
    """Tell whether an unlabelled alphanumeric CNPJ was assembled from separate words."""
    groups = tuple(map(len, re.split(r"[ ./-]+", display)))
    if len(groups) == 1 or groups == _CNPJ_GROUPS or set(groups) == {1}:
        return False
    if _MASKS[Entity.CNPJ].fullmatch(display.replace(" ", "")):
        return False
    base = display.translate(DROP_SEPARATORS)[:12]
    return not valid or base.isalpha()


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
        if start and _WORD.match(text, start - 1) and _label_before(text, start) is None:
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
        if digits == "00000000" or (
            label is not entity and _DATE_LIKE.fullmatch(display.replace(" ", ""))
        ):
            return None
    elif entity is Entity.CREDIT_CARD and not card_prefix(digits):
        return None
    elif entity is Entity.BOLETO and not boleto_shape(digits):
        return None
    elif entity is Entity.PHONE:
        # The national trunk prefix makes 11 or 12 digits. Eleven unlabelled digits
        # starting with zero are more often another identifier.
        if digits[0] == "0" and (len(digits) == 12 or label is entity):
            digits = digits[1:]
        return phone_value(digits)
    return digits


def _evidence(entity: Entity, label: Entity | None, display: str, whole_run: bool) -> Evidence:
    # Exact labels and conventional masks outrank bare or partially split values.
    if label is entity:
        return Evidence.LABELLED_CEP if entity is Entity.CEP else Evidence.LABELLED_IDENTIFIER
    mask = _MASKS.get(entity)
    if mask and mask.fullmatch(display.replace(" ", "")):
        return Evidence.CONVENTIONAL_MASK
    if whole_run or (display.isascii() and display.isalnum()):
        return Evidence.BARE_NUMBER
    return Evidence.PARTIAL_NUMBER


def _candidate(start: int, end: int, entity: Entity, value: str, evidence: Evidence) -> Candidate:
    checksum = CHECKSUMS.get(entity)
    if checksum is None:
        quality = 1
    else:
        # Repdigits can accidentally satisfy the modular equations.
        quality = 2 if len(set(value)) > 1 and checksum(value) else 0
    return Candidate(start, end, entity, value, evidence, quality)


def _joined(text: str, start: int, end: int) -> bool:
    """Tell whether underscores join the value to a word, as in "IMG_20231224".

    Underscores with a word on neither outer side are emphasis: "_01310-100_".
    """
    while start and text[start - 1] == "\0":
        start -= 1
        if start and _WORD.match(text, start - 1):
            return True
    while end < len(text) and text[end] == "\0":
        end += 1
        if _WORD.match(text, end):
            return True
    return False


def _candidates(original: str, text: str, entities: frozenset[Entity]) -> Iterator[Candidate]:
    """Yield the matches that have enough evidence for their surroundings."""
    for candidate in _shapes(original, text, entities):
        entity, evidence = candidate.entity, candidate.evidence
        if evidence < Evidence.LABELLED_CEP and evidence is not Evidence.CONVENTIONAL_MASK:
            start, end = candidate.start, candidate.end
            if evidence is not Evidence.DISTINCT_FORMAT and _FRACTION.search(
                text[max(0, start - 2) : start] + "#" + text[end : end + 2]
            ):
                valid = entity in _SLASH_CHECKED and candidate.quality == 2
                # "+55", the area code and nine digits.
                mobile = entity is Entity.PHONE and len(candidate.normalized or "") == 14
                if not valid and not mobile:
                    continue
            distinct = evidence is Evidence.DISTINCT_FORMAT and entity is not Entity.PLATE
            if candidate.quality < 2 and not distinct and _joined(text, start, end):
                continue
        yield candidate


def _shapes(original: str, text: str, entities: frozenset[Entity]) -> Iterator[Candidate]:
    formatted = chain(
        formatted_candidates(original, entities & {Entity.EMAIL}),
        formatted_candidates(text, entities - {Entity.EMAIL}),
    )
    for start, end, entity, value in formatted:
        evidence = Evidence.DISTINCT_FORMAT
        if _label_before(text, start) is entity:
            evidence = Evidence.LABELLED_IDENTIFIER
        elif entity is Entity.PLATE:
            # "_ato2015-2018" is a folder in the address of every recent federal law.
            lowercase_slug = text[max(0, start - 1) : start] == "\0" and text[start].islower()
            if lowercase_slug or _prose_plate(text[start:end]):
                continue
            if text.count(" ", start, end) > 1:
                evidence = Evidence.PARTIAL_NUMBER
        yield Candidate(start, end, entity, value, evidence)

    if Entity.CNPJ in entities:
        for start, end, value in cnpj_candidates(text):
            label = _label_before(text, start)
            candidate = _candidate(
                start,
                end,
                Entity.CNPJ,
                value,
                _evidence(Entity.CNPJ, label, text[start:end], False),
            )
            if label is Entity.CNPJ or not _prose_cnpj(text[start:end], candidate.quality > 0):
                yield candidate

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


def _ner_candidates(text: str, enabled: frozenset[Entity], ner: NERDetector) -> Iterator[Candidate]:
    detector_id = ner.detector_id
    if not isinstance(detector_id, str) or not detector_id.strip():
        raise ValueError("NER detector_id must be a nonempty string")
    for match in ner(text):
        if not isinstance(match.entity, Entity):
            raise ValueError("NER match entity must be a velado Entity")
        if match.entity not in enabled:
            continue
        if (
            type(match.start) is not int
            or type(match.end) is not int
            or not 0 <= match.start < match.end <= len(text)
        ):
            raise ValueError("NER match must be a nonempty interval in the original text")
        if not isinstance(match.confidence, (int, float)) or not 0 <= match.confidence <= 1:
            raise ValueError("NER confidence must be in [0, 1]")
        yield Candidate(
            match.start,
            match.end,
            match.entity,
            None,
            Evidence.NAME_OR_NER,
            confidence=match.confidence,
            detector_id=detector_id,
        )


def _break_dashes(text: str, search: NormalizedText, words: str) -> str:
    """Restore en and em dashes as punctuation, so they do not hyphenate names."""
    return "".join(
        "," if char == "-" and text[span.start] in _DASHES else char
        for char, span in zip(words, search.offsets, strict=True)
    )


def detect(
    text: str,
    *,
    entities: Iterable[Entity] | None = None,
    report_invalid: bool = True,
    invalid_confidence: float = 0.3,
    ner: NERDetector | None = None,
) -> list[Finding]:
    """Find personal data and return exact original-text slices.

    Restrict the scan with *entities*. Shape matches with invalid check digits
    receive *invalid_confidence*, or are omitted if *report_invalid* is false.
    Equally ranked entities occupying the same span can both be returned.
    The optional NER detector receives the original text.
    """
    if not 0 <= invalid_confidence < 1:
        raise ValueError("invalid_confidence must be in [0, 1)")
    # Converting rejects an unknown name, which would otherwise match nothing.
    enabled = frozenset(Entity if entities is None else map(Entity, entities))
    if not enabled or not text:
        return []
    search = normalize(text)
    # Regular expressions treat an underscore as a letter, which would hide values
    # in _emphasis_ and in file_names. Only e-mail addresses contain underscores.
    words = search.text.replace("_", "\0")

    def candidates() -> Iterator[Candidate]:
        found = chain(
            _candidates(search.text, words, enabled),
            contextual(words, enabled - {Entity.NAME}),
            names(_break_dashes(text, search, words)) if Entity.NAME in enabled else (),
        )
        for candidate in found:
            span = search.original_span(candidate.start, candidate.end)
            yield replace(candidate, start=span.start, end=span.end)
        if ner is not None:
            yield from _ner_candidates(text, enabled, ner)

    findings = []
    for candidate in select(candidates(), len(text)):
        if not candidate.quality and not report_invalid:
            continue
        value = text[candidate.start : candidate.end]
        findings.append(
            Finding(
                candidate.start,
                candidate.end,
                candidate.entity,
                value,
                candidate.normalized if candidate.normalized is not None else normalize(value).text,
                candidate.confidence if candidate.quality else invalid_confidence,
                candidate.detector_id or candidate.entity.value,
            )
        )
    return findings
