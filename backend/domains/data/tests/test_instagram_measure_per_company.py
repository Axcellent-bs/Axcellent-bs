"""수집기 인스타 성과 측정을 회사마다 (11/30).

수집기에는 회사가 없어(NOBODY) `measure_due`가 영상 0개로 조용히 끝났다(캣북스·누비투어 인스타
영상의 게시 시각·3일·7일 측정이 안 됨). 이제 인스타 영상이 등록된 회사마다 회사 범위 안에서
부르고, 그 회사 게시 계정(publish_username)으로 읽는다. 실제 인스타는 부르지 않는다(가짜 그래프)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ax_agent_template import company_scope as request_scope
from data_agent import company_scope, youtube_collect
from data_agent.connectors.instagram_graph import IgError
from data_agent.skills import instagram_video as ig
from data_agent.skills import video_performance as vp

PUB = datetime(2026, 11, 28, 6, 5, tzinfo=UTC)
NUBI = "c-cf2f0d"


def _reel(code: str, views: int, at: datetime = PUB) -> dict:
    return {"id": f"m_{code}", "media_product_type": "REELS",
            "permalink": f"https://www.instagram.com/reel/{code}/",
            "timestamp": at.strftime("%Y-%m-%dT%H:%M:%S+0000"),
            "view_count": views, "like_count": 5, "comments_count": 1}  # fmt: skip


class Graph:
    """계정마다 그 계정 릴스를 준다. 오류 계정은 IgError."""

    configured = True

    def __init__(self, reels: dict[str, list[dict]], broken: str | None = None) -> None:
        self.reels, self.broken = reels, broken
        self.asked: list[str] = []

    async def business_media(self, username: str, limit: int = 20) -> list[dict]:
        self.asked.append(username)
        if username == self.broken:
            raise IgError("UPSTREAM", "가짜 오류")
        return self.reels.get(username, [])


def _toml(tmp_path: Path, name: str, username: str) -> Path:
    path = tmp_path / f"{name}.toml"
    path.write_text(f'name = "{name}"\n[instagram]\npublish_username = "{username}"\n',
                    encoding="utf-8")  # fmt: skip
    return path


def _video(code: str) -> vp.Video:
    return vp.Video(key=f"instagram:{code}", platform="instagram", video_id=code,
                    video_url=f"https://www.instagram.com/reel/{code}/", campaign_id=None,
                    insight_id=None, proposal_id=None, test=False, published_at=None, title=None,
                    registered_at=PUB, category=None, shorts_format=None)  # fmt: skip


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """캣북스 = 설치 환경변수 설정 파일, 누비투어 = 회사 폴더 설정(요청 회사로 고름)."""
    cat = _toml(tmp_path, "catbooks", "catbooks.lab")
    nubi = _toml(tmp_path, "nubi", "nubitour_lab")

    def setting(name: str) -> str:
        if name != ig.TENANT_CONFIG_ENV:
            return ""
        return {NUBI: nubi.as_posix()}.get(request_scope.request_company(), "")

    monkeypatch.setattr(ig, "tenant_setting", setting)
    out = {vp.DB_ENV: str(tmp_path / "perf.db"), ig.TENANT_CONFIG_ENV: cat.as_posix()}
    store = vp.VideoStore(out[vp.DB_ENV])
    try:
        with company_scope.using(company_scope.CATBOOKS):
            store.upsert(_video("CAT1"))
        with company_scope.using(NUBI):
            store.upsert(_video("NUBI1"))
    finally:
        store.close()
    return out


def _collect(env: dict[str, str], graph: Graph, at: datetime) -> int:
    with request_scope.no_company():  # 수집기: 회사가 없다
        return asyncio.run(youtube_collect.measure_instagram_videos(env, at, graph))


def _published(env: dict[str, str], key: str) -> datetime | None:
    store = vp.VideoStore(env[vp.DB_ENV])
    try:
        found = store.find(key=key)
        return found.published_at if found else None
    finally:
        store.close()


def test_tenants_lists_each_company_once(env: dict[str, str]) -> None:
    store = vp.VideoStore(env[vp.DB_ENV])
    try:
        assert store.tenants("instagram") == sorted([company_scope.CATBOOKS, NUBI])
        assert store.tenants("youtube") == []
    finally:
        store.close()


def test_both_companies_are_measured_with_their_own_account(
    env: dict[str, str], capsys: pytest.CaptureFixture
) -> None:
    graph = Graph({"catbooks.lab": [_reel("CAT1", 900)], "nubitour_lab": [_reel("NUBI1", 400)]})
    saved = _collect(env, graph, PUB + timedelta(hours=1, minutes=10))
    assert sorted(graph.asked) == ["catbooks.lab", "nubitour_lab"]  # 회사마다 그 회사 계정
    assert saved == 2
    # 비어 있던 게시 시각이 채워진다
    assert _published(env, "instagram:CAT1") == PUB and _published(env, "instagram:NUBI1") == PUB
    out = capsys.readouterr().out
    assert f"[video] 인스타 성과 {NUBI}: 시점 값 1개" in out
    assert f"[video] 인스타 성과 {company_scope.CATBOOKS}: 시점 값 1개" in out


def test_one_company_error_does_not_stop_the_other(
    env: dict[str, str], capsys: pytest.CaptureFixture
) -> None:
    graph = Graph({"nubitour_lab": [_reel("NUBI1", 400)]}, broken="catbooks.lab")
    saved = _collect(env, graph, PUB + timedelta(hours=1, minutes=10))
    assert sorted(graph.asked) == ["catbooks.lab", "nubitour_lab"]
    assert saved == 1 and _published(env, "instagram:NUBI1") == PUB
    assert _published(env, "instagram:CAT1") is None
    out = capsys.readouterr().out
    line = f"[video] 인스타 성과 {company_scope.CATBOOKS}: 시점 값 0개, 인스타 성과를 재지 못함"
    assert line in out


def test_company_without_a_publish_account_is_said_and_not_read(
    env: dict[str, str], tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    empty = _toml(tmp_path, "nubi_empty", "")
    real = ig.tenant_setting

    def setting(name: str) -> str:
        if request_scope.request_company() == NUBI and name == ig.TENANT_CONFIG_ENV:
            return empty.as_posix()
        return real(name)

    ig.tenant_setting = setting  # type: ignore[assignment]  # env 픽스처의 monkeypatch가 되돌린다
    graph = Graph({"catbooks.lab": [_reel("CAT1", 900)]})
    saved = _collect(env, graph, PUB + timedelta(hours=1, minutes=10))
    assert graph.asked == ["catbooks.lab"]  # 게시 계정 없는 회사는 그래프를 부르지 않는다
    assert saved == 1
    assert f"[video] 인스타 성과 {NUBI}: 게시 계정 없음" in capsys.readouterr().out


def test_without_a_company_the_store_still_shows_no_videos(env: dict[str, str]) -> None:
    """회귀 방지: 회사 범위 밖에서 store.videos()는 지금처럼 0개다
    (회사마다 범위를 걸어야 보인다)."""
    store = vp.VideoStore(env[vp.DB_ENV])
    try:
        with request_scope.no_company():
            assert store.videos() == []
            assert len(store.videos(all_companies=True)) == 2
    finally:
        store.close()


def test_collector_with_no_registered_instagram_video_does_nothing(tmp_path: Path) -> None:
    env = {vp.DB_ENV: str(tmp_path / "none.db")}
    vp.VideoStore(env[vp.DB_ENV]).close()
    graph = Graph({})
    assert _collect(env, graph, datetime.now(UTC)) == 0 and graph.asked == []
