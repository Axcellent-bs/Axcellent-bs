"""결정 카드를 읽는다. 카드의 원본은 아카이브 AI의 저장소다.

아카이브가 전용 파일(`archive.db`)을 쓰면 인사 저장소(`hr.db`)에는 새 카드가 없고, 이전할 때 남은
옛 사본은 지금 상태와 다를 수 있다. 그래서 실제 모드에서는 아카이브의 읽기 skill `list_cards`를
A2A로 부르고, 목 모드(테스트·`HR_MOCK=1`)에서만 인사 저장소를 읽는다.

아카이브에 닿지 않으면 "없음"으로 얼버무리지 않고 `UpstreamError`를 올린다.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from ax_agent_template import company_scope
from ax_agent_template.client import call_agent
from ax_contracts.schemas import (
    AgentRequest,
    Card,
    ListCardsInput,
    ListCardsOutput,
    RequestMeta,
    TaskStatus,
)
from hr_agent.clients.errors import UpstreamError
from hr_agent.services import Services

CALL_TIMEOUT_SECONDS = 15
TARGET = "archive"
SKILL = "list_cards"
CHAT_CONTEXT_ID = "ctx_hr_chat"  # 직접 대화처럼 처리 중인 skill 요청이 없을 때의 이슈 번호


async def get_card(svc: Services, meta: RequestMeta, card_id: str) -> Card | None:
    """카드 한 장의 지금 모습(상태 무관). 아카이브에 없으면 None."""
    if svc.settings.mock:
        return await svc.memory.get_card(card_id)
    cards = await _ask(meta, ListCardsInput(card_id=card_id))
    return next((c for c in cards if c.card_id == card_id), None)


async def recent_cards(svc: Services, limit: int) -> list[Card]:
    """확정 카드를 최근 순으로 `limit`장."""
    if svc.settings.mock:
        cards = await svc.memory.list_cards(states=["active"])
        cards = [c for c in cards if not c.candidate]  # 후보는 판정 근거가 아니다
        return sorted(cards, key=lambda c: c.created_at, reverse=True)[:limit]
    return await _ask(_own_meta(), ListCardsInput(limit=limit))


def _own_meta() -> RequestMeta:
    """skill 요청 밖(직접 대화 REST)에서 부를 때의 메타. 회사는 화면 로그인 세션의 것을 잇는다."""
    meta = RequestMeta(
        context_id=CHAT_CONTEXT_ID,
        token="replaced-by-call_agent",
        path=[],
        deadline=datetime.now(UTC) + timedelta(seconds=CALL_TIMEOUT_SECONDS),
    )
    company = company_scope.active()
    return meta.model_copy(update={"tenant_id": company}) if company else meta


async def _ask(meta: RequestMeta, params: ListCardsInput) -> list[Card]:
    sent = AgentRequest(
        meta=RequestMeta(
            context_id=meta.context_id,
            tenant_id=meta.tenant_id,
            token="replaced-by-call_agent",
            path=list(meta.path),
            deadline=min(
                meta.deadline, datetime.now(UTC) + timedelta(seconds=CALL_TIMEOUT_SECONDS)
            ),
        ),
        skill=SKILL,
        input=params.model_dump(mode="json", exclude_none=True),
    )
    try:
        result = await call_agent(TARGET, sent)
    except Exception as exc:  # noqa: BLE001
        raise UpstreamError(TARGET, "결정 카드를 읽지 못했다") from exc
    if result.status != TaskStatus.COMPLETED:
        raise UpstreamError(TARGET, f"결정 카드를 읽지 못했다 ({result.status.value})")
    try:
        return ListCardsOutput.model_validate(result.output).cards
    except ValueError as exc:
        raise UpstreamError(TARGET, "카드 목록 형식 오류") from exc
