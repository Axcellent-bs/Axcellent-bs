"""상담원 화면 읽기 API. 경로는 `/api/dashboard/<복수 명사>`.

dashboard-web 옛 경로와의 대응은 README "엔드포인트" 표를 본다. 지금은 목 모드(`DASHBOARD_MOCK=1`)만
응답한다. 3단계부터 support 에이전트 skill(A2A), shop-api·memory 읽기 API로 바꾼다.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Path, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StrictBool, field_validator, model_validator

from ax_contracts.schemas.hr import (
    AnswerHandoverQuestionOutput,
    AuditEntry,
    CancelLeaveOutput,
    ChangeStatus,
    CheckPlanInput,
    CheckPlanOutput,
    ConfirmTeamBudgetOutput,
    DecideCandidateCardOutput,
    DecideDuplicateGroupOutput,
    DecideOrgChangeOutput,
    DescribeOrgChangeOutput,
    EvaluateAgentsOutput,
    FindOrgChangeBasisInput,
    FindOrgChangeBasisOutput,
    GetPresenceOutput,
    GetRosterOutput,
    HandoverAnswerRequest,
    HandoverQuestion,
    HandoverStatus,
    HandoverView,
    ListOrgChangesOutput,
    ParseOrgChangeTextInput,
    ParseOrgChangeTextOutput,
    RecordLeaveOutput,
    RecordOrgChangeInput,
    RecordOrgChangeOutput,
    RecordResolutionOutput,
    RestoreMergedCardOutput,
    SetOrgRosterCompleteOutput,
    TeamHeadcountOutput,
)
from ax_contracts.schemas.marketing_character import (
    MAX_CHARACTER_IMAGE_BASE64,
    MAX_EXTRA_IMAGES,
)
from ax_contracts.schemas.marketing_storyboard import (
    DEFAULT_SHOTS,
    MAX_CHARACTER_EN,
    MAX_STORY,
    MAX_STYLE_EN,
)
from ax_contracts.schemas.record import Card
from ax_dashboard_api import (
    archive_client,
    chat_read,
    chat_remove,
    claim_mapping,
    data_chat,
    dev_chat,
    diagnosis_notes,
    finance_chat,
    hr_client,
    infra_chat,
    live_views,
    marketing_client,
    mock_actions,
    mock_customers,
    mock_data,
    mock_handover,
    mock_hr,
    orchestrator_chat,
    planning_chat,
    relay,
    support_chat,
    support_client,
)
from ax_dashboard_api import (
    communications as communication_log,
)
from ax_dashboard_api.accounts import require_session_role
from ax_dashboard_api.auth import (
    buyer_id_from_authorization,
    human_from_authorization,
    requester_label,
    require_human,
)
from ax_dashboard_api.envelope import ApiError, is_mock, ok, or_unavailable, require_mock
from ax_dashboard_api.schemas import (
    AgentMessageBody,
    CandidateDecisionBody,
    ChangeProposalDeclineBody,
    ChangeProposalSendBody,
    ClaimIntakeBody,
    ClaimSuggestion,
    Conversation,
    ConversationCreate,
    ConversationListItem,
    DraftStyleBody,
    DuplicateDecisionBody,
    FeedbackBody,
    FeedbackItem,
    FeedbackOverview,
    FeedbackStatusBody,
    IdeaDigestBody,
    IncidentCompensationDecideBody,
    InspectionBody,
    Kpi,
    NoteBody,
    OnboardingStepBody,
    OrgChangeDecisionBody,
    OrgRosterCompleteBody,
    PlanningAnswerBody,
    QueueProcessBody,
    ReceiptAnalysisBody,
    ResolutionBody,
    ResolutionNoteBody,
    ReviewStatusBody,
    StatusBody,
    Summary,
    SupportChatSendBody,
    TeamBudgetConfirmBody,
    TextBody,
    TriageBody,
    Validation,
)

HR_LIST_LIMIT = 200  # hr 조회 skill의 최대 건수

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/dashboard", dependencies=[Depends(require_human)])
# 목 모드는 메모리 데이터, 실제 모드는 shop-api·support에서 읽는다 (`live_views.py`).
# 지식 조각·후기는 아직 실제 출처가 없어 실제 모드에서는 빈 목록이다 (지어내지 않는다).
mock_only = APIRouter()


@mock_only.get("/health")
def health() -> dict:
    return ok(mock_data.health() if is_mock() else live_views.health())


@mock_only.get("/users")
async def users() -> dict:
    items = mock_data.USERS if is_mock() else await live_views.users()
    return ok(items, total=len(items))


@mock_only.get("/metrics")
async def metrics(days: int = Query(14, ge=1, le=90)) -> dict:
    return ok(mock_data.dashboard(days) if is_mock() else await live_views.metrics(days))


@mock_only.get("/kb-chunks")
def kb_chunks() -> dict:
    items = mock_data.KB_CHUNKS if is_mock() else []
    return ok(items, total=len(items))


@mock_only.get("/orders")
async def orders(user_id: int, since: str | None = None, until: str | None = None) -> dict:
    """구매자의 주문 목록(최신순). `since`·`until`(ISO 8601)은 주문 시각 구간이고, 없으면 전체다."""
    if is_mock():
        items = mock_data.orders_for(user_id, since, until)
    else:
        items = await live_views.orders(user_id, since, until)
    return ok(items, total=len(items))


@mock_only.get("/orders/page")
async def order_page(
    status: Literal[
        "pending_payment", "paid", "partial_refund", "full_refund", "cancelled", "payment_failed"
    ]
    | None = None,
    since: str | None = None,
    until: str | None = None,
    q: str | None = Query(None, max_length=64),
    buyer_id: str | None = Query(None, pattern=r"^[A-Za-z0-9_-]{1,64}$"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0, le=1_000_000),
) -> dict:
    """주문 관리 화면(/orders)의 한 페이지, 주문 시각 최신순(읽기 전용).

    `meta.total`은 고른 탭의 건수, `meta.counts`는 탭별 건수(`all` 포함).
    판매 서버의 기존 주문 목록을 받아 여기서 나눈다(판매 서버는 고치지 않는다).
    부분·전체 환불은 환불 합계로 나눈다.
    목 모드는 데이터가 없어 빈 목록이다(지어내지 않는다).
    """
    if is_mock():
        body = ok([], total=0)
        body["meta"]["counts"] = {"all": 0}
        return body
    rows, total, counts = await live_views.order_page(
        status=status,
        since=since,
        until=until,
        q=(q or "").strip() or None,
        buyer=buyer_id,
        limit=limit,
        offset=offset,
    )
    body = ok(rows, total=total)
    body["meta"]["counts"] = counts
    return body


@mock_only.get("/orders/{order_no}")
async def order_detail(order_no: str = Path(pattern=r"^[A-Za-z0-9_-]{1,64}$")) -> dict:
    """주문 한 건(읽기 전용). 실제 모드는 판매 서버(shop-api)의 주문을 그대로 맞춰 준다."""
    if is_mock():
        found = mock_data.ORDER_DETAILS.get(order_no)
        if found is None:
            raise ApiError(404, "NOT_FOUND", "주문을 찾을 수 없다")
        return ok(found)
    return ok(await live_views.order_detail(order_no))


@mock_only.get("/reviews")
def reviews() -> dict:
    items = mock_data.REVIEWS if is_mock() else []
    return ok(items, total=len(items))


# ---------------------------------------- 클레임·보상 큐·KPI (목 모드 또는 support A2A)
# 꺼진 서비스의 조회(`service_disabled`)는 지어내지 않는다.
# 목록은 빈 목록, 숫자 집계는 `data: null`로 두고
# `meta.unavailable`에 "확인할 수 없음 (○○ 서비스가 꺼져 있음)"을 남긴다 (envelope.or_unavailable).
# 목 모드는 메모리 데이터, 아니면 support skill을 부르고 `claim_mapping`으로 화면 모델에 맞춘다.
@router.get("/kpis")
async def kpis() -> dict:
    if is_mock():
        return ok(mock_data.KPI)
    out = await or_unavailable(support_client.call("inquiry_overview"), None)
    return ok(Kpi.model_validate(out["kpis"]) if out is not None else None)


@router.get("/claims")
async def claims(status: str | None = None) -> dict:
    if is_mock():
        items = mock_data.list_claims(status)
    else:
        out = await or_unavailable(support_client.call("list_claims"), {"items": []})
        items = claim_mapping.filter_by_status(
            [claim_mapping.to_claim(c) for c in out["items"]], status
        )
    return ok(items, total=len(items))


# 고정 경로가 `{claim_id}`보다 먼저 와야 한다
@router.get("/claims/stats")
async def claim_stats() -> dict:
    if is_mock():
        return ok(mock_data.claim_stats())
    out = await or_unavailable(support_client.call("claim_stats"), None)
    return ok(claim_mapping.to_stats(out) if out is not None else None)


@router.get("/claims/{claim_id}")
async def claim(claim_id: int) -> dict:
    if is_mock():
        found = mock_data.get_claim(claim_id)
        if found is None:
            raise ApiError(404, "NOT_FOUND", f"클레임 {claim_id}를 찾을 수 없다")
        return ok(found)
    out = await support_client.call("get_claim", {"claim_id": claim_id})
    return ok(claim_mapping.to_detail(out))


@router.get("/queue-entries")
async def queue_entries() -> dict:
    if is_mock():
        view = mock_data.queue_view()
    else:
        out = await or_unavailable(support_client.call("claim_queue"), None)
        if out is None:
            return ok(None)
        view = claim_mapping.to_queue(out)
    return ok(view, total=len(view.queue))


@router.post("/claims/{claim_id}/approve")
async def approve_claim(claim_id: int, body: NoteBody) -> dict:
    return await _decide(claim_id, "approve", body.note)


@router.post("/claims/{claim_id}/reject")
async def reject_claim(claim_id: int, body: NoteBody) -> dict:
    return await _decide(claim_id, "reject", body.note)


@router.post("/claims/{claim_id}/retry-refund")
async def retry_refund_claim(claim_id: int, body: NoteBody) -> dict:
    """만료(`review_timeout`)로 닫힌 환불을 다시 요청한다. 사람이 거절한 건은 409다."""
    return await _decide(claim_id, "retry_refund", body.note)


async def _decide(claim_id: int, decision: str, note: str) -> dict:
    if is_mock():
        if decision == "retry_refund":
            raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "환불 다시 요청은 실제 모드에서만 된다")
        action = mock_actions.approve_claim if decision == "approve" else mock_actions.reject_claim
        return ok(action(claim_id, note))
    out = await support_client.call(
        "decide_claim",
        {"claim_id": claim_id, "decision": decision},
        {"note": note},
        target=f"claim:{claim_id}:{decision}",
    )
    return ok(claim_mapping.to_detail(out))


@router.post("/claims/{claim_id}/receive")
async def receive_claim(claim_id: int, body: InspectionBody) -> dict:
    if is_mock():
        return ok(mock_actions.receive_claim(claim_id, body.inspection, body.note))
    out = await support_client.call(
        "receive_return",
        {"claim_id": claim_id, "inspection": claim_mapping.inspection_in(body.inspection)},
        {"note": body.note or ""},
        target=f"claim:{claim_id}",
    )
    return ok(claim_mapping.to_detail(out))


@router.post("/claims/{claim_id}/inspection")
async def inspect_claim(claim_id: int, body: InspectionBody) -> dict:
    if is_mock():
        return ok(mock_actions.inspect_claim(claim_id, body.inspection, body.note))
    inspection = claim_mapping.inspection_in(body.inspection)
    out = await support_client.call(
        "inspect_return",
        {"claim_id": claim_id, "inspection": inspection},
        {"note": body.note or ""},
        target=f"claim:{claim_id}:{inspection}",
    )
    return ok(claim_mapping.to_detail(out))


# 한 번에 지급할 클레임 수 상한(환불은 실제 돈이다). 빈 본문이 큐 전체를 지급하지 못하게 한다
QUEUE_PROCESS_MAX_ENV = "DASHBOARD_QUEUE_PROCESS_MAX"
QUEUE_PROCESS_MAX_DEFAULT = 20


def queue_process_max() -> int:
    try:
        value = int(os.getenv(QUEUE_PROCESS_MAX_ENV, "").strip() or QUEUE_PROCESS_MAX_DEFAULT)
    except ValueError:
        return QUEUE_PROCESS_MAX_DEFAULT
    return value if value >= 1 else QUEUE_PROCESS_MAX_DEFAULT


# 운영자·관리자 계정만(일반회원은 403 ROLE_REQUIRED JSON). 공용 토큰은 `require_session_role`의
# 기존 규칙대로 옮기는 동안 통과한다(`AX_ALLOW_SHARED_HUMAN_TOKEN=0`이 되면 막힌다)
@router.post(
    "/queue-entries/process",
    dependencies=[Depends(require_session_role("operator", "admin"))],
)
async def process_queue(request: Request, body: QueueProcessBody | None = None) -> dict:
    body = body or QueueProcessBody()
    cap = queue_process_max()
    # 상한 위는 상한으로 줄인다(오류 아님). 생략하면 support가 같은 상한을 적용한다
    limit = None if body.limit is None else min(body.limit, cap)
    if is_mock():
        return ok(mock_actions.process_queue(limit, body.claim_ids))
    payload: dict[str, Any] = {"limit": limit, "claim_ids": body.claim_ids}
    requested_by = requester_label(request.headers.get("authorization"))
    if requested_by:
        payload["requested_by"] = requested_by
    out = await support_client.call("process_claim_queue", payload)
    return ok(claim_mapping.to_run(out))


async def _conversation(out: dict) -> Conversation:
    """support의 문의를 화면 모양으로 바꾼다.

    이어진 클레임은 클레임 서비스에서 읽어(문의 서비스와 프로세스가 다르다) 화면 모양으로
    붙인다. 클레임 서비스가 꺼져 있으면 문의 서비스가 준 것만 보인다.
    """
    linked = await or_unavailable(support_client.call("list_claims"), {"items": []})
    claims: dict[int, dict] = {c["id"]: c for c in out.get("claims") or []}
    for c in linked.get("items") or []:
        if c.get("conversation_id") == out.get("id"):
            claims[c["id"]] = c
    ordered = sorted(claims.values(), key=lambda c: c["id"])
    return Conversation.model_validate(
        {
            **_with_shown_subject(out),
            "messages": [_without_abusive_original(m) for m in out.get("messages") or []],
            "claims": [claim_mapping.to_claim(c) for c in ordered],
        }
    )


def _with_shown_subject(item: dict) -> dict:
    """제목에 욕설이 있으면 응답의 `subject`를 가린 제목으로 바꾼다 (원문 제목은 주지 않는다)."""
    shown = item.get("subject_display")
    return {**item, "subject": shown} if shown else item


def _without_abusive_original(message: dict) -> dict:
    """욕설·모욕·위협으로 가린 고객 메시지는 원문(`text`)을 응답에서 뺀다.

    원문은 `POST /conversations/{id}/messages/{message_id}/original`로만 받고, 그때 연 사람이
    문의의 AI 처리 내력에 남는다.
    """
    if message.get("role") == "customer" and message.get("abuse_level", "none") != "none":
        return {**message, "text": ""}
    return message


# ---------------------------------------------------------------- 문의 (목 모드 또는 support A2A)
# 목 모드(`DASHBOARD_MOCK=1`)는 메모리 데이터, 아니면 support 에이전트 skill을 부른다.
@router.get("/conversations")
async def conversations(language: str | None = None) -> dict:
    if is_mock():
        items = mock_data.list_conversations()
        if language:
            items = [i for i in items if getattr(i, "language", "ko") == language]
    else:
        args = {"language": language} if language else {}
        out = await or_unavailable(support_client.call("list_inquiries", args), {"items": []})
        items = [
            ConversationListItem.model_validate(_with_shown_subject(i))
            for i in out.get("items", [])
        ]
    return ok(items, total=len(items))


@router.get("/conversations/by-ref/{context_id}")
async def conversation_by_ref(context_id: str) -> dict:
    """재무 기록의 `inquiry_ref`(= 문의의 context_id)로 문의를 연다.

    문의 번호는 저장소를 새로 시작하면 다시 매겨져 남의 문의를 가리킬 수 있다.
    context_id는 안 바뀐다. 없으면 404.
    """
    if is_mock():
        # 목 데이터에는 context_id가 없다
        raise ApiError(
            404,
            "NOT_FOUND",
            "이 기록의 문의는 지금 고객지원 저장소에 없어요(번호가 다시 매겨지기 전 문의)",
        )
    out = await support_client.call("get_inquiry", {"context_id": context_id})
    return ok(await _conversation(out))


@router.get("/conversations/{conversation_id}")
async def conversation(conversation_id: int) -> dict:
    if is_mock():
        found = mock_data.get_conversation(conversation_id)
        if found is None:
            raise ApiError(404, "NOT_FOUND", f"문의 {conversation_id}를 찾을 수 없다")
        return ok(found)
    out = await support_client.call("get_inquiry", {"inquiry_id": conversation_id})
    return ok(await _conversation(out))


@router.post("/conversations", status_code=201)
async def create_conversation(body: ConversationCreate) -> dict:
    if is_mock():
        return ok(
            mock_actions.create_conversation(
                body.user_id, body.subject, body.message, body.order_id
            )
        )
    out = await support_client.call(
        "create_inquiry",
        {
            "user_id": body.user_id,
            "customer_name": body.customer_name or f"고객 {body.user_id}",
            "order_id": body.order_id,
        },
        {"subject": body.subject, "message": body.message},
        target=f"user:{body.user_id}",
    )
    return ok(await _conversation(out))


@router.post("/conversations/{conversation_id}/customer-messages", status_code=201)
async def customer_message(conversation_id: int, body: TextBody) -> dict:
    if is_mock():
        return ok(mock_actions.add_customer_message(conversation_id, body.text))
    out = await support_client.call(
        "add_customer_message",
        {"inquiry_id": conversation_id},
        {"message": body.text},
        target=f"inquiry:{conversation_id}",
    )
    return ok(await _conversation(out))


@router.post("/conversations/{conversation_id}/check")
async def check_reply(conversation_id: int, body: TextBody) -> dict:
    if is_mock():
        return ok(mock_actions.check_reply(conversation_id, body.text))
    out = await support_client.call(
        "check_reply", {"inquiry_id": conversation_id}, {"text": body.text}
    )
    return ok(Validation.model_validate(out))


@router.post("/conversations/{conversation_id}/receipt-analysis")
async def receipt_analysis(conversation_id: int, body: ReceiptAnalysisBody) -> dict:
    """문의에 붙은 주문과 고객이 보낸 영수증(글·사진)을 코드가 대조한다 (읽기, 저장 안 함).

    사진은 support의 이미지 분석이 연결됐을 때만 읽고, 아니면 `images_status`로 알린다.
    """
    text = (body.receipt_text or "").strip()
    if not text and not body.images:
        raise ApiError(422, "INVALID_INPUT", "영수증 글 또는 사진이 필요하다")
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "영수증 분석은 실제 모드에서만 된다")
    untrusted: dict = {"images": [i.model_dump() for i in body.images]}
    if text:
        untrusted["receipt_text"] = text
    out = await support_client.call("analyze_receipt", {"inquiry_id": conversation_id}, untrusted)
    if "check" not in out:  # 주문이 없는 문의 등: 분석 결과 없이 사유만 돌아온다
        raise ApiError(409, "NO_ORDER", str(out.get("message", "영수증을 대조할 수 없다")))
    return ok(out)


@router.post("/conversations/{conversation_id}/claim-suggestion")
async def claim_suggestion(conversation_id: int) -> dict:
    """고객의 마지막 메시지에서 환불·교환·취소 요청을 읽어 접수 입력을 제안한다(접수 안 함)."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "클레임 제안은 실제 모드에서만 된다")
    out = await support_client.call("analyze_claim_request", {"inquiry_id": conversation_id})
    if "request_kind" not in out:  # 고객 메시지가 없는 문의 등: 분석 결과 없이 사유만 돌아온다
        raise ApiError(409, "NO_REQUEST", str(out.get("message", "분석할 요청이 없다")))
    suggested = out.get("suggested_claim") or {}
    return ok(ClaimSuggestion.model_validate({**out, "suggested_items": suggested.get("items")}))


