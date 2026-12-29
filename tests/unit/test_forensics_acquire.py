"""SI/数据文件直读（xlsx/csv/txt）单元测试。"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

from paper_ethical_reviewer.forensics.acquire import (
    AcquisitionResult,
    DataAcquisitionError,
    UnsupportedFileTypeError,
    _xlsx_column_letter,
    acquire_data_file,
    extract_from_data_file,
)
from paper_ethical_reviewer.forensics.replay import replay_sequence
from paper_ethical_reviewer.forensics.schema import (
    CandidateSequence,
    ReplayHypothesis,
)
from paper_ethical_reviewer.forensics.seeds import common_seeds


def _load_factory() -> ModuleType:
    """从 fixtures 目录加载合成 SI 数据工厂模块。

    Returns:
        已执行的 si_data_factory 模块。
    """
    path = (
        Path(__file__).resolve().parents[1] / "fixtures" / "si_data_factory.py"
    )
    spec = importlib.util.spec_from_file_location("si_data_factory", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("无法加载 si_data_factory")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_factory = _load_factory()


def _hypothesis(precision: int = 2) -> ReplayHypothesis:
    """构造 legacy + normal 的默认假设。

    Args:
        precision: 打印小数位。

    Returns:
        使用常用种子集的假设对象。
    """
    return ReplayHypothesis(
        generator="legacy",
        distribution="normal",
        seeds=common_seeds(),
        precision=precision,
        max_offset=1024,
    )


def _assert_seed42_grade_a(
    values: list[float],
    precision: int,
) -> None:
    """断言数值序列重放命中 seed-42 A 级。

    Args:
        values: 待重放的数值序列。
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


def test_xlsx_seed42_extract_replay_grade_a(tmp_path: Path) -> None:
    """Xlsx 直读 seed-42 序列并重放命中 A 级。"""
    path = tmp_path / "seed42.xlsx"
    values = _factory.seed42_normal(30, 2)
    rows = [["value"], *[[value] for value in values]]
    _factory.write_xlsx(path, {"Sheet1": rows})
    result = acquire_data_file(path)
    assert isinstance(result, AcquisitionResult)
    assert result.suffix == ".xlsx"
    assert len(result.sequences) == 1
    acquired = result.sequences[0]
    assert acquired.sequence.values == values
    assert acquired.precision == 2
    assert acquired.sheet == "Sheet1"
    _assert_seed42_grade_a(acquired.sequence.values, acquired.precision)


def test_csv_seed42_extract_replay_grade_a(tmp_path: Path) -> None:
    """Csv 直读 seed-42 序列并重放命中 A 级。"""
    path = tmp_path / "seed42.csv"
    values = _factory.seed42_normal(30, 2)
    _factory.write_csv_rows(path, [["value"], *[[v] for v in values]])
    sequences = extract_from_data_file(path)
    assert len(sequences) == 1
    assert sequences[0].values == values
    _assert_seed42_grade_a(sequences[0].values, 2)


def test_txt_seed42_extract_replay_grade_a(tmp_path: Path) -> None:
    """txt（空白分列）直读 seed-42 序列并重放命中 A 级。"""
    path = tmp_path / "seed42.txt"
    values = _factory.seed42_normal(30, 2)
    _factory.write_txt_rows(path, [["value"], *[[v] for v in values]])
    sequences = extract_from_data_file(path)
    assert len(sequences) == 1
    assert sequences[0].values == values
    _assert_seed42_grade_a(sequences[0].values, 2)


def test_txt_comma_separated_supported(tmp_path: Path) -> None:
    """Txt 逗号分列同样可直读。"""
    path = tmp_path / "comma.txt"
    values = _factory.seed42_normal(30, 2)
    _factory.write_txt_rows(
        path,
        [["id", "value"], *[[f"r{i}", v] for i, v in enumerate(values)]],
        delimiter=",",
    )
    sequences = extract_from_data_file(path)
    assert len(sequences) == 1
    assert sequences[0].values == values


def test_numeric_column_detection_skips_non_numeric(
    tmp_path: Path,
) -> None:
    """混合文本/数值/常量/空/低占比列仅保留数值列。"""
    path = tmp_path / "mixed.xlsx"
    rows: list[list[object]] = [
        ["label", "value", "const", "empty", "note"],
    ]
    values = _factory.seed42_normal(10, 2)
    for index, value in enumerate(values):
        note = 7.5 if index == 0 else f"text{index}"
        rows.append([f"row{index}", value, 1.0, None, note])
    _factory.write_xlsx(path, {"Data": rows})
    result = acquire_data_file(path)
    assert len(result.sequences) == 1
    acquired = result.sequences[0]
    assert acquired.column_name == "value"
    assert acquired.column_ref == "B"
    assert acquired.sequence.values == values


