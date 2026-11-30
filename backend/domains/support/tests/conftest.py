"""support 테스트 공용 설정.

에이전트 템플릿의 내부 상태(에이전트 이름, 목 이벤트 버스, 목 실행 카운터)를 매 테스트 시작·끝에
비운다. `create_agent_app`이 이름을 전역에 두어서 다른 서비스 테스트의 상태가 전체 실행
(`uv run pytest`)에서만 새어 들어오던 문제는 템플릿이 고쳤고(#152), 우회 코드(#131)는 지웠다.
"""

import json
from collections.abc import Iterator
from typing import Any

import pytest

from ax_agent_template.testing import reset_state  # noqa: F401  autouse
from support_agent import policy_memory, shop_client
from support_agent.persistence import BY_NAME, TABLES


class MemoryRepo:
    """`PgRepo`와 같은 인터페이스. JSON으로 직렬화해 저장해서 DB와 같은 제약(JSON만 가능)을 둔다."""

    def __init__(self) -> None:
        self.tables: dict[str, dict[tuple, str]] = {t.name: {} for t in TABLES}
        self.fail = False

    def load(self, table: str) -> list[dict[str, Any]]:
        rows = self.tables[table]
        return [json.loads(rows[key]) for key in sorted(rows)]

    def get(self, table: str, key: tuple) -> dict[str, Any] | None:
        raw = self.tables[table].get(tuple(key))
        return None if raw is None else json.loads(raw)

    def delete(self, table: str, key: tuple) -> None:
        if self.fail:
            raise RuntimeError("db down")
        self.tables[table].pop(tuple(key), None)

    def upsert(self, table: str, values: dict[str, Any], doc: dict[str, Any]) -> None:
        if self.fail:
            raise RuntimeError("db down")
        spec = BY_NAME[table]
        assert set(values) == {*spec.pk, *spec.columns}  # 컬럼을 빠뜨리지 않는다
        self.tables[table][tuple(values[c] for c in spec.pk)] = json.dumps(doc, ensure_ascii=False)


@pytest.fixture
def memory_repo() -> type[MemoryRepo]:
    """영속 저장소 인터페이스의 메모리 구현. `memory_repo()`로 새 저장소(=새 DB)를 만든다."""
    return MemoryRepo


@pytest.fixture(autouse=True)
def _memory_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    """기존 테스트의 가짜 `SEND`는 정해 둔 부서만 받는다. memory 정책 카드 조회(#193)는 기본으로
    "닿지 못함"으로 두어 시드 조각을 쓰게 한다. memory를 쓰는 테스트는 `test_policy_memory.py`다."""

    async def unavailable(*args: object, **kwargs: object) -> None:
        return None

    monkeypatch.setattr(policy_memory, "fetch_sources", unavailable)


@pytest.fixture(autouse=True)
def _no_shop_client(monkeypatch: pytest.MonkeyPatch) -> None:
    """판매 서버 가짜 클라이언트(`shop_client.use_client`)를 시험마다 비운다.

    끼운 시험이 되돌리지 않으면 같은 프로세스의 다음 시험이 시드 주문 대신 그 가짜 서버를 읽는다.
    시험을 나눠 돌리면(pytest-xdist) 순서가 바뀌어 드러난다.
    """
    monkeypatch.setattr(shop_client, "_client", None)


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
