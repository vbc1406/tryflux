"""In-process client: route → call → reroute on failure.

Use it directly from Python (no server needed)::

    from flux_os import FluxOS

    flux = FluxOS()
    resp = flux.chat.completions.create(
        model="auto", messages=[{"role": "user", "content": "hi"}]
    )
    print(resp.choices[0].message.content, resp.flux["model"])

The HTTP server is a thin layer over the same ``FluxOS.dispatch`` /
``FluxOS.dispatch_stream`` methods, so both paths route identically.
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
import threading
import time
import unicodedata
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote

from .catalog import EXPLICIT_SECRETS, Catalog, Model
from .providers import ProviderError, Upstream
from .router import Decision, Router, RoutingError, parse_directive
from .usage import UsageLog


class UpstreamError(Exception):
    """Every candidate model failed."""

    def __init__(
        self,
        message: str,
        attempts: list[dict[str, Any]],
        status: int | None = None,
        decision: Decision | None = None,
    ):
        super().__init__(message)
        self.attempts = attempts
        self.decision = decision
        self.status_code = status if status and 400 <= status < 600 else 502


_SECRET = re.compile(
    r"(?i)(bearer\s+\S+|basic\s+[a-z0-9+/=]{8,}|sk-[\w-]{6,}|xai-[\w-]{6,}|aiza[\w-]{10,}|aq\.[\w-]{10,}"
    r"|gsk_[\w-]{6,}|org_\w{6,}|(?:api[_-]?key|token)\W{0,3}\S{6,}"
    r"|(?:key|secret|password|passwd)[\"']?\s*[=:]\s*[\"']?\S{6,}"
    r"|(?<=//)[^\s/@:]+:[^\s/@]+(?=@)|(?<![\w-])[a-z0-9]{32,}(?![\w-]))"
)
_SECRET_ENV_SUFFIXES = ("_KEY", "_TOKEN", "_SECRET")


def _configured_secrets() -> list[str]:
    env = [v for k, v in os.environ.items() if k.endswith(_SECRET_ENV_SUFFIXES) and len(v) >= 8]
    return env + list(EXPLICIT_SECRETS)


def _normalise(text: str) -> str:
    """Undo spellings that would slip past the patterns: NFKC forms, dash look-alikes, %-escapes, hidden chars."""
    text = unicodedata.normalize("NFKC", unquote(str(text)))
    out = []
    for ch in text:
        cat = unicodedata.category(ch)
        if cat == "Pd":
            out.append("-")
        elif cat in ("Cc", "Cf") and not ch.isspace():
            continue  # control and zero-width characters (also stops terminal-escape injection into logs)
        else:
            out.append(ch)
    return "".join(out)


def sanitize_reason(text: str, limit: int = 120) -> str:
    """One short line, with anything key-shaped (or equal to a configured key) masked, safe to log."""
    one_line = " ".join(_normalise(text).split())
    for secret in _configured_secrets():
        one_line = one_line.replace(secret, "***")
    return _SECRET.sub("***", one_line)[:limit]


def log_reroute(model: Model, exc: ProviderError) -> None:
    status = exc.status if exc.status is not None else (exc.code or "error")
    print(
        f"flux-os: reroute from={model.id} status={status} reason={sanitize_reason(str(exc))}",
        file=sys.stderr,
    )


def attempts_header(attempts: list[dict[str, Any]]) -> str:
    """``model:status`` per attempt, in order, e.g. ``gemini-3-flash-preview:429,o4-mini:200``."""
    return ",".join(
        f"{str(a['model']).replace(',', '_').replace(':', '_')}:{a.get('status') or a.get('code') or 'err'}"
        for a in attempts
    )


@dataclass
class RouteInfo:
    decision: Decision
    model: Model
    attempts: list[dict[str, Any]] = field(default_factory=list)

    @property
    def rerouted(self) -> bool:
        return self.model.id != self.decision.model.id

    def as_dict(self) -> dict[str, Any]:
        d = self.decision.as_dict()
        d.update(
            {
                "model": self.model.id,
                "provider": self.model.provider,
                "routed_to": self.decision.model.id,
                "rerouted": self.rerouted,
                "attempts": self.attempts,
            }
        )
        return d


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


class Obj(dict):
    """A dict with attribute access, so results read like the OpenAI SDK's objects."""

    def __getattr__(self, name: str) -> Any:
        try:
            return _wrap(self[name])
        except KeyError:
            if name in ("tool_calls", "content", "usage", "refusal", "finish_reason"):
                return None
            raise AttributeError(name) from None

    def __getitem__(self, key: Any) -> Any:
        return _wrap(dict.__getitem__(self, key))

    def model_dump(self, *, exclude_none: bool = False) -> dict[str, Any]:
        return {k: v for k, v in self.items() if v is not None or not exclude_none}


