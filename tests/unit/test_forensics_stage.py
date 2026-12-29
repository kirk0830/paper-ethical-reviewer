"""取证 stage 编排单元测试：披露正则、分级映射、措辞与复现包。"""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from paper_ethical_reviewer.config import AppConfig
from paper_ethical_reviewer.discover import DocumentSpec, PaperSpec
from paper_ethical_reviewer.forensics.replay import replay_sequence
from paper_ethical_reviewer.forensics.schema import (
    CandidateSequence,
    ReplayHypothesis,
    ReplayMatch,
)
from paper_ethical_reviewer.forensics.stage import (
    ForensicsOutcome,
    _build_issue,
    _Candidate,
    _downgrade_grade,
    _locate_block,
    _write_replay_package,
    find_disclosure_terms,
    run_forensics_stage,
)


def _load_factory(name: str) -> ModuleType:
    """从 fixtures 目录加载指定合成样本工厂模块。

    Args:
        name: 工厂模块文件名（不含目录）。

    Returns:
        已执行的工厂模块。
    """
    path = Path(__file__).resolve().parents[1] / "fixtures" / name
    spec = importlib.util.spec_from_file_location(Path(name).stem, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载 {name}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_si_factory = _load_factory("si_data_factory.py")


def _document_spec(path: Path, role: str) -> DocumentSpec:
    """按文件内容构造 DocumentSpec。

    Args:
        path: 文件路径。
        role: 文档角色。

    Returns:
        含 sha256 的 DocumentSpec。
    """
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return DocumentSpec(path=path, role=role, sha256=digest)


def _paper(
    tmp_path: Path,
    *,
    with_si: bool = False,
) -> PaperSpec:
    """构造含自造 PDF（可选 seed-42 xlsx SI）的 PaperSpec。

    Args:
        tmp_path: 临时目录。
        with_si: 是否附带 seed-42 xlsx SI 数据文件。

    Returns:
        测试用 PaperSpec。
    """
    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 minimal placeholder")
    documents = (_document_spec(pdf_path, "main"),)
    data: tuple[DocumentSpec, ...] = ()
    if with_si:
        xlsx_path = tmp_path / "seed42.xlsx"
        values = _si_factory.seed42_normal(30, 2)
        rows = [["value"], *[[value] for value in values]]
        _si_factory.write_xlsx(xlsx_path, {"Sheet1": rows})
        data = (_document_spec(xlsx_path, "si"),)
    return PaperSpec(
        paper_id="paper_deadbeef",
        source_name="paper",
        documents=documents,
        data_documents=data,
    )


def _cfg() -> AppConfig:
    """构造启用取证、小种子预算的测试配置。

    Returns:
        应用配置实例。
    """
    return AppConfig(
        forensics={"enabled": True, "seed_budget": 64, "time_budget_s": 120}
    )


def _seed42_match() -> tuple[_Candidate, ReplayMatch]:
    """用进程内重放库构造一条真实 seed-42 A 级匹配候选。

    Returns:
        元组 ``(候选, ReplayMatch)``。
    """
    values = _si_factory.seed42_normal(30, 2)
    sequence = CandidateSequence(
        values=values,
        document="seed42.xlsx",
        location="file=seed42.xlsx;column=A;rows=2-31;precision=2",
    )
    hyp = ReplayHypothesis(
        generator="legacy",
        distribution="normal",
        seeds=[42],
        precision=2,
        max_offset=16,
    )
    matches = replay_sequence(sequence, hyp, min_grade="B")
    assert matches
    return _Candidate(sequence, 2, "A", "si"), matches[0]


def test_disclosure_terms_english_and_chinese() -> None:
    """披露正则覆盖英文词表（含 simulated）与中文词表。"""
    text = (
        "Data were SIMULATED with synthetic jitter; imputation and "
        "a practice dataset were used. See seed 42. 模拟数据与合成数值，"
        "插补处理，示意图。"
    )
    terms = find_disclosure_terms(text)
    for expected in (
        "simulated",
        "synthetic",
        "jitter",
        "imputation",
        "practice dataset",
        "seed",
        "模拟",
        "合成",
        "插补",
        "示意",
    ):
        assert expected in terms


def test_disclosure_terms_negative() -> None:
    """无披露关键词的实测描述文本不命中。"""
    text = "We measured 30 samples with a calibrated instrument."
    assert find_disclosure_terms(text) == []


def test_downgrade_grade_caps() -> None:
    """分级封顶取较低者。"""
    assert _downgrade_grade("A", "B") == "B"
    assert _downgrade_grade("A", "A") == "A"
    assert _downgrade_grade("B", "A") == "B"
    assert _downgrade_grade("C", "A") == "C"


def test_build_issue_grade_a_mapping_and_wording() -> None:
    """A 级映射 major，措辞含精确吻合与巧合概率，不含「造假」。"""
    candidate, match = _seed42_match()
    issue = _build_issue(candidate, match, "A")
    assert issue.category == "rng_seed_replay"
    assert issue.severity == "major"
    assert issue.evidence_grade == "A"
    assert "seed=42" in issue.title
    assert str(match.n) in issue.description
    assert "精确吻合" in issue.rationale
    assert "巧合概率 < 2^-" in issue.rationale
    assert issue.evidence
    assert issue.evidence[0].document == "seed42.xlsx"
    assert issue.evidence[0].location == candidate.sequence.location
    assert issue.evidence[0].quote
    full_text = issue.model_dump_json()
    assert "造假" not in full_text


def test_build_issue_grade_b_requires_manual_review() -> None:
    """B 级映射 minor 并标注需人工复核。"""
    candidate, match = _seed42_match()
    issue = _build_issue(candidate, match, "B")
    assert issue.severity == "minor"
    assert issue.evidence_grade == "B"
    assert "需人工复核" in issue.rationale
    assert "造假" not in issue.model_dump_json()


def test_locate_block_and_replay_package(tmp_path: Path) -> None:
    """匹配块可定位，复现包 replay.py/compare.csv 内容自包含。"""
    candidate, match = _seed42_match()
    start = _locate_block(candidate.sequence.values, match, candidate.precision)
    assert start == 0
    written = _write_replay_package(
        tmp_path / "forensics", 1, candidate, match, "A"
    )
    assert written is not None
    replay_path, compare_path = written
    assert replay_path.name == "replay.py"
    assert compare_path.name == "compare.csv"
    script = replay_path.read_text(encoding="utf-8")
    assert "SEED = 42" in script
    assert 'GENERATOR = "legacy"' in script
    assert 'DISTRIBUTION = "normal"' in script
    assert "import numpy as np" in script
    assert "paper_ethical_reviewer" not in script
    with compare_path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    assert rows[0] == ["index", "observed", "replayed", "residual"]
    assert len(rows) == match.n + 1
    second = _write_replay_package(
        tmp_path / "forensics", 2, candidate, match, "A"
    )
    assert second is not None
    assert second[0].name == "replay_2.py"
    assert second[1].name == "compare_2.csv"


def test_stage_disclosure_downgrades_before_replay(tmp_path: Path) -> None:
    """披露命中时全部候选降级 limitations，不进 issues、不重放。"""
    paper = _paper(tmp_path, with_si=True)
    markdown = {
        "paper.pdf": (
            "<!-- page: 1 -->\n"
            "Figure 1: simulated scatter data for illustration.\n"
        )
    }
    outcome = run_forensics_stage(paper, markdown_by_file=markdown, cfg=_cfg())
    assert isinstance(outcome, ForensicsOutcome)
    assert outcome.issues == []
    assert outcome.candidate_count == 1
    assert outcome.disclosed_count == 1
    assert outcome.match_count == 0
    assert outcome.report_subdir is None
    assert any("已披露，不告警" in item for item in outcome.limitations)


def test_stage_no_candidates(tmp_path: Path) -> None:
    """无候选时产出空结果，不写复现包。"""
    paper = _paper(tmp_path)
    outcome = run_forensics_stage(
        paper,
        markdown_by_file={"paper.pdf": "no tables here"},
        cfg=_cfg(),
        report_dir=tmp_path / "reports" / paper.paper_id,
        vector_max_pages=0,
    )
    assert outcome.candidate_count == 0
    assert outcome.issues == []
    assert outcome.report_subdir is None


def test_stage_dual_channel_mismatch_not_evidence(tmp_path: Path) -> None:
    """双通道全不一致的表格不计证据，仅记 limitations。"""
    paper = _paper(tmp_path)
    values = _si_factory.seed42_normal(30, 2)
    header = "| value |\n| --- |\n"
    ocr_md = header + "".join(f"| {v} |\n" for v in values)
    local_md = header + "".join(f"| {v + 100.0} |\n" for v in values)
    outcome = run_forensics_stage(
        paper,
        markdown_by_file={"paper.pdf": ocr_md},
        local_markdown_by_file={"paper.pdf": local_md},
        cfg=_cfg(),
        vector_max_pages=0,
    )
    assert outcome.candidate_count == 0
    assert outcome.issues == []
    assert any("未计证据" in item for item in outcome.limitations)


def test_stage_cancel_event_raises(tmp_path: Path) -> None:
    """取消事件已置位时抛出 RunCancelled。"""
    import threading

    from paper_ethical_reviewer.pipeline import RunCancelled

    paper = _paper(tmp_path)
    cancel_event = threading.Event()
    cancel_event.set()
    with pytest.raises(RunCancelled):
        run_forensics_stage(
            paper,
            markdown_by_file={},
            cfg=_cfg(),
            cancel_event=cancel_event,
        )
