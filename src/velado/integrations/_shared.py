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
from math import isfinite
from types import TracebackType
from typing import Any, Generic, Protocol, TypeVar

from pydantic import BaseModel

from velado import Vault, detect, pseudonymize, restore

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


def _map_values(value: Any, transform: Callable[[str], str], *, outbound: bool) -> Any:
    if isinstance(value, str):
        return transform(value)
    if isinstance(value, Mapping):
        mapped = {}
        for key, item in value.items():
            if outbound and not isinstance(key, str):
                raise ValueError("JSON object keys must be strings")
            if outbound and detect(key):
                raise ValueError("potential personal data in a JSON object key")
            mapped[key] = _map_values(item, transform, outbound=outbound)
        return mapped
    if isinstance(value, (tuple, list)):
        return [_map_values(item, transform, outbound=outbound) for item in value]
    if outbound:
        if value is None or type(value) is bool:
            return value
        if type(value) not in (int, float) or (type(value) is float and not isfinite(value)):
            raise ValueError("expected a JSON value in the tool payload")
        if detect(str(value)):
            raise ValueError("potential personal data in a numeric JSON value; pass it as a string")
    return value


def protect_values(value: Any, vault: Vault) -> Any:
    return _map_values(value, lambda text: pseudonymize(text, vault), outbound=True)


def restore_values(value: Any, vault: Vault) -> Any:
    return _map_values(value, lambda text: restore(text, vault, json_strings=False), outbound=False)


def protect_json(text: str, vault: Vault, *, required: bool = False) -> str:
    if not required and not text.lstrip().startswith(("{", "[")):
        return pseudonymize(text, vault)
    try:
        value = json.loads(text)
    except ValueError:
        if not required:
            return pseudonymize(text, vault)
        raise ValueError("tool arguments must be valid JSON") from None
    return json.dumps(protect_values(value, vault), allow_nan=False)


def restore_json(text: str, vault: Vault) -> str:
    try:
        value = json.loads(text)
    except ValueError:
        # The SDK exposes malformed model output for the caller to handle.
        return text
    return json.dumps(restore_values(value, vault))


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
