"""Pseudonymise Messages for installed Anthropic SDK clients."""

from collections.abc import Iterable, Mapping
from typing import Any, Literal, cast, overload

from anthropic import Anthropic, AsyncAnthropic
from anthropic.types import (
    InputJSONDelta,
    Message,
    MessageParam,
    RawContentBlockDeltaEvent,
    RawMessageStreamEvent,
    TextDelta,
)
from pydantic import BaseModel

from velado import StreamingRestorer, Vault, restore

from ._shared import (
    AsyncRestoredStream,
    JsonFragments,
    RestoredStream,
    check_extra_body,
    protect_json,
    protect_values,
    record,
    restore_values,
)

_Messages = Iterable[Mapping[str, Any] | BaseModel]


def _protect_content(content: Any, vault: Vault) -> Any:
    if isinstance(content, str):
        return protect_json(content, vault)
    blocks = []
    for part in content:
        block = record(part)
        if block["type"] == "text":
            block["text"] = protect_json(block["text"], vault)
        elif block["type"] in {"tool_use", "server_tool_use"}:
            block["input"] = protect_values(block["input"], vault)
        elif block["type"] == "tool_result" and block.get("content") is not None:
            block["content"] = _protect_content(block["content"], vault)
        blocks.append(block)
    return blocks


def _request(messages: _Messages, vault: Vault, options: dict[str, Any]) -> list[MessageParam]:
    check_extra_body(options, "messages", "system")
    system = options.get("system")
    if isinstance(system, Iterable):
        options["system"] = _protect_content(system, vault)
    request = []
    for message in messages:
        data = record(message)
        data["content"] = _protect_content(data["content"], vault)
        request.append(cast(MessageParam, data))
    return request


def _restore_response(message: Message, vault: Vault) -> Message:
    for block in message.content:
        if block.type == "text":
            block.text = restore(block.text, vault)
        elif block.type in {"tool_use", "server_tool_use"}:
            block.input = restore_values(block.input, vault)
    return message


class _RestoreEvents:
    def __init__(self, vault: Vault) -> None:
        self.vault = vault
        self.text: dict[int, StreamingRestorer] = {}
        self.arguments: dict[int, JsonFragments] = {}
        self.stopped = False

    def __call__(self, event: RawMessageStreamEvent) -> Iterable[RawMessageStreamEvent]:
        if event.type == "message_start":
            _restore_response(event.message, self.vault)
        elif event.type == "content_block_start":
            block = event.content_block
            if block.type == "text":
                self.text[event.index] = text = StreamingRestorer(self.vault)
                block.text = text.feed(block.text)
            elif block.type in {"tool_use", "server_tool_use"}:
                block.input = restore_values(block.input, self.vault)
        elif event.type == "content_block_delta":
            if event.delta.type == "text_delta":
                event.delta.text = self.text[event.index].feed(event.delta.text)
            elif event.delta.type == "input_json_delta":
                if event.index not in self.arguments:
                    self.arguments[event.index] = JsonFragments()
                self.arguments[event.index].add(event.delta.partial_json)
                return
        elif event.type == "content_block_stop":
            text_stream = self.text.pop(event.index, None)
            if text_stream is not None and (tail := text_stream.finish()):
                yield RawContentBlockDeltaEvent(
                    type="content_block_delta",
                    index=event.index,
                    delta=TextDelta(type="text_delta", text=tail),
                )
            arguments = self.arguments.pop(event.index, None)
            if arguments is not None:
                yield RawContentBlockDeltaEvent(
                    type="content_block_delta",
                    index=event.index,
                    delta=InputJSONDelta(
                        type="input_json_delta",
                        partial_json=arguments.finish(self.vault),
                    ),
                )
        elif event.type == "message_stop":
            self.stopped = True
        yield event

    def finish(self) -> None:
        if not self.stopped or self.text or self.arguments:
            raise ValueError("message stream ended before completion")


class _MessagesResource:
    def __init__(self, client: Anthropic, vault: Vault) -> None:
        self._resource = client.messages
        self._vault = vault

    @overload
    def create(
        self, *, messages: _Messages, stream: Literal[False] = False, **kwargs: Any
    ) -> Message: ...
    @overload
    def create(
        self, *, messages: _Messages, stream: Literal[True], **kwargs: Any
    ) -> RestoredStream[RawMessageStreamEvent]: ...
    @overload
    def create(
        self, *, messages: _Messages, stream: bool, **kwargs: Any
    ) -> Message | RestoredStream[RawMessageStreamEvent]: ...

    def create(
        self, *, messages: _Messages, stream: bool = False, **kwargs: Any
    ) -> Message | RestoredStream[RawMessageStreamEvent]:
        request = _request(messages, self._vault, kwargs)
        if stream:
            source = self._resource.create(messages=request, stream=True, **kwargs)
            events = _RestoreEvents(self._vault)
            return RestoredStream(source, events, events.finish)
        response = self._resource.create(messages=request, stream=False, **kwargs)
        return _restore_response(response, self._vault)


class _AsyncMessagesResource:
    def __init__(self, client: AsyncAnthropic, vault: Vault) -> None:
        self._resource = client.messages
        self._vault = vault

    @overload
    async def create(
        self, *, messages: _Messages, stream: Literal[False] = False, **kwargs: Any
    ) -> Message: ...
    @overload
    async def create(
        self, *, messages: _Messages, stream: Literal[True], **kwargs: Any
    ) -> AsyncRestoredStream[RawMessageStreamEvent]: ...
    @overload
    async def create(
        self, *, messages: _Messages, stream: bool, **kwargs: Any
    ) -> Message | AsyncRestoredStream[RawMessageStreamEvent]: ...

    async def create(
        self, *, messages: _Messages, stream: bool = False, **kwargs: Any
    ) -> Message | AsyncRestoredStream[RawMessageStreamEvent]:
        request = _request(messages, self._vault, kwargs)
        if stream:
            source = await self._resource.create(messages=request, stream=True, **kwargs)
            events = _RestoreEvents(self._vault)
            return AsyncRestoredStream(source, events, events.finish)
        response = await self._resource.create(messages=request, stream=False, **kwargs)
        return _restore_response(response, self._vault)


class VeladoAnthropic:
    """Wrap an existing Anthropic client. Its owner remains responsible for closing it."""

    def __init__(self, client: Anthropic, vault: Vault) -> None:
        self.messages = _MessagesResource(client, vault)


class AsyncVeladoAnthropic:
    """Wrap an existing AsyncAnthropic client with an asynchronous create method."""

    def __init__(self, client: AsyncAnthropic, vault: Vault) -> None:
        self.messages = _AsyncMessagesResource(client, vault)
