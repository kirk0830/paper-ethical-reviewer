"""取证 stage 接入 pipeline 的集成测试：真实沙箱 + 假 LLM + 合成样本。"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import httpx
import pytest

from paper_ethical_reviewer.config import AppConfig
from paper_ethical_reviewer.discover import DocumentSpec, PaperSpec
from paper_ethical_reviewer.events import EventEmitter
from paper_ethical_reviewer.forensics.stage import run_forensics_stage
from paper_ethical_reviewer.llm import LlmClient
from paper_ethical_reviewer.pipeline import run_review

pytestmark = pytest.mark.integration

_PROMPT = "审查标准文本"
_REVIEW_CONTENT = json.dumps(
    {
        "verdict": {"risk_level": "low", "summary": "总体风险较低"},
        "issues": [],
        "limitations": [],
    },
    ensure_ascii=False,
)


def _load_factory(name: str) -> ModuleType:
    """从 fixtures 目录加载指定合成样本工厂模块。

    Args:
        name: 工厂模块文件名。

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


_pdf_factory = _load_factory("pdf_factory.py")
_si_factory = _load_factory("si_data_factory.py")
_pdf_acquire_factory = _load_factory("pdf_acquire_factory.py")


def _cfg(*, enabled: bool) -> AppConfig:
    """构造测试配置（小种子预算加速沙箱搜索）。

    Args:
        enabled: 是否启用取证 stage。

    Returns:
        应用配置实例。
    """
    return AppConfig(
        llm={
            "base_url": "https://api.example.com/v1",
            "model": "test-model",
        },
        forensics={
            "enabled": enabled,
            "seed_budget": 64,
            "time_budget_s": 120,
        },
    )


def _make_client() -> LlmClient:
    """构造恒返回合法审查 JSON 的假 LLM 客户端。

    Returns:
        带 MockTransport 的 LlmClient。
    """

    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": _REVIEW_CONTENT,
                        }
                    }
                ],
                "model": "test-model",
                "usage": {"prompt_tokens": 11, "completion_tokens": 7},
            },
        )

    return LlmClient(
        "https://api.example.com/v1",
        "sk-test-secret",
        "test-model",
        transport=httpx.MockTransport(handler),
        sleep=lambda _seconds: None,
        max_retries=0,
    )


def _write_seed42_xlsx(path: Path) -> None:
    """写出合成 seed-42 正态样本 xlsx SI。

    Args:
        path: 目标 xlsx 路径。
    """
    values = _si_factory.seed42_normal(30, 2)
    rows = [["value"], *[[value] for value in values]]
    _si_factory.write_xlsx(path, {"Sheet1": rows})


def _paper_dir(tmp_path: Path, *, disclosure: bool = False) -> Path:
    """构造含自造 PDF 与 seed-42 xlsx SI 的论文目录。

    Args:
        tmp_path: 临时目录。
        disclosure: PDF 正文是否含 disclosed 模拟措辞。

    Returns:
        论文目录路径。
    """
    root = tmp_path / "paper_dir"
    root.mkdir()
    if disclosure:
        pdf_bytes = _pdf_factory.build_pdf(
            [
                _pdf_factory.PageSpec(
                    ops=(
                        _pdf_factory.TextOp(
                            72, 720, "Data were simulated for illustration."
                        ),
                        _pdf_factory.TextOp(
                            72, 704, "Second line follows after the first."
                        ),
                        _pdf_factory.TextOp(
                            72, 688, "Third line ends the page content."
                        ),
                    )
                )
            ]
        )
    else:
        pdf_bytes = _pdf_factory.single_column_pdf()
    (root / "paper.pdf").write_bytes(pdf_bytes)
    _write_seed42_xlsx(root / "seed42.xlsx")
    return root


