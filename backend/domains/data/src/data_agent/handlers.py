"""data 에이전트 skill 핸들러.

- impact_analysis, anomaly_detection은 읽기 전용(grade read)이라 `execute()`를 거치지 않는다.
- kpi_summary는 공통 로그 저장소를 읽기만 한다(grade read).
- activity_report는 공통 로그를 읽고, 회사 숫자는 재무 closing_report(A2A)와 shop-api 지표로 받는다
  (grade read). 다른 부서 DB는 직접 열지 않는다.
- root_cause_hypotheses는 다른 부서에 조회만 하고(A2A) 원인 후보를 고른다(grade read).
- fraud_score는 shop-api 판매자 정보·가격을 읽어 규칙 점수를 낸다(grade read). 승인·보류는 정하지
  않는다. 확인할 수 없는 규칙은 점수에서 빼고 `unknown_rules`로 알린다. 없는 판매자는 `not_found`다.
- trend_scan은 네이버 검색어 트렌드를 읽어 키워드 그룹별 급상승을 판정한다(grade read). 그룹마다
  따로 부르고, 모든 그룹에서 못 읽으면 숫자 없이 `failed`·`unavailable`이다.
- trend_candidates는 YouTube 인기 영상 스냅샷 태그에서 후보 키워드를 코드 규칙으로 뽑고, 후보마다
  trend_scan과 같은 함수로 네이버 급상승을 붙인다(grade read). 스냅샷이 없거나 오래되면
  `completed`에 status unknown + 이유, 네이버를 못 읽은 후보는 그 후보만 unknown이다.
- content_recommend는 trend_scan·trend_candidates 판정에서 급상승한 것만 코드 점수로 순위를 매기고
  소재마다 영상 아이디어 문장을 LLM으로 쓴다(grade read, 숫자 검증). 급상승이 없으면
  빈 목록 + 이유다.
- trend_history는 키워드 그룹별 네이버 월 단위 값과 작년 같은 달 대비 배수만 준다
  (grade read, 판정 안 함).
  그룹마다 따로 부르고, 모든 그룹에서 못 읽으면 숫자 없이 `failed`·`unavailable`이다.
- youtube_velocity는 YouTube 스냅샷 최근 두 시각 사이 영상별 시간당 조회 증가(지금 속도)와 가속을
  보여 준다(grade read, 판정 안 함). 스냅샷이 2개 미만이면 `completed`에 unknown + 이유다.
- answer_planning_question은 data가 보낸 요청의 기록으로만 기획 질문에 답한다(grade read,
  `planning_questions.py`). 기록에 없으면 `unknown`이다.
- campaign_effect는 캠페인 기간 주문 증분·쿠폰 누적 사용률을 코드로 계산한다(grade read).
  주문 지표를 읽지 못하면 숫자 없이 `failed`·`unavailable`이다.
- 외부 입력(`request.untrusted`)은 읽지 않는다.
- shop-api에서 데이터를 받지 못하면(`ShopUnavailable`) 숫자를 0으로 내지 않고 `failed`·`unavailable`
  과 "확인할 수 없음" 근거로 답한다.
"""

from __future__ import annotations

import asyncio
import inspect
import os
import uuid
from collections.abc import Awaitable, Callable, Mapping
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel, ValidationError

from ax_agent_template.client import call_agent
from ax_agent_template.llm import LLMClient, LLMResponseError
from ax_contracts.schemas import (
    TENANT_ID_DEFAULT,
    AgentRequest,
    AgentResult,
    Evidence,
    TaskStatus,
)
from ax_contracts.schemas.chat import ChatRemoveOutput
from ax_contracts.schemas.common import TENANT_ID_CATBOOKS
from ax_contracts.schemas.data import (
    AccuracyReportInput,
    ActivityReportInput,
    AnomalyDetectionInput,
    BasketPairsInput,
    BriefRegenBlocked,
    CampaignEffectInput,
    CampaignResultOutput,
    ChannelValueInput,
    ContentRecommendRequest,
    DataChatListInput,
    DataChatListOutput,
    DataChatRef,
    DataChatSendInput,
    DataChatThreadOutput,
    EventProposalInput,
    EventProposalSendInput,
    FraudScoreInput,
    ImpactAnalysisInput,
    KpiSummaryInput,
    MarketCoverageInput,
    PromoConceptsRequest,
    RetentionInput,
    RootCauseInput,
    SalesAnalysisInput,
    SegmentFavoritesInput,
    SegmentOptionsInput,
    SegmentProfileInput,
    SegmentQuestionInput,
    ShortsStatsRequest,
    TrendAgeOutput,
    TrendAgeRequest,
    TrendCandidatesRequest,
    TrendHistoryRequest,
    TrendInsightBriefOutput,
    TrendInsightBriefRequest,
    TrendPopularRequest,
    TrendScanRequest,
    YouTubeVelocityRequest,
)
from ax_contracts.schemas.idea import IdeaReportInput
from ax_contracts.schemas.planning import AnswerPlanningQuestionInput
from data_agent import catalog as metric_catalog
from data_agent import (
    company_scope,
    data_chat,
    idea_reports,
    llm_budget,
    llm_failure,
    llm_halt,
    llm_inflight,
    llm_settings,
    sales_reads,
)
from data_agent.clients import customer_reaction
from data_agent.clients.fact_sources import notices_at
from data_agent.clients.log_client import get_log_source
from data_agent.clients.shop_client import (
    HttpSellerClient,
    SellerClient,
    ShopUnavailable,
    get_connector,
    shop_api,
)
from data_agent.connectors import ConnectorUnavailable
from data_agent.connectors.naver_datalab import NaverDatalabConnector
from data_agent.connectors.youtube import YouTubeConnector
from data_agent.data_chat_store import ChatStorageError, DataChatStore
from data_agent.event_proposal_store import DB_ENV as EVENT_DB_ENV
from data_agent.event_proposal_store import DEFAULT_DB as EVENT_DEFAULT_DB
from data_agent.event_proposal_store import EventProposalStore
from data_agent.explain import EXPLAIN_DB_ENV, ExplainCache
from data_agent.planning_questions import answer_question
from data_agent.report_store import ReportStore, get_report_store
from data_agent.response_cache import DB_ENV as RESPONSES_DB_ENV
from data_agent.response_cache import ResponseCache
from data_agent.sales_cache import mark, stamp
from data_agent.sales_store import DB_ENV as SALES_DB_ENV
from data_agent.sales_store import DEFAULT_DB as SALES_DEFAULT_DB
from data_agent.sales_store import SalesStore
from data_agent.skills import (
    channel_value,
    event_proposal,
    retention,
    segment_analysis,
    segment_question,
    topic_category,
)
from data_agent.skills.accuracy_report import eval_dir, load_report
from data_agent.skills.activity_report import InvalidActivityInput, build_report
from data_agent.skills.anomaly_detection import detect_anomalies, env_settings, get_metric_source
from data_agent.skills.campaign_effect import analyze_campaign
from data_agent.skills.content_recommend import recommend
from data_agent.skills.fraud_score import score_fraud
from data_agent.skills.impact_analysis import analyze_impact
from data_agent.skills.kpi_summary import summarize_kpi
from data_agent.skills.promo_concepts import make_concepts
from data_agent.skills.root_cause import estimate_root_cause
from data_agent.skills.sales_analysis import evidence as sales_evidence
from data_agent.skills.shorts_stats import shorts_stats as run_shorts_stats
from data_agent.skills.trend_age import popular_targets
from data_agent.skills.trend_age import trend_age as run_trend_age
from data_agent.skills.trend_candidates import find_candidates
from data_agent.skills.trend_history import history
from data_agent.skills.trend_popular import popular
from data_agent.skills.trend_scan import NoTrendGroups, TrendGroupsUnknown, scan_trends
from data_agent.skills.youtube_velocity import measure_velocity_named
from data_agent.stage_timing import note_cache, stage, timed_handler


class TimedLLMClient(LLMClient):
    """data LLM: 하루 상한(`llm_budget`)을 먼저 보고, 대기 시간을 단계 기록에 더한다.

    상한에 닿으면 부르지 않고 `LLMDailyCapReached`(= LLMNotConfiguredError)를 올린다.
    상한의 80%(설정)부터는 브리프 몫만 남기고 나머지 skill은 다음 날로 미룬다.
    HTTP 요청 한 번마다 남기는 사용량(`record_usage`)을 하루 셈에 skill·작업과 같이 더한다.
    """

    @staticmethod
    def _skill() -> str:
        from data_agent.stage_timing import current_name

        return (current_name() or "unknown").split("@", 1)[0]

    def _check(self, request: str | None = None) -> None:
        """부르기 전에: 오류 원인으로 멈춘 상태(`llm_halt`) → 우리 하루 상한. 걸리면 안 부른다.

        `request`(모델·응답 형식): 400으로 막힌 같은 요청만 막고 다른 요청은 보낸다.
        """
        try:
            llm_halt.HALT.check(request=request)
            llm_budget.BUDGET.check(skill=self._skill())
        except (llm_halt.LLMHalted, llm_budget.LLMDailyCapReached) as error:  # 짧게만 저장
            llm_failure.mark(error)
            raise

    def _after(self, error: Exception | None, request: str | None = None,
               model: str | None = None) -> None:  # fmt: skip
        """응답 상태로 원인 기록: 400 요청 형식(같은 요청만), 401·403 키, 429 공급자 한도.

        성공이면 연속 429를 지운다. 임베딩은 HTTP 오류가 httpx 예외 그대로라 응답 코드를 꺼낸다.
        """
        if error is None:
            llm_halt.HALT.record_success()
            return
        status_code = getattr(error, "status_code", None)
        if status_code is None:  # 임베딩 (httpx.HTTPStatusError)
            status_code = getattr(getattr(error, "response", None), "status_code", None)
        if isinstance(error, LLMResponseError) or status_code is not None:
            message = getattr(error, "provider_message", None)
            llm_halt.HALT.record_error(status_code, request_key=request, model=model,
                                       message=message)  # fmt: skip

    async def structured(self, *args: Any, **kwargs: Any) -> Any:
        """같은 요청이 다른 곳(이 프로세스·수집기)에서 계산 중이면 기다렸다 그 답 (llm_inflight)."""
        bound = inspect.signature(LLMClient.structured).bind(self, *args, **kwargs).arguments
        schema = bound.get("schema")
        # 이미지 요청, 답을 되살릴 수 없는 응답 형식(pydantic 모델이 아님)은 묶지 않는다
        if bound.get("images") or not hasattr(schema, "model_validate"):
            return await self._structured(*args, **kwargs)
        key = llm_inflight.request_key(self.settings.model, schema, bound.get("prompt", ""),
                                       bound.get("untrusted"))  # fmt: skip
        return await llm_inflight.INFLIGHT.run(
            key,
            lambda: self._structured(*args, **kwargs),
            dump=lambda result: result.model_dump(mode="json"),
            load=schema.model_validate,
        )

    async def _structured(self, *args: Any, **kwargs: Any) -> Any:
        schema = args[1] if len(args) > 1 else kwargs.get("schema")
        model = self.settings.model
        request = llm_halt.request_key(model, getattr(schema, "__name__", "unknown"))
        self._check(request)
        token = _LLM_TASK.set((self._skill(), llm_budget.task_of(schema)))
        try:
            with stage("llm"):
                result = await super().structured(*args, **kwargs)
        except Exception as error:  # 실패한 계산은 저장하지 않게 표시 (llm_failure)
            self._after(error, request, model)
            llm_failure.mark(error)
            raise
        finally:
            _LLM_TASK.reset(token)
        self._after(None)
        return result

    async def embed(self, texts: list[str], context_id: str | None = None) -> list[list[float]]:
        model = self.settings.embed_model or self.settings.model
        request = llm_halt.request_key(model, llm_budget.EMBED_TASK)
        self._check(request)
        token = _LLM_TASK.set((self._skill(), llm_budget.EMBED_TASK))
        try:
            with stage("llm"):
                result = await super().embed(texts, context_id)
        except Exception as error:
            self._after(error, request, model)
            llm_failure.mark(error)
            raise
        finally:
            _LLM_TASK.reset(token)
        self._after(None)
        return result

    def record_usage(
        self, context_id: str | None, model: str | None, input_tokens: int, output_tokens: int,
        success: bool, tenant_id: str = TENANT_ID_DEFAULT,
    ) -> None:  # fmt: skip
        super().record_usage(context_id, model, input_tokens, output_tokens, success, tenant_id)
        skill, task = _LLM_TASK.get() or (self._skill(), "unknown")
        llm_budget.BUDGET.add(1, input_tokens + output_tokens, skill=skill, task=task)
        llm_budget.count_tokens(input_tokens + output_tokens)  # 작업별 토큰 (브리프 한 판 등)


# 지금 부르는 LLM의 (skill, 작업): 사용량 기록에 같이 남긴다
_LLM_TASK: ContextVar[tuple[str, str] | None] = ContextVar("data_llm_task", default=None)


def get_llm() -> LLMClient:
    """설명 문장용 LLM. 테스트는 이 함수를 바꿔 끼운다. 미설정이면 explain이 템플릿으로 대체한다.

    요청 회사의 AI 키가 있으면 그 키·주소·모델, 없으면 서버 설정(`llm_settings.settings`)."""
    return TimedLLMClient("data", llm_settings.settings())


def get_seller_client() -> SellerClient:
    """판매자 정보 클라이언트(shop-api). 테스트·평가는 이 함수를 바꿔 끼운다.

    목 판매자 데이터는 없어서 `DATA_MOCK`이어도 shop-api를 부른다(지어내지 않는다).
    """
    return HttpSellerClient(shop_api(os.environ))


def _fallback_reason(result: object) -> dict:
    """설명을 템플릿으로 대체한 이유 (`AgentResult.fallback_reason`·`fallback_numbers`)."""
    return {
        "fallback_reason": getattr(result, "fallback_reason", None),
        "fallback_numbers": list(getattr(result, "fallback_numbers", ())),
    }


