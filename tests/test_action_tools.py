"""Agent loops whose tools act on the world (send, delete, pay, ...) get a stronger model.

In the n8n email benchmark Claude Haiku 5.5 re-sent an already-sent email in 3 of 5 replays of the
same request; Sonnet 5.5 did not in 10. Read-only tools keep the cheaper bar.
"""

from __future__ import annotations

import pytest

from flux_os import Catalog, Router
from flux_os.router import has_action_tools


def _tool(name: str) -> dict:
    return {"type": "function", "function": {"name": name, "parameters": {"type": "object"}}}


ASK = [{"role": "user", "content": "Email each attendee their action items from today's meeting."}]


@pytest.fixture
def router(keys: None) -> Router:
    return Router(Catalog.load())


@pytest.mark.parametrize(
    ("names", "acts"),
    [
        (["send_email"], True),
        (["get_meeting_notes", "lookup_team", "send_email"], True),
        (["deleteRecord"], True),
        (["Create-Invoice"], True),
        (["transfer_funds"], True),
        (["book_meeting"], True),
        (["get_weather"], False),
        (["search_docs", "lookup_team", "read_file"], False),
        (["sender_lookup"], False),  # "sender" is not the verb "send"
        (["get_order_status", "search_messages"], False),  # reads that mention an action noun
        (["postMessage"], True),
        ([], False),
    ],
)
def test_action_tool_detection(names: list[str], acts: bool) -> None:
    assert has_action_tools([_tool(n) for n in names]) is acts


def test_action_tools_raise_the_bar_past_the_cheapest_tool_models(router: Router) -> None:
    read_only = router.route(ASK, tools=[_tool("get_meeting_notes"), _tool("lookup_team")])
    acting = router.route(ASK, tools=[_tool("get_meeting_notes"), _tool("send_email")])
    assert acting.quality_bar > read_only.quality_bar
    assert "action_tools" in acting.signals and "action_tools" not in read_only.signals
    assert acting.model.id not in ("claude-haiku-5-5", "gpt-oss-120b", "gpt-oss-20b", "gpt-6-luna")
    assert acting.model.output_cost >= read_only.model.output_cost


def test_action_tool_bar_can_be_switched_off(keys: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUX_OS_ACTION_TOOL_BAR", "0")
    r = Router(Catalog.load())
    read_only = r.route(ASK, tools=[_tool("lookup_team")])
    acting = r.route(ASK, tools=[_tool("send_email")])
    assert acting.quality_bar == read_only.quality_bar


def test_cheap_mode_keeps_its_discount_with_action_tools(router: Router) -> None:
    auto = router.route(ASK, tools=[_tool("send_email")])
    cheap = router.route(ASK, tools=[_tool("send_email")], mode="cheap")
    assert cheap.quality_bar < auto.quality_bar
