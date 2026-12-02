"""제작 기록 삭제(숨김)·되돌리기 (12/02): 저장소 열기·숨김·되돌림·대표 캐릭터 거절·skill."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ax_contracts.schemas import AgentRequest, RequestMeta, TaskStatus
from marketing_agent import creative_records as cr
from marketing_agent import handlers


@pytest.fixture(autouse=True)
def mem_store():
    s = cr.CreativeRecords(":memory:")
    cr.set_store(s)
    yield s
    cr.set_store(None)


def _run(skill: str, inp: dict):
    req = AgentRequest(
        meta=RequestMeta(
            context_id="ctx_test_hide",
            token="t",
            idempotency_key="k1",
            deadline=datetime.now(UTC) + timedelta(seconds=60),
        ),
        skill=skill,
        input=inp,
    )
    return asyncio.run(handlers.HANDLERS[skill](req))


def test_old_db_without_deleted_columns_opens_and_gains_them(tmp_path) -> None:  # noqa: ANN001
    path = str(tmp_path / "old.db")
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE marketing_creative_records (record_id TEXT PRIMARY KEY,"
        " created_at TEXT NOT NULL, note TEXT, story TEXT, shots INTEGER, thumbnail TEXT,"
        " sheet TEXT NOT NULL, storyboard TEXT, storyboard_at TEXT)"
    )
    conn.execute(
        "INSERT INTO marketing_creative_records (record_id, created_at, sheet)"
        " VALUES (?, ?, ?)",
        ("CR-aaaaaaaaaaaa", "2026-11-01T00:00:00+00:00", json.dumps({"summary_ko": "옛"})),
    )
    conn.commit()
    conn.close()
    store = cr.CreativeRecords(path)
    info = store._conn.execute("PRAGMA table_info(marketing_creative_records)")
    assert {"deleted_at", "deleted_by"} <= {r["name"] for r in info}
    (item,) = store.list()
    assert item["record_id"] == "CR-aaaaaaaaaaaa" and item["deleted_at"] is None
    assert store.hide("CR-aaaaaaaaaaaa", "태윤") == "ok"
    assert store.list() == []
    cr.CreativeRecords(path)  # 두 번째 열기도 괜찮다


def test_hide_unhide_list_and_list_deleted(mem_store: cr.CreativeRecords) -> None:
    a = mem_store.add_sheet({"summary_ko": "a"}, None, None)
    b = mem_store.add_sheet({"summary_ko": "b"}, None, None)
    assert mem_store.hide(a, "태윤") == "ok"
    assert [i["record_id"] for i in mem_store.list()] == [b]
    assert {i["record_id"] for i in mem_store.list(include_deleted=True)} == {a, b}
    (gone,) = mem_store.list_deleted()
    assert gone["record_id"] == a and gone["deleted_by"] == "태윤" and gone["deleted_at"]
    assert mem_store.get(a) is not None  # 기록은 남는다
    first_at = gone["deleted_at"]
    assert mem_store.hide(a, "다른 사람") == "ok"  # 다시 숨겨도 처음 기록 그대로
    assert mem_store.list_deleted()[0]["deleted_at"] == first_at
    assert mem_store.unhide(a) is True
    assert mem_store.unhide(a) is False  # 이미 되돌림
    assert {i["record_id"] for i in mem_store.list()} == {a, b}
    assert mem_store.list_deleted() == []


def test_hide_missing_record(mem_store: cr.CreativeRecords) -> None:
    assert mem_store.hide("CR-ffffffffffff", "x") == "not_found"
    assert mem_store.unhide("CR-ffffffffffff") is False


def test_brand_character_cannot_be_hidden(mem_store: cr.CreativeRecords) -> None:
    rid = mem_store.add_sheet({"summary_ko": "대표"}, None, None)
    mem_store.mark_brand(rid, "태윤")
    assert mem_store.hide(rid, "태윤") == "brand_character"
    assert [i["record_id"] for i in mem_store.list()] == [rid]
    mem_store.unmark_brand(rid)
    assert mem_store.hide(rid, "태윤") == "ok"


def test_deleted_records_are_not_trimmed(
    mem_store: cr.CreativeRecords, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cr, "KEEP", 2)
    first = mem_store.add_sheet({"summary_ko": "0"}, None, None)
    mem_store.hide(first, "x")
    for i in range(4):
        mem_store.add_sheet({"summary_ko": str(i)}, None, None)
    assert [i["record_id"] for i in mem_store.list_deleted()] == [first]
    assert len(mem_store.list()) == 2  # 보이는 기록은 KEEP개만 남는다


def test_skills_hide_unhide_and_list(mem_store: cr.CreativeRecords) -> None:
    rid = mem_store.add_sheet({"summary_ko": "x"}, None, None)
    done = _run("creative_record_hide", {"record_id": rid, "who": "태윤"})
    assert done.status == TaskStatus.COMPLETED and done.output["deleted"] is True
    assert _run("creative_records_list", {}).output["items"] == []
    shown = _run("creative_records_list", {"include_deleted": True}).output["items"]
    assert [i["record_id"] for i in shown] == [rid] and shown[0]["deleted_by"] == "태윤"
    back = _run("creative_record_unhide", {"record_id": rid})
    assert back.status == TaskStatus.COMPLETED and back.output["deleted"] is False
    assert _run("creative_record_unhide", {"record_id": rid}).outcome == "not_found"


def test_skill_refuses_brand_character_and_missing(mem_store: cr.CreativeRecords) -> None:
    rid = mem_store.add_sheet({"summary_ko": "x"}, None, None)
    mem_store.mark_brand(rid, "태윤")
    refused = _run("creative_record_hide", {"record_id": rid, "who": "태윤"})
    assert refused.status == TaskStatus.FAILED and refused.outcome == "brand_character"
    assert "표시를 먼저 떼야" in refused.output["message"]
    missing = _run("creative_record_hide", {"record_id": "CR-ffffffffffff"})
    assert missing.outcome == "not_found"


def test_cards_list_the_new_skills_for_dashboard_api_only() -> None:
    backend = Path(__file__).resolve().parents[3]
    for card_path in (
        backend / "domains" / "marketing" / "agent-card.json",
        backend / "services" / "coupon" / "agent-card.json",
    ):
        skills = {s["id"]: s for s in json.loads(card_path.read_text(encoding="utf-8"))["skills"]}
        for name in ("creative_record_hide", "creative_record_unhide"):
            assert skills[name]["allowed_requesters"] == ["dashboard-api"]
            assert skills[name]["grade"] == "read"