def _result(request: AgentRequest, status: TaskStatus, **kwargs) -> AgentResult:
    return AgentResult(meta=request.meta, status=status, **kwargs)


def _parse[T: BaseModel](request: AgentRequest, model: type[T]) -> T | AgentResult:
    try:
        return model.model_validate(request.input)
    except ValidationError as error:
        return _result(
            request,
            TaskStatus.FAILED,
            outcome="invalid_input",
            output={
                "errors": [f"{'.'.join(map(str, e['loc']))}: {e['type']}" for e in error.errors()]
            },
        )


def _unavailable(request: AgentRequest, error: NotImplementedError) -> AgentResult:
    return _result(
        request, TaskStatus.FAILED, outcome="unavailable", output={"message": str(error)}
    )


def _shop_unavailable(request: AgentRequest, error: ShopUnavailable, query: str) -> AgentResult:
    """shop-api 데이터 없이 답한다. 숫자는 내지 않고 근거에 확인할 수 없는 이유를 남긴다."""
    message = f"확인할 수 없음: {error} [{error.code}]"
    return _result(
        request,
        TaskStatus.FAILED,
        outcome="unavailable",
        output={"message": message, "code": error.code},
        evidence=Evidence(queries=[query], data_summary=message, collected_at=datetime.now(UTC)),
    )


async def impact_analysis(request: AgentRequest) -> AgentResult:
    # 처리를 시작한 시각을 응답에 싣는다: 부른 쪽(재무)이 대기·처리 시간을 나눠 남긴다.
    # 분석 결과(analyze_impact)는 같은 입력이면 같게 두고, 시각은 여기서만 붙인다
    started_at = datetime.now(UTC)
    data = _parse(request, ImpactAnalysisInput)
    if isinstance(data, AgentResult):
        return data
    if data.window_from > data.window_to:
        return _result(request, TaskStatus.FAILED, outcome="invalid_input")
    try:
        result = await analyze_impact(data, request.meta.tenant_id, get_llm(), os.environ)
    except NotImplementedError as error:
        return _unavailable(request, error)
    except ShopUnavailable as error:
        return _shop_unavailable(request, error, "shop_failed_orders")
    output = result.output.model_copy(update={"started_at": started_at})
    return _result(
        request,
        TaskStatus.COMPLETED,
        output=output.model_dump(mode="json"),
        evidence=result.evidence,
        fallback=result.fallback,
        **_fallback_reason(result),
    )


async def anomaly_detection(request: AgentRequest) -> AgentResult:
    data = _parse(request, AnomalyDetectionInput)
    if isinstance(data, AgentResult):
        return data
    if data.window_from >= data.window_to:
        return _result(request, TaskStatus.FAILED, outcome="invalid_input")
    try:
        source = get_metric_source(os.environ)
    except NotImplementedError as error:
        return _unavailable(request, error)

    async def campaigns(start: datetime, end: datetime) -> list[str]:
        """주문이 늘었을 때 게시 중이던 공지·캠페인 (근거용). 마케팅이 꺼져 있으면 그 이유 한 줄."""
        return [f.summary for f in await notices_at(start, end, request.meta)]

    try:
        result = await detect_anomalies(
            data,
            source,
            get_llm(),
            settings=env_settings(request.meta.tenant_id, os.environ),
            campaigns=campaigns,
        )
    except ShopUnavailable as error:
        return _shop_unavailable(request, error, "shop_metric_series")
    return _result(
        request,
        TaskStatus.COMPLETED,
        output=result.output.model_dump(mode="json"),
        evidence=result.evidence,
        fallback=result.fallback,
        **_fallback_reason(result),
    )


async def kpi_summary(request: AgentRequest) -> AgentResult:
    data = _parse(request, KpiSummaryInput)
    if isinstance(data, AgentResult):
        return data
    if data.period_from and data.period_to and data.period_from > data.period_to:
        return _result(request, TaskStatus.FAILED, outcome="invalid_input")
    try:
        source = get_log_source(os.environ)
    except NotImplementedError as error:
        return _unavailable(request, error)
    result = await summarize_kpi(data, request.meta.tenant_id, get_llm(), source=source)
    return _result(
        request,
        TaskStatus.COMPLETED,
        output=result.output.model_dump(mode="json"),
        evidence=result.evidence,
        fallback=result.fallback,
        **_fallback_reason(result),
    )


_sales_store: SalesStore | None = None


def get_sales_store() -> SalesStore:
    """매출 분석 표준 판매 저장소 (`DATA_SALES_DB`). 테스트는 `use_sales_store`로 바꿔 끼운다."""
    global _sales_store
    if _sales_store is None:
        from data_agent.sales_memory import memory_mode

        # 3-3 A안: 원본을 디스크에 두지 않으면 빈 메모리 저장소로 시작하고, 다 받으면 바꿔 끼운다
        path = ":memory:" if memory_mode(os.environ) else None
        _sales_store = SalesStore(path or os.environ.get(SALES_DB_ENV) or SALES_DEFAULT_DB)
    return _sales_store


def use_sales_store(store: SalesStore | None) -> None:
    global _sales_store
    _sales_store = store


def sales_tenant(given: str, meta: str | None) -> str | None:
    """판매 skill이 읽을 회사. 다른 회사 판매 기록은 읽지 않는다(None = invalid_input).

    정식 회사 ID로 비교한다(shop-demo = catbooks). 입력의 회사 칸이 기본값(캣북스)이고 요청 회사가
    다르면 입력을 비운 것으로 보고 요청 회사를 따른다(화면은 meta.tenant_id만 싣는다, 11/24).
    캣북스는 입력에 온 값 그대로 돌려준다(판매 저장소의 옛 회사 값을 바꾸지 않게)."""
    from ax_agent_template.companies import canonical_company_id

    want = canonical_company_id(given) or TENANT_ID_CATBOOKS
    from ax_agent_template.company_scope import NOBODY

    asked = canonical_company_id(meta) or NOBODY  # 요청 회사를 모르면 캣북스가 아니다(11/30)
    if want == asked:
        return given
    if want == TENANT_ID_CATBOOKS:
        return meta
    return None


async def sales_analysis(request: AgentRequest) -> AgentResult:
    """매출 분석. 표준 판매 저장소만 읽는다. LLM 없음, 상태를 바꾸지 않는다(grade read).

    품질 관문에 걸리면 completed로 답하되 숫자 칸을 비우고 "데이터 부족: 이유"를 담는다.
    """
    data = _parse(request, SalesAnalysisInput)
    if isinstance(data, AgentResult):
        return data
    tenant = sales_tenant(data.tenant_id, request.meta.tenant_id)
    if tenant is None:  # 다른 고객사 판매 기록은 읽지 않는다
        return _result(request, TaskStatus.FAILED, outcome="invalid_input")
    data = data.model_copy(update={"tenant_id": tenant})
    cat = metric_catalog.current()
    now = datetime.now(UTC)
    got = await asyncio.to_thread(
        sales_reads.sales_analysis, get_sales_store(), data.tenant_id, data.period, cat, now
    )
    out = got.value
    return _result(
        request,
        TaskStatus.COMPLETED,
        output=mark(out, got).model_dump(mode="json"),
        evidence=stamp(sales_evidence(out, now), got),
    )


# ---- 고객·시장 분석 (11/16). 표준 판매 저장소만 읽는다. LLM 없음, grade read. 저장소 읽기는
# 스레드에서. 다른 고객사 판매 기록은 읽지 않는다(sales_analysis와 같은 확인)


async def segment_options(request: AgentRequest) -> AgentResult:
    """화면 선택지(속성·장르·분류·질문·이벤트 종류·인구 조합)를 카탈로그 `[sales]`에서."""
    data = _parse(request, SegmentOptionsInput)
    if isinstance(data, AgentResult):
        return data
    tenant = sales_tenant(data.tenant_id, request.meta.tenant_id)
    if tenant is None:
        return _result(request, TaskStatus.FAILED, outcome="invalid_input")
    data = data.model_copy(update={"tenant_id": tenant})
    cat = metric_catalog.current()
    now = datetime.now(UTC)
    got = await asyncio.to_thread(
        sales_reads.segment_options, get_sales_store(), data.tenant_id, cat, now
    )
    out = got.value
    version = out.catalog_version or "없음"
    extra = f"카탈로그 {cat.id} 판 {version}" + (
        f", 출처 {out.data_source}" if out.data_source else ""
    )
    return _result(
        request,
        TaskStatus.COMPLETED,
        output=mark(out, got).model_dump(mode="json"),
        evidence=stamp(
            Evidence(
                queries=["catalog.sales", "sales_store.sync_state"],
                data_summary=extra,
                collected_at=now,
                ref_ids=[],
            ),
            got,
        ),  # fmt: skip
    )


async def segment_question_skill(request: AgentRequest) -> AgentResult:
    """글 질문 → 고르는 칸 값. LLM은 카탈로그 보기 안의 code만 고른다 (숫자 없음, grade read)."""
    data = _parse(request, SegmentQuestionInput)
    if isinstance(data, AgentResult):
        return data
    tenant = sales_tenant(data.tenant_id, request.meta.tenant_id)
    if tenant is None:
        return _result(request, TaskStatus.FAILED, outcome="invalid_input")
    data = data.model_copy(update={"tenant_id": tenant})
    cat = metric_catalog.current()
    now = datetime.now(UTC)
    parsed = await segment_question.parse(data.text, cat.sales, get_llm())
    out = parsed.output
    version = cat.sales.version if cat.sales else "없음"
    note = f"카탈로그 {cat.id} 판 {version}, 결과 {out.status}" + (
        f" ({out.reason})" if out.reason else ""
    )
    return _result(
        request,
        TaskStatus.COMPLETED,
        output=out.model_dump(mode="json"),
        evidence=Evidence(
            queries=["catalog.sales"], data_summary=note, collected_at=now, ref_ids=[]
        ),
        fallback=parsed.fallback_reason is not None,
        fallback_reason=parsed.fallback_reason,
    )


async def segment_profile(request: AgentRequest) -> AgentResult:
    """분류·장르·상품 구매자 vs 전체 구매자의 속성 구성비·배수."""
    data = _parse(request, SegmentProfileInput)
    if isinstance(data, AgentResult):
        return data
    tenant = sales_tenant(data.tenant_id, request.meta.tenant_id)
    if tenant is None:
        return _result(request, TaskStatus.FAILED, outcome="invalid_input")
    data = data.model_copy(update={"tenant_id": tenant})
    cat = metric_catalog.current()
    now = datetime.now(UTC)
    got = await asyncio.to_thread(
        sales_reads.segment_profile, get_sales_store(), data.tenant_id, data.target_kind,
        data.target_code, data.attribute_keys, data.period, cat, now,
    )  # fmt: skip
    out = got.value
    return _result(
        request,
        TaskStatus.COMPLETED,
        output=mark(out, got).model_dump(mode="json"),
        evidence=stamp(segment_analysis.evidence(out.basis, now), got),
    )


async def segment_favorites(request: AgentRequest) -> AgentResult:
    """속성 묶음이 우리 쇼핑몰에서 산 장르·분류·상품 순위 + 설정된 바깥 출처(정보나루 등)."""
    data = _parse(request, SegmentFavoritesInput)
    if isinstance(data, AgentResult):
        return data
    tenant = sales_tenant(data.tenant_id, request.meta.tenant_id)
    if tenant is None:
        return _result(request, TaskStatus.FAILED, outcome="invalid_input")
    data = data.model_copy(update={"tenant_id": tenant})
    cat = metric_catalog.current()
    now = datetime.now(UTC)
    store = get_sales_store()
    got = await asyncio.to_thread(
        sales_reads.segment_favorites, store, data.tenant_id, data.filters, data.period, data.top,
        cat, now,
    )  # fmt: skip
    out = await segment_analysis.favorites_with_external(
        store, data.tenant_id, data.filters, data.period, data.top, cat.sales, cat.id, now,
        internal=got.value,
    )  # fmt: skip
    called = ", ".join(f"{e.label} {e.status}" for e in out.external)
    ev = segment_analysis.evidence(out.basis, now, f"바깥 출처 {called}" if called else "")
    return _result(
        request,
        TaskStatus.COMPLETED,
        output=mark(out, got).model_dump(mode="json"),
        evidence=stamp(ev, got),
    )


async def basket_pairs_skill(request: AgentRequest) -> AgentResult:
    """같은 사람이 기간 안에 둘 다 산 장르(또는 상품) 쌍: 함께 산 사람·배수 (grade read)."""
    data = _parse(request, BasketPairsInput)
    if isinstance(data, AgentResult):
        return data
    tenant = sales_tenant(data.tenant_id, request.meta.tenant_id)
    if tenant is None:
        return _result(request, TaskStatus.FAILED, outcome="invalid_input")
    data = data.model_copy(update={"tenant_id": tenant})
    cat = metric_catalog.current()
    now = datetime.now(UTC)
    got = await asyncio.to_thread(
        sales_reads.basket_pairs, get_sales_store(), data.tenant_id, data.level, data.period,
        data.filters, data.max_pairs, cat, now,
    )  # fmt: skip
    out = got.value
    return _result(
        request,
        TaskStatus.COMPLETED,
        output=mark(out, got).model_dump(mode="json"),
        evidence=stamp(segment_analysis.evidence(out.basis, now, f"쌍 단위 {data.level}"), got),
    )


async def market_coverage(request: AgentRequest) -> AgentResult:
    """속성 조합별 우리 구매자 수 ÷ 인구(KOSIS). 표 설정이 없으면 인구 칸은 이유만."""
    data = _parse(request, MarketCoverageInput)
    if isinstance(data, AgentResult):
        return data
    tenant = sales_tenant(data.tenant_id, request.meta.tenant_id)
    if tenant is None:
        return _result(request, TaskStatus.FAILED, outcome="invalid_input")
    data = data.model_copy(update={"tenant_id": tenant})
    cat = metric_catalog.current()
    now = datetime.now(UTC)
    store = get_sales_store()
    got = await asyncio.to_thread(
        sales_reads.coverage_buyers, store, data.tenant_id, data.attribute_keys, cat, now
    )
    out = await segment_analysis.coverage_with_population(
        store, data.tenant_id, data.attribute_keys, cat.sales, cat.id, now, buyers=got.value
    )
    # 인구 출처·기준 달 (예: "… (2026-10 기준)")을 근거에 남긴다
    ev = segment_analysis.evidence(out.basis, now, segment_analysis.population_note(out))
    return _result(
        request,
        TaskStatus.COMPLETED,
        output=mark(out, got).model_dump(mode="json"),
        evidence=stamp(ev, got),
    )


