"""paper-review 命令行入口。"""

import sys
from pathlib import Path
from typing import Annotated, NoReturn

import tomli_w
import typer

from paper_ethical_reviewer import __version__
from paper_ethical_reviewer.config import (
    ConfigError,
    default_config_path,
    load_config,
    save_config,
    set_value,
)
from paper_ethical_reviewer.credentials import (
    SECRET_ENV_VARS,
    CredentialError,
    get_secret,
    set_secret,
)

app = typer.Typer(add_completion=False, help="学术论文伦理审查工具。")
config_app = typer.Typer(add_completion=False, help="查看与修改配置及密钥。")
app.add_typer(config_app, name="config")

ConfigOption = Annotated[
    Path | None,
    typer.Option("--config", help="配置文件路径。"),
]


def _exit_with_error(message: str) -> NoReturn:
    """向 stderr 输出错误信息并以退出码 2 结束。"""
    typer.echo(message, err=True)
    raise typer.Exit(code=2)


def _version_callback(value: bool) -> None:
    """处理 ``--version`` 选项。"""
    if value:
        typer.echo(__version__)
        raise typer.Exit()


@app.callback()
def main_callback(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=_version_callback,
            is_eager=True,
            help="显示版本号并退出。",
        ),
    ] = False,
) -> None:
    """paper-review 顶层回调，处理全局选项。"""


@config_app.command("set")
def config_set(
    key: Annotated[str, typer.Argument(help="点分配置键，如 llm.model。")],
    value: Annotated[str, typer.Argument(help="配置取值。")],
    config: ConfigOption = None,
) -> None:
    """设置单个配置项并写回配置文件。"""
    try:
        cfg = load_config(config)
        updated = set_value(cfg, key, value)
        saved = save_config(updated, config)
    except ConfigError as exc:
        _exit_with_error(str(exc))
    typer.echo(f"已设置 {key} = {value}")
    typer.echo(f"配置文件: {saved}")


@config_app.command("set-key")
def config_set_key(
    name: Annotated[str, typer.Argument(help="密钥名，如 llm.api_key。")],
    stdin: Annotated[
        bool,
        typer.Option("--stdin", help="从标准输入读取一行密钥值。"),
    ] = False,
) -> None:
    """将密钥写入系统凭据管理器（不回显密钥）。"""
    if name not in SECRET_ENV_VARS:
        valid = " | ".join(SECRET_ENV_VARS)
        _exit_with_error(f"非法密钥名 {name!r}；可选: {valid}")
    if stdin:
        value = sys.stdin.readline().rstrip("\r\n")
        if not value:
            _exit_with_error("从标准输入读取的密钥为空")
    else:
        value = typer.prompt(f"输入 {name}", hide_input=True)
        if not value:
            _exit_with_error("密钥为空")
    try:
        set_secret(name, value)
    except CredentialError as exc:
        _exit_with_error(str(exc))
    typer.echo(f"已保存 {name}")


@config_app.command("show")
def config_show(
    config: ConfigOption = None,
) -> None:
    """显示有效配置与各密钥的配置状态（不显示密钥值）。"""
    target = config if config is not None else default_config_path()
    try:
        cfg = load_config(config)
    except ConfigError as exc:
        _exit_with_error(str(exc))
    typer.echo(f"# config: {target}")
    typer.echo(tomli_w.dumps(cfg.model_dump()), nl=False)
    for name in SECRET_ENV_VARS:
        try:
            configured = get_secret(name) is not None
        except CredentialError:
            configured = False
        state = "已配置" if configured else "未配置"
        typer.echo(f"# secret {name}: {state}")


def _force_utf8_stdio() -> None:
    """将 stdout/stderr 切换为 UTF-8，避免 Windows 默认代码页乱码。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8")
            except (OSError, ValueError):
                pass


def main() -> None:
    """CLI 入口函数。"""
    _force_utf8_stdio()
    app()