@router.post("/conversations/{conversation_id}/claims", status_code=201)
async def create_conversation_claim(conversation_id: int, body: ClaimIntakeBody) -> dict:
    """상담원이 확인한 클레임을 이 문의에서 접수한다. 구매자·주문은 문의에서 읽는다."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "클레임 접수는 실제 모드에서만 된다")
    inquiry = await support_client.call("get_inquiry", {"inquiry_id": conversation_id})
    order_id, user_id = inquiry.get("order_id"), inquiry.get("user_id")
    if not order_id or user_id is None:
        raise ApiError(409, "NO_ORDER", "문의에 주문이 연결되어 있지 않아 클레임을 접수할 수 없다")
    out = await support_client.call(
        "create_claim",
        {
            "buyer_id": claim_mapping.buyer_id_for(user_id),
            "customer_name": inquiry.get("customer_name") or f"고객 {user_id}",
            "order_id": str(order_id),
            "type": body.type,
            "reason": body.reason,
            "items": [i.model_dump() for i in body.items] if body.items else None,
            "unsealed": body.unsealed,
            "evidence_count": body.evidence_count,
            "conversation_id": conversation_id,
        },
        {"description": body.description},
        target=f"inquiry:{conversation_id}:order:{order_id}:{body.type}",
    )
    return ok(claim_mapping.to_detail(out))


@router.post("/conversations/{conversation_id}/feedback", status_code=201)
async def submit_conversation_feedback(conversation_id: int, body: FeedbackBody) -> dict:
    """해결된 문의에 고객 평가를 대신 남긴다(시험용). 문의당 한 번이고 해결된 문의만 된다."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "평가는 실제 모드에서만 된다")
    await support_client.call(
        "submit_feedback",
        {
            "inquiry_id": conversation_id,
            "rating": body.rating,
            "resolved": body.resolved,
            "source": "console",
        },
        {"comment": body.comment},
        target=f"inquiry:{conversation_id}",
    )
    return ok(
        await _conversation(
            await support_client.call("get_inquiry", {"inquiry_id": conversation_id})
        )
    )


@router.post("/conversations/{conversation_id}/messages/{message_id}/original")
async def reveal_original(conversation_id: int, message_id: int, request: Request) -> dict:
    """가려진 고객 메시지의 원문을 연다. 연 사람은 사람 토큰에서만 채워 내력에 남는다."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "원문 열기는 실제 모드에서만 된다")
    out = await support_client.call(
        "reveal_original",
        {"inquiry_id": conversation_id, "message_id": message_id, "viewer": request.state.human},
        target=f"inquiry:{conversation_id}:message:{message_id}",
    )
    return ok({"message_id": out["message_id"], "text": out["text"]})


@router.post("/conversations/{conversation_id}/resolution-notes", status_code=201)
async def add_resolution_note(
    conversation_id: int, body: ResolutionNoteBody, request: Request
) -> dict:
    """해결된 문의에 상담원이 해결 메모를 남긴다. 작성자는 사람 토큰에서만 채운다."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "해결 메모는 실제 모드에서만 된다")
    await support_client.call(
        "add_resolution_note",
        {"inquiry_id": conversation_id, "author": request.state.human},
        {
            "root_cause": body.root_cause,
            "action_taken": body.action_taken,
            "result": body.result,
        },
        target=f"inquiry:{conversation_id}",
    )
    return ok(
        await _conversation(
            await support_client.call("get_inquiry", {"inquiry_id": conversation_id})
        )
    )