async def retention_skill(request: AgentRequest) -> AgentResult:
    """재구매·이탈: 첫 구매 달별 30·60·90일 재구매율과 떠날 것 같은 단골 묶음 (SQL 집계)."""
    data = _parse(request, RetentionInput)
    if isinstance(data, AgentResult):
        return data
    tenant = sales_tenant(data.tenant_id, request.meta.tenant_id)
    if tenant is None:
        return _result(request, TaskStatus.FAILED, outcome="invalid_input")
    data = data.model_copy(update={"tenant_id": tenant})
    cat = metric_catalog.current()
    now = datetime.now(UTC)
    got = await asyncio.to_thread(
        sales_reads.retention, get_sales_store(), data.tenant_id, data.cohorts, data.filters,
        cat, now,
    )  # fmt: skip
    out = got.value
    return _result(
        request,
        TaskStatus.COMPLETED,
        output=mark(out, got).model_dump(mode="json"),
        evidence=stamp(retention.evidence_of(out, now, cat.sales), got),
    )


async def channel_value_skill(request: AgentRequest) -> AgentResult:
    """첫 구매 유입 경로별 새 고객의 value_horizon_days 동안 1인 매출·주문·재구매 (SQL 집계)."""
    data = _parse(request, ChannelValueInput)
    if isinstance(data, AgentResult):
        return data
    tenant = sales_tenant(data.tenant_id, request.meta.tenant_id)
    if tenant is None:
        return _result(request, TaskStatus.FAILED, outcome="invalid_input")
    data = data.model_copy(update={"tenant_id": tenant})
    cat = metric_catalog.current()
    now = datetime.now(UTC)
    got = await asyncio.to_thread(
        sales_reads.channel_value, get_sales_store(), data.tenant_id, data.period, cat, now
    )
    out, excluded = got.value
    return _result(
        request,
        TaskStatus.COMPLETED,
        output=mark(out, got).model_dump(mode="json"),
        evidence=stamp(channel_value.evidence_of(out, excluded, now), got),
    )


# ---- 이벤트 제안 (11/16). event_proposal은 grade read(제안 저장은 data 자기 기록),
# LLM은 제목·요약만. event_proposal_send는 data의 execute("send_event_proposal") 뒤
# 기획 receive_insight (grade A)
_event_store: EventProposalStore | None = None


def get_event_proposal_store() -> EventProposalStore:
    """이벤트 제안 저장소 (`DATA_EVENT_PROPOSAL_DB`). 테스트는 `use_event_proposal_store`로."""
    global _event_store
    if _event_store is None:
        _event_store = EventProposalStore(os.environ.get(EVENT_DB_ENV) or EVENT_DEFAULT_DB)
    return _event_store


def use_event_proposal_store(store: EventProposalStore | None) -> None:
    global _event_store
    _event_store = store


async def get_past_campaigns() -> tuple[list[event_proposal.PastCampaign], str | None]:
    """지난 캠페인 쿠폰 사용률 (등록된 캠페인 영상의 campaign_id → 커넥터 campaign_coupons).

    테스트는 이 함수를 바꿔 끼운다. 캠페인이 없거나 커넥터가 없으면 빈 목록(전환율은 가정값).
    """
    from pathlib import Path

    from data_agent.skills.video_performance import DB_ENV as PERF_ENV
    from data_agent.skills.video_performance import DEFAULT_DB as PERF_DB
    from data_agent.skills.video_performance import VideoStore

    path = os.environ.get(PERF_ENV) or PERF_DB
    if str(path) != ":memory:" and not Path(path).is_file():
        return [], None
    videos = VideoStore(path)
    try:
        ids = list(dict.fromkeys(v.campaign_id for v in videos.videos(include_test=False)
                                 if v.campaign_id))  # fmt: skip
    finally:
        videos.close()
    if not ids:
        return [], None
    try:
        connector = get_campaign_connector()
    except NotImplementedError:
        return [], None
    return await event_proposal.past_from_coupons(ids, connector)


async def get_proposal_results(keys: set[str]) -> list[CampaignResultOutput]:
    """성과 되돌리기: 보낸 이벤트 제안(evp-… id·PROP-n)에 연결된 캠페인의 campaign_result.

    영상 저장소에서 insight_id 또는 proposal_id가 keys에 있는 캠페인만 고른다 (10분 캐시).
    테스트는 이 함수를 바꿔 끼운다. 영상이 없으면 빈 목록.
    """
    from data_agent.past_results import campaign_results

    try:
        connector = get_campaign_connector()
    except NotImplementedError:
        connector = None  # 쇼핑몰 연결이 없으면 매출은 측정 불가(actual None)
    return await campaign_results(os.environ, connector, _stored_shorts(), keys=keys)


async def _read_event_base(*args: Any) -> event_proposal.Base:
    return await asyncio.to_thread(event_proposal.read_base, *args)


def _cached_event_base(cat: Any, keep: list[Any]) -> Callable[..., Awaitable[event_proposal.Base]]:
    """이벤트 제안 후보(저장소 계산)를 결과 캐시로. 계산 시각·적중은 `keep`에 남긴다."""

    async def read(store: SalesStore, tenant_id: str, _cfg: Any, _cid: str,
                   now: datetime) -> event_proposal.Base:  # fmt: skip
        got = await asyncio.to_thread(sales_reads.event_base, store, tenant_id, cat, now)
        keep.append(got)
        return got.value

    return read


async def event_proposal_skill(request: AgentRequest) -> AgentResult:
    """이벤트 제안: 묶음 배수 × 시즌 × 이벤트 종류를 코드로 고르고 예상 효과를 계산한다."""
    data = _parse(request, EventProposalInput)
    if isinstance(data, AgentResult):
        return data
    tenant = sales_tenant(data.tenant_id, request.meta.tenant_id)
    if tenant is None:
        return _result(request, TaskStatus.FAILED, outcome="invalid_input")
    data = data.model_copy(update={"tenant_id": tenant})
    cat = metric_catalog.current()
    now = datetime.now(UTC)
    past, past_note = await get_past_campaigns()
    sender = get_reaction_sender()

    async def reactions(ids: list[str]) -> customer_reaction.Reactions:
        return await customer_reaction.read(ids, request.meta, send=sender, now=now)

    kept: list[Any] = []
    run = await event_proposal.propose(
        get_sales_store(), get_event_proposal_store(), data.tenant_id, data.month, data.max_items,
        cat.sales, cat.id, now, trend=get_trend_connector(), llm=get_llm(), past=past,
        past_note=past_note, reactions=reactions, read=_cached_event_base(cat, kept),
        campaign_results=get_proposal_results,
    )  # fmt: skip
    return _result(
        request,
        TaskStatus.COMPLETED,
        output=(mark(run.output, kept[0]) if kept else run.output).model_dump(mode="json"),
        evidence=stamp(run.evidence, kept[0]) if kept else run.evidence,
        fallback=run.fallback,
        fallback_reason=run.fallback_reason,
    )


def get_event_proposal_sender():  # noqa: ANN201 - 테스트가 바꿔 끼우는 자리
    """기획 receive_insight를 부르는 A2A 함수. 기본은 `call_agent`."""
    return call_agent


def get_event_proposal_gate():  # noqa: ANN201 - 테스트가 바꿔 끼우는 자리
    """data 자신의 safety 관문 (`execute`)."""
    from ax_agent_template.execute import execute

    return execute


async def event_proposal_send(request: AgentRequest) -> AgentResult:
    """저장된 이벤트 제안 하나를 기획에 보낸다 (grade A, execute 먼저). 마케팅에는 보내지 않는다."""
    data = _parse(request, EventProposalSendInput)
    if isinstance(data, AgentResult):
        return data
    tenant = sales_tenant(data.tenant_id, request.meta.tenant_id)
    if tenant is None:
        return _result(request, TaskStatus.FAILED, outcome="invalid_input")
    data = data.model_copy(update={"tenant_id": tenant})
    now = datetime.now(UTC)
    sent = await event_proposal.send_proposal(
        get_event_proposal_store(), data.tenant_id, data.proposal_id, request.meta, now,
        send=get_event_proposal_sender(), gate=get_event_proposal_gate(),
    )  # fmt: skip
    out = sent.output
    return _result(
        request,
        sent.status,
        outcome=sent.outcome,
        output=out.model_dump(mode="json"),
        evidence=Evidence(
            queries=["event_proposal_store.event_proposals", "planning.receive_insight"],
            data_summary=f"{data.proposal_id} → 기획 {out.outcome}"
            + (f" ({out.proposal_ref})" if out.proposal_ref else "")
            + (f": {out.reason}" if out.reason else ""),
            collected_at=now,
            ref_ids=[f"event_proposal:{data.proposal_id}"]
            + ([f"proposal:{out.proposal_ref}"] if out.proposal_ref else []),
        ),
    )


async def root_cause_hypotheses(request: AgentRequest) -> AgentResult:
    """사실을 모아 원인 후보를 고른다. 조회만 하고 상태를 바꾸지 않는다(grade read)."""
    data = _parse(request, RootCauseInput)
    if isinstance(data, AgentResult):
        return data
    if data.window_from >= data.window_to:
        return _result(request, TaskStatus.FAILED, outcome="invalid_input")
    result = await estimate_root_cause(data, request.meta, get_llm())
    return _result(
        request,
        TaskStatus.COMPLETED,
        output=result.output.model_dump(mode="json"),
        evidence=result.evidence,
        fallback=result.fallback,
        **_fallback_reason(result),
    )


async def accuracy_report(request: AgentRequest) -> AgentResult:
    """정확도 평가 결과 파일을 읽어 준다. 결과가 없으면 source none(확인할 수 없음)."""
    data = _parse(request, AccuracyReportInput)
    if isinstance(data, AgentResult):
        return data
    report = load_report(eval_dir(os.environ))
    return _result(
        request,
        TaskStatus.COMPLETED,
        output=report.model_dump(mode="json"),
        evidence=Evidence(
            queries=["eval/results/latest.json", "eval/baseline.json"],
            data_summary=report.summary,
            collected_at=datetime.now(UTC),
        ),
    )


def get_reaction_sender():  # noqa: ANN201 - 테스트·평가가 바꿔 끼우는 자리
    """고객지원 book_issue_stats 조회(브리프 고객 반응)에 쓰는 A2A 함수. 기본은 `call_agent`."""
    return call_agent


def get_fraud_card_sender():  # noqa: ANN201 - 테스트·평가가 바꿔 끼우는 자리
    """hr 유사 사기 카드 조회에 쓰는 A2A 함수. 기본은 `call_agent`."""
    return call_agent


async def fraud_score(request: AgentRequest) -> AgentResult:
    data = _parse(request, FraudScoreInput)
    if isinstance(data, AgentResult):
        return data
    try:
        result = await score_fraud(
            data, get_seller_client(), meta=request.meta, send=get_fraud_card_sender()
        )
    except ShopUnavailable as error:
        query = f"shop_seller_profile seller_id={data.seller_id}"
        if error.code == "SELLER_NOT_FOUND":
            message = f"확인할 수 없음: shop-api에 판매자 {data.seller_id}가 없음 [{error.code}]"
            return _result(
                request,
                TaskStatus.FAILED,
                outcome="not_found",
                output={"message": message, "code": error.code},
                evidence=Evidence(
                    queries=[query], data_summary=message, collected_at=datetime.now(UTC)
                ),
            )
        return _shop_unavailable(request, error, query)
    return _result(
        request,
        TaskStatus.COMPLETED,
        output=result.output.model_dump(mode="json"),
        evidence=result.evidence,
    )


def get_activity_store() -> ReportStore | None:
    """업무 리포트 일간 저장소 (`DATA_REPORT_DB`). 없으면 None이고 리포트는 바로 계산한다."""
    return get_report_store(os.environ)


def get_activity_sender():  # noqa: ANN201 - 테스트가 바꿔 끼우는 자리
    """재무 closing_report 조회에 쓰는 A2A 함수. 기본은 `call_agent`."""
    return call_agent


async def activity_report(request: AgentRequest) -> AgentResult:
    """부서별 AI 업무 리포트. 공통 로그·재무·shop-api를 읽기만 한다(grade read)."""
    data = _parse(request, ActivityReportInput)
    if isinstance(data, AgentResult):
        return data
    try:
        logs = get_log_source(os.environ)
    except NotImplementedError as error:
        return _unavailable(request, error)
    try:
        result = await build_report(
            data,
            request.meta,
            get_llm(),
            logs=logs,
            metrics=get_metric_source(os.environ),
            send=get_activity_sender(),
            store=get_activity_store(),
        )
    except InvalidActivityInput as error:
        return _result(
            request, TaskStatus.FAILED, outcome="invalid_input", output={"errors": [str(error)]}
        )
    return _result(
        request,
        TaskStatus.COMPLETED,
        output=result.output.model_dump(mode="json"),
        evidence=result.evidence,
        fallback=result.fallback,
        **_fallback_reason(result),
    )


def get_trend_connector() -> NaverDatalabConnector:
    """네이버 검색어 트렌드 커넥터. 테스트는 이 함수를 바꿔 끼운다(실제 API를 부르지 않게)."""
    return NaverDatalabConnector(os.environ)


