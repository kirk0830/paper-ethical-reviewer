"""从唯一真相源 `__version__` 派生同步各 manifest 与 README 的版本号。

用法（仓库根目录）：
    pixi run sync-version

读取 `src/paper_ethical_reviewer/__init__.py` 中的 `__version__`，写入：
- `desktop/package.json` 的顶层 `version` 字段；
- `desktop/src-tauri/Cargo.toml` 的 `[package].version` 字段；
- `README.md` 的「当前版本」行。

保留各文件其余字段与格式；重复运行不产生改动（幂等）。
"""

from __future__ import annotations

import ast
import re
import sys
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INIT_PATH = ROOT / "src" / "paper_ethical_reviewer" / "__init__.py"
PACKAGE_JSON = ROOT / "desktop" / "package.json"
CARGO_TOML = ROOT / "desktop" / "src-tauri" / "Cargo.toml"
README = ROOT / "README.md"

_PKG_VERSION_RE = re.compile(
    r'^(?P<prefix>[ \t]*"version"[ \t]*:[ \t]*")(?P<ver>[^"]*)(?P<suffix>")',
    re.MULTILINE,
)
_CARGO_PACKAGE_RE = re.compile(r"^\[package\]\s*$", re.MULTILINE)
_CARGO_VERSION_RE = re.compile(
    r'^(?P<prefix>version[ \t]*=[ \t]*")(?P<ver>[^"]*)(?P<suffix>")',
    re.MULTILINE,
)
_README_VERSION_RE = re.compile(
    r"^(?P<prefix>- 当前版本：v)(?P<ver>[^\s。]+)(?P<suffix>。?)",
    re.MULTILINE,
)


def read_version() -> str:
    """读取 `__init__.py` 中的 `__version__` 字面量。

    Returns:
        版本号字符串。

    Raises:
        SystemExit: 未找到或解析失败时。
    """
    tree = ast.parse(INIT_PATH.read_text(encoding="utf-8"))
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id == "__version__":
                value = ast.literal_eval(node.value)
                if isinstance(value, str) and value:
                    return value
    raise SystemExit(f"未在 {INIT_PATH} 找到 __version__")


def _sub_once(
    pattern: re.Pattern[str], text: str, version: str, label: str
) -> str:
    """用正则替换首个版本号捕获组，保留前后格式。

    Args:
        pattern: 带 `ver` 命名组的版本匹配正则。
        text: 原文件内容。
        version: 目标版本号。
        label: 出错时用于报告的字段说明。

    Returns:
        替换后的文本。

    Raises:
        SystemExit: 未匹配到版本字段时。
    """
    new_text, count = pattern.subn(
        lambda m: f"{m.group('prefix')}{version}{m.group('suffix')}",
        text,
        count=1,
    )
    if count != 1:
        raise SystemExit(f"未在 {label} 找到版本字段")
    return new_text


def update_package_json(text: str, version: str) -> str:
    """替换 `package.json` 顶层第一个 `version` 字段。"""
    return _sub_once(_PKG_VERSION_RE, text, version, "package.json")


def update_cargo_toml(text: str, version: str) -> str:
    """替换 `Cargo.toml` 中 `[package]` 段的 `version` 字段。"""
    match = _CARGO_PACKAGE_RE.search(text)
    if match is None:
        raise SystemExit("未在 Cargo.toml 找到 [package] 段")
    head = text[: match.end()]
    body = text[match.end() :]
    body = _sub_once(_CARGO_VERSION_RE, body, version, "Cargo.toml")
    return head + body


def update_readme(text: str, version: str) -> str:
    """替换 `README.md` 的「当前版本」行。"""
    return _sub_once(_README_VERSION_RE, text, version, "README.md")


def _apply(
    path: Path, updater: Callable[[str, str], str], version: str
) -> bool:
    """计算并写回更新后的内容；无变化时不写盘。

    Args:
        path: 待更新文件。
        updater: 接受 (text, version) 返回新文本的函数。
        version: 目标版本号。

    Returns:
        是否发生了实际改动。
    """
    original = path.read_text(encoding="utf-8")
    updated = updater(original, version)
    if updated == original:
        print(f"unchanged {path.relative_to(ROOT).as_posix()}")
        return False
    path.write_text(updated, encoding="utf-8", newline="")
    print(f"updated   {path.relative_to(ROOT).as_posix()}")
    return True


def main() -> int:
    """同步全部派生文件并返回退出码。"""
    version = read_version()
    print(f"source __version__ = {version}")
    _apply(PACKAGE_JSON, update_package_json, version)
    _apply(CARGO_TOML, update_cargo_toml, version)
    _apply(README, update_readme, version)
    return 0


if __name__ == "__main__":
    sys.exit(main())
