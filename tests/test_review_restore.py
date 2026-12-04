"""Regression tests for restoration defects found in the 2026-12 review.

Expected values are written by hand from the session originals. They never
come from velado's own restore output.
"""

import json
from itertools import pairwise

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from velado import Entity, NERMatch, SessionVault, StreamingRestorer, pseudonymize, restore

KEY = bytes(range(32))
NAME = "Mariana Costa"


def _token_vault() -> SessionVault:
    vault = SessionVault(key=KEY)
    assert pseudonymize(f"Cliente: {NAME}", vault, entities=[Entity.NAME]) == (
        "Cliente: <<NOME_1>>"
    )
    return vault


def _chunked(source: str, vault: SessionVault, cuts: list[int]) -> str:
    stream = StreamingRestorer(vault)
    parts = [
        stream.feed(source[start:end]) for start, end in pairwise([0, *sorted(cuts), len(source)])
    ]
    return "".join(parts) + stream.finish()


# Prose that merely starts like a JSON array or object. Before the fix the
# automatic JSON mode left every alias outside a JSON string untouched.
PROSE = [
    ("[1] <<NOME_1>> ligou", f"[1] {NAME} ligou"),
    ("[nota] <<NOME_1>>", f"[nota] {NAME}"),
    ("[2024-01-01] <<nome_1>> abriu chamado", f"[2024-01-01] {NAME} abriu chamado"),
    ("[-] <<NOME_1>>", f"[-] {NAME}"),
    ('{"status": "ok"} Resumo: <<NOME_1>>.', f'{{"status": "ok"}} Resumo: {NAME}.'),
    ('["a"] <<NOME_1>>', f'["a"] {NAME}'),
]


@pytest.mark.parametrize(("source", "expected"), PROSE)
def test_automatic_json_mode_restores_aliases_outside_strings(source: str, expected: str) -> None:
    vault = _token_vault()
    assert restore(source, vault) == expected
    assert _chunked(source, vault, list(range(len(source) + 1))) == expected


def test_aliases_inside_strings_remain_escaped_in_automatic_json_mode() -> None:
    vault = SessionVault(key=KEY)
    original = 'Ana "Bia" Souza'

    class Whole:
        detector_id = "synthetic"

        def __call__(self, text: str) -> list[NERMatch]:
            return [NERMatch(0, len(text), Entity.NAME, 1.0)]

    assert pseudonymize(original, vault, entities=[Entity.NAME], ner=Whole()) == "<<NOME_1>>"
    # RFC 8259 §7: a quotation mark inside a string must be escaped. Outside a
    # string, prose is copied as written.
    source = '{"n": "<<NOME_1>>"} e <<NOME_1>>'
    expected = '{"n": "Ana \\"Bia\\" Souza"} e Ana "Bia" Souza'
    assert restore(source, vault) == expected
    assert json.loads(restore(source, vault).split(" e ")[0]) == {"n": original}
    # Explicit JSON mode keeps its documented contract: strings only.
    assert restore(source, vault, json_strings=True) == '{"n": "Ana \\"Bia\\" Souza"} e <<NOME_1>>'


@given(st.sampled_from(PROSE), st.lists(st.integers(0, 40), max_size=8))
@settings(max_examples=60, deadline=None)
def test_automatic_json_mode_is_chunking_invariant(case: tuple[str, str], cuts: list[int]) -> None:
    source, expected = case
    vault = _token_vault()
    assert _chunked(source, vault, [cut for cut in cuts if cut <= len(source)]) == expected


# Portuguese spellings an LLM commonly restores on ASCII surrogates. The IBGE
# API publishes names without diacritics, so every surrogate name is ASCII.
_ACCENTS = str.maketrans({"a": "á", "e": "ê", "i": "í", "o": "ô", "u": "ú", "c": "ç"})


def _accented(word: str) -> str:
    # Accent every eligible lowercase letter, keeping the first letter as written.
    return word[0] + word[1:].translate(_ACCENTS)


def _surrogate_name(vault: SessionVault, text: str) -> str:
    result = pseudonymize(text, vault, entities=[Entity.NAME], default="surrogate")
    alias = result.removeprefix("Cliente: ")
    assert alias != result and alias.isascii()
    return alias


def test_surrogate_names_restore_with_diacritics_and_line_breaks() -> None:
    vault = SessionVault(key=KEY)
    first, last = _surrogate_name(vault, f"Cliente: {NAME}").split()
    rewritten = f"{_accented(first)} {_accented(last)}"
    assert rewritten != f"{first} {last}"
    assert restore(f"Olá, {rewritten}!", vault) == f"Olá, {NAME}!"
    assert restore(rewritten.upper(), vault) == NAME
    assert restore(f"{first}\n{last}", vault) == NAME
    assert restore(first + chr(0xA0) + last, vault) == NAME
    assert restore(f"Sr. {_accented(first)} ligou", vault) == "Sr. Mariana ligou"
    # Chunking does not change the result of the rewritten form.
    source = f"[1] {rewritten}; {first}\n{last}."
    expected = f"[1] {NAME}; {NAME}."
    assert _chunked(source, vault, list(range(len(source) + 1))) == expected


def test_surrogate_cannot_equal_an_accented_original_after_folding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proposals = iter(["Joao Silva", "Bruna Teles", "Carla Dias"])
    monkeypatch.setattr("velado._pseudonym.surrogate", lambda finding, rng: next(proposals))
    vault = SessionVault(key=KEY)
    text = "Paciente: Ana Lima. Cliente: João Silva."
    result = pseudonymize(text, vault, entities=[Entity.NAME], default="surrogate")
    # "Joao Silva" folds to the original "João Silva", so it must be rejected
    # for Ana Lima. The second proposal is then used for the second name.
    assert result == "Paciente: Bruna Teles. Cliente: Carla Dias."
    assert restore("João Silva e Joao Silva", vault) == "João Silva e Joao Silva"
