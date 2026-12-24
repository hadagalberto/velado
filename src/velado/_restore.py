"""Restore a stream with bounded lookahead and leftmost, longest matches."""

import json
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass, field
from unicodedata import category, decimal, normalize

from ._types import Entity
from ._vault import Entry, Vault

_GAPS = frozenset("./-()\u2010\u2011\u2012\u2013\u2014\u2212")


def digits(text: str) -> str:
    return "".join(str(decimal(char)) for char in text if char.isdecimal())


def fold(text: str) -> str:
    """Ignore case and diacritics of precomposed letters, and read any space as one space.

    Models often restore Portuguese accents on ASCII surrogates ("Mario" as
    "Mário") or wrap a name across lines. The mapping keeps one output unit
    per case-folded input unit, so the lookahead bound is unchanged. A decomposed
    combining mark is a separate character and does not match.
    """
    return "".join(" " if char.isspace() else normalize("NFD", char)[0] for char in text.casefold())


def _word(char: str) -> bool:
    # An underscore is a boundary, as in detection: models write _emphasis_.
    return bool(char) and (char.isalnum() or category(char).startswith("M"))


@dataclass(frozen=True, slots=True)
class _Match:
    entry: Entry
    original: str
    width: int


@dataclass(slots=True)
class _Node:
    children: dict[str, "_Node"] = field(default_factory=dict)
    value: _Match | None = None
    width: int = 0

    def insert(self, key: str, match: _Match) -> None:
        node = self
        node.width = max(node.width, match.width)
        for char in key:
            node = node.children.setdefault(char, _Node())
            node.width = max(node.width, match.width)
        node.value = match


def spellings(entry: Entry) -> Iterator[tuple[str, str, str]]:
    value = fold(entry.alias)
    if entry.token:
        yield "token", value, entry.original
    elif entry.entity is Entity.CPF:
        yield "digits", digits(value), entry.original
    elif entry.entity is Entity.PHONE:
        number = digits(value)
        yield "digits", number, entry.original
        yield "digits", number[2:], entry.original
        yield "+", number, entry.original
        yield "(", number[2:], entry.original
    else:
        yield "literal", value, entry.original
        if entry.entity is Entity.NAME and " " in value:
            yield "literal", value.split(" ", 1)[0], entry.original.split()[0]


def _walk(
    root: _Node,
    text: str,
    kind: str,
    final: bool,
) -> tuple[tuple[int, _Match] | None, bool]:
    """Return a match and whether more input could decide a longer match."""
    best = None
    node = root
    numeric = kind in {"digits", "+", "("}
    start = int(kind in {"+", "("})
    escapes = 0
    for index in range(start, len(text)):
        char = text[index]
        # Markdown writers escape the underscore: "<<CPF\_1>>". The backslash does
        # not count towards the width of the alias.
        if kind == "token" and char == "\\" and "_" in node.children:
            if index + 1 == len(text):
                return best, not final
            if text[index + 1] != "_":
                return best, False
            escapes += 1
            continue
        if numeric:
            if index and (char in _GAPS or char.isspace()):
                if index + 1 >= node.width or not node.children:
                    return best, False
                continue
            key = str(decimal(char)) if char.isdecimal() else char
        else:
            key = fold(char)
        for unit in key:
            child = node.children.get(unit)
            if child is None or index - escapes >= child.width:
                return best, False
            node = child
        end = index + 1
        match = node.value
        if match is not None and end - escapes <= match.width:
            if (
                kind == "token"
                or (end < len(text) and not _word(text[end]))
                or (final and end == len(text))
            ):
                best = end, match
            elif end == len(text):
                return best, True
    return best, bool(node.children and len(text) - escapes < node.width and not final)


