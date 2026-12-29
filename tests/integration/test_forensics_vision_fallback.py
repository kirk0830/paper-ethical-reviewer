"""视觉兜底通道集成测试：光栅 fixture + mock VLM HTTP → B 级证据链。

全部 HTTP 经 ``httpx.MockTransport`` 拦截，不触网、不读真实密钥。
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest

from paper_ethical_reviewer import credentials
from paper_ethical_reviewer.config import AppConfig
from paper_ethical_reviewer.discover import DocumentSpec, PaperSpec
from paper_ethical_reviewer.forensics.stage import run_forensics_stage
from paper_ethical_reviewer.llm import LlmClient

pytestmark = pytest.mark.integration


def _load_factory(name: str) -> ModuleType:
    """从 fixtures 目录加载合成样本工厂模块。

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


def _document_spec(path: Path, role: str) -> DocumentSpec:
    """构造带 sha256 的 DocumentSpec。

    Args:
        path: 文件路径。
        role: 文档角色。

    Returns:
        DocumentSpec。
    """
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return DocumentSpec(path=path, role=role, sha256=digest)


def _cfg() -> AppConfig:
    """构造启用取证、小种子预算的测试配置。

    Returns:
        应用配置。
    """
    return AppConfig(
        forensics={
            "enabled": True,
            "seed_budget": 64,
            "time_budget_s": 120,
        }
    )


def _transcription_content(
    values: list[float],
    *,
    precision: int = 2,
    region: str = "Fig. 1 scatter",
) -> str:
    """构造 VLM 返回的严格 JSON 转录文本。

    Args:
        values: 数值序列。
        precision: 小数位数。
        region: 区域描述。

    Returns:
        JSON 字符串。
    """
    return json.dumps(
        {
            "values": values,
            "precision": precision,
            "region": region,
            "axis_hint": "y-axis",
        },
        ensure_ascii=False,
    )


def _make_vision_client(
    replies: list[str],
    seen: list[dict[str, Any]],
) -> LlmClient:
    """构造按序返回预设文本的 mock HTTP 视觉客户端。

    Args:
        replies: 每次调用依次返回的 content 文本。
        seen: 捕获每次请求 JSON 体的列表（原地追加）。

    Returns:
        带 ``httpx.MockTransport`` 的 ``LlmClient``。
    """
    cursor = {"index": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        seen.append(payload)
        index = cursor["index"]
        content = replies[min(index, len(replies) - 1)]
        cursor["index"] = index + 1
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": content,
                        }
                    }
                ],
                "model": "vlm-test",
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    return LlmClient(
        "https://vision.example/v1",
        "sk-test-secret",
        "vlm-test",
        transport=httpx.MockTransport(handler),
        sleep=lambda _seconds: None,
        max_retries=0,
    )


def _assert_image_request(payload: dict[str, Any]) -> None:
    """断言请求消息含图像 data URL 部分与转录提示词。

    Args:
        payload: 请求 JSON 体。
    """
    messages = payload["messages"]
    parts = messages[0]["content"]
    kinds = [part["type"] for part in parts]
    assert kinds == ["text", "image_url"]
    assert "转录" in parts[0]["text"]
    url = parts[1]["image_url"]["url"]
    assert url.startswith("data:image/png;base64,")


def _raster_paper(tmp_path: Path) -> PaperSpec:
    """构造仅含单页光栅 PDF 的 PaperSpec。

    Args:
        tmp_path: 临时目录。

    Returns:
        PaperSpec。
    """
    pdf_path = tmp_path / "raster.pdf"
    pdf_path.write_bytes(_pdf_factory.raster_image_pdf(1))
    return PaperSpec(
        paper_id="raster_deadbeef",
        source_name="raster",
        documents=(_document_spec(pdf_path, "main"),),
    )


