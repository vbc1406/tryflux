"""Found by a local live run on 2026-12-24."""

from __future__ import annotations

import pytest

from flux_os.client import Obj
from flux_os.providers import _retryable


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
