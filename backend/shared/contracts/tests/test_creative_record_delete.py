"""제작 기록 삭제(12/02): 추가만, 새 칸은 선택이고 기본값이 예전 동작이다."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from ax_contracts.schemas.marketing_creative import (
    CreativeRecordHideInput,
    CreativeRecordsListInput,
    CreativeRecordSummary,
    CreativeRecordUnhideInput,
)

RID = "CR-0123456789ab"


def test_old_list_input_keeps_the_old_behavior() -> None:
    assert CreativeRecordsListInput.model_validate({"limit": 10}).include_deleted is False
    assert CreativeRecordsListInput().include_deleted is False


def test_old_summary_reads_without_deleted_fields() -> None:
    row = CreativeRecordSummary.model_validate(
        {"record_id": RID, "created_at": "2026-11-01T00:00:00+00:00", "summary_ko": "x"}
    )
    assert row.deleted_at is None and row.deleted_by is None


def test_hide_and_unhide_inputs() -> None:
    assert CreativeRecordHideInput(record_id=RID).who is None
    assert CreativeRecordHideInput(record_id=RID, who="태윤").who == "태윤"
    assert CreativeRecordUnhideInput(record_id=RID).record_id == RID
    with pytest.raises(ValidationError):
        CreativeRecordHideInput(record_id="nope")
