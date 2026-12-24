"""Apply session-scoped pseudonymisation strategies to detector findings."""

import hmac
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from itertools import groupby
from random import Random

from ._detection import detect
from ._formats import DROP_SEPARATORS
from ._restore import collisions, digits, fold, spellings
from ._surrogate import surrogate
from ._types import Entity, Finding
from ._vault import CollisionError, Entry, State, Vault
from .ner import NERDetector


class Strategy(StrEnum):
    TOKEN = "token"
    SURROGATE = "surrogate"
    MASK = "mask"
    HASH = "hash"
    REDACT = "redact"


_LABELS = {
    Entity.NAME: "NOME",
    Entity.PHONE: "TELEFONE",
    Entity.ADDRESS: "ENDERECO",
    Entity.BIRTH_DATE: "NASCIMENTO",
    Entity.AGE: "IDADE",
    Entity.CREDIT_CARD: "CARTAO",
    Entity.BANK_AGENCY: "AGENCIA",
    Entity.BANK_ACCOUNT: "CONTA",
    Entity.PLATE: "PLACA",
}


def _label(entity: Entity) -> str:
    return _LABELS.get(entity, entity.value.upper())


def _mask(finding: Finding) -> str:
    if finding.entity is Entity.CPF:
        value = finding.normalized
        return f"***.{value[3:6]}.{value[6:9]}-**"
    alnums = [index for index, char in enumerate(finding.value) if char.isalnum()]
    visible = set(alnums[-4:]) if len(alnums) >= 8 else set()
    return "".join(
        "*" if char.isalnum() and index not in visible else char
        for index, char in enumerate(finding.value)
    )


def _irreversible(finding: Finding, strategy: Strategy, key: bytes) -> str:
    if strategy is Strategy.MASK:
        return _mask(finding)
    label = _label(finding.entity)
    if strategy is Strategy.HASH:
        message = f"hash\0{finding.entity.value}\0{finding.normalized}".encode(
            "utf-8", "surrogatepass"
        )
        return f"[{label}:{hmac.digest(key, message, 'sha256')[:16].hex()}]"
    return f"[{label}]"


def _keys(entry: Entry) -> set[str]:
    keys = {value for _, value, _ in spellings(entry)}
    # Keep the display distinct even when two detectors use different rules.
    keys.add(entry.alias.casefold())
    keys.add(fold(entry.alias))
    if entry.alias and all(char.isdecimal() or char in " +./-()" for char in entry.alias):
        keys.add(digits(entry.alias))
    if entry.token:
        return keys
    if entry.entity in {
        Entity.CNPJ,
        Entity.PLATE,
        Entity.RG,
        Entity.BANK_AGENCY,
        Entity.BANK_ACCOUNT,
    }:
        keys.add(entry.alias.translate(DROP_SEPARATORS).casefold())
    elif entry.entity is Entity.TITULO_ELEITOR:
        keys.add(digits(entry.alias).zfill(12))
    elif entry.entity is Entity.RENAVAM:
        keys.add(digits(entry.alias).zfill(11))
    elif entry.entity is Entity.AGE:
        keys.add(digits(entry.alias).lstrip("0") or "0")
    elif entry.entity is Entity.BIRTH_DATE:
        date_parts = re.findall(r"[0-9]+", entry.alias)
        if len(date_parts[0]) != 4:
            date_parts.reverse()
        keys.add("-".join(date_parts))
    return keys


@dataclass(slots=True)
class _Assignment:
    finding: Finding
    strategy: Strategy
    attempt: int = 0
    entry: Entry | None = None

    @property
    def identity(self) -> tuple[Entity, str, bool]:
        return self.finding.entity, self.finding.value, self.strategy is Strategy.TOKEN

    def allocate(self, state: State, counter: int, claimed: set[str]) -> tuple[Entry, int]:
        entity, original, token = self.identity
        alias: str | None
        while self.attempt < 512:
            self.attempt += 1
            if token:
                counter += 1
                alias = f"<<{_label(entity)}_{counter}>>"
            else:
                material = f"surrogate\0{entity.value}\0{self.attempt}\0{original}".encode(
                    "utf-8", "surrogatepass"
                )
                rng = Random(int.from_bytes(hmac.digest(state.key, material, "sha256"), "big"))
                alias = surrogate(self.finding, rng)
            if alias is not None:
                entry = Entry(entity, original, alias, token)
                keys = _keys(entry)
                if keys.isdisjoint(claimed):
                    claimed.update(keys)
                    self.entry = entry
                    return entry, counter
        raise CollisionError(f"could not assign a distinct {_label(entity)} pseudonym")


