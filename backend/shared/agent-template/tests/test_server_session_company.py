"""화면용 HTTP 경로는 로그인 세션의 회사로 읽는다 (11/24 누비투어 연결)."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ax_agent_template import company_scope
from ax_agent_template import human_auth as ha


@pytest.fixture
def client(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv(ha.SESSION_SECRET_ENV, "s" * 40)  # 테스트용 자리값

    @app.get("/api/whose")
    def whose() -> dict:
        return {"data": {"company": company_scope.active()}}

    return TestClient(app)


def _session(company_id: str | None = None, **kwargs) -> dict[str, str]:
    token, _ = ha.issue_session(
        account_id="acc-1", name="관리자", role="admin", company_id=company_id, **kwargs
    )
    return {"Authorization": f"Bearer {token}"}


def test_a_session_of_another_company_reads_that_company(client: TestClient) -> None:
    res = client.get("/api/whose", headers=_session("nubi", company_role="admin"))
    assert res.json()["data"]["company"] == "nubi"


def test_catbooks_session_scopes_catbooks_shared_and_anonymous_see_no_company(
    client: TestClient,
) -> None:
    # 11/27: 캣북스 세션도 캣북스를 건다(예전에는 회사 없음 → 다른 회사 건까지 보였다)
    for headers in (
        _session("catbooks", company_role="admin"),
        _session("shop-demo", company_role="admin"),  # 별칭도 캣북스
    ):
        assert client.get("/api/whose", headers=headers).json()["data"]["company"] == "catbooks"
    # 세션 회사가 없으면 회사 없음(`NOBODY`, 캣북스 아님, 11/30). 아무 건도 안 보인다
    for headers in (
        {"Authorization": "Bearer shared-human-token"},
        {"Authorization": "Bearer axs1.broken.token"},
        {},
    ):
        company = client.get("/api/whose", headers=headers).json()["data"]["company"]
        assert company == company_scope.NOBODY


def test_no_company_session_does_not_fall_back_to_catbooks_scope(client: TestClient) -> None:
    headers = {"Authorization": _session(no_company=True)["Authorization"]}
    # 소속 없는 세션은 회사 없음(업무 경로는 각 경로의 인증 검사가 403으로 막는다)
    company = client.get("/api/whose", headers=headers).json()["data"]["company"]
    assert company == company_scope.NOBODY


def test_no_company_request_sees_no_company_rows(client: TestClient, app: FastAPI) -> None:
    @app.get("/api/rows")
    def rows() -> dict:
        all_rows = [None, "shop-demo", "catbooks", "nubitour"]
        return {"data": [t for t in all_rows if company_scope.visible(t)]}

    assert client.get("/api/rows").json()["data"] == []
    catbooks = client.get("/api/rows", headers=_session("catbooks", company_role="admin"))
    assert catbooks.json()["data"] == [None, "shop-demo", "catbooks"]
    nubi = client.get("/api/rows", headers=_session("nubitour", company_role="admin"))
    assert nubi.json()["data"] == ["nubitour"]


def test_startup_routines_run_as_the_install_company() -> None:
    import asyncio

    from ax_agent_template.server import SessionCompanyScope

    seen: list[str | None] = []

    async def inner(scope: dict, receive: object, send: object) -> None:
        async def routine() -> None:  # 시작할 때 띄운 루틴(작업)이 회사를 잇는다
            seen.append(company_scope.active())

        await asyncio.create_task(routine())

    asyncio.run(SessionCompanyScope(inner)({"type": "lifespan"}, None, None))
    assert seen == [company_scope.CATBOOKS]
    assert company_scope.active() is None


def test_verified_service_token_names_the_company(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """11/30: 세션 없는 서비스 호출은 검증된 토큰이 실은 `X-AX-Company`로만 회사를 정한다."""
    monkeypatch.setenv("AX_AGENT_TOKENS", "admin=admin-test-token")
    admin = {"Authorization": "Bearer admin-test-token"}
    whose = "/api/whose"
    assert (
        client.get(whose, headers={**admin, "X-AX-Company": "nubi"}).json()["data"]["company"]
        == "nubi"
    )
    bad = client.get(whose, headers={**admin, "X-AX-Company": "../x"}).json()["data"]["company"]
    assert bad == company_scope.NOBODY  # 형식이 틀리면 캣북스가 아니라 없는 회사
    forged = {"Authorization": "Bearer nope", "X-AX-Company": "nubi"}
    assert client.get(whose, headers=forged).json()["data"]["company"] == company_scope.NOBODY
    assert client.get(whose, headers=admin).json()["data"]["company"] == company_scope.NOBODY