def _profile_seeds(context_id: str | None):  # noqa: ANN202
    """기본 키워드 그룹용 씨앗: 도메인 프로필(저장 재사용)의 씨앗 키워드. 못 얻으면 이유."""

    async def provide() -> tuple[list[str], str | None]:
        from ax_contracts.schemas.data import DomainProfileRequest
        from data_agent.skills.domain_profile import make_profile
        from data_agent.skills.product_link import read_catalog

        catalog = await read_catalog(get_catalog())
        got = await make_profile(
            DomainProfileRequest(), get_llm(), env=os.environ, catalog=catalog,
            context_id=context_id,
        )  # fmt: skip
        out = got.output
        return [s.keyword for s in out.seed_keywords], out.reason

    return provide


async def trend_scan(request: AgentRequest) -> AgentResult:
    """키워드 그룹별 검색어 급상승. 조회만 하고 상태를 바꾸지 않는다(grade read)."""
    data = _parse(request, TrendScanRequest)
    if isinstance(data, AgentResult):
        return data
    try:
        result = await scan_trends(
            data, get_trend_connector(), get_llm(), env=os.environ,
            category_cache=get_category_cache(),
            seed_provider=_profile_seeds(request.meta.context_id),
            explain_cache=EXPLAINED,
        )  # fmt: skip
    except TrendGroupsUnknown as error:
        return _result(
            request, TaskStatus.FAILED, outcome="unknown", output={"message": str(error)}
        )
    except NoTrendGroups as error:
        return _result(
            request, TaskStatus.FAILED, outcome="invalid_input", output={"message": str(error)}
        )
    except ConnectorUnavailable as error:
        message = f"확인할 수 없음: 네이버 검색어 트렌드를 읽지 못함 ({error}) [{error.code}]"
        return _result(
            request,
            TaskStatus.FAILED,
            outcome="unavailable",
            output={"message": message, "code": error.code},
            evidence=Evidence(
                queries=["naver search-trend"], data_summary=message, collected_at=datetime.now(UTC)
            ),
        )
    return _result(
        request,
        TaskStatus.COMPLETED,
        output=result.output.model_dump(mode="json"),
        evidence=result.evidence,
        fallback=result.fallback,
        **_fallback_reason(result),
    )


async def trend_candidates(request: AgentRequest) -> AgentResult:
    """YouTube 인기 태그 후보 + 네이버 급상승. 조회만 하고 상태를 바꾸지 않는다(grade read)."""
    data = _parse(request, TrendCandidatesRequest)
    if isinstance(data, AgentResult):
        return data

    # 수집기가 미리 계산해 둔 결과를 읽는다 (판정·묶음 기록은 계산할 때 판정판 파일에 이미 남았다)
    async def compute() -> tuple[str, dict[str, Any], Evidence]:
        result = await find_candidates(data, get_trend_connector(), env=os.environ)
        return result.output.status, result.output.model_dump(mode="json"), result.evidence

    return await _stored(request, "trend_candidates", data.model_dump(mode="json"), compute)


async def _stored(
    request: AgentRequest,
    skill: str,
    payload: dict[str, Any],
    compute: Callable[[], Awaitable[tuple[str, dict[str, Any], Evidence]]],
) -> AgentResult:
    """저장된 계산 결과가 있으면 읽기만, 없으면 계산해 저장 (`response_cache` 참고).

    키 = skill + 입력 + 데이터 도장 + 규칙 버전. 수집기가 새 스냅샷 직후 같은 키로 미리 넣는다.
    계산이 끝난 뒤의 도장으로 저장한다 (이 요청이 새로 분류해 저장분이 바뀌었을 수 있다).
    """
    from data_agent.response_cache import data_stamp, rules_version
    from data_agent.today_board import BOARD

    key = RESPONSES.key(skill, payload, data_stamp(os.environ, BOARD.stamp()), rules_version())
    if (hit := RESPONSES.get(key)) is not None:
        note_cache("hit")
        outcome, output, evidence = hit
        return _result(request, TaskStatus.COMPLETED, outcome=outcome, output=output,
                       evidence=Evidence.model_validate(evidence))  # fmt: skip
    with llm_failure.scope() as llm:
        outcome, output, evidence = await compute()
    if llm.failed:  # LLM 호출이 실패한 결과는 저장하지 않는다 (다음 요청이 다시 시도)
        note_cache(f"not-stored-llm-failed:{llm.reason}")
        return _result(request, TaskStatus.COMPLETED, outcome=outcome, output=output,
                       evidence=evidence)  # fmt: skip
    after = RESPONSES.key(skill, payload, data_stamp(os.environ, BOARD.stamp()), rules_version())
    RESPONSES.put(after, [outcome, output, evidence.model_dump(mode="json")], skill)
    note_cache("stored")
    return _result(request, TaskStatus.COMPLETED, outcome=outcome, output=output,
                   evidence=evidence)  # fmt: skip


async def trend_popular(request: AgentRequest) -> AgentResult:
    """지금 인기 주제 순위 (급상승 판정과 별개, 네이버 안 부름). 조회만 한다(grade read).

    수집기가 미리 계산해 둔 결과를 읽는다. 없을 때만 지금 계산하고 저장한다(`_stored`).
    """
    data = _parse(request, TrendPopularRequest)
    if isinstance(data, AgentResult):
        return data

    async def compute() -> tuple[str, dict[str, Any], Evidence]:
        result = await popular(
            data,
            get_llm(),
            env=os.environ,
            context_id=request.meta.context_id,
            category_cache=get_category_cache(),
            youtube=get_youtube(),
        )
        outcome = "ranked" if result.output.items else "empty"
        return outcome, result.output.model_dump(mode="json"), result.evidence

    return await _stored(request, "trend_popular", data.model_dump(mode="json"), compute)


def get_youtube() -> YouTubeConnector:
    """YouTube Data API 커넥터 (키는 .env). 테스트는 이 함수를 바꿔 끼운다."""
    return YouTubeConnector(os.environ)


async def shorts_stats(request: AgentRequest) -> AgentResult:
    """숏츠 통계 (카테고리별·형식별). 검색은 하루 1번 저장, 조회만 한다(grade read)."""
    data = _parse(request, ShortsStatsRequest)
    if isinstance(data, AgentResult):
        return data

    async def compute() -> tuple[str, dict[str, Any], Evidence]:
        result = await run_shorts_stats(
            data,
            get_youtube(),
            get_llm(),
            env=os.environ,
            context_id=request.meta.context_id,
            category_cache=get_category_cache(),
        )
        return result.output.status, result.output.model_dump(mode="json"), result.evidence

    return await _stored(request, "shorts_stats", data.model_dump(mode="json"), compute)


async def trend_memes(request: AgentRequest) -> AgentResult:
    """요즘 유행·밈 (여러 채널에서 같이 늘어난 해시태그·구절). 조회만 한다(grade read).

    수집기가 미리 계산해 둔 결과를 읽는다. 없을 때만 지금 계산하고 저장한다(`_stored`).
    """
    from ax_contracts.schemas.data import TrendMemesInput
    from data_agent.skills.trend_memes import trend_memes as run_trend_memes

    data = _parse(request, TrendMemesInput)
    if isinstance(data, AgentResult):
        return data

    async def catalog() -> Any:
        from data_agent.skills.product_link import read_catalog

        return await read_catalog(get_catalog())

    async def compute() -> tuple[str, dict[str, Any], Evidence]:
        result = await run_trend_memes(
            data, get_llm(), env=os.environ, connector=get_trend_connector(),
            context_id=request.meta.context_id, category_cache=get_category_cache(),
            seed_provider=_profile_seeds(request.meta.context_id), catalog_provider=catalog,
            search=get_search_connector(), searchad=get_searchad_connector(),
            instagram=get_instagram_graph(),
        )  # fmt: skip
        return result.output.status, result.output.model_dump(mode="json"), result.evidence

    return await _stored(request, "trend_memes", data.model_dump(mode="json"), compute)


def get_search_connector() -> Any:
    """NAVER API HUB 블로그·카페·뉴스 검색. 테스트는 이 함수를 바꿔 끼운다."""
    from data_agent.connectors.naver_search import NaverSearchConnector

    return NaverSearchConnector(os.environ)


def get_searchad_connector() -> Any:
    """네이버 검색광고 키워드 도구. 테스트는 이 함수를 바꿔 끼운다."""
    from data_agent.connectors.naver_searchad import NaverSearchAdConnector

    return NaverSearchAdConnector(os.environ)


def get_instagram_graph() -> Any:
    """Instagram Graph API (GET만). 테스트는 이 함수를 바꿔 끼운다."""
    from data_agent.connectors.instagram_graph import InstagramGraph

    return InstagramGraph(os.environ)


async def instagram_audio(request: AgentRequest) -> AgentResult:
    """인스타 인기 오디오 (수집기가 하루 1번 받은 목록 + 순위 변화). 조회만(grade read)."""
    from ax_contracts.schemas.data import InstagramAudioInput
    from data_agent.skills import instagram

    data = _parse(request, InstagramAudioInput)
    if isinstance(data, AgentResult):
        return data

    async def compute() -> tuple[str, dict[str, Any], Evidence]:
        from datetime import UTC, datetime

        from data_agent.skills import instagram_why

        result = instagram.instagram_audio(data, env=os.environ)
        # "왜 뜨나" 근거 (순위·유튜브 쇼츠·네이버 상위 5곡, 결론 문장 없음)
        await instagram_why.audio_why(result.output, os.environ, datetime.now(UTC),
                                      connector=get_trend_connector())  # fmt: skip
        return result.output.status, result.output.model_dump(mode="json"), result.evidence

    return await _stored(request, "instagram_audio", data.model_dump(mode="json"), compute)


async def instagram_radar(request: AgentRequest) -> AgentResult:
    """인스타 레이더 (벤치마크 계정의 터진 게시물 묶음). 조회만(grade read)."""
    from ax_contracts.schemas.data import InstagramRadarInput
    from data_agent.skills import instagram

    data = _parse(request, InstagramRadarInput)
    if isinstance(data, AgentResult):
        return data

    async def compute() -> tuple[str, dict[str, Any], Evidence]:
        result = await instagram.instagram_radar(
            get_llm(), env=os.environ, category_cache=get_category_cache(),
            context_id=request.meta.context_id, connector=get_trend_connector(),
        )  # fmt: skip
        return result.output.status, result.output.model_dump(mode="json"), result.evidence

    # 레이더는 묶음으로 나눠 모으고 한 바퀴를 다 돌면 판정을 바꾼다. 캐시 키에 다 돈 바퀴를 넣어
    # 바퀴마다 새로 계산한다 (다른 skill의 캐시 키는 그대로)
    from data_agent import instagram_store as ig_store

    cycle = ig_store.radar_cycle(ig_store.path_of(os.environ, ig_store.RADAR_ENV))
    payload = {**data.model_dump(mode="json"), "radar_cycle": cycle}
    return await _stored(request, "instagram_radar", payload, compute)


async def instagram_memo_list(request: AgentRequest) -> AgentResult:
    """인스타 트렌드 메모 목록 (수동 입력). 조회만(grade read)."""
    from ax_contracts.schemas.data import InstagramMemoListInput
    from data_agent.skills import instagram

    data = _parse(request, InstagramMemoListInput)
    if isinstance(data, AgentResult):
        return data
    out = instagram.memo_list(data, env=os.environ)
    note = f"메모 {len(out.items)}개"
    evidence = Evidence(queries=["ig_memo.db"], data_summary=note, collected_at=datetime.now(UTC))
    return _result(request, TaskStatus.COMPLETED, output=out.model_dump(mode="json"),
                   evidence=evidence)  # fmt: skip


def get_instagram_memo_gate():  # noqa: ANN201 - 테스트가 바꿔 끼우는 자리
    """data 자신의 safety 관문 (`execute`, 액션 add_instagram_memo)."""
    from ax_agent_template.execute import execute

    return execute


async def instagram_memo_add(request: AgentRequest) -> AgentResult:
    """인스타 트렌드 메모 하나 저장 (grade A, execute 먼저). 등록·설정 전에는 거절."""
    from ax_contracts.schemas.data import InstagramMemoAddInput
    from data_agent.skills import instagram

    data = _parse(request, InstagramMemoAddInput)
    if isinstance(data, AgentResult):
        return data
    tenant = sales_tenant(data.tenant_id, request.meta.tenant_id)
    if tenant is None:
        return _result(request, TaskStatus.FAILED, outcome="invalid_input")
    data = data.model_copy(update={"tenant_id": tenant})
    out = await instagram.memo_add(data, request.meta, env=os.environ,
                                   gate=get_instagram_memo_gate())  # fmt: skip
    status = TaskStatus.COMPLETED if out.outcome == "added" else TaskStatus.REJECTED
    return _result(request, status, outcome=out.outcome, output=out.model_dump(mode="json"),
                   evidence=Evidence(queries=["ig_memo.db"], data_summary=out.reason or "메모 추가",
                                     collected_at=datetime.now(UTC)))  # fmt: skip


# ---- 트렌드 분석 의뢰 보고서 (trend_report_*). 보고서 기록은 분석 결과 보관이라 execute() 안 씀
_TREND_REPORTS: Any = None


def get_shopping_connector() -> Any:
    """네이버 쇼핑인사이트 (트렌드 분석 의뢰용 호출자 이름). 테스트는 이 함수를 바꿔 끼운다."""
    from data_agent.connectors.naver_shopping import NaverShoppingConnector

    return NaverShoppingConnector(os.environ, caller="trend_report")


def _report_youtube() -> Any:
    """보고서 대상층 추가 쇼츠 검색용 YouTube (키가 없으면 None: 검색하지 않는다)."""
    from data_agent.connectors.youtube import KEY_ENV, YouTubeConnector

    return YouTubeConnector(os.environ, caller="trend_report") if os.environ.get(KEY_ENV) else None


def _trend_report_deps() -> Any:
    from data_agent import keyword_pool
    from data_agent.skills.trend_report import Deps

    pool = os.environ.get(keyword_pool.DB_ENV) or keyword_pool.DEFAULT_DB
    return Deps(env=os.environ, llm=get_llm(), graph=get_instagram_graph(),
                search=get_trend_connector(), shopping=get_shopping_connector(),
                memes=lambda: RESPONSES.latest("trend_memes"),
                radar=lambda: RESPONSES.latest("instagram_radar"),
                scan=lambda: RESPONSES.latest("keyword_trend"),
                youtube=_report_youtube(), category_cache=get_category_cache(),
                searchad=get_searchad_connector(), pool_path=pool,
                company=_trend_report_company, theme_inputs=_trend_report_theme_inputs)  # fmt: skip


