"""Upstream HTTP calls. Two adapters: OpenAI-compatible and Anthropic."""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator
from typing import Any

import httpx

from ._version import __version__
from .catalog import Model, Provider
from .classifier import content_text
from .translate import (
    AnthropicStreamToChat,
    OpenAIResponsesStreamToChat,
    anthropic_to_chat,
    chat_to_anthropic,
    chat_to_openai_responses,
    openai_responses_to_chat,
)

# Parameters forwarded to non-OpenAI OpenAI-compatible providers. Anything else
# is dropped so a request can be rerouted across providers without a 400/422.
_PORTABLE = {
    "model",
    "messages",
    "temperature",
    "top_p",
    "max_tokens",
    "stream",
    "stop",
    "tools",
    "tool_choice",
    "parallel_tool_calls",
    "response_format",
    "seed",
    "n",
    "presence_penalty",
    "frequency_penalty",
}
_PROVIDER_EXTRA = {
    "openai": None,  # None = forward everything
    "google": {"reasoning_effort", "stream_options", "user"},
    "groq": {"reasoning_effort", "stream_options", "user", "logprobs", "top_logprobs"},
    "mistral": set(),
    "deepseek": {"stream_options", "logprobs", "top_logprobs"},
    "openrouter": None,
    "ollama": {"stream_options"},
}
_INTERNAL = {"flux_mode", "flux_reroute"}
# Forwarded verbatim to openai / openrouter otherwise: priority tier (2x price), OpenRouter fallback
# lists and plugins, provider-side storage. The operator decides these, not the client.
_NEVER_FORWARD = {"service_tier", "plugins", "models", "route", "provider", "transforms", "store", "base_url"}


class ProviderError(Exception):
    """An upstream call failed. ``retryable`` means another model may succeed."""

    def __init__(
        self,
        message: str,
        status: int | None = None,
        retryable: bool = True,
        provider: str = "",
        code: str | None = None,
        retry_after: float | None = None,
    ):
        super().__init__(message)
        self.status = status
        self.retryable = retryable
        self.provider = provider
        self.code = code  # machine-readable kind, e.g. "empty_reply"
        self.retry_after = retry_after  # seconds, from a 429's Retry-After header


def _retry_after(headers: httpx.Headers) -> float | None:
    value = headers.get("retry-after")
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None  # an HTTP-date; fall back to the default cooldown


EMPTY_REPLY_MESSAGE = (
    "model returned no visible output: max_tokens was used up (typically by hidden reasoning). "
    "Raise max_tokens (reasoning models need roughly 1000+)"
)