def test_numeric_ratio_threshold_boundary(tmp_path: Path) -> None:
    """有效数值占比 80% 边界：等于 0.8 保留，低于 0.8 丢弃。"""
    path = tmp_path / "ratio.csv"
    rows: list[list[object]] = [["header", "ok80", "no70"]]
    for index in range(10):
        ok = float(index) if index < 8 else "NA"
        bad = float(index) if index < 7 else "NA"
        rows.append(["row", ok, bad])
    _factory.write_csv_rows(path, rows)
    result = acquire_data_file(path)
    names = [item.column_name for item in result.sequences]
    assert names == ["ok80"]
    assert result.sequences[0].column_ref == "2"
    assert len(result.sequences[0].sequence.values) == 8


def test_short_and_constant_columns_skipped(tmp_path: Path) -> None:
    """长度不足 8 与常量列不产出序列。"""
    path = tmp_path / "short_const.csv"
    rows: list[list[object]] = [["short", "const", "ok"]]
    for index in range(10):
        short = float(index) if index < 7 else ""
        const = 2.5
        ok = float(index) * 0.5 + 0.25
        rows.append([short, const, ok])
    _factory.write_csv_rows(path, rows)
    result = acquire_data_file(path)
    assert [item.column_name for item in result.sequences] == ["ok"]


def test_xlsx_location_anchor_contains_sheet_column_rows(
    tmp_path: Path,
) -> None:
    """Xlsx location 含 sheet/列号/列名/行范围/精度锚点。"""
    path = tmp_path / "anchor.xlsx"
    values = _factory.seed42_normal(10, 2)
    rows = [["value"], *[[value] for value in values]]
    _factory.write_xlsx(path, {"Measurement": rows})
    sequence = extract_from_data_file(path)[0]
    location = sequence.location
    assert "file=anchor.xlsx" in location
    assert "sheet=Measurement" in location
    assert "column=A" in location
    assert "column_name=value" in location
    assert "rows=2-11" in location
    assert "precision=2" in location
    assert sequence.document == str(path)


def test_csv_and_txt_anchor_no_sheet(tmp_path: Path) -> None:
    """csv/txt 锚点含列号/行范围且不含 sheet 段。"""
    values = _factory.seed42_normal(10, 2)
    csv_path = tmp_path / "a.csv"
    _factory.write_csv_rows(csv_path, [["v"], *[[v] for v in values]])
    csv_seq = extract_from_data_file(csv_path)[0]
    assert "sheet=" not in csv_seq.location
    assert "column=1" in csv_seq.location
    assert "column_name=v" in csv_seq.location
    assert "rows=2-11" in csv_seq.location
    txt_path = tmp_path / "a.txt"
    _factory.write_txt_rows(txt_path, [[v] for v in values])
    txt_seq = extract_from_data_file(txt_path)[0]
    assert "column=1" in txt_seq.location
    assert "rows=1-10" in txt_seq.location
    assert "column_name=" not in txt_seq.location


def test_multi_sheet_multi_column(tmp_path: Path) -> None:
    """Xlsx 多 sheet 多列各产一条序列且锚点可区分。"""
    path = tmp_path / "multi.xlsx"
    rows_a = [[f"row{i}", 0.1 + i, 1.5 * i + 0.3] for i in range(10)]
    rows_b = [[-0.25 - i * 0.5] for i in range(10)]
    _factory.write_xlsx(
        path,
        {
            "First": [["id", "x", "y"], *rows_a],
            "Second": [["z"], *rows_b],
        },
    )
    result = acquire_data_file(path)
    assert len(result.sequences) == 3
    locations = [item.sequence.location for item in result.sequences]
    assert any("sheet=First" in loc and "column=B" in loc for loc in locations)
    assert any("sheet=First" in loc and "column=C" in loc for loc in locations)
    assert any("sheet=Second" in loc and "column=A" in loc for loc in locations)
    assert result.sequences[0].sequence.values == [row[1] for row in rows_a]
    assert result.sequences[1].sequence.values == [row[2] for row in rows_a]
    assert result.sequences[2].sequence.values == [row[0] for row in rows_b]


