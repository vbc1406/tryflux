"""Fixes for the remaining 2026-10-27 audit leads."""

from __future__ import annotations

import httpx
import pytest

from flux_os import Catalog, FluxOS
from flux_os.router import Router
from flux_os.server import create_app
from flux_os.translate import responses_request_to_chat


@pytest.mark.parametrize("bad", ["gpt\u009bx", "gpt x", "gpt‮x", "gpt​x", "gpt﻿x", "gpt\x85x"])
async def test_invisible_and_c1_characters_in_model_are_rejected(http_app, bad: str) -> None:
    r = await http_app.post(
        "/v1/chat/completions", json={"model": bad, "messages": [{"role": "user", "content": "hi"}]}
    )
    assert r.status_code == 400 and "not a valid model name" in r.text


async def test_body_cap_counts_bytes_when_chunked_with_content_length(keys, fake, monkeypatch) -> None:
    monkeypatch.setenv("FLUX_OS_MAX_BODY_BYTES", "1000")
    flux = FluxOS(catalog=Catalog.load(), transport=httpx.MockTransport(fake.handler))
    app = create_app(flux, api_key="", local_only=True)
    big = b'{"model":"auto","messages":[{"role":"user","content":"' + b"x" * 5000 + b'"}]}'
    sent: list[dict] = []

    async def receive() -> dict:
        if not sent:
            sent.append({})
            return {"type": "http.request", "body": big, "more_body": False}
        return {"type": "http.disconnect"}

    status: list[int] = []

    async def send(message: dict) -> None:
        if message["type"] == "http.response.start":
            status.append(message["status"])

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/v1/chat/completions",
        "raw_path": b"/v1/chat/completions",
        "query_string": b"",
        "headers": [
            (b"host", b"localhost"),
            (b"content-type", b"application/json"),
            (b"content-length", b"10"),  # lies: the chunked body is 5 KB
            (b"transfer-encoding", b"chunked"),
        ],
        "client": ("127.0.0.1", 1),
        "server": ("127.0.0.1", 8000),
    }
    await app(scope, receive, send)
    assert status == [413]


async def test_provider_key_with_a_control_character_is_never_echoed(keys, fake, monkeypatch) -> None:
    secret = "sk-test-SECRET123\n"
    monkeypatch.setenv("OPENAI_API_KEY", secret)
    for k in ("ANTHROPIC_API_KEY", "GOOGLE_API_KEY", "GROQ_API_KEY", "MISTRAL_API_KEY"):
        monkeypatch.delenv(k)
    monkeypatch.setenv("FLUX_OS_DEBUG_ERRORS", "1")
    flux = FluxOS(catalog=Catalog.load())  # real transport: the key check runs before any connection
    http = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(flux, api_key="", local_only=True)),
        base_url="http://localhost",
    )
    r = await http.post(
        "/v1/chat/completions", json={"model": "gpt-5.5", "messages": [{"role": "user", "content": "hi"}]}
    )
    assert r.status_code >= 400
    assert "SECRET123" not in r.text and "control character" in r.text


def test_unknown_tool_call_ids_are_stored_bounded(keys) -> None:
    router = Router(Catalog.load())
    huge = "x" * 100_000
    router._log_unknown_tool_call(huge)
    assert all(len(k) <= 128 for k in router._unknown_logged.data)


def test_previous_response_history_is_not_mutated() -> None:
    stored = [
        {"role": "user", "content": "hi"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"}}],
        },
    ]
    before = repr(stored)
    body = {"input": [{"type": "function_call", "call_id": "c2", "name": "f", "arguments": "{}"}]}
    responses_request_to_chat(body, history=stored)
    assert repr(stored) == before


@pytest.fixture
def http_app(app) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost")