@router.get("/feedback")
async def feedback_list(
    status: Literal["visible", "flagged", "hidden"] | None = None,
    max_rating: int | None = Query(default=None, ge=1, le=5),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict:
    """후기(해결 결과 평가) 목록, 최근 순. 후기 관리 화면이 읽는다."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "후기는 실제 모드에서만 된다")
    payload = {"limit": limit, **({"status": status} if status else {})}
    if max_rating is not None:
        payload["max_rating"] = max_rating
    out = await or_unavailable(
        support_client.call("list_feedback", payload), {"items": [], "total": 0}
    )
    items = [FeedbackItem.model_validate(i) for i in out.get("items", [])]
    return ok(items, total=out.get("total", len(items)))


@router.get("/feedback/stats")
async def feedback_stats() -> dict:
    """만족도 요약(평균 별점, 만족 비율, 해결 응답 비율, 분포, 분류별). 센 값 그대로다."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "후기는 실제 모드에서만 된다")
    out = await or_unavailable(support_client.call("feedback_overview"), None)
    return ok(FeedbackOverview.model_validate(out) if out is not None else None)


@router.post("/feedback/{inquiry_id}/status")
async def set_feedback_status(inquiry_id: int, body: FeedbackStatusBody) -> dict:
    """확인 대기 후기를 공개하거나 숨긴다. 상담원 결정이라 사람 토큰이 필요하다."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "후기는 실제 모드에서만 된다")
    out = await support_client.call(
        "set_feedback_status",
        {"inquiry_id": inquiry_id, "status": body.status},
        target=f"inquiry:{inquiry_id}:{body.status}",
    )
    return ok(FeedbackItem.model_validate(out))


@router.post("/conversations/{conversation_id}/agent-messages", status_code=201)
async def agent_message(conversation_id: int, body: AgentMessageBody) -> dict:
    if is_mock():
        return ok(mock_actions.add_agent_message(conversation_id, body.text))
    out = await support_client.call(
        "send_reply",
        {
            "inquiry_id": conversation_id,
            "draft_style": body.draft_style,
            "draft_text": body.draft_text,
        },
        {"text": body.text},
        target=f"inquiry:{conversation_id}",
    )
    return ok(await _conversation(out))


@router.post("/conversations/{conversation_id}/reject-draft")
async def reject_draft(conversation_id: int, body: DraftStyleBody) -> dict:
    if is_mock():
        mock_actions.reject_draft(conversation_id)
        return ok(None)
    await support_client.call(
        "reject_draft",
        {"inquiry_id": conversation_id, "draft_style": body.draft_style},
        target=f"inquiry:{conversation_id}:{body.draft_style}",
    )
    return ok(None)


@router.post("/conversations/{conversation_id}/summary")
async def summary(conversation_id: int) -> dict:
    if is_mock():
        return ok(mock_actions.summarize(conversation_id))
    out = await support_client.call("summarize_inquiry", {"inquiry_id": conversation_id})
    return ok(Summary.model_validate(out))


@router.post("/conversations/{conversation_id}/status")
async def conversation_status(conversation_id: int, body: StatusBody) -> dict:
    if is_mock():
        return ok(mock_actions.set_status(conversation_id, body.status))
    out = await support_client.call(
        "set_inquiry_status",
        {"inquiry_id": conversation_id, "status": body.status},
        target=f"inquiry:{conversation_id}:{body.status}",
    )
    return ok(ConversationListItem.model_validate(_with_shown_subject(out)))


@router.post("/conversations/{conversation_id}/triage")
async def conversation_triage(conversation_id: int, body: TriageBody) -> dict:
    """분류 필요 표시: 올리기(send)·분류 정하고 마치기(decide)·지우기(clear). 실제 연결 전용."""
    if is_mock():
        raise ApiError(
            409, "NOT_AVAILABLE_IN_MOCK", "분류 필요 표시는 실제 고객지원 연결에서만 쓸 수 있다"
        )
    out = await support_client.call(
        "set_triage",
        {"inquiry_id": conversation_id, "action": body.action, "label": body.label},
        # 분류 이름 원문은 멱등 키에 남기지 않고 해시만 쓴다 (이름이 다르면 다른 요청)
        target=(
            f"inquiry:{conversation_id}:triage:{body.action}:"
            f"{hashlib.sha1((body.label or '').encode()).hexdigest()[:8]}"
        ),
    )
    if "id" not in out:  # 문의가 아닌 응답(분류 필요로 올린 문의만 정할 수 있음 등)은 성공이 아니다
        raise ApiError(409, "INVALID_STATE", out.get("message", "지금은 할 수 없다"))
    return ok(ConversationListItem.model_validate(_with_shown_subject(out)))


# ---------------------------------------------------------------- 쓰기 (목 모드)
# 승인·지급 계열(claims approve·reject·receive·inspection, queue-entries/process)은
# 실제 연결 때 support `execute()` 관문으로 넘긴다. 지금은 목 데이터만 바꾼다.
@mock_only.post("/reviews/{review_id}/status", dependencies=[Depends(require_mock)])
def review_status(review_id: int, body: ReviewStatusBody) -> dict:
    return ok(mock_actions.set_review_status(review_id, body.status))


# ------------------------------------ 인사 탭: 인수인계·후보 카드
# 목 모드는 `mock_handover`, 아니면 hr skill을 A2A로 부른다 (`hr_client`).
# 응답은 계약 모델 그대로다.
@router.get("/handovers")
async def handovers(status: HandoverStatus | None = None, area: str | None = None) -> dict:
    if is_mock():
        items = mock_handover.BOARD.list_handovers(status, area)
    else:
        items = await _live_handovers(status=status, area=area)
    return ok(items, total=len(items))


async def _live_handovers(**filters: str | None) -> list[HandoverView]:
    payload = {k: v for k, v in filters.items() if v is not None}
    out = await or_unavailable(
        hr_client.call("list_handovers", {**payload, "limit": HR_LIST_LIMIT}), {"handovers": []}
    )
    return [HandoverView.model_validate(h) for h in out["handovers"]]


@router.get("/handovers/{handover_id}")
async def handover(handover_id: str) -> dict:
    if is_mock():
        return ok(mock_handover.BOARD.get(handover_id))
    found = next((h for h in await _live_handovers() if h.handover_id == handover_id), None)
    if found is None:  # hr에 단건 조회 skill이 없어 목록에서 찾는다
        raise ApiError(404, "NOT_FOUND", f"인수인계 {handover_id}를 찾을 수 없다")
    return ok(found)


@router.get("/handover-questions")
async def handover_questions(
    assignee_id: str | None = None, handover_id: str | None = None
) -> dict:
    """인계자의 답을 기다리는 질문 전체. 각 질문에 `context_id`가 있어 답변이 같은 사건으로 간다."""
    if is_mock():
        items = mock_handover.BOARD.pending_questions(assignee_id, handover_id)
    else:
        items = await _live_questions(assignee_id=assignee_id, handover_id=handover_id)
    return ok(items, total=len(items))


async def _live_questions(**filters: str | None) -> list[HandoverQuestion]:
    out = await or_unavailable(
        hr_client.call("list_open_questions", {k: v for k, v in filters.items() if v is not None}),
        {"questions": []},
    )
    return [HandoverQuestion.model_validate(q) for q in out["questions"]]


@router.post("/handover-questions/{question_id}/answer")
async def answer_handover_question(question_id: str, body: HandoverAnswerRequest) -> dict:
    if body.question_id != question_id:
        raise ApiError(422, "INVALID_REQUEST", "question_id: 경로와 본문이 다르다")
    answer = body.answer.strip()
    if not answer:
        raise ApiError(422, "INVALID_REQUEST", "answer: 답변이 비었다")
    if not body.idempotency_key.strip():
        raise ApiError(422, "INVALID_REQUEST", "idempotency_key: 필수다")
    if is_mock():
        return ok(mock_handover.BOARD.answer(question_id, answer, body.idempotency_key))
    # 답변은 질문이 속한 사건의 context_id로 보낸다. 이미 답해서 목록에서 빠진 질문(같은 답의
    # 재전송)은 사건을 알 수 없어 새 사건으로 보낸다. hr은 질문 ID로 대기 상태를 찾고 같은 답은
    # 한 번만 반영한다.
    known = next((q for q in await _live_questions() if q.question_id == question_id), None)
    out = await hr_client.call(
        "answer_handover_question",
        {"question_id": question_id, "answer": answer},
        context_id=known.context_id if known else None,
        key=body.idempotency_key,
    )
    return ok(AnswerHandoverQuestionOutput.model_validate(out))


@router.get("/candidate-cards")
async def candidate_cards(area: str | None = None) -> dict:
    """확신이 낮아 후보로 둔 카드 (사람이 승인·폐기)."""
    if is_mock():
        items = mock_handover.BOARD.candidate_cards(area)
    else:
        out = await or_unavailable(
            archive_client.call("list_candidate_cards", {"area": area} if area else {}),
            {"cards": []},
        )
        items = [Card.model_validate(c) for c in out["cards"]]
    return ok(items, total=len(items))


@router.get("/decision-cards")
async def decision_cards(
    area: str | None = None,
    context_id: str | None = None,
    limit: int = Query(50, ge=1, le=HR_LIST_LIMIT),
) -> dict:
    """확정된(후보가 아닌) 결정 카드 (최근 순). `context_id`를 주면 그 사건에서 만든 카드만."""
    if is_mock():
        items = mock_handover.BOARD.active_cards(area, context_id)[:limit]
    else:
        payload = _given(area=area, context_id=context_id)
        out = await or_unavailable(
            archive_client.call("list_cards", {**payload, "limit": limit}), {"cards": []}
        )
        items = [Card.model_validate(c) for c in out["cards"]]
    return ok(items, total=len(items))


@router.post("/candidate-cards/{card_id}/decision")
async def decide_candidate_card(card_id: str, body: CandidateDecisionBody) -> dict:
    """후보 카드 승인·폐기. hr이 `decide_candidate_card`(A)로 실행하고, 같은 결정은 성공한다."""
    if is_mock():
        return ok(mock_handover.BOARD.decide(card_id, body.decision))
    payload: dict[str, str] = {"card_id": card_id, "decision": body.decision}
    if body.note and body.note.strip():
        payload["note"] = body.note.strip()
    out = await archive_client.call(
        "decide_candidate_card", payload, target=f"card:{card_id}:{body.decision}"
    )
    return ok(DecideCandidateCardOutput.model_validate(out))


def _no_org_in_mock() -> None:
    if is_mock():
        raise ApiError(501, "NOT_IMPLEMENTED", "목 모드에는 조직 변동 기록이 없다")


@router.get("/org-changes")
async def org_changes(status: Literal["draft", "confirmed", "rejected"] | None = None) -> dict:
    """조직 변동(발령) 기록과 명부 등록 상태(등록된 직원 수, 전 직원 등록 완료 여부)."""
    _no_org_in_mock()
    out = await hr_client.call("list_org_changes", {"status": status} if status else {})
    return ok(ListOrgChangesOutput.model_validate(out))


@router.post("/org-changes")
async def record_org_change(body: RecordOrgChangeInput) -> dict:
    """발령 초안 저장. 승인 없이 저장하고 확정 전에는 팀 인원에 세지 않는다."""
    _no_org_in_mock()
    target = ":".join(
        [body.member_id, body.kind, body.effective_date, body.from_team or "", body.to_team or ""]
    )
    out = await hr_client.call(
        "record_org_change", body.model_dump(exclude_none=True), target=f"org:{target}"
    )
    return ok(RecordOrgChangeOutput.model_validate(out))


@router.post("/org-changes/basis")
async def find_org_change_basis(body: FindOrgChangeBasisInput) -> dict:
    """발령 사유와 비슷한 과거 업무 결정 카드 후보(RAG). 찾기만 하고 연결하지 않는다."""
    _no_org_in_mock()
    out = await hr_client.call("find_org_change_basis", body.model_dump())
    return ok(FindOrgChangeBasisOutput.model_validate(out))


@router.post("/org-changes/parse")
async def parse_org_change_text(body: ParseOrgChangeTextInput) -> dict:
    """직원 번호로 적은 발령 문장을 입력 칸으로 나눈 제안(LLM). 저장하지 않는다."""
    _no_org_in_mock()
    out = await hr_client.call("parse_org_change_text", body.model_dump())
    return ok(ParseOrgChangeTextOutput.model_validate(out))


@router.get("/org-changes/{change_id}/description")
async def describe_org_change(change_id: str) -> dict:
    """발령이 팀 인원에 주는 변화를 읽기 쉬운 설명문으로 쓴다. 숫자는 코드 값이다."""
    _no_org_in_mock()
    out = await hr_client.call("describe_org_change", {"change_id": change_id})
    return ok(DescribeOrgChangeOutput.model_validate(out))


@router.post("/org-changes/{change_id}/decision")
async def decide_org_change(change_id: str, body: OrgChangeDecisionBody) -> dict:
    """인사 담당자가 초안을 확정·반려한다(사람 토큰 필요). 같은 결정은 성공으로 돌려준다."""
    _no_org_in_mock()
    payload: dict[str, str] = {"change_id": change_id, "decision": body.decision}
    if body.note and body.note.strip():
        payload["note"] = body.note.strip()
    out = await hr_client.call(
        "decide_org_change", payload, target=f"org-change:{change_id}:{body.decision}"
    )
    return ok(DecideOrgChangeOutput.model_validate(out))


# ---------------------------------------------------------------- 캠페인 (사람 토큰 필요)
class CampaignStartBody(BaseModel):
    # 받은 기획안으로 시작하면 cmp_<proposal_id>(제안 번호 64자까지)라 64자까지 받는다
    campaign_id: str = Field(pattern=r"^cmp_[A-Za-z0-9_-]{1,64}$")
    campaign_name: str = Field(min_length=1, max_length=100)
    channel: str = Field(min_length=1, max_length=50)
    budget_krw: int = Field(gt=0)
    # 사람이 유튜브 쇼츠에 올린 영상 주소(선택). 마케팅 start_campaign이 그대로 받는다.
    # 주소를 주면 test(시험 영상 여부)도 사람이 true·false로 정해야 한다
    video_url: str | None = Field(default=None, min_length=1, max_length=500)
    test: bool | None = None
    # 콘텐츠 카테고리(예: 아재개그)·형식(shorts·reels). 마케팅이 재무 예산 요청에 싣는다(선택)
    content_category: str | None = Field(default=None, min_length=1, max_length=40)
    format: Literal["shorts", "reels"] | None = None
    # 영상 캠페인이면 "video": 카테고리·형식·제작비가 없으면 마케팅이 시작을 거절한다.
    # ends_on(KST, 그날 포함)을 주면 끝난 뒤 결과가 재무로 자동 전달된다(마케팅 환경변수로 켬)
    campaign_kind: Literal["video", "general"] = "general"
    production_cost_krw: int | None = Field(default=None, ge=0)
    ends_on: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")

    @model_validator(mode="after")
    def _test_flag_with_video(self) -> CampaignStartBody:
        if self.video_url is not None and self.test is None:
            raise ValueError("video_url을 주면 test(시험 영상 여부)를 true·false로 정해야 한다")
        return self


class CampaignResultBody(BaseModel):
    campaign_name: str = Field(min_length=1, max_length=100)
    channel: str = Field(min_length=1, max_length=50)
    period_from: str
    period_to: str
    spend_krw: int = Field(ge=0)
    coupon_krw: int = Field(default=0, ge=0)
    gmv_krw: int | None = Field(default=None, ge=0)
    orders: int | None = Field(default=None, ge=0)
    source: str = Field(min_length=1, max_length=100)
    measured_gmv_krw: int | None = None
    measured_orders: int | None = None
    effect_generated_at: str | None = None
    # 영상 제작비(광고비와 따로, 선택). 카테고리·형식은 비우면 시작 때 값을 재무가 잇는다
    production_cost_krw: int | None = Field(default=None, ge=0)
    content_category: str | None = Field(default=None, min_length=1, max_length=40)
    format: Literal["shorts", "reels"] | None = None


class CampaignCancelBody(BaseModel):
    reason: str = Field(min_length=1, max_length=300)


@router.post("/campaigns/start")
async def start_campaign(body: CampaignStartBody) -> dict:
    """캠페인 시작. 재무 판단과 안전 관문을 지난다. 보류·거절도 결과로 돌려준다."""
    _no_org_in_mock()
    key = f"ui:start:{body.campaign_id}:{body.budget_krw}"
    return ok(
        await marketing_client.call(
            "start_campaign",
            body.model_dump(exclude_none=True),
            campaign_id=body.campaign_id,
            key=key,
        )
    )


@router.post("/campaigns/{campaign_id}/result")
async def record_campaign_result(campaign_id: str, body: CampaignResultBody) -> dict:
    """화면의 성과를 재무에 넘긴다. 판매액·주문 수를 모르면 비워 둔다."""
    _no_org_in_mock()
    payload = body.model_dump(exclude_none=True) | {"campaign_id": campaign_id}
    key = (
        f"ui:result:{campaign_id}:{body.period_from}:{body.period_to}:{body.spend_krw}"
        f":{body.gmv_krw}:{body.orders}:{body.coupon_krw}:{body.production_cost_krw}"
        f":{body.content_category}:{body.format}"
    )
    return ok(
        await marketing_client.call(
            "record_campaign_result", payload, campaign_id=campaign_id, key=key
        )
    )


@router.post("/campaigns/{campaign_id}/cancel")
async def cancel_campaign(campaign_id: str, body: CampaignCancelBody) -> dict:
    _no_org_in_mock()
    payload = {"campaign_id": campaign_id, "reason": body.reason}
    return ok(
        await marketing_client.call(
            "cancel_campaign", payload, campaign_id=campaign_id, key=f"ui:cancel:{campaign_id}"
        )
    )


class BriefHandoffBody(BaseModel):
    """`auto`면 마케팅이 기획안에서 종류를 고른다. 종류·`fields`를 주면 관리자 선택이 우선한다."""

    media_kind: Literal["image", "video", "carousel", "auto"] = "image"
    # 관리자가 정한 장면 템플릿 필드(이름 → 값). 값 검사는 마케팅이 화이트리스트로 한다
    fields: dict[str, str] | None = Field(default=None, max_length=8)
    autofill: bool = False  # 나머지 필드를 기획안 근거·기본값으로 채운다
    revise: bool = False  # 이미 넘긴 기획안의 미디어 요청 초안을 다시 만든다

    @field_validator("fields")
    @classmethod
    def _short_fields(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        for name, item in (value or {}).items():
            if not (1 <= len(name) <= 40 and 1 <= len(item) <= 60):
                raise ValueError("fields 이름은 1~40자, 값은 1~60자")
        return value


@router.post("/marketing/briefs/{proposal_id}/sns-handoff")
async def handoff_brief_to_sns(
    body: BriefHandoffBody,
    proposal_id: str = Path(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"),
) -> dict:
    """받은 기획안으로 SNS 글 초안과 미디어 요청 초안을 만든다. 같은 기획안은 다시 불러도 같은 결과.

    미디어 생성(B 등급 비용)과 SNS 게시(C 등급 사람 승인)는 여기서 하지 않는다.
    실패 이유(가격표 없음 등)는 오류가 아니라 결과의 `sns_handoff.reason_code`로 돌려준다.
    `revise`로 종류·필드를 바꾸다 막히면 결과 `outcome`이 `revise_rejected`(보관본 그대로)다.
    """
    _no_org_in_mock()
    extra = body.model_dump(exclude={"media_kind"}, exclude_defaults=True)
    key = f"ui:sns-handoff:{proposal_id}:{body.media_kind}"
    if extra:  # 내용이 다르면 키도 다르다(옛 호출의 키는 그대로)
        raw = json.dumps(extra, sort_keys=True, ensure_ascii=False)
        key += ":" + hashlib.sha256(raw.encode()).hexdigest()[:16]
    return ok(await marketing_client.handoff_call(proposal_id, body.media_kind, key, extra))


_PROPOSAL_ID = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"


class BriefMediaBody(BaseModel):
    """본문은 선택이다. 영상 길이만 받는다(종류·필드는 받지 않는다: 다른 키는 무시한다)."""

    duration_s: int | None = Field(default=None, ge=1, le=90, strict=True)  # 코드 절대 상한 90초
    # 경고창에서 '계속'을 눌렀다는 화면의 주장(감사 기록용). 서버는 믿지 않고 가드에 쓰지 않는다
    confirmed_long: bool | None = Field(default=None, strict=True)


@router.post("/marketing/briefs/{proposal_id}/media")
async def prepare_brief_media(
    proposal_id: str = Path(pattern=_PROPOSAL_ID), body: BriefMediaBody | None = None
) -> dict:
    """넘긴 기획안의 저장된 미디어 요청(종류·필드)으로 미디어 초안을 만든다.

    본문은 선택이고 영상 길이(`duration_s`, 1~90)만 받는다. 설정 상한(운영자가 정한 값)을 넘는지는
    마케팅이 판정해 `duration_over_limit`으로 돌려준다.

    마케팅 `prepare_brief_media` → 기존 `prepare_sns_post_from_media`(B등급 안전 관문·비용 상한·
    AI 라벨·점검). 게시(`publish_sns`, C등급 사람 승인)는 하지 않는다. 영상은 길게 걸릴 수 있다.
    보류·상한 초과·미정 필드 같은 판단 결과는 오류가 아니라 `status`·`outcome`으로 돌려준다.
    """
    _no_org_in_mock()
    return ok(
        await marketing_client.brief_media_call(
            proposal_id,
            body.duration_s if body else None,
            confirmed_long=bool(body and body.confirmed_long),
        )
    )


@router.post("/marketing/briefs/{proposal_id}/creative-record")
async def prepare_brief_creative(
    request: Request, proposal_id: str = Path(pattern=_PROPOSAL_ID)
) -> dict:
    """넘어온 기획안의 영상 제작안으로 제작 기록(CR-…)을 만든다. 본문은 없다. 사람 토큰이 필요하다.

    돌려주는 값: `record_id`(제작 기록 화면으로 이동), `character_record_id`(대표 캐릭터,
    없으면 null), `reused`(이미 만든 기록). 같은 기획안은 몇 번 불러도 기록 하나다.
    영상은 만들지 않는다: 제작 기록의 영상 만들기(사람 승인)로 한다.
    404 기획안 없음 · 409 `NO_VIDEO_PLAN`(영상 제작안 없음)·`NO_SCENES`(쓸 장면 없음).
    """
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "제작 기록은 실제 모드에서만 된다")
    human_from_authorization(request.headers.get("authorization"))
    return ok(await marketing_client.brief_creative_call(proposal_id))


_PROMO_ITEM = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"  # 제작 기록 번호 또는 의뢰 영상 초안 번호


class PromoSitePublishBody(BaseModel):
    title: str = Field(min_length=1, max_length=40)
    customer: str = Field(min_length=1, max_length=20)
    # 사람이 "공개해도 되는 영상이에요(인물·음원·상표 권리)"를 체크했는가. true가 아니면 422
    rights_confirmed: bool = False


@router.get("/marketing/promo-site")
async def marketing_promo_site_status() -> dict:
    """AXcellent 홍보 사이트에 올린 영상과 남은 자리(3개). 읽을 때 승인 대기를 다시 확인한다."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "홍보 사이트는 실제 모드에서만 된다")
    return ok(await marketing_client.promo_site_status_call())


@router.post("/marketing/promo-site/{item_id}")
async def marketing_promo_site_publish(
    request: Request,
    body: PromoSitePublishBody,
    item_id: str = Path(pattern=_PROMO_ITEM),
) -> dict:
    """영상을 AXcellent 홍보 사이트에 올리기를 사람 승인에 올린다(C). 사람 토큰이 필요하다.

    권리 확인(rights_confirmed=true)이 없으면 422. 승인 전에는 공개되지 않는다.
    409 `PROMO_LIMIT_REACHED`(이미 3개)·`FEED_NOT_CONFIGURED`(서버 공개 폴더 미설정)."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "홍보 사이트는 실제 모드에서만 된다")
    who = human_from_authorization(request.headers.get("authorization"))
    if not body.rights_confirmed:
        raise ApiError(422, "RIGHTS_NOT_CONFIRMED", "공개해도 되는 영상인지 확인해 주세요")
    payload = body.model_dump() | {"item_id": item_id, "who": who}
    return ok(await marketing_client.promo_site_publish_call(payload))


@router.delete("/marketing/promo-site/{item_id}")
async def marketing_promo_site_remove(
    request: Request, item_id: str = Path(pattern=_PROMO_ITEM)
) -> dict:
    """홍보 사이트에서 내린다(승인 대기 중이면 취소)."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "홍보 사이트는 실제 모드에서만 된다")
    who = human_from_authorization(request.headers.get("authorization"))
    return ok(await marketing_client.promo_site_remove_call(item_id, who))


class BriefAudioBody(BaseModel):
    """영상 소리 선택. `keep`은 그대로 쓰기, `bgm`은 배경음악 따로 만들기."""

    choice: Literal["keep", "bgm"]
    # 화면의 "소리까지 들어 봤다" 체크(감사 기록용 주장). 서버는 믿지 않고 가드에 쓰지 않는다
    confirmed_listened: bool | None = Field(default=None, strict=True)
    bgm_mood: str | None = Field(default=None, max_length=32)
    bgm_genre: str | None = Field(default=None, max_length=32)


@router.post("/marketing/briefs/{proposal_id}/audio")
async def choose_brief_audio(
    body: BriefAudioBody, proposal_id: str = Path(pattern=_PROPOSAL_ID)
) -> dict:
    """만든 영상의 소리를 한 번 정한다: 이 영상 그대로 사용 / 배경음악 따로 만들기.

    마케팅 `choose_brief_audio`. `keep`은 결정만 기록한다(비용 없음). `bgm`은 영상은 재생하고
    BGM만 새로 만든다(B등급 안전 관문·비용 상한 그대로, 보류·상한 초과는 오류가 아니라
    `status`·`outcome`). 결정은 한 번만이고 게시 요청이 이미 있으면 바꾸지 않는다.
    게시(`publish_sns`, C등급 사람 승인)는 하지 않는다.
    """
    _no_org_in_mock()
    return ok(
        await marketing_client.brief_audio_call(
            proposal_id,
            body.choice,
            confirmed_listened=bool(body.confirmed_listened),
            bgm_mood=body.bgm_mood,
            bgm_genre=body.bgm_genre,
        )
    )


@router.get("/marketing/briefs")
async def list_marketing_briefs(limit: int = Query(50, ge=1, le=100)) -> dict:
    """마케팅이 받은 기획안 목록(마케팅 `list_campaign_briefs`, 읽기). 판매 서버를 거치지 않는다."""
    _no_org_in_mock()
    return ok(await marketing_client.briefs_list_call(limit))


@router.get("/marketing/briefs/{proposal_id}")
async def get_marketing_brief(proposal_id: str = Path(pattern=_PROPOSAL_ID)) -> dict:
    """받은 기획안 하나(마케팅 `get_campaign_brief`, 읽기). 없으면 404."""
    _no_org_in_mock()
    return ok(await marketing_client.brief_get_call(proposal_id))


@router.get("/marketing/outage-sns-drafts")
async def list_marketing_outage_sns_drafts(
    limit: int = Query(20, ge=1, le=100), include_merged: bool = False
) -> dict:
    """장애 사과·보상 SNS 글 초안 목록(마케팅 `list_outage_sns_drafts`, 읽기). 게시하지 않는다."""
    _no_org_in_mock()
    return ok(await marketing_client.outage_sns_drafts_list_call(limit, include_merged))


@router.get("/marketing/briefs/{proposal_id}/media/preview")
async def preview_brief_media(proposal_id: str = Path(pattern=_PROPOSAL_ID)) -> FileResponse:
    """준비된 미디어 초안의 미리보기. AI 표시를 입힌 결과 파일(`labeled.jpg|mp4`)만 내준다."""
    _no_org_in_mock()
    path, media_type = await marketing_client.brief_media_preview(proposal_id)
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "no-store"})


@router.post("/marketing/briefs/{proposal_id}/publish-request")
async def request_brief_publish(
    proposal_id: str = Path(pattern=_PROPOSAL_ID), retry: bool = False
) -> dict:
    """준비된 미디어 초안의 게시 요청(C등급 사람 승인 대기 건)을 만든다. 본문이 없다.

    마케팅 `request_brief_publish` → 기존 `publish_sns`. 이 호출은 승인 대기 건을 만들 뿐이고
    게시하지 않는다: 사람이 승인 화면에서 진행을 눌러야만 Instagram에 올라간다.
    `?retry=true`는 승인 마감이 지나 닫힌 건을 사람이 다시 요청하는 것이다(같은 경로, 새 경로 없음).
    마감 만료가 아닌 건은 마케팅이 `retry_*` 코드로 거부한다. 이 경로는 승인하지 않는다.
    """
    _no_org_in_mock()
    return ok(await marketing_client.brief_publish_request_call(proposal_id, retry))


class PublishControlBody(BaseModel):
    paused: bool
    reason: str = Field(default="", max_length=200)


@router.get("/marketing/publish-control")
async def get_publish_control() -> dict:
    """Instagram 게시 일시 중지 스위치 상태(사유·바꾼 사람·시각·최근 내력). 읽기는 누구나."""
    _no_org_in_mock()
    return ok(await marketing_client.publish_control_get())


@router.put("/marketing/publish-control")
async def set_publish_control(body: PublishControlBody, request: Request) -> dict:
    """게시만 멈추거나 푼다. 초안·미디어·자동 넘김은 그대로 돈다. 사람 토큰이 필요하다.

    마케팅 `set_publish_control`이 안전 관문을 지난다: 중지는 A(바로 적용), 재개는 C(사람 승인,
    `outcome=held`와 `review_id`). 바꾼 사람 이름은 토큰에서만 채운다.
    """
    _no_org_in_mock()
    return ok(
        await marketing_client.publish_control_set(body.paused, body.reason, request.state.human)
    )


@router.post("/marketing/publish-control/set")
async def set_publish_control_post(body: PublishControlBody, request: Request) -> dict:
    """`PUT /marketing/publish-control`과 같다. 화면은 이 주소를 쓴다.

    232 nginx 게이트는 쓰기 경로를 메서드별 location으로 연다. GET과 같은 주소에 PUT 전용
    location을 두면 그 주소의 GET(스위치 상태 읽기)까지 막혀서, 바꾸기는 다른 주소의 POST로 둔다.
    """
    return await set_publish_control(body, request)


