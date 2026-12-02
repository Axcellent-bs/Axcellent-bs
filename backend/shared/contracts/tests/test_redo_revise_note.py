"""다시 만들기(12/2): 새 칸 `revise_note`는 모두 선택 칸이라 예전 요청도 그대로 받는다."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from ax_contracts.schemas.data import TrendReportInput
from ax_contracts.schemas.planning import ReceiveInsightInput

INSIGHT = {
    "insight_id": "i1", "title": "t", "summary": "s", "skill": "trend_report_insight",
    "facts": [{"label": "a", "value": "1", "source": "s"}],
}  # fmt: skip


def test_trend_report_input_revise_note_is_optional_and_capped() -> None:
    assert TrendReportInput().revise_note is None
    assert TrendReportInput(revise_note="x" * 500).revise_note == "x" * 500
    with pytest.raises(ValidationError):
        TrendReportInput(revise_note="x" * 501)


def test_receive_insight_input_revise_note_is_optional_and_capped() -> None:
    assert ReceiveInsightInput.model_validate(INSIGHT).revise_note is None
    assert ReceiveInsightInput.model_validate({**INSIGHT, "revise_note": "더 짧게"}).revise_note
    with pytest.raises(ValidationError):
        ReceiveInsightInput.model_validate({**INSIGHT, "revise_note": "x" * 501})