def _wrap(value: Any) -> Any:
    if isinstance(value, dict) and not isinstance(value, Obj):
        return Obj(value)
    if isinstance(value, list):
        return [_wrap(v) for v in value]
    return value


class _LoopThread:
    """One background event loop so the sync API can share an async HTTP client."""

    _lock = threading.Lock()
    _loop: asyncio.AbstractEventLoop | None = None

    @classmethod
    def loop(cls) -> asyncio.AbstractEventLoop:
        with cls._lock:
            if cls._loop is None:
                cls._loop = asyncio.new_event_loop()
                threading.Thread(target=cls._loop.run_forever, name="flux-os-loop", daemon=True).start()
            return cls._loop

    @classmethod
    def run(cls, coro: Any) -> Any:
        return asyncio.run_coroutine_threadsafe(coro, cls.loop()).result()


class FluxOS:
    """Route OpenAI-style chat requests to the right model, rerouting on failure."""

    def __init__(
        self,
        *,
        api_keys: dict[str, str] | None = None,
        default_mode: str | None = None,
        max_attempts: int | None = None,
        reroute_pinned: bool | None = None,
        route_all: bool | None = None,
        catalog: Catalog | None = None,
        transport: Any = None,
        usage: UsageLog | None = None,
    ) -> None:
        self.catalog = catalog or Catalog.load(api_keys=api_keys)
        self.router = Router(self.catalog, default_mode=default_mode)
        self.max_attempts = max_attempts or int(os.environ.get("FLUX_OS_MAX_ATTEMPTS", "3"))
        self.reroute_pinned = (
            _env_bool("FLUX_OS_REROUTE_PINNED") if reroute_pinned is None else reroute_pinned
        )
        self.route_all = _env_bool("FLUX_OS_ROUTE_ALL") if route_all is None else route_all
        self._transport = transport  # custom httpx transport (tests, proxies)
        # model id -> monotonic time until which it is tried last (it answered 429)
        self._cooling: dict[str, float] = {}
        self.cooldown_s = float(os.environ.get("FLUX_OS_RATE_LIMIT_COOLDOWN", "30"))
        self._upstreams: dict[int, Upstream] = {}
        self.usage = usage if usage is not None else UsageLog()
        self.chat = _Chat(self)

    @property
    def upstream(self) -> Upstream:
        # httpx clients are bound to the loop they were created on.
        try:
            key = id(asyncio.get_running_loop())
        except RuntimeError:
            key = 0
        if key not in self._upstreams:
            client = None
            if self._transport is not None:
                import httpx

                client = httpx.AsyncClient(transport=self._transport)
            self._upstreams[key] = Upstream(client)
        return self._upstreams[key]

    async def aclose(self) -> None:
        for up in self._upstreams.values():
            await up.aclose()
        self._upstreams.clear()

    # ── routing only ────────────────────────────────────────────────────────
    def route(self, messages: list[dict[str, Any]], **kwargs: Any) -> Decision:
        """Decide which model should serve a request, without calling it."""
        return self.router.route(messages, model=self._model_for(kwargs.pop("model", None)), **kwargs)

    def _model_for(self, model: str | None) -> str | None:
        """With ``route_all`` every concrete model name is treated as ``auto``
        (for tools that hard-code a model name, like Claude Code)."""
        if self.route_all and parse_directive(model)[1]:
            return "auto"
        return model

    def _decide(self, req: dict[str, Any], reroute: bool | None) -> tuple[Decision, list[Model]]:
        model = self._model_for(req.get("model"))
        decision = self.router.route(
            req.get("messages") or [],
            model=model,
            tools=req.get("tools"),
            response_format=req.get("response_format"),
            max_tokens=req.get("max_completion_tokens") or req.get("max_tokens"),
            tool_choice=req.get("tool_choice"),
        )
        candidates = list(decision.candidates)
        allow = self.reroute_pinned if reroute is None else reroute
        if decision.pinned and allow:
            try:
                routed = self.router.route(
                    req.get("messages") or [],
                    model="auto",
                    tools=req.get("tools"),
                    response_format=req.get("response_format"),
                    tool_choice=req.get("tool_choice"),
                )
                candidates += [m for m in routed.candidates if m.id != decision.model.id]
            except RoutingError:
                pass
        return decision, self._demote_cooling(candidates)

    # ── rate-limit cooldown ─────────────────────────────────────────────────
    def _cool(self, model_id: str, retry_after: float | None) -> None:
        """Try ``model_id`` last for a while: it just answered 429 (the provider's Retry-After when
        given, else ``FLUX_OS_RATE_LIMIT_COOLDOWN``, default 30 s; capped at 10 minutes)."""
        if self.cooldown_s <= 0 and not retry_after:
            return
        seconds = min(max(retry_after or self.cooldown_s, 1.0), 600.0)
        self._cooling[model_id] = time.monotonic() + seconds

    def cooling(self) -> dict[str, int]:
        """Seconds left on each model's rate-limit cooldown."""
        now = time.monotonic()
        return {m: round(until - now) for m, until in self._cooling.items() if until > now}

    def _demote_cooling(self, candidates: list[Model]) -> list[Model]:
        """Move rate-limited models behind the rest. Never drops one: if every candidate is
        cooling (or it is a lone pin), the order is unchanged."""
        if not self._cooling:
            return candidates
        now = time.monotonic()
        for model_id, until in list(self._cooling.items()):
            if until <= now:
                del self._cooling[model_id]
        if not self._cooling:
            return candidates
        ready = [m for m in candidates if m.id not in self._cooling]
        if not ready:
            return candidates
        return ready + [m for m in candidates if m.id in self._cooling]

    def _restored(self, req: dict[str, Any]) -> dict[str, Any]:
        messages = req.get("messages")
        if not isinstance(messages, list):
            return req
        fixed = self.router.restore_extra_content(messages)
        return req if fixed is messages else {**req, "messages": fixed}

    def _order(self, remaining: list[Model], failed_provider: str | None) -> list[Model]:
        """After a failure, try other providers first (outages are usually provider-wide)."""
        if not failed_provider:
            return remaining
        return sorted(remaining, key=lambda m: m.provider == failed_provider)

    # ── usage ledger (dashboard) ────────────────────────────────────────────
    def _record(
        self,
        decision: Decision | None,
        model: Model | None,
        attempts: list[dict[str, Any]],
        candidates: list[Model],
        t0: float,
        *,
        ok: bool,
        status: int | None,
        usage: dict[str, Any] | None = None,
        stream: bool = False,
        estimated: bool = False,
        error: str | None = None,
    ) -> None:
        try:
            provider_of = {m.id: m.provider for m in candidates}
            if model is not None:
                provider_of[model.id] = model.provider
            u = usage or {}
            tin = int(u.get("prompt_tokens") or u.get("input_tokens") or 0)
            tout = int(u.get("completion_tokens") or u.get("output_tokens") or 0)
            priced = model is not None and (model.input_cost > 0 or model.output_cost > 0)
            self.usage.record(
                {
                    "ts": time.time(),
                    "ok": ok,
                    "status": status,
                    "mode": ("pinned" if decision.pinned else decision.mode) if decision else None,
                    "task": decision.analysis.task if decision else None,
                    "model": model.id if model else None,
                    "provider": model.provider if model else None,
                    "input_tokens": tin,
                    "output_tokens": tout,
                    "cost_usd": round(model.estimate_cost(tin, tout), 8) if priced and model else 0.0,
                    "priced": priced,
                    "estimated": estimated,
                    "stream": stream,
                    "latency_ms": round((time.monotonic() - t0) * 1000),
                    "attempts": [
                        {
                            "model": a.get("model"),
                            "provider": provider_of.get(a.get("model") or ""),
                            "status": a.get("status") or a.get("code"),
                            "error": sanitize_reason(a.get("error") or "", 160) if a.get("error") else None,
                        }
                        for a in attempts
                    ],
                    "error": sanitize_reason(error, 200) if error else None,
                }
            )
        except Exception:  # noqa: BLE001 - the ledger must never fail a request
            pass

    # ── async API ───────────────────────────────────────────────────────────
    async def dispatch(
        self, req: dict[str, Any], *, reroute: bool | None = None
    ) -> tuple[dict[str, Any], RouteInfo]:
        """Route and call (non-streaming). Returns (openai_chat_completion, RouteInfo)."""
        t0 = time.monotonic()
        req = self._restored(req)
        try:
            decision, remaining = self._decide(req, reroute)
        except RoutingError as exc:
            self._record(None, None, [], [], t0, ok=False, status=400, error=str(exc))
            raise
        candidates = list(remaining)
        attempts: list[dict[str, Any]] = []
        last: ProviderError | None = None
        while remaining and len(attempts) < self.max_attempts:
            model = remaining.pop(0)
            provider = self.catalog.providers[model.provider]
            try:
                resp = await self.upstream.complete(req, model, provider)
            except ProviderError as exc:
                attempts.append(
                    {"model": model.id, "error": str(exc), "status": exc.status, "code": exc.code}
                )
                last = exc
                if exc.status == 429:
                    self._cool(model.id, exc.retry_after)
                if not exc.retryable:
                    break
                remaining = self._order(remaining, model.provider)
                if remaining and len(attempts) < self.max_attempts:
                    log_reroute(model, exc)
                continue
            msg = ((resp.get("choices") or [{}])[0]).get("message") or {}
            self.router.remember_tool_calls(msg.get("tool_calls"), model.id)
            attempts.append({"model": model.id, "status": 200})
            self._record(
                decision, model, attempts, candidates, t0, ok=True, status=200, usage=resp.get("usage")
            )
            return resp, RouteInfo(decision, model, attempts)
        failed = self.catalog.get(attempts[-1]["model"]) if attempts else None
        self._record(
            decision,
            failed,
            attempts,
            candidates,
            t0,
            ok=False,
            status=last.status if last else None,
            error=str(last) if last else "no candidate model",
        )
        raise UpstreamError(
            f"all {len(attempts)} attempt(s) failed; last error: {last}",
            attempts,
            last.status if last else None,
            decision,
        )

    async def dispatch_stream(
        self, req: dict[str, Any], *, reroute: bool | None = None
    ) -> tuple[AsyncIterator[dict[str, Any]], RouteInfo]:
        """Route and call (streaming). Reroutes only before the first chunk is received."""
        t0 = time.monotonic()
        req = self._restored(req)
        try:
            decision, remaining = self._decide(req, reroute)
        except RoutingError as exc:
            self._record(None, None, [], [], t0, ok=False, status=400, stream=True, error=str(exc))
            raise
        candidates = list(remaining)
        attempts: list[dict[str, Any]] = []
        last: ProviderError | None = None
        while remaining and len(attempts) < self.max_attempts:
            model = remaining.pop(0)
            provider = self.catalog.providers[model.provider]
            gen = self.upstream.stream(req, model, provider)
            try:
                first = await gen.__anext__()
            except StopAsyncIteration:
                first = None
            except ProviderError as exc:
                attempts.append({"model": model.id, "error": str(exc), "status": exc.status})
                last = exc
                await gen.aclose()
                if exc.status == 429:
                    self._cool(model.id, exc.retry_after)
                if not exc.retryable:
                    break
                remaining = self._order(remaining, model.provider)
                if remaining and len(attempts) < self.max_attempts:
                    log_reroute(model, exc)
                continue
            attempts.append({"model": model.id, "status": 200})
            info = RouteInfo(decision, model, attempts)
            ledger = (decision, model, attempts, candidates, t0)
            return self._relay(first, gen, model.id, ledger), info
        failed = self.catalog.get(attempts[-1]["model"]) if attempts else None
        self._record(
            decision,
            failed,
            attempts,
            candidates,
            t0,
            ok=False,
            status=last.status if last else None,
            stream=True,
            error=str(last) if last else "no candidate model",
        )
        raise UpstreamError(
            f"all {len(attempts)} attempt(s) failed; last error: {last}",
            attempts,
            last.status if last else None,
            decision,
        )

    async def _relay(
        self,
        first: dict[str, Any] | None,
        gen: AsyncIterator[dict[str, Any]],
        model_id: str,
        ledger: tuple[Any, ...] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        calls: dict[int, dict[str, Any]] = {}
        seen: dict[str, Any] = {"usage": None, "chars": 0}

        def note(chunk: dict[str, Any]) -> None:
            if chunk.get("usage"):
                seen["usage"] = chunk["usage"]
            for choice in chunk.get("choices") or []:
                delta = choice.get("delta") or {}
                seen["chars"] += len(delta.get("content") or "")
                for tc in delta.get("tool_calls") or []:
                    seen["chars"] += len((tc.get("function") or {}).get("arguments") or "")
                for tc in (choice.get("delta") or {}).get("tool_calls") or []:
                    idx = int(tc.get("index", 0))
                    if tc.get("id"):
                        calls[idx] = {"id": tc["id"]}
                    if tc.get("extra_content") and idx in calls:
                        calls[idx]["extra_content"] = tc["extra_content"]

        try:
            if first is not None:
                note(first)
                yield first
            async for chunk in gen:
                note(chunk)
                yield chunk
        finally:
            await gen.aclose()  # type: ignore[attr-defined]
            if calls:
                self.router.remember_tool_calls(list(calls.values()), model_id)
            if ledger is not None:
                decision, model, attempts, candidates, t0 = ledger
                usage = seen["usage"]
                estimated = usage is None  # the client did not ask for stream usage: estimate
                if estimated:
                    usage = {
                        "prompt_tokens": decision.analysis.input_tokens,
                        "completion_tokens": max(1, seen["chars"] // 4),
                    }
                self._record(
                    decision,
                    model,
                    attempts,
                    candidates,
                    t0,
                    ok=True,
                    status=200,
                    usage=usage,
                    stream=True,
                    estimated=estimated,
                )

    async def acreate(self, **req: Any) -> Any:
        """Async OpenAI-style call. ``stream=True`` returns an async iterator of chunks."""
        reroute = req.pop("reroute", None)
        if req.get("stream"):
            stream, info = await self.dispatch_stream(req, reroute=reroute)
            return _AsyncStream(stream, info)
        resp, info = await self.dispatch(req, reroute=reroute)
        out = Obj(resp)
        out["flux"] = info.as_dict()
        return out

    # ── sync API ────────────────────────────────────────────────────────────
    def create(self, **req: Any) -> Any:
        """Sync OpenAI-style call. ``stream=True`` returns an iterator of chunks."""
        if req.get("stream"):
            stream = _LoopThread.run(self.acreate(**req))
            return _SyncStream(stream)
        return _LoopThread.run(self.acreate(**req))


class _AsyncStream:
    def __init__(self, stream: AsyncIterator[dict[str, Any]], info: RouteInfo) -> None:
        self._stream = stream
        self.flux = info.as_dict()

    def __aiter__(self) -> AsyncIterator[Any]:
        return self._iter()

    async def _iter(self) -> AsyncIterator[Any]:
        async for chunk in self._stream:
            yield Obj(chunk)


class _SyncStream:
    def __init__(self, stream: _AsyncStream) -> None:
        self._it = stream.__aiter__()
        self.flux = stream.flux

    def __iter__(self) -> Iterator[Any]:
        while True:
            try:
                yield _LoopThread.run(self._it.__anext__())
            except StopAsyncIteration:
                return


class _Completions:
    def __init__(self, flux: FluxOS) -> None:
        self._flux = flux

    def create(self, **req: Any) -> Any:
        return self._flux.create(**req)

    async def acreate(self, **req: Any) -> Any:
        return await self._flux.acreate(**req)


class _Chat:
    def __init__(self, flux: FluxOS) -> None:
        self.completions = _Completions(flux)
