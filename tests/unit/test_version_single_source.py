"""版本号单源一致性门禁（ADR-0023）。

断言唯一真相源 `__version__` 与各派生 manifest、README、tauri 配置、
前端提示与测试源码保持一致，防止版本漂移。
"""

from __future__ import annotations

import ast
import importlib.util
import json
import re
import tomllib
from pathlib import Path
from types import ModuleType

from paper_ethical_reviewer import __version__

ROOT = Path(__file__).resolve().parents[2]
VERSION_RE = re.compile(r"\d+\.\d+\.\d+")


def _load_sync_module() -> ModuleType:
    """以独立模块方式加载 scripts/sync_version.py。"""
    path = ROOT / "scripts" / "sync_version.py"
    spec = importlib.util.spec_from_file_location("sync_version", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_version_format() -> None:
    """__version__ 为非空三段式版本号。"""
    assert VERSION_RE.fullmatch(__version__)


def test_pyproject_uses_dynamic_hatch_version() -> None:
    """Pyproject 使用 hatchling 动态版本并指向 __init__.py。"""
    data = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))
    project = data["project"]
    assert "version" not in project
    assert "version" in project.get("dynamic", [])
    hatch_path = data["tool"]["hatch"]["version"]["path"]
    assert hatch_path == "src/paper_ethical_reviewer/__init__.py"
    init_text = (ROOT / hatch_path).read_text("utf-8")
    tree = ast.parse(init_text)
    values = [
        ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name) and target.id == "__version__"
    ]
    assert values == [__version__]


def test_package_json_version_matches() -> None:
    """desktop/package.json 的 version 等于 __version__。"""
    data = json.loads((ROOT / "desktop" / "package.json").read_text("utf-8"))
    assert data["version"] == __version__


def test_cargo_toml_version_matches() -> None:
    """桌面壳 Cargo.toml 的 [package].version 等于 __version__。"""
    data = tomllib.loads(
        (ROOT / "desktop" / "src-tauri" / "Cargo.toml").read_text("utf-8")
    )
    assert data["package"]["version"] == __version__


def test_readme_version_line_matches() -> None:
    """README「当前版本」行等于 __version__。"""
    text = (ROOT / "README.md").read_text("utf-8")
    matches = re.findall(r"^- 当前版本：v([^\s。]+)", text, re.MULTILINE)
    assert matches == [__version__]


def test_tauri_conf_version_is_package_json_path() -> None:
    """tauri.conf.json 的 version 为指向 desktop/package.json 的路径。"""
    conf_path = ROOT / "desktop" / "src-tauri" / "tauri.conf.json"
    conf = json.loads(conf_path.read_text("utf-8"))
    assert conf["version"] == "../package.json"
    resolved = (conf_path.parent / conf["version"]).resolve()
    assert resolved == (ROOT / "desktop" / "package.json").resolve()


def test_index_html_input_hint_has_no_version_literal() -> None:
    """index.html 主审查输入提示已去版本化。"""
    text = (ROOT / "desktop" / "index.html").read_text("utf-8")
    match = re.search(
        r'<p[^>]*class="[^"]*input-note[^"]*"[^>]*>(.*?)</p>',
        text,
        re.DOTALL,
    )
    assert match is not None
    hint = match.group(1)
    assert "注意：主审查仅支持 PDF 文件" in hint
    assert VERSION_RE.search(hint) is None
    assert __version__ not in hint


def test_cli_config_test_has_no_version_literal() -> None:
    """test_cli_config.py 的 --version 断言不含版本字面量。"""
    text = (ROOT / "tests" / "unit" / "test_cli_config.py").read_text("utf-8")
    assert VERSION_RE.search(text) is None
    assert __version__ not in text
    assert "result.stdout.strip() == __version__" in text


def test_sync_version_updaters_are_idempotent() -> None:
    """派生同步函数对当前文件内容无改动（幂等）。"""
    sync = _load_sync_module()
    assert sync.read_version() == __version__
    pkg = (ROOT / "desktop" / "package.json").read_text("utf-8")
    assert sync.update_package_json(pkg, __version__) == pkg
    cargo_path = ROOT / "desktop" / "src-tauri" / "Cargo.toml"
    cargo = cargo_path.read_text("utf-8")
    assert sync.update_cargo_toml(cargo, __version__) == cargo
    readme = (ROOT / "README.md").read_text("utf-8")
    assert sync.update_readme(readme, __version__) == readme
