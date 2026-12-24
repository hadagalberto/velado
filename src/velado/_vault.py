"""Session state and authenticated, transactional file storage."""

import json
import os
import re
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, closing, contextmanager
from dataclasses import dataclass, field
from math import isfinite
from pathlib import Path
from secrets import token_bytes
from threading import RLock
from time import time
from typing import Protocol

from ._types import Entity


class VaultError(ValueError):
    """The session cannot safely read or write its mappings."""


class CollisionError(VaultError):
    """The session cannot assign an unambiguous replacement."""


@dataclass(frozen=True, slots=True)
class Entry:
    # Error trackers record the repr of local variables, so hide the secrets.
    entity: Entity
    original: str = field(repr=False)
    alias: str
    token: bool


@dataclass(slots=True)
class State:
    key: bytes = field(repr=False)
    expires: float | None
    counter: int = 0
    entries: list[Entry] = field(default_factory=list)


def _key(value: bytes) -> bytes:
    if not isinstance(value, bytes) or len(value) != 32:
        raise ValueError("the key must contain 32 bytes")
    return value


def _expiry(ttl: float | None) -> float | None:
    if ttl is None:
        return None
    if not isfinite(ttl) or ttl <= 0:
        raise ValueError("TTL must be a finite, positive number of seconds")
    return time() + ttl


def _check_expiry(expires: float | None) -> None:
    if expires is not None and time() >= expires:
        raise VaultError("the vault has expired")


class Vault(Protocol):
    """Storage for pseudonyms belonging to one session."""

    def _transaction(self, *, write: bool = False) -> AbstractContextManager[State]: ...

    def _check_live(self, expires: float | None) -> None: ...

    def destroy(self) -> None: ...


class SessionVault:
    """Keep a session in memory, optionally expiring after *ttl* seconds."""

    def __init__(self, *, key: bytes | None = None, ttl: float | None = None) -> None:
        self._state: State | None = State(
            token_bytes(32) if key is None else _key(key), _expiry(ttl)
        )
        self._lock = RLock()

    @contextmanager
    def _transaction(self, *, write: bool = False) -> Iterator[State]:
        with self._lock:
            state = self._state
            if state is None:
                raise VaultError("the vault has been destroyed")
            _check_expiry(state.expires)
            if write:
                state = State(state.key, state.expires, state.counter, state.entries.copy())
            yield state
            if write:
                _check_expiry(state.expires)
                self._state = state

    def _check_live(self, expires: float | None) -> None:
        with self._transaction():
            pass

    def destroy(self) -> None:
        """Make this session inaccessible. Repeated calls are safe."""
        with self._lock:
            self._state = None


class EncryptedFileVault:
    """Store one session in SQLite, encrypting its state with AES-256-GCM."""

    def __init__(
        self,
        path: str | Path,
        *,
        key_provider: Callable[[], bytes] | None = None,
        ttl: float | None = None,
        create: bool = True,
    ) -> None:
        self._path = Path(path).resolve()
        self._create = create
        self._expires = _expiry(ttl)
        if key_provider is None:
            encoded = os.environ.get("VELADO_VAULT_KEY")
            if encoded is None:
                raise VaultError("set VELADO_VAULT_KEY or provide a key provider")
            if not re.fullmatch(r"[a-fA-F0-9]{64}", encoded):
                raise VaultError("VELADO_VAULT_KEY must contain 64 hexadecimal characters")
            key = bytes.fromhex(encoded)
        else:
            key = _key(key_provider())
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        except ImportError as error:
            raise VaultError("install velado with the crypto extra to use a file vault") from error
        self._cipher = AESGCM(key)
        self._aad = b"velado-vault-v1\0" + os.fsencode(self._path.name)

    @contextmanager
    def _connect(
        self, *, create: bool = False, write: bool = False
    ) -> Iterator[sqlite3.Connection]:
        if not create and not self._path.is_file():
            raise VaultError("the vault does not exist")
        if create:
            self._create_private_file()
        mode = "rwc" if create else "rw" if write else "ro"
        try:
            with closing(sqlite3.connect(self._path.as_uri() + f"?mode={mode}", uri=True)) as db:
                with db:
                    yield db
        except sqlite3.Error as error:
            raise VaultError("could not access the vault database") from error

    def _create_private_file(self) -> None:
        # SQLite creates databases with mode 0644 under the usual umask and
        # gives its journal the database's mode. Create the file owner-only
        # first. On Windows the mode bits other than read-only are ignored.
        try:
            descriptor = os.open(self._path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            return
        except OSError as error:
            raise VaultError("could not create the vault file") from error
        os.close(descriptor)

    def _encode(self, state: State) -> bytes:
        data = [
            state.key.hex(),
            state.expires,
            state.counter,
            [
                (entry.entity.value, entry.original, entry.alias, entry.token)
                for entry in state.entries
            ],
        ]
        nonce = token_bytes(12)
        return nonce + self._cipher.encrypt(nonce, json.dumps(data).encode("ascii"), self._aad)

    def _decode(self, payload: bytes) -> State:
        from cryptography.exceptions import InvalidTag

        try:
            key, expires, counter, entries = json.loads(
                self._cipher.decrypt(payload[:12], payload[12:], self._aad)
            )
            return State(
                bytes.fromhex(key),
                expires,
                counter,
                [
                    Entry(Entity(entity), original, alias, token)
                    for entity, original, alias, token in entries
                ],
            )
        except (InvalidTag, ValueError, TypeError) as error:
            raise VaultError("vault authentication failed") from error

    @contextmanager
    def _transaction(self, *, write: bool = False) -> Iterator[State]:
        create = self._create and write
        with self._connect(create=create, write=write) as db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            if create:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS vault "
                    "(id INTEGER PRIMARY KEY CHECK(id=1), payload BLOB)"
                )
            row = db.execute("SELECT payload FROM vault WHERE id=1").fetchone()
            if row is None and create:
                state = State(token_bytes(32), self._expires)
            elif row is None:
                raise VaultError("the vault does not exist")
            elif row[0] is None:
                raise VaultError("the vault has been destroyed")
            else:
                state = self._decode(row[0])
            _check_expiry(state.expires)
            initial = (state.counter, len(state.entries))
            yield state
            if write and (row is None or initial != (state.counter, len(state.entries))):
                _check_expiry(state.expires)
                db.execute("REPLACE INTO vault VALUES (1, ?)", (self._encode(state),))

    def _check_live(self, expires: float | None) -> None:
        with self._connect() as db:
            row = db.execute("SELECT payload IS NULL FROM vault WHERE id=1").fetchone()
            if row is None or row[0]:
                raise VaultError("the vault has been destroyed")
        _check_expiry(expires)

    def destroy(self) -> None:
        """Remove the encrypted payload and leave a tombstone for open sessions."""
        with self._connect(write=True) as db:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT payload FROM vault WHERE id=1").fetchone()
            if row is not None and row[0] is not None:
                self._decode(row[0])
                db.execute("UPDATE vault SET payload=NULL WHERE id=1")