def test_raster_pure_grade_b_and_replay_package(tmp_path: Path) -> None:
    """纯光栅页 mock VLM k=3 一致 → B 级 issue + 可重跑复现包。"""
    values = _si_factory.seed42_normal(30, 2)
    replies = [_transcription_content(values)] * 3
    seen: list[dict[str, Any]] = []
    paper = _raster_paper(tmp_path)
    report_dir = tmp_path / "reports" / paper.paper_id
    outcome = run_forensics_stage(
        paper,
        markdown_by_file={},
        cfg=_cfg(),
        vision_client=_make_vision_client(replies, seen),
        report_dir=report_dir,
        vector_max_pages=0,
    )
    assert len(seen) == 3
    for payload in seen:
        _assert_image_request(payload)
    assert outcome.raster_candidate_count == 1
    assert outcome.raster_transcribed_count == 1
    assert outcome.candidate_count == 1
    assert outcome.match_count == 1
    issue = outcome.issues[0]
    assert issue.category == "rng_seed_replay"
    assert issue.evidence_grade == "B"
    assert issue.severity == "minor"
    assert "需人工复核" in issue.rationale
    assert "精确吻合" in issue.rationale
    assert "造假" not in issue.title
    location = issue.evidence[0].location
    assert "channel=raster" in location
    assert "page=1" in location
    assert "k=3" in location
    assert "vote_partial=0.000" in location
    assert "agreement=" not in location
    forensics_dir = report_dir / "forensics"
    replay_path = forensics_dir / "replay.py"
    compare_path = forensics_dir / "compare.csv"
    assert replay_path.is_file()
    assert compare_path.is_file()
    assert outcome.report_subdir == forensics_dir
    proc = subprocess.run(
        [sys.executable, "-I", str(replay_path)],
        capture_output=True,
        timeout=120,
        cwd=tmp_path,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    assert "grade=B" in proc.stdout.decode("utf-8", "replace")


def test_raster_cross_channel_si_agreement_caps_b(tmp_path: Path) -> None:
    """同图存在 SI 序列且与光栅投票一致：仅一致值计证据并封顶 B。"""
    values = _si_factory.seed42_normal(30, 2)
    si_path = tmp_path / "seed42.xlsx"
    rows = [["value"], *[[value] for value in values]]
    _si_factory.write_xlsx(si_path, {"Sheet1": rows})
    pdf_path = tmp_path / "raster.pdf"
    pdf_path.write_bytes(_pdf_factory.raster_image_pdf(1))
    paper = PaperSpec(
        paper_id="raster_deadbeef",
        source_name="raster",
        documents=(_document_spec(pdf_path, "main"),),
        data_documents=(_document_spec(si_path, "si"),),
    )
    seen: list[dict[str, Any]] = []
    replies = [_transcription_content(values)] * 3
    outcome = run_forensics_stage(
        paper,
        markdown_by_file={},
        cfg=_cfg(),
        vision_client=_make_vision_client(replies, seen),
        report_dir=tmp_path / "reports" / paper.paper_id,
        vector_max_pages=0,
    )
    assert len(seen) == 3
    assert outcome.raster_transcribed_count == 1
    raster_issues = [
        issue
        for issue in outcome.issues
        if "channel=raster" in (issue.evidence[0].location)
    ]
    assert len(raster_issues) == 1
    raster_issue = raster_issues[0]
    assert raster_issue.evidence_grade == "B"
    assert "agreement=agree" in raster_issue.evidence[0].location
    assert outcome.match_count == 2


def test_raster_k3_vote_drops_outlier_point(tmp_path: Path) -> None:
    """第 3 次转录单点分歧：该点被丢弃并记 partial 比例。"""
    values = _si_factory.seed42_normal(30, 2)
    perturbed_a = [*values[:-1], values[-1] + 0.5]
    perturbed_b = [*values[:-1], values[-1] - 0.5]
    replies = [
        _transcription_content(values),
        _transcription_content(perturbed_a),
        _transcription_content(perturbed_b),
    ]
    seen: list[dict[str, Any]] = []
    paper = _raster_paper(tmp_path)
    outcome = run_forensics_stage(
        paper,
        markdown_by_file={},
        cfg=_cfg(),
        vision_client=_make_vision_client(replies, seen),
        vector_max_pages=0,
    )
    assert len(seen) == 3
    assert outcome.raster_transcribed_count == 1
    assert outcome.match_count == 1
    assert any("丢弃 1/30" in item for item in outcome.limitations)
    assert "vote_partial=0.033" in outcome.issues[0].evidence[0].location


def test_raster_only_two_valid_calls_still_votes(
    tmp_path: Path,
) -> None:
    """3 次调用中 1 次无效 JSON：2 份有效仍可投票。"""
    values = _si_factory.seed42_normal(30, 2)
    replies = [
        _transcription_content(values),
        "not json at all",
        _transcription_content(values),
    ]
    seen: list[dict[str, Any]] = []
    paper = _raster_paper(tmp_path)
    outcome = run_forensics_stage(
        paper,
        markdown_by_file={},
        cfg=_cfg(),
        vision_client=_make_vision_client(replies, seen),
        vector_max_pages=0,
    )
    assert len(seen) == 3
    assert outcome.raster_transcribed_count == 1
    assert outcome.match_count == 1
    assert outcome.issues[0].evidence_grade == "B"


def test_raster_below_two_valid_calls_disabled_page(
    tmp_path: Path,
) -> None:
    """3 次调用仅 1 次有效：不足 2/3，未计证据并记 limitation。"""
    values = _si_factory.seed42_normal(30, 2)
    replies = [
        _transcription_content(values),
        "garbage",
        "still garbage",
    ]
    seen: list[dict[str, Any]] = []
    paper = _raster_paper(tmp_path)
    outcome = run_forensics_stage(
        paper,
        markdown_by_file={},
        cfg=_cfg(),
        vision_client=_make_vision_client(replies, seen),
        vector_max_pages=0,
    )
    assert outcome.raster_candidate_count == 1
    assert outcome.raster_transcribed_count == 0
    assert outcome.issues == []
    assert any("有效转录 1/3 次" in item for item in outcome.limitations)


def test_raster_vision_unconfigured_guidance_no_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """视觉未配置：禁用通道并记引导 limitation，不抛错。"""
    for name in (
        "PAPER_REVIEW_LLM_API_KEY",
        "OPENAI_API_KEY",
        "PARATERA_QIAO_API",
        "PARATERA_MAAS_URL",
        "PAPER_REVIEW_LLM_BASE_URL",
        "PAPER_REVIEW_LLM_MODEL",
        "PAPER_REVIEW_FORENSICS_VISION_BASE_URL",
        "PAPER_REVIEW_FORENSICS_VISION_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(credentials, "get_secret", lambda _name: None)
    paper = _raster_paper(tmp_path)
    outcome = run_forensics_stage(
        paper,
        markdown_by_file={},
        cfg=_cfg(),
        vector_max_pages=0,
    )
    assert outcome.issues == []
    assert outcome.raster_candidate_count == 1
    assert outcome.raster_transcribed_count == 0
    assert any(
        "视觉端点未配置" in item and "config set" in item
        for item in outcome.limitations
    )


def test_raster_page_skipped_when_vector_channel_has_sequence(
    tmp_path: Path,
) -> None:
    """同页矢量通道已取到序列时该页不作为光栅候选。"""
    points = _pdf_acquire_factory.vector_scatter_points(30)
    pdf_path = tmp_path / "scatter.pdf"
    _pdf_acquire_factory.write_vector_pdf(pdf_path, points)
    # 页面无图像对象 → 光栅候选为 0（矢量通道正常出 A 级）。
    digest = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    paper = PaperSpec(
        paper_id="scatter_deadbeef",
        source_name="scatter",
        documents=(DocumentSpec(path=pdf_path, role="main", sha256=digest),),
    )
    seen: list[dict[str, Any]] = []
    client = _make_vision_client(
        [_transcription_content([1.0])],
        seen,
    )
    outcome = run_forensics_stage(
        paper,
        markdown_by_file={},
        cfg=_cfg(),
        vision_client=client,
    )
    assert outcome.raster_candidate_count == 0
    assert seen == []
    assert any(issue.evidence_grade == "A" for issue in outcome.issues)
