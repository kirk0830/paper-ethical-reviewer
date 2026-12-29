"""合成 PDF 通道测试样本的可复现工厂（Markdown 表格 + 矢量散点 PDF）。

所有样本均由固定种子确定性生成，不依赖真实论文数据。可直接作为
脚本运行，把样例 Markdown 表格与矢量散点 PDF 写入指定目录（默认
当前目录）：

``pixi run python tests/fixtures/pdf_acquire_factory.py --out-dir scratch``
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

import numpy as np

PAGE_WIDTH = 612.0
PAGE_HEIGHT = 792.0
DEFAULT_MARKER_SIZE = 2.0


def normal_samples(seed: int, n: int = 30, decimals: int = 2) -> list[float]:
    """生成 numpy legacy 标准正态样本。

    Args:
        seed: RandomState 种子。
        n: 样本点数。
        decimals: 保留小数位。

    Returns:
        舍入后的数值列表。
    """
    raw = np.random.RandomState(seed).standard_normal(n)
    return [float(x) for x in np.round(raw, decimals)]


def seed42_normal(n: int = 30, decimals: int = 2) -> list[float]:
    """生成 legacy seed-42 标准正态样本。

    Args:
        n: 样本点数。
        decimals: 保留小数位。

    Returns:
        舍入后的数值列表。
    """
    return normal_samples(42, n, decimals)


def markdown_table(
    headers: Sequence[str],
    rows: Sequence[Sequence[object]],
) -> str:
    """构造 Markdown 管道表格文本。

    Args:
        headers: 表头单元格列表。
        rows: 数据行列表。

    Returns:
        Markdown 表格字符串（末尾含换行）。
    """
    lines = [
        "| " + " | ".join(str(cell) for cell in headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        cells = " | ".join(str(cell) for cell in row)
        lines.append(f"| {cells} |")
    return "\n".join(lines) + "\n"


def seed42_markdown(n: int = 30, decimals: int = 2) -> str:
    """构造含 seed-42 数值列（2 位小数）的 Markdown 表格。

    Args:
        n: 数据行数。
        decimals: 保留小数位。

    Returns:
        含 ``sample`` 与 ``value`` 两列的 Markdown 文本。
    """
    values = seed42_normal(n, decimals)
    rows = [[f"s{index + 1}", value] for index, value in enumerate(values)]
    return markdown_table(["sample", "value"], rows)


def vector_scatter_points(
    n: int = 30,
) -> list[tuple[float, float]]:
    """生成已知坐标的合成散点（x 来自 seed-42，y 来自 seed-1234）。

    x 坐标按 ``300 + 10·z42`` 做仿射缩放平移，y 坐标按
    ``400 + 10·z1234``，因此 x/y 列可分别被 seed-42/1234 重放命中。

    Args:
        n: 散点数量。

    Returns:
        ``(x, y)`` 坐标列表（PDF 点单位，保绘制顺序）。
    """
    xs = normal_samples(42, n, 2)
    ys = normal_samples(1234, n, 2)
    return [
        (300.0 + 10.0 * x_value, 400.0 + 10.0 * y_value)
        for x_value, y_value in zip(xs, ys, strict=True)
    ]


def build_vector_pdf(
    points: Sequence[tuple[float, float]],
    *,
    marker_size: float = DEFAULT_MARKER_SIZE,
    include_axes: bool = True,
) -> bytes:
    """构造含闭合填充方形散点标记的最小 PDF。

    每个散点用 ``re f`` 绘制为独立闭合填充路径，按输入顺序写入
    content stream；可选在散点前绘制一条描边轴线（``m l S``）用于
    验证非闭合描边路径被过滤。

    Args:
        points: 散点中心坐标列表（保绘制顺序）。
        marker_size: 方形标记边长（PDF 点）。
        include_axes: 是否加入描边轴线。

    Returns:
        完整 PDF 字节流。
    """
    half = marker_size / 2.0
    lines: list[bytes] = []
    if include_axes:
        lines.append(b"0 0 0 RG 72 72 m 540 72 l S")
    lines.append(b"0 0 0 rg")
    for x_value, y_value in points:
        left = x_value - half
        bottom = y_value - half
        lines.append(
            (
                f"{left:.6f} {bottom:.6f} "
                f"{marker_size:.6f} {marker_size:.6f} re f"
            ).encode("ascii")
        )
    content = b"\n".join(lines) + b"\n"
    objects = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 "
            + f"{PAGE_WIDTH:g} {PAGE_HEIGHT:g}".encode("ascii")
            + b"] /Resources << >> /Contents 4 0 R >>"
        ),
        4: (
            f"<< /Length {len(content)} >>\nstream\n".encode("ascii")
            + content
            + b"endstream"
        ),
    }
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: dict[int, int] = {}
    for obj_id in range(1, 5):
        offsets[obj_id] = len(out)
        out.extend(f"{obj_id} 0 obj\n".encode("ascii"))
        out.extend(objects[obj_id])
        out.extend(b"\nendobj\n")
    start_xref = len(out)
    out.extend(b"xref\n0 5\n")
    out.extend(b"0000000000 65535 f \n")
    for obj_id in range(1, 5):
        out.extend(f"{offsets[obj_id]:010d} 00000 n \n".encode("ascii"))
    out.extend(
        (
            f"trailer\n<< /Size 5 /Root 1 0 R >>\n"
            f"startxref\n{start_xref}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(out)


def write_vector_pdf(
    path: Path,
    points: Sequence[tuple[float, float]],
    *,
    marker_size: float = DEFAULT_MARKER_SIZE,
    include_axes: bool = True,
) -> None:
    """把合成矢量散点 PDF 写入文件。

    Args:
        path: 目标 PDF 路径。
        points: 散点中心坐标列表。
        marker_size: 方形标记边长。
        include_axes: 是否加入描边轴线。
    """
    path.write_bytes(
        build_vector_pdf(
            points,
            marker_size=marker_size,
            include_axes=include_axes,
        )
    )


def main(argv: list[str] | None = None) -> int:
    """命令行入口：输出合成 Markdown 表格与矢量散点 PDF。

    Args:
        argv: 命令行参数（默认取 ``sys.argv[1:]``）。

    Returns:
        进程退出码（0 表示成功）。
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "seed42_table.md").write_text(
        seed42_markdown(),
        encoding="utf-8",
    )
    write_vector_pdf(
        out_dir / "vector_scatter.pdf",
        vector_scatter_points(),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