def _reserve(findings: Iterable[Finding]) -> set[str]:
    reserved: set[str] = set()
    for finding in findings:
        values = (finding.value, finding.normalized)
        reserved.update(value.casefold() for value in values)
        # Restoration folds case, diacritics and spaces, so a surrogate must also
        # differ from every original in that comparison.
        reserved.update(fold(value) for value in values)
        if finding.entity is Entity.PHONE:
            reserved.add(digits(finding.normalized)[2:])
        if finding.entity is Entity.NAME and (words := finding.value.split()):
            reserved.update((words[0].casefold(), fold(words[0])))
    return reserved


def _replace(
    text: str,
    state: State,
    findings: list[Finding],
    strategies: Mapping[Entity, Strategy],
    default: Strategy,
) -> str:
    by_identity = {(entry.entity, entry.original, entry.token): entry for entry in state.entries}
    claimed = _reserve(findings)
    used: set[str] = set()
    for entry in state.entries:
        used.update(_keys(entry))
    if not claimed.isdisjoint(used) or collisions(text, state.entries):
        raise CollisionError("the input already contains a restorable pseudonym from this session")
    claimed.update(used)
    counter = state.counter
    new: dict[tuple[Entity, str, bool], _Assignment] = {}
    replacements: list[tuple[Finding, str | _Assignment]] = []
    for _, group in groupby(findings, key=lambda finding: finding.span):
        tied = list(group)
        finding = next((item for item in tied if item.entity in strategies), tied[0])
        strategy = strategies.get(finding.entity, default)
        if strategy not in {Strategy.TOKEN, Strategy.SURROGATE}:
            replacements.append((finding, _irreversible(finding, strategy, state.key)))
            continue
        proposed = _Assignment(finding, strategy)
        existing = by_identity.get(proposed.identity)
        if existing is not None:
            replacements.append((finding, existing.alias))
        else:
            assignment = new.get(proposed.identity)
            if assignment is None:
                assignment = new[proposed.identity] = proposed
                _, counter = assignment.allocate(state, counter, claimed)
            replacements.append((finding, assignment))
    if new:
        entries = {item.entry: item for item in new.values() if item.entry is not None}
        while rejected := collisions(text, entries):
            for entry in sorted(rejected, key=lambda item: (item.entity, item.alias)):
                assignment = entries.pop(entry)
                alternate, counter = assignment.allocate(state, counter, claimed)
                entries[alternate] = assignment
    else:
        entries = {}
    output = []
    start = 0
    for finding, replacement in replacements:
        output.append(text[start : finding.start])
        if isinstance(replacement, _Assignment):
            assert replacement.entry is not None
            output.append(replacement.entry.alias)
        else:
            output.append(replacement)
        start = finding.end
    output.append(text[start:])
    state.entries.extend(entries)
    state.counter = counter
    return "".join(output)


def replace_findings(
    text: str,
    findings: list[Finding],
    vault: Vault,
    *,
    strategies: Mapping[Entity, Strategy | str] | None,
    default: Strategy | str,
) -> str:
    overrides = {
        Entity(entity): Strategy(strategy) for entity, strategy in (strategies or {}).items()
    }
    fallback = Strategy(default)
    with vault._transaction(write=True) as state:
        return _replace(text, state, findings, overrides, fallback)


def pseudonymize(
    text: str,
    vault: Vault,
    *,
    strategies: Mapping[Entity, Strategy | str] | None = None,
    default: Strategy | str = Strategy.TOKEN,
    entities: Iterable[Entity] | None = None,
    ner: NERDetector | None = None,
) -> str:
    """Replace findings with the chosen strategies and save reversible mappings."""
    findings = detect(text, entities=entities, ner=ner)
    return replace_findings(text, findings, vault, strategies=strategies, default=default)
