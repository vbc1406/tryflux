"""Regression tests for the pre-launch security review."""

from __future__ import annotations

import time

import httpx
import pytest

from flux_os import Catalog, FluxOS, Router
from flux_os.client import sanitize_reason
from flux_os.server import create_app

CHAT = {"model": "auto", "messages": [{"role": "user", "content": "hi"}], "max_tokens": 20}


def _client(fake, **app_kwargs) -> httpx.AsyncClient:
    flux = FluxOS(catalog=Catalog.load(), transport=httpx.MockTransport(fake.handler))
    app_kwargs.setdefault("api_key", "")
    app_kwargs.setdefault("local_only", not app_kwargs["api_key"])
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(flux, **app_kwargs)), base_url="http://localhost"
    )


# ── ReDoS: the multi-part-list regex let `\s*` span newlines (quadratic) ─────────────────────────
@pytest.mark.parametrize("filler", ["\n", " \n", "\t\n\n", "1\n"])
def test_classifier_is_linear_on_whitespace_runs(filler: str) -> None:
    from flux_os.classifier import classify

    start = time.perf_counter()
    classify([{"role": "user", "content": filler * 20_000 + "1"}])
    assert time.perf_counter() - start < 0.5


# ── pinning must not bypass FLUX_OS_DISABLE / FLUX_OS_ONLY_MODELS ────────────────────────────────
@pytest.fixture
def restricted(monkeypatch: pytest.MonkeyPatch) -> Router:
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setenv("FLUX_OS_ONLY_MODELS", "provider:openai")
    monkeypatch.setenv("FLUX_OS_DISABLE", "gpt-5.5,provider:anthropic")
    return Router(Catalog.load())


@pytest.mark.parametrize("name", ["gpt-5.5", "claude-opus-4-7", "claude-brand-new-9-0", "anthropic/claude-x"])
def test_pinned_models_the_operator_switched_off_are_refused(restricted: Router, name: str) -> None:
    from flux_os.router import RoutingError

    with pytest.raises(RoutingError):
        restricted.route([{"role": "user", "content": "hi"}], model=name)


def test_pinning_still_works_for_allowed_models(restricted: Router) -> None:
    for name in ("gpt-6-luna", "gpt-9-ultra"):  # in the catalog / a pass-through name on an allowed provider
        assert restricted.route([{"role": "user", "content": "hi"}], model=name).model.provider == "openai"


def test_only_models_with_a_model_id_blocks_other_passthrough_names(monkeypatch: pytest.MonkeyPatch) -> None:
    from flux_os.router import RoutingError

    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("FLUX_OS_ONLY_MODELS", "gpt-6-luna")
    router = Router(Catalog.load())
    assert router.route([{"role": "user", "content": "hi"}], model="gpt-6-luna").model.id == "gpt-6-luna"
    with pytest.raises(RoutingError):
        router.route([{"role": "user", "content": "hi"}], model="gpt-9-ultra")


# ── model names reach response headers and logs ──────────────────────────────────────────────────
async def test_control_characters_in_model_are_rejected(keys, fake) -> None:
    async with _client(fake) as c:
        r = await c.post("/v1/chat/completions", json={**CHAT, "model": "gpt-4o\r\nInjected: 1"})
    assert r.status_code == 400 and "model" in r.json()["error"]["message"]
    assert not fake.calls  # nothing was sent upstream


async def test_non_ascii_passthrough_model_keeps_headers_valid(keys, fake) -> None:
    async with _client(fake) as c:
        r = await c.post("/v1/chat/completions", json={**CHAT, "model": "gpt-é€"})
    assert all(ord(ch) < 127 for ch in r.headers.get("x-flux-model", ""))


