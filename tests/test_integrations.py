import asyncio
import json
from collections.abc import AsyncIterator, Iterator
from typing import Any

import anthropic
import httpx
import openai
import pytest

from velado import SessionVault
from velado.integrations.anthropic import AsyncVeladoAnthropic, VeladoAnthropic
from velado.integrations.openai import AsyncVeladoOpenAI, VeladoOpenAI

# The official API references define the wire fields and event order.
# https://developers.openai.com/api/reference/resources/chat
# https://platform.claude.com/docs/en/build-with-claude/streaming
# https://platform.claude.com/docs/en/agents-and-tools/tool-use/handle-tool-calls
# RFC 5321 quoted local parts permit this synthetic address (example.com is reserved).
# Recovering it inside a JSON string requires escaping both quotation marks.
EMAIL = '"synthetic probe"@example.com'
ALIAS = "<<EMAIL_1>>"
KEY = "mock" + "-credential"


def _sse(records: list[dict[str, Any]], *, claude: bool) -> bytes:
    stream = "".join(
        (f"event: {event['type']}\n" if claude else "") + f"data: {json.dumps(event)}\n\n"
        for event in records
    )
    return (stream if claude else stream + "data: [DONE]\n\n").encode()


class _Body(httpx.SyncByteStream, httpx.AsyncByteStream):
    def __init__(self, body: bytes) -> None:
        self.body = body
        self.closed = False

    def __iter__(self) -> Iterator[bytes]:
        yield self.body

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield self.body

    def close(self) -> None:
        self.closed = True

    async def aclose(self) -> None:
        self.closed = True


def _openai_response(content: str | None, arguments: str) -> dict[str, Any]:
    return {
        "id": "completion",
        "object": "chat.completion",
        "created": 0,
        "model": "synthetic",
        "choices": [
            {
                "index": 0,
                "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "content": content,
                    "tool_calls": [
                        {
                            "type": "function",
                            "id": "call_0",
                            "function": {"name": "lookup", "arguments": arguments},
                        }
                    ],
                },
            }
        ],
    }


def _openai_chunk(
    *choices: tuple[int, dict[str, Any], str | None],
) -> dict[str, Any]:
    return {
        "id": "completion",
        "object": "chat.completion.chunk",
        "created": 0,
        "model": "synthetic",
        "choices": [
            {"index": index, "delta": delta, "finish_reason": finish}
            for index, delta, finish in choices
        ],
    }


def _tool_delta(index: int, arguments: str, *, first: bool = False) -> dict[str, Any]:
    function = {"arguments": arguments}
    call: dict[str, Any] = {"index": index, "function": function}
    if first:
        function["name"] = "lookup"
        call.update(type="function", id=f"call_{index}")
    return call


def _claude_response(content: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "id": "message",
        "type": "message",
        "role": "assistant",
        "model": "synthetic",
        "stop_reason": "tool_use",
        "stop_sequence": None,
        "content": content,
        "usage": {"input_tokens": 3, "output_tokens": 4},
    }


