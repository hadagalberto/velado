"""Pseudonymise Chat Completions for installed OpenAI SDK clients."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, cast, overload

from openai import AsyncOpenAI, OpenAI
from openai.types.chat import ChatCompletion, ChatCompletionChunk, ChatCompletionMessageParam
from openai.types.chat.chat_completion_chunk import (
    ChoiceDelta,
    ChoiceDeltaFunctionCall,
    ChoiceDeltaToolCall,
    ChoiceDeltaToolCallFunction,
)
from pydantic import BaseModel

from velado import StreamingRestorer, Vault, restore

from ._shared import (
    AsyncRestoredStream,
    JsonFragments,
    RestoredStream,
    check_extra_body,
    protect_json,
    record,
    restore_json,
)

_Messages = Iterable[Mapping[str, Any] | BaseModel]
_TEXT_FIELDS = ("content", "refusal")


def _protect_message(message: Mapping[str, Any] | BaseModel, vault: Vault) -> dict[str, Any]:
    data = record(message)
    for key in _TEXT_FIELDS:
        content = data.get(key)
        if isinstance(content, str):
            data[key] = protect_json(content, vault)
        elif key == "content" and content is not None:
            parts = []
            for part in content:
                block = record(part)
                kind = block.get("type")
                if kind in {"text", "refusal"} and isinstance(block.get(kind), str):
                    block[kind] = protect_json(block[kind], vault)
                parts.append(block)
            data[key] = parts

    def protect_call(call: dict[str, Any]) -> dict[str, Any]:
        return {**call, "arguments": protect_json(call["arguments"], vault, required=True)}

    if data.get("function_call") is not None:
        data["function_call"] = protect_call(record(data["function_call"]))
    if data.get("tool_calls") is not None:
        calls = []
        for item in data["tool_calls"]:
            tool = record(item)
            if tool.get("type") == "function":
                tool["function"] = protect_call(record(tool["function"]))
            elif tool.get("type") == "custom":
                custom = record(tool["custom"])
                custom["input"] = protect_json(custom["input"], vault)
                tool["custom"] = custom
            calls.append(tool)
        data["tool_calls"] = calls
    return data


def _request(
    messages: _Messages, vault: Vault, options: Mapping[str, Any]
) -> list[ChatCompletionMessageParam]:
    check_extra_body(options, "messages")
    return cast(
        list[ChatCompletionMessageParam], [_protect_message(msg, vault) for msg in messages]
    )


def _restore_response(response: ChatCompletion, vault: Vault) -> ChatCompletion:
    for choice in response.choices:
        msg = choice.message
        if msg.content is not None:
            msg.content = restore(msg.content, vault)
        if msg.refusal is not None:
            msg.refusal = restore(msg.refusal, vault)
        if msg.function_call is not None:
            msg.function_call.arguments = restore_json(msg.function_call.arguments, vault)
        for call in msg.tool_calls or ():
            if call.type == "function":
                call.function.arguments = restore_json(call.function.arguments, vault)
            elif call.type == "custom":
                call.custom.input = restore(call.custom.input, vault)
    return response


@dataclass
class _ChoiceState:
    text: dict[str, StreamingRestorer] = field(default_factory=dict)
    arguments: dict[int, JsonFragments] = field(default_factory=dict)
    legacy: JsonFragments = field(default_factory=JsonFragments)


class _RestoreChunks:
    def __init__(self, vault: Vault) -> None:
        self.vault = vault
        self.choices: dict[int, _ChoiceState] = {}
        self.finished: set[int] = set()

    def __call__(self, chunk: ChatCompletionChunk) -> Iterable[ChatCompletionChunk]:
        for choice in chunk.choices:
            # Azure's content filter sends chunks without a delta, even after the finish.
            if getattr(choice, "delta", None) is None:
                if choice.finish_reason is None:
                    continue
                choice.delta = ChoiceDelta()
            if choice.index not in self.choices:
                self.choices[choice.index] = _ChoiceState()
            state = self.choices[choice.index]
            delta = choice.delta
            done = choice.finish_reason is not None or choice.index in self.finished
            for key in _TEXT_FIELDS:
                content = getattr(delta, key)
                if content is not None and key not in state.text:
                    state.text[key] = StreamingRestorer(self.vault)
                if key in state.text:
                    text = state.text[key]
                    if content is not None:
                        setattr(delta, key, text.feed(content))
                    if done and (tail := text.finish()):
                        setattr(delta, key, (getattr(delta, key) or "") + tail)

            legacy = delta.function_call
            if legacy is not None and legacy.arguments is not None:
                legacy.arguments = state.legacy.add(legacy.arguments)
            if done and state.legacy.parts:
                delta.function_call = legacy or ChoiceDeltaFunctionCall()
                delta.function_call.arguments = state.legacy.finish(self.vault)

            tools = {tool.index: tool for tool in delta.tool_calls or ()}
            for index, tool in tools.items():
                if tool.function is not None and tool.function.arguments is not None:
                    if index not in state.arguments:
                        state.arguments[index] = JsonFragments()
                    tool.function.arguments = state.arguments[index].add(tool.function.arguments)
            if done:
                for index, arguments in state.arguments.items():
                    if index not in tools:
                        tools[index] = ChoiceDeltaToolCall(index=index)
                    tool = tools[index]
                    tool.function = tool.function or ChoiceDeltaToolCallFunction()
                    tool.function.arguments = arguments.finish(self.vault)
                if state.arguments:
                    delta.tool_calls = list(tools.values())
                del self.choices[choice.index]
                self.finished.add(choice.index)
        yield chunk

    def finish(self) -> None:
        if self.choices:
            raise ValueError("chat completion stream ended before a choice finished")


class _Completions:
    def __init__(self, client: OpenAI, vault: Vault) -> None:
        self._resource = client.chat.completions
        self._vault = vault

    @overload
    def create(
        self, *, messages: _Messages, stream: Literal[False] = False, **kwargs: Any
    ) -> ChatCompletion: ...
    @overload
    def create(
        self, *, messages: _Messages, stream: Literal[True], **kwargs: Any
    ) -> RestoredStream[ChatCompletionChunk]: ...
    @overload
    def create(
        self, *, messages: _Messages, stream: bool, **kwargs: Any
    ) -> ChatCompletion | RestoredStream[ChatCompletionChunk]: ...

    def create(
        self, *, messages: _Messages, stream: bool = False, **kwargs: Any
    ) -> ChatCompletion | RestoredStream[ChatCompletionChunk]:
        request = _request(messages, self._vault, kwargs)
        if stream:
            source = self._resource.create(messages=request, stream=True, **kwargs)
            chunks = _RestoreChunks(self._vault)
            return RestoredStream(source, chunks, chunks.finish)
        response = self._resource.create(messages=request, stream=False, **kwargs)
        return _restore_response(response, self._vault)


class _AsyncCompletions:
    def __init__(self, client: AsyncOpenAI, vault: Vault) -> None:
        self._resource = client.chat.completions
        self._vault = vault

    @overload
    async def create(
        self, *, messages: _Messages, stream: Literal[False] = False, **kwargs: Any
    ) -> ChatCompletion: ...
    @overload
    async def create(
        self, *, messages: _Messages, stream: Literal[True], **kwargs: Any
    ) -> AsyncRestoredStream[ChatCompletionChunk]: ...
    @overload
    async def create(
        self, *, messages: _Messages, stream: bool, **kwargs: Any
    ) -> ChatCompletion | AsyncRestoredStream[ChatCompletionChunk]: ...

    async def create(
        self, *, messages: _Messages, stream: bool = False, **kwargs: Any
    ) -> ChatCompletion | AsyncRestoredStream[ChatCompletionChunk]:
        request = _request(messages, self._vault, kwargs)
        if stream:
            source = await self._resource.create(messages=request, stream=True, **kwargs)
            chunks = _RestoreChunks(self._vault)
            return AsyncRestoredStream(source, chunks, chunks.finish)
        response = await self._resource.create(messages=request, stream=False, **kwargs)
        return _restore_response(response, self._vault)


@dataclass(frozen=True)
class _Chat:
    completions: _Completions


@dataclass(frozen=True)
class _AsyncChat:
    completions: _AsyncCompletions


class VeladoOpenAI:
    """Wrap an existing OpenAI client. Its owner remains responsible for closing it."""

    def __init__(self, client: OpenAI, vault: Vault) -> None:
        self.chat = _Chat(_Completions(client, vault))


class AsyncVeladoOpenAI:
    """Wrap an existing AsyncOpenAI client with an asynchronous create method."""

    def __init__(self, client: AsyncOpenAI, vault: Vault) -> None:
        self.chat = _AsyncChat(_AsyncCompletions(client, vault))