class VideoProviderSelectBody(BaseModel):
    provider: str = Field(min_length=1, max_length=64)
    model: str = Field(default="", max_length=64)


class CustomVideoProviderBody(BaseModel):
    spec: dict


class CustomVideoProviderDeleteBody(BaseModel):
    id: str = Field(min_length=1, max_length=32)


@router.get("/marketing/video-providers")
async def get_video_providers() -> dict:
    """선택 가능한 영상 AI 공급자 목록·현재 선택·커스텀 스펙. 키 값은 없고 설정 여부만 있다."""
    _no_org_in_mock()
    return ok(await marketing_client.video_providers_get())


@router.post("/marketing/video-providers/select")
async def select_video_provider(body: VideoProviderSelectBody, request: Request) -> dict:
    """영상 공급자·모델을 고른다(A). 환경변수보다 우선한다. 사람 토큰이 필요하다."""
    _no_org_in_mock()
    return ok(
        await marketing_client.video_provider_select(body.provider, body.model, request.state.human)
    )


@router.post("/marketing/video-providers/custom")
async def save_custom_video_provider(body: CustomVideoProviderBody, request: Request) -> dict:
    """목록에 없는 영상 API를 등록한다. 늘 사람 승인(C, `held`와 `review_id`)을 거친다."""
    _no_org_in_mock()
    return ok(await marketing_client.video_provider_save_custom(body.spec, request.state.human))


@router.post("/marketing/video-providers/custom/delete")
async def delete_custom_video_provider(
    body: CustomVideoProviderDeleteBody, request: Request
) -> dict:
    """커스텀 영상 공급자를 지운다(A)."""
    _no_org_in_mock()
    return ok(await marketing_client.video_provider_delete_custom(body.id, request.state.human))


_DRAFT_ID = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"


class ManualPublishBody(BaseModel):
    permalink: str = Field(default="", max_length=500)
    ai_label_confirmed: StrictBool
    published_at: str | None = Field(default=None, max_length=64)  # 사람이 올린 시각(시각대 포함)


@router.get("/marketing/manual-publish/{post_draft_id}")
async def get_manual_publish_package(post_draft_id: str = Path(pattern=_DRAFT_ID)) -> dict:
    """수동 게시 안내 패키지(승인된 캡션·해시태그·AI 표시 문구·미디어 정보). 읽기는 누구나."""
    _no_org_in_mock()
    return ok(await marketing_client.manual_publish_package_get(post_draft_id))


@router.post("/marketing/manual-publish/{post_draft_id}/complete")
async def complete_manual_publish(
    body: ManualPublishBody, request: Request, post_draft_id: str = Path(pattern=_DRAFT_ID)
) -> dict:
    """사람이 Instagram에 직접 올린 건을 게시물 링크와 함께 완료로 기록한다. 사람 토큰이 필요하다.

    링크가 비었거나 형식이 틀리면 거절하고 게시 완료로 넘기지 않는다.
    링크가 실제로 있는 게시물인지는 확인하지 못한다. 기록한 사람은 토큰에서만 채운다.
    """
    _no_org_in_mock()
    return ok(
        await marketing_client.manual_publish_complete(
            post_draft_id,
            body.permalink,
            body.ai_label_confirmed,
            body.published_at,
            request.state.human,
        )
    )


@router.post("/marketing/outage-sns-drafts/{post_draft_id}/media")
async def prepare_outage_sns_media(post_draft_id: str = Path(pattern=_DRAFT_ID)) -> dict:
    """장애 사과·보상 초안에 이미지를 붙인다(사람이 '이 초안으로 진행'을 한 번 누름). 본문이 없다.

    마케팅 `prepare_outage_sns_media` → 기존 생성 흐름(B등급 안전 관문·건당/월 상한·단가표
    fail-closed·
    AI 라벨·점검). 장면·필드는 서버 코드 고정값이고 초안 캡션은 바뀌지 않는다. 게시하지 않는다.
    진행 불가(병합됨·게시 이력·검사 미통과)·보류·상한 초과는 오류가 아니라 `status`·`outcome`이다.
    """
    _no_org_in_mock()
    return ok(await marketing_client.outage_media_call(post_draft_id))


@router.get("/marketing/outage-sns-drafts/{post_draft_id}/media/preview")
async def preview_outage_sns_media(post_draft_id: str = Path(pattern=_DRAFT_ID)) -> FileResponse:
    """이미지를 붙인 초안의 미리보기. AI 표시를 입힌 결과 파일(`labeled.jpg`)만 내준다."""
    _no_org_in_mock()
    path, media_type = await marketing_client.outage_media_preview(post_draft_id)
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "no-store"})


@router.get("/marketing/request-videos")
async def list_request_videos(
    request_id: str | None = Query(default=None, pattern=r"^wr_[A-Za-z0-9_-]{1,60}$"),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict:
    """의뢰(`wr_*`) 홍보 영상 목록(읽기). 영상이 만들어진 초안만, 최신 순.

    `labeled`가 참일 때만 `preview_path`(AI 라벨 입힌 `labeled.mp4`)가 있다. 게시하지 않는다.
    """
    _no_org_in_mock()
    return ok(await marketing_client.request_videos_call(request_id, limit))


@router.get("/marketing/sns-drafts/{post_draft_id}/media/preview")
async def preview_sns_draft_media(post_draft_id: str = Path(pattern=_DRAFT_ID)) -> FileResponse:
    """의뢰 영상 초안의 미리보기. AI 표시를 입힌 결과 파일(`labeled.mp4|jpg`)만 내준다."""
    _no_org_in_mock()
    path, media_type = await marketing_client.sns_draft_media_preview(post_draft_id)
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "no-store"})


@router.post("/marketing/outage-sns-drafts/{post_draft_id}/publish-request")
async def request_outage_sns_publish(
    post_draft_id: str = Path(pattern=_DRAFT_ID), retry: bool = False
) -> dict:
    """이미지를 붙인 장애 초안의 게시 요청(C등급 사람 승인 대기 건)을 만든다. 본문이 없다.

    마케팅 `request_outage_sns_publish` → 기존 `publish_sns`. 승인 대기 건을 만들 뿐 게시하지
    않는다:
    사람이 카드 안 승인 패널에서 승인해야 Instagram에 올라간다. 만료 건의 사람 재요청은
    `?retry=true`.
    """
    _no_org_in_mock()
    return ok(await marketing_client.outage_publish_request_call(post_draft_id, retry))


class OutageSnsMergeBody(BaseModel):
    dry_run: bool = True  # 기본은 저장 없는 미리보기. 실제 병합은 사람이 false로 보낸다
    draft_ids: list[str] | None = Field(default=None, max_length=100)

    @field_validator("draft_ids")
    @classmethod
    def _ids(cls, value: list[str] | None) -> list[str] | None:
        for item in value or []:
            if not 1 <= len(item) <= 64:
                raise ValueError("draft_ids 값은 1~64자")
        return value


@router.post("/marketing/outage-sns-drafts/merge")
async def merge_outage_sns_drafts(body: OutageSnsMergeBody) -> dict:
    """장애 사과·보상 SNS 초안 중 거의 같은 것을 규칙으로 묶어 대표 1건만 남긴다(LLM 없음).

    마케팅 `merge_outage_sns_drafts`. 초안 저장소의 병합 표시(메타데이터)만 바꾸고 캡션·게시·비용은
    없다. 게시(C등급 사람 승인)는 건드리지 않는다. `dry_run=true`는 저장 없이 미리보기, 같은 병합을
    다시 해도 결과가 같다. 사람 토큰이 필요하다(쓰기 POST).
    """
    _no_org_in_mock()
    return ok(await marketing_client.outage_sns_merge_call(body.draft_ids, body.dry_run))


class VideoPostPrepareBody(BaseModel):
    """영상 게시물 준비. 공지·쿠폰·기획안(proposal_id) 중 정확히 하나. 자유 프롬프트 없음."""

    notice_id: str | None = Field(default=None, min_length=1, max_length=100)
    coupon: dict[str, Any] | None = None
    proposal_id: str | None = Field(
        default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$", max_length=64
    )
    media_kind: Literal["video"] = "video"
    scene_template_id: str = Field(min_length=1, max_length=100)
    fields: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _one_source(self) -> VideoPostPrepareBody:
        given = [x for x in (self.notice_id, self.coupon, self.proposal_id) if x is not None]
        if len(given) != 1:
            raise ValueError("notice_id, coupon, proposal_id 중 하나만 준다")
        return self


class VideoPostPublishBody(BaseModel):
    publish_input: dict[str, Any]


@router.post("/marketing/video-post/prepare")
async def prepare_video_post(body: VideoPostPrepareBody) -> dict:
    """영상 생성 + 게시 초안 준비(마케팅 `prepare_sns_post_from_media`). 길게 걸릴 수 있다."""
    _no_org_in_mock()
    payload = body.model_dump(exclude_none=True)
    return ok(await marketing_client.video_prepare_call(payload))


@router.post("/marketing/video-post/publish")
async def publish_video_post(body: VideoPostPublishBody) -> dict:
    """게시 요청(마케팅 `publish_sns`). C등급이라 `input-required`+`review_id`가 그대로 돌아온다."""
    _no_org_in_mock()
    return ok(await marketing_client.video_publish_call(body.publish_input))


class CharacterSheetImageBody(BaseModel):
    media_type: Literal["image/png", "image/jpeg", "image/webp"]
    # 원본 2MB 이하(base64 약 2.8MB). 화면이 올리기 전에 줄여서 보낸다
    data_base64: str = Field(min_length=1, max_length=MAX_CHARACTER_IMAGE_BASE64)


class CharacterExtraImageBody(CharacterSheetImageBody):
    # 11/25 같은 인물 추가 이미지 한 장의 용도
    label: Literal["full", "side", "face", "other"] = "other"


class CharacterSheetBody(BaseModel):
    image: CharacterSheetImageBody
    # 11/25 참조 여러 장: 대표 외 추가 최대 3장(가상 인물·일러스트만). 한 장씩 2MB라 요청 전체는
    # base64로 최대 약 11MB(앞단 nginx client_max_body_size 필요). 앱 자체 본문 한도는 없다
    extra_images: list[CharacterExtraImageBody] = Field(default_factory=list,
                                                        max_length=MAX_EXTRA_IMAGES)  # fmt: skip
    note: str | None = Field(default=None, max_length=200)
    # 제작 기록에 남길 작은 미리보기(긴 변 256px JPEG base64).
    # 없거나 이상하면 미리보기 없이 기록한다
    thumbnail_base64: str | None = Field(default=None, max_length=80_000)
    # 11/24 올린 이미지 종류: real_photo(실제 사람 사진 → 그림체로, 기본) · virtual_human(AI 가상
    # 인물 → 그대로 참조) · illustration(그림·일러스트 → 그대로). virtual_human은 "실존 인물이 아닌
    # AI 가상 인물이고 우리 회사가 쓸 권리가 있다" 확인(virtual_confirmed)이 있어야 한다(없으면 422)
    kind: Literal["real_photo", "virtual_human", "illustration"] = "real_photo"
    virtual_confirmed: bool = False

    @model_validator(mode="after")
    def _virtual_needs_confirm(self) -> CharacterSheetBody:
        if self.kind == "virtual_human" and not self.virtual_confirmed:
            raise ValueError("AI 가상 인물은 실존 인물이 아니고 쓸 권리가 있다는 확인이 필요하다")
        if self.extra_images and self.kind == "real_photo":
            raise ValueError("추가 이미지는 AI 가상 인물·일러스트만 올릴 수 있다")
        return self


@router.post("/marketing/character-sheet")
async def marketing_character_sheet(body: CharacterSheetBody) -> dict:
    """올린 캐릭터 이미지로 캐릭터 시트 이미지 프롬프트를 만든다.

    마케팅 `character_sheet_prompt`(read). 이미지는 저장하지 않고 이미지를 만들지 않는다.
    목 모드에서는 하지 않는다(LLM이 이미지를 읽어야 한다).
    """
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "캐릭터 시트는 실제 모드에서만 된다")
    note = (body.note or "").strip() or None
    return ok(
        await marketing_client.character_sheet_call(
            body.image.model_dump(),
            note,
            body.thumbnail_base64 or None,
            kind=body.kind,
            virtual_confirmed=body.virtual_confirmed,
            extra_images=[e.model_dump() for e in body.extra_images],
        )  # fmt: skip
    )


@router.get("/marketing/higgsfield/status")
async def marketing_higgsfield_status() -> dict:
    """Higgsfield 연결 상태(마케팅 `higgsfield_status`, read). 키 값은 돌려주지 않는다."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "Higgsfield 연결 확인은 실제 모드에서만 된다")
    return ok(await marketing_client.higgsfield_status_call())


class StoryboardBody(BaseModel):
    story: str = Field(min_length=1, max_length=MAX_STORY)
    character_en: str | None = Field(default=None, max_length=MAX_CHARACTER_EN)
    style_en: str | None = Field(default=None, max_length=MAX_STYLE_EN)
    shots: Literal[6, 9, 12] = DEFAULT_SHOTS
    record_id: str | None = Field(default=None, pattern=r"^CR-[0-9a-f]{12}$")  # 이어 붙일 제작 기록
    # 11/25 true면 바로 답하고 뒤에서 만든다(record_id 필수, 끝나면 기록에 붙는다).
    # 화면은 기록을 다시 읽는다.
    # 대본을 따르는 6칸 이상 스토리보드는 60초를 넘겨 nginx에서 502로 끊기고 결과도 버려졌다
    background: StrictBool = False


_STORYBOARD_TASKS: set[asyncio.Task[Any]] = set()
# 11/25 뒤에서 만드는 스토리보드의 마지막 상태(기록 번호별, 메모리).
# 실패하면 화면이 이유를 보여 준다.
# 재시작하면 비워진다(그때 화면은 "모름"으로 보고 기록만 다시 읽는다)
_STORYBOARD_JOBS: dict[str, dict[str, Any]] = {}
_STORYBOARD_JOBS_MAX = 200


def _set_storyboard_job(record_id: str, **job: Any) -> None:
    if record_id not in _STORYBOARD_JOBS and len(_STORYBOARD_JOBS) >= _STORYBOARD_JOBS_MAX:
        _STORYBOARD_JOBS.pop(next(iter(_STORYBOARD_JOBS)))
    _STORYBOARD_JOBS[record_id] = {"at": datetime.now(UTC).isoformat(), **job}


async def _storyboard_in_background(
    story: str, character_en: str | None, style_en: str | None, shots: int, record_id: str
) -> None:
    try:
        await marketing_client.storyboard_call(
            story,
            character_en,
            style_en,
            shots,
            record_id,
            deadline_s=marketing_client.STORYBOARD_BACKGROUND_DEADLINE_SECONDS,
        )
    except ApiError as exc:
        logger.warning("스토리보드(뒤에서 만들기) 실패: %s %s", record_id, exc.code)
        _set_storyboard_job(record_id, status="failed", code=exc.code, message=exc.message)
        return
    except Exception:  # noqa: BLE001 - 이유는 서버 로그에만, 화면엔 코드만
        logger.exception("스토리보드(뒤에서 만들기) 실패: %s", record_id)
        _set_storyboard_job(record_id, status="failed", code="ERROR", message="서버 오류")
        return
    _set_storyboard_job(record_id, status="done")


@router.post("/marketing/storyboard")
async def marketing_storyboard(body: StoryboardBody) -> dict:
    """줄거리와 이미지 시트 캐릭터 문장으로 장면별 구도를 정한 스토리보드 프롬프트를 만든다.

    마케팅 `storyboard_prompt`(read). 이미지를 만들지 않고 저장하지 않는다.
    목 모드에서는 하지 않는다(LLM이 장면을 나눠야 한다).
    """
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "스토리보드는 실제 모드에서만 된다")
    story = body.story.strip()
    if not story:
        raise ApiError(422, "NO_STORY", "줄거리를 적어 주세요")
    if body.background:
        if not body.record_id:
            raise ApiError(422, "NO_RECORD", "뒤에서 만들 때는 제작 기록(record_id)이 필요하다")
        task = asyncio.create_task(
            _storyboard_in_background(
                story,
                (body.character_en or "").strip() or None,
                (body.style_en or "").strip() or None,
                body.shots,
                body.record_id,
            )
        )
        _set_storyboard_job(body.record_id, status="running")
        _STORYBOARD_TASKS.add(task)  # 끝나기 전에 가비지 수집되지 않게 잡아 둔다
        task.add_done_callback(_STORYBOARD_TASKS.discard)
        return ok({"record_id": body.record_id, "started": True})
    return ok(
        await marketing_client.storyboard_call(
            story,
            (body.character_en or "").strip() or None,
            (body.style_en or "").strip() or None,
            body.shots,
            body.record_id,
        )
    )


@router.get("/marketing/storyboard/jobs/{record_id}")
async def marketing_storyboard_job(
    record_id: str = Path(pattern=r"^CR-[0-9a-f]{12}$"),
) -> dict:
    """뒤에서 만드는 스토리보드의 마지막 상태(running·done·failed). 없으면 status "none"."""
    return ok({"record_id": record_id, **_STORYBOARD_JOBS.get(record_id, {"status": "none"})})


@router.get("/marketing/creative-records")
async def marketing_creative_records(
    limit: int = Query(50, ge=1, le=200), deleted: int = Query(0, ge=0, le=1)
) -> dict:
    """이미지 시트·스토리보드 제작 기록 목록(마케팅 `creative_records_list`, read).

    기본은 삭제(숨김)한 기록을 뺀다. `?deleted=1`이면 삭제한 기록만(삭제한 사람·때 포함)."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "제작 기록은 실제 모드에서만 된다")
    if deleted:
        return ok(await marketing_client.creative_records_deleted_call(limit))
    return ok(await marketing_client.creative_records_call(limit))


