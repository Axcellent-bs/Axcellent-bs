"""카드 연결 평가 스크립트(`eval/link_eval_v2.py`)를 서버 밖에서 그대로 돌린다.

스크립트는 서버를 거치지 않아 회사를 걸어 주는 곳이 없다. 회사가 안 걸리면 쓴 카드를 다시 읽지
못하므로(11/30, #2019) 스크립트가 스스로 회사를 건다. 임베딩과 LLM은 가짜라 과금되지 않는다.
"""

from __future__ import annotations

import json
import runpy
import shutil
import sys
import types
from pathlib import Path

import pytest

import archive_agent.retrieval.cards as retrieval_cards
import archive_agent.retrieval.duplicates as duplicates
import ax_agent_template.llm as llm
from archive_agent.retrieval.cards import DenseCardSearch
from archive_agent.retrieval.dense import DenseIndex
from ax_agent_template import company_scope

EVAL = Path(__file__).resolve().parents[1] / "eval"


class _Embedder:
    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, float(len(t) % 7), float(len(t) % 11)] for t in texts]


class _Judge:
    def __init__(self, _llm: object) -> None:
        self.calls = 0

    async def judge(self, new_text: str, old_text: str) -> str:
        self.calls += 1
        return "same"


class _Titles:
    def __init__(self, _llm: object) -> None:
        self.calls = 0

    async def suggest(self, members: list[tuple[str, str]]) -> str:
        self.calls += 1
        return "묶음 제목"


def test_link_eval_v2_runs_outside_a_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("link_eval_v2.py", "link_pairs.json"):
        shutil.copy(EVAL / name, tmp_path / name)  # 저장소의 results/를 덮어쓰지 않는다
    (tmp_path / "results").mkdir()
    dense = DenseCardSearch(DenseIndex(str(tmp_path / "vectors.db"), _Embedder(), "fake"))

    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setitem(sys.modules, "run_eval", types.SimpleNamespace(load_env=dict))
    monkeypatch.setattr(retrieval_cards, "build_dense_search", lambda *a, **k: dense)
    monkeypatch.setattr(llm.LLMSettings, "from_env", lambda *a, **k: None)
    monkeypatch.setattr(llm, "LLMClient", lambda *a, **k: None)
    monkeypatch.setattr(duplicates, "SameDecisionJudge", _Judge)
    monkeypatch.setattr(duplicates, "TitleSuggester", _Titles)

    with company_scope.no_company():
        runpy.run_path(str(tmp_path / "link_eval_v2.py"), run_name="__main__")
        assert company_scope.active() is None  # 스크립트가 건 회사는 끝나면 풀린다

    result = json.loads((tmp_path / "results" / "link_eval_v2.json").read_text(encoding="utf-8"))
    assert result["pairs"]["dev"] > 0 and result["pairs"]["test"] > 0
    assert result["test2"]["llm_calls"] > 0