# ── loopback server without a key: CSRF and DNS rebinding ────────────────────────────────────────
@pytest.mark.parametrize(
    ("headers", "status"),
    [
        ({"host": "localhost:8000"}, 200),
        ({"host": "127.0.0.1:8000", "origin": "http://localhost:3000"}, 200),
        ({"host": "[::1]:8000"}, 200),
        ({"host": "rebind.evil.example:8000"}, 403),  # DNS rebinding
        ({"host": "localhost:8000", "origin": "http://evil.example"}, 403),  # cross-site POST
        ({"host": "localhost:8000", "origin": "null"}, 403),  # sandboxed iframe / data: URL
        ({"host": "evil.com"}, 403),
        ({"host": "localhost:8000", "origin": "http://evil.com"}, 403),
        ({"host": "127.0.0.1.evil.com"}, 403),  # loopback name as a subdomain
        ({"host": "127.0.0.1.nip.io:8000"}, 403),  # DNS rebinding through a wildcard DNS service
    ],
)
async def test_local_only_server_checks_host_and_origin(keys, fake, headers: dict, status: int) -> None:
    async with _client(fake, local_only=True) as c:
        r = await c.post("/v1/chat/completions", json=CHAT, headers=headers)
    assert r.status_code == status
    if status == 403:
        assert not fake.calls, "a refused request must never spend credits"


