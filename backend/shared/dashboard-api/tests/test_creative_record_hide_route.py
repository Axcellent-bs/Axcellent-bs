"""제작 기록 삭제(숨김) 경로 (12/02): 진행 중 의뢰가 쓰면 막고, 끝난 의뢰는 막지 않는다."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from ax_contracts.schemas import AgentRequest, AgentResult, TaskStatus
from ax_dashboard_api import marketing_client, relay
from ax_dashboard_api.main import app

BASE = "/api/dashboard/marketing/creative-records"
RID = "CR-0123456789ab"
OTHER = "CR-ffffffffffff"


class Fake:
    def __init__(self) -> None:
        self.calls: list[AgentRequest] = []
        self.status = TaskStatus.COMPLETED
        self.outcome: str | None = None
        self.output: dict = {"record_id": RID, "deleted": True}

    async def __call__(self, target: str, request: AgentRequest) -> AgentResult:
        assert target == "marketing"
        self.calls.append(request)
        return AgentResult(
            meta=request.meta, status=self.status, outcome=self.outcome, output=self.output
        )


class Orchestrator:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []
        self.down = False
        self.requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.down:
            raise httpx.ConnectError("down")
        return httpx.Response(200, json={"data": self.rows, "meta": {}})


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Fake:
    f = Fake()
    monkeypatch.delenv("DASHBOARD_MOCK", raising=False)
    monkeypatch.delenv("AGENT_TEMPLATE_MOCK", raising=False)
    monkeypatch.setenv("DASHBOARD_API_TOKEN", "test-token")
    monkeypatch.setattr(marketing_client, "SEND", f)
    return f


@pytest.fixture
def orch():
    o = Orchestrator()
    relay.use_client(httpx.AsyncClient(transport=httpx.MockTransport(o.handle)))
    yield o
    relay.use_client(None)


@pytest.fixture
def client(fake: Fake, orch: Orchestrator) -> TestClient:
    return TestClient(app)


def _row(request_id: str, status: str, **kw: Any) -> dict[str, Any]:
    return {"request_id": request_id, "status": status, "steps": {}, **kw}


@pytest.mark.parametrize("status", ["running", "waiting", "received", "classified", "needs_human"])
def test_open_request_using_the_record_blocks_hide(
    client: TestClient, fake: Fake, orch: Orchestrator, status: str
) -> None:
    orch.rows = [_row("req_1", status, brand_character_record_id=RID)]
    res = client.post(f"{BASE}/{RID}/hide")
    assert res.status_code == 409
    err = res.json()["error"]
    assert err["code"] == "RECORD_IN_USE" and err["request_ids"] == ["req_1"]
    assert fake.calls == []
    assert orch.requests[0].url.path == "/api/requests"


def test_cast_and_prepare_result_also_count(
    client: TestClient, fake: Fake, orch: Orchestrator
) -> None:
    orch.rows = [
        _row("req_cast", "running", cast=[{"record_id": OTHER}, {"record_id": RID}]),
        _row("req_prep", "waiting", steps={"prepare": {"result_ref": RID}}),
        _row("req_other", "running", brand_character_record_id=OTHER),
    ]
    res = client.post(f"{BASE}/{RID}/hide")
    assert res.status_code == 409
    assert res.json()["error"]["request_ids"] == ["req_cast", "req_prep"]


def test_finished_request_does_not_block(
    client: TestClient, fake: Fake, orch: Orchestrator
) -> None:
    orch.rows = [
        _row("req_done", "done", brand_character_record_id=RID),
        _row("req_fail", "failed", steps={"prepare": {"result_ref": RID}}),
        _row("req_rej", "rejected", cast=[{"record_id": RID}]),
    ]
    res = client.post(f"{BASE}/{RID}/hide")
    assert res.status_code == 200
    sent = fake.calls[0]
    assert sent.skill == "creative_record_hide"
    assert sent.input["record_id"] == RID and sent.input["who"]


def test_orchestrator_down_refuses_instead_of_guessing(
    client: TestClient, fake: Fake, orch: Orchestrator
) -> None:
    orch.down = True
    assert client.post(f"{BASE}/{RID}/hide").status_code == 502
    assert fake.calls == []


def test_brand_character_refusal_is_409(client: TestClient, fake: Fake) -> None:
    fake.status, fake.outcome = TaskStatus.FAILED, "brand_character"
    fake.output = {"message": "대표 캐릭터는 표시를 먼저 떼야 삭제돼요"}
    res = client.post(f"{BASE}/{RID}/hide")
    assert res.status_code == 409 and res.json()["error"]["code"] == "BRAND_CHARACTER"


def test_unhide_and_deleted_list(client: TestClient, fake: Fake) -> None:
    fake.output = {"record_id": RID, "deleted": False}
    assert client.post(f"{BASE}/{RID}/unhide").status_code == 200
    assert (fake.calls[0].skill, fake.calls[0].input) == (
        "creative_record_unhide",
        {"record_id": RID},
    )
    fake.output = {"items": []}
    assert client.get(f"{BASE}?deleted=1&limit=20").status_code == 200
    assert fake.calls[1].skill == "creative_records_list"
    assert fake.calls[1].input == {"limit": 20, "include_deleted": True}
    assert client.get(BASE).status_code == 200
    assert fake.calls[2].input == {"limit": 50}


def test_hide_and_unhide_need_a_human_token(client: TestClient, fake: Fake) -> None:
    client.headers.pop("authorization", None)
    assert client.post(f"{BASE}/{RID}/hide").status_code == 401
    assert client.post(f"{BASE}/{RID}/unhide").status_code == 401
    assert fake.calls == []
