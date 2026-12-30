"""CLI review / extract / config test 子命令集成测试（无真实网络）。"""

from __future__ import annotations

import importlib.util
import json
import sys
import threading
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import keyring
import pytest
from typer.testing import CliRunner

from paper_ethical_reviewer import cli, pipeline
from paper_ethical_reviewer.env_overrides import (
    ENV_FORENSICS_ENABLED,
    ENV_FORENSICS_VISION_BASE_URL,
    ENV_FORENSICS_VISION_MODEL,
    ENV_LLM_API_KEY,
    ENV_LLM_BASE_URL,
    ENV_LLM_MAX_TOKENS,
    ENV_LLM_MODEL,
    ENV_LLM_REASONING_EFFORT,
)
from paper_ethical_reviewer.llm import LlmError
from paper_ethical_reviewer.pipeline import (
    PaperOutcome,
    RunCancelled,
    RunSummary,
)

pytestmark = pytest.mark.integration

runner = CliRunner()

_REVIEW_OPTIONS = (
    "--out",
    "--prompt-file",
    "--prompt",
    "--ocr",
    "--forensics",
    "--no-forensics",
    "--vision",
    "--no-vision",
    "--no-cache",
    "--batch",
    "--export-dir",
    "--export-in-place",
    "--config",
    "--events",
    "--base-url",
    "--api-key",
    "--model",
    "--reasoning-effort",
    "--max-tokens",
)