def _events(stream: io.StringIO) -> list[dict[str, object]]:
    """解析 NDJSON 事件流。

    Args:
        stream: 事件写入的内存流。

    Returns:
        事件字典列表。
    """
    return [json.loads(line) for line in stream.getvalue().splitlines()]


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


def test_enabled_si_seed42_grade_a_and_replay_package(tmp_path: Path) -> None:
    """启用取证：A 级 issue 入报告，复现包可独立子进程重跑。"""
    root = _paper_dir(tmp_path)
    out_root = tmp_path / "reports"
    stream = io.StringIO()
    summary = run_review(
        [root],
        cfg=_cfg(enabled=True),
        prompt=_PROMPT,
        output_dir=out_root,
        cache_root=tmp_path / "cache",
        llm_client=_make_client(),
        cloud_extractors={},
        emit=EventEmitter(stream=stream),
    )
    assert summary.ok_count == 1
    report_dir = summary.outcomes[0].report_dir
    assert report_dir is not None
    data = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    forensics_issues = [
        item for item in data["issues"] if item["category"] == "rng_seed_replay"
    ]
    assert len(forensics_issues) == 1
    issue = forensics_issues[0]
    assert issue["evidence_grade"] == "A"
    assert issue["severity"] == "major"
    assert "seed=42" in issue["title"]
    assert "精确吻合" in issue["rationale"]
    assert "造假" not in (report_dir / "report.md").read_text(encoding="utf-8")
    assert data["run"]["forensics"]["matches"] == 1
    assert data["run"]["forensics"]["candidates"] >= 1
    forensics_dir = report_dir / "forensics"
    replay_path = forensics_dir / "replay.py"
    compare_path = forensics_dir / "compare.csv"
    assert replay_path.is_file()
    assert compare_path.is_file()
    assert data["run"]["forensics"]["report_subdir"] == str(forensics_dir)
    before = compare_path.read_text(encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-I", str(replay_path)],
        capture_output=True,
        timeout=120,
        cwd=tmp_path,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    assert compare_path.read_text(encoding="utf-8") == before
    events = _events(stream)
    names = [event["event"] for event in events]
    assert "forensics_started" in names
    assert "forensics_finished" in names
    finished = next(
        event for event in events if event["event"] == "forensics_finished"
    )
    assert finished["matches"] == 1
    assert names.index("forensics_started") > names.index("llm_finished")
    assert names.index("forensics_finished") < names.index("report_written")


def test_disabled_by_default_zero_impact(tmp_path: Path) -> None:
    """默认关闭：无取证 issue/事件/目录，事件序列与基线一致。"""
    root = _paper_dir(tmp_path)
    out_root = tmp_path / "reports"
    stream = io.StringIO()
    summary = run_review(
        [root],
        cfg=_cfg(enabled=False),
        prompt=_PROMPT,
        output_dir=out_root,
        cache_root=tmp_path / "cache",
        llm_client=_make_client(),
        cloud_extractors={},
        emit=EventEmitter(stream=stream),
    )
    assert summary.ok_count == 1
    report_dir = summary.outcomes[0].report_dir
    assert report_dir is not None
    data = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    assert data["issues"] == []
    assert "forensics" not in data["run"]
    assert not (report_dir / "forensics").exists()
    names = [event["event"] for event in _events(stream)]
    assert names == [
        "run_started",
        "paper_started",
        "extract_started",
        "extract_finished",
        "llm_started",
        "llm_plan",
        "llm_finished",
        "report_written",
        "paper_finished",
        "run_finished",
    ]


def test_disclosure_downgrades_to_limitations(tmp_path: Path) -> None:
    """正文含 simulated：降级 limitations，不进 issues、无复现包。"""
    root = _paper_dir(tmp_path, disclosure=True)
    out_root = tmp_path / "reports"
    summary = run_review(
        [root],
        cfg=_cfg(enabled=True),
        prompt=_PROMPT,
        output_dir=out_root,
        cache_root=tmp_path / "cache",
        llm_client=_make_client(),
        cloud_extractors={},
    )
    assert summary.ok_count == 1
    report_dir = summary.outcomes[0].report_dir
    assert report_dir is not None
    data = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    assert data["issues"] == []
    assert any("已披露，不告警" in item for item in data["limitations"])
    assert data["run"]["forensics"]["disclosed"] >= 1
    assert data["run"]["forensics"]["matches"] == 0
    assert not (report_dir / "forensics").exists()


def test_stage_pdf_table_channel_grade_a(tmp_path: Path) -> None:
    """PDF 文本层 Markdown 表通道：seed-42 命中 A 级。"""
    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(_pdf_factory.single_column_pdf())
    paper = PaperSpec(
        paper_id="paper_deadbeef",
        source_name="paper",
        documents=(_document_spec(pdf_path, "main"),),
    )
    markdown = _pdf_acquire_factory.seed42_markdown(30, 2)
    outcome = run_forensics_stage(
        paper,
        markdown_by_file={"paper.pdf": markdown},
        cfg=_cfg(enabled=True),
        report_dir=tmp_path / "reports" / paper.paper_id,
        vector_max_pages=0,
    )
    assert outcome.candidate_count == 1
    assert outcome.match_count == 1
    issue = outcome.issues[0]
    assert issue.category == "rng_seed_replay"
    assert issue.evidence_grade == "A"
    assert "table=1" in issue.evidence[0].location
    assert outcome.report_subdir is not None
    assert (outcome.report_subdir / "replay.py").is_file()


def test_stage_dual_channel_partial_caps_grade_b(tmp_path: Path) -> None:
    """双通道部分一致：仅一致值计证据且封顶 B 级。"""
    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(_pdf_factory.single_column_pdf())
    paper = PaperSpec(
        paper_id="paper_deadbeef",
        source_name="paper",
        documents=(_document_spec(pdf_path, "main"),),
    )
    values = _si_factory.seed42_normal(30, 2)
    header = "| value |\n| --- |\n"
    local_md = header + "".join(f"| {v} |\n" for v in values)
    perturbed = [*values[:-1], values[-1] + 0.5]
    ocr_md = header + "".join(f"| {v} |\n" for v in perturbed)
    outcome = run_forensics_stage(
        paper,
        markdown_by_file={"paper.pdf": ocr_md},
        local_markdown_by_file={"paper.pdf": local_md},
        cfg=_cfg(enabled=True),
        vector_max_pages=0,
    )
    assert outcome.candidate_count == 1
    assert outcome.match_count == 1
    issue = outcome.issues[0]
    assert issue.evidence_grade == "B"
    assert issue.severity == "minor"
    assert "需人工复核" in issue.rationale
    assert "agreement=partial" in issue.evidence[0].location


def test_stage_vector_channel_grade_a(tmp_path: Path) -> None:
    """矢量散点坐标通道：x 列 seed-42 命中 A 级。"""
    pdf_path = tmp_path / "scatter.pdf"
    _pdf_acquire_factory.write_vector_pdf(
        pdf_path, _pdf_acquire_factory.vector_scatter_points(30)
    )
    paper = PaperSpec(
        paper_id="scatter_deadbeef",
        source_name="scatter",
        documents=(_document_spec(pdf_path, "main"),),
    )
    outcome = run_forensics_stage(
        paper,
        markdown_by_file={},
        cfg=_cfg(enabled=True),
        report_dir=tmp_path / "reports" / paper.paper_id,
    )
    assert outcome.candidate_count >= 1
    assert outcome.match_count >= 1
    seeds = {
        int(issue.title.split("seed=")[1].split(")")[0])
        for issue in outcome.issues
    }
    assert 42 in seeds
    assert all(issue.evidence_grade in ("A", "B") for issue in outcome.issues)
    assert outcome.report_subdir is not None
    assert (outcome.report_subdir / "replay.py").is_file()
