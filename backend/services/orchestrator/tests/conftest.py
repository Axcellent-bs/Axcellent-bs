from collections.abc import Iterator

import pytest

from ax_orchestrator.mock.harness import Harness


# 쓰기 API 토큰 명부 (auth.py). 테스트 파일은 같은 값을 Authorization 헤더로 보낸다
@pytest.fixture(autouse=True)
def _write_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AX_AGENT_TOKENS", "admin=admin-test-token,shop=shop-test-token")
    monkeypatch.setenv("SAFETY_HUMAN_TOKENS", "operator:human-test-token")


@pytest.fixture
def harness() -> Harness:
    return Harness()



@pytest.fixture(autouse=True)
def _catbooks_http(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """시험은 캣북스를 명시해 돈다(11/30, `testing.catbooks_test`). 회사 모르는 길은
    `@pytest.mark.no_company_http`로 따로 시험한다."""
    from ax_agent_template.testing import catbooks_test

    if request.node.get_closest_marker("no_company_http") is None:
        # 총괄은 자기 의존성(`bind_company`)으로 회사를 건다: 회사를 밝히지 않은 시험 호출은 캣북스
        from ax_agent_template import company_scope
        from ax_orchestrator import auth

        monkeypatch.setattr(auth, "_unnamed_company", lambda: company_scope.CATBOOKS)
    with catbooks_test(request, monkeypatch):
        yield
