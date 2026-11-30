"""시나리오 시험 공용 설정: 시험 호출자는 캣북스를 명시한다(11/30).

서버는 회사를 모르는 요청(세션·검증된 `X-AX-Company`·skill 회사 칸 없음)에
아무것도 보여 주지 않는다.
시나리오의 목 사람 토큰·손으로 만든 요청은 캣북스 운영자의 호출이므로 `testing.catbooks_test`로
캣북스를 명시한다(검증 약화가 아니다). 총괄은 자기 의존성으로 회사를 건다.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest


@pytest.fixture(autouse=True)
def _catbooks_http(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    from ax_agent_template import company_scope
    from ax_agent_template.testing import catbooks_test

    if request.node.get_closest_marker("no_company_http") is None:
        from ax_orchestrator import auth

        monkeypatch.setattr(auth, "_unnamed_company", lambda: company_scope.CATBOOKS)
    with catbooks_test(request, monkeypatch):
        yield
