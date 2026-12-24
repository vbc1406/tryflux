"""Found by a local live run on 2026-12-24."""

from __future__ import annotations

import pytest

from flux_os import Catalog
from flux_os.client import Obj
from flux_os.providers import Upstream, _retryable


@pytest.mark.parametrize(
    "body",
    [
        '[{"error": {"code": 400, "message": "Invalid Auth key.", "status": "INVALID_ARGUMENT"}}]',
        '{"error": {"code": 400, "message": "API key not valid. Please pass a valid API key."}}',
    ],
)
def test_a_rejected_google_key_reroutes(body: str) -> None:
    assert _retryable(400, body)


def test_an_ordinary_bad_request_does_not_reroute() -> None:
    assert not _retryable(400, '{"error": {"message": "Invalid value for messages"}}')


def test_model_dump_can_exclude_none() -> None:
    message = Obj({"role": "assistant", "content": None})
    assert message.model_dump() == {"role": "assistant", "content": None}
    assert message.model_dump(exclude_none=True) == {"role": "assistant"}


@pytest.mark.parametrize(("model_id", "kept"), [("gpt-oss-20b", False), ("gpt-6-luna", False)])
def test_echoed_reasoning_text_is_not_sent_back(model_id: str, kept: bool) -> None:
    catalog = Catalog.load()
    model = catalog.get(model_id)
    assert model is not None
    history = [{"role": "assistant", "content": "hi", "reasoning_content": "r", "reasoning": "r"}]
    body = Upstream()._openai_body({"messages": history}, model, catalog.providers[model.provider])
    assert ("reasoning_content" in body["messages"][0]) is kept
    assert "reasoning_content" in history[0]  # the caller's history is left alone
