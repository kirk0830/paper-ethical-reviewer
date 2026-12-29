"""取证视觉兜底通道单元测试：schema、投票、跨通道、端点解析与禁用。"""

from __future__ import annotations

import hashlib
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from paper_ethical_reviewer import credentials
from paper_ethical_reviewer.config import (
    AppConfig,
    ConfigError,
    ForensicsVisionConfig,
    set_value,
)
from paper_ethical_reviewer.discover import DocumentSpec, PaperSpec
from paper_ethical_reviewer.forensics.schema import (
    MAX_POINTS,
    TranscribedSequence,
)
from paper_ethical_reviewer.forensics.stage import (
    _downgrade_grade,
    run_forensics_stage,
)
from paper_ethical_reviewer.forensics.vision import (
    RasterPageError,
    cross_check_sequence,
    find_image_pages,
    parse_transcription,
    resolve_vision_endpoint,
    vision_disabled_limitation,
    vote_transcriptions,
)


def _load_factory(name: str) -> ModuleType:
    """从 fixtures 目录加载合成样本工厂模块。

    Args:
        name: 工厂模块文件名（不含目录）。

    Returns:
        已执行的工厂模块。
    """
    path = Path(__file__).resolve().parents[1] / "fixtures" / name
    spec = importlib.util.spec_from_file_location(Path(name).stem, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载 {name}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_pdf_factory = _load_factory("pdf_factory.py")


def _transcript(
    values: list[float],
    *,
    precision: float = 2.0,
    region: str = "Fig.1 scatter",
    axis_hint: str | None = "y-axis",
) -> TranscribedSequence:
    """构造一份合法转录结果。

    Args:
        values: 数值序列。
        precision: 精度估计。
        region: 区域描述。
        axis_hint: 轴提示。

    Returns:
        ``TranscribedSequence``。
    """
    return TranscribedSequence(
        values=values,
        precision=precision,
        region=region,
        axis_hint=axis_hint,
    )


def _clean_env() -> dict[str, str]:
    """返回不含任何 LLM/视觉变量的空环境映射。

    Returns:
        空字典。
    """
    return {}


# --- schema 与解析 ---


def test_transcribed_schema_valid_and_extra_forbid() -> None:
    """严格 schema：合法字段通过，额外字段拒绝。"""
    item = _transcript([1.25, -3.5])
    assert item.values == [1.25, -3.5]
    assert item.axis_hint == "y-axis"
    with pytest.raises(ValueError):
        TranscribedSequence.model_validate(
            {
                "values": [1.0],
                "precision": 2,
                "region": "r",
                "axis_hint": None,
                "extra": 1,
            }
        )


def test_transcribed_schema_guardrails() -> None:
    """长度上限、空序列、非有限值、精度与 region 越界均拒绝。"""
    with pytest.raises(ValueError):
        _transcript([])
    with pytest.raises(ValueError):
        _transcript([0.0] * (MAX_POINTS + 1))
    with pytest.raises(ValueError):
        _transcript([float("nan")])
    with pytest.raises(ValueError):
        _transcript([float("inf")])
    with pytest.raises(ValueError):
        _transcript([1.0], precision=-1.0)
    with pytest.raises(ValueError):
        _transcript([1.0], precision=18.0)
    with pytest.raises(ValueError):
        _transcript([1.0], region="r" * 201)
    with pytest.raises(ValueError):
        TranscribedSequence.model_validate(
            {"values": [1.0], "precision": 2, "region": "r", "axis_hint": 3}
        )


def test_parse_transcription_plain_and_fenced() -> None:
    """合法 JSON 与代码块围栏均可解析。"""
    plain = (
        '{"values": [1.5, 2.5], "precision": 1, "region": "p", '
        '"axis_hint": null}'
    )
    assert parse_transcription(plain).values == [1.5, 2.5]
    fenced = '```json\n{"values": [3.0], "precision": 0, "region": "x"}\n```'
    parsed = parse_transcription(fenced)
    assert parsed.values == [3.0]
    assert parsed.axis_hint is None


@pytest.mark.parametrize(
    "content",
    [
        "",
        "   ",
        "not json",
        "[1, 2, 3]",
        '{"values": [1.0], "precision": 2}',
        '{"values": [1.0], "precision": 2, "region": "r", "x": 1}',
    ],
)
def test_parse_transcription_invalid_raises(content: str) -> None:
    """非法 JSON、缺字段或额外字段均抛出 ValueError。"""
    with pytest.raises(ValueError):
        parse_transcription(content)


# --- k=3 投票 ---


def test_vote_all_agree() -> None:
    """3 次完全一致：全部保留、无丢弃。"""
    values = [1.23, 2.34, 3.45]
    result = vote_transcriptions([_transcript(values)] * 3)
    assert list(result.values) == pytest.approx(values)
    assert result.dropped == 0
    assert result.total == 3
    assert result.partial_ratio == 0.0
    assert result.precision == 2


def test_vote_two_of_three_keeps_majority_value() -> None:
    """2/3 一致的点保留多数值，孤立分歧不丢弃该点。"""
    first = _transcript([1.00, 2.00, 3.00])
    second = _transcript([1.00, 2.00, 3.00])
    third = _transcript([1.00, 9.99, 3.00])
    result = vote_transcriptions([first, second, third])
    assert list(result.values) == pytest.approx([1.0, 2.0, 3.0])
    assert result.dropped == 0
    assert result.total == 3
    assert result.partial_ratio == 0.0


def test_vote_three_way_disagreement_drops_point() -> None:
    """逐点三方全分歧的点丢弃并计入 partial 比例。"""
    items = [
        _transcript([1.00, 2.00]),
        _transcript([1.00, 3.00]),
        _transcript([1.00, 4.00]),
    ]
    result = vote_transcriptions(items)
    assert list(result.values) == pytest.approx([1.0])
    assert result.dropped == 1
    assert result.total == 2
    assert result.partial_ratio == pytest.approx(0.5)


def test_vote_all_disagree_drops_all() -> None:
    """3 次逐点全分歧：所有点丢弃，部分比例 1。"""
    items = [
        _transcript([1.00, 2.00]),
        _transcript([5.00, 6.00]),
        _transcript([9.00, 10.00]),
    ]
    result = vote_transcriptions(items)
    assert result.values == ()
    assert result.dropped == 2
    assert result.partial_ratio == pytest.approx(1.0)


def test_vote_within_tolerance_and_ragged_lengths() -> None:
    """容差内取均值；长度不齐时仍按 2/3 保留存在点。"""
    items = [
        _transcript([1.000, 2.000, 3.000]),
        _transcript([1.002, 2.004, 3.000]),
        _transcript([1.000, 2.000]),
    ]
    result = vote_transcriptions(items)
    assert result.dropped == 0
    assert result.total == 3
    assert result.values[0] == pytest.approx(1.0006667, abs=1e-4)
    assert result.values[1] == pytest.approx(2.0013333, abs=1e-4)
    assert result.values[2] == pytest.approx(3.0)


def test_vote_tolerance_boundary_drops_point() -> None:
    """超出容差的点不一致则丢弃。"""
    items = [
        _transcript([1.000]),
        _transcript([1.001]),
        _transcript([1.020]),
    ]
    result = vote_transcriptions(items)
    assert result.values == (1.0005,)
    assert result.dropped == 0
    strict = vote_transcriptions(items, tol=0.0001)
    assert strict.values == ()


def test_vote_requires_at_least_two_items() -> None:
    """少于 2 份有效转录拒绝投票。"""
    with pytest.raises(ValueError):
        vote_transcriptions([_transcript([1.0])])


# --- 跨通道校验 ---


def test_cross_check_no_counterpart_pure_raster_caps_b() -> None:
    """纯光栅无对照：保留投票序列并封顶 B。"""
    result = cross_check_sequence([1.0, 2.0], 2, [])
    assert result.status == "no_counterpart"
    assert result.values == (1.0, 2.0)
    assert result.grade_cap == "B"


def test_cross_check_agree_and_partial() -> None:
    """一致取全部一致值；部分一致仅取一致值并封顶 B。"""
    agree = cross_check_sequence(
        [1.00, 2.00, 3.00],
        2,
        [([1.00, 2.00, 3.00], 2)],
    )
    assert agree.status == "agree"
    assert agree.values == (1.00, 2.00, 3.00)
    partial = cross_check_sequence(
        [1.00, 2.00, 3.00],
        2,
        [([1.00, 9.99, 3.00], 2)],
    )
    assert partial.status == "partial"
    assert partial.values == (1.00, 3.00)
    assert partial.grade_cap == "B"


def test_cross_check_mismatch_not_evidence() -> None:
    """全部不一致：不计证据且封顶 C。"""
    result = cross_check_sequence(
        [1.00, 2.00],
        2,
        [([5.00, 6.00], 2)],
    )
    assert result.status == "mismatch"
    assert result.values == ()
    assert result.grade_cap == "C"


def test_cross_check_uses_matching_counterpart_among_many() -> None:
    """多个对照序列时取能对齐一致的那条。"""
    result = cross_check_sequence(
        [1.00, 2.00],
        2,
        [([7.00, 8.00], 2), ([1.00, 2.00], 2)],
    )
    assert result.status == "agree"
    assert result.values == (1.00, 2.00)


def test_raster_grade_cap_never_exceeds_b() -> None:
    """即使跨通道全一致（agree→A），raster 通道仍封顶 B。"""
    result = cross_check_sequence([1.0], 2, [([1.0], 2)])
    assert result.grade_cap == "A"
    assert _downgrade_grade(result.grade_cap, "B") == "B"


# --- 端点解析回退链 ---


def test_resolve_prefers_forensics_vision_config() -> None:
    """forensics.vision 配置优先于主 LLM 端点。"""
    cfg = AppConfig(
        llm={"base_url": "https://llm.example/v1", "model": "main"},
        forensics={
            "vision": {
                "base_url": "https://vision.example/v1",
                "model": "vlm",
            }
        },
    )
    endpoint = resolve_vision_endpoint(
        cfg,
        env={"PAPER_REVIEW_LLM_API_KEY": "sk-env"},
        secret_loader=lambda _name: None,
    )
    assert endpoint is not None
    assert endpoint.base_url == "https://vision.example/v1"
    assert endpoint.model == "vlm"
    assert endpoint.api_key == "sk-env"


def test_resolve_falls_back_to_main_llm_config() -> None:
    """未配置 forensics.vision 时回退主 LLM 端点/模型。"""
    cfg = AppConfig(llm={"base_url": "https://llm.example/v1", "model": "main"})
    endpoint = resolve_vision_endpoint(
        cfg,
        env={"PAPER_REVIEW_LLM_API_KEY": "sk-env"},
        secret_loader=lambda _name: None,
    )
    assert endpoint is not None
    assert endpoint.base_url == "https://llm.example/v1"
    assert endpoint.model == "main"


def test_resolve_env_fallback_chain() -> None:
    """配置为空时沿 forensics env → llm env → PARATERA_MAAS_URL 回退。"""
    endpoint = resolve_vision_endpoint(
        AppConfig(),
        env={
            "PAPER_REVIEW_FORENSICS_VISION_BASE_URL": "https://fv.example/v1",
            "PAPER_REVIEW_FORENSICS_VISION_MODEL": "fv-model",
            "PAPER_REVIEW_LLM_API_KEY": "sk-env",
        },
        secret_loader=lambda _name: None,
    )
    assert endpoint is not None
    assert endpoint.base_url == "https://fv.example/v1"
    assert endpoint.model == "fv-model"
    endpoint = resolve_vision_endpoint(
        AppConfig(),
        env={
            "PAPER_REVIEW_LLM_BASE_URL": "https://llm-env.example/v1",
            "PAPER_REVIEW_LLM_MODEL": "llm-env-model",
            "PAPER_REVIEW_LLM_API_KEY": "sk-env",
        },
        secret_loader=lambda _name: None,
    )
    assert endpoint is not None
    assert endpoint.base_url == "https://llm-env.example/v1"
    assert endpoint.model == "llm-env-model"
    endpoint = resolve_vision_endpoint(
        AppConfig(),
        env={
            "PARATERA_MAAS_URL": "https://maas.example/v1",
            "PAPER_REVIEW_LLM_MODEL": "llm-env-model",
            "PAPER_REVIEW_LLM_API_KEY": "sk-env",
        },
        secret_loader=lambda _name: None,
    )
    assert endpoint is not None
    assert endpoint.base_url == "https://maas.example/v1"


def test_resolve_secret_loader_and_missing_fields() -> None:
    """环境变量无密钥时走凭据管理器；缺任一项返回 None。"""
    cfg = AppConfig(llm={"base_url": "https://llm.example/v1", "model": "main"})
    endpoint = resolve_vision_endpoint(
        cfg,
        env={},
        secret_loader=lambda _name: " sk-secret ",
    )
    assert endpoint is not None
    assert endpoint.api_key == "sk-secret"
    assert (
        resolve_vision_endpoint(
            cfg,
            env={},
            secret_loader=lambda _name: None,
        )
        is None
    )
    assert (
        resolve_vision_endpoint(
            AppConfig(llm={"base_url": "https://llm.example/v1"}),
            env={"PAPER_REVIEW_LLM_API_KEY": "sk"},
            secret_loader=lambda _name: None,
        )
        is None
    )
    assert (
        resolve_vision_endpoint(
            AppConfig(llm={"model": "main"}),
            env={"PAPER_REVIEW_LLM_API_KEY": "sk"},
            secret_loader=lambda _name: None,
        )
        is None
    )


# --- 光栅页判定与配置 ---


def test_find_image_pages_raster_and_text(tmp_path: Path) -> None:
    """含图像 XObject 的页被检出；纯文本 PDF 无光栅页。"""
    raster = tmp_path / "raster.pdf"
    raster.write_bytes(_pdf_factory.raster_image_pdf(2))
    assert find_image_pages(raster) == [1, 2]
    text = tmp_path / "text.pdf"
    text.write_bytes(_pdf_factory.single_column_pdf())
    assert find_image_pages(text) == []
    with pytest.raises(RasterPageError):
        find_image_pages(tmp_path / "missing.pdf")


def test_vision_config_max_pages_default_and_set_value() -> None:
    """forensics.vision.max_pages 默认 4，可写正整数并校验非法值。"""
    assert ForensicsVisionConfig().max_pages == 4
    cfg = set_value(AppConfig(), "forensics.vision.max_pages", "6")
    assert cfg.forensics.vision.max_pages == 6
    for bad in ("0", "-1", "abc", "", "1.5"):
        with pytest.raises(ConfigError):
            set_value(AppConfig(), "forensics.vision.max_pages", bad)
    with pytest.raises(ValueError):
        ForensicsVisionConfig(max_pages=0)


def test_stage_vision_disabled_guidance_limitation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """视觉未配置：不报错，记引导 limitation，光栅页不计候选。"""
    for name in (
        "PAPER_REVIEW_LLM_API_KEY",
        "OPENAI_API_KEY",
        "PARATERA_QIAO_API",
        "PARATERA_MAAS_URL",
        "PAPER_REVIEW_LLM_BASE_URL",
        "PAPER_REVIEW_LLM_MODEL",
        "PAPER_REVIEW_FORENSICS_VISION_BASE_URL",
        "PAPER_REVIEW_FORENSICS_VISION_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(credentials, "get_secret", lambda _name: None)
    pdf_path = tmp_path / "raster.pdf"
    pdf_path.write_bytes(_pdf_factory.raster_image_pdf(1))
    digest = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    paper = PaperSpec(
        paper_id="raster_deadbeef",
        source_name="raster",
        documents=(DocumentSpec(path=pdf_path, role="main", sha256=digest),),
    )
    cfg = AppConfig(
        forensics={"enabled": True, "seed_budget": 16, "time_budget_s": 30}
    )
    outcome = run_forensics_stage(
        paper,
        markdown_by_file={},
        cfg=cfg,
        vector_max_pages=0,
    )
    assert outcome.issues == []
    assert outcome.candidate_count == 0
    assert outcome.raster_candidate_count == 1
    assert outcome.raster_transcribed_count == 0
    assert any("视觉端点未配置" in item for item in outcome.limitations)
    assert "造假" not in vision_disabled_limitation()


def test_stage_raster_max_pages_limit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """光栅候选页数受 forensics.vision.max_pages 限制。"""
    for name in (
        "PAPER_REVIEW_LLM_API_KEY",
        "OPENAI_API_KEY",
        "PARATERA_QIAO_API",
        "PARATERA_MAAS_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(credentials, "get_secret", lambda _name: None)
    pdf_path = tmp_path / "raster.pdf"
    pdf_path.write_bytes(_pdf_factory.raster_image_pdf(3))
    digest = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    paper = PaperSpec(
        paper_id="raster_deadbeef",
        source_name="raster",
        documents=(DocumentSpec(path=pdf_path, role="main", sha256=digest),),
    )
    cfg = AppConfig(
        forensics={
            "enabled": True,
            "seed_budget": 16,
            "vision": {"max_pages": 2},
        }
    )
    outcome = run_forensics_stage(
        paper,
        markdown_by_file={},
        cfg=cfg,
        vector_max_pages=0,
    )
    assert outcome.raster_candidate_count == 2
