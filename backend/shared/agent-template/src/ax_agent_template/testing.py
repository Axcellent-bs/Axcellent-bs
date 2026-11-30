"""테스트 도우미: 내부 상태 초기화 픽스처.

부서 테스트는 conftest에서 `from ax_agent_template.testing import reset_state`로 가져온다.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from ax_agent_template import common_log, config, events, execute, routing


def clear_state() -> None:
    """에이전트 이름, 목 이벤트 버스·실행 카운터, 공통 로그, 조직도 캐시를 처음 상태로 되돌린다."""
    config.clear_agent_name()
    events.reset_mock_bus()
    execute.reset_mock_counter()
    common_log.reset_store()
    routing.reset_cache()


@pytest.fixture(autouse=True)
def reset_state() -> Iterator[None]:
    """매 테스트 시작·끝에 내부 상태를 초기화한다."""
    clear_state()
    yield
    clear_state()


NO_COMPANY_HTTP = "no_company_http"


def catbooks_http(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """시험의 HTTP 호출을 캣북스 호출로 만든다(11/30).

    서버는 세션·검증된 서비스 토큰의 `X-AX-Company`가 없으면 회사를 모르는 요청(`NOBODY`)으로 보고
    아무것도 보여 주지 않는다. 실제 화면·서비스는 늘 회사를 싣고 부르므로, 시험 클라이언트도 회사를
    밝히지 않은 호출은 캣북스가 밝힌 것으로 본다(검증 약화가 아니라 시험 호출자의 회사를 명시).
    회사 모르는 길을 시험하려면 `@pytest.mark.no_company_http`를 붙인다.
    """
    if request.node.get_closest_marker(NO_COMPANY_HTTP) is not None:
        return
    from ax_agent_template import company_scope, server

    original = server._service_company

    def named(headers: list[tuple[bytes, bytes]]) -> str | None:
        return original(headers) or company_scope.CATBOOKS

    monkeypatch.setattr(server, "_service_company", named)
    # 시험이 손으로 만든 skill 요청 JSON에 회사 칸이 없으면 캣북스가 부른 것으로(같은 이유)
    monkeypatch.setattr(server, "_missing_tenant", lambda: company_scope.CATBOOKS)


@contextmanager
def catbooks_test(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, *, body: bool = True
) -> Iterator[None]:
    """시험 몸통은 캣북스 요청 안에서, 회사를 밝히지 않은 시험 HTTP 호출은 캣북스 호출로(11/30).

    서버가 요청마다 회사를 거는 것처럼(skill = meta.tenant_id, 화면 = 세션, 시작 루틴 = 캣북스)
    시험도 캣북스를 명시해 돈다. 회사 모르는 길은 `@pytest.mark.no_company_http`나
    `company_scope.no_company()`로 따로 시험한다."""
    if request.node.get_closest_marker(NO_COMPANY_HTTP) is not None:
        yield
        return
    from ax_agent_template import company_scope

    catbooks_http(request, monkeypatch)
    if not body:  # 저장소를 만들 때 회사를 정해 두고 시험하는 부서(마케팅)는 HTTP만
        yield
        return
    with company_scope.using(company_scope.CATBOOKS):
        yield