def _empty_length_reply(data: dict[str, Any]) -> bool:
    """Empty content, no tool calls, finish_reason=length: the budget went on hidden reasoning."""
    choice = (data.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    content = msg.get("content")
    empty = not (content if isinstance(content, str) else content_text(content)).strip()
    return empty and not msg.get("tool_calls") and choice.get("finish_reason") == "length"


def _without_extra_content(message: dict[str, Any]) -> dict[str, Any]:
    """Drop Gemini's per-tool-call ``extra_content`` (thought_signature) for other providers,
    so a tool loop that started on Gemini can continue on a model that rejects unknown fields."""
    calls = message.get("tool_calls")
    if not isinstance(calls, list) or not any(isinstance(c, dict) and "extra_content" in c for c in calls):
        return message
    return {
        **message,
        "tool_calls": [
            {k: v for k, v in c.items() if k != "extra_content"} if isinstance(c, dict) else c for c in calls
        ],
    }


# Reasoning text some providers return on assistant messages. Clients echo it back in history, and
# strict APIs (Groq included, for its own field) answer 400 to it.
_REASONING_FIELDS = ("reasoning", "reasoning_content", "reasoning_details")
_KEEPS_REASONING = {"deepseek", "openrouter", "ollama"}  # these take it back, or need it


def _without_reasoning(message: dict[str, Any]) -> dict[str, Any]:
    if message.get("role") != "assistant" or not any(k in message for k in _REASONING_FIELDS):
        return message
    return {k: v for k, v in message.items() if k not in _REASONING_FIELDS}


# Google's documented placeholder for function calls Gemini did not generate (history carried over
# from another model). Without it Gemini 3 answers 400 "Function call is missing a thought_signature".
GEMINI_FOREIGN_SIGNATURE = "skip_thought_signature_validator"


def _with_foreign_signatures(message: dict[str, Any]) -> dict[str, Any]:
    """Give an assistant step that no Gemini model produced (none of its tool calls carries
    ``extra_content``) Google's placeholder signature, so a tool loop that started on another
    provider can continue on Gemini. Gemini's own steps, signed on the first call only, are left as they are."""
    calls = message.get("tool_calls") if message.get("role") == "assistant" else None
    if not isinstance(calls, list) or not calls:
        return message
    if any(isinstance(c, dict) and c.get("extra_content") for c in calls):
        return message
    sig = {"google": {"thought_signature": GEMINI_FOREIGN_SIGNATURE}}
    return {
        **message,
        "tool_calls": [{**c, "extra_content": sig} if isinstance(c, dict) else c for c in calls],
    }


def _retryable(status: int, text: str) -> bool:
    if status in (400,):
        lowered = text.lower()
        return any(
            s in lowered
            for s in (
                "not supported",
                "unsupported",
                "does not support",
                "context",
                "too long",
                "maximum",
                "thought_signature",
                # gpt-oss on Groq sometimes calls a tool that was never offered, or leaks its
                # "<|channel|>" marker into a tool name; Groq answers 400 for both
                "model called a tool",
                "tool call validation failed",
                # Google answers 400, not 401, for a bad key
                "invalid auth key",
                "api key not valid",
                "api_key_invalid",
            )
        )
    return status not in (499,)


def _error_message(status: int, text: str) -> str:
    try:
        data = json.loads(text)
        err = data.get("error") if isinstance(data, dict) else None
        msg = err.get("message") if isinstance(err, dict) else err or data.get("message")
        if msg:
            return f"HTTP {status}: {str(msg)[:400]}"
    except (ValueError, AttributeError):
        pass
    return f"HTTP {status}: {text[:400]}"


class _ToolIndexer:
    """Make a streamed tool-call sequence look like OpenAI's.

    Gemini's OpenAI-compatible stream differs in two ways. It omits ``index`` and sends each
    parallel call whole, so clients that accumulate by index merge the calls and the Anthropic
    translator keeps only the first. It also ends the turn with ``finish_reason: "stop"`` after
    calling tools, so the Anthropic path reported ``end_turn`` and an agent loop stopped.

    A delta with an ``id`` (or the first one seen) starts a new call; one without continues the
    last call. ``stop`` becomes ``tool_calls`` once any call has been streamed.
    """

    def __init__(self) -> None:
        self.next = 0
        self.last = -1
        self.saw_calls = False

    def fix(self, event: dict[str, Any]) -> None:
        for choice in event.get("choices") or []:
            for tc in (choice.get("delta") or {}).get("tool_calls") or []:
                self.saw_calls = True
                if isinstance(tc.get("index"), int):
                    self.last = tc["index"]
                    self.next = max(self.next, self.last + 1)
                elif tc.get("id") or self.last < 0:
                    tc["index"] = self.last = self.next
                    self.next += 1
                else:
                    tc["index"] = self.last
            if self.saw_calls and choice.get("finish_reason") == "stop":
                choice["finish_reason"] = "tool_calls"


def _timeout() -> httpx.Timeout:
    total = float(os.environ.get("FLUX_OS_TIMEOUT", "120"))
    return httpx.Timeout(total, connect=float(os.environ.get("FLUX_OS_CONNECT_TIMEOUT", "10")))


class Upstream:
    """Makes calls to providers. One shared ``httpx.AsyncClient`` per instance."""

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._client = client

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=_timeout())
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    # ── request building ────────────────────────────────────────────────────
    def _openai_body(self, req: dict[str, Any], model: Model, provider: Provider) -> dict[str, Any]:
        extra = _PROVIDER_EXTRA.get(provider.name, {"reasoning_effort", "stream_options", "user"})
        body = {k: v for k, v in req.items() if k not in _INTERNAL | _NEVER_FORWARD and v is not None}
        if extra is not None:
            body = {k: v for k, v in body.items() if k in _PORTABLE or k in extra}
            if "max_completion_tokens" in req and "max_tokens" not in body:
                body["max_tokens"] = req["max_completion_tokens"]
            if provider.name == "mistral" and "seed" in body:
                body["random_seed"] = body.pop("seed")
            body["messages"] = [
                {**m, "role": "system"} if m.get("role") == "developer" else m for m in body["messages"]
            ]
        if provider.name == "openai" and "max_tokens" in body:
            body.setdefault("max_completion_tokens", body.pop("max_tokens"))
        if provider.name not in _KEEPS_REASONING:
            body["messages"] = [_without_reasoning(m) for m in body["messages"]]
        if provider.name != "google":
            body["messages"] = [_without_extra_content(m) for m in body["messages"]]
        else:
            body["messages"] = [_with_foreign_signatures(m) for m in body["messages"]]
        for p in model.drop_params:
            body.pop(p, None)
        if not body.get("tools"):
            body.pop("tool_choice", None)
            body.pop("parallel_tool_calls", None)
        if model.max_output_tokens:
            for limit_key in ("max_completion_tokens", "max_tokens"):  # clamp whichever the client sent
                if limit_key in body:
                    body[limit_key] = min(int(body[limit_key]), model.max_output_tokens)
        body["model"] = model.upstream_id
        return body

    def _headers(self, provider: Provider) -> dict[str, str]:
        headers = {"content-type": "application/json", "user-agent": f"flux-os/{__version__}"}
        key = provider.resolve_key()
        if key and any(ord(c) < 32 or ord(c) == 127 for c in key):
            # h11 would raise "Illegal header value b'<the key>'"; never let the key reach an error message
            raise ProviderError(
                f"the API key for provider '{provider.name}' contains a control character (check for a stray "
                "newline or quote in your environment)",
                status=500,
                retryable=True,
                provider=provider.name,
            )
        if provider.style == "anthropic":
            headers["anthropic-version"] = "2023-06-01"
            if key:
                headers["x-api-key"] = key
        elif key:
            headers["authorization"] = f"Bearer {key}"
        headers.update(provider.headers)
        return headers

    @staticmethod
    def _uses_responses(req: dict[str, Any], model: Model, provider: Provider) -> bool:
        """Tool requests for models flagged ``tools_api: responses`` go to /v1/responses."""
        return provider.style == "openai" and model.tools_api == "responses" and bool(req.get("tools"))

    def _url(self, provider: Provider, responses: bool = False) -> str:
        base = provider.base_url.rstrip("/")
        if provider.style == "anthropic":
            return base + ("/messages" if base.endswith("/v1") else "/v1/messages")
        return base + ("/responses" if responses else "/chat/completions")

    def _prepare(self, req: dict[str, Any], model: Model, provider: Provider) -> dict[str, Any]:
        if self._uses_responses(req, model, provider):
            return chat_to_openai_responses(req, model.upstream_id, model.max_output_tokens or 0)
        if provider.style == "anthropic":
            body = chat_to_anthropic(req, model.upstream_id, model.max_output_tokens or 8192)
            for p in model.drop_params:
                body.pop(p, None)
            return body
        return self._openai_body(req, model, provider)

    # ── calls ───────────────────────────────────────────────────────────────
    async def complete(self, req: dict[str, Any], model: Model, provider: Provider) -> dict[str, Any]:
        """Non-streaming call. Returns an OpenAI chat completion dict."""
        responses = self._uses_responses(req, model, provider)
        body = self._prepare({**req, "stream": False}, model, provider)
        body.pop("stream", None)
        body.pop("stream_options", None)
        try:
            r = await self.client.post(
                self._url(provider, responses), headers=self._headers(provider), json=body
            )
        except httpx.HTTPError as exc:
            raise ProviderError(f"{type(exc).__name__}: {exc}", provider=provider.name) from exc
        if r.status_code >= 400:
            raise ProviderError(
                _error_message(r.status_code, r.text),
                status=r.status_code,
                retryable=_retryable(r.status_code, r.text),
                provider=provider.name,
                retry_after=_retry_after(r.headers),
            )
        try:
            data = r.json()
        except ValueError as exc:
            raise ProviderError("upstream returned invalid JSON", provider=provider.name) from exc
        if provider.style == "anthropic":
            data = anthropic_to_chat(data, model.id)
        elif responses:
            if data.get("error") or not isinstance(data.get("output"), list):
                raise ProviderError(_error_message(r.status_code, r.text), provider=provider.name)
            data = openai_responses_to_chat(data, model.id)
        elif not data.get("choices"):
            raise ProviderError(_error_message(r.status_code, r.text), provider=provider.name)
        data["model"] = model.id
        if _empty_length_reply(data):
            raise ProviderError(EMPTY_REPLY_MESSAGE, provider=provider.name, code="empty_reply")
        return data

    async def stream(
        self, req: dict[str, Any], model: Model, provider: Provider
    ) -> AsyncIterator[dict[str, Any]]:
        """Streaming call. Yields OpenAI chat.completion.chunk dicts.

        Errors before the first chunk raise ProviderError (so the caller can reroute).
        """
        responses = self._uses_responses(req, model, provider)
        body = self._prepare({**req, "stream": True}, model, provider)
        include_usage = bool((req.get("stream_options") or {}).get("include_usage"))
        converter: AnthropicStreamToChat | OpenAIResponsesStreamToChat | None = None
        if provider.style == "anthropic":
            converter = AnthropicStreamToChat(model.id, include_usage)
        elif responses:
            converter = OpenAIResponsesStreamToChat(model.id, include_usage)
        indexer = _ToolIndexer()
        try:
            cm = self.client.stream(
                "POST", self._url(provider, responses), headers=self._headers(provider), json=body
            )
            response = await cm.__aenter__()
        except httpx.HTTPError as exc:
            raise ProviderError(f"{type(exc).__name__}: {exc}", provider=provider.name) from exc
        try:
            if response.status_code >= 400:
                text = (await response.aread()).decode("utf-8", "replace")
                raise ProviderError(
                    _error_message(response.status_code, text),
                    status=response.status_code,
                    retryable=_retryable(response.status_code, text),
                    provider=provider.name,
                    retry_after=_retry_after(response.headers),
                )
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if not data or data == "[DONE]":
                    continue
                try:
                    event = json.loads(data)
                except ValueError:
                    continue
                if isinstance(event, dict) and event.get("error") and not responses:
                    err = event["error"]
                    msg = err.get("message") if isinstance(err, dict) else str(err)
                    raise ProviderError(f"stream error: {msg}", provider=provider.name)
                if converter is not None:
                    try:
                        chunks = converter.feed(event)
                    except ValueError as exc:  # a Responses "response.failed" / "error" event
                        raise ProviderError(f"stream error: {exc}", provider=provider.name) from exc
                    for chunk in chunks:
                        yield chunk
                else:
                    event["model"] = model.id
                    indexer.fix(event)
                    yield event
        except httpx.HTTPError as exc:
            raise ProviderError(f"{type(exc).__name__}: {exc}", provider=provider.name) from exc
        finally:
            await cm.__aexit__(None, None, None)