class _Provider:
    def __init__(self, claude: bool, streaming: bool) -> None:
        self.claude = claude
        self.streaming = streaming
        self.requests: list[dict[str, Any]] = []
        self.body: _Body | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == ("/v1/messages" if self.claude else "/v1/chat/completions")
        payload = json.loads(request.content)
        self.requests.append(payload)
        # The original is JSON-escaped on the wire, so inspect the decoded payload.
        assert EMAIL not in repr(payload)
        if len(self.requests) == 2:
            return httpx.Response(
                200,
                json=_claude_response([]) if self.claude else _openai_response(None, "{}"),
            )
        if not self.streaming:
            return httpx.Response(
                200,
                json=(
                    _claude_response(
                        [
                            {"type": "text", "text": f"Retorno {ALIAS.lower()}."},
                            {
                                "type": "tool_use",
                                "id": "call_0",
                                "name": "lookup",
                                "input": {"email": [ALIAS], ALIAS: True},
                            },
                        ]
                    )
                    if self.claude
                    else _openai_response(
                        f"Retorno {ALIAS.lower()}.", json.dumps({"email": [ALIAS], ALIAS: True})
                    )
                ),
            )
        self.body = _Body(_sse(self._events(), claude=self.claude))
        return httpx.Response(200, stream=self.body, headers={"content-type": "text/event-stream"})

    def _events(self) -> list[dict[str, Any]]:
        if not self.claude:
            return [
                _openai_chunk(
                    (0, {"role": "assistant", "content": "Retorno <<EMA"}, None),
                    (1, {"role": "assistant", "content": "Outro <<EM"}, None),
                ),
                _openai_chunk(
                    (
                        0,
                        {
                            "content": "IL_1>>.",
                            "tool_calls": [
                                _tool_delta(0, '{"email":["<<EMA', first=True),
                                _tool_delta(1, '{"n":', first=True),
                            ],
                        },
                        None,
                    ),
                    (1, {"content": "AIL_1>>!"}, "stop"),
                ),
                _openai_chunk(
                    (
                        0,
                        {
                            "tool_calls": [
                                _tool_delta(1, "12}"),
                                _tool_delta(0, 'IL_1>>"],"<<EMAIL_1>>":true}'),
                            ]
                        },
                        None,
                    )
                ),
                _openai_chunk((0, {}, "tool_calls")),
                {
                    **_openai_chunk(),
                    "usage": {
                        "prompt_tokens": 3,
                        "completion_tokens": 4,
                        "total_tokens": 7,
                    },
                },
            ]
        initial = {**_claude_response([]), "stop_reason": None}
        return [
            {"type": "message_start", "message": initial},
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "text", "text": ""},
            },
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": "Retorno <<EMA"},
            },
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": "IL_1>>."},
            },
            {"type": "content_block_stop", "index": 0},
            {
                "type": "content_block_start",
                "index": 1,
                "content_block": {
                    "type": "tool_use",
                    "id": "call_0",
                    "name": "lookup",
                    "input": {},
                },
            },
            {
                "type": "content_block_delta",
                "index": 1,
                "delta": {"type": "input_json_delta", "partial_json": '{"email":["<<EMA'},
            },
            {
                "type": "content_block_delta",
                "index": 1,
                "delta": {
                    "type": "input_json_delta",
                    "partial_json": 'IL_1>>"],"<<EMAIL_1>>":true}',
                },
            },
            {"type": "content_block_stop", "index": 1},
            {
                "type": "message_delta",
                "delta": {"stop_reason": "tool_use", "stop_sequence": None},
                "usage": {"output_tokens": 4},
            },
            {"type": "message_stop"},
        ]


def _messages(claude: bool) -> list[dict[str, Any]]:
    if claude:
        return [
            {"role": "user", "content": [{"type": "text", "text": EMAIL}]},
            {
                "role": "assistant",
                "content": [
                    {
                        "type": "tool_use",
                        "id": "prior",
                        "name": "lookup",
                        "input": {"email": [EMAIL]},
                    },
                ],
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "prior",
                        "content": [{"type": "text", "text": EMAIL}],
                    },
                ],
            },
        ]
    return [
        {"role": "user", "content": [{"type": "text", "text": EMAIL}]},
        {
            "role": "assistant",
            "tool_calls": [
                {
                    "id": "prior",
                    "type": "function",
                    "function": {"name": "lookup", "arguments": json.dumps({"email": [EMAIL]})},
                },
            ],
        },
        {"role": "tool", "tool_call_id": "prior", "content": json.dumps({"email": EMAIL})},
    ]


