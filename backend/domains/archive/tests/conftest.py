"""아카이브 테스트 공통 부품: 고정 시계와 가상 시드를 가진 `Services`를 테스트마다 새로 만든다."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from archive_agent.config import ArchiveSettings, ManualClock
from archive_agent.services import Services, build_services, set_services


@pytest.fixture(autouse=True)
def _mock_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_TEMPLATE_MOCK", "1")
    monkeypatch.setenv("HR_MOCK", "1")


@pytest.fixture
def clock() -> ManualClock:
    return ManualClock()


@pytest.fixture
def svc(clock: ManualClock) -> Services:
    services = build_services(ArchiveSettings(mock=True), clock=clock)
    set_services(services)
    yield services
    set_services(None)
    services.store.close()


@pytest.fixture(autouse=True)
def _catbooks_request() -> Iterator[None]:
    """서버가 요청마다 회사를 거는 것처럼(skill = meta.tenant_id, 화면 = 세션, 시작 루틴 = 캣북스)
    시험도 캣북스 요청 안에서 돈다. 회사 모르는 길은 `company_scope.no_company()`로 따로 시험한다
    (11/30: 회사가 안 걸리면 아무것도 안 보인다)."""
    from ax_agent_template import company_scope

    with company_scope.using(company_scope.CATBOOKS):
        yield



@pytest.fixture(autouse=True)
def _catbooks_http(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """시험은 캣북스를 명시해 돈다(11/30, `testing.catbooks_test`). 회사 모르는 길은
    `@pytest.mark.no_company_http`로 따로 시험한다."""
    from ax_agent_template.testing import catbooks_test

    with catbooks_test(request, monkeypatch):
        yield
