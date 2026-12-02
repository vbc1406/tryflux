"""GPT-5.6 / 6.x tool requests go to /v1/responses and come back as chat completions."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from flux_os import Catalog, FluxOS
from flux_os.server import create_app

MODEL = "gpt-6-luna"
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "weather",
            "parameters": {"type": "object", "properties": {"city": {"type": "string"}}},
        },
    }
]
ASK = [{"role": "system", "content": "be brief"}, {"role": "user", "content": "Weather in Paris?"}]


def _sse(events: list[dict[str, Any]]) -> str:
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)


class FakeOpenAI:
    """/v1/responses answers a function call, then text once a function_call_output arrives.
    /v1/chat/completions refuses tools the way OpenAI does for these models."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.calls.append((request.url.path, body))
        if request.url.path.endswith("/chat/completions"):
            if body.get("tools"):
                msg = "Function tools with reasoning_effort are not supported. use /v1/responses"
                return httpx.Response(400, json={"error": {"message": msg}})
            return httpx.Response(
                200,
                json={
                    "id": "c",
                    "object": "chat.completion",
                    "created": 0,
                    "model": body["model"],
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "plain"},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                },
            )
        done = any(i.get("type") == "function_call_output" for i in body["input"])
        usage = {"input_tokens": 20, "output_tokens": 7, "total_tokens": 27}
        if done:
            output = [
                {"type": "reasoning", "id": "rs_1", "summary": []},
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "18C, sunny"}],
                },
            ]
        else:
            output = [
                {"type": "reasoning", "id": "rs_1", "summary": []},
                {
                    "type": "function_call",
                    "id": "fc_1",
                    "call_id": "call_abc",
                    "name": "get_weather",
                    "arguments": '{"city":"Paris"}',
                },
            ]
        resp = {"id": "resp_1", "created_at": 1, "status": "completed", "output": output, "usage": usage}
        if not body.get("stream"):
            return httpx.Response(200, json=resp)
        events: list[dict[str, Any]] = [{"type": "response.created", "response": {**resp, "output": []}}]
        for idx, item in enumerate(output):
            if item["type"] == "function_call":
                events.append(
                    {
                        "type": "response.output_item.added",
                        "output_index": idx,
                        "item": {**item, "arguments": ""},
                    }
                )
                events.append(
                    {
                        "type": "response.function_call_arguments.delta",
                        "output_index": idx,
                        "delta": '{"city":',
                    }
                )
                events.append(
                    {
                        "type": "response.function_call_arguments.delta",
                        "output_index": idx,
                        "delta": '"Paris"}',
                    }
                )
            elif item["type"] == "message":
                events.append({"type": "response.output_text.delta", "output_index": idx, "delta": "18C, "})
                events.append({"type": "response.output_text.delta", "output_index": idx, "delta": "sunny"})
        events.append({"type": "response.completed", "response": resp})
        return httpx.Response(200, content=_sse(events))


@pytest.fixture
def oai() -> FakeOpenAI:
    return FakeOpenAI()


@pytest.fixture
def http(keys: None, oai: FakeOpenAI) -> httpx.AsyncClient:
    flux = FluxOS(catalog=Catalog.load(), transport=httpx.MockTransport(oai.handler))
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(flux, api_key="", local_only=True)),
        base_url="http://localhost",
    )


async def test_tool_loop_runs_over_the_responses_api(http: httpx.AsyncClient, oai: FakeOpenAI) -> None:
    r = await http.post(
        "/v1/chat/completions", json={"model": MODEL, "messages": ASK, "tools": TOOLS, "max_tokens": 500}
    )
    assert r.status_code == 200, r.text
    first = r.json()
    path, sent = oai.calls[-1]
    assert path.endswith("/v1/responses")
    assert sent["store"] is False and sent["instructions"] == "be brief"
    assert sent["tools"][0] == {
        "type": "function",
        "name": "get_weather",
        "description": "weather",
        "parameters": TOOLS[0]["function"]["parameters"],
    }
    assert sent["max_output_tokens"] == 500 and "temperature" not in sent
    choice = first["choices"][0]
    assert choice["finish_reason"] == "tool_calls"
    call = choice["message"]["tool_calls"][0]
    assert call["id"] == "call_abc" and call["function"]["arguments"] == '{"city":"Paris"}'
    assert first["usage"]["prompt_tokens"] == 20 and first["model"] == MODEL

    messages = ASK + [choice["message"], {"role": "tool", "tool_call_id": "call_abc", "content": "18C sunny"}]
    r = await http.post("/v1/chat/completions", json={"model": MODEL, "messages": messages, "tools": TOOLS})
    assert r.json()["choices"][0]["message"]["content"] == "18C, sunny"
    _, sent = oai.calls[-1]
    kinds = [i.get("type") or i.get("role") for i in sent["input"]]
    assert kinds == ["user", "function_call", "function_call_output"]
    assert sent["input"][1]["call_id"] == sent["input"][2]["call_id"] == "call_abc"


async def test_streamed_tool_call_over_the_responses_api(http: httpx.AsyncClient, oai: FakeOpenAI) -> None:
    body = {
        "model": MODEL,
        "messages": ASK,
        "tools": TOOLS,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    names, args, finish, usage = "", "", None, None
    async with http.stream("POST", "/v1/chat/completions", json=body) as r:
        async for line in r.aiter_lines():
            if not line.startswith("data:") or line.endswith("[DONE]"):
                continue
            chunk = json.loads(line[5:])
            usage = chunk.get("usage") or usage
            for c in chunk.get("choices") or []:
                finish = c.get("finish_reason") or finish
                for tc in (c.get("delta") or {}).get("tool_calls") or []:
                    assert tc["index"] == 0
                    names += (tc.get("function") or {}).get("name") or ""
                    args += (tc.get("function") or {}).get("arguments") or ""
    assert names == "get_weather" and json.loads(args) == {"city": "Paris"}
    assert finish == "tool_calls" and usage["completion_tokens"] == 7


async def test_requests_without_tools_stay_on_chat_completions(
    http: httpx.AsyncClient, oai: FakeOpenAI
) -> None:
    r = await http.post("/v1/chat/completions", json={"model": MODEL, "messages": ASK})
    assert r.status_code == 200 and oai.calls[-1][0].endswith("/chat/completions")


def test_gpt_6_models_are_tool_capable_via_responses() -> None:
    catalog = Catalog.load()
    for model_id in ("gpt-6-luna", "gpt-6.1-terra", "gpt-6.2-sol", "gpt-6.2-astra"):
        m = catalog.get(model_id)
        assert m is not None and m.tools and m.tools_api == "responses", model_id
    assert catalog.get("gpt-5.5").tools_api == "chat"


def test_json_schema_and_tool_choice_translate() -> None:
    from flux_os.translate import chat_to_openai_responses

    body = chat_to_openai_responses(
        {
            "messages": [{"role": "user", "content": [{"type": "text", "text": "hi"}]}],
            "tools": TOOLS,
            "tool_choice": {"type": "function", "function": {"name": "get_weather"}},
            "parallel_tool_calls": False,
            "reasoning_effort": "low",
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "w", "schema": {"type": "object"}, "strict": True},
            },
        },
        "gpt-6-luna",
        128000,
    )
    assert body["tool_choice"] == {"type": "function", "name": "get_weather"}
    assert body["parallel_tool_calls"] is False and body["reasoning"] == {"effort": "low"}
    assert body["text"]["format"] == {
        "type": "json_schema",
        "name": "w",
        "schema": {"type": "object"},
        "strict": True,
    }
    assert body["input"][0]["content"] == [{"type": "input_text", "text": "hi"}]