def _check_request(provider: _Provider) -> None:
    messages = provider.requests[0]["messages"]
    assert messages[0]["content"][0]["text"] == ALIAS
    if provider.claude:
        assert provider.requests[0]["system"][0]["text"] == ALIAS
        call = messages[1]["content"][0]
        assert call["input"] == {"email": [ALIAS]} and call["id"] == "prior"
        result = messages[2]["content"][0]
        assert result["content"][0]["text"] == ALIAS and result["tool_use_id"] == "prior"
    else:
        call = messages[1]["tool_calls"][0]
        assert json.loads(call["function"]["arguments"]) == {"email": [ALIAS]}
        assert call["id"] == messages[2]["tool_call_id"] == "prior"
        assert json.loads(messages[2]["content"]) == {"email": ALIAS}


def _check_stream(events: list[Any], claude: bool) -> None:
    if claude:
        text = []
        arguments = []
        for event in events:
            if event.type == "content_block_delta":
                if event.delta.type == "text_delta":
                    text.append(event.delta.text)
                elif event.delta.type == "input_json_delta":
                    arguments.append(event.delta.partial_json)
            if event.type == "content_block_stop" and event.index == 1:
                assert json.loads("".join(arguments)) == {"email": [EMAIL], ALIAS: True}
        assert text[0] == "Retorno "
        assert "".join(text) == f"Retorno {EMAIL}."
        assert events[-1].type == "message_stop"
    else:
        content: dict[int, str] = {}
        arguments_by_index: dict[int, str] = {}
        for event in events:
            for choice in event.choices:
                content[choice.index] = content.get(choice.index, "") + (choice.delta.content or "")
                for tool in choice.delta.tool_calls or []:
                    arguments_by_index[tool.index] = arguments_by_index.get(tool.index, "") + (
                        tool.function.arguments or ""
                    )
                if choice.finish_reason == "tool_calls":
                    assert json.loads(arguments_by_index[0]) == {"email": [EMAIL], ALIAS: True}
                    assert json.loads(arguments_by_index[1]) == {"n": 12}
        assert events[0].choices[0].delta.content == "Retorno "
        assert content == {0: f"Retorno {EMAIL}.", 1: f"Outro {EMAIL}!"}
        assert events[-1].usage.total_tokens == 7


@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize("claude", [False, True], ids=["openai", "anthropic"])
@pytest.mark.parametrize("asynchronous", [False, True], ids=["sync", "async"])
def test_mock_sdk_round_trip(claude: bool, streaming: bool, asynchronous: bool) -> None:
    provider = _Provider(claude, streaming)
    transport = httpx.MockTransport(provider)
    messages = _messages(claude)
    options: dict[str, Any] = {"model": "synthetic", "messages": messages, "stream": streaming}
    if claude:
        options.update(max_tokens=64, system=[{"type": "text", "text": EMAIL}])

    def follow_up(response: Any) -> dict[str, Any]:
        if claude:
            assert isinstance(response, anthropic.types.Message)
            text, tool = response.content
            assert text.type == "text" and tool.type == "tool_use"
            assert text.text == f"Retorno {EMAIL}."
            assert tool.input == {"email": [EMAIL], ALIAS: True}
            history = [{"role": "assistant", "content": [text, tool]}]
            return {"messages": history, "model": "synthetic", "max_tokens": 64}
        assert isinstance(response, openai.types.chat.ChatCompletion)
        message = response.choices[0].message
        assert message.content == f"Retorno {EMAIL}."
        assert message.tool_calls
        first = message.tool_calls[0]
        assert first.type == "function"
        assert json.loads(first.function.arguments) == {"email": [EMAIL], ALIAS: True}
        return {"messages": [message], "model": "synthetic"}

    def sync() -> None:
        with httpx.Client(transport=transport) as http:
            vault = SessionVault()
            create = (
                VeladoAnthropic(
                    anthropic.Anthropic(api_key=KEY, http_client=http), vault
                ).messages.create
                if claude
                else VeladoOpenAI(
                    openai.OpenAI(api_key=KEY, http_client=http), vault
                ).chat.completions.create
            )
            response = create(**options)
            if streaming:
                with response as events:
                    _check_stream(list(events), claude)
            else:
                create(**follow_up(response))

    async def run_async() -> None:
        async with httpx.AsyncClient(transport=transport) as http:
            vault = SessionVault()
            create = (
                AsyncVeladoAnthropic(
                    anthropic.AsyncAnthropic(api_key=KEY, http_client=http), vault
                ).messages.create
                if claude
                else AsyncVeladoOpenAI(
                    openai.AsyncOpenAI(api_key=KEY, http_client=http), vault
                ).chat.completions.create
            )
            response = await create(**options)
            if streaming:
                async with response as events:
                    _check_stream([event async for event in events], claude)
            else:
                await create(**follow_up(response))

    asyncio.run(run_async()) if asynchronous else sync()
    _check_request(provider)
    assert messages == _messages(claude)
    if provider.body is not None:
        assert provider.body.closed