async def _trend_report_theme_inputs() -> tuple[list[str], list[str], list[str]]:
    """주제 후보 재료: 저장된 레이더·YouTube 인기(응답 캐시)와 회사 상품명. 새로 부르지 않는다."""
    from data_agent.skills.product_link import read_catalog
    from data_agent.skills.trend_report_theme import theme_sources

    radar, youtube = theme_sources(RESPONSES.latest("instagram_radar"),
                                   RESPONSES.latest("trend_popular"),
                                   RESPONSES.latest("video_explorer"))  # fmt: skip
    catalog = await read_catalog(get_catalog())
    return radar, youtube, [p.name for p in catalog.products]


async def _trend_report_company(brief: Any, request_text: str | None,
                                note: Any) -> tuple[Any, int, int]:  # fmt: skip
    """연결된 회사로 보고서 빈칸 채우기 (같은 data 프로세스 안 함수, A2A 아님).

    프로필은 저장분(카탈로그·소개 해시가 같으면 LLM 안 부름), 판매 집단 순위는 판매 저장소,
    키워드 풀은 최신 날, 경쟁사는 company_accounts(30일 재사용, 확인 전이면 찾음)."""
    from ax_contracts.schemas.data import DomainProfileRequest
    from data_agent import keyword_pool
    from data_agent.skills import company_accounts as ca
    from data_agent.skills import trend_report_company as trc
    from data_agent.skills.domain_profile import make_profile
    from data_agent.skills.product_link import read_catalog

    env = os.environ

    async def profile() -> Any:
        got = await make_profile(DomainProfileRequest(), get_llm(), env=env,
                                 catalog=await read_catalog(get_catalog()))  # fmt: skip
        return got.output

    async def favorites(b: Any) -> tuple[list[str], str | None]:
        cat = metric_catalog.current()
        attributes = list(getattr(cat.sales, "attributes", []) or []) if cat.sales else []
        filters = trc.target_filters(attributes, b.target_gender, b.target_ages)
        if not filters:
            return [], "타깃 성별·나이가 없거나 판매 기록 속성과 맞지 않음"
        labels: list[str] = []
        reasons: list[str] = []
        now = datetime.now(UTC)
        from data_agent.sales_collect import request_tenant

        tenant = request_tenant(env)  # 판매 수집기와 같은 회사 id (다른 회사는 그 회사 id)
        for f in filters:
            got = await asyncio.to_thread(sales_reads.segment_favorites, get_sales_store(),
                                          tenant, f, "90d", 10, cat, now)  # fmt: skip
            out = got.value
            if out.status == "insufficient":
                reasons += out.insufficient_reasons or ["판매 기록이 모자람"]
                continue
            labels += [i.label for i in out.internal if i.kind in ("genre", "category")]
        return labels, ("; ".join(dict.fromkeys(reasons)) if not labels and reasons else None)

    async def pool_words() -> list[str]:
        _, rows = keyword_pool.latest(env.get(keyword_pool.DB_ENV) or keyword_pool.DEFAULT_DB)
        return [r.keyword for r in rows[:20]]

    async def accounts(p: Any, on_note: Any) -> Any:
        store = ca.AccountStore(env.get(ca.DB_ENV) or ca.DEFAULT_DB)
        try:
            tenant, key = ca.tenant_key(p)
            if store.fresh(tenant, key, datetime.now(UTC)) is None and on_note is not None:
                got = on_note("회사 경쟁사 찾는 중")
                if asyncio.iscoroutine(got):
                    await got
            return await ca.find(p, get_llm(), get_instagram_graph(), env=env, store=store)
        finally:
            store.close()

    return await trc.gather(brief, request_text, note, env=env, profile_fn=profile,
                            favorites_fn=favorites, pool_fn=pool_words,
                            accounts_fn=accounts)  # fmt: skip


def get_trend_reports() -> Any:
    """보고서 실행기 (처음 부를 때 `DATA_TREND_REPORT_DB`를 열고, 남은 대기·진행을 중단됨으로)."""
    global _TREND_REPORTS
    if _TREND_REPORTS is None:
        from data_agent.trend_report_runner import TrendReportService
        from data_agent.trend_report_store import TrendReportStore, path_from

        # 대화 카드로 넣은 의뢰는 그 대화(data_chat 저장소)에 진행·완료 메시지를 붙인다
        _TREND_REPORTS = TrendReportService(TrendReportStore(path_from(os.environ)),
                                            _trend_report_deps,
                                            chat=lambda: get_chat().store)  # fmt: skip
    return _TREND_REPORTS


async def trend_report_create(request: AgentRequest) -> AgentResult:
    """트렌드 분석 의뢰 넣기 (폼 값 또는 의뢰문). 바로 report_id를 주고 뒤에서 만든다."""
    from ax_contracts.schemas.data import TrendReportInput

    data = _parse(request, TrendReportInput)
    if isinstance(data, AgentResult):
        return data
    service = get_trend_reports()
    if data.caller == "orchestrator":
        # 총괄 긴 작업(15번): WORKING + task_id(요청마다 새로) + 예상 소요. 진행·완료는 알림으로,
        # 보고서 번호는 완료 output의 report_id로 넘긴다
        from ax_agent_template.async_task import accepted, new_task_id

        task_id = new_task_id()
        out = await service.create(data, request.meta.context_id, waiter=(request, task_id))
        return accepted(request, task_id, expected_seconds=service.expected_seconds(out.report_id))
    out = await service.create(data, request.meta.context_id)
    summary = f"트렌드 분석 의뢰 {out.report_id} ({'저장본' if out.reused else '새로'})"
    return _result(request, TaskStatus.COMPLETED, outcome=out.status,
                   output=out.model_dump(mode="json"),
                   evidence=Evidence(queries=["trend_reports.db"], data_summary=summary,
                                     collected_at=datetime.now(UTC)))  # fmt: skip


async def trend_report_get(request: AgentRequest) -> AgentResult:
    """보고서 하나 (상태·섹션별 진행·결과)."""
    from ax_contracts.schemas.data import TrendReportRef

    data = _parse(request, TrendReportRef)
    if isinstance(data, AgentResult):
        return data
    report = get_trend_reports().get(data.report_id)
    if report is None:
        return _result(request, TaskStatus.FAILED, outcome="not_found",
                       output={"report_id": data.report_id})  # fmt: skip
    return _result(request, TaskStatus.COMPLETED, outcome=report.status,
                   output=report.model_dump(mode="json"),
                   evidence=Evidence(queries=["trend_reports.db"],
                                     data_summary=f"트렌드 분석 보고서 {report.report_id}",
                                     collected_at=datetime.now(UTC)))  # fmt: skip


async def trend_report_insight(request: AgentRequest) -> AgentResult:
    """보고서 → 기획 receive_insight 입력 그대로 (grade read, LLM 없음, 같은 보고서면 같은 결과).

    총괄 plan ②: 번호(report_id)만 받아 꺼낸다. 없거나 아직 만드는 중이면 insight null + 이유.
    """
    from ax_contracts.schemas.data import TrendReportInsightInput, TrendReportInsightOutput
    from data_agent.skills.trend_report_insight import build_insight

    data = _parse(request, TrendReportInsightInput)
    if isinstance(data, AgentResult):
        return data
    insight, why = build_insight(get_trend_reports().get(data.report_id))
    if insight is not None and not insight.past:
        # 지난번 의뢰 영상 결과 (기획에 보낸 7일 성과, 최근 3개). 못 읽어도 인사이트는 그대로
        from data_agent.request_result import past_of

        try:
            insight.past = past_of(os.environ)
        except Exception as error:  # noqa: BLE001 - 지난번 결과는 덧붙임일 뿐
            import logging

            logging.getLogger(__name__).warning("지난번 의뢰 영상 결과를 읽지 못함 (%s)",
                                                type(error).__name__)  # fmt: skip
    out = TrendReportInsightOutput(report_id=data.report_id, insight=insight, reason=why)
    summary = (f"트렌드 분석 보고서 {data.report_id} → 기획 입력 (근거 {len(insight.facts)}개)"
               if insight else f"트렌드 분석 보고서 {data.report_id}: {why}")  # fmt: skip
    return _result(request, TaskStatus.COMPLETED, outcome="ready" if insight else "not_ready",
                   output=out.model_dump(mode="json"),
                   evidence=Evidence(queries=["trend_reports.db"], data_summary=summary,
                                     collected_at=datetime.now(UTC),
                                     ref_ids=[f"trend_report:{data.report_id}"]))  # fmt: skip


def get_trend_report_sender():  # noqa: ANN201 - 테스트가 바꿔 끼우는 자리
    """기획 receive_insight를 부르는 A2A 함수. 기본은 `call_agent`."""
    return call_agent


def get_trend_report_gate():  # noqa: ANN201 - 테스트가 바꿔 끼우는 자리
    """data 자신의 safety 관문 (`execute`)."""
    from ax_agent_template.execute import execute

    return execute


async def trend_report_handoff(request: AgentRequest) -> AgentResult:
    """보고서 인사이트를 기획 receive_insight로.

    grade A, data 자신의 execute("send_trend_report_insight")를 먼저 거친다."""
    from ax_contracts.schemas.data import TrendReportHandoffInput
    from data_agent.skills.trend_report_handoff import handoff

    data = _parse(request, TrendReportHandoffInput)
    if isinstance(data, AgentResult):
        return data
    now = datetime.now(UTC)
    got = await handoff(get_trend_reports(), data.report_id, request.meta, now,
                        send=get_trend_report_sender(), gate=get_trend_report_gate())  # fmt: skip
    out = got.output
    summary = (f"트렌드 분석 보고서 {data.report_id} → 기획 {out.outcome}"
               + (f" ({out.proposal_id})" if out.proposal_id else "")
               + (f": {out.reason}" if out.reason else ""))  # fmt: skip
    return _result(request, got.status, outcome=got.outcome, output=out.model_dump(mode="json"),
                   evidence=Evidence(queries=["trend_reports.db", "planning.receive_insight"],
                                     data_summary=summary, collected_at=now,
                                     ref_ids=[f"trend_report:{data.report_id}"]
                                     + ([f"proposal:{out.proposal_id}"]
                                        if out.proposal_id else [])))  # fmt: skip


async def trend_report_list(request: AgentRequest) -> AgentResult:
    """최근 보고서 목록."""
    from ax_contracts.schemas.data import TrendReportListInput, TrendReportListOutput

    data = _parse(request, TrendReportListInput)
    if isinstance(data, AgentResult):
        return data
    out = TrendReportListOutput(items=get_trend_reports().list(data.limit))
    return _result(request, TaskStatus.COMPLETED, outcome="listed",
                   output=out.model_dump(mode="json"),
                   evidence=Evidence(queries=["trend_reports.db"],
                                     data_summary=f"트렌드 분석 보고서 {len(out.items)}개",
                                     collected_at=datetime.now(UTC)))  # fmt: skip


async def keyword_trend(request: AgentRequest) -> AgentResult:
    """검색 트렌드 · 도서 분야 (급상승·AI 요약·새 키워드·시즌). 조회만 한다(grade read).

    수집기가 미리 계산해 둔 결과를 읽는다. 없을 때만 지금 계산하고 저장한다(`_stored`).
    """
    from ax_contracts.schemas.data import KeywordTrendInput
    from data_agent.skills.keyword_trend import keyword_trend as run_keyword_trend

    data = _parse(request, KeywordTrendInput)
    if isinstance(data, AgentResult):
        return data

    async def catalog() -> Any:
        from data_agent.skills.product_link import read_catalog

        return await read_catalog(get_catalog())

    async def compute() -> tuple[str, dict[str, Any], Evidence]:
        searchad = get_searchad_connector()
        result = await run_keyword_trend(
            data, get_llm(), env=os.environ, connector=get_trend_connector(),
            search=get_search_connector(), searchad_configured=searchad.configured,
            catalog_provider=catalog, category_cache=get_category_cache(),
            explain_cache=EXPLAINED,
            # 급상승 후보 출처 youtube·google: trend_candidates 최신 저장분 (다시 계산하지 않음)
            candidates=RESPONSES.latest("trend_candidates"),
        )  # fmt: skip
        return result.output.status, result.output.model_dump(mode="json"), result.evidence

    return await _stored(request, "keyword_trend", data.model_dump(mode="json"), compute)


async def video_explorer(request: AgentRequest) -> AgentResult:
    """영상 탐색 (카테고리 × 기간 × 길이). 수집기가 미리 계산하고 요청은 읽기·정렬만 (grade read).

    수집기(`trend_precompute`)의 요청이거나 저장분이 없을 때만 계산한다.
    """
    from ax_contracts.schemas.data import VideoExplorerRequest
    from data_agent.skills import video_explorer as ve
    from data_agent.trend_precompute import CONTEXT_ID as PRECOMPUTE

    data = _parse(request, VideoExplorerRequest)
    if isinstance(data, AgentResult):
        return data
    env = os.environ
    store = ve.ExplorerStore(env.get(ve.DB_ENV) or ve.DEFAULT_DB)
    try:
        payload = store.result()
        if payload is None or request.meta.context_id == PRECOMPUTE:
            with llm_failure.scope():  # LLM이 실패하면 결과를 저장하지 않는다 (compute 안에서 봄)
                payload = await ve.compute(
                    env, youtube=get_youtube(), llm=get_llm(), store=store,
                    cache=get_category_cache(), terms=_explorer_terms(request.meta.context_id),
                    context_id=request.meta.context_id,
                )  # fmt: skip
        out, evidence = ve.view(payload, data, env=env, store=store)
    finally:
        store.close()
    return _result(request, TaskStatus.COMPLETED, outcome=out.status,
                   output=out.model_dump(mode="json"), evidence=evidence)  # fmt: skip


