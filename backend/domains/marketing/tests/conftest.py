"""마케팅 시험 공통 설정.

마케팅 시험은 캣북스 설치(`AX_TENANT=catbooks`, 레포의 `config/tenants/catbooks/tenant.toml`)로
돈다.
브랜드 태그·시연 안내·미디어 추천 분류는 코드가 아니라 회사 설정에서 오므로(11/24) 시험이 개발자
PC의 회사 연결·다른 회사 폴더를 읽지 않게 정해 둔다. 다른 회사를 보는 시험은 이 값을 바꾼다.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest


@pytest.fixture(autouse=True)
def _catbooks_company(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AX_TENANT", "catbooks")
    monkeypatch.delenv("AX_TENANTS_DIR", raising=False)



@pytest.fixture(autouse=True)
def _catbooks_http(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """시험은 캣북스를 명시해 돈다(11/30, `testing.catbooks_test`). 회사 모르는 길은
    `@pytest.mark.no_company_http`로 따로 시험한다."""
    from ax_agent_template.testing import catbooks_test

    with catbooks_test(request, monkeypatch, body=False):
        yield