@router.post("/marketing/creative-records/{record_id}/hide")
async def marketing_creative_record_hide(
    request: Request, record_id: str = Path(pattern=r"^CR-[0-9a-f]{12}$")
) -> dict:
    """제작 기록 삭제 = 숨김(되돌릴 수 있다, 파일·영상·게시물은 지우지 않는다). 사람 토큰만.

    끝나지 않은 의뢰(또는 사람 확인을 기다리는 의뢰)가 이 기록을 쓰면 409 `RECORD_IN_USE`
    (`error.request_ids`)로 막는다. 끝난 의뢰는 막지 않는다. 대표 캐릭터면 409 `BRAND_CHARACTER`."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "제작 기록은 실제 모드에서만 된다")
    authorization = request.headers.get("authorization")
    who = human_from_authorization(authorization)
    using = await relay.open_requests_using_record(record_id, authorization)
    if using:
        raise ApiError(
            409,
            "RECORD_IN_USE",
            "진행 중인 의뢰가 쓰고 있어서 삭제할 수 없어요. 의뢰를 먼저 끝내거나 삭제해 주세요",
            extra={"request_ids": using},
        )
    return ok(await marketing_client.creative_record_hide_call(record_id, who))


@router.post("/marketing/creative-records/{record_id}/unhide")
async def marketing_creative_record_unhide(
    request: Request, record_id: str = Path(pattern=r"^CR-[0-9a-f]{12}$")
) -> dict:
    """삭제(숨김)한 제작 기록을 되돌린다. 사람 토큰만."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "제작 기록은 실제 모드에서만 된다")
    human_from_authorization(request.headers.get("authorization"))
    return ok(await marketing_client.creative_record_unhide_call(record_id))


@router.get("/marketing/creative-records/{record_id}")
async def marketing_creative_record(
    record_id: str = Path(pattern=r"^CR-[0-9a-f]{12}$"),
) -> dict:
    """제작 기록 하나(마케팅 `creative_record_get`, read)."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "제작 기록은 실제 모드에서만 된다")
    return ok(await marketing_client.creative_record_call(record_id))


@router.post("/marketing/creative-records/{record_id}/video")
async def marketing_creative_video(
    request: Request, record_id: str = Path(pattern=r"^CR-[0-9a-f]{12}$")
) -> dict:
    """스토리보드 그림으로 Higgsfield 영상 만들기를 사람 승인에 올린다(`creative_video_request`, C).

    승인 전에는 아무것도 만들지 않는다. 요청한 사람 이름은 사람 토큰에서 채운다.
    11/26 본문 `{"regenerate": true}`: 기술 검사 확인 필요인 다 만든 영상을 다시 만들기(사람 버튼).
    """
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "제작 기록은 실제 모드에서만 된다")
    who = human_from_authorization(request.headers.get("authorization"))
    try:
        body = await request.json()
    except ValueError:
        body = {}
    regenerate = isinstance(body, dict) and body.get("regenerate") is True
    if regenerate:
        return ok(await marketing_client.creative_video_call(record_id, who, regenerate=True))
    return ok(await marketing_client.creative_video_call(record_id, who))


@router.post("/marketing/creative-records/{record_id}/board-image")
async def marketing_creative_board_image(
    record_id: str = Path(pattern=r"^CR-[0-9a-f]{12}$"),
) -> dict:
    """[Higgsfield 그림으로 다시 그리기] 스토리보드 그림만 만든다.

    마케팅 `creative_board_redraw`(read)를 부른다.

    LLM을 부르지 않는다. 안전 관문·그림 크레딧 예약은 지금 스토리보드 그림 규칙 그대로다.
    다른 회사 기록은 404. 결과 `item`은 기록의 `render.board_image`."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "제작 기록은 실제 모드에서만 된다")
    return ok(await marketing_client.creative_board_redraw_call(record_id))


@router.post("/marketing/creative-records/{record_id}/keyframes/{index}/redraw")
async def marketing_creative_keyframe_redraw(
    record_id: str = Path(pattern=r"^CR-[0-9a-f]{12}$"),
    index: int = Path(ge=0, le=9),
) -> dict:
    """키프레임 한 장 [다시 그리기] (11/25). 마케팅 `creative_keyframe_redraw`(read)를 부른다.

    LLM을 부르지 않는다. 안전 관문·그림 크레딧 예약은 지금 그림 규칙 그대로(그림 1장).
    다른 회사 기록은 404. 결과 `item`은 기록의 `render.keyframes`."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "제작 기록은 실제 모드에서만 된다")
    return ok(await marketing_client.creative_keyframe_redraw_call(record_id, index))


class CreativeScriptBody(BaseModel):
    story: str | None = Field(default=None, max_length=MAX_STORY)  # 비우면 기록의 줄거리
    scenes: Literal[6, 9, 12] = 6  # 스토리보드 칸 수와 같다
    seconds: Literal[15, 30, 60] = 30


@router.post("/marketing/creative-records/{record_id}/script")
async def marketing_creative_script(
    body: CreativeScriptBody, record_id: str = Path(pattern=r"^CR-[0-9a-f]{12}$")
) -> dict:
    """영상 대본을 AI로 쓴다(처음·다시 쓰기, 마케팅 `creative_script`, read).

    기록의 대본 칸만 바꾼다. 대본은 상세(GET /marketing/creative-records/{id})의 `script`로 읽는다.
    """
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "대본은 실제 모드에서만 된다")
    story = (body.story or "").strip() or None
    return ok(
        await marketing_client.creative_script_call(record_id, story, body.scenes, body.seconds)
    )


class ScriptSceneBody(BaseModel):
    start_s: float = Field(ge=0, le=600)
    end_s: float = Field(gt=0, le=600)
    visual_ko: str = Field(min_length=1, max_length=200)
    speaker_ko: str = Field(default="", max_length=40)
    line_ko: str = Field(default="", max_length=200)
    caption_ko: str = Field(default="", max_length=60)


class CreativeScriptSaveBody(BaseModel):
    title_ko: str = Field(min_length=1, max_length=80)
    scenes: list[ScriptSceneBody] = Field(min_length=1, max_length=12)
    cta_ko: str = Field(default="", max_length=120)


@router.post("/marketing/creative-records/{record_id}/script/save")
async def marketing_creative_script_save(
    request: Request,
    body: CreativeScriptSaveBody,
    record_id: str = Path(pattern=r"^CR-[0-9a-f]{12}$"),
) -> dict:
    """사람이 고친 대본을 저장한다(마케팅 `creative_script_save`, read).

    고친 사람은 사람 토큰에서 채운다."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "대본은 실제 모드에서만 된다")
    who = human_from_authorization(request.headers.get("authorization"))
    script = {
        "title_ko": body.title_ko.strip() or body.title_ko,
        "cta_ko": body.cta_ko.strip(),
        "scenes": [{"no": i, **s.model_dump()} for i, s in enumerate(body.scenes, start=1)],
    }
    return ok(await marketing_client.creative_script_save_call(record_id, script, who))


class OverlayCaptionBody(BaseModel):
    no: int = Field(ge=1, le=12)  # 스토리보드 칸 번호
    caption_ko: str = Field(default="", max_length=60)  # 비우면 그 칸은 자막 없음


class CreativeOverlayBody(BaseModel):
    captions: list[OverlayCaptionBody] = Field(min_length=1, max_length=12)


@router.post("/marketing/creative-records/{record_id}/overlay")
async def marketing_creative_overlay(
    body: CreativeOverlayBody,
    request: Request,
    record_id: str = Path(pattern=r"^CR-[0-9a-f]{12}$"),
) -> dict:
    """사람이 고친 자막으로 최신 영상에 자막·엔드카드를 다시 얹는다(`creative_overlay_redo`, read).

    크레딧·안전 관문 없음. 결과는 기록의 `render.overlay`·`render.overlay_video`로 읽는다."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "제작 기록은 실제 모드에서만 된다")
    who = human_from_authorization(request.headers.get("authorization"))
    captions = [c.model_dump() for c in body.captions]
    return ok(await marketing_client.creative_overlay_call(record_id, captions, who))


class CreativeThumbnailsBody(BaseModel):
    # 후보가 이미 있으면 true일 때만 다시 만든다([다시 만들기])
    regenerate: bool = False


@router.post("/marketing/creative-records/{record_id}/thumbnails")
async def marketing_creative_thumbnails(
    body: CreativeThumbnailsBody,
    request: Request,
    record_id: str = Path(pattern=r"^CR-[0-9a-f]{12}$"),
) -> dict:
    """영상 썸네일 후보 3장 만들기를 사람 결정(C generate_creative_thumbnails)에 올린다. 사람 토큰.

    승인 전에는 Higgsfield를 부르지 않는다.
    같은 주소에 GET은 없다(후보 그림은 `/thumbnails/{id}`)."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "제작 기록은 실제 모드에서만 된다")
    who = human_from_authorization(request.headers.get("authorization"))
    return ok(await marketing_client.creative_thumbnails_call(record_id, body.regenerate, who))


class CreativeThumbnailBody(BaseModel):
    """썸네일 후보 중 하나(`render.thumbnails.candidates[].media_id`). 후보 밖 값은 422."""

    media_id: str = Field(pattern=r"^thm_[0-9a-f]{12}$")


@router.post("/marketing/creative-records/{record_id}/thumbnail")
async def marketing_creative_thumbnail_select(
    body: CreativeThumbnailBody,
    request: Request,
    record_id: str = Path(pattern=r"^CR-[0-9a-f]{12}$"),
) -> dict:
    """제작 기록 썸네일을 고른다. 사람 토큰. 승인 대기 중에 바꾸면 그 승인은 무효다."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "썸네일 고르기는 실제 모드에서만 된다")
    who = human_from_authorization(request.headers.get("authorization"))
    return ok(await marketing_client.creative_thumbnail_select_call(record_id, body.media_id, who))


@router.get("/marketing/creative-records/{record_id}/thumbnails/{media_id}")
async def marketing_creative_thumbnail_image(
    record_id: str = Path(pattern=r"^CR-[0-9a-f]{12}$"),
    media_id: str = Path(pattern=r"^thm_[0-9a-f]{12}$"),
) -> FileResponse:
    """썸네일 후보 그림(Higgsfield로 만든 AI 표시 포함 JPEG). 후보 기록과 같은 파일만."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "제작 기록은 실제 모드에서만 된다")
    path = await marketing_client.creative_thumbnail_file(record_id, media_id)
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


class BrandCharacterMarkBody(BaseModel):
    # 사람이 "우리 회사가 쓸 권리가 있는 그림이에요"를 체크했는가. true가 아니면 422
    rights_confirmed: bool = False


@router.get("/marketing/brand-characters")
async def marketing_brand_characters(request: Request) -> dict:
    """로그인한 회사의 대표 캐릭터(최대 3개, 마지막 것이 기본).

    사람 토큰이 필요하고, 다른 회사 기록은 보이지 않는다."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "제작 기록은 실제 모드에서만 된다")
    human_from_authorization(request.headers.get("authorization"))
    return ok(await marketing_client.brand_characters_call())


@router.post("/marketing/brand-characters/{record_id}")
async def marketing_brand_character_mark(
    request: Request,
    body: BrandCharacterMarkBody,
    record_id: str = Path(pattern=r"^CR-[0-9a-f]{12}$"),
) -> dict:
    """제작 기록을 회사 대표 캐릭터로 표시한다. 권리 확인(rights_confirmed=true)이 없으면 422.

    확인한 사람은 사람 토큰에서 채워 기록에 남긴다(누가·언제)."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "제작 기록은 실제 모드에서만 된다")
    who = human_from_authorization(request.headers.get("authorization"))
    if not body.rights_confirmed:
        raise ApiError(
            422, "RIGHTS_NOT_CONFIRMED", "우리 회사가 쓸 권리가 있는 그림인지 확인해 주세요"
        )
    return ok(await marketing_client.brand_character_mark_call(record_id, True, who))


@router.delete("/marketing/brand-characters/{record_id}")
async def marketing_brand_character_unmark(
    request: Request, record_id: str = Path(pattern=r"^CR-[0-9a-f]{12}$")
) -> dict:
    """대표 캐릭터 표시만 뗀다(제작 기록은 남는다)."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "제작 기록은 실제 모드에서만 된다")
    who = human_from_authorization(request.headers.get("authorization"))
    return ok(await marketing_client.brand_character_unmark_call(record_id, who))


@router.get("/marketing/creative-records/{record_id}/asset/{part}")
async def marketing_creative_asset(
    record_id: str = Path(pattern=r"^CR-[0-9a-f]{12}$"),
    part: str = Path(
        pattern=r"^(sheet_image|board_image|video|final_video|overlay_video|motion_video|"
        r"original_image|keyframe_[0-9]|cast_[12])$"
    ),
) -> FileResponse:
    """제작 기록의 Higgsfield 결과 파일(시트 그림·스토리보드 그림·영상·키프레임 그림).

    기록된 sha256과 같을 때만 내준다.
    """
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "제작 기록은 실제 모드에서만 된다")
    path, media_type = await marketing_client.creative_asset(record_id, part)
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "no-store"})


@router.post("/marketing/creative-records/{record_id}/upload/{part}")
async def marketing_creative_upload(
    request: Request,
    record_id: str = Path(pattern=r"^CR-[0-9a-f]{12}$"),
    part: str = Path(pattern=r"^(sheet_image|board_image|video|final_video|motion_video)$"),
    name: str | None = Query(None, max_length=120),
) -> dict:
    """사람이 만든 그림·영상을 제작 기록에 올린다(`creative_record_attach`, A).

    본문은 파일 바이트 그대로(JPG·PNG 그림 또는 MP4 영상). 형식은 앞 바이트로 확인한다.
    """
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "제작 기록은 실제 모드에서만 된다")
    who = human_from_authorization(request.headers.get("authorization"))
    return ok(await marketing_client.creative_upload(record_id, part, request.stream(), who, name))


_CAMPAIGN_ID = r"^cmp_[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"


class AdMetricsBody(BaseModel):
    """광고 숫자 한 줄. 비우면(None) 모름, 0이면 0.

    적은 사람은 토큰에서 채운다(본문에서 받지 않는다).
    """

    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    source: str = Field(min_length=1, max_length=20)
    medium: str = Field(min_length=1, max_length=20)
    impressions: int | None = Field(default=None, ge=0, le=10**12, strict=True)
    clicks: int | None = Field(default=None, ge=0, le=10**12, strict=True)
    spend_krw: int | None = Field(default=None, ge=0, le=10**13, strict=True)
    report_ref: str | None = Field(default=None, max_length=120)


class CampaignLinkBody(BaseModel):
    base_url: str = Field(min_length=1, max_length=2048)
    source: str = Field(min_length=1, max_length=20)
    medium: str = Field(min_length=1, max_length=20)


@router.get("/marketing/campaigns/{campaign_id}/ad-metrics")
async def marketing_ad_metrics(campaign_id: str = Path(pattern=_CAMPAIGN_ID)) -> dict:
    """캠페인 광고 숫자 원본 줄·칸별 합계·조합표(`get_campaign_ad_metrics`, read). 비율은 없다."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "광고 숫자는 실제 모드에서만 된다")
    return ok(await marketing_client.ad_metrics_call(campaign_id))


@router.post("/marketing/campaigns/{campaign_id}/ad-metrics")
async def marketing_record_ad_metrics(
    body: AdMetricsBody, request: Request, campaign_id: str = Path(pattern=_CAMPAIGN_ID)
) -> dict:
    """광고 숫자 한 줄 적기·고쳐 쓰기(`record_campaign_ad_metrics`, A). 사람 토큰만."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "광고 숫자는 실제 모드에서만 된다")
    who = human_from_authorization(request.headers.get("authorization"))
    payload = body.model_dump() | {"entered_by": who}
    return ok(await marketing_client.ad_metrics_call(campaign_id, payload))


@router.post("/marketing/campaigns/{campaign_id}/link")
async def marketing_campaign_link(
    body: CampaignLinkBody, campaign_id: str = Path(pattern=_CAMPAIGN_ID)
) -> dict:
    """꼬리표 붙인 추적 링크(`build_campaign_link`, read). 어긋난 입력은 이유를 돌려준다."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "추적 링크는 실제 모드에서만 된다")
    return ok(await marketing_client.campaign_link_call(campaign_id, body.model_dump()))


# 유튜브 영상의 캠페인 연결: 시작한 캠페인 번호 또는 ""(연결 풀기)
_YOUTUBE_CAMPAIGN = r"^(cmp_[A-Za-z0-9][A-Za-z0-9_-]{0,63})?$"


class YoutubeDraftBody(BaseModel):
    """비운 칸은 그대로 둔다. regenerate=true면 AI가 다시 쓴다."""

    regenerate: bool = False
    title: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=5000)
    tags: list[str] | None = Field(default=None, max_length=15)
    privacy: str | None = Field(default=None, pattern=r"^(private|unlisted|public)$")
    part: str | None = Field(default=None, pattern=r"^(video|final_video|overlay_video)$")
    # 어느 캠페인(cmp_…) 영상인지(선택). ""면 연결을 푼다. 올린 뒤에도 바꿀 수 있다
    campaign_id: str | None = Field(default=None, pattern=_YOUTUBE_CAMPAIGN)


@router.get("/marketing/campaigns")
async def marketing_campaigns(limit: int = Query(50, ge=1, le=200)) -> dict:
    """마케팅이 시작한 캠페인 대장(`list_marketing_campaigns`, read).

    유튜브 칸의 캠페인 고르기와 결과 저장 칸 미리 채우기에 쓴다.
    """
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "캠페인 대장은 실제 모드에서만 된다")
    return ok(await marketing_client.campaigns_list_call(limit))


@router.get("/marketing/youtube/status")
async def marketing_youtube_status() -> dict:
    """AXcellent 유튜브 채널 연결 상태(마케팅 `youtube_status`, read)."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "유튜브 연결은 실제 모드에서만 된다")
    return ok(await marketing_client.youtube_status_call())


@router.get("/marketing/instagram/status")
async def marketing_instagram_status() -> dict:
    """회사 인스타 연결 상태·프로필 주소(마케팅 `instagram_status`, read)."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "인스타 연결 상태는 실제 모드에서만 된다")
    return ok(await marketing_client.instagram_status_call())


