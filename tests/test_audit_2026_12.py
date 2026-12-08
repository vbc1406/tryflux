"""Regression tests for the 2026-12-08 security audit."""

from __future__ import annotations

import httpx
import pytest

from flux_os import Catalog, FluxOS, Router
from flux_os.client import attempts_header, sanitize_reason
from flux_os.router import RoutingError
from flux_os.server import _hostname, _json_size, create_app

MSG = [{"role": "user", "content": "hi"}]


# ── F1: auth must not depend on whether the ASGI server sets root_path ───────────────────────────
@pytest.mark.parametrize("path", ["/v1/models", "/v1/flux/status", "/v1/flux/usage"])
async def test_auth_holds_when_asgi_root_path_is_set(path: str, keys: None) -> None:
    app = create_app(FluxOS(catalog=Catalog.load()), api_key="k", local_only=False)
    sent: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    # what uvicorn --root-path /api builds: scope["path"] already includes the prefix
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET",
        "scheme": "http", "path": "/api" + path, "raw_path": ("/api" + path).encode(),
        "root_path": "/api", "query_string": b"", "headers": [(b"host", b"localhost")],
        "client": ("1.2.3.4", 5), "server": ("localhost", 80),
    }  # fmt: skip
    await app(scope, receive, send)
    assert sent[0]["status"] == 401


async def test_auth_still_accepts_the_key_with_root_path(keys: None) -> None:
    app = create_app(FluxOS(catalog=Catalog.load()), api_key="k", local_only=False)
    sent: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET",
        "scheme": "http", "path": "/api/v1/models", "raw_path": b"/api/v1/models", "root_path": "/api",
        "query_string": b"", "headers": [(b"host", b"localhost"), (b"authorization", b"Bearer k")],
        "client": ("1.2.3.4", 5), "server": ("localhost", 80),
    }  # fmt: skip
    await app(scope, receive, send)
    assert sent[0]["status"] == 200


