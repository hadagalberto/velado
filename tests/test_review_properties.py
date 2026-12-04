"""Bounded property tests added in the 2026-12 review.

Expected spans and canonical values are written by hand below. Restoration
expectations are the originals passed to pseudonymize, never restore output.
"""

import re
from itertools import pairwise

from hypothesis import given, settings
from hypothesis import strategies as st

from velado import Entity, SessionVault, StreamingRestorer, detect, pseudonymize, restore

# (label, display, canonical). Check digits: 111.444.777-35 (CPF weights 10..2
# give remainder 8 -> 3, then 11..2 give 6 -> 5); 12.345.678/0001-95 and the
# boleto line are the vectors used in tests/test_surrogate_checksums.py.
SAMPLES = {
    Entity.CPF: ("CPF: ", "111.444.777-35", "11144477735"),
    Entity.CNPJ: ("CNPJ: ", "12.345.678/0001-95", "12345678000195"),
    Entity.PHONE: ("Telefone: ", "(11) 91234-5678", "+5511912345678"),
    Entity.CEP: ("CEP: ", "01310-100", "01310100"),
    Entity.CREDIT_CARD: ("Cartão de crédito: ", "4242 4242 4242 4242", "4242424242424242"),
    Entity.PIS: ("PIS: ", "123.45678.90-0", "12345678900"),
    Entity.CNS: ("CNS: ", "700000000000005", "700000000000005"),
    Entity.RENAVAM: ("Renavam: ", "0000000123-6", "00000001236"),
    Entity.BOLETO: (
        "Boleto: ",
        "10490.05505 77222.133348 77777.777713 4 32420000032112",
        "10490055057722213334877777777713432420000032112",
    ),
}
# Zero-width/format characters and single line breaks between characters.
NOISE = ["​", "‍", "﻿", "­", "⁠", "\n", "\r\n"]


def _decimal(char: str, script: int) -> str:
    # Full-width (U+FF10), Arabic-Indic (U+0660) and Devanagari (U+0966) zeroes.
    return chr((0x30, 0xFF10, 0x660, 0x966)[script] + int(char)) if char.isdigit() else char


@given(
    st.sampled_from(sorted(SAMPLES)),
    st.lists(st.tuples(st.integers(0, 3), st.integers(-1, len(NOISE) - 1)), min_size=60),
)
@settings(max_examples=120, deadline=None)
def test_noisy_identifiers_map_to_exact_original_spans(
    entity: Entity, edits: list[tuple[int, int]]
) -> None:
    label, display, canonical = SAMPLES[entity]
    noisy = []
    for index, char in enumerate(display):
        script, noise = edits[index]
        noisy.append(_decimal(char, script))
        # A line break may only replace no separator between two digits, as a
        # wrapped number; formatting characters may go anywhere inside.
        if index < len(display) - 1 and noise >= 0:
            between_digits = char.isdigit() and display[index + 1].isdigit()
            if NOISE[noise].strip() or between_digits:
                noisy.append(NOISE[noise])
    value = "".join(noisy)
    text = f"{label}{value} fim."
    matches = [f for f in detect(text) if f.entity is entity]
    assert [(f.start, f.end, f.value, f.normalized) for f in matches] == [
        (len(label), len(label) + len(value), value, canonical)
    ]


ORIGINALS = {
    "<<NOME_1>>": "Mariana Costa",
    "<<CPF_2>>": "111.444.777-35",
    "<<EMAIL_3>>": "ana.teste@example.com",
    "<<IDADE_4>>": "42",
}
SOURCE = "Cliente: Mariana Costa, CPF 111.444.777-35, e-mail ana.teste@example.com, idade: 42."
FILLER = ["pedido", "ok", "x", "<", ">>", "{", "[", "]", '"', "1", "-", "é"]
SEPARATORS = [" ", ", ", "; ", "\n", " (", ") "]


def _vault() -> tuple[SessionVault, dict[str, str]]:
    vault = SessionVault(key=bytes(range(32)))
    tokens = pseudonymize(SOURCE, vault)
    assert re.findall(r"<<[A-Z]+_[0-9]+>>", tokens) == list(ORIGINALS)
    # A surrogate CPF in the same session; its original is known in advance.
    # Synthetic base 987654321: weights 10..2 sum to 330, remainder 0, DV 0;
    # weights 11..2 over the ten digits sum to 375, remainder 1, DV 0.
    original = "CPF 987.654.321-00"
    alias = pseudonymize(original, vault, entities=[Entity.CPF], default="surrogate")[4:]
    return vault, {**ORIGINALS, alias: "987.654.321-00"}


@given(
    st.lists(
        st.tuples(st.booleans(), st.integers(0, 50), st.sampled_from(SEPARATORS)),
        min_size=1,
        max_size=12,
    ),
    st.lists(st.integers(0, 400), max_size=10),
    st.booleans(),
)
@settings(max_examples=120, deadline=None)
def test_any_chunking_restores_the_known_originals(
    pieces: list[tuple[bool, int, str]], cuts: list[int], lower: bool
) -> None:
    vault, mapping = _vault()
    aliases = list(mapping)
    source: list[str] = []
    expected: list[str] = []
    for is_alias, choice, separator in pieces:
        if is_alias:
            alias = aliases[choice % len(aliases)]
            source.append(alias.lower() if lower else alias)
            expected.append(mapping[alias])
        else:
            word = FILLER[choice % len(FILLER)]
            source.append(word)
            expected.append(word)
        source.append(separator)
        expected.append(separator)
    text, wanted = "".join(source), "".join(expected)
    # Plain mode isolates the matcher from the JSON heuristics of automatic mode.
    assert restore(text, vault, json_strings=False) == wanted
    stream = StreamingRestorer(vault, json_strings=False)
    bound = max(map(len, mapping))
    output = []
    for start, end in pairwise([0, *sorted(c for c in cuts if c <= len(text)), len(text)]):
        output.append(stream.feed(text[start:end]))
        assert stream.buffered_characters <= bound
    output.append(stream.finish())
    assert "".join(output) == wanted