def _explorer_terms(context_id: str | None):  # noqa: ANN202
    """영상 탐색 보충 검색어: 칸마다 지금 인기 주제 이름 앞 N개(사람 이름 제외).

    씨앗 칸(교육·책)은 도메인 프로필 씨앗.
    """
    from data_agent.skills import video_explorer as ve

    async def provide() -> dict[str, str]:
        config = ve.load_config(os.environ)
        out: dict[str, str] = {}
        try:
            pop = await popular(
                TrendPopularRequest(), get_llm(), env=os.environ, context_id=context_id,
                category_cache=get_category_cache(), youtube=get_youtube(),
            )  # fmt: skip
            for cat in config.categories:
                names = [i.keyword for i in sorted(pop.output.items, key=lambda i: i.rank)
                         if i.topic_category == cat and i.is_person is not True]  # fmt: skip
                if names:
                    out[cat] = "|".join(names[: config.query_topics])
        except Exception:  # 지금 인기를 못 읽으면 그 칸은 YouTube 카테고리로 찾는다
            pass
        if config.seed_categories:
            try:
                seeds, _ = await _profile_seeds(context_id)()
            except Exception:
                seeds = []
            for cat in config.seed_categories:
                if seeds:
                    out[cat] = "|".join(seeds[: config.query_topics])
        return out

    return provide


async def promo_concepts(request: AgentRequest) -> AgentResult:
    """홍보 영상 기획안 3~5개 (하루 캐시, 기획안 기록만 남김). 상태를 바꾸지 않는다(grade read)."""
    data = _parse(request, PromoConceptsRequest)
    if isinstance(data, AgentResult):
        return data
    with llm_failure.scope():  # LLM이 실패하면 오늘 기획안을 저장하지 않는다 (make_concepts가 봄)
        result = await make_concepts(
            data,
            get_trend_connector(),
            get_llm(),
            env=os.environ,
            catalog=get_catalog(),
            context_id=request.meta.context_id,
            category_cache=get_category_cache(),
            youtube=get_youtube(),
        )
    return _result(
        request,
        TaskStatus.COMPLETED,
        outcome="drafted" if result.output.concepts else "empty",
        output=result.output.model_dump(mode="json"),
        evidence=result.evidence,
    )


async def _season_keywords(env: Mapping[str, str], limit: int) -> list[str]:
    """시즌 키워드: 오늘 만든 기획안의 시즌 확인에서 기준을 넘은 것, 없으면 카탈로그에서 코드로."""
    from data_agent.skills import promo_concepts as promo
    from data_agent.skills.product_link import read_catalog

    if limit <= 0:
        return []
    config = promo.load_config(env)
    store = promo.PromoStore(env.get(promo.DB_ENV) or promo.DEFAULT_DB)
    try:
        hit = store.latest(promo._today(datetime.now(UTC)))
    finally:
        store.close()
    if hit is not None:
        passed = [
            c.keyword for c in hit.season_checks
            if c.status == "known" and max(c.same_month_ratio or 0, c.next_month_ratio or 0)
            >= config.season_min_ratio
        ]  # fmt: skip
        if passed:
            return passed[:limit]
    shop = await read_catalog(get_catalog())
    return [k for k, _ in promo.season_keywords(shop.products, shop.categories, limit)]


async def trend_age(request: AgentRequest) -> AgentResult:
    """연령대별 상승 (네이버 연령대별 조회, 하루 상한·캐시). 상태를 바꾸지 않는다(grade read)."""
    from data_agent.skills.trend_age import load_config as load_age_config

    data = _parse(request, TrendAgeRequest)
    if isinstance(data, AgentResult):
        return data
    config = load_age_config(os.environ)
    popular_items: list[tuple[str, list[str]]] = []
    season: list[str] = []
    if not data.keywords:
        popular_items = await popular_targets(
            get_llm(), os.environ, datetime.now(UTC), config.popular_topics * 2,
            category_cache=get_category_cache(),
        )  # fmt: skip
        season = await _season_keywords(os.environ, config.season_topics)
    result = await run_trend_age(
        data, get_trend_connector(), env=os.environ, popular_items=popular_items,
        season_keywords=season, caller="trend_age",
    )  # fmt: skip
    return _result(
        request,
        TaskStatus.COMPLETED,
        outcome=result.output.status,
        output=result.output.model_dump(mode="json"),
        evidence=result.evidence,
    )


def cand_aliases(env: Mapping[str, str]) -> dict[str, tuple[str, ...]]:
    """회사 별칭 표 `[candidates.aliases]` (대표 이름 = 별칭들)."""
    from data_agent.skills import trend_candidates as cand_mod

    return dict(cand_mod.load_config(env).aliases)


def cand_same_targets(env: Mapping[str, str]) -> dict[str, tuple[str, ...]]:
    """같은 대상 표 (예시 아이디어 유행 ↔ 브리프 주제 맞추기): 최근 급상승 후보 계산의 자동 묶기
    (#383, 같은 영상 동시 출현 + 일별 값 상관) + 사람 덮어쓰기 `[candidates.same_target]`."""
    from data_agent.skills import trend_candidates as cand_mod

    stored = RESPONSES.latest("trend_candidates")  # [outcome, output, evidence]
    output = stored[1] if isinstance(stored, list) and len(stored) > 1 else None
    out = cand_mod.auto_same_targets(output if isinstance(output, dict) else None)
    for head, names in cand_mod.load_config(env).same_targets.items():
        out[head] = tuple(dict.fromkeys([*out.get(head, ()), *names]))
    return out


async def _with_past(brief: Any, env: Any) -> dict:
    """브리프 응답에 인사이트마다 "지난번 결과"(past_results)를 붙인다 (판정·순서는 그대로).

    캠페인 성과 결과는 campaign_result 그대로 (10분 캐시). 읽지 못해도 브리프는 준다 (빈 목록).
    """
    from data_agent.past_results import attach_past, campaign_results

    try:
        connector = get_campaign_connector()
    except NotImplementedError:
        connector = None
    try:
        results = await campaign_results(env, connector, _stored_shorts())
    except Exception as error:  # 쇼핑몰·저장분을 못 읽어도 브리프는 준다
        import logging

        logging.getLogger(__name__).warning("지난번 결과를 붙이지 못함 (%s)",
                                            type(error).__name__)  # fmt: skip
        results = []
    return attach_past(brief, results).model_dump(mode="json")


async def trend_insight_brief(request: AgentRequest) -> AgentResult:
    """기획에 넘기는 인사이트 3~7개 (기존 skill 결과를 코드로 묶음, 하루 캐시). grade read.

    재료(지금 인기·숏츠·분류·한 줄)를 만드는 중 LLM 호출이 실패하면 그날 브리프를 저장하지 않는다
    (`llm_failure`, make_brief가 저장 전에 본다). 다음 요청이 다시 만든다.
    """
    with llm_failure.scope():
        return await _trend_insight_brief(request)


async def _trend_insight_brief(request: AgentRequest) -> AgentResult:
    from data_agent import brief_versions as bv
    from data_agent.skills.trend_insight_brief import cached_brief

    data = _parse(request, TrendInsightBriefRequest)
    if isinstance(data, AgentResult):
        return data
    env = os.environ
    if data.action == "status":  # 진행 상태만 (화면이 2초마다): 저장분만 읽고 본문은 비운다
        out = bv.decorate(_stored_brief(env), env).model_copy(update={
            "insights": [], "opportunities": [], "facts": [], "reason": "진행 상태만"})  # fmt: skip
        return _result(request, TaskStatus.COMPLETED, outcome="status",
                       output=out.model_dump(mode="json"))  # fmt: skip
    if data.action == "regenerate_start":
        return await _brief_regenerate(request, data, env)
    if data.version is not None:  # 오늘 특정 판 (없는 번호면 최신)
        out = bv.decorate(_stored_brief(env), env, version=data.version)
        output = await _with_past(out, env)
        output["llm_status"] = llm_halt.status(env).model_dump(mode="json")
        return _result(request, TaskStatus.COMPLETED, outcome=out.status, output=output)
    # 오늘 저장된 브리프(최신 판)가 있으면 재료(지금 인기·숏츠·상품)를 계산하지 않고 바로 준다
    if (hit := cached_brief(data, env)) is not None:
        note_cache("hit")
        output = await _with_past(bv.decorate(hit.output, env), env)
        output["llm_status"] = llm_halt.status(env).model_dump(mode="json")  # 응답 시점 상태
        return _result(request, TaskStatus.COMPLETED, outcome=hit.output.status, output=output,
                       evidence=hit.evidence)  # fmt: skip
    result = await _build_brief(request, data, env)
    output = await _with_past(bv.decorate(result.output, env), env)
    output["llm_status"] = llm_halt.status(env).model_dump(mode="json")  # 응답 시점 상태
    return _result(
        request,
        TaskStatus.COMPLETED,
        outcome=result.output.status,
        output=output,
        evidence=result.evidence,
    )


def _stored_brief(env: Mapping[str, str]) -> TrendInsightBriefOutput:
    """오늘 저장된 최신 판 (계산하지 않음). 없으면 빈 브리프."""
    from data_agent.skills import trend_insight_brief as tib

    now = datetime.now(UTC)
    day, rules = tib.today_kst(now), tib.rules_version(tib.load_config(env))
    store = tib.BriefStore(env.get(tib.DB_ENV) or tib.DEFAULT_DB)
    try:
        hit = store.get(day, rules, now)
    finally:
        store.close()
    return hit or tib.empty(day, rules, now, "오늘 만든 브리프가 아직 없음")


async def _brief_regenerate(
    request: AgentRequest, data: TrendInsightBriefRequest, env: Mapping[str, str]
) -> AgentResult:
    """다시 추천 시작: 막히면 blocked(이유), 아니면 바로 started.

    만들기는 data 서버 안 백그라운드 (A2A 시간 제한에 안 걸림)."""
    from data_agent import brief_versions as bv

    context_id = f"ctx_brief_regen_{uuid.uuid4().hex[:12]}"

    async def build(ctx: bv.BuildContext) -> None:
        meta = request.meta.model_copy(update={"context_id": context_id})
        again = request.model_copy(update={"meta": meta})
        fresh = data.model_copy(update={"regenerate": True, "action": "read"})
        with llm_failure.scope():
            await _build_brief(again, fresh, env, ctx)

    got = bv.start(env, data.requested_by, build)
    out = bv.decorate(_stored_brief(env), env)
    if got["status"] == "blocked":
        out = out.model_copy(update={"regen_blocked": BriefRegenBlocked(**got["blocked"])})
    return _result(request, TaskStatus.COMPLETED, outcome=got["status"],
                   output=out.model_dump(mode="json"))  # fmt: skip


async def _build_brief(
    request: AgentRequest, data: TrendInsightBriefRequest, env: Mapping[str, str],
    build: Any = None,
) -> Any:  # fmt: skip
    """재료(지금 인기·급상승·숏츠·상품·연령대·기회 카드)를 모아 브리프를 만든다 (`make_brief`).

    `build`가 있으면 다시 추천 작업(잠금을 가진 채로), 없으면 자동 판."""
    from data_agent.skills import promo_concepts as promo
    from data_agent.skills.product_link import read_catalog
    from data_agent.skills.trend_insight_brief import make_brief
    from data_agent.skills.trend_popular import popular
    from data_agent.today_board import BOARD

    llm = get_llm()
    popular_out = None
    popular_why: str | None = None
    try:
        pop = await popular(
            TrendPopularRequest(), llm, env=env, context_id=request.meta.context_id,
            category_cache=get_category_cache(), youtube=get_youtube(),
        )  # fmt: skip
        popular_out = pop.output
        popular_why = pop.output.empty_reason
    except Exception as error:  # 지금 인기를 못 읽어도 급상승만으로 묶는다
        popular_why = f"지금 인기를 읽지 못함 ({type(error).__name__})"
    rising = [v for n in BOARD.rising_names() if (v := BOARD.verdict([n])) is not None]
    store = promo.PromoStore(env.get(promo.DB_ENV) or promo.DEFAULT_DB)
    try:
        promo_out = store.latest(promo._today(datetime.now(UTC)))
    finally:
        store.close()
    catalog = await read_catalog(get_catalog())
    # 도메인 프로필 경고로 씨앗에서 뺀 상품군 (저장된 프로필 재사용): 회사 관련·상품 연결에서도 뺀다
    try:
        from ax_contracts.schemas.data import DomainProfileRequest
        from data_agent.skills.domain_profile import make_profile
        from data_agent.skills.trend_insight_brief import warned_of

        prof = await make_profile(DomainProfileRequest(), llm, env=env, catalog=catalog,
                                  context_id=request.meta.context_id)  # fmt: skip
        warned = warned_of(prof.output, catalog)
    except Exception:  # 프로필을 못 읽으면 빼지 않는다 (경고는 프로필 화면에 그대로)
        warned = None
    shorts_out = None
    try:  # 숏츠 형식 값은 숏츠 통계와 같은 시점 (검색은 하루 1번 저장 재사용)
        shorts_out = (
            await run_shorts_stats(
                ShortsStatsRequest(), get_youtube(), llm, env=env,
                context_id=request.meta.context_id, category_cache=get_category_cache(),
            )
        ).output  # fmt: skip
    except Exception:  # 숏츠 통계를 못 받아도 브리프는 만든다 (형식 칸만 비움)
        shorts_out = None

    async def ages(keywords: list[str]) -> TrendAgeOutput:
        result = await run_trend_age(
            TrendAgeRequest(keywords=keywords[:30]),
            get_trend_connector(),
            env=env,
            caller="trend_insight_brief",
        )
        return result.output

    async def opportunities():  # noqa: ANN202
        return await _opportunities(request.meta.context_id, shorts_out, ages)

    def video_info(ids: list[str]):  # noqa: ANN202
        from data_agent.evidence_videos import stored_info

        return stored_info(env, datetime.now(UTC), ids)

    async def reactions(ids: list[str]):  # noqa: ANN202 - 연결 상품의 고객 반응 (고객지원)
        from data_agent.clients import customer_reaction

        return await customer_reaction.read(ids, request.meta, send=get_reaction_sender())

    return await make_brief(
        data, llm, env=env, popular=popular_out, popular_reason=popular_why, rising=rising,
        age_fn=ages, promo=promo_out, catalog=catalog, aliases=cand_aliases(env),
        category_cache=get_category_cache(), shorts=shorts_out,
        context_id=request.meta.context_id, opportunities_fn=opportunities,
        video_info=video_info, warned=warned, same_targets=cand_same_targets(env), build=build,
        reaction_fn=reactions,
    )  # fmt: skip


