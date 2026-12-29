"""合成 SI/数据文件（xlsx/csv/txt）测试样本的可复现工厂。

所有样本由固定种子确定性生成，不依赖真实论文数据。可作为脚本运行
把样例文件写入指定目录：

``pixi run python tests/fixtures/si_data_factory.py --out-dir scratch``
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

import numpy as np
from openpyxl import Workbook


def seed42_normal(n: int = 30, decimals: int = 2) -> list[float]:
    """生成 legacy seed-42 标准正态样本（舍入到指定小数位）。

    Args:
        n: 样本点数。
        decimals: 保留小数位。

    Returns:
        舍入后的数值列表。
    """
    raw = np.random.RandomState(42).standard_normal(n)
    return [float(x) for x in np.round(raw, decimals)]


def write_xlsx(
    path: Path,
    sheets: dict[str, list[list[object]]],
) -> None:
    """把多工作表二维数据写入 xlsx。

    Args:
        path: 目标 xlsx 路径。
        sheets: 工作表名到行列表的映射。
    """
    workbook = Workbook()
    default = workbook.active
    for index, (name, rows) in enumerate(sheets.items()):
        sheet = default if index == 0 else workbook.create_sheet()
        sheet.title = name
        for row in rows:
            sheet.append(row)
    workbook.save(path)
    workbook.close()


def write_csv_rows(path: Path, rows: list[list[object]]) -> None:
    """把二维数据写入逗号分隔 CSV。

    Args:
        path: 目标 CSV 路径。
        rows: 行列表。
    """
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        for row in rows:
            writer.writerow(row)


def write_txt_rows(
    path: Path,
    rows: list[list[object]],
    delimiter: str = " ",
) -> None:
    """把二维数据写入空白或逗号分列的文本文件。

    Args:
        path: 目标 txt 路径。
        rows: 行列表。
        delimiter: 列分隔符。
    """
    lines = [delimiter.join(str(cell) for cell in row) for row in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_seed42_samples(out_dir: Path) -> dict[str, Path]:
    """在指定目录写出 seed-42 三种格式样例文件。

    Args:
        out_dir: 输出目录（不存在则创建）。

    Returns:
        格式名到文件路径的映射。
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    values = seed42_normal(30, 2)
    rows = [["value"], *[[v] for v in values]]
    xlsx_path = out_dir / "seed42_normal_2dp.xlsx"
    csv_path = out_dir / "seed42_normal_2dp.csv"
    txt_path = out_dir / "seed42_normal_2dp.txt"
    write_xlsx(xlsx_path, {"Sheet1": rows})
    write_csv_rows(csv_path, rows)
    write_txt_rows(txt_path, rows)
    return {"xlsx": xlsx_path, "csv": csv_path, "txt": txt_path}


def main(argv: list[str] | None = None) -> int:
    """命令行入口：输出确定性合成 SI 样例文件。

    Args:
        argv: 命令行参数（默认取 sys.argv[1:]）。

    Returns:
        进程退出码（0 表示成功）。
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    write_seed42_samples(args.out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