@router.post("/marketing/creative-records/{record_id}/youtube/draft")
async def marketing_youtube_draft(
    body: YoutubeDraftBody,
    request: Request,
    record_id: str = Path(pattern=r"^CR-[0-9a-f]{12}$"),
) -> dict:
    """AI 유튜브 제목·설명·태그 초안 또는 사람이 고친 값 저장(`creative_youtube_draft`).

    사람 토큰.
    """
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "유튜브 초안은 실제 모드에서만 된다")
    human_from_authorization(request.headers.get("authorization"))
    payload = body.model_dump(exclude_none=True)
    return ok(await marketing_client.youtube_draft_call(record_id, payload))


@router.post("/marketing/creative-records/{record_id}/youtube")
async def marketing_youtube_request(
    request: Request, record_id: str = Path(pattern=r"^CR-[0-9a-f]{12}$")
) -> dict:
    """초안대로 유튜브 올리기를 사람 승인(C publish_youtube)에 올린다. 사람 토큰."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "유튜브 올리기는 실제 모드에서만 된다")
    who = human_from_authorization(request.headers.get("authorization"))
    return ok(await marketing_client.youtube_request_call(record_id, who))


class RequestVideoYoutubeDraftBody(BaseModel):
    """의뢰로 만든 영상의 유튜브 초안. 비운 칸은 그대로 둔다(올릴 영상은 늘 AI 라벨 입힌 파일)."""

    regenerate: bool = False
    title: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=5000)
    tags: list[str] | None = Field(default=None, max_length=15)
    privacy: str | None = Field(default=None, pattern=r"^(private|unlisted|public)$")
    campaign_id: str | None = Field(default=None, pattern=_YOUTUBE_CAMPAIGN)


@router.post("/marketing/request-videos/{post_draft_id}/youtube/draft")
async def marketing_request_video_youtube_draft(
    body: RequestVideoYoutubeDraftBody,
    request: Request,
    post_draft_id: str = Path(pattern=_DRAFT_ID),
) -> dict:
    """의뢰로 만든 영상의 AI 유튜브 제목·설명·태그 초안 또는 사람이 고친 값 저장. 사람 토큰."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "유튜브 초안은 실제 모드에서만 된다")
    human_from_authorization(request.headers.get("authorization"))
    payload = body.model_dump(exclude_none=True)
    return ok(await marketing_client.request_video_youtube_draft_call(post_draft_id, payload))


@router.post("/marketing/request-videos/{post_draft_id}/youtube")
async def marketing_request_video_youtube_request(
    request: Request, post_draft_id: str = Path(pattern=_DRAFT_ID)
) -> dict:
    """의뢰로 만든 영상(AI 라벨 입힌 파일)의 유튜브 올리기를 사람 승인(C publish_youtube)에."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "유튜브 올리기는 실제 모드에서만 된다")
    who = human_from_authorization(request.headers.get("authorization"))
    return ok(await marketing_client.request_video_youtube_request_call(post_draft_id, who))


class InstagramDraftBody(BaseModel):
    """인스타 릴스 캡션 초안. 비운 칸은 그대로 둔다(AI 생성 문구는 서버가 늘 붙인다)."""

    regenerate: bool = False
    caption: str | None = Field(default=None, max_length=2200)
    hashtags: list[str] | None = Field(default=None, max_length=5)
    part: str | None = Field(default=None, pattern=r"^(video|final_video|overlay_video)$")


class RequestVideoInstagramDraftBody(BaseModel):
    """의뢰 영상의 인스타 캡션 초안(올릴 영상은 늘 AI 라벨 입힌 파일)."""

    regenerate: bool = False
    caption: str | None = Field(default=None, max_length=2200)
    hashtags: list[str] | None = Field(default=None, max_length=5)


@router.post("/marketing/creative-records/{record_id}/instagram/draft")
async def marketing_instagram_draft(
    body: InstagramDraftBody,
    request: Request,
    record_id: str = Path(pattern=r"^CR-[0-9a-f]{12}$"),
) -> dict:
    """AI 인스타 캡션·해시태그 초안 또는 사람이 고친 값 저장(`creative_instagram_draft`). 사람
    토큰."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "인스타 초안은 실제 모드에서만 된다")
    human_from_authorization(request.headers.get("authorization"))
    payload = body.model_dump(exclude_none=True)
    return ok(await marketing_client.instagram_draft_call(record_id, payload))


@router.post("/marketing/creative-records/{record_id}/instagram")
async def marketing_instagram_request(
    request: Request, record_id: str = Path(pattern=r"^CR-[0-9a-f]{12}$")
) -> dict:
    """초안대로 인스타 릴스 올리기를 사람 승인(C publish_instagram_video)에 올린다. 사람 토큰."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "인스타 올리기는 실제 모드에서만 된다")
    who = human_from_authorization(request.headers.get("authorization"))
    return ok(await marketing_client.instagram_request_call(record_id, who))


@router.post("/marketing/request-videos/{post_draft_id}/instagram/draft")
async def marketing_request_video_instagram_draft(
    body: RequestVideoInstagramDraftBody,
    request: Request,
    post_draft_id: str = Path(pattern=_DRAFT_ID),
) -> dict:
    """의뢰로 만든 영상의 AI 인스타 캡션 초안 또는 사람이 고친 값 저장. 사람 토큰."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "인스타 초안은 실제 모드에서만 된다")
    human_from_authorization(request.headers.get("authorization"))
    payload = body.model_dump(exclude_none=True)
    return ok(await marketing_client.request_video_instagram_draft_call(post_draft_id, payload))


@router.post("/marketing/request-videos/{post_draft_id}/instagram")
async def marketing_request_video_instagram_request(
    request: Request, post_draft_id: str = Path(pattern=_DRAFT_ID)
) -> dict:
    """의뢰로 만든 영상(AI 라벨 입힌 파일)의 인스타 릴스 올리기를 사람 승인(C)에 올린다."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "인스타 올리기는 실제 모드에서만 된다")
    who = human_from_authorization(request.headers.get("authorization"))
    return ok(await marketing_client.request_video_instagram_request_call(post_draft_id, who))


class RequestVideoCoverBody(BaseModel):
    """썸네일 후보 중 하나(`covers[].media_id`). 후보 밖 값은 마케팅이 거절한다(422)."""

    media_id: str = Field(pattern=r"^cov_[0-9a-f]{12}$")


@router.post("/marketing/request-videos/{post_draft_id}/cover")
async def marketing_request_video_cover(
    body: RequestVideoCoverBody, request: Request, post_draft_id: str = Path(pattern=_DRAFT_ID)
) -> dict:
    """의뢰로 만든 영상의 썸네일을 고른다. 사람 토큰.

    승인 대기·승인 뒤에 바꾸면 그 승인은 무효다."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "썸네일 고르기는 실제 모드에서만 된다")
    who = human_from_authorization(request.headers.get("authorization"))
    return ok(await marketing_client.request_video_cover_call(post_draft_id, body.media_id, who))


@router.get("/marketing/request-videos/{post_draft_id}/covers/{media_id}")
async def marketing_request_video_cover_image(
    post_draft_id: str = Path(pattern=_DRAFT_ID),
    media_id: str = Path(pattern=r"^cov_[0-9a-f]{12}$"),
) -> FileResponse:
    """썸네일 후보 그림(라벨 입힌 영상에서 뽑은 AI 표시 포함 JPEG). 후보 기록과 같은 파일만."""
    _no_org_in_mock()
    path = await marketing_client.request_video_cover_file(post_draft_id, media_id)
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


class MarketingChatSendBody(BaseModel):
    thread_id: str | None = Field(default=None, min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=2000)
    # 대화에 올린 캐릭터 이미지로 먼저 만든 이미지 시트 기록
    # (POST /marketing/character-sheet의 record_id)
    record_id: str | None = Field(default=None, pattern=r"^CR-[0-9a-f]{12}$")


@router.get("/marketing-chat")
async def marketing_chat_list(request: Request) -> dict:
    """마케팅 AI 대화 목록. 사람 토큰이 필요하다. 남의 대화는 원문 없이 요약만(`restricted`)."""
    who = human_from_authorization(request.headers.get("authorization"))
    out = await marketing_client.chat_call("marketing_chat_list", {"who": who})
    return ok(out.get("threads", []))


@router.get("/marketing-chat/{thread_id}")
async def marketing_chat_get(thread_id: str, request: Request) -> dict:
    """단톡방 대화면 누구나 원문(`shared`·`owner`), 1:1 대화는 본인만 (chat_read)."""
    return ok(await chat_read.read("marketing", thread_id, request.headers.get("authorization")))


@router.post("/marketing-chat")
async def marketing_chat_send(body: MarketingChatSendBody, request: Request) -> dict:
    """말을 저장하고 `status: answering`으로 바로 돌려준다. 답은 GET으로 가져간다."""
    who = human_from_authorization(request.headers.get("authorization"))
    payload = (
        {"who": who, "message": body.message}
        | ({"thread_id": body.thread_id} if body.thread_id else {})
        | ({"record_id": body.record_id} if body.record_id else {})
    )
    out = await marketing_client.chat_call("marketing_chat_send", payload)
    return ok(out["thread"])


@router.post("/marketing-chat/{thread_id}/close")
async def marketing_chat_close(thread_id: str, request: Request) -> dict:
    who = human_from_authorization(request.headers.get("authorization"))
    out = await marketing_client.chat_call(
        "marketing_chat_close", {"who": who, "thread_id": thread_id}
    )
    return ok(out["thread"])


# ---- 기획 AI 직접 대화 (→ planning `planning_chat_*`). 마케팅 AI 대화와 같은 모양이다
class PlanningChatSendBody(BaseModel):
    thread_id: str | None = Field(default=None, min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=2000)


@router.get("/planning-chat")
async def planning_chat_list(request: Request) -> dict:
    """기획 AI 대화 목록. 사람 토큰이 필요하다. 남의 대화는 원문 없이 요약만(`restricted`)."""
    who = human_from_authorization(request.headers.get("authorization"))
    out = await planning_chat.call("planning_chat_list", {"who": who})
    return ok(out.get("threads", []))


@router.get("/planning-chat/{thread_id}")
async def planning_chat_get(thread_id: str, request: Request) -> dict:
    return ok(await chat_read.read("planning", thread_id, request.headers.get("authorization")))


@router.post("/planning-chat")
async def planning_chat_send(body: PlanningChatSendBody, request: Request) -> dict:
    """말을 저장하고 `status: answering`으로 바로 돌려준다. 답은 GET으로 가져간다."""
    who = human_from_authorization(request.headers.get("authorization"))
    payload = {"who": who, "message": body.message} | (
        {"thread_id": body.thread_id} if body.thread_id else {}
    )
    out = await planning_chat.call("planning_chat_send", payload)
    return ok(out["thread"])


@router.post("/planning-chat/{thread_id}/close")
async def planning_chat_close(thread_id: str, request: Request) -> dict:
    who = human_from_authorization(request.headers.get("authorization"))
    out = await planning_chat.call("planning_chat_close", {"who": who, "thread_id": thread_id})
    return ok(out["thread"])


# ---- 재무 AI 직접 대화 (→ finance `finance_chat_*`). 기획 AI 대화와 같은 모양이다.
# 조회·설명만 한다(장부·결산·정산은 바꾸지 않는다). 사람 토큰이 필요하다
class FinanceChatSendBody(BaseModel):
    thread_id: str | None = Field(default=None, min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=2000)


@router.get("/finance-chat")
async def finance_chat_list(request: Request) -> dict:
    """재무 AI 대화 목록. 남의 대화는 원문 없이 요약만(`restricted`)."""
    who = human_from_authorization(request.headers.get("authorization"))
    out = await finance_chat.call("finance_chat_list", {"who": who})
    return ok(out.get("threads", []))


@router.get("/finance-chat/{thread_id}")
async def finance_chat_get(thread_id: str, request: Request) -> dict:
    return ok(await chat_read.read("finance", thread_id, request.headers.get("authorization")))


@router.post("/finance-chat")
async def finance_chat_send(body: FinanceChatSendBody, request: Request) -> dict:
    """말을 저장하고 `status: answering`으로 바로 돌려준다. 답은 GET으로 가져간다."""
    who = human_from_authorization(request.headers.get("authorization"))
    payload = {"who": who, "message": body.message} | (
        {"thread_id": body.thread_id} if body.thread_id else {}
    )
    out = await finance_chat.call("finance_chat_send", payload)
    return ok(out["thread"])


@router.post("/finance-chat/{thread_id}/close")
async def finance_chat_close(thread_id: str, request: Request) -> dict:
    who = human_from_authorization(request.headers.get("authorization"))
    out = await finance_chat.call("finance_chat_close", {"who": who, "thread_id": thread_id})
    return ok(out["thread"])


# ---- 총괄 AI 직접 대화 (→ 총괄 `orchestrator_chat_*`). 재무 AI 대화와 같은 모양이다.
# 조회·설명만 한다(이벤트·승인·단계는 바꾸지 않는다). 사람 토큰이 필요하다
class OrchestratorChatSendBody(BaseModel):
    thread_id: str | None = Field(default=None, min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=2000)


@router.get("/orchestrator-chat")
async def orchestrator_chat_list(request: Request) -> dict:
    """총괄 AI 대화 목록. 남의 대화는 원문 없이 요약만(`restricted`)."""
    who = human_from_authorization(request.headers.get("authorization"))
    out = await orchestrator_chat.call("orchestrator_chat_list", {"who": who})
    return ok(out.get("threads", []))


@router.get("/orchestrator-chat/{thread_id}")
async def orchestrator_chat_get(thread_id: str, request: Request) -> dict:
    auth = request.headers.get("authorization")
    return ok(await chat_read.read("orchestrator", thread_id, auth))


@router.post("/orchestrator-chat")
async def orchestrator_chat_send(body: OrchestratorChatSendBody, request: Request) -> dict:
    """말을 저장하고 `status: answering`으로 바로 돌려준다. 답은 GET으로 가져간다."""
    who = human_from_authorization(request.headers.get("authorization"))
    buyer = buyer_id_from_authorization(request.headers.get("authorization"))
    payload = {"who": who, "message": body.message} | (
        {"thread_id": body.thread_id} if body.thread_id else {}
    )
    if buyer:  # 로그인 계정에 구매자 연결이 있을 때만(환불·교환 접수가 이 값으로 구매자를 정한다)
        payload["buyer_id"] = buyer
    out = await orchestrator_chat.call("orchestrator_chat_send", payload)
    return ok(out["thread"])


@router.post("/orchestrator-chat/{thread_id}/close")
async def orchestrator_chat_close(thread_id: str, request: Request) -> dict:
    who = human_from_authorization(request.headers.get("authorization"))
    payload = {"who": who, "thread_id": thread_id}
    out = await orchestrator_chat.call("orchestrator_chat_close", payload)
    return ok(out["thread"])


# ---- 데이터분석 AI 직접 대화 (→ data `data_chat_*`). 기획 AI 대화와 같은 모양
# + 대화 하루 상한(429 CHAT_LIMIT)
class DataChatSendBody(BaseModel):
    thread_id: str | None = Field(default=None, min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=2000)


@router.get("/data-chat")
async def data_chat_list(request: Request) -> dict:
    """데이터분석 AI 대화 목록. 사람 토큰이 필요하다. 남의 대화는 요약만(`restricted`)."""
    who = human_from_authorization(request.headers.get("authorization"))
    out = await data_chat.call("data_chat_list", {"who": who})
    return ok(out.get("threads", []))


@router.get("/data-chat/{thread_id}")
async def data_chat_get(thread_id: str, request: Request) -> dict:
    return ok(await chat_read.read("data", thread_id, request.headers.get("authorization")))


@router.post("/data-chat")
async def data_chat_send(body: DataChatSendBody, request: Request) -> dict:
    """말을 저장하고 `status: answering`으로 바로 돌려준다. 답은 GET으로 가져간다."""
    who = human_from_authorization(request.headers.get("authorization"))
    payload = {"who": who, "message": body.message} | (
        {"thread_id": body.thread_id} if body.thread_id else {}
    )
    out = await data_chat.call("data_chat_send", payload)
    return ok(out["thread"])


@router.post("/data-chat/{thread_id}/close")
async def data_chat_close(thread_id: str, request: Request) -> dict:
    who = human_from_authorization(request.headers.get("authorization"))
    out = await data_chat.call("data_chat_close", {"who": who, "thread_id": thread_id})
    return ok(out["thread"])


# ---- 인프라 AI 직접 대화 (→ incident `infra_chat_*`). 재무·기획 AI 대화와 같은 모양이다.
# 조회·설명만 한다(롤백·장애 넣기·빼기는 하지 않는다). 사람 토큰이 필요하다
class InfraChatSendBody(BaseModel):
    thread_id: str | None = Field(default=None, min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=2000)


@router.get("/infra-chat")
async def infra_chat_list(request: Request) -> dict:
    """인프라 AI 대화 목록. 남의 대화는 원문 없이 요약만(`restricted`)."""
    who = human_from_authorization(request.headers.get("authorization"))
    out = await infra_chat.call("infra_chat_list", {"who": who})
    return ok(out.get("threads", []))


@router.get("/infra-chat/{thread_id}")
async def infra_chat_get(thread_id: str, request: Request) -> dict:
    return ok(await chat_read.read("infra", thread_id, request.headers.get("authorization")))


@router.post("/infra-chat")
async def infra_chat_send(body: InfraChatSendBody, request: Request) -> dict:
    """말을 저장하고 `status: answering`으로 바로 돌려준다. 답은 GET으로 가져간다."""
    who = human_from_authorization(request.headers.get("authorization"))
    payload = {"who": who, "message": body.message} | (
        {"thread_id": body.thread_id} if body.thread_id else {}
    )
    out = await infra_chat.call("infra_chat_send", payload)
    return ok(out["thread"])


@router.post("/infra-chat/{thread_id}/close")
async def infra_chat_close(thread_id: str, request: Request) -> dict:
    who = human_from_authorization(request.headers.get("authorization"))
    out = await infra_chat.call("infra_chat_close", {"who": who, "thread_id": thread_id})
    return ok(out["thread"])


# ---- 개발 AI 직접 대화 (→ dev `dev_chat_*`). 기획 AI 대화와 같은 모양에 connection·mode가 더 있다
class DevChatSendBody(BaseModel):
    thread_id: str | None = Field(default=None, min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=4000)
    connection: str | None = Field(default=None, min_length=1, max_length=120)
    mode: Literal["agent", "subscription"] | None = None


