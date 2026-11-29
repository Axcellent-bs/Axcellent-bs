"""시나리오: 아카이브가 전용 DB(`archive.db`)를 쓸 때 인사가 결정 카드를 아카이브에서 읽는지.

인사와 아카이브를 DB 파일을 따로 두고 띄운다(서버 없이 프로세스 안에서). 인사는 실제 모드
설정이고, 인사 → 아카이브 호출은 실제 `call_agent`가 아카이브 앱으로 보낸다(ASGI 전송).

- 아카이브에만 있는 결정 카드를 발령 근거로 저장할 수 있다
- 이전 스크립트가 남긴 `hr.db`의 옛 사본이 아니라 아카이브의 지금 상태로 판정한다
- 아카이브에 닿지 않으면 근거를 확인했다고 하지 않고 실패한다
- 인사 직접 대화의 "최근 결정"도 아카이브의 카드다
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from itertools import count
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from ax_contracts.schemas import Card

ORG = """
assignments:
  planning: {unit: 기획팀}
  dev: {unit: 개발팀}
"""
TITLE = "개발팀 인력 부족으로 기획팀 1명을 개발팀으로 이동하기로 확정했다"
_keys = count(1)


@pytest.fixture
def world(monkeypatch, tmp_path: Path):  # noqa: ANN001, ANN201
    from archive_agent import services as archive_services
    from archive_agent.config import ArchiveSettings
    from archive_agent.main import app as archive_app
    from ax_agent_template import client as a2a_client
    from ax_agent_template import config, routing
    from hr_agent import services as hr_services
    from hr_agent.clients.safety import MockGate
    from hr_agent.config import HrSettings
    from hr_agent.main import app as hr_app

    org = tmp_path / "org.yaml"
    org.write_text(ORG, encoding="utf-8")
    monkeypatch.setenv("AGENT_TEMPLATE_MOCK", "1")  # 토큰 mock:<이름>
    for name in ("AX_ENABLED_SERVICES", "HR_LLM_MODEL", "LLM_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(routing.ENABLED_FILE_ENV, str(tmp_path / "enabled_services.json"))
    monkeypatch.setattr(routing, "_enabled_cache", None)
    monkeypatch.setenv(routing.ORG_ENV, str(org))
    monkeypatch.setattr(routing, "_cache", None)

    link = SimpleNamespace(up=True)

    class ToArchive(httpx.AsyncBaseTransport):
        def __init__(self) -> None:
            self.inner = httpx.ASGITransport(app=archive_app)

        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            if not link.up:
                raise httpx.ConnectError("아카이브 꺼짐", request=request)
            return await self.inner.handle_async_request(request)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        a2a_client,
        "httpx",
        SimpleNamespace(
            AsyncClient=lambda: real_client(transport=ToArchive()),
            TimeoutException=httpx.TimeoutException,
            HTTPError=httpx.HTTPError,
        ),
    )

    archive = archive_services.build_services(
        ArchiveSettings(mock=True, db_path=str(tmp_path / "archive.db"))
    )
    archive_services.set_services(archive)
    hr = hr_services.build_services(
        HrSettings(mock=False, db_path=str(tmp_path / "hr.db")), llm=object(), seed=False
    )
    hr.gate = MockGate(hr.store, hr.clock)  # 안전 서버 없이 관문만 목
    hr_services.set_services(hr)
    try:
        # 실제 서버는 프로세스 하나가 서비스 하나다. skill 요청 밖(직접 대화)의 호출도 org 이름
        with config.agent_name_scope("org"):
            yield SimpleNamespace(archive=archive, hr=hr, client=TestClient(hr_app), link=link)
    finally:
        hr_services.set_services(None)
        archive_services.set_services(None)
        hr.store.close()
        archive.store.close()


def _write(svc, card_id: str, title: str = TITLE, **over) -> str:  # noqa: ANN001
    fields = {
        "card_id": card_id,
        "kind": "decision",
        "context_id": f"ctx_{card_id}",
        "title": title,
        "body": title,
        "author": "planning",
        "confidence": "high",
        "created_at": svc.clock(),
        "extra": {"decision": title},
    }
    asyncio.run(svc.memory.write_card(Card(**{**fields, **over})))
    return card_id


def _record(world, card_id: str, member: str = "emp_a") -> dict:  # noqa: ANN001
    n = next(_keys)
    body = {
        "meta": {
            "context_id": f"ctx_org_{n:04d}",
            "token": "mock:dashboard-api",
            "path": [],
            "deadline": (datetime.now(UTC) + timedelta(seconds=30)).isoformat(),
            "idempotency_key": f"org-basis-{n}",
        },
        "skill": "record_org_change",
        "input": {
            "member_id": member,
            "kind": "join",
            "to_team": "기획팀",
            "effective_date": "2026-11-01",
            "basis_card_id": card_id,
        },
    }
    return world.client.post("/a2a", json=body).json()


def _saved(world) -> int:  # noqa: ANN001
    return world.hr.store.one("SELECT COUNT(*) AS n FROM org_changes")["n"]


def test_a_card_only_the_archive_has_can_be_the_basis(world) -> None:  # noqa: ANN001
    card = _write(world.archive, "card_new1")

    res = _record(world, card)

    assert res["outcome"] == "drafted", res
    change = res["output"]["change"]
    assert change["basis_card_id"] == card and change["basis_title"] == TITLE


@pytest.mark.parametrize(
    "now",
    [{"status": "superseded", "superseded_by": "card_next"}, {"candidate": True}],
    ids=["superseded", "candidate"],
)
def test_the_archive_state_wins_over_the_old_copy_in_hr_db(world, now) -> None:  # noqa: ANN001
    _write(world.hr, "card_moved")  # 이전 스크립트는 원본(hr.db)을 지우지 않는다
    _write(world.archive, "card_moved", **now)

    res = _record(world, "card_moved")

    assert res["outcome"] == "NOT_BASIS_CARD", res
    assert _saved(world) == 0


def test_a_card_the_archive_does_not_have_is_unknown(world) -> None:  # noqa: ANN001
    _write(world.hr, "card_gone")

    res = _record(world, "card_gone")

    assert res["outcome"] == "UNKNOWN_CARD", res
    assert _saved(world) == 0


def test_an_unreachable_archive_is_not_treated_as_checked(world) -> None:  # noqa: ANN001
    _write(world.hr, "card_off")
    _write(world.archive, "card_off")
    world.link.up = False

    res = _record(world, "card_off")

    assert (res["status"], res["outcome"]) == ("failed", "ARCHIVE_UNAVAILABLE"), res
    assert _saved(world) == 0


def test_chat_recent_decisions_come_from_the_archive(world) -> None:  # noqa: ANN001
    from hr_agent.chat import facts

    _write(world.hr, "card_old", "옛 사본에만 있는 결정")
    _write(world.archive, "card_new2", "아카이브에 새로 쌓인 결정")

    got = asyncio.run(facts.collect(world.hr))

    assert got["recent_cards"] == [
        {"title": "아카이브에 새로 쌓인 결정", "decision": "아카이브에 새로 쌓인 결정"}
    ]


def test_chat_says_it_could_not_read_when_the_archive_is_off(world) -> None:  # noqa: ANN001
    from hr_agent.chat import facts

    _write(world.hr, "card_old", "옛 사본에만 있는 결정")
    world.link.up = False

    got = asyncio.run(facts.collect(world.hr))

    assert got["recent_cards"] == "결정 기록을 읽지 못했다"