def _load_pdf_factory() -> ModuleType:
    """从 fixtures 目录加载自造 PDF 工厂模块。

    Returns:
        已执行的 pdf_factory 模块。
    """
    path = Path(__file__).resolve().parents[1] / "fixtures" / "pdf_factory.py"
    spec = importlib.util.spec_from_file_location("pdf_factory", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("无法加载 pdf_factory")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_factory = _load_pdf_factory()


@pytest.fixture(autouse=True)
def _no_real_keyring(monkeypatch: pytest.MonkeyPatch) -> None:
    """禁止测试访问真实系统凭据管理器与相关环境变量。"""

    def fail(*args: object, **kwargs: object) -> None:
        raise AssertionError("测试不得访问真实 keyring")

    monkeypatch.setattr(keyring, "get_password", fail)
    monkeypatch.setattr(keyring, "set_password", fail)
    monkeypatch.setattr(keyring, "delete_password", fail)
    for name in (
        "OPENAI_API_KEY",
        "PARATERA_QIAO_API",
        "PARATERA_MAAS_URL",
        "MINERU_API_TOKEN",
        "MINERU_API_KEY",
        "PADDLEOCR_API_KEY",
        "PADDLE_OCR_API",
        "PADDLE_OCR_URL",
        "PADDLE_OCR_MODEL",
        ENV_LLM_BASE_URL,
        ENV_LLM_API_KEY,
        ENV_LLM_MODEL,
        ENV_LLM_REASONING_EFFORT,
        ENV_LLM_MAX_TOKENS,
        ENV_FORENSICS_ENABLED,
        ENV_FORENSICS_VISION_BASE_URL,
        ENV_FORENSICS_VISION_MODEL,
        "PAPER_REVIEW_VISION_ENABLED",
        "PAPER_REVIEW_VISION_DPI",
    ):
        monkeypatch.delenv(name, raising=False)


def _write_cfg(tmp_path: Path, *, ocr_mode: str = "auto") -> Path:
    """写入测试用配置文件，路径均指向 tmp_path。

    Args:
        tmp_path: pytest 临时目录。
        ocr_mode: ocr.mode 取值。

    Returns:
        配置文件路径。
    """
    cfg_path = tmp_path / "config.toml"
    content = (
        "[llm]\n"
        'base_url = "https://api.example.com/v1"\n'
        'model = "test-model"\n'
        'reasoning_effort = ""\n'
        "\n[ocr]\n"
        f'mode = "{ocr_mode}"\n'
        "\n[paths]\n"
        f'output_dir = "{(tmp_path / "reports").as_posix()}"\n'
        f'cache_dir = "{(tmp_path / "cache").as_posix()}"\n'
    )
    cfg_path.write_text(content, encoding="utf-8")
    return cfg_path


def _dummy_pdf(tmp_path: Path) -> Path:
    """创建仅用于路径参数的占位 PDF 文件。

    Args:
        tmp_path: pytest 临时目录。

    Returns:
        PDF 路径。
    """
    path = tmp_path / "dummy.pdf"
    path.write_bytes(_factory.single_column_pdf())
    return path


def test_review_help_lists_options() -> None:
    """验证 review --help 退出 0 且列出全部选项。"""
    result = runner.invoke(cli.app, ["review", "--help"])
    assert result.exit_code == 0
    for option in _REVIEW_OPTIONS:
        assert option in result.stdout, option


def test_review_missing_llm_key_exit_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """缺少 LLM 密钥时 review 退出码为 2 且不生成报告。"""
    monkeypatch.setattr(keyring, "get_password", lambda *a, **k: None)
    cfg_path = _write_cfg(tmp_path)
    pdf = _dummy_pdf(tmp_path)
    result = runner.invoke(
        cli.app,
        ["review", str(pdf), "--config", str(cfg_path)],
    )
    assert result.exit_code == 2
    assert "密钥" in result.output
    assert not (tmp_path / "reports").exists()


def test_review_prompt_conflict_exit_2(tmp_path: Path) -> None:
    """--prompt 与 --prompt-file 同时给出时退出码为 2。"""
    pdf = _dummy_pdf(tmp_path)
    prompt_file = tmp_path / "prompt.md"
    prompt_file.write_text("标准", encoding="utf-8")
    result = runner.invoke(
        cli.app,
        [
            "review",
            str(pdf),
            "--prompt",
            "文本标准",
            "--prompt-file",
            str(prompt_file),
        ],
    )
    assert result.exit_code == 2
    assert "不能同时" in result.output


def test_review_forwards_arguments_and_exit_codes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """验证 review 正确转发参数，全部成功退出 0，有失败退出 1。"""
    cfg_path = _write_cfg(tmp_path)
    pdf = _dummy_pdf(tmp_path)
    out = tmp_path / "out"
    captured: dict[str, Any] = {}

    def fake_build_llm_client(
        cfg: Any, *, api_key_override: str | None = None
    ) -> str:
        captured["cfg_seen_by_client"] = cfg
        captured["api_key_override"] = api_key_override
        return "FAKE-CLIENT"

    def fake_run_review(paths: Any, **kwargs: Any) -> RunSummary:
        captured["paths"] = list(paths)
        captured.update(kwargs)
        return RunSummary(
            (
                PaperOutcome(
                    paper_id="pid_ok",
                    status="ok",
                    report_dir=tmp_path / "out" / "pid_ok",
                    error=None,
                ),
            )
        )

    monkeypatch.setattr(cli, "build_llm_client", fake_build_llm_client)
    monkeypatch.setattr(cli, "run_review", fake_run_review)
    result = runner.invoke(
        cli.app,
        [
            "review",
            str(pdf),
            "--out",
            str(out),
            "--prompt",
            "自定义标准",
            "--ocr",
            "always",
            "--no-cache",
            "--batch",
            "--config",
            str(cfg_path),
            "--base-url",
            "https://override.example/v1",
            "--api-key",
            "sk-override",
            "--model",
            "override-model",
            "--reasoning-effort",
            "low",
        ],
    )
    assert result.exit_code == 0
    assert captured["paths"] == [pdf]
    assert captured["prompt"] == "自定义标准"
    assert captured["output_dir"] == out
    assert captured["cache_root"] == tmp_path / "cache"
    assert captured["llm_client"] == "FAKE-CLIENT"
    assert captured["no_cache"] is True
    assert captured["batch"] is True
    assert captured["ocr_mode"] == "always"
    cfg = captured["cfg"]
    assert cfg.ocr.mode == "always"
    assert cfg.llm.base_url == "https://override.example/v1"
    assert cfg.llm.model == "override-model"
    assert cfg.llm.reasoning_effort == "low"
    assert captured["api_key_override"] == "sk-override"
    assert "成功 1 篇" in result.stdout
    assert str(tmp_path / "out" / "pid_ok") in result.stdout

    prompt_file = tmp_path / "prompt.md"
    prompt_file.write_text("文件标准\n", encoding="utf-8")
    captured.clear()
    result = runner.invoke(
        cli.app,
        [
            "review",
            str(pdf),
            "--out",
            str(out),
            "--prompt-file",
            str(prompt_file),
            "--config",
            str(cfg_path),
        ],
    )
    assert result.exit_code == 0
    assert captured["prompt"] == "文件标准"
    assert captured["api_key_override"] is None
    assert captured["ocr_mode"] is None

    monkeypatch.setattr(
        cli,
        "run_review",
        lambda paths, **kwargs: RunSummary(
            (
                PaperOutcome(
                    paper_id="pid_bad",
                    status="failed",
                    report_dir=None,
                    error="boom",
                ),
            )
        ),
    )
    result = runner.invoke(
        cli.app,
        [
            "review",
            str(pdf),
            "--out",
            str(out),
            "--prompt",
            "标准",
            "--config",
            str(cfg_path),
        ],
    )
    assert result.exit_code == 1
    assert "[失败] pid_bad: boom" in result.stdout
    assert "失败 1 篇" in result.stdout


def test_review_events_dash_stdout_ndjson_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--events - 时 stdout 仅 NDJSON 事件，人类日志写 stderr。"""
    cfg_path = _write_cfg(tmp_path)
    pdf = _dummy_pdf(tmp_path)
    seen_cancel: list[threading.Event] = []

    def fake_build_llm_client(
        cfg: Any, *, api_key_override: str | None = None
    ) -> str:
        return "FAKE-CLIENT"

    def fake_run_review(paths: Any, **kwargs: Any) -> RunSummary:
        emit = kwargs["emit"]
        cancel_event = kwargs["cancel_event"]
        seen_cancel.append(cancel_event)
        emit.emit("run_started", count=1, papers=["pid_1"])
        emit.emit("paper_started", paper_id="pid_1", files=["dummy.pdf"])
        emit.emit("paper_finished", paper_id="pid_1", status="ok")
        emit.emit("run_finished", ok=1, failed=0, cancelled=False)
        return RunSummary(
            (
                PaperOutcome(
                    paper_id="pid_1",
                    status="ok",
                    report_dir=tmp_path / "reports" / "pid_1",
                    error=None,
                ),
            )
        )

    monkeypatch.setattr(cli, "build_llm_client", fake_build_llm_client)
    monkeypatch.setattr(cli, "run_review", fake_run_review)
    result = runner.invoke(
        cli.app,
        [
            "review",
            str(pdf),
            "--config",
            str(cfg_path),
            "--prompt",
            "标准",
            "--events",
            "-",
        ],
    )
    assert result.exit_code == 0
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    assert len(lines) == 4
    parsed = [json.loads(line) for line in lines]
    assert [item["event"] for item in parsed] == [
        "run_started",
        "paper_started",
        "paper_finished",
        "run_finished",
    ]
    assert "完成：" not in result.stdout
    assert "[成功] pid_1" not in result.stdout
    assert "完成：成功 1 篇，失败 0 篇" in result.stderr
    assert "[成功] pid_1" in result.stderr
    assert isinstance(seen_cancel[0], threading.Event)


def test_review_events_file_keeps_human_stdout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--events FILE 时事件写文件，人类日志仍在 stdout。"""
    cfg_path = _write_cfg(tmp_path)
    pdf = _dummy_pdf(tmp_path)
    events_path = tmp_path / "events.ndjson"

    def fake_build_llm_client(
        cfg: Any, *, api_key_override: str | None = None
    ) -> str:
        return "FAKE-CLIENT"

    def fake_run_review(paths: Any, **kwargs: Any) -> RunSummary:
        emit = kwargs["emit"]
        emit.emit("run_started", count=1, papers=["pid_1"])
        emit.emit("run_finished", ok=1, failed=0, cancelled=False)
        return RunSummary(
            (
                PaperOutcome(
                    paper_id="pid_1",
                    status="ok",
                    report_dir=tmp_path / "reports" / "pid_1",
                    error=None,
                ),
            )
        )

    monkeypatch.setattr(cli, "build_llm_client", fake_build_llm_client)
    monkeypatch.setattr(cli, "run_review", fake_run_review)
    result = runner.invoke(
        cli.app,
        [
            "review",
            str(pdf),
            "--config",
            str(cfg_path),
            "--prompt",
            "标准",
            "--events",
            str(events_path),
        ],
    )
    assert result.exit_code == 0
    assert "完成：成功 1 篇，失败 0 篇" in result.stdout
    lines = [
        json.loads(line)
        for line in events_path.read_text(encoding="utf-8").splitlines()
    ]
    assert [item["event"] for item in lines] == [
        "run_started",
        "run_finished",
    ]


def test_review_cancelled_exit_130(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """RunCancelled 时退出码为 130。"""
    cfg_path = _write_cfg(tmp_path)
    pdf = _dummy_pdf(tmp_path)
    monkeypatch.setattr(
        cli,
        "build_llm_client",
        lambda cfg, *, api_key_override=None: "FAKE-CLIENT",
    )

    def fake_run_review(paths: Any, **kwargs: Any) -> RunSummary:
        raise RunCancelled()

    monkeypatch.setattr(cli, "run_review", fake_run_review)
    result = runner.invoke(
        cli.app,
        [
            "review",
            str(pdf),
            "--config",
            str(cfg_path),
            "--prompt",
            "标准",
        ],
    )
    assert result.exit_code == 130
    assert "已取消" in result.output


def test_review_invalid_ocr_exit_2(tmp_path: Path) -> None:
    """--ocr 取值非法时退出码为 2。"""
    cfg_path = _write_cfg(tmp_path)
    pdf = _dummy_pdf(tmp_path)
    result = runner.invoke(
        cli.app,
        [
            "review",
            str(pdf),
            "--config",
            str(cfg_path),
            "--ocr",
            "bogus",
        ],
    )
    assert result.exit_code == 2


def test_review_export_options_conflict_exit_2(tmp_path: Path) -> None:
    """--export-dir 与 --export-in-place 同传时退出码为 2。"""
    pdf = _dummy_pdf(tmp_path)
    export_dir = tmp_path / "export"
    result = runner.invoke(
        cli.app,
        [
            "review",
            str(pdf),
            "--export-dir",
            str(export_dir),
            "--export-in-place",
        ],
    )
    assert result.exit_code == 2
    assert "不能同时" in result.output


def test_review_export_dir_rejects_directory_input(tmp_path: Path) -> None:
    """--export-dir 用于目录输入时退出码为 2。"""
    folder = tmp_path / "folder"
    folder.mkdir()
    (folder / "dummy.pdf").write_bytes(_factory.single_column_pdf())
    result = runner.invoke(
        cli.app,
        [
            "review",
            str(folder),
            "--export-dir",
            str(tmp_path / "export"),
        ],
    )
    assert result.exit_code == 2
    assert "--export-dir" in result.output


def test_review_export_in_place_rejects_file_input(tmp_path: Path) -> None:
    """--export-in-place 用于文件输入时退出码为 2。"""
    pdf = _dummy_pdf(tmp_path)
    result = runner.invoke(
        cli.app,
        ["review", str(pdf), "--export-in-place"],
    )
    assert result.exit_code == 2
    assert "--export-in-place" in result.output


def test_review_export_options_forwarded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--export-dir 与 --export-in-place 按输入模式转发给 run_review。"""
    cfg_path = _write_cfg(tmp_path)
    pdf = _dummy_pdf(tmp_path)
    folder = tmp_path / "folder"
    folder.mkdir()
    (folder / "dummy.pdf").write_bytes(_factory.single_column_pdf())
    export_dir = tmp_path / "export"
    captured: dict[str, Any] = {}

    monkeypatch.setattr(
        cli,
        "build_llm_client",
        lambda cfg, *, api_key_override=None: "FAKE-CLIENT",
    )

    def fake_run_review(paths: Any, **kwargs: Any) -> RunSummary:
        captured.update(kwargs)
        return RunSummary(
            (
                PaperOutcome(
                    paper_id="pid_export",
                    status="ok",
                    report_dir=tmp_path / "out" / "pid_export",
                    error=None,
                ),
            )
        )

    monkeypatch.setattr(cli, "run_review", fake_run_review)
    result = runner.invoke(
        cli.app,
        [
            "review",
            str(pdf),
            "--config",
            str(cfg_path),
            "--prompt",
            "标准",
            "--export-dir",
            str(export_dir),
        ],
    )
    assert result.exit_code == 0, result.output
    assert captured["export_dir"] == export_dir
    assert captured["export_in_place"] is False

    captured.clear()
    result = runner.invoke(
        cli.app,
        [
            "review",
            str(folder),
            "--config",
            str(cfg_path),
            "--prompt",
            "标准",
            "--export-in-place",
        ],
    )
    assert result.exit_code == 0, result.output
    assert captured["export_dir"] is None
    assert captured["export_in_place"] is True


def test_review_env_overrides_forwarded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PAPER_REVIEW_LLM_* 环境变量生效并传入有效配置。"""
    cfg_path = _write_cfg(tmp_path)
    pdf = _dummy_pdf(tmp_path)
    captured: dict[str, Any] = {}

    def fake_build_llm_client(
        cfg: Any, *, api_key_override: str | None = None
    ) -> str:
        captured["cfg_seen_by_client"] = cfg
        captured["api_key_override"] = api_key_override
        return "FAKE-CLIENT"

    def fake_run_review(paths: Any, **kwargs: Any) -> RunSummary:
        captured["kwargs"] = kwargs
        return RunSummary(
            (
                PaperOutcome(
                    paper_id="pid_env",
                    status="ok",
                    report_dir=tmp_path / "reports" / "pid_env",
                    error=None,
                ),
            )
        )

    monkeypatch.setattr(cli, "build_llm_client", fake_build_llm_client)
    monkeypatch.setattr(cli, "run_review", fake_run_review)
    monkeypatch.setenv(ENV_LLM_BASE_URL, "https://env.example/v1")
    monkeypatch.setenv(ENV_LLM_API_KEY, "sk-env-secret")
    monkeypatch.setenv(ENV_LLM_MODEL, "env-model")
    monkeypatch.setenv(ENV_LLM_REASONING_EFFORT, "high")
    result = runner.invoke(
        cli.app,
        [
            "review",
            str(pdf),
            "--config",
            str(cfg_path),
            "--prompt",
            "标准",
        ],
    )
    assert result.exit_code == 0
    assert "sk-env-secret" not in result.output
    assert captured["api_key_override"] is None
    for cfg in (
        captured["cfg_seen_by_client"],
        captured["kwargs"]["cfg"],
    ):
        assert cfg.llm.base_url == "https://env.example/v1"
        assert cfg.llm.model == "env-model"
        assert cfg.llm.reasoning_effort == "high"
    assert captured["kwargs"]["llm_client"] == "FAKE-CLIENT"


def test_review_cli_flags_override_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """命令行参数优先于 PAPER_REVIEW_LLM_* 环境变量。"""
    cfg_path = _write_cfg(tmp_path)
    pdf = _dummy_pdf(tmp_path)
    captured: dict[str, Any] = {}

    def fake_build_llm_client(
        cfg: Any, *, api_key_override: str | None = None
    ) -> str:
        captured["cfg_seen_by_client"] = cfg
        captured["api_key_override"] = api_key_override
        return "FAKE-CLIENT"

    def fake_run_review(paths: Any, **kwargs: Any) -> RunSummary:
        captured["kwargs"] = kwargs
        return RunSummary(
            (
                PaperOutcome(
                    paper_id="pid_flag",
                    status="ok",
                    report_dir=tmp_path / "reports" / "pid_flag",
                    error=None,
                ),
            )
        )

    monkeypatch.setattr(cli, "build_llm_client", fake_build_llm_client)
    monkeypatch.setattr(cli, "run_review", fake_run_review)
    monkeypatch.setenv(ENV_LLM_BASE_URL, "https://env.example/v1")
    monkeypatch.setenv(ENV_LLM_API_KEY, "sk-env-secret")
    monkeypatch.setenv(ENV_LLM_MODEL, "env-model")
    monkeypatch.setenv(ENV_LLM_REASONING_EFFORT, "high")
    result = runner.invoke(
        cli.app,
        [
            "review",
            str(pdf),
            "--config",
            str(cfg_path),
            "--prompt",
            "标准",
            "--base-url",
            "https://cli.example/v1",
            "--api-key",
            "sk-cli-secret",
            "--model",
            "cli-model",
            "--reasoning-effort",
            "low",
        ],
    )
    assert result.exit_code == 0
    assert "sk-cli-secret" not in result.output
    assert "sk-env-secret" not in result.output
    assert captured["api_key_override"] == "sk-cli-secret"
    for cfg in (
        captured["cfg_seen_by_client"],
        captured["kwargs"]["cfg"],
    ):
        assert cfg.llm.base_url == "https://cli.example/v1"
        assert cfg.llm.model == "cli-model"
        assert cfg.llm.reasoning_effort == "low"


def test_config_test_env_overrides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """验证 config test 应用环境变量覆盖并成功构造/调用 LlmClient。"""
    cfg_path = _write_cfg(tmp_path)
    captured: dict[str, Any] = {}

    class _FakeLlmClient:
        """记录构造参数的假 LlmClient。"""

        def __init__(
            self,
            base_url: str,
            api_key: str,
            model: str,
            **kwargs: Any,
        ) -> None:
            captured["init"] = (base_url, api_key, model, kwargs)

        def chat(
            self,
            messages: list[dict[str, str]],
            *,
            response_format_json: bool = True,
        ) -> SimpleNamespace:
            """返回固定 usage。"""
            del messages, response_format_json
            return SimpleNamespace(
                usage=SimpleNamespace(
                    prompt_tokens=2,
                    completion_tokens=1,
                )
            )

    monkeypatch.setattr(pipeline, "LlmClient", _FakeLlmClient)
    monkeypatch.setenv(ENV_LLM_BASE_URL, "https://env.example/v1")
    monkeypatch.setenv(ENV_LLM_API_KEY, "sk-env-secret")
    monkeypatch.setenv(ENV_LLM_MODEL, "env-model")
    monkeypatch.setenv(ENV_LLM_REASONING_EFFORT, "high")
    result = runner.invoke(
        cli.app,
        ["config", "test", "--config", str(cfg_path)],
    )
    assert result.exit_code == 0
    assert captured["init"][0] == "https://env.example/v1"
    assert captured["init"][1] == "sk-env-secret"
    assert captured["init"][2] == "env-model"
    assert captured["init"][3]["reasoning_effort"] == "high"
    assert "env-model" in result.stdout
    assert "sk-env-secret" not in result.output


def test_config_test_missing_key_exit_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """验证 config test 无 LLM 密钥时退出码为 2。"""
    monkeypatch.setattr(keyring, "get_password", lambda *a, **k: None)
    cfg_path = _write_cfg(tmp_path)
    result = runner.invoke(
        cli.app,
        ["config", "test", "--config", str(cfg_path)],
    )
    assert result.exit_code == 2
    assert "密钥" in result.output


def test_config_test_success_and_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """验证 config test 成功打印模型与 usage，LlmError 退出 1。"""
    cfg_path = _write_cfg(tmp_path)
    calls: list[dict[str, Any]] = []

    class _FakeClient:
        """config test 用的假 LLM 客户端。"""

        def __init__(self, error: LlmError | None = None) -> None:
            self._error = error

        def chat(
            self,
            messages: list[dict[str, str]],
            *,
            response_format_json: bool = True,
        ) -> SimpleNamespace:
            """记录调用参数并返回固定响应或抛出错误。"""
            calls.append(
                {
                    "messages": messages,
                    "response_format_json": response_format_json,
                }
            )
            if self._error is not None:
                raise self._error
            return SimpleNamespace(
                usage=SimpleNamespace(
                    prompt_tokens=3,
                    completion_tokens=1,
                )
            )

    monkeypatch.setattr(
        cli,
        "build_llm_client",
        lambda cfg: _FakeClient(),
    )
    result = runner.invoke(
        cli.app,
        ["config", "test", "--config", str(cfg_path)],
    )
    assert result.exit_code == 0
    assert "test-model" in result.stdout
    assert "prompt_tokens=3" in result.stdout
    assert "completion_tokens=1" in result.stdout
    assert calls[0]["response_format_json"] is False

    monkeypatch.setattr(
        cli,
        "build_llm_client",
        lambda cfg: _FakeClient(LlmError("HTTP 401")),
    )
    result = runner.invoke(
        cli.app,
        ["config", "test", "--config", str(cfg_path)],
    )
    assert result.exit_code == 1
    assert "HTTP 401" in result.stderr


def test_extract_local_success_cache_and_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """验证 extract 本地抽取成功、缓存命中，以及输入/抽取错误退出码。"""
    cfg_path = _write_cfg(tmp_path, ocr_mode="local")
    pdf = _dummy_pdf(tmp_path)
    out_md = tmp_path / "out" / "paper.md"
    result = runner.invoke(
        cli.app,
        [
            "extract",
            str(pdf),
            "--out",
            str(out_md),
            "--config",
            str(cfg_path),
        ],
    )
    assert result.exit_code == 0
    assert out_md.is_file()
    assert "First line of the single column page." in out_md.read_text(
        encoding="utf-8"
    )
    assert "backend: pypdfium2" in result.stdout
    assert "pages: 1" in result.stdout
    assert "cache_hit: false" in result.stdout
    assert "quality_ok: true" in result.stdout
    assert str(out_md) in result.stdout

    result = runner.invoke(
        cli.app,
        [
            "extract",
            str(pdf),
            "--out",
            str(out_md),
            "--config",
            str(cfg_path),
        ],
    )
    assert result.exit_code == 0
    assert "cache_hit: true" in result.stdout

    missing = tmp_path / "missing.pdf"
    result = runner.invoke(
        cli.app,
        ["extract", str(missing), "--config", str(cfg_path)],
    )
    assert result.exit_code == 2

    not_pdf = tmp_path / "note.txt"
    not_pdf.write_text("text", encoding="utf-8")
    result = runner.invoke(
        cli.app,
        ["extract", str(not_pdf), "--config", str(cfg_path)],
    )
    assert result.exit_code == 2

    broken = tmp_path / "broken.pdf"
    broken.write_bytes(_factory.broken_pdf())
    result = runner.invoke(
        cli.app,
        [
            "extract",
            str(broken),
            "--out",
            str(tmp_path / "broken.md"),
            "--config",
            str(cfg_path),
        ],
    )
    assert result.exit_code == 1
    assert "抽取失败" in result.stderr


def _capture_review_cfg(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    extra_args: list[str],
    *,
    cfg_enabled: bool,
) -> tuple[Any, Any]:
    """调用 review 并返回 (build_llm_client 看到的 cfg, run_review 的 cfg)。"""
    cfg_path = _write_cfg(tmp_path)
    cfg_path.write_text(
        cfg_path.read_text(encoding="utf-8")
        + "\n[forensics]\n"
        + f"enabled = {str(cfg_enabled).lower()}\n",
        encoding="utf-8",
    )
    pdf = _dummy_pdf(tmp_path)
    captured: dict[str, Any] = {}

    def fake_build_llm_client(
        cfg: Any, *, api_key_override: str | None = None
    ) -> str:
        captured["client_cfg"] = cfg
        return "FAKE-CLIENT"

    def fake_run_review(paths: Any, **kwargs: Any) -> RunSummary:
        captured["run_cfg"] = kwargs["cfg"]
        return RunSummary(
            (
                PaperOutcome(
                    paper_id="pid_fx",
                    status="ok",
                    report_dir=tmp_path / "out" / "pid_fx",
                    error=None,
                ),
            )
        )

    monkeypatch.setattr(cli, "build_llm_client", fake_build_llm_client)
    monkeypatch.setattr(cli, "run_review", fake_run_review)
    result = runner.invoke(
        cli.app,
        [
            "review",
            str(pdf),
            "--config",
            str(cfg_path),
            "--prompt",
            "标准",
            *extra_args,
        ],
    )
    assert result.exit_code == 0, result.output
    return captured["client_cfg"], captured["run_cfg"]


def test_review_forensics_flag_defaults_to_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """未给 --forensics/--no-forensics 时沿用配置值。"""
    client_cfg, run_cfg = _capture_review_cfg(
        tmp_path, monkeypatch, [], cfg_enabled=True
    )
    assert client_cfg.forensics.enabled is True
    assert run_cfg.forensics.enabled is True


def test_review_forensics_flags_override_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--forensics/--no-forensics 显式覆盖配置值并进入运行配置。"""
    _, disabled = _capture_review_cfg(
        tmp_path, monkeypatch, ["--no-forensics"], cfg_enabled=True
    )
    assert disabled.forensics.enabled is False

    other = tmp_path / "other"
    other.mkdir()
    _, enabled = _capture_review_cfg(
        other, monkeypatch, ["--forensics"], cfg_enabled=False
    )
    assert enabled.forensics.enabled is True


def test_review_forensics_env_overrides_and_cli_priority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PAPER_REVIEW_FORENSICS_* 覆盖配置，CLI 开关优先于环境变量。"""
    monkeypatch.setenv(ENV_FORENSICS_ENABLED, "true")
    monkeypatch.setenv(ENV_FORENSICS_VISION_BASE_URL, "https://v.example/v1")
    monkeypatch.setenv(ENV_FORENSICS_VISION_MODEL, "vlm-env")
    client_cfg, run_cfg = _capture_review_cfg(
        tmp_path, monkeypatch, [], cfg_enabled=False
    )
    for cfg in (client_cfg, run_cfg):
        assert cfg.forensics.enabled is True
        assert cfg.forensics.vision.base_url == "https://v.example/v1"
        assert cfg.forensics.vision.model == "vlm-env"

    other = tmp_path / "other"
    other.mkdir()
    _, disabled = _capture_review_cfg(
        other, monkeypatch, ["--no-forensics"], cfg_enabled=False
    )
    assert disabled.forensics.enabled is False


def test_review_vision_flags_and_env_priority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--vision/--no-vision 覆盖配置，环境变量优先级低于 CLI。"""
    from paper_ethical_reviewer.env_overrides import (
        ENV_VISION_DPI,
        ENV_VISION_ENABLED,
    )

    _, cfg_default = _capture_review_cfg(
        tmp_path, monkeypatch, [], cfg_enabled=False
    )
    assert cfg_default.vision.enabled is True
    assert cfg_default.vision.dpi == 150

    other = tmp_path / "other"
    other.mkdir()
    _, disabled = _capture_review_cfg(
        other, monkeypatch, ["--no-vision"], cfg_enabled=False
    )
    assert disabled.vision.enabled is False

    third = tmp_path / "third"
    third.mkdir()
    _, enabled = _capture_review_cfg(
        third, monkeypatch, ["--vision"], cfg_enabled=False
    )
    assert enabled.vision.enabled is True

    monkeypatch.setenv(ENV_VISION_ENABLED, "false")
    monkeypatch.setenv(ENV_VISION_DPI, "100")
    fourth = tmp_path / "fourth"
    fourth.mkdir()
    _, from_env = _capture_review_cfg(
        fourth, monkeypatch, [], cfg_enabled=False
    )
    assert from_env.vision.enabled is False
    assert from_env.vision.dpi == 100

    fifth = tmp_path / "fifth"
    fifth.mkdir()
    _, cli_wins = _capture_review_cfg(
        fifth, monkeypatch, ["--vision"], cfg_enabled=False
    )
    assert cli_wins.vision.enabled is True
    assert cli_wins.vision.dpi == 100


def test_review_max_tokens_priority_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """max_tokens 优先级 CLI > env > 配置；未设置不传；非正值退出码 2。"""
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(
        "[llm]\n"
        'base_url = "https://api.example.com/v1"\n'
        'model = "test-model"\n'
        "max_tokens = 3000\n"
        "\n[paths]\n"
        f'output_dir = "{(tmp_path / "reports").as_posix()}"\n',
        encoding="utf-8",
    )
    cfg_default_path = tmp_path / "default.toml"
    cfg_default_path.write_text(
        "[llm]\n"
        'base_url = "https://api.example.com/v1"\n'
        'model = "test-model"\n'
        "\n[paths]\n"
        f'output_dir = "{(tmp_path / "reports").as_posix()}"\n',
        encoding="utf-8",
    )
    pdf = _dummy_pdf(tmp_path)
    captured: dict[str, Any] = {}

    def fake_build_llm_client(
        cfg: Any, *, api_key_override: str | None = None
    ) -> str:
        return "FAKE-CLIENT"

    def fake_run_review(paths: Any, **kwargs: Any) -> RunSummary:
        captured["cfg"] = kwargs["cfg"]
        return RunSummary(
            (
                PaperOutcome(
                    paper_id="pid_mt",
                    status="ok",
                    report_dir=tmp_path / "out" / "pid_mt",
                    error=None,
                ),
            )
        )

    monkeypatch.setattr(cli, "build_llm_client", fake_build_llm_client)
    monkeypatch.setattr(cli, "run_review", fake_run_review)

    def run(cfg_file: Path, extra: list[str]) -> Any:
        captured.clear()
        result = runner.invoke(
            cli.app,
            [
                "review",
                str(pdf),
                "--config",
                str(cfg_file),
                "--prompt",
                "标准差",
                *extra,
            ],
        )
        assert result.exit_code == 0, result.output
        return captured["cfg"]

    assert run(cfg_path, []).llm.max_tokens == 3000
    monkeypatch.setenv(ENV_LLM_MAX_TOKENS, "6000")
    assert run(cfg_path, []).llm.max_tokens == 6000
    assert run(cfg_path, ["--max-tokens", "12000"]).llm.max_tokens == 12000
    monkeypatch.delenv(ENV_LLM_MAX_TOKENS)
    assert run(cfg_default_path, []).llm.max_tokens == 0

    for bad in ("0", "-5"):
        result = runner.invoke(
            cli.app,
            [
                "review",
                str(pdf),
                "--config",
                str(cfg_default_path),
                "--prompt",
                "标准差",
                f"--max-tokens={bad}",
            ],
        )
        assert result.exit_code == 2, bad
        assert "正整数" in result.output