def test_precision_metadata_2dp_vs_4dp(tmp_path: Path) -> None:
    """2 位与 4 位小数文件的 precision 元数据正确。"""
    values2 = _factory.seed42_normal(30, 2)
    values4 = _factory.seed42_normal(30, 4)
    path2 = tmp_path / "p2.csv"
    path4 = tmp_path / "p4.csv"
    _factory.write_csv_rows(path2, [["v"], *[[v] for v in values2]])
    _factory.write_csv_rows(path4, [["v"], *[[v] for v in values4]])
    acquired2 = acquire_data_file(path2).sequences[0]
    acquired4 = acquire_data_file(path4).sequences[0]
    assert acquired2.precision == 2
    assert acquired4.precision == 4
    assert "precision=2" in acquired2.sequence.location
    assert "precision=4" in acquired4.sequence.location


def test_xlsx_precision_metadata(tmp_path: Path) -> None:
    """Xlsx 数值列精度元数据按浮点最短表示推断。"""
    values4 = _factory.seed42_normal(30, 4)
    path = tmp_path / "p4.xlsx"
    _factory.write_xlsx(path, {"S": [["v"], *[[v] for v in values4]]})
    acquired = acquire_data_file(path).sequences[0]
    assert acquired.precision == 4


def test_absolute_column_letter_handles_multi_letter() -> None:
    """列号转字母支持多字母列（AA）。"""
    assert _xlsx_column_letter(1) == "A"
    assert _xlsx_column_letter(26) == "Z"
    assert _xlsx_column_letter(27) == "AA"


@pytest.mark.parametrize("name", ["empty.csv", "empty.txt"])
def test_empty_text_files_return_empty_list(
    tmp_path: Path,
    name: str,
) -> None:
    """空 csv/txt 返回空列表。"""
    path = tmp_path / name
    path.write_text("", encoding="utf-8")
    assert extract_from_data_file(path) == []


@pytest.mark.parametrize("name", ["words.csv", "words.txt"])
def test_pure_text_files_return_empty_list(
    tmp_path: Path,
    name: str,
) -> None:
    """纯文本（无数值列）csv/txt 返回空列表。"""
    path = tmp_path / name
    path.write_text(
        "alpha,beta\nfoo,bar\nbaz,qux\n",
        encoding="utf-8",
    )
    assert extract_from_data_file(path) == []


def test_empty_workbook_returns_empty_list(tmp_path: Path) -> None:
    """仅含空白工作表的 xlsx 返回空列表。"""
    path = tmp_path / "empty.xlsx"
    _factory.write_xlsx(path, {"Sheet1": []})
    assert extract_from_data_file(path) == []


@pytest.mark.parametrize("suffix", [".mat", ".docx", ".pdf", ""])
def test_unsupported_suffix_raises(
    tmp_path: Path,
    suffix: str,
) -> None:
    """不支持的或缺失的后缀抛 UnsupportedFileTypeError。"""
    path = tmp_path / f"data{suffix}"
    path.write_bytes(b"x")
    with pytest.raises(UnsupportedFileTypeError):
        acquire_data_file(path)


def test_corrupted_xlsx_raises_clear_error(tmp_path: Path) -> None:
    """损坏 xlsx 抛 DataAcquisitionError 而非底层崩溃。"""
    path = tmp_path / "broken.xlsx"
    path.write_bytes(b"not a real xlsx archive")
    with pytest.raises(DataAcquisitionError):
        acquire_data_file(path)


def test_missing_file_raises_clear_error(tmp_path: Path) -> None:
    """不存在的文件抛 DataAcquisitionError。"""
    with pytest.raises(DataAcquisitionError):
        acquire_data_file(tmp_path / "missing.csv")


def test_uppercase_suffix_supported(tmp_path: Path) -> None:
    """后缀大小写不敏感。"""
    path = tmp_path / "DATA.CSV"
    values = _factory.seed42_normal(10, 2)
    _factory.write_csv_rows(path, [["v"], *[[v] for v in values]])
    result = acquire_data_file(path)
    assert result.suffix == ".csv"
    assert len(result.sequences) == 1


def test_extraction_has_no_file_side_effects(tmp_path: Path) -> None:
    """直读不创建或修改任何文件。"""
    path = tmp_path / "si.csv"
    values = _factory.seed42_normal(10, 2)
    _factory.write_csv_rows(path, [["v"], *[[v] for v in values]])
    before = sorted(item.name for item in tmp_path.iterdir())
    extract_from_data_file(path)
    after = sorted(item.name for item in tmp_path.iterdir())
    assert before == after
