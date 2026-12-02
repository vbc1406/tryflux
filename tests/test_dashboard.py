"""Local dashboard: usage ledger, status / pause endpoints, and the static page."""

from __future__ import annotations

import json
import re

import httpx
import pytest

from flux_os import Catalog, FluxOS
from flux_os.server import create_app
from flux_os.usage import UsageLog

CHAT = {"model": "auto", "messages": [{"role": "user", "content": "hi"}], "max_tokens": 50}


@pytest.fixture
def http(app) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost")


async def test_a_request_is_recorded_with_cost(http, flux) -> None:
    r = await http.post("/v1/chat/completions", json=CHAT)
    assert r.status_code == 200
    usage = (await http.get("/v1/flux/usage")).json()
    assert usage["totals"]["month"]["requests"] == 1 and usage["totals"]["today"]["requests"] == 1
    event = usage["recent"][0]
    model = flux.catalog.get(event["model"])
    assert event["ok"] and event["provider"] == model.provider
    assert event["input_tokens"] > 0 and event["cost_usd"] > 0
    assert usage["providers"][model.provider]["requests"] == 1
    assert usage["health"][model.provider][-1]["ok"] is True


async def test_a_reroute_is_recorded_as_a_recovered_failure(http, flux, fake) -> None:
    first = flux.route(CHAT["messages"]).model
    fake.fail[first.upstream_id] = 503
    r = await http.post("/v1/chat/completions", json=CHAT)
    assert r.status_code == 200
    usage = (await http.get("/v1/flux/usage")).json()
    event = usage["recent"][0]
    assert [a["status"] for a in event["attempts"]] == [503, 200]
    assert event["attempts"][0]["provider"] == first.provider
    assert usage["totals"]["month"]["reroutes"] == 1 and usage["totals"]["month"]["errors"] == 0
    failure = usage["failures"][0]
    assert failure["model"] == first.id and failure["status"] == 503 and failure["recovered"] is True


async def test_a_failed_request_is_recorded(http, flux, fake) -> None:
    for m in flux.catalog.models:
        fake.fail[m.upstream_id] = 500
    r = await http.post("/v1/chat/completions", json=CHAT)
    assert r.status_code >= 500
    usage = (await http.get("/v1/flux/usage")).json()
    assert usage["totals"]["month"]["errors"] == 1
    assert usage["recent"][0]["ok"] is False and usage["recent"][0]["cost_usd"] == 0
    assert all(f["recovered"] is False for f in usage["failures"])


async def test_streamed_request_without_usage_is_estimated(http) -> None:
    async with http.stream("POST", "/v1/chat/completions", json={**CHAT, "stream": True}) as r:
        async for _ in r.aiter_lines():
            pass
    event = (await http.get("/v1/flux/usage")).json()["recent"][0]
    assert event["stream"] and event["estimated"] and event["output_tokens"] >= 1


async def test_status_lists_providers_and_keys(http, monkeypatch) -> None:
    status = (await http.get("/v1/flux/status")).json()
    names = {p["name"]: p for p in status["providers"]}
    assert {"openai", "anthropic", "google", "groq", "mistral"} <= set(names)
    assert all(names[n]["has_key"] for n in ("openai", "anthropic", "google", "groq", "mistral"))
    assert status["routable_models"] == sum(m["routable"] for p in status["providers"] for m in p["models"])


async def test_only_providers_with_keys_are_routable(keys, monkeypatch, fake) -> None:
    for k in ("OPENAI_API_KEY", "GOOGLE_API_KEY", "MISTRAL_API_KEY"):
        monkeypatch.delenv(k)
    flux = FluxOS(catalog=Catalog.load(), transport=httpx.MockTransport(fake.handler))
    http = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(flux, api_key="", local_only=True)),
        base_url="http://localhost",
    )
    status = (await http.get("/v1/flux/status")).json()
    with_key = sorted(p["name"] for p in status["providers"] if p["has_key"])
    assert with_key == ["anthropic", "groq"]
    routable = {m["id"] for p in status["providers"] for m in p["models"] if m["routable"]}
    assert routable and all(flux.catalog.get(m).provider in ("anthropic", "groq") for m in routable)


async def test_pausing_a_provider_moves_traffic_and_resume_restores_it(http, flux) -> None:
    before = flux.route(CHAT["messages"]).model
    r = await http.post(f"/v1/flux/providers/{before.provider}", json={"paused": True})
    assert r.json() == {"name": before.provider, "paused": True}
    after = flux.route(CHAT["messages"]).model
    assert after.provider != before.provider
    pinned = await http.post("/v1/chat/completions", json={**CHAT, "model": before.id})
    assert pinned.status_code == 400 and "paused" in pinned.text
    await http.post(f"/v1/flux/providers/{before.provider}", json={"paused": False})
    assert flux.route(CHAT["messages"]).model.id == before.id