async def test_allowed_hosts_env_extends_the_list(keys, fake, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUX_OS_ALLOWED_HOSTS", "flux.internal")
    async with _client(fake, local_only=True) as c:
        r = await c.post("/v1/chat/completions", json=CHAT, headers={"host": "flux.internal:8000"})
    assert r.status_code == 200


async def test_host_check_is_off_when_not_local_only(keys, fake, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUX_OS_ALLOW_UNAUTHENTICATED", "1")
    async with _client(fake, local_only=False) as c:  # the operator opted out of authentication
        r = await c.post("/v1/chat/completions", json=CHAT, headers={"host": "anything.example"})
    assert r.status_code == 200


# ── shared API key: every /v1/* route needs it, whatever the Host header says ───────────────────
@pytest.mark.parametrize("headers", [{}, {"authorization": "Bearer wrong"}, {"x-api-key": "wrong"}])
async def test_keyed_server_refuses_missing_or_wrong_key(keys, fake, headers: dict) -> None:
    async with _client(fake, api_key="secret") as c:
        r = await c.post("/v1/chat/completions", json=CHAT, headers=headers)
    assert r.status_code == 401
    assert not fake.calls, "a refused request must never spend credits"


@pytest.mark.parametrize("headers", [{"authorization": "Bearer secret"}, {"x-api-key": "secret"}])
async def test_keyed_server_accepts_either_key_header(keys, fake, headers: dict) -> None:
    async with _client(fake, api_key="secret") as c:
        r = await c.post("/v1/chat/completions", json=CHAT, headers=headers)
    assert r.status_code == 200


@pytest.mark.parametrize("host", ["x?", "x#", "x/v1", "a@b?", "x?/v1/"])
@pytest.mark.parametrize("path", ["/v1/chat/completions", "/v1/messages", "/v1/route"])
async def test_auth_gate_ignores_a_hostile_host_header(keys, fake, host: str, path: str) -> None:
    """Older Starlette rebuilds request.url from Host; the gate must use the path the router matches."""
    async with _client(fake, api_key="secret") as c:
        r = await c.post(path, json=CHAT, headers={"host": host})
    assert r.status_code == 401
    assert not fake.calls, "a refused request must never spend credits"


def test_cli_serve_enables_the_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    import uvicorn

    import flux_os.cli as cli
    import flux_os.server as server

    seen: dict = {}
    monkeypatch.delenv("FLUX_OS_API_KEY", raising=False)
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: None)
    monkeypatch.setattr(server, "create_app", lambda flux, **kw: seen.update(kw) or object())
    assert cli.main(["serve", "--port", "8123"]) == 0
    assert seen == {"local_only": True}
    seen.clear()
    monkeypatch.setenv("FLUX_OS_API_KEY", "k")  # with a key, auth is the protection
    assert cli.main(["serve", "--port", "8123"]) == 0
    assert seen == {"local_only": False}


# ── cost knobs a client must not set ────────────────────────────────────────────────────────────
async def test_billing_and_retention_knobs_are_not_forwarded(keys, fake) -> None:
    body = {
        **CHAT,
        "model": "gpt-6-luna",
        "service_tier": "priority",
        "store": True,
        "plugins": [{"id": "web"}],
    }
    async with _client(fake) as c:
        r = await c.post("/v1/chat/completions", json=body)
    assert r.status_code == 200
    sent = fake.calls[-1]["body"]
    assert not {"service_tier", "store", "plugins"} & sent.keys()


async def test_huge_n_is_rejected(keys, fake) -> None:
    async with _client(fake) as c:
        r = await c.post("/v1/chat/completions", json={**CHAT, "n": 500})
    assert r.status_code == 400 and not fake.calls


# ── logs ────────────────────────────────────────────────────────────────────────────────────────
def test_configured_key_values_are_masked_in_logs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MISTRAL_API_KEY", "abcdefghijklmnopqrstuvwxyz123456")  # no recognisable prefix
    out = sanitize_reason("401 invalid key abcdefghijklmnopqrstuvwxyz123456 for org-1", 400)
    assert "abcdefghij" not in out and "***" in out


def test_client_hanging_up_mid_request_leaves_no_stack_trace(live_url, caplog) -> None:
    """Half-open and aborted POSTs used to log a ClientDisconnect traceback each (log noise / flooding)."""
    import socket
    import time
    from urllib.parse import urlparse

    u = urlparse(live_url)
    with caplog.at_level("ERROR"):
        for declared_length in (True, False):
            s = socket.create_connection((u.hostname, u.port), timeout=3)
            head = b"POST /v1/chat/completions HTTP/1.1\r\nHost: localhost\r\n"
            if declared_length:
                head += b"Content-Length: 5000\r\n\r\n" + b'{"model":"auto","mess'
            else:
                head += b"Transfer-Encoding: chunked\r\n\r\n1f4\r\n" + b"x" * 40
            s.sendall(head)
            time.sleep(0.2)
            s.close()
        time.sleep(0.5)
    assert not [r for r in caplog.records if r.exc_info], [
        r.getMessage() for r in caplog.records if r.exc_info
    ]
    assert httpx.get(live_url + "/health").status_code == 200


@pytest.mark.parametrize("name", ["gpt-4o", "openai/gpt-4o", "openai/GPT-4o", "GPT-4o", "OPENAI/gpt-4o"])
def test_a_bare_disable_entry_covers_every_spelling_of_the_model(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    from flux_os.router import RoutingError

    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("FLUX_OS_DISABLE", "gpt-4o")
    router = Router(Catalog.load())
    with pytest.raises(RoutingError):
        router.route([{"role": "user", "content": "hi"}], model=name)
    # other models of the same provider stay available
    assert (
        router.route([{"role": "user", "content": "hi"}], model="openai/gpt-6-luna").model.provider
        == "openai"
    )


@pytest.mark.parametrize(
    ("name", "allowed"),
    [
        ("gpt-6-luna", True),
        ("openai/gpt-6-luna", True),
        ("openai/GPT-6-LUNA", True),
        ("openai/gpt-4o", False),
        ("gpt-4o", False),
    ],
)
def test_only_models_matches_provider_prefixed_and_mixed_case_names(
    monkeypatch: pytest.MonkeyPatch, name: str, allowed: bool
) -> None:
    from flux_os.router import RoutingError

    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("FLUX_OS_ONLY_MODELS", "gpt-6-luna")
    router = Router(Catalog.load())
    if allowed:
        assert (
            router.route([{"role": "user", "content": "hi"}], model=name).model.upstream_id.lower()
            == "gpt-6-luna"
        )
    else:
        with pytest.raises(RoutingError):
            router.route([{"role": "user", "content": "hi"}], model=name)


# ── create_app() must not silently serve without any protection ─────────────────────────────────
def test_create_app_refuses_to_run_unprotected(flux) -> None:
    for kwargs in ({}, {"api_key": ""}):
        with pytest.raises(RuntimeError) as err:
            create_app(flux, **kwargs)
        for option in ("FLUX_OS_API_KEY", "local_only=True", "FLUX_OS_ALLOW_UNAUTHENTICATED"):
            assert option in str(err.value)


@pytest.mark.parametrize("kwargs", [{"api_key": "secret"}, {"local_only": True}])
def test_create_app_with_a_key_or_local_only(flux, kwargs: dict) -> None:
    assert create_app(flux, **kwargs)


def test_create_app_key_from_the_environment(flux, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUX_OS_API_KEY", "secret")
    assert create_app(flux)


def test_create_app_unauthenticated_override(flux, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUX_OS_ALLOW_UNAUTHENTICATED", "1")
    assert create_app(flux)


# ── FLUX_OS_ADMIN_KEY separates the dashboard API from the model API ────────────────────────────
ADMIN_ROUTES = [
    ("GET", "/v1/flux/status", None),
    ("GET", "/v1/flux/usage", None),
    ("POST", "/v1/flux/providers/openai", {"paused": False}),
]


def _bearer(key: str) -> dict:
    return {"authorization": f"Bearer {key}"}


@pytest.mark.parametrize(("method", "path", "body"), ADMIN_ROUTES)
async def test_admin_key_is_the_only_key_for_flux_routes(
    keys, fake, monkeypatch: pytest.MonkeyPatch, method: str, path: str, body: dict | None
) -> None:
    monkeypatch.setenv("FLUX_OS_ADMIN_KEY", "admin")
    async with _client(fake, api_key="secret") as c:
        assert (await c.request(method, path, json=body)).status_code == 401
        assert (await c.request(method, path, json=body, headers=_bearer("secret"))).status_code == 401
        assert (await c.request(method, path, json=body, headers=_bearer("admin"))).status_code == 200
        assert (await c.request(method, path, json=body, headers={"x-api-key": "admin"})).status_code == 200


@pytest.mark.parametrize("path", ["/v1/chat/completions", "/v1/messages", "/v1/responses", "/v1/route"])
async def test_admin_key_does_not_open_the_model_api(
    keys, fake, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    monkeypatch.setenv("FLUX_OS_ADMIN_KEY", "admin")
    async with _client(fake, api_key="secret") as c:
        r = await c.post(path, json=CHAT, headers=_bearer("admin"))
    assert r.status_code == 401
    assert not fake.calls


async def test_admin_prefix_needs_the_trailing_slash(keys, fake, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUX_OS_ADMIN_KEY", "admin")
    async with _client(fake, api_key="secret") as c:
        assert (await c.get("/v1/flux-other", headers=_bearer("admin"))).status_code == 401
        assert (await c.get("/v1/flux-other", headers=_bearer("secret"))).status_code == 404


async def test_admin_key_also_applies_to_a_local_only_server(
    keys, fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FLUX_OS_ADMIN_KEY", "admin")
    async with _client(fake, local_only=True) as c:
        assert (await c.get("/v1/flux/status")).status_code == 401
        assert (await c.get("/v1/flux/status", headers=_bearer("admin"))).status_code == 200
        assert (await c.get("/v1/models")).status_code == 200


async def test_without_an_admin_key_the_api_key_opens_flux_routes(keys, fake) -> None:
    async with _client(fake, api_key="secret") as c:
        for method, path, body in ADMIN_ROUTES:
            assert (await c.request(method, path, json=body)).status_code == 401
            assert (await c.request(method, path, json=body, headers=_bearer("secret"))).status_code == 200


def test_an_admin_key_alone_does_not_satisfy_create_app(flux, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUX_OS_ADMIN_KEY", "admin")
    with pytest.raises(RuntimeError):
        create_app(flux)


@pytest.mark.parametrize("headers", [{"host": "127.0.0.1.evil.com"}, {"origin": "http://evil.com"}])
async def test_local_guard_covers_the_dashboard_api(keys, fake, headers: dict) -> None:
    async with _client(fake, local_only=True) as c:
        for method, path, body in ADMIN_ROUTES:
            assert (await c.request(method, path, json=body, headers=headers)).status_code == 403
