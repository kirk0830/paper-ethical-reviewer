"""取证 PDF 通道单元测试（Markdown 表格提取、双通道对表、矢量坐标）。"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

from paper_ethical_reviewer.forensics.pdf_acquire import (
    PdfAcquisitionError,
    agree_sequences,
    extract_tables_from_markdown,
    extract_vector_coordinates,
)
from paper_ethical_reviewer.forensics.replay import replay_sequence
from paper_ethical_reviewer.forensics.schema import (
    CandidateSequence,
    ReplayHypothesis,
)
from paper_ethical_reviewer.forensics.seeds import common_seeds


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


def _hypothesis(
    precision: int,
    *,
    seeds: list[int] | None = None,
) -> ReplayHypothesis:
    """构造 legacy + normal 的重放假设。

    Args:
        precision: 打印小数位。
        seeds: 种子列表；None 时使用常用种子集。

    Returns:
        假设对象。
    """
    return ReplayHypothesis(
        generator="legacy",
        distribution="normal",
        seeds=common_seeds() if seeds is None else seeds,
        precision=precision,
        max_offset=1024,
    )


def _assert_seed42_grade_a(values: list[float], precision: int) -> None:
    """断言序列重放命中 seed-42 A 级。

    Args:
        values: 待重放数值序列。
        precision: 假设精度。
    """
    matches = replay_sequence(
        CandidateSequence(values=values),
        _hypothesis(precision),
    )
    assert len(matches) == 1
    match = matches[0]
    assert match.seed == 42
    assert match.generator == "legacy"
    assert match.distribution == "normal"
    assert match.grade == "A"
    assert match.n >= 20
    assert match.excess_bits >= 30.0


def test_markdown_seed42_extract_replay_grade_a() -> None:
    """Markdown 表格提取 seed-42 序列并重放命中 A 级。"""
    markdown = _factory.seed42_markdown(30, 2)
    sequences = extract_tables_from_markdown(markdown, source="paper.pdf")
    assert len(sequences) == 1
    acquired = sequences[0]
    values = _factory.seed42_normal(30, 2)
    assert acquired.column_name == "value"
    assert acquired.sequence.values == values
    assert acquired.precision == 2
    assert acquired.sequence.document == "paper.pdf"
    location = acquired.sequence.location
    assert "file=paper.pdf" in location
    assert "table=1" in location
    assert "column=2" in location
    assert "column_name=value" in location
    assert "rows=3-32" in location
    assert "precision=2" in location
    _assert_seed42_grade_a(acquired.sequence.values, acquired.precision)


def test_markdown_numeric_column_detection_reuses_framework() -> None:
    """文本/常量/空/低占比列与表头跳过，仅保留数值列。"""
    values = _factory.seed42_normal(10, 2)
    rows: list[list[object]] = []
    for index, value in enumerate(values):
        note = 7.5 if index == 0 else f"text{index}"
        rows.append([f"r{index}", 1.0, "", note, value])
    markdown = _factory.markdown_table(
        ["id", "const", "empty", "note", "value"],
        rows,
    )
    sequences = extract_tables_from_markdown(markdown, source="t.pdf")
    assert len(sequences) == 1
    acquired = sequences[0]
    assert acquired.column_name == "value"
    assert acquired.column_ref == "5"
    assert acquired.sequence.values == values


def test_markdown_ratio_short_const_columns_skipped() -> None:
    """占比阈值 0.8、长度不足 8 与常量列在 Markdown 通道同样生效。"""
    rows: list[list[object]] = []
    for index in range(10):
        ok80 = float(index) if index < 8 else "NA"
        no70 = float(index) if index < 7 else "NA"
        short = float(index) if index < 5 else ""
        const = 2.5
        rows.append([ok80, no70, short, const])
    markdown = _factory.markdown_table(
        ["ok80", "no70", "short", "const"],
        rows,
    )
    sequences = extract_tables_from_markdown(markdown, source="t.pdf")
    names = [item.column_name for item in sequences]
    assert names == ["ok80"]
    assert sequences[0].column_ref == "1"
    assert len(sequences[0].sequence.values) == 8


def test_markdown_multiple_tables_with_page_anchors() -> None:
    """多表编号递增，页码锚点与源行号写入 location。"""
    table_one = _factory.markdown_table(
        ["sample", "value"],
        [[f"s{i}", v] for i, v in enumerate(_factory.seed42_normal(12, 2))],
    )
    table_two = _factory.markdown_table(
        ["id", "y"],
        [
            [f"p{i}", v]
            for i, v in enumerate(_factory.normal_samples(1234, 10, 2))
        ],
    )
    markdown = (
        "<!-- page: 2 -->\n"
        "Intro text before tables.\n"
        + table_one
        + "\n<!-- page: 4 -->\n"
        + table_two
    )
    sequences = extract_tables_from_markdown(markdown, source="supp.pdf")
    assert len(sequences) == 2
    first, second = sequences
    assert "table=1" in first.sequence.location
    assert "page=2" in first.sequence.location
    assert "column_name=value" in first.sequence.location
    assert "rows=5-16" in first.sequence.location
    assert "table=2" in second.sequence.location
    assert "page=4" in second.sequence.location
    assert "column_name=y" in second.sequence.location
    assert second.sequence.document == "supp.pdf"


def test_markdown_table_without_surrounding_pipes() -> None:
    """无首尾竖线的管道表同样可解析。"""
    values = _factory.seed42_normal(10, 2)
    lines = ["sample | value", "--- | ---"]
    lines.extend(f"s{i} | {value}" for i, value in enumerate(values))
    sequences = extract_tables_from_markdown(
        "\n".join(lines) + "\n",
        source="bare.md",
    )
    assert len(sequences) == 1
    assert sequences[0].sequence.values == values
    assert "column=2" in sequences[0].sequence.location


def test_markdown_malformed_or_missing_tables_return_empty() -> None:
    """无表格、缺分隔行与畸形分隔行不崩溃并返回空列表。"""
    samples = [
        "Just plain text with | a pipe but no table.\n",
        "| a | b |\nnot a separator\n| 1 | 2 |\n",
        "| a | b |\n| --x | --- |\n| 1 | 2 |\n",
        "| a | b |\n| --- | --- |\n",
        "",
    ]
    for markdown in samples:
        assert extract_tables_from_markdown(markdown, source="bad.md") == []


def test_markdown_ragged_rows_do_not_crash() -> None:
    """单元格数不齐的表格仍稳健解析（按实际宽度提取）。"""
    values = _factory.seed42_normal(10, 2)
    lines = ["| sample | value |", "| --- | --- |"]
    for index, value in enumerate(values):
        if index % 3 == 0:
            lines.append(f"| s{index} | {value} | extra |")
        elif index % 3 == 1:
            lines.append(f"| s{index} | {value} |")
        else:
            lines.append(f"| s{index} | {value}")
    sequences = extract_tables_from_markdown(
        "\n".join(lines) + "\n",
        source="ragged.md",
    )
    assert len(sequences) == 1
    assert sequences[0].sequence.values == values


def test_agree_identical_channels_consistent_grade_a() -> None:
    """两份相同数值 Markdown 双通道比对完全一致且上限 A。"""
    markdown = _factory.seed42_markdown(30, 2)
    local = extract_tables_from_markdown(markdown, source="local.pdf")
    ocr = extract_tables_from_markdown(markdown, source="ocr.md")
    result = agree_sequences(local, ocr, tol=1e-3)
    assert len(result.items) == 1
    item = result.items[0]
    assert item.status == "agree"
    assert item.grade_cap == "A"
    assert item.mismatched_indices == ()
    assert item.max_abs_diff == 0.0
    assert list(item.agreed_values) == _factory.seed42_normal(30, 2)
    candidates = result.evidence_candidates()
    assert len(candidates) == 1
    assert candidates[0].values == _factory.seed42_normal(30, 2)
    assert "agreement=agree" in candidates[0].location


def test_agree_modified_values_marked_cap_b() -> None:
    """OCR 改动若干值时标记不一致索引，仅一致值计证据并封顶 B。"""
    values = _factory.seed42_normal(12, 2)
    local_md = _factory.markdown_table(
        ["sample", "value"],
        [[f"s{i}", v] for i, v in enumerate(values)],
    )
    changed = list(values)
    changed[2] = round(changed[2] + 1.5, 2)
    changed[7] = round(changed[7] - 2.0, 2)
    ocr_md = _factory.markdown_table(
        ["sample", "value"],
        [[f"s{i}", v] for i, v in enumerate(changed)],
    )
    local = extract_tables_from_markdown(local_md, source="local.pdf")
    ocr = extract_tables_from_markdown(ocr_md, source="ocr.md")
    result = agree_sequences(local, ocr, tol=0.01)
    assert len(result.items) == 1
    item = result.items[0]
    assert item.status == "partial"
    assert item.grade_cap == "B"
    assert item.mismatched_indices == (2, 7)
    assert len(item.agreed_values) == len(values) - 2
    assert item.max_abs_diff == pytest.approx(2.0)
    candidates = result.evidence_candidates()
    assert len(candidates) == 1
    assert len(candidates[0].values) == len(values) - 2
    assert values[2] not in candidates[0].values
    assert "agreement=partial" in candidates[0].location


def test_agree_length_mismatch_caps_b() -> None:
    """长度不同但重叠前缀一致时标记缺失索引并封顶 B。"""
    values = _factory.seed42_normal(20, 2)
    local_md = _factory.markdown_table(
        ["sample", "value"],
        [[f"s{i}", v] for i, v in enumerate(values)],
    )
    ocr_md = _factory.markdown_table(
        ["sample", "value"],
        [[f"s{i}", v] for i, v in enumerate(values[:15])],
    )
    local = extract_tables_from_markdown(local_md, source="local.pdf")
    ocr = extract_tables_from_markdown(ocr_md, source="ocr.md")
    result = agree_sequences(local, ocr, tol=1e-3)
    item = result.items[0]
    assert item.status == "partial"
    assert item.grade_cap == "B"
    assert item.mismatched_indices == (15, 16, 17, 18, 19)
    assert len(item.agreed_values) == 15


def test_agree_full_mismatch_and_single_channel_cap_c() -> None:
    """全不一致、仅单通道均不可计证据且上限 C。"""
    values = _factory.seed42_normal(12, 2)
    local_md = _factory.markdown_table(
        ["sample", "value"],
        [[f"s{i}", v] for i, v in enumerate(values)],
    )
    other_md = _factory.markdown_table(
        ["sample", "value"],
        [[f"s{i}", float(i) + 100.5] for i in range(12)],
    )
    local = extract_tables_from_markdown(local_md, source="local.pdf")
    other = extract_tables_from_markdown(other_md, source="ocr.md")
    mismatch = agree_sequences(local, other, tol=0.01)
    item = mismatch.items[0]
    assert item.status == "mismatch"
    assert item.grade_cap == "C"
    assert item.agreed_values == ()
    assert mismatch.evidence_candidates() == []
    local_only = agree_sequences(local, [], tol=0.01)
    assert local_only.items[0].status == "local_only"
    assert local_only.items[0].grade_cap == "C"
    assert local_only.evidence_candidates() == []
    ocr_only = agree_sequences([], other, tol=0.01)
    assert ocr_only.items[0].status == "ocr_only"
    assert ocr_only.items[0].grade_cap == "C"


def test_agree_aligns_columns_by_name_across_tables() -> None:
    """表序不同但列名一致时仍可对齐比较。"""
    values = _factory.seed42_normal(12, 2)
    first = _factory.markdown_table(
        ["other", "value"],
        [[f"x{i}", v] for i, v in enumerate(values)],
    )
    second = "| note |\n| --- |\n| hello |\n"
    local_md = first + "\n" + second
    ocr_md = second + "\n" + first
    local = extract_tables_from_markdown(local_md, source="local.pdf")
    ocr = extract_tables_from_markdown(ocr_md, source="ocr.md")
    result = agree_sequences(local, ocr, tol=1e-3)
    agree_items = [item for item in result.items if item.status == "agree"]
    assert len(agree_items) == 1
    assert agree_items[0].local is not None
    assert all(
        item.local is not None
        for item in result.items
        if item.local is not None and item.local.column_name == "value"
    )


def test_agree_rejects_invalid_tolerance() -> None:
    """容差 tol 为负或非有限时抛 ValueError。"""
    for tol in (-0.1, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            agree_sequences([], [], tol=tol)


def test_vector_extract_matches_truth_order_and_anchor(
    tmp_path: Path,
) -> None:
    """合成矢量散点 PDF 提取坐标与真值一致、保绘制顺序且跳过轴线。"""
    points = _factory.vector_scatter_points(30)
    pdf_path = tmp_path / "scatter.pdf"
    _factory.write_vector_pdf(pdf_path, points, include_axes=True)
    sequences = extract_vector_coordinates(pdf_path, page_index=0)
    by_name = {item.column_name: item for item in sequences}
    assert set(by_name) == {"x", "y"}
    xs = by_name["x"].sequence.values
    ys = by_name["y"].sequence.values
    assert len(xs) == 30
    assert len(ys) == 30
    assert xs == pytest.approx([point[0] for point in points], abs=1e-3)
    assert ys == pytest.approx([point[1] for point in points], abs=1e-3)
    location = by_name["x"].sequence.location
    assert "file=scatter.pdf" in location
    assert "page=1" in location
    assert "channel=vector" in location
    assert "column=1" in location
    assert "column_name=x" in location
    assert "rows=2-31" in location
    assert by_name["x"].sequence.document == str(pdf_path)
    _assert_seed42_grade_a(xs, by_name["x"].precision)


def test_vector_y_column_replays_seed1234(tmp_path: Path) -> None:
    """合成矢量散点 y 列重放命中 seed-1234 A 级。"""
    pdf_path = tmp_path / "scatter.pdf"
    _factory.write_vector_pdf(pdf_path, _factory.vector_scatter_points(30))
    sequences = extract_vector_coordinates(pdf_path, page_index=0)
    y_item = next(item for item in sequences if item.column_name == "y")
    matches = replay_sequence(
        y_item.sequence,
        _hypothesis(y_item.precision),
    )
    assert len(matches) == 1
    assert matches[0].seed == 1234
    assert matches[0].grade == "A"


def test_vector_no_paths_returns_empty(tmp_path: Path) -> None:
    """无闭合填充路径的 PDF 返回空列表。"""
    pdf_path = tmp_path / "empty_paths.pdf"
    _factory.write_vector_pdf(
        pdf_path,
        [],
        include_axes=True,
    )
    assert extract_vector_coordinates(pdf_path, page_index=0) == []


def test_vector_missing_corrupt_and_page_range_errors(
    tmp_path: Path,
) -> None:
    """文件缺失、损坏与页码越界抛 PdfAcquisitionError。"""
    with pytest.raises(PdfAcquisitionError):
        extract_vector_coordinates(tmp_path / "missing.pdf")
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"not a pdf")
    with pytest.raises(PdfAcquisitionError):
        extract_vector_coordinates(broken)
    good = tmp_path / "good.pdf"
    _factory.write_vector_pdf(good, _factory.vector_scatter_points(10))
    with pytest.raises(PdfAcquisitionError):
        extract_vector_coordinates(good, page_index=1)
    with pytest.raises(PdfAcquisitionError):
        extract_vector_coordinates(good, page_index=-1)