def test_request_overrides_and_invalid_tool_json_never_reach_transport() -> None:
    def forbidden(_: httpx.Request) -> httpx.Response:
        pytest.fail("unexpected provider request")

    with httpx.Client(transport=httpx.MockTransport(forbidden)) as http:
        create = VeladoOpenAI(
            openai.OpenAI(api_key=KEY, http_client=http), SessionVault()
        ).chat.completions.create
        with pytest.raises(ValueError, match="extra_body"):
            create(model="synthetic", messages=[], extra_body={"messages": _messages(False)})
        messages = _messages(False)
        messages[1]["tool_calls"][0]["function"]["arguments"] = '{"email": ' + EMAIL
        with pytest.raises(ValueError, match="JSON") as error:
            create(model="synthetic", messages=messages)
        assert EMAIL not in str(error.value)
        messages[1]["tool_calls"][0]["function"]["arguments"] = '{"cpf": 12345678909}'
        with pytest.raises(ValueError, match="numeric"):
            create(model="synthetic", messages=messages)
        messages[1]["tool_calls"][0]["function"]["arguments"] = json.dumps({EMAIL: True})
        with pytest.raises(ValueError, match="JSON object key"):
            create(model="synthetic", messages=messages)


def test_anthropic_extra_body_and_non_json_tool_inputs_fail_closed() -> None:
    from pydantic import BaseModel

    class Payload(BaseModel):
        email: str

    def forbidden(_: httpx.Request) -> httpx.Response:
        pytest.fail("unexpected provider request")

    with httpx.Client(transport=httpx.MockTransport(forbidden)) as http:
        create = VeladoAnthropic(
            anthropic.Anthropic(api_key=KEY, http_client=http), SessionVault()
        ).messages.create
        with pytest.raises(ValueError, match="extra_body"):
            create(model="synthetic", max_tokens=64, messages=[], extra_body={"system": EMAIL})
        messages = _messages(True)
        messages[1]["content"][0]["input"] = {"payload": Payload(email=EMAIL)}
        with pytest.raises(ValueError, match="JSON value"):
            create(model="synthetic", max_tokens=64, messages=messages)


@pytest.mark.parametrize("action", ["abandon", "truncate", "oversize"])
@pytest.mark.parametrize("claude", [False, True], ids=["openai", "anthropic"])
def test_stream_cleanup_and_argument_bound(claude: bool, action: str) -> None:
    provider = _Provider(claude, True)
    raw = provider._events()
    if claude:
        events = raw[:3] if action != "oversize" else raw[:7]
        if action == "oversize":
            events[-1]["delta"]["partial_json"] = "x" * (1_048_576 + 1)
    else:
        events = raw[:1] if action != "oversize" else raw[:2]
        if action == "oversize":
            events[-1]["choices"][0]["delta"]["tool_calls"][0]["function"]["arguments"] = "x" * (
                1_048_576 + 1
            )
    body = _Body(_sse(events, claude=claude))

    def respond(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=body, headers={"content-type": "text/event-stream"})

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        vault = SessionVault()
        if claude:
            result: Any = VeladoAnthropic(
                anthropic.Anthropic(api_key=KEY, http_client=http), vault
            ).messages.create(
                model="synthetic", max_tokens=64, messages=_messages(True), stream=True
            )
        else:
            result = VeladoOpenAI(
                openai.OpenAI(api_key=KEY, http_client=http), vault
            ).chat.completions.create(model="synthetic", messages=_messages(False), stream=True)

        with result as stream:
            event = next(stream)
            if action != "abandon":
                pattern = "ended before" if action == "truncate" else "size limit"
                with pytest.raises(ValueError, match=pattern):
                    list(stream)
            else:
                assert not body.closed
            assert "<<EMA" not in str(event)
        assert body.closed


