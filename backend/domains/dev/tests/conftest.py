"""개발(dev) 시험 공용 설정: 두 시험 폴더가 같이 쓰는 fixture (ax_workflow_testing.fixtures)."""

from collections.abc import Iterator

import pytest

from ax_workflow_testing.fixtures import *  # noqa: F403
from ax_workflow_testing.fixtures import pytest_configure  # noqa: F401


@pytest.fixture(autouse=True)
def _catbooks_http(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """시험은 캣북스를 명시해 돈다(11/30, `testing.catbooks_test`). 회사 모르는 길은
    `@pytest.mark.no_company_http`로 따로 시험한다."""
    from ax_agent_template.testing import catbooks_test

    with catbooks_test(request, monkeypatch, body=False):
        yield
