"""가짜 부서 하네스 (목 모드·테스트 공용).

실제 부서 에이전트 없이 총괄을 끝까지 돌리기 위한 가짜 부서 9곳이다. 모든 값은 지어낸
목 데이터이며 화면에도 목으로 표시된다. 각 (부서, skill)마다 동작을 스크립트로 지정할 수 있다:
`ok` `fail` `timeout`(마감 초과) `forbidden`(소관 아님) `hold`(C 등급 보류) `dept_input`,
그리고 갈림길용 `undetermined`(원인 미확정)·`not_recovered`(복구 확인 실패),
긴 작업(비동기)용 `async`(접수만 하고 `task_event`로 만든 진행 알림·완료를 테스트가 보낸다)와
`async_long`(예상 소요 시간 1시간을 함께 알린다). 테스트 전용 가짜 장기 부서다.
스크립트는 호출 순서대로 하나씩 소비되고, 비면 `ok`다.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict, deque
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from ax_contracts.schemas import (
    ACCEPTED_ASYNC,
    AgentRequest,
    AgentResult,
    ErrorCode,
    EventEnvelope,
    EventType,
    InputReason,
    TaskStatus,
)

# 부서 → [(skill, 기본 등급, verifier)]. 인프라 카드는 실제로 비어 있어 가짜로 채운다.
CARDS: dict[str, list[tuple[str, str, str | None]]] = {
    "infra": [
        ("diagnose_incident", "read", None),
        ("rollback_deployment", "B", "dev"),
        ("verify_recovery", "read", None),
        ("release_fault", "A", None),
    ],
    "data": [
        ("anomaly_detection", "read", None),
        ("impact_analysis", "read", None),
        ("kpi_summary", "read", None),
        ("root_cause_hypotheses", "read", None),
    ],
    "planning": [("create_ticket", "A", None)],
    "dev": [
        ("find_related_prs", "read", None),
        ("link_incident", "A", None),
        ("verify_rollback_target", "read", None),
    ],
    "marketing": [
        ("draft_notice", "read", None),
        ("publish_notice", "A", None),
        ("end_incident_notice", "A", None),
        ("draft_outage_sns_post", "read", None),
    ],
    "support": [
        ("send_reply", "A", None),
        ("request_incident_compensation", "A", None),
        ("propose_incident_compensation", "A", None),
    ],
    "finance": [
        ("loss_aggregation", "read", None),
        ("record_support_cost", "read", None),
        ("record_incident_finance", "read", None),
    ],
    # 의뢰 "팀별 인원 조회"만 부른다
    "hr": [("team_headcount", "read", None)],
    "archive": [
        ("record_case", "A", None),
        ("get_audit_timeline", "read", None),
        ("find_similar_cases", "read", None),
        ("record_resolution", "A", None),
        ("record_event_times", "A", None),
    ],
}
OWNERS = {
    "infra": "예진",
    "data": "재현",
    "planning": "예진",
    "dev": "예진",
    "marketing": "재헌",
    "support": "병환",
    "finance": "태윤",
    "hr": "준하",
    "archive": "준하",
}


def fake_card(
    dept: str, *, empty: bool = False, extra: list[tuple[str, str, str | None]] | None = None
) -> dict[str, Any]:
    skills = [] if empty else [*CARDS[dept], *(extra or [])]
    return {
        "name": dept,
        "owner": OWNERS[dept],
        "description": f"{dept} (목 카드)",
        "url": f"http://{dept}:0/a2a",
        "skills": [
            {
                "id": skill,
                "description": f"{skill} (목)",
                "input_schema": "mock",
                "output_schema": "mock",
                "grade": grade,
                "allowed_requesters": ["orchestrator"],
                "verifier": verifier,
                "priority": "required",
            }
            for skill, grade, verifier in skills
        ],
    }


def _ok(**output: Any) -> dict[str, Any]:
    return output


IDS = [f"buy_{i:04d}" for i in range(1, 88)]
DEFAULT_OUTPUTS: dict[str, Callable[[AgentRequest], dict[str, Any]]] = {
    "diagnose_incident": lambda r: _ok(
        status="suspected",
        suspects=[
            {
                "service": "payment-api",
                "version": "v2.4.1",
                "previous_version": "v2.4.0",
                "confidence": "mid",
            }
        ],
        impact_scope=["payment"],
    ),
    "impact_analysis": lambda r: _ok(
        failed_order_count=128,
        affected_customer_count=len(IDS),
        affected_customer_ids=IDS,
        damage_amount=5_430_000,
    ),
    "rollback_deployment": lambda r: _ok(rolled_back_to=r.input.get("to_version")),
    "find_related_prs": lambda r: _ok(candidates=[{"pr_number": 412}, {"pr_number": 418}]),
    "link_incident": lambda r: _ok(linked_paras=["PR #412", "PR #418"]),
    # 실제 데이터 `RootCauseOutput` 모양. 확신도 high 후보가 있어 원인 확인 요청은 건너뛴다
    "root_cause_hypotheses": lambda r: _ok(
        hypotheses=[
            {
                "explanation": "PR #412 배포가 원인일 수 있음",
                "fact_ids": ["f2"],
                "confidence": "high",
            }
        ],
        needs_confirmation=False,
        facts=[
            {"fact_id": "f1", "kind": "anomaly", "source": "input", "summary": "결제 실패율 이상"},
            {
                "fact_id": "f2",
                "kind": "deploy",
                "source": "dev.find_related_prs",
                "ref": "pr:412",
                "summary": "PR #412 병합·배포",
            },
        ],
        summary="원인 후보 1개 (근거 사실 1개)",
    ),
    "create_ticket": lambda r: _ok(
        request_id="REQ-90", context_id="ctx_req_0090", outcome="created"
    ),
    "draft_notice": lambda r: _ok(draft_id=f"drf_{r.input.get('kind', 'x')}"),
    "publish_notice": lambda r: _ok(
        notice_id=f"ntc_{r.input.get('draft_id', 'none')}",
        channel_code="banner",
        status="published",
    ),
    # 실제 마케팅 `SnsPostDraft` 모양의 일부(초안만 만들고 게시하지 않는다)
    "draft_outage_sns_post": lambda r: _ok(
        post_draft_id=f"spd_{r.input.get('trigger', 'x')}",
        source_kind="outage",
        outage_trigger=r.input.get("trigger"),
        auto_publish=False,
    ),
    "end_incident_notice": lambda r: _ok(ended_notice_ids=["ntc_incident_opened"], status="ended"),
    # 실제 재무 `LossReport` 모양(받지 못한 값은 None = 확인할 수 없음)
    "loss_aggregation": lambda r: _ok(
        failed_orders=128,
        affected_customers=87,
        lost_amount=5_430_000,
        compensation_coupon_count=87,
        compensation_total=435_000,
        total_loss=5_865_000,
        summary="목 데이터",
    ),
    "verify_recovery": lambda r: _ok(recovered=True, infra_metrics_ok=True),
    "release_fault": lambda r: _ok(
        fault_released=True,
        post_check_ok=True,
        past_case_id=r.input.get("past_case_id"),
        path="auto",
    ),
    "team_headcount": lambda r: _ok(
        month=r.input.get("month"),
        rows=[{"team": "목 팀", "headcount": 3}],
        basis="목 데이터",
        example=True,
        collected_at="2026-10-29T06:00:00Z",
    ),
    "record_case": lambda r: _ok(card_id="card_mock01"),
    "find_similar_cases": lambda r: _ok(
        cases=[], max_similarity=0.0, method="dense", collected_at="2026-10-29T06:00:00Z"
    ),
    "record_resolution": lambda r: _ok(outcome="recorded", card_id="card_mock01"),
    "record_event_times": lambda r: _ok(outcome="recorded", card_id="card_mock01"),
    # 실제 인사 `GetAuditTimelineOutput` 모양(`record_case`가 남긴 감사 기록)
    "get_audit_timeline": lambda r: _ok(
        context_id=r.input.get("context_id"),
        entries=[
            {
                "seq": 1,
                "at": "2026-10-29T06:00:00Z",
                "kind": "record_case.candidate",
                "payload": {"card_id": "card_mock01"},
            }
        ],
        collected_at="2026-10-29T06:00:01Z",
    ),
    # 실제 고객지원 `IncidentCompensationOutput` 모양(고객마다 한 건씩 마케팅에 요청한 결과)
    "request_incident_compensation": lambda r: _ok(
        reason_code=r.input.get("reason_code", "payment_failure"),
        unit_value=2000,
        count=r.input.get("count", 1),
        requested=len(r.input.get("buyer_ids", [])),
        results=[
            {"buyer_id": b, "status": "requested", "total_value": 2000}
            for b in r.input.get("buyer_ids", [])
        ],
        stopped_early=False,
        notes=[],
    ),
    # 실제 고객지원 `ProposeIncidentCompensationOutput` 모양(쿠폰 없이 대기에만 쌓는다)
    "propose_incident_compensation": lambda r: _ok(
        reason_code=r.input.get("reason_code", "payment_failure"),
        unit_value=2000,
        count=r.input.get("count", 1),
        queued=len(r.input.get("buyer_ids", [])),
        results=[
            {"buyer_id": b, "status": "queued", "queue_status": "pending"}
            for b in r.input.get("buyer_ids", [])
        ],
        limit_reached=False,
        notes=[],
    ),
    # 실제 재무 `SupportCostOutput` 모양(경비를 쓰지 않은 문의도 처리 결과를 기록한다)
    "record_support_cost": lambda r: _ok(
        record_id=f"sc_{r.input.get('inquiry_id')}",
        inquiry_id=r.input.get("inquiry_id"),
        order_id=r.input.get("order_id"),
        status="recorded",
        resolution=r.input.get("resolution"),
        claim_decision=r.input.get("claim_decision"),
        refund_amount=r.input.get("refund_amount") or 0,
        coupon_issued=r.input.get("coupon_id") is not None,
        expense_used=bool(r.input.get("refund_amount") or r.input.get("coupon_id")),
        shipping_fee=3000,
        note=f"문의 #{r.input.get('inquiry_id')} 처리 결과 기록",
        unavailable=[],
    ),
    # 실제 데이터 `KpiSummaryOutput` 모양
    "kpi_summary": lambda r: _ok(
        incidents=[
            {
                "context_id": c,
                "detected_at": "2026-10-16T01:00:00Z",
                "mttr_seconds": 480,
                "used_memory": False,
            }
            for c in r.input.get("context_ids", [])
        ],
        auto_handled_rate=1.0,
        grade_counts={},
        blocked_counts={},
        escalation_count=0,
    ),
}

# 계획대로 안 될 때(갈림길)를 보이려고 (skill, 동작 이름)마다 다른 결과를 낸다
ALT_OUTPUTS: dict[tuple[str, str], Callable[[AgentRequest], dict[str, Any]]] = {
    ("get_audit_timeline", "no_record"): lambda r: _ok(
        context_id=r.input.get("context_id"), entries=[], collected_at="2026-10-29T06:00:01Z"
    ),
    ("diagnose_incident", "undetermined"): lambda r: _ok(
        status="undetermined", suspects=[], impact_scope=["payment"]
    ),
    # 같은 유형 과거 장애가 장애 상태 해제로 풀렸다(유사도 0.97, low는 0.90)
    # low는 예전 기준 0.85는 넘고 지금 기준 0.95는 못 넘는다
    ("find_similar_cases", "past_release"): lambda r: _past_release(0.97),
    ("find_similar_cases", "past_release_low"): lambda r: _past_release(0.90),
    # 같은 유형 과거 장애가 잘못된 배포를 되돌려 풀렸다(유사도 0.97)
    ("find_similar_cases", "past_rollback"): lambda r: _past_release(0.97, "rollback_deployment"),
    # 감시는 이상인데 장애 스위치는 꺼져 있다(예: 결제사 지연): 인프라가 해제하지 않는다
    ("release_fault", "switch_off"): lambda r: _ok(
        message="결제 서버는 이상이지만 장애 스위치가 꺼져 있어 해제할 것이 없다(다른 원인)",
        fault_state={"active": False, "failing": False, "degraded": True},
    ),
    ("verify_recovery", "not_recovered"): lambda r: _ok(
        recovered=False, infra_metrics_ok=False, business_metrics_ok=None
    ),
}


_PAST_ACTIONS = {
    "release_fault": ("card_past_release", "사람(사이트 운영자)이 결제 장애 상태를 해제해 정상화"),
    "rollback_deployment": ("card_past_rollback", "사이트 서버 이전 버전으로 되돌림 (v2 → v1)"),
}


def _past_release(similarity: float, action_code: str = "release_fault") -> dict[str, Any]:
    card_id, action = _PAST_ACTIONS[action_code]
    return _ok(
        cases=[
            {
                "card_id": card_id,
                "title": "[이슈] payment 장애",
                "similarity": similarity,
                "same_type": True,
                "resolution": {
                    "outcome": "resolved",
                    "root_cause": None,
                    "action": action,
                    "minutes_to_resolve": 3,
                    "action_code": action_code,
                },
            }
        ],
        max_similarity=similarity,
        method="dense",
        collected_at="2026-10-29T06:00:00Z",
    )


class FakeDepartments:
    """`call_agent`와 같은 모양의 호출기. 총괄 `Engine(caller=...)`에 그대로 넣는다."""

    def __init__(self, *, latency: float = 0.0) -> None:
        self.latency = latency
        self.calls: list[tuple[str, AgentRequest]] = []
        self.down: set[str] = set()
        self.empty_cards: set[str] = set()
        self._scripts: dict[tuple[str, str], deque[str]] = defaultdict(deque)
        self._seen_keys: dict[str, AgentResult] = {}
        # 접수만 하고 끝낸 긴 작업: (부서, 요청, 작업 번호)
        self.async_tasks: list[tuple[str, AgentRequest, str]] = []
        self._event_count = 0

    def script(self, dept: str, skill: str, *behaviors: str) -> None:
        self._scripts[(dept, skill)].extend(behaviors)

    async def fetch_card(self, dept: str) -> dict[str, Any] | None:
        if dept in self.down:
            return None
        return fake_card(dept, empty=dept in self.empty_cards)

    async def __call__(self, dept: str, req: AgentRequest) -> AgentResult:
        self.calls.append((dept, req))
        if self.latency:
            await asyncio.sleep(self.latency)
        key = req.meta.idempotency_key
        script = self._scripts[(dept, req.skill)]
        behavior = script.popleft() if script else "ok"
        if behavior == "ok" and key and req.skill == "publish_notice":
            cached = self._seen_keys.get(f"{dept}:{key}")
            if cached is not None:  # 멱등: 같은 키는 같은 결과
                return cached
        result = self._respond(dept, req, behavior)
        if behavior == "ok" and key and req.skill == "publish_notice":
            self._seen_keys[f"{dept}:{key}"] = result
        return result

    def _respond(self, dept: str, req: AgentRequest, behavior: str) -> AgentResult:
        meta = req.meta
        if behavior == "fail":
            return AgentResult(meta=meta, status=TaskStatus.FAILED, outcome="upstream_error")
        if behavior == "redeploy_failed":  # 다시 부르면 안 되는 실패: 사람이 할 처리 순서를 남긴다
            return AgentResult(
                meta=meta,
                status=TaskStatus.FAILED,
                outcome="redeploy_failed",
                output={
                    "message": "다시 배포 실패: forbidden",
                    "handoff_steps": ["배포 도구에서 v1을 다시 배포하세요"],
                    "retryable": False,
                },
            )
        if behavior == "timeout":
            return AgentResult(meta=meta, status=TaskStatus.CANCELED, outcome=ErrorCode.TIMEOUT)
        # 꺼진 서비스: 사람 할 일함으로 넘기지 않는 skill은 이렇게 거절된다
        if behavior == "disabled":
            return AgentResult(
                meta=meta,
                status=TaskStatus.REJECTED,
                outcome=ErrorCode.SERVICE_DISABLED,
                output={"to_service": dept},
            )
        if behavior in ("async", "async_long"):  # 긴 작업: 접수만 알린다
            task_id = f"tsk_{dept}_{len(self.async_tasks) + 1}"
            self.async_tasks.append((dept, req, task_id))
            output: dict[str, Any] = {"task_id": task_id}
            if behavior == "async_long":
                output["expected_seconds"] = 3600.0
            return AgentResult(
                meta=meta, status=TaskStatus.WORKING, outcome=ACCEPTED_ASYNC, output=output
            )
        if behavior == "forbidden":
            return AgentResult(
                meta=meta, status=TaskStatus.REJECTED, outcome=ErrorCode.FORBIDDEN_SKILL
            )
        if behavior == "hold" and req.input.get("review_decision") != "approved":
            return AgentResult(
                meta=meta,
                status=TaskStatus.INPUT_REQUIRED,
                reason_code=InputReason.HUMAN_INPUT,
                outcome="held",
                # 실제 부서처럼 안전 관문 보류 건 번호를 함께 돌려준다
                output={"hold_reason": "over_threshold", "review_id": f"rev_{req.skill}"},
            )
        if behavior == "dept_input" and "answers" not in req.input:
            return AgentResult(
                meta=meta,
                status=TaskStatus.INPUT_REQUIRED,
                reason_code=InputReason.DEPT_INPUT,
                output={
                    "question": {"skill": "impact_analysis", "input": {}},
                },
            )
        build = ALT_OUTPUTS.get((req.skill, behavior)) or DEFAULT_OUTPUTS.get(
            req.skill, lambda r: {}
        )
        return AgentResult(meta=meta, status=TaskStatus.COMPLETED, output=build(req))

    def task_event(
        self,
        kind: str,
        task_id: str,
        *,
        percent: int | None = None,
        status: str = "done",
        output: dict[str, Any] | None = None,
        note: str | None = None,
        source: str | None = None,
        skill: str | None = None,
    ) -> EventEnvelope:
        """접수한 긴 작업의 진행 알림(`progress`)이나 완료(`completed`) 이벤트를 만든다.

        `source`·`skill`을 주지 않으면 일을 접수한 부서와 skill을 쓴다(위조 시험은 따로 준다).
        """
        dept, req, _ = next(item for item in self.async_tasks if item[2] == task_id)
        data: dict[str, Any] = {"task_id": task_id, "skill": skill or req.skill}
        if kind == "progress":
            data.update(percent=percent, note=note)
            event_type = EventType.TASK_PROGRESS
        else:
            data.update(status=status, output=output or {}, note=note)
            event_type = EventType.TASK_COMPLETED
        self._event_count += 1
        key = f"{event_type.value}:{task_id}:{self._event_count}"
        return EventEnvelope(
            event_id=f"evt_{key}",
            type=event_type,
            occurred_at=datetime.now(UTC),
            context_id=req.meta.context_id,
            source=source or dept,
            idempotency_key=key,
            data=data,
        )