@pytest.mark.parametrize("delta", [{}, None, "absent"], ids=["empty", "null", "absent"])
def test_annotation_chunk_after_the_finish_reason_does_not_break_the_stream(delta: Any) -> None:
    # Azure OpenAI's asynchronous content filter sends annotations for a choice
    # after its last text, with a null finish_reason and no content.
    # https://learn.microsoft.com/azure/foundry/openai/concepts/content-streaming
    annotation = _openai_chunk((0, {}, None))
    annotation["choices"][0]["content_filter_offsets"] = {"start_offset": 0, "end_offset": 9}
    if delta == "absent":
        del annotation["choices"][0]["delta"]
    else:
        annotation["choices"][0]["delta"] = delta
    body = _sse(
        [
            _openai_chunk((0, {"role": "assistant", "content": ALIAS[:5]}, None)),
            _openai_chunk((0, {"content": ALIAS[5:]}, "stop")),
            annotation,
        ],
        claude=False,
    )

    def provider(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body)

    with httpx.Client(transport=httpx.MockTransport(provider)) as http:
        client = VeladoOpenAI(openai.OpenAI(api_key=KEY, http_client=http), SessionVault())
        with client.chat.completions.create(
            model="synthetic", messages=[{"role": "user", "content": EMAIL}], stream=True
        ) as stream:
            chunks = list(stream)
    assert len(chunks) == 3
    text = "".join(chunk.choices[0].delta.content or "" for chunk in chunks[:2])
    assert text == EMAIL


def test_filtered_choice_without_a_delta_releases_the_held_text() -> None:
    # The same page shows a blocked stream ending in a chunk with finish_reason
    # "content_filter" and no delta. The partial token before it is plain text.
    blocked = _openai_chunk((0, {}, "content_filter"))
    del blocked["choices"][0]["delta"]
    body = _sse([_openai_chunk((0, {"content": "Oi <<EMA"}, None)), blocked], claude=False)

    def provider(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body)

    with httpx.Client(transport=httpx.MockTransport(provider)) as http:
        client = VeladoOpenAI(openai.OpenAI(api_key=KEY, http_client=http), SessionVault())
        with client.chat.completions.create(
            model="synthetic", messages=[{"role": "user", "content": EMAIL}], stream=True
        ) as stream:
            chunks = list(stream)
    assert [chunk.choices[0].delta.content for chunk in chunks] == ["Oi ", "<<EMA"]
    assert chunks[-1].choices[0].finish_reason == "content_filter"


def test_invalid_tool_json_error_does_not_carry_the_document() -> None:
    # JSONDecodeError.doc holds the whole input, and error trackers follow __context__.
    message = {
        "role": "assistant",
        "tool_calls": [
            {
                "id": "call",
                "type": "function",
                "function": {"name": "lookup", "arguments": '{"email": ' + EMAIL},
            }
        ],
    }
    client = VeladoOpenAI(openai.OpenAI(api_key=KEY), SessionVault())
    with pytest.raises(ValueError, match="valid JSON") as error:
        client.chat.completions.create(model="synthetic", messages=[message])
    assert error.value.__context__ is None and error.value.__cause__ is None
