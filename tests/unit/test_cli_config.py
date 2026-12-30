"""CLI config 子命令单元测试。"""

from pathlib import Path

import keyring
import pytest
from typer.testing import CliRunner

from paper_ethical_reviewer import __version__, cli
from paper_ethical_reviewer.config import load_config
from paper_ethical_reviewer.credentials import CredentialError

runner = CliRunner()

SECRET_VALUE = "sk-super-secret-value-123"


@pytest.fixture(autouse=True)
def _no_real_keyring(monkeypatch: pytest.MonkeyPatch) -> None:
    """禁止任何测试触碰真实系统凭据管理器。"""

    def fail(*args: object, **kwargs: object) -> None:
        raise AssertionError("测试不得访问真实 keyring")

    monkeypatch.setattr(keyring, "get_password", fail)
    monkeypatch.setattr(keyring, "set_password", fail)
    monkeypatch.setattr(keyring, "delete_password", fail)


def test_version() -> None:
    """--version 输出当前版本号。"""
    result = runner.invoke(cli.app, ["--version"])
    assert result.exit_code == 0
    assert result.stdout.strip() == __version__ == "0.1.1"


def test_config_set_success(tmp_path: Path) -> None:
    """设置配置项写回文件并打印键与路径。"""
    path = tmp_path / "cfg.toml"
    result = runner.invoke(
        cli.app,
        [
            "config",
            "set",
            "llm.model",
            "gpt-test",
            "--config",
            str(path),
        ],
    )
    assert result.exit_code == 0
    assert "llm.model" in result.stdout
    assert str(path) in result.stdout
    cfg = load_config(path)
    assert cfg.llm.model == "gpt-test"


def test_config_set_int_conversion(tmp_path: Path) -> None:
    """设置配置项时对整数键完成类型转换。"""
    path = tmp_path / "cfg.toml"
    result = runner.invoke(
        cli.app,
        [
            "config",
            "set",
            "llm.timeout_s",
            "90",
            "--config",
            str(path),
        ],
    )
    assert result.exit_code == 0
    assert load_config(path).llm.timeout_s == 90


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("llm.timeout_s", "0"),
        ("llm.context_window", "abc"),
        ("ocr.mode", "bogus"),
        ("llm.api_key", SECRET_VALUE),
        ("unknown.key", "x"),
    ],
)
def test_config_set_failure_exit_code_2(
    tmp_path: Path, key: str, value: str
) -> None:
    """非法键或取值退出码为 2 且不写文件。"""
    path = tmp_path / "cfg.toml"
    result = runner.invoke(
        cli.app,
        ["config", "set", key, value, "--config", str(path)],
    )
    assert result.exit_code == 2
    assert not path.exists()
    assert SECRET_VALUE not in result.output


def test_config_set_api_key_hint(tmp_path: Path) -> None:
    """拒绝写入 api_key 并提示使用 config set-key。"""
    path = tmp_path / "cfg.toml"
    result = runner.invoke(
        cli.app,
        ["config", "set", "llm.api_key", "x", "--config", str(path)],
    )
    assert result.exit_code == 2
    assert "config set-key" in result.output


def test_config_show_defaults_without_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """显示命令打印默认配置与密钥状态，不显示密钥值。"""
    path = tmp_path / "missing.toml"

    def fake_get_secret(name: str) -> str | None:
        if name == "llm.api_key":
            return SECRET_VALUE
        return None

    monkeypatch.setattr(cli, "get_secret", fake_get_secret)
    result = runner.invoke(
        cli.app,
        ["config", "show", "--config", str(path)],
    )
    assert result.exit_code == 0
    assert f"# config: {path}" in result.stdout
    assert "[llm]" in result.stdout
    assert "context_window = 128000" in result.stdout
    assert "# secret llm.api_key: 已配置" in result.stdout
    assert "# secret ocr.mineru.token: 未配置" in result.stdout
    assert "# secret ocr.paddleocr.api_key: 未配置" in result.stdout
    assert SECRET_VALUE not in result.output


def test_config_show_reads_existing_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """显示命令读取已保存配置的取值。"""
    path = tmp_path / "cfg.toml"
    path.write_text('[llm]\nmodel = "shown-model"\n', encoding="utf-8")
    monkeypatch.setattr(cli, "get_secret", lambda name: None)
    result = runner.invoke(
        cli.app,
        ["config", "show", "--config", str(path)],
    )
    assert result.exit_code == 0
    assert 'model = "shown-model"' in result.stdout


def test_config_show_invalid_file_exit_code_2(tmp_path: Path) -> None:
    """配置文件损坏时 config show 退出码为 2。"""
    path = tmp_path / "bad.toml"
    path.write_text("[llm\n", encoding="utf-8")
    result = runner.invoke(cli.app, ["config", "show", "--config", str(path)])
    assert result.exit_code == 2


