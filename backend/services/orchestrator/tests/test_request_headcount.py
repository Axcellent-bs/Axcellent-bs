"""고객 의뢰 "팀별 인원 조회": 총괄이 인사 카드를 모아야 인사에게 시킬 수 있다.

카드는 레포의 실제 `agent-card.json`을 총괄의 실제 수집기(`http_card_fetcher`)로 읽는다. 접어 둔
인수인계 서비스는 띄우지 않은 서버처럼 404다.
"""

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from ax_contracts.schemas import AgentRequest, AgentResult, TaskStatus
from ax_orchestrator import request_tasks
from ax_orchestrator.engine import Engine
from ax_orchestrator.main import DEPTS, app, state
from ax_orchestrator.manager import IncidentManager
from ax_orchestrator.real import http_card_fetcher
from ax_orchestrator.registry import Registry
from ax_orchestrator.request_classifier import Classification
from ax_orchestrator.usage import UsageRecorder

BACKEND = Path(__file__).resolve().parents[3]
NOT_RUNNING = {"handover"}  # run_all.sh가 띄우지 않는 접어 둔 서비스


def _serve_card(request: httpx.Request) -> httpx.Response:
    host = request.url.host
    for folder in (BACKEND / "services" / host, BACKEND / "domains" / host):
        path = folder / "agent-card.json"
        if host not in NOT_RUNNING and path.is_file():
            return httpx.Response(200, json=json.loads(path.read_text(encoding="utf-8")))
    return httpx.Response(404)


async def _real_cards() -> Registry:
    registry = Registry()
    async with httpx.AsyncClient(transport=httpx.MockTransport(_serve_card)) as client:
        await registry.load(DEPTS, http_card_fetcher(client))
    return registry


def test_every_agent_in_the_request_task_list_has_its_card_collected() -> None:
    wanted = {
        step.dept
        for task in request_tasks.TASKS
        for step in task.steps
        if step.dept and step.kind != request_tasks.SELF_KIND
    }
    assert wanted - set(DEPTS) == set()


@pytest.mark.asyncio
async def test_a_headcount_request_is_sent_to_hr(monkeypatch) -> None:
    for name in ("AX_ENABLED_SERVICES", "AX_ENABLED_SERVICES_FILE", "AX_HR_URL", "AX_ORG_URL"):
        monkeypatch.delenv(name, raising=False)
    sent: list[tuple[str, AgentRequest]] = []

    async def caller(dept: str, req: AgentRequest) -> AgentResult:
        sent.append((dept, req))
        return AgentResult(meta=req.meta, status=TaskStatus.COMPLETED, outcome="team_headcount")

    class LLM:
        async def structured(self, prompt, schema, *, untrusted=None):  # noqa: ANN001, ANN202
            return Classification(
                kind="request", task="team_headcount", confidence=0.9, reason="r"
            )

    engine = Engine(await _real_cards(), caller)
    manager = IncidentManager(engine, lambda: None)  # type: ignore[arg-type]
    got = await manager.request_intake.receive("member", "12월 팀별 인원 알려 주세요", LLM())
    await manager.request_runner.wait_idle()

    row = manager.work_requests.get(got.request_id)
    step = next(iter(row["steps"].values()))
    assert (step.get("reason_code"), step["status"]) == (None, "completed")
    assert row["status"] == "done"
    assert [(dept, req.skill) for dept, req in sent] == [("hr", "team_headcount")]
    assert sent[0][1].input["month"].endswith("-12")


def test_the_mock_screen_lists_hr_with_the_headcount_skill(monkeypatch) -> None:
    monkeypatch.setattr(state, "mock", True)
    monkeypatch.setattr(state, "latency", 0.0)
    monkeypatch.setattr(state, "manager", None)
    monkeypatch.setattr(state, "usage", UsageRecorder())
    with TestClient(app) as client:
        agents = {d["name"]: d for d in client.get("/api/departments").json()["data"]}
    assert "hr" in agents
    assert agents["hr"]["available"] is True, agents["hr"]["unavailable_reason"]
    assert [s["id"] for s in agents["hr"]["skills"]] == ["team_headcount"]