@router.get("/dev-chat")
async def dev_chat_list(request: Request) -> dict:
    """개발 AI 대화 목록. 사람 토큰이 필요하다. 남의 대화는 원문 없이 요약만(`restricted`)."""
    who = human_from_authorization(request.headers.get("authorization"))
    out = await dev_chat.call("dev_chat_list", {"who": who})
    return ok(out.get("threads", []))


@router.get("/dev-chat/{thread_id}")
async def dev_chat_get(thread_id: str, request: Request) -> dict:
    return ok(await chat_read.read("dev", thread_id, request.headers.get("authorization")))


@router.post("/dev-chat")
async def dev_chat_send(body: DevChatSendBody, request: Request) -> dict:
    """말을 저장하고 `status: answering`으로 바로 돌려준다. 답은 GET으로 가져간다."""
    who = human_from_authorization(request.headers.get("authorization"))
    extra = body.model_dump(include={"thread_id", "connection", "mode"}, exclude_none=True)
    out = await dev_chat.call("dev_chat_send", {"who": who, "message": body.message} | extra)
    return ok(out["thread"])


@router.post("/dev-chat/{thread_id}/close")
async def dev_chat_close(thread_id: str, request: Request) -> dict:
    who = human_from_authorization(request.headers.get("authorization"))
    out = await dev_chat.call("dev_chat_close", {"who": who, "thread_id": thread_id})
    return ok(out["thread"])


@router.post("/org-roster/complete")
async def set_org_roster_complete(body: OrgRosterCompleteBody) -> dict:
    """전 직원 등록 완료 표시(사람 토큰 필요). 확정 명부가 전체 직원 수일 때만 표시할 수 있다."""
    _no_org_in_mock()
    out = await hr_client.call(
        "set_org_roster_complete", {"complete": body.complete}, target=f"org-roster:{body.complete}"
    )
    return ok(SetOrgRosterCompleteOutput.model_validate(out))


# ------------------------------------------------------- 근무 상태·휴가 (AI 사무실 표시)
PRESENCE_SWITCH = "DASHBOARD_PRESENCE_ENABLED"
DATE_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$"


def _presence_on() -> None:
    """끄는 스위치. 기본은 꺼짐이고, `1`일 때만 켠다(251은 시범 팀만 켠다)."""
    if (os.getenv(PRESENCE_SWITCH) or "").strip() != "1":
        raise ApiError(404, "PRESENCE_DISABLED", "근무 상태 표시는 아직 켜지지 않았다")
    if is_mock():
        raise ApiError(501, "NOT_IMPLEMENTED", "목 모드에는 근무 상태가 없다")


class LeaveBody(BaseModel):
    """휴가 기간만 받는다. 사유·종류 칸은 없다(보내면 422)."""

    model_config = {"extra": "forbid"}

    member_id: str = Field(min_length=1, max_length=64)
    start_date: str = Field(pattern=DATE_PATTERN)
    end_date: str = Field(pattern=DATE_PATTERN)


@router.get("/presence")
async def presence(area: str | None = None) -> dict:
    """담당별 상태(근무 중·교대 외·휴가 중)와 휴가 기간·입력자.

    읽기도 사람 토큰이 있어야 하므로(`require_human`) 여기 닿은 요청은 모두 상세를 받는다.
    사람별 로그인이 생기면 상세는 인사 지정자로 좁힌다.
    """
    _presence_on()
    payload: dict = {"include_details": True}
    if area:
        payload["area"] = area
    out = await hr_client.call("get_presence", payload)
    return ok(GetPresenceOutput.model_validate(out))


@router.post("/presence/leaves")
async def record_leave(body: LeaveBody, request: Request) -> dict:
    """휴가 기간 기록(사람 토큰 필요). 입력자는 토큰의 이름이다. 같은 기간은 성공으로 돌려준다."""
    _presence_on()
    who = human_from_authorization(request.headers.get("authorization"))
    out = await hr_client.call(
        "record_leave",
        body.model_dump() | {"recorded_by": who},
        target=f"leave:{body.member_id}:{body.start_date}:{body.end_date}",
    )
    return ok(RecordLeaveOutput.model_validate(out))


@router.post("/presence/leaves/{leave_id}/cancel")
async def cancel_leave(request: Request, leave_id: str = Path(min_length=1, max_length=64)) -> dict:
    """휴가 기록 취소(사람 토큰 필요). 지우지 않고 취소한 사람(토큰의 이름)·시각만 남긴다.

    이미 취소된 기록은 성공으로 처음 취소 그대로 돌려주고, 없는 ID는 404다. 수정은 취소 + 새 기록.
    """
    _presence_on()
    who = human_from_authorization(request.headers.get("authorization"))
    out = await hr_client.call(
        "cancel_leave",
        {"leave_id": leave_id, "cancelled_by": who},
        target=f"leave-cancel:{leave_id}",
    )
    return ok(CancelLeaveOutput.model_validate(out))


@router.post("/org-budget/{month}/confirm")
async def confirm_team_budget(
    request: Request,
    body: TeamBudgetConfirmBody,
    month: str = Path(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
) -> dict:
    """그 달 팀 예산 확정(사람 토큰 필요). 재무는 같은 숫자인지 보고 기록만 한다."""
    _no_org_in_mock()
    who = human_from_authorization(request.headers.get("authorization"))
    payload = {"month": month, "signature": body.signature, "confirmed_by": who}
    if body.note and body.note.strip():
        payload["note"] = body.note.strip()
    out = await hr_client.call(
        "confirm_team_budget", payload, target=f"team-budget:{month}:{body.signature}"
    )
    return ok(ConfirmTeamBudgetOutput.model_validate(out))


@router.get("/org-headcount")
async def org_headcount(month: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")) -> dict:
    """그 달 팀별 인원 미리 보기(재무에 나가는 값과 같다). 알 수 없는 달은 `available: false`."""
    _no_org_in_mock()
    try:
        out = await hr_client.call("team_headcount", {"month": month})
    except ApiError as err:
        if err.status_code != 502:
            raise
        message = (
            f"{month}의 팀 인원을 알 수 없다(발령 기록이 시작되기 전이거나 조직도를 읽지 못함)"
        )
        return ok({"available": False, "month": month, "message": message})
    return ok(
        {"available": True, **TeamHeadcountOutput.model_validate(out).model_dump(mode="json")}
    )


@router.get("/duplicate-groups")
async def duplicate_groups(area: str | None = None) -> dict:
    """사람 승인을 기다리는 중복 결정 묶음과 최근 병합된 카드(되돌리기용)."""
    if is_mock():
        return ok({"groups": [], "merged": []})
    out = await or_unavailable(
        archive_client.call("list_duplicate_groups", {"area": area} if area else {}),
        {"groups": [], "merged": []},
    )
    return ok({"groups": out.get("groups", []), "merged": out.get("merged", [])})


@router.post("/duplicate-groups/{group_id}/decision")
async def decide_duplicate_group(group_id: str, body: DuplicateDecisionBody) -> dict:
    """중복 묶음을 병합하거나 그대로 둔다. hr이 `decide_duplicate_group`(A)으로 실행한다."""
    if is_mock():
        raise ApiError(404, "NOT_FOUND", "시연 데이터에는 중복 묶음이 없다")
    payload: dict = {"group_id": group_id, **body.model_dump(exclude_none=True)}
    out = await archive_client.call(
        "decide_duplicate_group",
        payload,
        target=f"dup:{group_id}:{body.decision}:{body.representative_id}",
    )
    result = DecideDuplicateGroupOutput.model_validate(out)
    if result.outcome == "not_found":
        raise ApiError(404, "NOT_FOUND", "그 중복 묶음을 찾을 수 없다")
    return ok(result)


@router.post("/cards/{card_id}/restore-merge")
async def restore_merged_card(card_id: str) -> dict:
    """병합으로 대체됨이 된 카드를 되돌린다. hr이 `restore_merged_card`(A)로 실행한다."""
    if is_mock():
        raise ApiError(404, "NOT_FOUND", "시연 데이터에는 병합된 카드가 없다")
    out = await archive_client.call(
        "restore_merged_card", {"card_id": card_id}, target=f"restore:{card_id}"
    )
    result = RestoreMergedCardOutput.model_validate(out)
    if result.outcome == "not_found":
        raise ApiError(404, "NOT_FOUND", "그 카드를 찾을 수 없다")
    return ok(result)


@router.post("/incidents/{context_id}/resolution")
async def record_incident_resolution(context_id: str, body: ResolutionBody) -> dict:
    """사람이 사건의 해결 내용(결과·원인·조치)을 적는다. hr이 `record_resolution`(A)으로 남긴다.

    소요 시간은 받지 않고 hr이 `opened_at`부터 지금까지로 잰다.
    같은 내용을 다시 보내면 한 번만 남는다.
    """
    if body.resolved_at is not None:
        at = body.resolved_at if body.resolved_at.tzinfo else body.resolved_at.replace(tzinfo=UTC)
        if at > datetime.now(UTC) + timedelta(minutes=1):
            raise ApiError(422, "INVALID_INPUT", "해결 시각이 지금보다 늦을 수 없다")
    payload: dict = {"context_id": context_id, **body.model_dump(mode="json", exclude_none=True)}
    out = await archive_client.call(
        "record_resolution",
        payload,
        context_id=context_id,
        target=f"resolution:{context_id}:{body.outcome}:{body.root_cause}:{body.action}",
    )
    result = RecordResolutionOutput.model_validate(out)
    if result.outcome == "no_card":
        raise ApiError(404, "NOT_FOUND", "이 사건에서 만든 결정 카드가 없어 남길 곳이 없다")
    return ok(result)


# ------------------- 폐기 예정: 온보딩·발령 (hr에서 기능을 뺐다, #374·#377)
# 경로를 지우면 깨지는 변경(`contracts-compat`)이라 응답만 바꿔 두고, 프론트(인사 화면)가 쓰지
# 않게 된 뒤 따로 지운다. hr에는 이 skill이 없으니 부르지 않는다. 쿼리·본문 모양은 그대로 둔다.
RETIRED_MESSAGE = "온보딩·발령 기능은 인사 에이전트에서 빠졌다. 이 경로는 폐기 예정이다"


@router.get("/onboardings")
async def onboardings(member_id: str | None = None, area: str | None = None) -> dict:
    return ok([], total=0)


@router.post("/onboardings/{onboarding_id}/steps/{step_id}")
async def update_onboarding_step(
    onboarding_id: str, step_id: str, body: OnboardingStepBody
) -> dict:
    raise ApiError(410, "ENDPOINT_RETIRED", RETIRED_MESSAGE)


@router.get("/assignment-changes")
async def assignment_changes(
    status: ChangeStatus | None = None, area: str | None = None, member_id: str | None = None
) -> dict:
    return ok([], total=0)


@router.get("/roster")
async def roster(area: str | None = None) -> dict:
    """영역별 담당·교대와 담당 공백. 개인 정보는 없다."""
    if is_mock():
        return ok(mock_hr.BOARD.get_roster(area))
    out = await or_unavailable(hr_client.call("get_roster", _given(area=area)), None)
    return ok(GetRosterOutput.model_validate(out) if out is not None else None)


@router.get("/hr-activity/{context_id}")
async def hr_activity(context_id: str) -> dict:
    """사건에서 hr이 한 일의 시간순 기록."""
    if is_mock():
        items = mock_hr.BOARD.audit_timeline(context_id)
    else:
        out = await or_unavailable(
            archive_client.call("get_audit_timeline", {"context_id": context_id}), {"entries": []}
        )
        items = [AuditEntry.model_validate(e) for e in out["entries"]]
    return ok(items, total=len(items))


@router.get("/agent-evaluation")
async def agent_evaluation(limit: int = Query(30, ge=1, le=200)) -> dict:
    """에이전트 평가: 최근 장애 이벤트에서 부서 AI가 일한 시간을 기준값과 비교한 판정 모음 (읽기).

    점수·등급·순위는 없다. 목 모드는 가짜 판정을 만들지 않고 빈 결과를 돌려준다.
    """
    if is_mock():
        return ok(
            EvaluateAgentsOutput(
                criteria_version=1,
                criteria_updated="",
                normal_max_seconds=30,
                normal_max_attempts=1,
                collected_at=datetime.now(UTC),
            )
        )
    out = await or_unavailable(hr_client.call("evaluate_agents", {"limit": limit}), None)
    return ok(EvaluateAgentsOutput.model_validate(out) if out is not None else None)


@router.get("/agent-diagnosis-notes")
async def agent_diagnosis_notes(agent: str = Query(..., min_length=1, max_length=32)) -> dict:
    """에이전트 화면의 "총괄 AI가 보낸 진단" 칸: 그 에이전트가 받아 둔 진단 결과 (읽기).

    총괄이 같은 단계의 반복 지연을 진단해 보낸 결과다. 철회는 총괄 화면에서만 한다.
    진단 결과를 받는 에이전트가 아니면 404. 목 모드는 가짜를 만들지 않고 빈 목록을 돌려준다.
    """
    if not diagnosis_notes.services_for(agent):
        raise ApiError(404, "UNKNOWN_AGENT", "진단 결과를 받는 에이전트가 아니다")
    if is_mock():
        return ok([], total=0)
    items = await diagnosis_notes.received_notes(agent)
    return ok(items, total=len(items))


@router.post("/plan-checks")
async def plan_checks(body: CheckPlanInput) -> dict:
    """새 계획이 과거에 기각된 안과 겹치는지 판정한다 (읽기, 저장 안 함)."""
    if is_mock():
        return ok(mock_hr.BOARD.check_plan(body.draft))
    out = await archive_client.call("check_plan", {"draft": body.draft.model_dump(mode="json")})
    return ok(CheckPlanOutput.model_validate(out))


# ---------------------------------------- 고객관리 탭 (읽기 전용: support skill이 코드로 센 값)
# 응답 모양은 support 출력을 그대로 둔다 (위험 단계·보상 제안은 코드가 사실에서 낸 값이다).
@router.get("/customers/at-risk")
async def customers_at_risk(
    min_level: Literal["medium", "high"] = "medium", limit: int = Query(20, ge=1, le=50)
) -> dict:
    """이탈·재문의 위험이 기준 단계 이상인 구매자 (점수 높은 순)."""
    if is_mock():
        out = mock_customers.at_risk(min_level, limit)
    else:
        out = await or_unavailable(
            support_client.call("list_at_risk_customers", {"min_level": min_level, "limit": limit}),
            {"items": [], "total": 0},
        )
    return ok(out["items"], total=out["total"])


@router.get("/customers/{buyer_id}/signals")
async def customer_signals(buyer_id: str) -> dict:
    """구매자 한 명의 위험 신호와 이유별 점수."""
    if is_mock():
        return ok(mock_customers.signals(buyer_id))
    return ok(await support_client.call("customer_signals", {"buyer_id": buyer_id}))


@router.get("/conversations/{conversation_id}/compensation-suggestion")
async def compensation_suggestion(conversation_id: int) -> dict:
    """문의의 주문 사실로 보상 쿠폰 후보를 제안한다 (읽기). 요청은 사람이 승인해 따로 보낸다."""
    if is_mock():
        return ok(mock_customers.compensation_suggestion(conversation_id))
    return ok(await support_client.call("suggest_compensation", {"inquiry_id": conversation_id}))


@router.get("/conversations/{conversation_id}/payment-diagnosis")
async def payment_diagnosis(conversation_id: int) -> dict:
    """문의의 주문에서 결제가 어디서 막혔는지 (읽기)."""
    if is_mock():
        return ok(mock_customers.payment_diagnosis(conversation_id))
    return ok(await support_client.call("diagnose_payment", {"inquiry_id": conversation_id}))


@router.get("/inquiry-surge")
async def inquiry_surge() -> dict:
    """최근 창의 분류별 문의 급증 (평소 대비)."""
    if is_mock():
        return ok(mock_customers.inquiry_surge())
    return ok(await support_client.call("detect_inquiry_surge"))


@router.get("/change-proposals")
async def change_proposals() -> dict:
    """문의 급증에서 만든 기획 변경 요청안. 제안만 돌려주고 아무것도 보내지 않는다."""
    if is_mock():
        return ok(mock_customers.change_proposals())
    return ok(await support_client.call("propose_change_requests"))


@router.post("/change-proposals/send", status_code=201)
async def send_change_proposal(body: ChangeProposalSendBody) -> dict:
    """상담원이 고른 제안을 기획에 보낸다. 사람 토큰이 필요하다 (라우터 전체에 걸려 있다).

    같은 제목·근거를 여러 번 눌러도 한 번만 처리되도록 호출 사이에 변하지 않는 키를 쓴다.
    """
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "변경 요청 보내기는 실제 모드에서만 된다")
    digest = hashlib.sha1(
        f"{body.title}\n{body.evidence}\n{sorted(body.evidence_ids)}".encode()
    ).hexdigest()[:12]
    out = await support_client.call(
        "request_change",
        {
            "inquiry_id": body.inquiry_id,
            "title": body.title,
            "evidence": body.evidence,
            "evidence_ids": body.evidence_ids,
        },
        key=f"change-proposal:{body.inquiry_id}:{digest}",
    )
    if "planning_outcome" in out:  # 기획이 요청을 만들지 않았다 (support는 완료로 돌려준다)
        raise ApiError(
            409, "PLANNING_REFUSED", str(out.get("message") or "기획이 요청을 받지 않았다")
        )
    return ok(out)


@router.post("/change-proposals/decline", status_code=201)
async def decline_change_proposal(body: ChangeProposalDeclineBody, request: Request) -> dict:
    """제안을 보내지 않기로 한 이유를 남긴다. 결정한 사람은 사람 토큰에서만 채운다."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "보내지 않기는 실제 모드에서만 된다")
    out = await support_client.call(
        "decline_change_proposal",
        {
            "topic_code": body.topic_code,
            "inquiry_id": body.inquiry_id,
            "reason": body.reason,
            "author": request.state.human,
        },
        {"note": body.note} if body.note else None,
        target=f"inquiry:{body.inquiry_id}:decline:{body.topic_code}",
    )
    return ok(out)


@router.get("/incident-compensation-queue")
async def incident_compensation_queue(
    incident_id: str | None = Query(default=None, pattern=r"^ctx_inc_[A-Za-z0-9]+$"),
    include_closed: bool = False,
) -> dict:
    """장애 보상 대기·승인·보류 목록 (읽기). 사람이 승인하기 전에는 쿠폰이 나가지 않는다."""
    if is_mock():
        return ok({"incidents": [], "notes": []})
    payload: dict = {"include_closed": include_closed}
    if incident_id:
        payload["incident_context_id"] = incident_id
    return ok(await support_client.call("list_incident_queue", payload))


@router.post("/incident-compensation-queue/decide", status_code=201)
async def decide_incident_compensation(
    body: IncidentCompensationDecideBody, request: Request
) -> dict:
    """대기 고객을 고객별로 승인·거절한다. 사람 토큰이 필요하다 (라우터 전체에 걸려 있다).

    승인된 고객만 고객지원이 마케팅 쿠폰 요청으로 넘긴다. 결정한 사람은 사람 토큰에서만 채운다.
    같은 선택을 여러 번 눌러도 한 번만 처리되도록 호출 사이에 변하지 않는 키를 쓴다.
    """
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "보상 승인은 실제 모드에서만 된다")
    if not body.approve_buyer_ids and not body.reject_buyer_ids:
        raise ApiError(422, "NOTHING_TO_DECIDE", "승인하거나 거절할 고객을 골라 주세요")
    digest = hashlib.sha1(
        f"{body.incident_id}|{sorted(body.approve_buyer_ids)}|{sorted(body.reject_buyer_ids)}".encode()
    ).hexdigest()[:12]
    out = await support_client.call(
        "decide_incident_compensation",
        {
            "incident_context_id": body.incident_id,
            "approve_buyer_ids": body.approve_buyer_ids,
            "reject_buyer_ids": body.reject_buyer_ids,
            "author": request.state.human,
        },
        key=f"incident-compensation-decide:{body.incident_id}:{digest}",
    )
    return ok(out)


@router.get("/planning-questions")
async def planning_questions(
    status: str = Query(default="open", pattern=r"^(open|answered)$"),
) -> dict:
    """기획이 되물었는데 기록으로 답하지 못해 사람이 답해야 하는 질문 (읽기)."""
    if is_mock():
        return ok({"items": [], "open_count": 0})
    return ok(await support_client.call("list_planning_questions", {"status": status}))


@router.post("/planning-questions/answer", status_code=201)
async def answer_planning_question(body: PlanningAnswerBody, request: Request) -> dict:
    """사람이 기획 질문에 답한다. 사람 토큰이 필요하다 (라우터 전체에 걸려 있다).

    고객지원이 안전 관문을 거쳐 기획으로 보낸다. 답한 사람은 사람 토큰에서만 채운다.
    같은 질문은 호출 사이에 변하지 않는 키를 써서 여러 번 눌러도 한 번만 처리된다.
    """
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "기획 질문 답하기는 실제 모드에서만 된다")
    out = await support_client.call(
        "send_planning_answer",
        {
            "question_id": body.question_id,
            "answer": body.answer,
            "evidence_ids": body.evidence_ids,
            "author": request.state.human,
        },
        key=f"planning-answer:{body.question_id}",
    )
    return ok(out)


@router.get("/inquiry-pull")
async def inquiry_pull_status() -> dict:
    """판매 서버 문의함을 마지막으로 읽은 결과 (읽기). 연결이 끊겼는지 바로 알 수 있다."""
    if is_mock():
        return ok({"enabled": False, "connected": None, "pending": None, "last_error": None})
    inquiry, claims = await asyncio.gather(
        support_client.call("inquiry_pull_status", {}),
        support_client.call("claim_pull_status", {}),
        return_exceptions=True,
    )
    if isinstance(inquiry, BaseException):
        raise inquiry
    # 클레임·반품 입고는 claims 서버가 읽는다(상태도 따로다). 꺼졌거나 느려도 문의 값은 보여 준다
    if isinstance(claims, BaseException):
        if not isinstance(claims, ApiError):
            raise claims
        # 문의 서버 상태의 claims_*·returns_* 칸은 비어 있어 그대로 두면 "클레임 0건"으로 읽힌다
        kept = {k: v for k, v in inquiry.items() if not k.startswith(("claims_", "returns_"))}
        return ok({**kept, "claims_unavailable": True})
    merged = {
        **inquiry,
        **{k: v for k, v in claims.items() if k.startswith(("claims_", "returns_"))},
    }
    merged["claims_connected"] = claims.get("connected")
    merged["claims_read_only"] = bool(claims.get("read_only"))
    merged["read_only"] = bool(inquiry.get("read_only")) or merged["claims_read_only"]
    for key in ("last_error", "last_attempt_at", "last_ok_at"):
        merged["claims_" + key] = claims.get(key)  # 시각·오류는 서버별로 나눠 싣는다
    errors = [e for e in (inquiry.get("last_error"), claims.get("last_error")) if e]
    merged["last_error"] = errors[0] if errors else None
    states = [c for c in (inquiry.get("connected"), claims.get("connected")) if c is not None]
    merged["connected"] = all(states) if states else None
    return ok(merged)


@router.get("/inquiry-pull/stuck")
async def stuck_intake() -> dict:
    """판매 서버가 실패로 빼 둔 문의·클레임 접수 (읽기). 번호·사유·횟수만 있고 고객 글은 없다."""
    if is_mock():
        return ok({"items": [], "total": 0})
    return ok(await support_client.call("list_stuck_intake", {}))


@router.post("/inquiry-pull/stuck/{kind}/{seq}/retry")
async def retry_stuck_intake(kind: Literal["inquiry", "claim"], seq: int = Path(ge=1)) -> dict:
    """실패로 빼 둔 접수를 다시 읽는 차례로 돌린다. 사람이 확인한 뒤 누른다 (사람 토큰 필요)."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "접수 다시 시도는 실제 모드에서만 된다")
    return ok(
        await support_client.call(
            "retry_stuck_intake", {"kind": kind, "seq": seq}, target=f"{kind}:{seq}"
        )
    )


@router.get("/ideas")
async def customer_ideas(
    status: str | None = Query(default=None, pattern=r"^(new|sent)$"),
    kind: str | None = Query(default=None, pattern=r"^(event|feature|improvement|product|other)$"),
    area: str | None = Query(
        default=None, pattern=r"^(shipping|payment|product|benefit|usability|other)$"
    ),
    min_ideas: int = Query(default=3, ge=1, le=100),
) -> dict:
    """고객이 낸 아이디어 목록과 기획에 넘길 묶음 현황 (읽기). 문의·불만과 따로 쌓인다."""
    if is_mock():
        return ok({"items": [], "total": 0, "new_count": 0, "groups": []})
    payload = {k: v for k, v in (("status", status), ("kind", kind), ("area", area)) if v}
    return ok(await support_client.call("list_ideas", {**payload, "min_ideas": min_ideas}))


@router.get("/ideas/trends")
async def customer_idea_trends(
    period: str = Query(default="week", pattern=r"^(day|week|month|year)$"),
    buckets: int = Query(default=8, ge=1, le=60),
    top: int = Query(default=5, ge=1, le=20),
) -> dict:
    """마케팅이 받은 일일 보고를 주·월·연별로 더한, 많이 겹친 이벤트·혜택 요청 순위 (읽기)."""
    if is_mock():
        return ok({"period": period, "buckets": [], "unknown_reason": "목 모드"})
    return ok(
        await support_client.call(
            "list_idea_trends", {"period": period, "buckets": buckets, "top": top}
        )
    )


@router.post("/ideas/digest", status_code=201)
async def send_idea_digest(body: IdeaDigestBody, request: Request) -> dict:
    """쌓인 아이디어를 묶음별로 기획에 넘긴다. 사람 토큰이 필요하다 (라우터 전체에 걸려 있다).

    고객지원이 안전 관문을 거쳐 기획 `create_ticket`으로 보낸다. 넘긴 사람은 사람 토큰에서만 채운다.
    """
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "아이디어 넘기기는 실제 모드에서만 된다")
    payload = {k: v for k, v in (("kind", body.kind), ("area", body.area)) if v}
    return ok(
        await support_client.call(
            "send_idea_digest",
            {**payload, "min_ideas": body.min_ideas, "author": request.state.human},
            target=f"{body.kind}:{body.area}:{body.min_ideas}",
        )
    )


