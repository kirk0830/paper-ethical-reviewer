"""PDF 通道文本层提取 → 受约束沙箱重放端到端集成测试。"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

from paper_ethical_reviewer.forensics.pdf_acquire import (
    extract_tables_from_markdown,
)
from paper_ethical_reviewer.forensics.sandbox import run_replay_sandboxed
from paper_ethical_reviewer.forensics.schema import ReplayHypothesis
from paper_ethical_reviewer.forensics.seeds import common_seeds

pytestmark = pytest.mark.integration


def _load_factory() -> ModuleType:
    """从 fixtures 目录加载合成 PDF 通道工厂模块。

    Returns:
        已执行的 pdf_acquire_factory 模块。
    """
    path = (
        Path(__file__).resolve().parents[1]
        / "fixtures"
        / "pdf_acquire_factory.py"
    )
    spec = importlib.util.spec_from_file_location(
        "pdf_acquire_factory",
        path,
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("无法加载 pdf_acquire_factory")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_factory = _load_factory()


def test_markdown_extract_then_sandbox_replay_grade_a() -> None:
    """合成 seed-42 Markdown 表提取后经沙箱重放命中 A 级。"""
    markdown = _factory.seed42_markdown(30, 2)
    acquired = extract_tables_from_markdown(markdown, source="paper.pdf")
    assert len(acquired) == 1
    item = acquired[0]
    assert "table=1" in item.sequence.location
    assert "column_name=value" in item.sequence.location
    hyp = ReplayHypothesis(
        generator="legacy",
        distribution="normal",
        seeds=common_seeds(),
        precision=item.precision,
        max_offset=1024,
    )
    matches = run_replay_sandboxed(
        item.sequence,
        hyp,
        timeout_s=120,
    )
    assert len(matches) == 1
    match = matches[0]
    assert match.seed == 42
    assert match.generator == "legacy"
    assert match.distribution == "normal"
    assert match.grade == "A"
    assert match.n >= 20
    assert match.excess_bits >= 30.0
