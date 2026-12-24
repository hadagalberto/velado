"""Restoration regressions found in the 2026-12-24 audit.

Expected text is the original passed to pseudonymize, written by hand.
"""

import json

import pytest

from velado import Entity, SessionVault, StreamingRestorer, pseudonymize, restore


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
