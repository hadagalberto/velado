import json
import os
import sqlite3
import stat
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from io import BytesIO, TextIOWrapper
from pathlib import Path
from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from velado import (
    EncryptedFileVault,
    Entity,
    SessionVault,
    StreamingRestorer,
    VaultError,
    pseudonymize,
    restore,
)
from velado._cli import main

KEY = bytes(range(32))
TEXT = "Contato: secret-synthetic-fixture@example.invalid"


@pytest.mark.parametrize("encrypted", [False, True])
def test_expiry_destroy_and_stream_revocation(
    encrypted: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = 100.0
    monkeypatch.setattr("velado._vault.time", lambda: now)
    path = tmp_path / "vault.sqlite3"
    vault = (
        EncryptedFileVault(path, key_provider=lambda: KEY, ttl=5)
        if encrypted
        else SessionVault(ttl=5)
    )
    output = pseudonymize(TEXT, vault, entities=[Entity.EMAIL])
    assert output == "Contato: <<EMAIL_1>>"
    stream = StreamingRestorer(vault)
    assert stream.feed("<<EMAIL_") == ""
    now = 105.0
    # An alias expires at the boundary and reads do not refresh the TTL.
    with pytest.raises(VaultError, match="expired"):
        restore(output, vault)
    with pytest.raises(VaultError, match="expired"):
        stream.feed("1>>")
    vault.destroy()
    vault.destroy()
    with pytest.raises(VaultError, match="destroyed"):
        restore(output, vault)
    if encrypted:
        with pytest.raises(VaultError, match="destroyed"):
            restore(output, EncryptedFileVault(path, key_provider=lambda: KEY, create=False))


def test_file_vault_reopens_and_encrypted_payload_authenticates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "vault.sqlite3"
    monkeypatch.setenv("VELADO_VAULT_KEY", KEY.hex())
    vault = EncryptedFileVault(path)
    output = pseudonymize(TEXT, vault, entities=[Entity.EMAIL])
    assert output == "Contato: <<EMAIL_1>>"
    reopened = EncryptedFileVault(path, create=False)
    assert restore(output, reopened) == TEXT
    assert pseudonymize(TEXT, reopened, entities=[Entity.EMAIL]) == output
    assert b"secret-synthetic-fixture" not in path.read_bytes()
    assert b"<<EMAIL_1>>" not in path.read_bytes()

    wrong = EncryptedFileVault(path, key_provider=lambda: bytes(reversed(KEY)))
    with pytest.raises(VaultError, match="authentication"):
        restore(output, wrong)
    with pytest.raises(VaultError, match="authentication"):
        wrong.destroy()
    assert restore(output, reopened) == TEXT
    # AESGCM authenticates ciphertext, nonce and associated data.
    # https://cryptography.io/en/latest/hazmat/primitives/aead/#cryptography.hazmat.primitives.ciphers.aead.AESGCM
    with closing(sqlite3.connect(path)) as database, database:
        [payload] = database.execute("SELECT payload FROM vault").fetchone()
        changed = payload[:-1] + bytes([payload[-1] ^ 1])
        database.execute("UPDATE vault SET payload = ?", (changed,))
    with pytest.raises(VaultError, match="authentication"):
        restore(output, vault)


def test_file_vault_uses_fresh_nonces_and_revokes_open_streams(tmp_path: Path) -> None:
    path = tmp_path / "vault.sqlite3"
    first = EncryptedFileVault(path, key_provider=lambda: KEY)
    first_text = pseudonymize(TEXT, first, entities=[Entity.EMAIL])
    with closing(sqlite3.connect(path)) as database:
        [one] = database.execute("SELECT payload FROM vault").fetchone()
        second = EncryptedFileVault(path, key_provider=lambda: KEY)
        pseudonymize("Idade: 42", second, entities=[Entity.AGE])
        [two] = database.execute("SELECT payload FROM vault").fetchone()
    # cryptography's AESGCM API uses the first 96 bits as the stored nonce.
    assert len(one[:12]) == 12 and one[:12] != two[:12]
    stream = StreamingRestorer(first)
    assert stream.feed("<<EMAIL_") == ""
    second.destroy()
    with pytest.raises(VaultError, match="destroyed"):
        stream.finish()
    with pytest.raises(VaultError, match="destroyed"):
        restore(first_text, first)
    with closing(sqlite3.connect(path)) as database:
        assert database.execute("SELECT payload FROM vault").fetchone() == (None,)


def test_vault_authenticates_session_filename_and_stores_only_reversible_entries(
    tmp_path: Path,
) -> None:
    path = tmp_path / "first.sqlite3"
    other = tmp_path / "second.sqlite3"
    vault = EncryptedFileVault(path, key_provider=lambda: KEY)
    text = TEXT + "; CPF 123.456.789-09"
    assert (
        pseudonymize(
            text, vault, strategies={Entity.CPF: "redact"}, entities=[Entity.EMAIL, Entity.CPF]
        )
        == "Contato: <<EMAIL_1>>; CPF [CPF]"
    )
    with closing(sqlite3.connect(path)) as database:
        [payload] = database.execute("SELECT payload FROM vault").fetchone()
    # Independently decrypt the format using cryptography's AESGCM API.
    # https://cryptography.io/en/latest/hazmat/primitives/aead/#cryptography.hazmat.primitives.ciphers.aead.AESGCM
    plaintext = AESGCM(KEY).decrypt(payload[:12], payload[12:], b"velado-vault-v1\0first.sqlite3")
    assert json.loads(plaintext)[1:] == [
        None,
        1,
        [["email", "secret-synthetic-fixture@example.invalid", "<<EMAIL_1>>", True]],
    ]
    other.write_bytes(path.read_bytes())
    with pytest.raises(VaultError, match="authentication"):
        restore("<<EMAIL_1>>", EncryptedFileVault(other, key_provider=lambda: KEY))


def test_file_writers_merge_updates_without_duplicate_tokens(tmp_path: Path) -> None:
    path = tmp_path / "vault.sqlite3"
    names = [f"synthetic-{number}@example.invalid" for number in range(12)]

    def replace(value: str) -> str:
        return pseudonymize(
            value, EncryptedFileVault(path, key_provider=lambda: KEY), entities=[Entity.EMAIL]
        )

    with ThreadPoolExecutor(max_workers=4) as executor:
        aliases = list(executor.map(replace, names, timeout=15))
    # The order of committed writers is unspecified. Every writer must have a
    # unique ordinal and every successful transaction must survive reopening.
    assert set(aliases) == {f"<<EMAIL_{i}>>" for i in range(1, 13)}
    assert restore(";".join(aliases), EncryptedFileVault(path, key_provider=lambda: KEY)) == (
        ";".join(names)
    )


@pytest.mark.parametrize("ttl", [0, -1, float("inf"), float("nan")])
def test_invalid_ttl(ttl: float) -> None:
    with pytest.raises(ValueError, match="TTL"):
        SessionVault(ttl=ttl)


def test_missing_or_invalid_crypto_configuration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "missing.sqlite3"
    monkeypatch.delenv("VELADO_VAULT_KEY", raising=False)
    with pytest.raises(VaultError, match="VELADO_VAULT_KEY"):
        EncryptedFileVault(path)
    monkeypatch.setenv("VELADO_VAULT_KEY", "this is not hex")
    with pytest.raises(VaultError, match="64 hexadecimal"):
        EncryptedFileVault(path)
    with pytest.raises(ValueError, match="32 bytes"):
        EncryptedFileVault(path, key_provider=lambda: b"short")
    with pytest.raises(ValueError, match="32 bytes"):
        SessionVault(key=b"short")
    with pytest.raises(VaultError, match="does not exist"):
        restore("", EncryptedFileVault(path, key_provider=lambda: KEY, create=False))
    assert not os.path.exists(path)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits")
def test_new_vault_files_and_directories_are_owner_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A permissive umask shows that velado, not the environment, sets the mode.
    previous = os.umask(0o022)
    try:
        path = tmp_path / "vault.sqlite3"
        vault = EncryptedFileVault(path, key_provider=lambda: KEY)
        assert pseudonymize(TEXT, vault, entities=[Entity.EMAIL]) == "Contato: <<EMAIL_1>>"
        assert stat.S_IMODE(path.stat().st_mode) == 0o600

        monkeypatch.setenv("VELADO_VAULT_KEY", KEY.hex())
        monkeypatch.chdir(tmp_path)
        source = tmp_path / "input.txt"
        source.write_text("Idade: 42", encoding="utf-8")
        with patch("sys.stdout", TextIOWrapper(BytesIO(), encoding="utf-8")):
            assert main(["pseudonymize", str(source), "--session", "perm"]) == 0
        directory = tmp_path / ".velado"
        assert stat.S_IMODE(directory.stat().st_mode) == 0o700
        assert stat.S_IMODE((directory / "session-perm.sqlite3").stat().st_mode) == 0o600
    finally:
        os.umask(previous)
