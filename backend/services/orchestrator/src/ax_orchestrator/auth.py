"""총괄 쓰기 API 토큰 확인.

nginx에만 기대지 않고 서버가 직접 막는다. 형식은 `Authorization: Bearer <토큰>`.
- 에이전트 토큰: `AX_AGENT_TOKENS`(agent-template `verify_token`).
  목 모드에서는 `mock:<이름>`도 받는다
- 사람 토큰: `SAFETY_HUMAN_TOKENS="이름:토큰,이름:토큰"`. 목 모드에서는 `human:<이름>`도 받는다
- 로그인 세션 토큰(`axs1.`, `ax_agent_template.human_auth`)도 사람으로 받는다. 이름은 계정 이름.
  위조면 403, 만료·로그아웃이면 401
- 운영자(admin): 에이전트 토큰 명부의 `admin` 이름

토큰이 없으면 401, 다른 종류의 토큰(사람 자리에 에이전트, admin 자리에 다른 에이전트 등)이면 403,
모르는 토큰이면 401이다. 토큰이 설정되지 않았고 목 모드도 아니면 모두 거부한다(fail-closed).
safety의 `auth.py`는 다른 패키지라 같은 규칙을 여기 작게 다시 쓴다.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Callable

from fastapi import Header, HTTPException

from ax_agent_template import company_scope, human_auth
from ax_agent_template.companies import canonical_company_id
from ax_agent_template.company_connection import CALLER_COMPANY_HEADER
from ax_agent_template.config import is_mock
from ax_agent_template.server import verify_token
from ax_agent_template.services import department_of

ADMIN = "admin"


def _bearer(authorization: str | None) -> str:
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(401, "토큰이 필요하다 (Authorization: Bearer 토큰)")
    return token.strip()


def _human(token: str) -> str | None:
    """사람 토큰이면 이름, 아니면 None. 세션 토큰인데 받을 수 없으면 HTTPException."""
    try:
        human = human_auth.find_human(
            token,
            shared_tokens=human_auth.parse_shared_tokens(os.getenv("SAFETY_HUMAN_TOKENS")),
            mock=is_mock("orchestrator"),
        )
    except human_auth.HumanAuthError as exc:
        raise HTTPException(exc.status_code, exc.message) from None
    return human.name if human else None


def _agent(token: str) -> str | None:
    """에이전트 토큰이면 이름, 아니면 None."""
    if token.startswith("human:") or human_auth.is_session_token(token):
        return None
    # 총괄은 에이전트 이름을 늦게 정하므로 목 모드 판정은 `ORCHESTRATOR_MOCK`으로 직접 한다
    if is_mock("orchestrator") and token.startswith("mock:") and len(token) > len("mock:"):
        return token.removeprefix("mock:")
    try:
        return verify_token(token)
    except PermissionError:
        return None


def _session_company(authorization: str | None, x_session: str | None = None) -> str | None:
    """로그인 세션 토큰의 회사 ID. 세션 토큰이 아니거나 못 받으면 None(판단은 각 경로가 한다).

    `Authorization`이 세션 토큰이 아니면 `X-AX-Session`으로 회사만 고른다(같은 출처 nginx가 읽기의
    `Authorization`을 공용 토큰으로 바꿔 붙인다, 11/25). 권한은 `Authorization`이 정한다."""
    token = human_auth.screen_session_token(authorization, x_session)
    if token is None:
        return None
    try:
        return human_auth.verify_session(token).company_id
    except human_auth.HumanAuthError:
        return None


def _agent_company(authorization: str | None, x_company: str | None) -> str | None:
    """검증된 에이전트 토큰이 실은 부르는 회사(`X-AX-Company`). 아니면 None.

    다른 AI(재무 장애 비용·인프라 대화)가 그 회사의 사건(DejaFix에서 온 장애 포함)만 읽게 한다
    (11/26). 에이전트 토큰이 아니면 머리를 믿지 않는다(머리만 바꿔 남의 회사를 못 읽게)."""
    scheme, _, token = (authorization or "").partition(" ")
    if not x_company or scheme.lower() != "bearer" or not token.strip():
        return None  # 토큰이 없으면 거절하지 않고 회사만 안 고른다(읽기는 예전 그대로)
    if _agent(token.strip()) is None:
        return None
    # 형식이 틀린 값은 캣북스가 아니라 없는 회사(11/30)
    return canonical_company_id(x_company.strip()) or company_scope.NOBODY


async def bind_company(
    authorization: str | None = Header(default=None),
    x_ax_session: str | None = Header(default=None, alias=human_auth.SESSION_HEADER),
    x_ax_company: str | None = Header(default=None, alias=CALLER_COMPANY_HEADER),
) -> AsyncIterator[None]:
    """화면에서 온 요청이 로그인한 사람의 회사 기록만 보게 한다 (여러 회사 5단계).

    세션 토큰의 회사(`cid`)를 이 요청의 회사로 걸어 둔다. 세션이 없으면 검증된 에이전트 토큰이
    실은 `X-AX-Company`(11/26). 공용 사람 토큰·토큰이 없는 요청은 회사를 모르는 요청(`NOBODY`):
    아무 회사 기록도 안 보인다. 기본 회사(캣북스)로 떨어지지 않는다(11/30).
    """
    cid = _session_company(authorization, x_ax_session) or _agent_company(
        authorization, x_ax_company
    )
    with company_scope.using(cid or _unnamed_company()):
        yield


def _unnamed_company() -> str:
    """회사를 밝히지 않은 화면·HTTP 요청의 회사: 회사 없음(`NOBODY`, 11/30)."""
    return company_scope.NOBODY


def require_human(authorization: str | None = Header(default=None)) -> str:
    """사람 결정(승인·거절)만. 에이전트 토큰은 403."""
    token = _bearer(authorization)
    person = _human(token)
    if person:
        return person
    if _agent(token):
        raise HTTPException(403, "사람 토큰만 결정할 수 있다")
    raise HTTPException(401, "토큰을 검증할 수 없다")


def require_agent(allowed: set[str] | None = None) -> Callable[..., str]:
    """에이전트끼리. `allowed`가 없으면 명부의 모든 에이전트, 있으면 그 이름(또는 원래 부서)만."""

    def dependency(authorization: str | None = Header(default=None)) -> str:
        token = _bearer(authorization)
        agent = _agent(token)
        if agent is None:
            if _human(token):
                raise HTTPException(403, "에이전트 토큰이 필요하다")
            raise HTTPException(401, "토큰을 검증할 수 없다")
        if allowed is not None and agent not in allowed and department_of(agent) not in allowed:
            raise HTTPException(403, "이 API를 호출할 수 없는 요청자다")
        return agent

    return dependency


require_admin = require_agent({ADMIN})
