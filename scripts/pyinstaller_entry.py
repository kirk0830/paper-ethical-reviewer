"""PyInstaller 打包入口：调用 CLI 主函数 ``main``。

PyInstaller 以本文件为脚本入口，避免直接指向包模块时相对导入失效。
"""

from __future__ import annotations

from paper_ethical_reviewer.cli import main


def _run() -> None:
    """启动 CLI。"""
    main()


if __name__ == "__main__":
    _run()
