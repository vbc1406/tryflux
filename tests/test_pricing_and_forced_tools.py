"""Long-context and scheduled prices, and forced tool calls on models that reject them."""

from __future__ import annotations

from datetime import date

import pytest

from flux_os import Catalog, Router
from flux_os.router import RoutingError

TOOL = [{"type": "function", "function": {"name": "send_email", "parameters": {"type": "object"}}}]
MSG = [{"role": "user", "content": "Email Bob the report"}]
NAMED = {"type": "function", "function": {"name": "send_email"}}


@pytest.mark.parametrize(
    ("model", "threshold", "short", "long"),
    [
        ("claude-haiku-5-5", 100_000, (0.1, 0.5), (0.5, 2.5)),
        ("gemini-3.1-pro-preview", 200_000, (2.0, 12.0), (4.0, 18.0)),
        ("gpt-6.3-astra", 272_000, (8.0, 40.0), (16.0, 60.0)),
        ("gpt-5.6-sol", 272_000, (5.0, 30.0), (10.0, 45.0)),
    ],
)
def test_long_context_requests_pay_the_long_rate(model, threshold, short, long) -> None:
    m = Catalog.load().get(model)
    assert m is not None
    assert m.prices(threshold) == short
    assert m.prices(threshold + 1) == long
    assert m.estimate_cost(threshold + 1, 0) == pytest.approx((threshold + 1) * long[0] / 1e6)


def test_every_openai_model_has_a_long_context_tier() -> None:
    for m in Catalog.load().models:
        if m.provider == "openai":
            assert m.long_context_over == 272_000, m.id


def test_announced_price_change_applies_from_its_date() -> None:
    m = Catalog.load().get("gemini-3.8-flash")
    assert m is not None
    assert m.prices(on=date(2026, 12, 31)) == (0.75, 3.75)
    assert m.prices(on=date(2027, 1, 1)) == (1.5, 7.5)


@pytest.mark.parametrize("choice", ["required", NAMED])
def test_forced_tool_calls_skip_models_that_reject_them(keys, choice) -> None:
    d = Router(Catalog.load()).route(MSG, tools=TOOL, tool_choice=choice)
    assert all(m.forced_tools for m in d.candidates)


@pytest.mark.parametrize("choice", [None, "auto", "none"])
def test_unforced_tool_calls_keep_every_model(keys, choice) -> None:
    d = Router(Catalog.load()).route(MSG, tools=TOOL, tool_choice=choice)
    assert any(not m.forced_tools for m in d.candidates)


def test_forced_tool_call_with_only_rejecting_models_says_why(keys, monkeypatch) -> None:
    monkeypatch.setenv("FLUX_OS_ONLY_MODELS", "claude-sonnet-5-6")
    with pytest.raises(RoutingError, match="forced tool_choice"):
        Router(Catalog.load()).route(MSG, tools=TOOL, tool_choice="required")