def test_config_set_key_stdin_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """set-key --stdin 保存密钥且不回显密钥值。"""
    recorded: list[tuple[str, str]] = []

    def fake_set_secret(name: str, value: str) -> None:
        recorded.append((name, value))

    monkeypatch.setattr(cli, "set_secret", fake_set_secret)
    result = runner.invoke(
        cli.app,
        ["config", "set-key", "llm.api_key", "--stdin"],
        input=SECRET_VALUE + "\n",
    )
    assert result.exit_code == 0
    assert recorded == [("llm.api_key", SECRET_VALUE)]
    assert "已保存 llm.api_key" in result.stdout
    assert SECRET_VALUE not in result.output


def test_config_set_key_stdin_strips_crlf(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """从标准输入读取时仅去掉行尾的 CRLF。"""
    recorded: list[tuple[str, str]] = []

    def fake_set_secret(name: str, value: str) -> None:
        recorded.append((name, value))

    monkeypatch.setattr(cli, "set_secret", fake_set_secret)
    result = runner.invoke(
        cli.app,
        ["config", "set-key", "ocr.mineru.token", "--stdin"],
        input="tok-123\r\n",
    )
    assert result.exit_code == 0
    assert recorded == [("ocr.mineru.token", "tok-123")]


def test_config_set_key_stdin_empty_exit_code_2(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """空输入退出码为 2 且不调用 set_secret。"""
    called: list[str] = []
    monkeypatch.setattr(cli, "set_secret", lambda n, v: called.append(n))
    result = runner.invoke(
        cli.app,
        ["config", "set-key", "llm.api_key", "--stdin"],
        input="\n",
    )
    assert result.exit_code == 2
    assert called == []


def test_config_set_key_invalid_name_exit_code_2(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """非法密钥名退出码为 2。"""
    called: list[str] = []
    monkeypatch.setattr(cli, "set_secret", lambda n, v: called.append(n))
    result = runner.invoke(
        cli.app,
        ["config", "set-key", "llm.api_key", "--stdin"],
        input="x\n",
    )
    assert result.exit_code == 0
    result = runner.invoke(
        cli.app,
        ["config", "set-key", "bad.name", "--stdin"],
        input="x\n",
    )
    assert result.exit_code == 2
    assert called == ["llm.api_key"]


def test_config_set_key_credential_error_exit_code_2(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CredentialError 退出码为 2 且不回显密钥。"""

    def boom(name: str, value: str) -> None:
        raise CredentialError("backend failed")

    monkeypatch.setattr(cli, "set_secret", boom)
    result = runner.invoke(
        cli.app,
        ["config", "set-key", "llm.api_key", "--stdin"],
        input=SECRET_VALUE + "\n",
    )
    assert result.exit_code == 2
    assert SECRET_VALUE not in result.output


def test_config_set_forensics_keys(tmp_path: Path) -> None:
    """Config set 支持 forensics 布尔/整数/视觉字符串键。"""
    path = tmp_path / "cfg.toml"
    cases = [
        ("forensics.enabled", "true"),
        ("forensics.seed_budget", "2048"),
        ("forensics.time_budget_s", "30"),
        ("forensics.vision.base_url", "https://v.example/v1"),
        ("forensics.vision.model", "vlm-test"),
    ]
    for key, value in cases:
        result = runner.invoke(
            cli.app,
            ["config", "set", key, value, "--config", str(path)],
        )
        assert result.exit_code == 0, (key, result.output)
    cfg = load_config(path)
    assert cfg.forensics.enabled is True
    assert cfg.forensics.seed_budget == 2048
    assert cfg.forensics.time_budget_s == 30
    assert cfg.forensics.vision.base_url == "https://v.example/v1"
    assert cfg.forensics.vision.model == "vlm-test"

    result = runner.invoke(
        cli.app,
        [
            "config",
            "set",
            "forensics.enabled",
            "false",
            "--config",
            str(path),
        ],
    )
    assert result.exit_code == 0
    assert load_config(path).forensics.enabled is False


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("forensics.enabled", "yes"),
        ("forensics.enabled", ""),
        ("forensics.seed_budget", "0"),
        ("forensics.time_budget_s", "abc"),
    ],
)
def test_config_set_forensics_invalid_exit_code_2(
    tmp_path: Path, key: str, value: str
) -> None:
    """非法 forensics 键取值退出码为 2 且不写文件。"""
    path = tmp_path / "cfg.toml"
    result = runner.invoke(
        cli.app,
        ["config", "set", key, value, "--config", str(path)],
    )
    assert result.exit_code == 2
    assert not path.exists()