async def content_recommend(request: AgentRequest) -> AgentResult:
    """영상 소재 추천 (콘텐츠 루프 2단계). 조회만 하고 상태를 바꾸지 않는다(grade read)."""
    data = _parse(request, ContentRecommendRequest)
    if isinstance(data, AgentResult):
        return data
    result = await recommend(
        data,
        get_trend_connector(),
        get_llm(),
        env=os.environ,
        context_id=request.meta.context_id,
        catalog=get_catalog(),
        category_cache=get_category_cache(),
        seed_provider=_profile_seeds(request.meta.context_id),
    )
    return _result(
        request,
        TaskStatus.COMPLETED,
        outcome="recommended" if result.output.items else "empty",
        output=result.output.model_dump(mode="json"),
        evidence=result.evidence,
        fallback=result.fallback,
    )


async def domain_profile(request: AgentRequest) -> AgentResult:
    """도메인 프로필 (회사 소개 + 카탈로그 → 업종·상품군·고객 축·질문·씨앗 키워드). grade read."""
    from ax_contracts.schemas.data import DomainProfileRequest
    from data_agent.skills.domain_profile import make_profile
    from data_agent.skills.product_link import read_catalog

    data = _parse(request, DomainProfileRequest)
    if isinstance(data, AgentResult):
        return data
    result = await make_profile(
        data, get_llm(), env=os.environ, catalog=await read_catalog(get_catalog()),
        context_id=request.meta.context_id,
    )  # fmt: skip
    return _result(
        request,
        TaskStatus.COMPLETED,
        outcome=result.output.status,
        output=result.output.model_dump(mode="json"),
        evidence=result.evidence,
    )


async def data_sources(request: AgentRequest) -> AgentResult:
    """데이터 출처 목록 (능력·상태·승인). 확인이 필요한 출처만 처음 한 번 부른다. grade read."""
    from ax_contracts.schemas.data import DataSourcesRequest
    from data_agent.skills.data_sources import list_sources

    data = _parse(request, DataSourcesRequest)
    if isinstance(data, AgentResult):
        return data
    from data_agent.sales_collect import request_tenant

    # 요청 회사의 판매 저장소 tenant (캣북스 = 수집기와 같은 값, 다른 회사 = 그 회사 id, 11/26)
    tenant = request_tenant(os.environ)
    try:
        sync = get_sales_store().sync_state(tenant)
    except Exception:  # noqa: BLE001 - 판매 저장소를 못 읽어도 출처 목록은 보여 준다
        sync = None
    result = await list_sources(os.environ, recheck=data.recheck, tenant_id=tenant, sales_sync=sync)
    return _result(
        request,
        TaskStatus.COMPLETED,
        outcome="known",
        output=result.output.model_dump(mode="json"),
        evidence=result.evidence,
    )


async def _plan_inputs(context_id: str | None):  # noqa: ANN202
    """수집 계획 재료: 도메인 프로필(저장 재사용)과 출처 목록."""
    from ax_contracts.schemas.data import DomainProfileRequest
    from data_agent.skills.data_sources import list_sources
    from data_agent.skills.domain_profile import make_profile
    from data_agent.skills.product_link import read_catalog

    catalog = await read_catalog(get_catalog())
    profile = await make_profile(
        DomainProfileRequest(), get_llm(), env=os.environ, catalog=catalog, context_id=context_id
    )
    sources = await list_sources(os.environ)
    return catalog, profile.output, sources.output


def _subtopic_pending(profile: object) -> int:
    """오늘 새로 할 하위 주제 숏츠 검색 수 (캐시 밖, 하루 상한 안). 수집 계획 할당량에 넣는다."""
    from data_agent.skills import domain_subtopics as ds

    seeds = [s.keyword for s in getattr(profile, "seed_keywords", [])]
    store = ds.SubtopicStore(os.environ.get(ds.DB_ENV) or ds.DEFAULT_DB)
    try:
        return ds.pending_searches(seeds, store, ds.load_config(os.environ), datetime.now(UTC))
    finally:
        store.close()


def _subtopic_baseline(profile: object) -> tuple[float, int] | None:
    """씨앗 검색 숏츠 전체 조회수 중앙값 (하위 주제 숏츠 적합도의 분모)."""
    from data_agent.skills import domain_subtopics as ds

    seeds = [s.keyword for s in getattr(profile, "seed_keywords", [])]
    store = ds.SubtopicStore(os.environ.get(ds.DB_ENV) or ds.DEFAULT_DB)
    try:
        return ds.baseline(seeds, store, ds.load_config(os.environ), datetime.now(UTC))
    finally:
        store.close()


async def _subtopics(profile: object, context_id: str | None):  # noqa: ANN202
    """하위 주제 넓히기 (씨앗 → 한국 숏츠 검색, 일주일 캐시·하루 상한 → 함께 나온 말 → 축)."""
    from ax_contracts.schemas.data import DomainSubtopicsRequest
    from data_agent.skills.domain_subtopics import make_subtopics
    from data_agent.youtube_store import DB_ENV as YT_DB_ENV
    from data_agent.youtube_store import DEFAULT_DB as YT_DEFAULT_DB
    from data_agent.youtube_store import popular_history

    try:
        history = popular_history(os.environ.get(YT_DB_ENV) or YT_DEFAULT_DB)
    except Exception:  # 쌓인 인기 영상이 없으면 흔한 말 제외만 못 한다
        history = []
    return await make_subtopics(
        DomainSubtopicsRequest(), get_llm(), env=os.environ, profile=profile,
        youtube=get_youtube(), history=history, context_id=context_id,
    )  # fmt: skip


async def domain_subtopics(request: AgentRequest) -> AgentResult:
    """하위 주제 넓히기 (씨앗 키워드 → YouTube 한국 숏츠 → 함께 나오는 말 → 축 분류). grade read."""
    from ax_contracts.schemas.data import DomainSubtopicsRequest

    data = _parse(request, DomainSubtopicsRequest)
    if isinstance(data, AgentResult):
        return data
    _, profile, _ = await _plan_inputs(request.meta.context_id)
    result = await _subtopics(profile, request.meta.context_id)
    return _result(
        request,
        TaskStatus.COMPLETED,
        outcome=result.output.status,
        output=result.output.model_dump(mode="json"),
        evidence=result.evidence,
    )


async def _opportunities(context_id: str | None, shorts: object, ages: object):  # noqa: ANN202
    """기회 가설 카드: 프로필 → 계획(저장 재사용) → 사용 가능·승인 출처만 수집."""
    from ax_contracts.schemas.data import SourcePlanRequest
    from data_agent.skills.domain_opportunity import default_consumption, make_opportunities
    from data_agent.skills.source_plan import make_plan, shopping_verifier
    from data_agent.skills.topic_category import TopicInput, classify_topics
    from data_agent.skills.trend_scan import yesterday_kst

    llm = get_llm()
    catalog, profile, sources = await _plan_inputs(context_id)
    plan = await make_plan(
        SourcePlanRequest(), llm, env=os.environ, profile=profile, sources=sources,
        youtube_categories=get_youtube().video_categories,
        verify_shopping=shopping_verifier(os.environ), context_id=context_id,
        subtopic_pending=_subtopic_pending(profile),
    )  # fmt: skip
    subtopics = (await _subtopics(profile, context_id)).output
    baseline = _subtopic_baseline(profile)

    async def classify(names: list[str]) -> dict[str, str | None]:
        found = await classify_topics(
            [TopicInput(n, ()) for n in names], llm, cache=get_category_cache(),
            context_id=context_id,
        )  # fmt: skip
        return {n: (found[n].category if n in found else None) for n in names}

    end = yesterday_kst()
    return await make_opportunities(
        env=os.environ, llm=llm, profile=profile, plan=plan.output, sources=sources,
        shorts=shorts, catalog_products=catalog.products, classify=classify,
        trend_connector=get_trend_connector(), age_fn=ages,
        consumption_fn=default_consumption(os.environ, end), day=datetime.now(UTC).date(),
        end=end, context_id=context_id, subtopics=subtopics, baseline=baseline,
    )  # fmt: skip


async def source_plan(request: AgentRequest) -> AgentResult:
    """수집 계획 (프로필 + 출처 → LLM이 고르고 코드가 검증, 저장). 수집은 안 함. grade read."""
    from ax_contracts.schemas.data import SourcePlanRequest
    from data_agent.skills.source_plan import make_plan, shopping_verifier

    data = _parse(request, SourcePlanRequest)
    if isinstance(data, AgentResult):
        return data
    _, profile, sources = await _plan_inputs(request.meta.context_id)
    result = await make_plan(
        data, get_llm(), env=os.environ, profile=profile, sources=sources,
        youtube_categories=get_youtube().video_categories,
        verify_shopping=shopping_verifier(os.environ), subtopic_pending=_subtopic_pending(profile),
        context_id=request.meta.context_id,
    )  # fmt: skip
    return _result(
        request,
        TaskStatus.COMPLETED,
        outcome=result.output.status,
        output=result.output.model_dump(mode="json"),
        evidence=result.evidence,
    )


_category_cache: topic_category.CategoryCache | None = None
# 트렌드 감지 탭 계산 결과 저장(`DATA_TREND_RESPONSES_DB` SQLite, 없으면 메모리)과 설명 문장 캐시
RESPONSES = ResponseCache(os.environ.get(RESPONSES_DB_ENV) or None)
EXPLAINED = ExplainCache(path=os.environ.get(EXPLAIN_DB_ENV) or None)


def get_category_cache() -> topic_category.CategoryCache:
    """주제 분류 저장소 (backend/.data, 보관 기간·덮어쓰기 표는 회사 설정). 프로세스에 하나."""
    global _category_cache
    if _category_cache is None:
        _category_cache = topic_category.cache_from_env(os.environ)
    return _category_cache


def get_catalog() -> object | None:
    """회사 상품 목록 커넥터(캣북스 shop-api). 없으면 None. 테스트는 이 함수를 바꿔 끼운다."""
    try:
        return get_connector(os.environ)
    except NotImplementedError:
        return None


async def trend_history(request: AgentRequest) -> AgentResult:
    """키워드 그룹별 월별 흐름(작년 같은 달 대비). 조회만 하고 상태를 바꾸지 않는다(grade read)."""
    data = _parse(request, TrendHistoryRequest)
    if isinstance(data, AgentResult):
        return data
    try:
        result = await history(
            data, get_trend_connector(), env=os.environ,
            seed_provider=_profile_seeds(request.meta.context_id),
        )  # fmt: skip
    except TrendGroupsUnknown as error:
        return _result(
            request, TaskStatus.FAILED, outcome="unknown", output={"message": str(error)}
        )
    except NoTrendGroups as error:
        return _result(
            request, TaskStatus.FAILED, outcome="invalid_input", output={"message": str(error)}
        )
    groups = result.output.groups
    if groups and all(
        (g.unknown_reason or "").startswith("네이버 검색어 트렌드를 읽지 못함") for g in groups
    ):
        message = f"확인할 수 없음: {groups[0].unknown_reason}"
        return _result(
            request,
            TaskStatus.FAILED,
            outcome="unavailable",
            output={"message": message},
            evidence=Evidence(
                queries=["naver search-trend month"],
                data_summary=message,
                collected_at=datetime.now(UTC),
            ),
        )
    return _result(
        request,
        TaskStatus.COMPLETED,
        output=result.output.model_dump(mode="json"),
        evidence=result.evidence,
    )


async def youtube_velocity(request: AgentRequest) -> AgentResult:
    """YouTube 영상 지금 속도(판정 없음). 조회만 하고 상태를 바꾸지 않는다(grade read)."""
    data = _parse(request, YouTubeVelocityRequest)
    if isinstance(data, AgentResult):
        return data

    async def compute() -> tuple[str, dict[str, Any], Evidence]:
        result = await measure_velocity_named(data, env=os.environ, youtube=get_youtube())
        return result.output.status, result.output.model_dump(mode="json"), result.evidence

    return await _stored(request, "youtube_velocity", data.model_dump(mode="json"), compute)


async def answer_planning_question(request: AgentRequest) -> AgentResult:
    """기획이 되묻는 근거 질문에 data가 보낸 요청의 기록으로 답한다(grade read)."""
    data = _parse(request, AnswerPlanningQuestionInput)
    if isinstance(data, AgentResult):
        return data
    out = answer_question(data, request.meta.tenant_id, request.meta.context_id)
    return _result(
        request,
        TaskStatus.COMPLETED,
        outcome=out.status,
        output=out.model_dump(mode="json"),
        evidence=Evidence(
            queries=[f"data.sent_requests request_id={data.request_id}"],
            data_summary=f"{data.question_id} → {out.status}",
            collected_at=datetime.now(UTC),
            ref_ids=out.evidence_ids,
        ),
    )


def get_campaign_connector():  # noqa: ANN201 - 테스트·평가가 바꿔 끼우는 자리
    """캠페인 효과가 읽는 커넥터 (회사 카탈로그의 커넥터, 캣북스는 shop-api)."""
    return get_connector(os.environ)


