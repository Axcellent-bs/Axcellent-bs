"""회사를 모르는 요청은 아무것도 안 보인다 (11/30, 예진 님: 캣북스로 떨어지지 않는다)."""

from __future__ import annotations

import pytest

from ax_agent_template import company_scope
from ax_dashboard_api import envelope, handoffs


@pytest.mark.no_company_http
def test_request_company_without_session_is_nobody() -> None:
    assert envelope.session_company() is None
    assert envelope.request_company() == company_scope.NOBODY
    # 다른 부서를 부를 때도 회사 없음을 실어 받는 쪽이 기본값(shop-demo = 캣북스)으로 읽지 않게 한다
    assert envelope.tenant_meta() == {"tenant_id": company_scope.NOBODY}
    assert envelope.tenant_meta("nubi") == {"tenant_id": "nubi"}
    assert handoffs._tenant() == company_scope.NOBODY  # noqa: SLF001


@pytest.mark.no_company_http
def test_request_company_follows_the_scope_and_session() -> None:
    with company_scope.using("catbooks"):
        assert envelope.request_company() == "catbooks"
    token = envelope._SESSION_COMPANY.set("nubi")  # noqa: SLF001
    try:
        assert envelope.request_company() == "nubi"
        assert envelope.tenant_meta() == {"tenant_id": "nubi"}
    finally:
        envelope._SESSION_COMPANY.reset(token)  # noqa: SLF001