# ── F2/F7/F9: FLUX_OS_DISABLE must cover every spelling of the same upstream model ───────────────
@pytest.fixture
def groq_openai(monkeypatch: pytest.MonkeyPatch) -> None:
    for k in ("OPENAI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.setenv(k, "test-key-123456")


@pytest.mark.parametrize(
    "name",
    ["gpt-oss-20b", "openai/gpt-oss-20b", "groq/gpt-oss-20b", "groq/openai/gpt-oss-20b",
     "GROQ/openai/GPT-OSS-20B", "groq/ openai/gpt-oss-20b", "openrouter/openai/gpt-oss-20b"],
)  # fmt: skip
def test_disable_covers_prefixed_and_upstream_spellings(
    name: str, monkeypatch: pytest.MonkeyPatch, groq_openai: None
) -> None:
    monkeypatch.setenv("FLUX_OS_DISABLE", "gpt-oss-20b")
    with pytest.raises(RoutingError):
        Router(Catalog.load()).route(MSG, model=name)


def test_disable_with_upstream_spelling_disables_catalog_model(
    monkeypatch: pytest.MonkeyPatch, groq_openai: None
) -> None:
    monkeypatch.setenv("FLUX_OS_DISABLE", "OpenAI/GPT-OSS-20B")
    cat = Catalog.load()
    assert not cat.get("gpt-oss-20b").enabled  # type: ignore[union-attr]


def test_leading_space_after_prefix_is_stripped(groq_openai: None) -> None:
    model = Catalog.load().resolve_passthrough("openai/ gpt-4o")
    assert model is not None and model.upstream_id == "gpt-4o"


def test_unmatched_disable_entry_warns(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    monkeypatch.setenv("FLUX_OS_DISABLE", "no-such-model-xyz")
    Catalog.load()
    assert "no-such-model-xyz" in capsys.readouterr().err


def test_disable_is_case_insensitive(monkeypatch: pytest.MonkeyPatch, groq_openai: None) -> None:
    monkeypatch.setenv("FLUX_OS_DISABLE", "GPT-4O")
    assert not Catalog.load().get("gpt-4o").enabled  # type: ignore[union-attr]


# ── F5/F13: error text is scrubbed of unprefixed keys, explicit keys and hidden characters ───────
@pytest.mark.parametrize(
    "text",
    [
        "see https://generativelanguage.googleapis.com/v1/models?key=ABCDEF1234567890XYZ",
        "bad key xai-AbCdEfGh1234567890",
        "connect https://admin:S3cretPassw0rd@host/x",
        '{"client_secret":"zzzzzzzzzzzzzz"}',
        "password=hunter2hunter2",
        "Authorization: Basic dXNlcjpwYXNzd29yZA==",
        "key AbCdEfGhIjKlMnOpQrStUvWxYz012345 rejected",
        "sk‑abc123def456ghi",  # non-breaking hyphen
        "ｓｋ-abc123def456ghi",  # fullwidth
        "s​k-abc123def456ghi",  # zero width space
        "sk%2Dabc123def456ghi",
    ],
)
def test_sanitize_masks_more_secret_shapes(text: str) -> None:
    out = sanitize_reason(text, 400)
    for leaked in ("ABCDEF1234567890XYZ", "AbCdEfGh1234567890", "S3cretPassw0rd", "zzzzzzzzzzzzzz",
                   "hunter2hunter2", "dXNlcjpwYXNzd29yZA", "AbCdEfGhIjKlMnOpQrStUvWxYz012345",
                   "abc123def456ghi"):  # fmt: skip
        assert leaked not in out, out


def test_sanitize_masks_explicit_api_keys() -> None:
    secret = "mY-cUsToM-pRoViDeR-sEcReT"
    FluxOS(catalog=Catalog.load(api_keys={"mistral": secret}))
    assert secret not in sanitize_reason(f"401 unauthorized: {secret}")


def test_sanitize_strips_terminal_escapes() -> None:
    out = sanitize_reason("boom \x1b[2J\x1b]0;pwned\x07 \x00 done")
    assert "\x1b" not in out and "\x07" not in out and "\x00" not in out
    assert "boom" in out and "done" in out


def test_sanitize_keeps_ordinary_messages_readable() -> None:
    assert (
        sanitize_reason("HTTP 429: rate limit exceeded, retry in 3s")
        == "HTTP 429: rate limit exceeded, retry in 3s"
    )


# ── F6: debug mode no longer returns raw keys ────────────────────────────────────────────────────
async def test_debug_errors_do_not_echo_keys(monkeypatch: pytest.MonkeyPatch, keys: None) -> None:
    monkeypatch.setenv("FLUX_OS_DEBUG_ERRORS", "1")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401, json={"error": {"message": "Incorrect API key: sk-proj-FAKEFAKEFAKE1234567890"}}
        )

    flux = FluxOS(catalog=Catalog.load(), transport=httpx.MockTransport(handler))
    app = create_app(flux, api_key="", local_only=True)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as c:
        r = await c.post("/v1/chat/completions", json={"model": "gpt-4o-mini", "messages": MSG})
    assert r.status_code == 401
    assert "FAKEFAKEFAKE" not in r.text


# ── F10: max_tokens is clamped even when max_completion_tokens is also sent ──────────────────────
def test_both_token_limits_are_clamped(monkeypatch: pytest.MonkeyPatch) -> None:
    from flux_os.providers import Upstream

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key-123456")
    cat = Catalog.load()
    model = cat.resolve_passthrough("openrouter/openai/gpt-4o")
    assert model is not None
    model.max_output_tokens = 8192
    req = {"model": "x", "messages": MSG, "max_tokens": 10**9, "max_completion_tokens": 10}
    body = Upstream(cat)._openai_body(req, model, cat.providers["openrouter"])
    assert body["max_tokens"] == 8192 and body["max_completion_tokens"] == 10


# ── F12: history cap is measured in (approximate) memory, not JSON bytes ─────────────────────────
def test_history_size_counts_object_overhead() -> None:
    tiny = [{"role": "u"} for _ in range(1000)]
    import json

    assert _json_size(tiny) > 10 * len(json.dumps(tiny))


# ── F15: Host/Origin netlocs with userinfo, paths or fragments are refused ───────────────────────
@pytest.mark.parametrize("netloc", ["localhost:80@evil.com", "evil.com#@localhost", "user@localhost",
                                    "evil.com/@localhost", "localhost?x"])  # fmt: skip
def test_hostname_rejects_malformed_netlocs(netloc: str) -> None:
    assert _hostname(netloc) == ""


@pytest.mark.parametrize("netloc,expected", [("LOCALHOST:8000", "localhost"), ("[::1]:8000", "::1"),
                                             ("127.0.0.1", "127.0.0.1")])  # fmt: skip
def test_hostname_still_parses_real_ones(netloc: str, expected: str) -> None:
    assert _hostname(netloc) == expected


# ── F20: a model name can't forge extra x-flux-attempts entries ──────────────────────────────────
def test_attempts_header_cannot_be_forged() -> None:
    header = attempts_header([{"model": "openai/gpt-4o,evil:200", "status": 200}])
    assert header.count(",") == 0 and header.endswith(":200")
