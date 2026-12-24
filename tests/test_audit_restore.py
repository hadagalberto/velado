"""Restoration regressions found in the 2026-12-24 audit.

Expected text is the original passed to pseudonymize, written by hand.
"""

import json

import pytest

from velado import Entity, SessionVault, StreamingRestorer, pseudonymize, restore
from velado.ner import NERMatch


def _stream(text: str, vault: SessionVault) -> tuple[str, int]:
    stream = StreamingRestorer(vault)
    output, held = "", 0
    for char in text:
        output += stream.feed(char)
        held = max(held, stream.buffered_characters)
    return output + stream.finish(), held


@pytest.mark.parametrize(
    ("entity", "original"),
    [
        (Entity.NAME, "Maria Souza"),
        (Entity.CPF, "123.456.789-09"),
        (Entity.PHONE, "(11) 98765-4321"),
        (Entity.EMAIL, "ana@example.com"),
    ],
)
def test_surrogate_in_markdown_emphasis_is_restored(entity: Entity, original: str) -> None:
    vault = SessionVault(key=bytes(32))
    alias = pseudonymize(original, vault, entities=[entity], default="surrogate")
    assert alias != original
    assert restore(f"__{alias}__ e _{alias}_", vault) == f"__{original}__ e _{original}_"
    assert _stream(f"_{alias}_", vault)[0] == f"_{original}_"


@pytest.mark.parametrize(
    ("entity", "original", "written"),
    [
        (Entity.CPF, "123.456.789-09", r"<<CPF\_1>>"),
        # Two underscores exercise the longest escaped spelling.
        (Entity.PIX_EVP, "00000000-0000-4000-8000-000000000001", r"<<PIX\_EVP\_1>>"),
        (Entity.PIX_EVP, "00000000-0000-4000-8000-000000000001", r"<<pix_evp\_1>>"),
    ],
)
def test_markdown_escaped_token_is_restored(entity: Entity, original: str, written: str) -> None:
    # CommonMark 0.31 section 2.4: a backslash before ASCII punctuation is an escape.
    # https://spec.commonmark.org/0.31.2/#backslash-escapes
    vault = SessionVault()
    pseudonymize(original, vault, entities=[entity])
    text = f"**{written}** e {written}{written}."
    expected = f"**{original}** e {original}{original}."
    assert restore(text, vault) == expected
    output, held = _stream(text, vault)
    assert output == expected
    assert held < len(r"<<PIX\_EVP\_1>>")


@pytest.mark.parametrize(
    "text", [r"<<CPF\1>>", r"<<CPF\\_1>>", r"<<CPF\_2>>", "<<CPF\\", r"<\<CPF_1>>", r"\_"]
)
def test_other_backslashes_are_kept(text: str) -> None:
    vault = SessionVault()
    pseudonymize("CPF 123.456.789-09", vault)
    assert restore(text, vault) == text
    assert _stream(text, vault)[0] == text


def test_automatic_json_mode_does_not_escape_accents() -> None:
    # RFC 8259 section 7 requires escapes only for quotation marks, reverse
    # solidus and control characters. Prose such as this one is shown to people.
    vault = SessionVault()
    pseudonymize("Cliente: João Silva", vault)
    assert restore('[1] O cliente "<<NOME_1>>"', vault) == '[1] O cliente "João Silva"'
    document = restore('{"nome": "<<NOME_1>>"}', vault)
    assert document == '{"nome": "João Silva"}'
    assert json.loads(document) == {"nome": "João Silva"}


def test_automatic_json_mode_keeps_unpaired_surrogates_encodable() -> None:
    class WholeText:
        detector_id = "whole"

        def __call__(self, text: str, /) -> list[NERMatch]:
            return [NERMatch(0, len(text), Entity.NAME, 1.0)]

    vault = SessionVault()
    pseudonymize("Zé\ud800", vault, entities=[Entity.NAME], ner=WholeText())
    restored = restore('{"nome": "<<NOME_1>>"}', vault).encode("utf-8")
    assert json.loads(restored) == {"nome": "Zé\ud800"}


def test_vault_state_repr_hides_the_key_and_the_originals() -> None:
    # Error trackers record the repr of local variables of every frame.
    vault = SessionVault(key=b"k" * 32)
    pseudonymize("CPF 123.456.789-09", vault)
    with vault._transaction() as state:
        shown = repr(state) + repr(state.entries) + repr(vars(vault))
    assert "123.456.789-09" not in shown
    assert "kkkk" not in shown
