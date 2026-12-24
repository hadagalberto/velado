"""Transform JSON-compatible values, reading field names as detection context."""

import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from math import isfinite
from typing import Any

from ._detection import detect
from ._names import _key
from ._pseudonym import Strategy, replace_findings
from ._restore import restore
from ._types import Entity, Finding
from ._vault import Vault
from .ner import NERDetector, NERMatch

_KEY_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[^\W\d_A-Z]+")
# The label is written before the value, so the detector applies its usual rules.
_WORD_LABELS = {
    "cpf": "CPF",
    "cnpj": "CNPJ",
    "cnh": "CNH",
    "pis": "PIS",
    "pasep": "PASEP",
    "nis": "NIS",
    "nit": "NIT",
    "renavam": "Renavam",
    "cns": "CNS",
    "rg": "RG",
    "cep": "CEP",
    "placa": "Placa",
    "telefone": "Telefone",
    "celular": "Telefone",
    "whatsapp": "Telefone",
    "idade": "Idade",
    "nascimento": "Nascimento",
    "endereco": "Endereço",
    "logradouro": "Endereço",
    "agencia": "Agência",
}
_PERSON_WORDS = frozenset(
    """
    nome nomes sobrenome completo social mae pai cliente clientes paciente pacientes titular
    titulares responsavel beneficiario beneficiaria name first last full customer patient
    """.split()
)
_ACCOUNT_WORDS = frozenset("conta corrente poupanca numero bancaria".split())


def _field_label(key: str) -> str | None:
    words = {_key(word) for word in _KEY_WORD.findall(key)} - {"", "d", "da", "de", "do"}
    labels = {_WORD_LABELS[word] for word in words if word in _WORD_LABELS}
    if labels:
        return labels.pop() if len(labels) == 1 else None
    if words and words <= _PERSON_WORDS:
        return "Nome"
    if "conta" in words and words <= _ACCOUNT_WORDS:
        return "Conta corrente"
    return None


@dataclass(frozen=True, slots=True)
class _WithoutLabel:
    """Give a model the original value, and return offsets in the labelled text."""

    model: NERDetector
    offset: int

    @property
    def detector_id(self) -> str:
        return self.model.detector_id

    def __call__(self, text: str, /) -> Iterator[NERMatch]:
        for match in self.model(text[self.offset :]):
            yield replace(match, start=match.start + self.offset, end=match.end + self.offset)


def _detect_field(
    text: str, label: str | None, entities: frozenset[Entity] | None, ner: NERDetector | None
) -> list[Finding]:
    if label is not None:
        prefix = f"{label}: "
        size = len(prefix)
        model = None if ner is None else _WithoutLabel(ner, size)
        findings = detect(prefix + text, entities=entities, ner=model)
        if all(finding.start >= size for finding in findings):
            return [replace(f, start=f.start - size, end=f.end - size) for f in findings]
    return detect(text, entities=entities, ner=ner)


def _map_protected(
    value: Any, transform: Callable[[str, str | None], str], label: str | None = None
) -> Any:
    if isinstance(value, str):
        return transform(value, label)
    if isinstance(value, Mapping):
        mapped = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError("JSON object keys must be strings")
            if detect(key):
                raise ValueError("potential personal data in a JSON object key")
            mapped[key] = _map_protected(item, transform, _field_label(key))
        return mapped
    if isinstance(value, (tuple, list)):
        return [_map_protected(item, transform, label) for item in value]
    if value is None or type(value) is bool:
        return value
    if type(value) not in (int, float) or (type(value) is float and not isfinite(value)):
        raise ValueError("expected a JSON value")
    if detect(str(value)):
        raise ValueError("potential personal data in a numeric JSON value; pass it as a string")
    return value


def pseudonymize_data(
    value: Any,
    vault: Vault,
    *,
    strategies: Mapping[Entity, Strategy | str] | None = None,
    default: Strategy | str = Strategy.TOKEN,
    entities: Iterable[Entity] | None = None,
    ner: NERDetector | None = None,
) -> Any:
    """Return a copy of a JSON-compatible value with its strings pseudonymised.

    Field names such as ``nome`` or ``data_nascimento`` label their value for the
    detector. Keys are never changed. A key or number that looks like personal
    data, and a value outside the JSON types, raise ValueError.
    """
    enabled = None if entities is None else frozenset(map(Entity, entities))

    def transform(text: str, label: str | None) -> str:
        findings = _detect_field(text, label, enabled, ner)
        return replace_findings(text, findings, vault, strategies=strategies, default=default)

    return _map_protected(value, transform)


def restore_data(value: Any, vault: Vault) -> Any:
    """Return a copy of decoded JSON data with the pseudonyms in its strings restored."""
    if isinstance(value, str):
        return restore(value, vault, json_strings=False)
    if isinstance(value, Mapping):
        return {key: restore_data(item, vault) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [restore_data(item, vault) for item in value]
    return value
