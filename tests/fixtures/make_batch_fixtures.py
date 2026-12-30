"""生成 tests/fixtures/batch 下的三篇批处理自造论文夹具。

每个论文目录含一页短正文 ``main.pdf`` 与一页短 SI
``supporting_information.pdf``，内容极短以节省审查 token，三篇正文
内容互不相同。运行方式：

``pixi run python tests/fixtures/make_batch_fixtures.py``
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

_BATCH_DIR = Path(__file__).resolve().parent / "batch"

_PAPER_LINES: dict[str, dict[str, tuple[str, str]]] = {
    "paper-1": {
        "main.pdf": (
            "Paper One reports a plant growth experiment.",
            "Leaf length was measured for five samples.",
        ),
        "supporting_information.pdf": (
            "Supporting information for Paper One.",
            "Table S1 lists leaf lengths for every sample.",
        ),
    },
    "paper-2": {
        "main.pdf": (
            "Paper Two reports a soil carbon survey.",
            "Samples were collected from three plots.",
        ),
        "supporting_information.pdf": (
            "Supporting information for Paper Two.",
            "Table S2 lists soil carbon values per plot.",
        ),
    },
    "paper-3": {
        "main.pdf": (
            "Paper Three reports a water quality assay.",
            "River water was tested at two sites.",
        ),
        "supporting_information.pdf": (
            "Supporting information for Paper Three.",
            "Table S3 lists water quality results per site.",
        ),
    },
}


def _load_pdf_factory() -> ModuleType:
    """从同目录加载自造 PDF 工厂模块。

    Returns:
        已执行的 pdf_factory 模块。
    """
    path = Path(__file__).resolve().parent / "pdf_factory.py"
    spec = importlib.util.spec_from_file_location("pdf_factory", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("无法加载 pdf_factory")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _short_pdf(factory: ModuleType, lines: tuple[str, str]) -> bytes:
    """用工厂生成单页两行短文本 PDF。

    Args:
        factory: pdf_factory 模块。
        lines: 两行文本。

    Returns:
        PDF 文件字节。
    """
    ops = (
        factory.TextOp(72, 720, lines[0]),
        factory.TextOp(72, 704, lines[1]),
    )
    return factory.build_pdf([factory.PageSpec(ops=ops)])


def generate_batch_fixtures(out_dir: Path) -> list[Path]:
    """按固定内容生成批处理夹具目录与 PDF 文件。

    Args:
        out_dir: 夹具根目录（通常为 tests/fixtures/batch）。

    Returns:
        写出的全部 PDF 路径列表。
    """
    factory = _load_pdf_factory()
    written: list[Path] = []
    for paper_name, files in _PAPER_LINES.items():
        paper_dir = out_dir / paper_name
        paper_dir.mkdir(parents=True, exist_ok=True)
        for filename, lines in files.items():
            path = paper_dir / filename
            path.write_bytes(_short_pdf(factory, lines))
            written.append(path)
    return written


def main() -> None:
    """命令行入口：解析参数并生成夹具。"""
    parser = argparse.ArgumentParser(description="生成批处理测试夹具 PDF。")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=_BATCH_DIR,
        help="夹具输出根目录（默认 tests/fixtures/batch）。",
    )
    args = parser.parse_args()
    for path in generate_batch_fixtures(args.out_dir):
        print(path)


if __name__ == "__main__":
    main()
