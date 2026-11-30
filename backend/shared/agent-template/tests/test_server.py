import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ax_agent_template import server
from ax_agent_template.server import create_agent_app


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app)


def test_agent_card_and_health(client: TestClient) -> None:
    card = client.get("/.well-known/agent-card.json").json()
    assert card["name"] == "echo_agent"
    assert card["skills"][0]["allowed_requesters"] == ["orchestrator"]
    assert client.get("/health").json() == {"data": {"status": "ok"}, "meta": {}}


def test_happy_path_and_requester_comes_from_token(client, request_body) -> None:
    body = request_body(requester="finance")  # 본문의 requester는 무시한다
    result = client.post("/a2a", json=body).json()
    assert result["status"] == "completed"
    assert result["meta"]["requester"] == "orchestrator"
    assert result["output"]["input"] == {"n": 1}


def test_same_input_gives_same_result(client, request_body) -> None:
    first = client.post("/a2a", json=request_body()).json()
    second = client.post("/a2a", json=request_body()).json()
    assert first["output"] == second["output"]
    assert first["status"] == second["status"]


def test_missing_context_id_is_bad_request(client, request_body) -> None:
    body = request_body()
    del body["meta"]["context_id"]
    response = client.post("/a2a", json=body)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "MISSING_CONTEXT"


def test_missing_tenant_id_passes_with_default_company(client, request_body, monkeypatch) -> None:
    monkeypatch.delenv("AX_DEFAULT_COMPANY", raising=False)
    body = request_body()
    body["meta"].pop("tenant_id", None)
    assert client.post("/a2a", json=body).json()["status"] == "completed"


def test_missing_tenant_id_is_no_company_not_the_default(client, request_body, monkeypatch) -> None:
    """11/30: 회사 칸이 없으면 기본 회사(`AX_DEFAULT_COMPANY`)로 채우지 않고 회사 없음으로 받는다
    (받는 회사는 `test_company_scope`가 본다)."""
    from ax_agent_template import company_scope

    monkeypatch.setenv("AX_DEFAULT_COMPANY", "nubi")
    body = request_body()
    body["meta"].pop("tenant_id", None)
    assert client.post("/a2a", json=body).json()["status"] == "completed"
    assert server._missing_tenant() == company_scope.NOBODY


def test_missing_tenant_id_reaches_handler_as_no_company(client, request_body) -> None:
    """11/30 회귀: 키가 없으면 계약 기본값(shop-demo)이 meta에 채워져, meta.tenant_id로
    회사를 고르는 핸들러(판매 skill)는 캣북스 기록을 읽고 카탈로그는 회사 없음(공통)으로
    골랐다. 핸들러도 회사 없음을 본다."""
    from ax_agent_template import company_scope

    body = request_body()
    body["meta"].pop("tenant_id", None)
    assert client.post("/a2a", json=body).json()["meta"]["tenant_id"] == company_scope.NOBODY
    sent = request_body(tenant_id="shop-demo")
    assert client.post("/a2a", json=sent).json()["meta"]["tenant_id"] == "shop-demo"


def test_empty_tenant_id_is_still_rejected(client, request_body) -> None:
    body = request_body()
    body["meta"]["tenant_id"] = ""
    response = client.post("/a2a", json=body)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "MISSING_CONTEXT"


def test_invalid_json_is_bad_request(client) -> None:
    response = client.post("/a2a", content=b"not json")
    assert response.status_code == 400


def test_bad_token_is_rejected(client, request_body) -> None:
    result = client.post("/a2a", json=request_body(token="plain-token")).json()
    assert result["status"] == "rejected"
    assert result["outcome"] == "UNAUTHORIZED"


def test_token_is_rejected_outside_mock_mode(client, request_body, real_mode) -> None:
    result = client.post("/a2a", json=request_body()).json()
    assert result["outcome"] == "UNAUTHORIZED"


def test_loop_is_rejected(client, request_body) -> None:
    body = request_body(path=["orchestrator", "echo_agent"])
    result = client.post("/a2a", json=body).json()
    assert result["status"] == "rejected"
    assert result["outcome"] == "LOOP_DETECTED"


def test_hop_limit_goes_to_escalation_queue(client, request_body) -> None:
    path = ["orchestrator", "planning", "support", "marketing"]
    result = client.post("/a2a", json=request_body(path=path)).json()
    assert result["status"] == "rejected"
    assert result["outcome"] == "HOP_LIMIT"
    assert len(server.MOCK_ESCALATIONS) == 1
    escalation = server.MOCK_ESCALATIONS[0]
    assert escalation.context_id == "ctx_req_test"
    assert escalation.path == path


def test_three_hops_is_still_allowed(client, request_body) -> None:
    path = ["orchestrator", "planning", "support"]
    assert client.post("/a2a", json=request_body(path=path)).json()["status"] == "completed"


def test_acl_and_unknown_skill_are_rejected(client, request_body) -> None:
    denied = client.post("/a2a", json=request_body(token="mock:finance")).json()
    assert (denied["status"], denied["outcome"]) == ("rejected", "FORBIDDEN_SKILL")
    unknown = client.post("/a2a", json=request_body(skill="nope")).json()
    assert (unknown["status"], unknown["outcome"]) == ("rejected", "FORBIDDEN_SKILL")


def test_expired_deadline_is_canceled(client, request_body) -> None:
    result = client.post("/a2a", json=request_body(deadline_in=-5)).json()
    assert result["status"] == "canceled"
    assert result["outcome"] == "TIMEOUT"


def test_handler_error_is_failed_without_leaking_details(client, request_body) -> None:
    result = client.post("/a2a", json=request_body("boom")).json()
    assert result["status"] == "failed"
    assert result["outcome"] == "handler_error"
    assert "의도한 오류" not in str(result)


def test_invalid_handler_output_is_failed(client, request_body) -> None:
    result = client.post("/a2a", json=request_body("broken_output")).json()
    assert (result["status"], result["outcome"]) == ("failed", "INVALID_OUTPUT")


def test_handlers_must_match_card_skills(card, handlers) -> None:
    with pytest.raises(ValueError, match="핸들러 없음"):
        create_agent_app(card, {"echo": handlers["echo"]})
    with pytest.raises(ValueError, match="카드에 없음"):
        create_agent_app(card, {**handlers, "extra": handlers["echo"]})


SECRET = "mock:orchestrator"


@pytest.mark.parametrize(
    ("skill", "meta_extra", "expected_status"),
    [
        ("echo", {}, "completed"),
        ("boom", {}, "failed"),
        ("broken_output", {}, "failed"),
        ("nope", {}, "rejected"),
        ("echo", {"deadline_in": -5}, "canceled"),
        ("echo", {"path": ["echo_agent"]}, "rejected"),
        ("echo", {"path": ["a", "b", "c", "d"]}, "rejected"),
    ],
)
def test_result_never_echoes_request_token(
    client, request_body, skill, meta_extra, expected_status
) -> None:
    result = client.post("/a2a", json=request_body(skill, token=SECRET, **meta_extra)).json()
    assert result["status"] == expected_status
    assert result["meta"]["token"] == ""
    assert SECRET not in str(result)


def test_unauthorized_result_never_echoes_request_token(client, request_body) -> None:
    result = client.post("/a2a", json=request_body(token="plain-secret-token")).json()
    assert result["outcome"] == "UNAUTHORIZED"
    assert "plain-secret-token" not in str(result)
