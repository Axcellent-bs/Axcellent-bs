"""11/30 회귀: 캣북스 화면의 data 요청에 회사가 빠져 "설정에 장르(genres)가 없음".

데이터 화면은 캣북스일 때 meta.tenant_id를 싣지 않았고(11/24), 11/30부터 서버는 키가 없는 요청을
회사 없음(`NOBODY`)으로 건다. 그러자 카탈로그는 회사 없음 → 공통 카탈로그(장르 없음)로 골라졌고,
판매 skill은 meta 기본값(shop-demo)으로 캣북스 기록을 읽어 "기간 안 주문 행 6,580개 / 장르 없음"이
같이 나왔다. 화면은 이제 캣북스도 shop-demo를 싣고, 서버는 키가 없으면 핸들러의 meta도 회사 없음으로
맞춘다(`ax_agent_template` test_server).
"""

from __future__ import annotations

from ax_agent_template import company_scope
from data_agent import catalog


def test_catbooks_request_uses_catbooks_catalog_with_genres() -> None:
    catalog.use_catalog(None)
    with company_scope.using("shop-demo"):  # 화면이 싣는 캣북스 값
        cat = catalog.current()
    assert cat.id == "catbooks"
    assert cat.sales is not None and cat.sales.genres


def test_request_without_company_never_gets_catbooks_catalog() -> None:
    catalog.use_catalog(None)
    with company_scope.using(None):  # 키 없는 요청 = 회사 없음
        cat = catalog.current()
    assert cat.id != "catbooks"
