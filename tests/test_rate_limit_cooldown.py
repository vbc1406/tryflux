"""A model that answered 429 is tried last for a while, instead of first on every request."""

from __future__ import annotations

import httpx
import pytest

from flux_os import Catalog, FluxOS

EASY = {"model": "auto", "messages": [{"role": "user", "content": "hi"}], "max_tokens": 50}


async def test_rate_limited_model_is_demoted_on_the_next_request(flux: FluxOS, fake) -> None:
    first_choice = flux.route(EASY["messages"]).model
    fake.fail[first_choice.upstream_id] = 429
    _, info = await flux.dispatch(EASY)
    assert info.attempts[0]["model"] == first_choice.id and info.attempts[0]["status"] == 429
    calls_before = len(fake.calls)
    _, info = await flux.dispatch(EASY)
    assert info.attempts == [{"model": info.model.id, "status": 200}]  # no wasted attempt
    assert fake.models_called[calls_before:] == [info.model.upstream_id]
    assert info.model.id != first_choice.id


async def test_cooldown_expires(flux: FluxOS, fake, monkeypatch: pytest.MonkeyPatch) -> None:
    import flux_os.client as client

    now = [1000.0]
    monkeypatch.setattr(client.time, "monotonic", lambda: now[0])
    first_choice = flux.route(EASY["messages"]).model
    fake.fail[first_choice.upstream_id] = 429
    await flux.dispatch(EASY)
    del fake.fail[first_choice.upstream_id]
    now[0] += 31  # default cooldown is 30 s
    _, info = await flux.dispatch(EASY)
    assert info.model.id == first_choice.id


async def test_retry_after_header_sets_the_cooldown(keys, monkeypatch: pytest.MonkeyPatch) -> None:
    import flux_os.client as client

    now = [1000.0]
    monkeypatch.setattr(client.time, "monotonic", lambda: now[0])
    limited: set[str] = set()

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        model = json.loads(request.content)["model"]
        if model in limited:
            return httpx.Response(
                429, headers={"retry-after": "120"}, json={"error": {"message": "slow down"}}
            )
        return httpx.Response(
            200,
            json={
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": model,
                "choices": [
                    {"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
        )

    flux = FluxOS(catalog=Catalog.load(), transport=httpx.MockTransport(handler))
    first_choice = flux.route(EASY["messages"]).model
    limited.add(first_choice.upstream_id)
    await flux.dispatch(EASY)
    limited.clear()
    now[0] += 60  # past the 30 s default, inside the provider's 120 s
    _, info = await flux.dispatch(EASY)
    assert info.model.id != first_choice.id
    now[0] += 61
    _, info = await flux.dispatch(EASY)
    assert info.model.id == first_choice.id


async def test_pinned_model_is_still_called_while_cooling(flux: FluxOS, fake) -> None:
    fake.fail["gpt-5.5"] = 429
    from flux_os.client import UpstreamError

    with pytest.raises(UpstreamError):
        await flux.dispatch({**EASY, "model": "gpt-5.5"})
    del fake.fail["gpt-5.5"]
    _, info = await flux.dispatch({**EASY, "model": "gpt-5.5"})
    assert info.model.id == "gpt-5.5"


async def test_every_candidate_cooling_keeps_the_original_order(flux: FluxOS, fake) -> None:
    decision, candidates = flux._decide(EASY, None)
    for m in candidates:
        flux._cool(m.id, None)
    _, again = flux._decide(EASY, None)
    assert [m.id for m in again] == [m.id for m in candidates]
