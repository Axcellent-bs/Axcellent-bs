"""평가 스크립트(`eval/`의 4개)를 서버 밖에서 그대로 돌린다.

회사가 안 걸리면 쓴 카드를 다시 읽지 못한다(11/30, #2019). 서버를 거치지 않는 스크립트는 스스로
회사를 걸고, 서버를 거치는 `run_explain.py`는 요청 `meta.tenant_id`에 회사를 싣는다.
결과가 비어도 스크립트는 정상 종료할 수 있어 결과 값까지 본다.
임베딩과 LLM은 가짜라 과금되지 않는다.
`link_eval_v2.py`는 `test_link_eval_script.py`가 본다.
"""

from __future__ import annotations

import json
import runpy
import shutil
import sys
import types
from pathlib import Path
from typing import Any

import pytest

import archive_agent.retrieval.cards as retrieval_cards
import archive_agent.retrieval.duplicates as duplicates
import archive_agent.services as services
import ax_agent_template.llm as llm
from archive_agent.retrieval.cards import DenseCardSearch
from archive_agent.retrieval.dense import DenseIndex
from ax_agent_template import company_scope

EVAL = Path(__file__).resolve().parents[1] / "eval"
# 시험 conftest가 회사 없는 skill 요청을 캣북스로 바꾸면 `run_explain.py`의 빠진 회사가 가려진다
pytestmark = pytest.mark.no_company_http


class _Embedder:
    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [[10.0, float(len(t) % 7), float(len(t) % 11)] for t in texts]


class _LLM:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    async def structured(self, prompt: str, schema: Any, **kwargs: Any) -> Any:
        return schema(text="가짜 설명 문장")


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


def _run(name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, result: str) -> Any:
    """스크립트를 임시 폴더에 복사해 회사 없이 돌리고 결과 파일을 읽는다."""
    for file in (f"{name}.py", "link_pairs.json", "cards.json", "queries.json"):
        shutil.copy(EVAL / file, tmp_path / file)  # 저장소의 results/를 덮어쓰지 않는다
    (tmp_path / "results").mkdir()

    def dense(db_path: str, env: object = None) -> DenseCardSearch:
        vectors = Path(db_path).with_name("vectors.db")
        return DenseCardSearch(DenseIndex(str(vectors), _Embedder(), "fake"))

    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(sys, "argv", [name])
    fake_run_eval = types.SimpleNamespace(load_env=dict, HERE=tmp_path)
    monkeypatch.setitem(sys.modules, "run_eval", fake_run_eval)
    monkeypatch.setattr(retrieval_cards, "build_dense_search", dense)
    monkeypatch.setattr(llm.LLMSettings, "from_env", lambda *a, **k: None)
    monkeypatch.setattr(llm, "LLMClient", _LLM)
    monkeypatch.setattr(duplicates, "SameDecisionJudge", _Judge)
    monkeypatch.setattr(duplicates, "TitleSuggester", _Titles)
    monkeypatch.setattr(services, "_services", None)  # 스크립트가 바꾼 부품 묶음을 되돌린다

    with company_scope.no_company():
        runpy.run_path(str(tmp_path / f"{name}.py"), run_name="__main__")
        assert company_scope.active() is None  # 스크립트가 건 회사는 끝나면 풀린다

    return json.loads((tmp_path / "results" / result).read_text(encoding="utf-8"))


def test_link_eval(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    result = _run("link_eval", tmp_path, monkeypatch, "link_eval.json")
    assert result["pairs"]["dev"] > 0 and result["pairs"]["test"] > 0
    assert result["test2"]["llm_calls"] > 0


def test_repeat_eval(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    summary = _run("repeat_eval", tmp_path, monkeypatch, "repeat_eval.json")["summary"]
    assert summary["cards"] == 15
    assert summary["all_typed"]["no_result"] == 0


def test_type_eval(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    results = _run("type_eval", tmp_path, monkeypatch, "type_eval.json")
    assert sorted(results) == ["A", "B", "C"]
    for variant in results.values():
        assert variant["summary"]["S1"]["no_result"] == 0
        assert variant["summary"]["S2"]["other_type_shown"] > 0


def test_run_explain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    result = _run("run_explain", tmp_path, monkeypatch, "explain.json")
    assert result["retrieval_recall_at_5"] > 0
    assert result["findings"] > 0 and result["explained"] > 0