class Matcher:
    def __init__(self, entries: Iterable[Entry]) -> None:
        self._roots: dict[str, _Node] = {}
        for entry in entries:
            for kind, word, original in spellings(entry):
                width = len(entry.alias) if kind in {"digits", "+", "("} else len(word)
                self._roots.setdefault(kind, _Node()).insert(word, _Match(entry, original, width))
        self.pending = ""
        self.previous = ""

    def push(
        self,
        text: str,
        emit: Callable[[_Match], str],
        *,
        final: bool = False,
    ) -> Iterator[str]:
        self.pending += text
        while self.pending:
            best = None
            needs_more = False
            for kind, root in self._roots.items():
                if kind != "token" and _word(self.previous):
                    continue
                first = self.pending[0]
                if (kind in {"+", "("} and first != kind) or (
                    kind == "digits" and not first.isdecimal()
                ):
                    continue
                match, waiting = _walk(root, self.pending, kind, final)
                needs_more |= waiting
                if match is not None and (best is None or match[0] > best[0]):
                    best = match
            if needs_more:
                return
            end, output = (1, self.pending[0]) if best is None else (best[0], emit(best[1]))
            self.previous = self.pending[end - 1]
            self.pending = self.pending[end:]
            yield output


def collisions(text: str, entries: Collection[Entry]) -> set[Entry]:
    found: set[Entry] = set()
    if not entries:
        return found

    def record(match: _Match) -> str:
        found.add(match.entry)
        return ""

    matcher = Matcher(entries)
    for char in text:
        for _ in matcher.push(char, record):
            pass
    for _ in matcher.push("", record, final=True):
        pass
    return found


class StreamingRestorer:
    """Restore arbitrary text chunks using the aliases present at construction."""

    def __init__(self, vault: Vault, *, json_strings: bool | None = None) -> None:
        with vault._transaction() as state:
            self._matcher = Matcher(state.entries)
            self._expires = state.expires
        self._vault = vault
        self._json = json_strings
        # Automatic mode only guesses from the first characters. Prose such as
        # "[1] ..." can look like JSON, so it also restores outside strings.
        self._automatic = json_strings is None
        self._opening = ""
        self._quoted = False
        self._escape = 0
        self._finished = False

    @property
    def buffered_characters(self) -> int:
        """Return the count of input characters awaiting a match decision."""
        return len(self._matcher.pending)

    def _emit(self, match: _Match) -> str:
        if not self._json:
            return match.original
        # Automatic mode also handles prose, where "\u00e3" would reach a reader.
        # An unpaired surrogate must stay escaped to be encodable.
        ascii_only = not self._automatic or any("\ud800" <= c <= "\udfff" for c in match.original)
        return json.dumps(match.original, ensure_ascii=ascii_only)[1:-1]

    @staticmethod
    def _raw(match: _Match) -> str:
        return match.original

    def _push(self, chunk: str) -> Iterator[str]:
        for char in chunk:
            if self._json is None:
                if char in " \t\r\n":
                    yield char
                    continue
                if not self._opening and char in "{[":
                    self._opening = char
                    yield char
                    continue
                self._json = (self._opening == "{" and char in '"}') or (
                    self._opening == "[" and char in '"[{]-0123456789tfn'
                )
            if self._json and self._escape:
                self._escape = 4 if self._escape == -1 and char == "u" else max(0, self._escape - 1)
                yield char
            elif self._json and (not self._quoted or char in {'"', "\\"}):
                if self._quoted:
                    yield from self._matcher.push("", self._emit, final=True)
                elif self._automatic:
                    if char != '"':
                        # Prose can resemble JSON. Outside strings, aliases are
                        # restored as written, without JSON escaping.
                        yield from self._matcher.push(char, self._raw)
                        continue
                    yield from self._matcher.push("", self._raw, final=True)
                if char == '"':
                    self._quoted = not self._quoted
                    self._matcher.previous = ""
                elif self._quoted:
                    self._escape = -1
                    self._matcher.previous = ""
                yield char
            else:
                yield from self._matcher.push(char, self._emit)

    def feed(self, chunk: str) -> str:
        """Return output that can be decided from the chunks seen so far."""
        if self._finished:
            raise ValueError("the restorer has finished")
        self._vault._check_live(self._expires)
        return "".join(self._push(chunk))

    def finish(self) -> str:
        """Resolve any remaining input and close the stream."""
        if self._finished:
            raise ValueError("the restorer has finished")
        self._vault._check_live(self._expires)
        self._finished = True
        emit = self._raw if self._json and not self._quoted else self._emit
        result = "".join(self._matcher.push("", emit, final=True))
        self._matcher = Matcher(())
        return result


def restore(text: str, vault: Vault, *, json_strings: bool | None = None) -> str:
    """Restore mappings in text or literal JSON string contents."""
    restorer = StreamingRestorer(vault, json_strings=json_strings)
    return restorer.feed(text) + restorer.finish()
