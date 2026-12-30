"""paper-review 命令行入口。"""

import hashlib
import json
import os
import sys
import threading
from pathlib import Path
from typing import Annotated, Any, NoReturn

import tomli_w
import typer

from paper_ethical_reviewer import __version__
from paper_ethical_reviewer.certificate import (
    CertificateError,
    build_payload,
    decrypt_payload,
    encrypt_payload,
    masked_payload,
    read_desktop_settings,
)
from paper_ethical_reviewer.config import (
    ConfigError,
    default_config_path,
    effective_cache_root,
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
from paper_ethical_reviewer.discover import DiscoverError
from paper_ethical_reviewer.env_overrides import apply_env_overrides
from paper_ethical_reviewer.events import create_emitter
from paper_ethical_reviewer.extract import (
    ExtractionError,
    extract_pdf,
)
from paper_ethical_reviewer.extract.cache import ExtractCache
from paper_ethical_reviewer.extract.local import LocalTextExtractor
from paper_ethical_reviewer.llm import LlmError, PromptError, load_prompt
from paper_ethical_reviewer.pipeline import (
    RunCancelled,
    RunSummary,
    apply_certificate_config,
    build_cloud_extractors,
    build_llm_client,
    cloud_order,
    run_review,
)

app = typer.Typer(add_completion=False, help="学术论文伦理审查工具。")
config_app = typer.Typer(add_completion=False, help="查看与修改配置及密钥。")
cert_app = typer.Typer(
    add_completion=False,
    help="导出与检查可移植证书（含 LLM 与 OCR 配置）。",
)
app.add_typer(config_app, name="config")
app.add_typer(cert_app, name="cert")

ConfigOption = Annotated[
    Path | None,
    typer.Option("--config", help="配置文件路径。"),
]

_OCR_MODES = ("auto", "always", "local")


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


def _sha256_file(path: Path) -> str:
    """计算文件的 SHA-256 十六进制摘要。

    Args:
        path: 目标文件路径。

    Returns:
        64 位小写十六进制摘要。

    Raises:
        OSError: 文件无法读取。
    """
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _cancel_listener(cancel_event: threading.Event) -> None:
    """后台线程：读取 stdin 行，遇到取消命令时置位取消事件。

    Args:
        cancel_event: 待置位的取消事件。
    """
    stream = sys.stdin
    if stream is None:
        return
    try:
        for line in stream:
            text = line.strip()
            if not text:
                continue
            try:
                data = json.loads(text)
            except ValueError:
                continue
            if isinstance(data, dict) and data.get("cmd") == "cancel":
                cancel_event.set()
                return
    except Exception:
        return


def _human_echo(message: str, *, to_stderr: bool) -> None:
    """输出人类可读日志。

    Args:
        message: 日志文本。
        to_stderr: 为 True 时写到 stderr（``--events -`` 模式）。
    """
    typer.echo(message, err=to_stderr)


def _print_summary(summary: RunSummary, *, to_stderr: bool) -> None:
    """输出每篇状态与成功/失败计数。

    Args:
        summary: 批量运行结果汇总。
        to_stderr: 为 True 时写到 stderr。
    """
    for outcome in summary.outcomes:
        if outcome.status == "ok":
            _human_echo(
                f"[成功] {outcome.paper_id} -> {outcome.report_dir}",
                to_stderr=to_stderr,
            )
        elif outcome.report_dir is not None:
            _human_echo(
                f"[部分完成] {outcome.paper_id}（存在未覆盖页，详见报告）"
                f"-> {outcome.report_dir}（{outcome.error}）",
                to_stderr=to_stderr,
            )
        else:
            _human_echo(
                f"[失败] {outcome.paper_id}: {outcome.error}",
                to_stderr=to_stderr,
            )
    _human_echo(
        f"完成：成功 {summary.ok_count} 篇，失败 {summary.failed_count} 篇",
        to_stderr=to_stderr,
    )


@app.command("review")
def review(
    paths: Annotated[
        list[Path], typer.Argument(help="待审查的 PDF 文件或论文目录。")
    ],
    out: Annotated[
        Path | None, typer.Option("--out", help="报告输出根目录。")
    ] = None,
    prompt_file: Annotated[
        Path | None,
        typer.Option("--prompt-file", help="审查标准文件路径。"),
    ] = None,
    prompt: Annotated[
        str | None, typer.Option("--prompt", help="审查标准文本。")
    ] = None,
    ocr: Annotated[
        str | None,
        typer.Option("--ocr", help="抽取模式：auto|always|local。"),
    ] = None,
    forensics: Annotated[
        bool | None,
        typer.Option(
            "--forensics/--no-forensics",
            help="覆盖 forensics.enabled（仅本次运行，默认用配置值）。",
        ),
    ] = None,
    vision: Annotated[
        bool | None,
        typer.Option(
            "--vision/--no-vision",
            help="覆盖 vision.enabled（仅本次运行，默认用配置值）。",
        ),
    ] = None,
    no_cache: Annotated[
        bool,
        typer.Option("--no-cache", help="忽略抽取缓存强制重抽。"),
    ] = False,
    batch: Annotated[
        bool,
        typer.Option("--batch", help="启用二级文件夹批处理模式。"),
    ] = False,
    export_dir: Annotated[
        Path | None,
        typer.Option(
            "--export-dir",
            help="单文件输入时将 report.md 导出到该目录（仅接受文件输入）。",
        ),
    ] = None,
    export_in_place: Annotated[
        bool,
        typer.Option(
            "--export-in-place",
            help=(
                "目录输入时将 report.md 导出到每篇论文的源文件夹"
                "（仅接受目录输入）。"
            ),
        ),
    ] = False,
    cache_dir: Annotated[
        Path | None,
        typer.Option(
            "--cache-dir",
            help=(
                "覆盖缓存根目录（优先于 PAPER_REVIEW_CACHE 与 "
                "config paths.cache_dir）。"
            ),
        ),
    ] = None,
    cert_file: Annotated[
        Path | None,
        typer.Option(
            "--cert",
            help=(
                "便携证书 .cert 路径，直接注入证书内 LLM/OCR 配置与凭据"
                "（仅本次运行）。"
            ),
        ),
    ] = None,
    config: ConfigOption = None,
    events: Annotated[
        str | None,
        typer.Option("--events", help="事件输出：- 为 stdout，或文件路径。"),
    ] = None,
    base_url: Annotated[
        str | None,
        typer.Option("--base-url", help="覆盖 llm.base_url（仅本次运行）。"),
    ] = None,
    api_key: Annotated[
        str | None,
        typer.Option("--api-key", help="覆盖 LLM 密钥（仅本次运行）。"),
    ] = None,
    model: Annotated[
        str | None,
        typer.Option("--model", help="覆盖 llm.model（仅本次运行）。"),
    ] = None,
    reasoning_effort: Annotated[
        str | None,
        typer.Option(
            "--reasoning-effort",
            help="覆盖 llm.reasoning_effort（仅本次运行）。",
        ),
    ] = None,
    max_tokens: Annotated[
        int | None,
        typer.Option(
            "--max-tokens",
            help=(
                "覆盖 llm.max_tokens（仅本次运行，正整数；未设置不传，"
                "跟随服务端默认）。"
            ),
        ),
    ] = None,
) -> None:
    """审查一篇或多篇论文并写出报告。"""
    if prompt is not None and prompt_file is not None:
        _exit_with_error("--prompt 与 --prompt-file 不能同时使用")
    if export_dir is not None and export_in_place:
        _exit_with_error("--export-dir 与 --export-in-place 不能同时使用")
    input_has_dir = any(path.is_dir() for path in paths)
    if export_dir is not None and input_has_dir:
        _exit_with_error("--export-dir 仅接受 PDF 文件输入，不能用于目录输入")
    if export_in_place and not input_has_dir:
        _exit_with_error(
            "--export-in-place 仅接受论文目录输入，不能用于文件输入"
        )
    try:
        cfg = load_config(config)
    except ConfigError as exc:
        _exit_with_error(str(exc))
    cfg = apply_env_overrides(cfg)
    cert_api_key: str | None = None
    ocr_overrides: dict[str, Any] = {}
    if cert_file is not None:
        try:
            payload = decrypt_payload(cert_file.read_bytes())
        except (CertificateError, OSError) as exc:
            _exit_with_error(f"读取证书失败：{exc}")
        cfg, cert_overrides = apply_certificate_config(cfg, payload)
        raw_key = cert_overrides.get("api_key")
        cert_api_key = raw_key if isinstance(raw_key, str) else None
        raw_ocr = cert_overrides.get("ocr_credentials")
        if isinstance(raw_ocr, dict):
            ocr_overrides = dict(raw_ocr)
    if base_url is not None:
        cfg.llm.base_url = base_url
    if model is not None:
        cfg.llm.model = model
    if reasoning_effort is not None:
        cfg.llm.reasoning_effort = reasoning_effort
    if max_tokens is not None:
        if max_tokens <= 0:
            _exit_with_error(f"--max-tokens 必须为正整数，收到: {max_tokens!r}")
        cfg.llm.max_tokens = max_tokens
    if ocr is not None:
        if ocr not in _OCR_MODES:
            _exit_with_error(f"--ocr 仅允许 auto|always|local，收到: {ocr!r}")
        cfg.ocr.mode = ocr
    if forensics is not None:
        cfg.forensics.enabled = forensics
    if vision is not None:
        cfg.vision.enabled = vision
    if cache_dir is not None and str(cache_dir).strip():
        cfg.paths.cache_dir = str(cache_dir)
    effective_api_key = api_key if api_key is not None else cert_api_key
    try:
        prompt_text = load_prompt(
            prompt_text=prompt,
            prompt_file=prompt_file,
        )
    except PromptError as exc:
        _exit_with_error(str(exc))
    try:
        client = build_llm_client(cfg, api_key_override=effective_api_key)
    except ConfigError as exc:
        _exit_with_error(str(exc))
    try:
        emitter = create_emitter(events)
    except OSError as exc:
        _exit_with_error(f"无法打开事件输出：{exc}")
    to_stderr = events == "-"
    output_dir = out if out is not None else Path(cfg.paths.output_dir)
    cancel_event = threading.Event()
    if events == "-":
        listener = threading.Thread(
            target=_cancel_listener,
            args=(cancel_event,),
            daemon=True,
        )
        listener.start()
    try:
        try:
            summary = run_review(
                paths,
                cfg=cfg,
                prompt=prompt_text,
                output_dir=output_dir,
                cache_root=effective_cache_root(cfg),
                llm_client=client,
                cloud_extractors=None,
                no_cache=no_cache,
                ocr_mode=ocr,
                batch=batch,
                emit=emitter,
                cancel_event=cancel_event,
                ocr_credential_overrides=ocr_overrides or None,
                export_dir=export_dir,
                export_in_place=export_in_place,
            )
        except RunCancelled:
            _human_echo("已取消审查。", to_stderr=to_stderr)
            raise typer.Exit(code=130) from None
        except (ConfigError, DiscoverError, CredentialError) as exc:
            _exit_with_error(str(exc))
    finally:
        if emitter is not None:
            emitter.close()
    _print_summary(summary, to_stderr=to_stderr)
    if summary.failed_count > 0:
        raise typer.Exit(code=1)


@app.command("extract")
def extract(
    pdf: Annotated[Path, typer.Argument(help="待抽取文本的 PDF 文件。")],
    ocr: Annotated[
        str | None,
        typer.Option("--ocr", help="抽取模式：auto|always|local。"),
    ] = None,
    out: Annotated[
        Path | None,
        typer.Option("--out", help="Markdown 输出文件路径。"),
    ] = None,
    no_cache: Annotated[
        bool,
        typer.Option("--no-cache", help="忽略抽取缓存强制重抽。"),
    ] = False,
    cache_dir: Annotated[
        Path | None,
        typer.Option(
            "--cache-dir",
            help=(
                "覆盖缓存根目录（优先于 PAPER_REVIEW_CACHE 与 "
                "config paths.cache_dir）。"
            ),
        ),
    ] = None,
    config: ConfigOption = None,
) -> None:
    """调试：对单个 PDF 运行文本抽取并输出 Markdown。"""
    try:
        cfg = apply_env_overrides(load_config(config))
    except ConfigError as exc:
        _exit_with_error(str(exc))
    if cache_dir is not None and str(cache_dir).strip():
        cfg.paths.cache_dir = str(cache_dir)
    if not pdf.is_file() or pdf.suffix.lower() != ".pdf":
        _exit_with_error(f"输入必须为存在的 PDF 文件：{pdf}")
    mode = ocr if ocr is not None else cfg.ocr.mode
    if mode not in _OCR_MODES:
        _exit_with_error(f"--ocr 仅允许 auto|always|local，收到: {mode!r}")
    cloud = build_cloud_extractors(cfg)
    cache = ExtractCache(effective_cache_root(cfg))
    try:
        digest = _sha256_file(pdf)
        outcome = extract_pdf(
            pdf,
            digest,
            mode=mode,
            cache=cache,
            local=LocalTextExtractor(),
            cloud_extractors=cloud,
            cloud_order=cloud_order(cfg),
            no_cache=no_cache,
        )
    except (ExtractionError, ValueError, OSError) as exc:
        typer.echo(f"抽取失败：{exc}", err=True)
        raise typer.Exit(code=1) from None
    out_path = (
        out
        if out is not None
        else Path("reports") / "extract" / f"{pdf.stem}.md"
    )
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            outcome.result.markdown,
            encoding="utf-8",
            newline="\n",
        )
    except OSError as exc:
        typer.echo(f"写出失败：{exc}", err=True)
        raise typer.Exit(code=1) from None
    typer.echo(f"backend: {outcome.backend}")
    typer.echo(f"pages: {outcome.result.pages}")
    typer.echo(f"cache_hit: {str(outcome.cache_hit).lower()}")
    typer.echo(f"quality_ok: {str(outcome.result.quality_ok).lower()}")
    typer.echo(f"输出: {out_path}")


