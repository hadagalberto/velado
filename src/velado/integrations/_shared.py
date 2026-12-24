import json
from collections.abc import (
    AsyncGenerator,
    AsyncIterator,
    Callable,
    Generator,
    Iterable,
    Iterator,
    Mapping,
)
from types import TracebackType
from typing import Any, Generic, Protocol, TypeVar

from pydantic import BaseModel

from velado import Vault, pseudonymize, pseudonymize_data, restore_data

T = TypeVar("T")
T_co = TypeVar("T_co", covariant=True)
_MAX_TOOL_JSON = 1_048_576


def record(value: Mapping[str, Any] | BaseModel) -> dict[str, Any]:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json", exclude_unset=True)
    return dict(value)


def check_extra_body(options: Mapping[str, Any], *fields: str) -> None:
    extra = options.get("extra_body")
    if extra is not None and (not isinstance(extra, Mapping) or {*fields, "stream"} & extra.keys()):
        raise ValueError("extra_body cannot override protected request fields")


_MALFORMED = object()


def protect_json(text: str, vault: Vault, *, required: bool = False) -> str:
    if not required and not text.lstrip().startswith(("{", "[")):
        return pseudonymize(text, vault)
    try:
        value = json.loads(text)
    except ValueError:
        value = _MALFORMED
    if value is _MALFORMED:
        if not required:
            return pseudonymize(text, vault)
        # Raised outside the handler: JSONDecodeError keeps the document in clear.
        raise ValueError("tool arguments must be valid JSON")
    return json.dumps(pseudonymize_data(value, vault), allow_nan=False)


def restore_json(text: str, vault: Vault) -> str:
    try:
        value = json.loads(text)
    except ValueError:
        # The SDK exposes malformed model output for the caller to handle.
        return text
    return json.dumps(restore_data(value, vault))


class JsonFragments:
    """Keep a bounded argument document until it can be decoded safely."""

    def __init__(self) -> None:
        self.parts: list[str] = []
        self.size = 0

    def add(self, fragment: str) -> str:
        self.size += len(fragment)
        if self.size > _MAX_TOOL_JSON:
            raise ValueError("streamed tool arguments exceed the size limit")
        if fragment:
            self.parts.append(fragment)
        return ""

    def finish(self, vault: Vault) -> str:
        return restore_json("".join(self.parts), vault)


class _Closable(Protocol[T_co]):
    def __iter__(self) -> Iterator[T_co]: ...
    def close(self) -> None: ...


class _AsyncClosable(Protocol[T_co]):
    def __aiter__(self) -> AsyncIterator[T_co]: ...
    async def close(self) -> None: ...


class RestoredStream(Iterator[T], Generic[T]):
    def __init__(
        self,
        source: _Closable[T],
        transform: Callable[[T], Iterable[T]],
        finish: Callable[[], None],
    ) -> None:
        self._source = source
        self._events = self._iterate(transform, finish)

    def _iterate(
        self, transform: Callable[[T], Iterable[T]], finish: Callable[[], None]
    ) -> Generator[T]:
        try:
            for event in self._source:
                yield from transform(event)
            finish()
        finally:
            self._source.close()

    def __next__(self) -> T:
        return next(self._events)

    def close(self) -> None:
        self._events.close()
        self._source.close()

    def __enter__(self) -> "RestoredStream[T]":
        return self

    def __exit__(
        self,
        _type: type[BaseException] | None,
        _value: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        self.close()


class AsyncRestoredStream(AsyncIterator[T], Generic[T]):
    def __init__(
        self,
        source: _AsyncClosable[T],
        transform: Callable[[T], Iterable[T]],
        finish: Callable[[], None],
    ) -> None:
        self._source = source
        self._events = self._iterate(transform, finish)

    async def _iterate(
        self, transform: Callable[[T], Iterable[T]], finish: Callable[[], None]
    ) -> AsyncGenerator[T]:
        try:
            async for event in self._source:
                for restored in transform(event):
                    yield restored
            finish()
        finally:
            await self._source.close()

    async def __anext__(self) -> T:
        return await anext(self._events)

    async def close(self) -> None:
        await self._events.aclose()
        await self._source.close()

    async def __aenter__(self) -> "AsyncRestoredStream[T]":
        return self

    async def __aexit__(
        self,
        _type: type[BaseException] | None,
        _value: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        await self.close()