@router.get("/incident-compensation")
async def incident_compensation(
    incident_id: str | None = Query(default=None, pattern=r"^ctx_inc_[A-Za-z0-9]+$"),
) -> dict:
    """사건별로 보상 쿠폰을 받은 고객 (읽기). 없는 사건은 빈 목록이다."""
    if is_mock():
        return ok(mock_customers.incident_compensation(incident_id))
    payload = {"incident_context_id": incident_id} if incident_id else {}
    return ok(await support_client.call("list_incident_compensation", payload))


@router.get("/change-requests")
async def change_requests(
    inquiry_id: int | None = None,
    status: Literal["requested", "completed", "declined"] | None = None,
) -> dict:
    """문의에서 기획으로 보낸 변경 요청과 처리 상태."""
    if is_mock():
        out = mock_customers.change_requests(inquiry_id, status)
    else:
        payload = {k: v for k, v in {"inquiry_id": inquiry_id, "status": status}.items() if v}
        out = await or_unavailable(
            support_client.call("list_change_requests", payload), {"items": []}
        )
    return ok(out["items"], total=len(out["items"]))


@router.get("/communications")
def communications(
    dept: str | None = None,
    context_id: str | None = None,
    include_events: bool = False,
    from_agent: str | None = None,
    to_agent: str | None = None,
    message_type: communication_log.MessageType | None = None,
) -> dict:
    """부서별 소통 탭. 공통 로그의 A2A 요청·응답을 한 줄씩 보여 준다 (코드가 만든 필드만).

    `include_events=true`면 발행된 이벤트 줄(`kind="event"`, 종류만)도 함께 보여 준다.
    `from_agent`·`to_agent`·`message_type`(`request`|`reply`)은 읽기 전용 거르개다.
    재무 화면 "총괄이 재무에 맡긴 일"이
    `from_agent=orchestrator&to_agent=finance&message_type=request`로 쓴다.
    """
    lines, truncated = communication_log.list_communications(
        dept,
        context_id,
        include_events=include_events,
        from_agent=from_agent,
        to_agent=to_agent,
        message_type=message_type,
    )
    body = ok(lines, total=len(lines))
    body["meta"]["truncated"] = truncated
    return body


# ------------------------------------ AI 대화방: 총괄 사건·안전 관문 기록 (읽기 전용 중계)
@router.get("/incidents")
async def incidents(authorization: str | None = Header(None)) -> dict:
    """총괄이 다루는 사건(단계·이벤트·사람 결정 대기). 사람 결정은 안전 관문 보류 큐에서 한다.

    로그인 세션 토큰은 총괄에 그대로 넘겨 그 회사 사건만 받는다(누비투어 연결 11/24)."""
    items = relay.mock_incidents() if is_mock() else await relay.incidents(authorization)
    return ok(items, total=len(items))


@router.get("/incidents/{context_id}")
async def incident(context_id: str, authorization: str | None = Header(None)) -> dict:
    if is_mock():
        found = next((i for i in relay.mock_incidents() if i["context_id"] == context_id), None)
        if found is None:
            raise ApiError(404, "NOT_FOUND", f"사건 {context_id}를 찾을 수 없다")
        return ok(found)
    return ok(await relay.incident(context_id, authorization))


@router.get("/executions")
async def executions(
    context_id: str | None = None, authorization: str | None = Header(None)
) -> dict:
    """안전 관문 실행 기록. 요청 원문(`params`)은 빼고 판정과 금액만 보여 준다.
    로그인 세션 토큰을 넘겨 그 회사 기록만 받는다(11/25 회사 분리)."""
    if is_mock():
        items = [
            e
            for e in relay.mock_executions()
            if context_id is None or e["request"]["context_id"] == context_id
        ]
    else:
        items = await relay.executions(context_id, authorization)
    return ok(items, total=len(items))


# ------------------------------------ 도구 연결 › 배포: 서비스별 최근 배포 (읽기 전용 중계)
@router.get("/deployments/latest")
async def latest_deployments() -> dict:
    """인프라가 받아 둔 서비스별 최근 배포(버전·시각·출처). 목 모드는 출처가 없어 빈 목록."""
    items = [] if is_mock() else await relay.latest_deployments()
    return ok(items, total=len(items))


# ---------------------------------------- 고객지원 AI와 직접 대화 (support chat_* skill)
# 응답 모양은 개발 AI `/dev-chat`과 같다 (id·title·status·messages[]·who·created_at·updated_at +
# summary·task_ids·redacted). 보내기는 말을 저장하고 곧바로 돌려준다(status answering). 화면은
# answering이면 GET으로 다시 읽는다. 읽기(GET)도 열람 권한을 가르려면 사람 토큰을 붙여야 한다.
def _chat_viewer(request: Request) -> dict[str, str | None]:
    viewer, role = support_chat.viewer_of(request.headers.get("authorization"))
    return {"viewer": viewer, "role": role}


@router.get("/support-chat")
async def support_chat_list(request: Request) -> dict:
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "직접 대화는 실제 모드에서만 된다")
    out = await support_client.call("support_chat_list", _chat_viewer(request))
    return ok(out["items"], total=out["total"])


@router.get("/support-chat/{thread_id}")
async def support_chat_get(thread_id: str, request: Request) -> dict:
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "직접 대화는 실제 모드에서만 된다")
    return ok(await chat_read.read("support", thread_id, request.headers.get("authorization")))


@router.post("/support-chat")
async def support_chat_send(body: SupportChatSendBody, request: Request) -> dict:
    """말을 보낸다. 말한 사람은 사람 토큰에서만 채우고, 대화가 읽을 집계는 숫자만 넘긴다."""
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "직접 대화는 실제 모드에서만 된다")
    out = await support_client.call(
        "support_chat_send",
        {
            "thread_id": body.thread_id,
            "who": request.state.human,
            "context": await support_chat.snapshot(),
        },
        {"message": body.message},  # 사람의 말은 untrusted로만 넘긴다
        key=f"support-chat:{uuid.uuid4().hex}",  # 보낼 때마다 한 번씩 처리한다
    )
    return ok(out)


@router.post("/support-chat/{thread_id}/close")
async def support_chat_close(thread_id: str, request: Request) -> dict:
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "직접 대화는 실제 모드에서만 된다")
    # 닫는 사람은 사람 토큰(쓰기라 반드시 있다)에서만 채운다
    role = _chat_viewer(request)["role"]
    out = await support_client.call(
        "support_chat_close",
        {"thread_id": thread_id, "viewer": request.state.human, "role": role},
        target=f"chat:{thread_id}",
    )
    return ok(out)


@router.get("/privacy/purge-preview")
async def purge_preview(
    mode: Literal["customer_request", "expired"], inquiry_id: int | None = None
) -> dict:
    """개인정보 삭제 미리보기(읽기): 무엇이 지워지고 무엇이 보존 의무로 남는지.

    `mode=customer_request`는 삭제를 요청한 문의 번호(`inquiry_id`)가 필요하다.
    `mode=expired`는 받은 지 3년이 지나 지울 문의를 보여 준다. 아무것도 바꾸지 않는다.
    """
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "개인정보 삭제는 실제 모드에서만 된다")
    payload: dict = {"mode": mode}
    if inquiry_id is not None:
        payload["inquiry_id"] = inquiry_id
    return ok(await support_client.call("preview_data_purge", payload))


@router.post("/conversations/{conversation_id}/customer-data-purge")
async def customer_data_purge(conversation_id: int) -> dict:
    """고객 요청에 따른 개인정보 삭제. 삭제를 요청한 문의(`conversation_id`)의 구매자 것을 지운다.

    안전 관문이 늘 사람에게 보류한다. 처음 누르면 409 NOT_EXECUTED(승인 대기)가 돌아오고, 사람이
    보류 큐에서 승인한 뒤 같은 버튼을 다시 누르면 집행한다(키가 같아 한 번만 처리된다). 처리 중인
    문의와 클레임이 이어진 문의는 지우지 않고 남긴 날(`retained_until`)을 응답에 담는다.
    """
    if is_mock():
        raise ApiError(501, "NOT_SUPPORTED_IN_MOCK", "개인정보 삭제는 실제 모드에서만 된다")
    out = await support_client.call(
        "purge_customer_data",
        {"inquiry_id": conversation_id},
        key=f"customer-deletion:{conversation_id}",  # 승인 전후 호출이 같은 건이다
    )
    return ok(out)


def _given(**filters: str | None) -> dict[str, str]:
    """값이 있는 필터만 hr 입력으로 보낸다."""
    return {k: v for k, v in filters.items() if v is not None}


# ---------------------------------------------------------------- 1:1 대화 지우기
# POST /api/dashboard/<부서>-chat/{thread_id}/remove → 그 부서의 `<부서>_chat_remove` (본인 대화만).
# POST 전용 새 경로다. 기존 GET·close 경로에는 메서드를 더하지 않는다
# (251 nginx는 경로마다 POST를 연다). 인사 대화는 인사 서비스의 HTTP
# (/api/hr/chat/{id}/remove)를 화면이 바로 부른다.
CHAT_REMOVE_AGENTS = (
    "data", "dev", "finance", "infra", "marketing", "orchestrator", "planning", "support",
)  # fmt: skip


def _chat_remove_route(agent: str) -> None:
    async def remove_chat(thread_id: str, request: Request) -> dict:
        return ok(await chat_remove.remove(agent, thread_id, request))

    router.add_api_route(
        f"/{agent}-chat/{{thread_id}}/remove",
        remove_chat,
        methods=["POST"],
        name=f"{agent}_chat_remove",
        summary=f"{agent} AI 1:1 대화 지우기 (본인 대화만)",
    )


for _agent in CHAT_REMOVE_AGENTS:
    _chat_remove_route(_agent)


router.include_router(mock_only)