async def campaign_effect(request: AgentRequest) -> AgentResult:
    """캠페인 효과(주문 증분·쿠폰 누적 사용률). 조회만 하고 상태를 바꾸지 않는다(grade read)."""
    data = _parse(request, CampaignEffectInput)
    if isinstance(data, AgentResult):
        return data
    try:
        connector = get_campaign_connector()
    except NotImplementedError as error:
        return _unavailable(request, error)
    try:
        result = await analyze_campaign(data, connector, get_llm())
    except ShopUnavailable as error:
        span = f"{data.window_from.isoformat()}~{data.window_to.isoformat()}"
        return _shop_unavailable(request, error, f"shop_metric_series metric=order_count {span}")
    return _result(
        request,
        TaskStatus.COMPLETED,
        output=result.output.model_dump(mode="json"),
        evidence=result.evidence,
        fallback=result.fallback,
        **_fallback_reason(result),
    )


async def ad_performance(request: AgentRequest) -> AgentResult:
    """회사 광고 성과 (메타·구글 애즈 캠페인, 연령·성별). 저장분만 읽는다, grade read."""
    from ax_contracts.schemas.ad_performance import AdPerformanceRequest
    from data_agent.skills.ad_performance import ad_performance as run

    data = _parse(request, AdPerformanceRequest)
    if isinstance(data, AgentResult):
        return data
    result = run(data, env=os.environ)
    return _result(
        request,
        TaskStatus.COMPLETED,
        outcome=result.output.status,
        output=result.output.model_dump(mode="json"),
        evidence=result.evidence,
    )


async def video_insights(request: AgentRequest) -> AgentResult:
    """게시한 영상 깊은 지표 (유지율·유입 경로·시청층·노출 클릭률). 저장분만 읽는다, grade read."""
    from ax_contracts.schemas.data import VideoInsightsRequest
    from data_agent.skills.video_insights import video_insights as run

    data = _parse(request, VideoInsightsRequest)
    if isinstance(data, AgentResult):
        return data
    result = run(data, env=os.environ)
    return _result(
        request,
        TaskStatus.COMPLETED,
        outcome=result.output.status,
        output=result.output.model_dump(mode="json"),
        evidence=result.evidence,
    )


async def video_performance(request: AgentRequest) -> AgentResult:
    """게시한 영상 성과 (1시간·1일·3일·7일). 영상 등록(추적 목록)과 시점 측정만, grade read."""
    from ax_contracts.schemas.data import ShortsStatsOutput, VideoPerformanceRequest
    from data_agent.skills.video_performance import video_performance as run

    data = _parse(request, VideoPerformanceRequest)
    if isinstance(data, AgentResult):
        return data
    stored = RESPONSES.latest("shorts_stats")  # 같은 숏츠 중앙값: 숏츠 통계 저장분
    shorts = None
    if isinstance(stored, list) and len(stored) > 1 and isinstance(stored[1], dict):
        try:
            shorts = ShortsStatsOutput.model_validate(stored[1])
        except ValidationError:
            shorts = None
    result = await run(data, get_youtube(), env=os.environ, shorts=shorts,
                       instagram=get_instagram_graph())  # fmt: skip
    return _result(
        request,
        TaskStatus.COMPLETED,
        outcome=result.output.status,
        output=result.output.model_dump(mode="json"),
        evidence=result.evidence,
    )


def _stored_shorts() -> Any:
    """같은 형식 비교의 예전 기준(숏츠 통계 저장분). 없거나 모양이 틀리면 None."""
    from ax_contracts.schemas.data import ShortsStatsOutput

    stored = RESPONSES.latest("shorts_stats")
    if isinstance(stored, list) and len(stored) > 1 and isinstance(stored[1], dict):
        try:
            return ShortsStatsOutput.model_validate(stored[1])
        except ValidationError:
            return None
    return None


_IDEA_STORE: idea_reports.IdeaReportStore | None = None


def get_idea_report_store() -> idea_reports.IdeaReportStore:
    """고객 아이디어 일일 보고 저장소. 처음 쓸 때 연다 (`DATA_IDEA_REPORTS_DB`, 없으면 메모리)."""
    global _IDEA_STORE
    if _IDEA_STORE is None:
        _IDEA_STORE = idea_reports.IdeaReportStore()
    return _IDEA_STORE


def reset_idea_report_store() -> None:
    """테스트가 저장소를 비운다."""
    global _IDEA_STORE
    if _IDEA_STORE is not None:
        _IDEA_STORE.close()
    _IDEA_STORE = None


def _idea_storage_failed(request: AgentRequest) -> AgentResult:
    return _result(request, TaskStatus.FAILED, outcome="storage_error")


async def receive_idea_report(request: AgentRequest) -> AgentResult:
    """고객지원의 하루치 이벤트·혜택 요청 보고를 받아 보관한다 (grade read, 데이터 쪽 기록만).

    같은 회사·같은 날 보고는 한 번만 받고 다시 오면 `duplicate`(보관본 그대로)다.
    회사 시간대가 한국이라 UTC 오늘보다 하루 앞선 날까지 받는다.
    """
    data = _parse(request, IdeaReportInput)
    if isinstance(data, AgentResult):
        return data
    tenant = request.meta.tenant_id
    reason = idea_reports.rejection_reason(data, datetime.now(UTC).date() + timedelta(days=1))
    day = data.report_date.isoformat()
    if reason is not None:
        out = idea_reports.IdeaReportOutput(outcome="rejected", reason_code=reason)
        summary = f"고객 아이디어 보고 {day} 거절 {reason}"
    else:
        try:
            out = get_idea_report_store().add(tenant, data, datetime.now(UTC))
        except idea_reports.IdeaReportStorageError:
            return _idea_storage_failed(request)
        summary = f"고객 아이디어 보고 {day} {out.outcome}"
    return _result(
        request,
        TaskStatus.COMPLETED,
        output=out.model_dump(mode="json"),
        outcome=out.outcome,
        evidence=Evidence(queries=["receive_idea_report"], data_summary=summary),
    )


async def list_idea_reports(request: AgentRequest) -> AgentResult:
    """받은 일일 보고를 기간(일·주·월·연)별로 더한 요청 순위 (grade read, 추정 없이 합산만)."""
    data = _parse(request, idea_reports.ListIdeaReportsInput)
    if isinstance(data, AgentResult):
        return data
    try:
        listing = get_idea_report_store().trends(request.meta.tenant_id, data)
    except idea_reports.IdeaReportStorageError:
        return _idea_storage_failed(request)
    return _result(
        request,
        TaskStatus.COMPLETED,
        output=listing.model_dump(mode="json"),
        evidence=Evidence(
            queries=["list_idea_reports"],
            data_summary=f"고객 아이디어 {data.period}별 순위 {len(listing.buckets)}개 기간",
        ),
    )


async def campaign_result(request: AgentRequest) -> AgentResult:
    """성과 결과 1건 (campaign_id 기준): 영상 성과 + 매출 효과 판정 + 알림. grade read, LLM 없음."""
    from ax_contracts.schemas.data import CampaignResultRequest
    from data_agent.skills.campaign_result import campaign_result as run

    data = _parse(request, CampaignResultRequest)
    if isinstance(data, AgentResult):
        return data
    try:
        connector = get_campaign_connector()
    except NotImplementedError:
        connector = None  # 쇼핑몰 연결이 없으면 매출은 측정 불가 + 이유, 영상 성과는 그대로
    result = await run(data, connector, env=os.environ, shorts=_stored_shorts())
    return _result(
        request,
        TaskStatus.COMPLETED,
        outcome=result.output.status,
        output=result.output.model_dump(mode="json"),
        evidence=result.evidence,
    )


# 트렌드 감지 탭이 부르는 skill은 단계별 시간(sqlite·외부·LLM·계산 ms)을 로그 한 줄로 남긴다
TIMED_SKILLS = frozenset({
    "trend_popular", "trend_scan", "trend_candidates", "youtube_velocity", "shorts_stats",
    "promo_concepts", "trend_insight_brief", "video_explorer", "trend_memes", "keyword_trend",
    "instagram_audio", "instagram_radar", "trend_report_create", "trend_report_get",
    "trend_report_list", "trend_report_insight", "trend_report_handoff",
})  # fmt: skip

# ---- 데이터분석 AI 직접 대화 (dashboard-api → data_chat_*). 조회·설명만, execute() 안 씀
_CHAT: data_chat.DataChatService | None = None


def get_chat() -> data_chat.DataChatService:
    """대화 서비스 (처음 부를 때 저장소를 연다: `DATA_CHAT_DB`, 기본 backend/.data/data_chat.db)."""
    global _CHAT
    if _CHAT is None:
        _CHAT = data_chat.DataChatService(DataChatStore())
    return _CHAT


def _chat_failed(request: AgentRequest, refused: data_chat.ChatRefused) -> AgentResult:
    return _result(request, TaskStatus.FAILED, outcome=refused.outcome,
                   output={"message": refused.message})  # fmt: skip


def _chat_done(request: AgentRequest, skill: str, output: dict[str, Any]) -> AgentResult:
    # 대화 기록만 읽고 쓴다. 업무 상태는 바꾸지 않아 execute()를 부르지 않는다
    evidence = Evidence(queries=[skill], data_summary="데이터분석 AI 대화")
    return _result(request, TaskStatus.COMPLETED, output=output, evidence=evidence)


async def _chat_call(request: AgentRequest, model: type[BaseModel], skill: str,
                     run: Callable[[Any], dict[str, Any]]) -> AgentResult:  # fmt: skip
    data = _parse(request, model)
    if isinstance(data, AgentResult):
        return data
    try:
        output = run(data)
    except data_chat.ChatRefused as refused:
        return _chat_failed(request, refused)
    except ChatStorageError:
        return _result(request, TaskStatus.FAILED, outcome="storage_error")
    return _chat_done(request, skill, output)


async def data_chat_send(request: AgentRequest) -> AgentResult:
    def run(d: DataChatSendInput) -> dict[str, Any]:
        thread = get_chat().send(d.who, d.thread_id, d.message)
        return DataChatThreadOutput(thread=thread).model_dump(mode="json")

    return await _chat_call(request, DataChatSendInput, "data_chat_send", run)


async def data_chat_list(request: AgentRequest) -> AgentResult:
    def run(d: DataChatListInput) -> dict[str, Any]:
        return DataChatListOutput(threads=get_chat().list(d.who, d.limit)).model_dump(mode="json")

    return await _chat_call(request, DataChatListInput, "data_chat_list", run)


async def data_chat_get(request: AgentRequest) -> AgentResult:
    def run(d: DataChatRef) -> dict[str, Any]:
        thread = get_chat().get(d.who, d.thread_id)
        return DataChatThreadOutput(thread=thread).model_dump(mode="json")

    return await _chat_call(request, DataChatRef, "data_chat_get", run)


async def data_chat_close(request: AgentRequest) -> AgentResult:
    def run(d: DataChatRef) -> dict[str, Any]:
        thread = get_chat().close(d.who, d.thread_id)
        return DataChatThreadOutput(thread=thread).model_dump(mode="json")

    return await _chat_call(request, DataChatRef, "data_chat_close", run)


async def data_chat_remove(request: AgentRequest) -> AgentResult:
    def run(d: DataChatRef) -> dict[str, Any]:
        get_chat().remove(d.who, d.thread_id)
        return ChatRemoveOutput(thread_id=d.thread_id, removed=True).model_dump(mode="json")

    return await _chat_call(request, DataChatRef, "data_chat_remove", run)


HANDLERS = {
    "data_chat_send": data_chat_send,
    "data_chat_list": data_chat_list,
    "data_chat_get": data_chat_get,
    "data_chat_close": data_chat_close,
    "data_chat_remove": data_chat_remove,
    "impact_analysis": impact_analysis,
    "receive_idea_report": receive_idea_report,
    "list_idea_reports": list_idea_reports,
    "anomaly_detection": anomaly_detection,
    "fraud_score": fraud_score,
    "kpi_summary": kpi_summary,
    "sales_analysis": sales_analysis,
    "segment_options": segment_options,
    "segment_question": segment_question_skill,
    "segment_profile": segment_profile,
    "segment_favorites": segment_favorites,
    "market_coverage": market_coverage,
    "basket_pairs": basket_pairs_skill,
    "retention": retention_skill,
    "channel_value": channel_value_skill,
    "event_proposal": event_proposal_skill,
    "event_proposal_send": event_proposal_send,
    "root_cause_hypotheses": root_cause_hypotheses,
    "accuracy_report": accuracy_report,
    "activity_report": activity_report,
    "trend_scan": trend_scan,
    "trend_candidates": trend_candidates,
    "trend_history": trend_history,
    "youtube_velocity": youtube_velocity,
    "content_recommend": content_recommend,
    "trend_popular": trend_popular,
    "promo_concepts": promo_concepts,
    "shorts_stats": shorts_stats,
    "answer_planning_question": answer_planning_question,
    "campaign_effect": campaign_effect,
    "video_performance": video_performance,
    "ad_performance": ad_performance,
    "video_insights": video_insights,
    "campaign_result": campaign_result,
    "trend_age": trend_age,
    "trend_insight_brief": trend_insight_brief,
    "domain_profile": domain_profile,
    "data_sources": data_sources,
    "domain_subtopics": domain_subtopics,
    "source_plan": source_plan,
    "video_explorer": video_explorer,
    "trend_memes": trend_memes,
    "keyword_trend": keyword_trend,
    "instagram_audio": instagram_audio,
    "instagram_radar": instagram_radar,
    "instagram_memo_list": instagram_memo_list,
    "instagram_memo_add": instagram_memo_add,
    "trend_report_create": trend_report_create,
    "trend_report_get": trend_report_get,
    "trend_report_list": trend_report_list,
    "trend_report_insight": trend_report_insight,
    "trend_report_handoff": trend_report_handoff,
}
HANDLERS = {k: timed_handler(k, v) if k in TIMED_SKILLS else v for k, v in HANDLERS.items()}


def scoped_handlers() -> dict[str, Any]:
    """서버에 거는 핸들러 (여러 회사 1-5, 11/23): 요청 meta.tenant_id를 그 요청 동안의 회사로
    정한다 (회사 칸 저장소가 `company_scope.active()`로 읽는다). HANDLERS 자체는 그대로 둔다."""
    return {k: company_scope.scoped(v) for k, v in HANDLERS.items()}