@config_app.command("test")
def config_test(config: ConfigOption = None) -> None:
    """发送一次最小 LLM 请求验证连通与鉴权。"""
    try:
        cfg = apply_env_overrides(load_config(config))
        client = build_llm_client(cfg)
    except ConfigError as exc:
        _exit_with_error(str(exc))
    try:
        response = client.chat(
            [{"role": "user", "content": "ping"}],
            response_format_json=False,
        )
    except LlmError as exc:
        typer.echo(f"LLM 测试失败：{exc}", err=True)
        raise typer.Exit(code=1) from None
    typer.echo(f"LLM 连接正常：模型 {cfg.llm.model}")
    typer.echo(
        "usage: "
        f"prompt_tokens={response.usage.prompt_tokens}, "
        f"completion_tokens={response.usage.completion_tokens}"
    )


def _write_atomic_bytes(path: Path, data: bytes) -> None:
    """以同目录临时文件 + 替换的方式原子写出字节。

    Args:
        path: 目标文件路径。
        data: 待写入字节。

    Raises:
        OSError: 创建目录、写入临时文件或替换失败。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f"{path.name}.tmp-{os.getpid()}")
    try:
        tmp_path.write_bytes(data)
        os.replace(tmp_path, path)
    except OSError:
        tmp_path.unlink(missing_ok=True)
        raise


@cert_app.command("export")
def cert_export(
    out: Annotated[
        Path, typer.Option("--out", help="证书输出文件路径（.cert）。")
    ],
    settings: Annotated[
        Path | None,
        typer.Option(
            "--settings",
            help=(
                "桌面设置文件路径；默认 "
                "%APPDATA%\\paper-ethical-reviewer\\settings.dat。"
            ),
        ),
    ] = None,
) -> None:
    """读取桌面设置并导出加密的便携证书文件。"""
    try:
        desktop = read_desktop_settings(settings)
        payload = build_payload(desktop)
        encrypted = encrypt_payload(payload)
        _write_atomic_bytes(out, encrypted)
    except (CertificateError, OSError) as exc:
        _exit_with_error(str(exc))
    typer.echo(f"证书已导出: {out}")
    typer.echo(
        json.dumps(
            masked_payload(payload),
            ensure_ascii=False,
            indent=2,
        )
    )


@cert_app.command("inspect")
def cert_inspect(
    file: Annotated[Path, typer.Option("--file", help="证书文件路径。")],
) -> None:
    """解密证书并打印脱敏后的结构（不显示密钥真值）。"""
    try:
        data = file.read_bytes()
        payload = decrypt_payload(data)
    except (CertificateError, OSError) as exc:
        _exit_with_error(str(exc))
    typer.echo(
        json.dumps(
            masked_payload(payload),
            ensure_ascii=False,
            indent=2,
        )
    )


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