async def test_pause_rejects_bad_input(http) -> None:
    assert (await http.post("/v1/flux/providers/nope", json={"paused": True})).status_code == 404
    assert (await http.post("/v1/flux/providers/openai", json={"paused": "yes"})).status_code == 400


async def test_dashboard_page_is_public_but_its_data_needs_the_key(flux) -> None:
    app = create_app(flux, api_key="secret")
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost")
    page = await http.get("/dashboard")
    assert page.status_code == 200 and "flux-os" in page.text and "/dashboard/app.js" in page.text
    assert (await http.get("/dashboard/app.js")).status_code == 200
    assert (await http.get("/dashboard/app.css")).status_code == 200
    assert (await http.get("/dashboard/../models.json")).status_code == 404
    for path in ("/v1/flux/status", "/v1/flux/usage"):
        assert (await http.get(path)).status_code == 401
        ok = await http.get(path, headers={"authorization": "Bearer secret"})
        assert ok.status_code == 200
    assert (await http.post("/v1/flux/providers/openai", json={"paused": True})).status_code == 401


def test_usage_file_survives_a_restart(tmp_path) -> None:
    path = tmp_path / "usage.jsonl"
    log = UsageLog(str(path))
    log.record(
        {
            "ok": True,
            "model": "m",
            "provider": "openai",
            "cost_usd": 0.5,
            "input_tokens": 10,
            "output_tokens": 5,
            "attempts": [{"model": "m", "provider": "openai", "status": 200}],
        }
    )
    again = UsageLog(str(path)).summary()
    assert again["totals"]["month"]["spend"] == 0.5 and again["persisted"] is True
    path.write_text(path.read_text() + "not json\n" + json.dumps({"no": "ts"}) + "\n")
    assert UsageLog(str(path)).summary()["totals"]["month"]["requests"] == 1


def test_summary_buckets_by_month_and_projects_spend() -> None:
    from datetime import datetime

    now = datetime(2026, 11, 15, 12).timestamp()
    log = UsageLog(path="")
    log.record(
        {"ts": datetime(2026, 10, 30, 12).timestamp(), "ok": True, "provider": "openai", "cost_usd": 9.0}
    )
    log.record(
        {"ts": datetime(2026, 11, 2, 12).timestamp(), "ok": True, "provider": "openai", "cost_usd": 1.0}
    )
    log.record({"ts": datetime(2026, 11, 15, 9).timestamp(), "ok": False, "provider": "groq", "cost_usd": 0})
    s = log.summary(now=now)
    assert s["totals"]["month"]["spend"] == 1.0 and s["totals"]["month"]["requests"] == 2
    assert s["totals"]["today"]["requests"] == 1 and s["totals"]["today"]["errors"] == 1
    assert 1.9 < s["projected_month_spend"] < 2.2  # $1 in 14.5 days of a 30-day month
    assert [d["day"] for d in s["daily"]][-1] == "2026-11-15" and len(s["daily"]) == 14


@pytest.mark.parametrize(
    "path", ["/dashboard", "/dashboard/", "/dashboard/app.js", "/dashboard/app.css", "/dashboard/nope"]
)
async def test_dashboard_security_headers(http, path: str) -> None:
    r = await http.get(path)
    csp = r.headers["content-security-policy"]
    for directive in (
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self'",
        "img-src 'self' data:",
        "connect-src 'self'",
        "frame-ancestors 'none'",
        "base-uri 'none'",
        "form-action 'none'",
    ):
        assert directive in csp.split("; ")
    assert "unsafe" not in csp
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "no-referrer"


@pytest.mark.parametrize("path", ["/dashboard", "/dashboard/", "/dashboard/app.js"])
async def test_dashboard_answers_head_with_the_same_headers(http, path: str) -> None:
    r = await http.head(path)
    assert r.status_code == 200 and "frame-ancestors 'none'" in r.headers["content-security-policy"]


async def test_dashboard_files_have_nothing_the_csp_would_block(http) -> None:
    page = (await http.get("/dashboard")).text
    script = (await http.get("/dashboard/app.js")).text
    assert not re.search(r"<style|\sstyle=|\son[a-z]+=|<script(?![^>]*\ssrc=)", page)
    assert not re.search(r"cssText|setAttribute\(\s*[\"']style|innerHTML|\beval\(|style: [`\"']", script)
