"""取证 pipeline stage 编排：候选收集→披露降级→沙箱重放→分级→复现包。

纯编排层，不改重放算法：SI 数据文件直读、PDF 文本层 Markdown 表格
（本地/OCR 双通道可用时仅一致值计证据并封顶分级）、PDF 矢量图形层
坐标三路收集候选；披露正则先行降级；逐候选经 ``run_replay_sandboxed``
枚举 legacy/pcg64 × uniform/normal 四种组合；A/B 级匹配映射为
``category="rng_seed_replay"`` 的 Issue 并写自包含复现包
（replay.py + compare.csv），C 级与披露命中仅记 limitations。
"""

from __future__ import annotations

import csv
import math
import re
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import pypdfium2 as pdfium

from paper_ethical_reviewer.config import AppConfig
from paper_ethical_reviewer.discover import PaperSpec
from paper_ethical_reviewer.events import EventEmitter
from paper_ethical_reviewer.forensics.acquire import (
    DataAcquisitionError,
    acquire_data_file,
)
from paper_ethical_reviewer.forensics.cache import ForensicsCache
from paper_ethical_reviewer.forensics.pdf_acquire import (
    PdfAcquisitionError,
    agree_sequences,
    extract_tables_from_markdown,
    extract_vector_coordinates,
)
from paper_ethical_reviewer.forensics.replay import _generate_stream
from paper_ethical_reviewer.forensics.sandbox import (
    SandboxError,
    run_replay_sandboxed,
)
from paper_ethical_reviewer.forensics.schema import (
    CandidateSequence,
    ReplayGrade,
    ReplayHypothesis,
    ReplayMatch,
)
from paper_ethical_reviewer.forensics.scoring import tolerance
from paper_ethical_reviewer.forensics.seeds import common_seeds
from paper_ethical_reviewer.llm.schema import Evidence, Issue

DEFAULT_VECTOR_MAX_PAGES = 8
_AGREEMENT_TOL = 1e-9
_GRADE_RANK: dict[str, int] = {"C": 0, "B": 1, "A": 2}
_SEVERITY_BY_GRADE: dict[str, str] = {"A": "major", "B": "minor"}
_GENERATOR_LABELS: dict[str, str] = {
    "legacy": "numpy RandomState",
    "pcg64": "numpy default_rng(PCG64)",
}
_COMBOS: tuple[tuple[str, str], ...] = (
    ("legacy", "normal"),
    ("legacy", "uniform"),
    ("pcg64", "normal"),
    ("pcg64", "uniform"),
)
_DISCLOSURE_RE = re.compile(
    r"\b(?:simulat\w*|synthetic\w*|jitter\w*|imput\w*"
    r"|seed(?:s|ing)?|practice[\s_-]+dataset)\b",
    re.IGNORECASE,
)
_DISCLOSURE_CN_TERMS = ("模拟", "合成", "插补", "示意")
_REPLAY_TEMPLATE = '''"""seed 重放复现包：独立重跑验证（仅依赖 numpy）。

用法：``python replay.py [输出目录]``（缺省输出到脚本所在目录）。
退出码 0 表示重放块与论文数值在舍入容差内逐点吻合。
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import numpy as np

SEED = {seed}
GENERATOR = "{generator}"
DISTRIBUTION = "{distribution}"
OFFSET = {offset}
A = {a!r}
B = {b!r}
N = {n}
PRECISION = {precision}
VALUES = {values!r}
GRADE = "{grade}"
EXCESS_BITS = {excess_bits!r}


def _stream(length: int) -> np.ndarray:
    """按生成器与分布族重放标准随机流。"""
    if GENERATOR == "legacy":
        state = np.random.RandomState(SEED)
        if DISTRIBUTION == "normal":
            return state.standard_normal(length)
        return state.random_sample(length)
    rng = np.random.default_rng(SEED)
    if DISTRIBUTION == "normal":
        return rng.standard_normal(length)
    return rng.random(length)


def _longest_run(mask: np.ndarray) -> tuple[int, int]:
    """返回布尔掩码中最长连续 True 区间的 (起点, 长度)。"""
    best_start = 0
    best_len = 0
    run_start = -1
    for index, flag in enumerate(mask.tolist()):
        if flag:
            if run_start < 0:
                run_start = index
        elif run_start >= 0:
            length = index - run_start
            if length > best_len:
                best_start, best_len = run_start, length
            run_start = -1
    if run_start >= 0:
        length = mask.size - run_start
        if length > best_len:
            best_start, best_len = run_start, length
    return best_start, best_len


def main() -> int:
    """重放并逐点比对，写出 compare.csv，返回进程退出码。"""
    values = np.asarray(VALUES, dtype=np.float64)
    m = values.size
    stream = _stream(OFFSET + m)
    window = stream[OFFSET : OFFSET + m]
    predicted = A + B * window
    resid = values - predicted
    value_range = float(np.ptp(values))
    tol = max(1.5 * 10.0 ** (-PRECISION), 1e-4 * value_range)
    start, length = _longest_run(np.abs(resid) <= tol)
    if length != N:
        print(
            f"重放块长度不符：期望 {{N}}，实际 {{length}}",
            file=sys.stderr,
        )
        return 1
    out_dir = (
        Path(sys.argv[1])
        if len(sys.argv) > 1
        else Path(__file__).resolve().parent
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / "compare.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["index", "observed", "replayed", "residual"])
        for j in range(length):
            i = start + j
            writer.writerow(
                [
                    i,
                    repr(float(values[i])),
                    repr(float(predicted[i])),
                    repr(float(resid[i])),
                ]
            )
    max_resid = float(np.max(np.abs(resid[start : start + length])))
    print(
        f"seed={{SEED}} generator={{GENERATOR}} "
        f"distribution={{DISTRIBUTION}} offset={{OFFSET}} n={{length}} "
        f"max|residual|={{max_resid:.3g}} tol={{tol:.3g}} "
        f"grade={{GRADE}} excess_bits={{EXCESS_BITS:.1f}}"
    )
    return 0 if max_resid <= tol else 1


if __name__ == "__main__":
    raise SystemExit(main())
'''


@dataclass(frozen=True)
class ForensicsOutcome:
    """一次取证 stage 的产出。

    Attributes:
        issues: A/B 级匹配映射出的审查问题（category=rng_seed_replay）。
        limitations: C 级线索、披露降级与采集/重放失败说明。
        report_subdir: 复现包目录 ``reports/<paper-id>/forensics/``；
            未写出任何复现包时为 None。
        candidate_count: 收集到的候选数值序列总数。
        match_count: 达到 A/B 级的匹配数（即 issues 数）。
        disclosed_count: 因披露命中被降级的候选序列数。
    """

    issues: list[Issue] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    report_subdir: Path | None = None
    candidate_count: int = 0
    match_count: int = 0
    disclosed_count: int = 0


@dataclass(frozen=True)
class _Candidate:
    """一条待重放候选及其证据上限。

    Attributes:
        sequence: 候选数值序列（含 document/location 锚点）。
        precision: 打印小数位（取自获取通道元数据）。
        grade_cap: 证据分级上限（双通道部分一致封顶 B）。
        channel: 来源通道标签（si/pdf-table/pdf-table-dual/vector）。
    """

    sequence: CandidateSequence
    precision: int
    grade_cap: ReplayGrade
    channel: str


def find_disclosure_terms(text: str) -> list[str]:
    """扫描文本中的披露关键词（正则，大小写不敏感）。

    英文词表：simulation/simulated 等 simulat*、synthetic*、jitter*、
    imputation/imputed 等 imput*、seed/seeds/seeding、practice dataset；
    中文词表：模拟、合成、插补、示意。

    Args:
        text: 正文/图注 Markdown 文本。

    Returns:
        命中的关键词列表（英文小写、去重保序）。
    """
    hits: list[str] = []
    for match in _DISCLOSURE_RE.finditer(text):
        term = match.group(0).lower()
        if term not in hits:
            hits.append(term)
    for term in _DISCLOSURE_CN_TERMS:
        if term in text and term not in hits:
            hits.append(term)
    return hits


def _check_cancel(cancel_event: threading.Event | None) -> None:
    """取消事件已置位时抛出 RunCancelled（延迟导入避免循环依赖）。

    Args:
        cancel_event: 取消事件或 None。

    Raises:
        RunCancelled: 取消事件已置位。
    """
    if cancel_event is not None and cancel_event.is_set():
        from paper_ethical_reviewer.pipeline import RunCancelled

        raise RunCancelled()


def _emit(emit: EventEmitter | None, event: str, **fields: object) -> None:
    """在发射器存在时输出一条事件。

    Args:
        emit: 事件发射器或 None。
        event: 事件名。
        **fields: 事件附加字段。
    """
    if emit is not None:
        emit.emit(event, **fields)


def _collect_si_candidates(
    paper: PaperSpec,
    limitations: list[str],
) -> list[_Candidate]:
    """直读 SI 数据文件收集候选（零转录误差通道，上限 A）。

    Args:
        paper: 论文规格。
        limitations: 采集失败说明追加到此列表（原地写）。

    Returns:
        SI 通道候选列表。
    """
    candidates: list[_Candidate] = []
    for doc in paper.data_documents:
        try:
            result = acquire_data_file(doc.path)
        except DataAcquisitionError as exc:
            limitations.append(
                f"数值取证：无法读取数据文件 {doc.path.name}：{exc}"
            )
            continue
        for item in result.sequences:
            candidates.append(
                _Candidate(item.sequence, item.precision, "A", "si")
            )
    return candidates


def _collect_table_candidates(
    markdown_by_file: Mapping[str, str],
    local_markdown_by_file: Mapping[str, str] | None,
    limitations: list[str],
) -> list[_Candidate]:
    """从 PDF 文本层 Markdown 表格收集候选。

    本地与 OCR 双通道均可用且文本不同时，经 ``agree_sequences`` 仅
    一致值计证据并按一致性封顶分级；单通道时直接采用该通道序列。

    Args:
        markdown_by_file: 文件名到主抽取 Markdown 的映射。
        local_markdown_by_file: 文件名到本地通道 Markdown 的映射；
            None 或缺项时按单通道处理。
        limitations: 不一致/单通道弱线索说明追加到此列表（原地写）。

    Returns:
        文本层表格通道候选列表。
    """
    candidates: list[_Candidate] = []
    local_map = local_markdown_by_file or {}
    for filename, markdown in markdown_by_file.items():
        local_md = local_map.get(filename)
        if local_md is None or local_md == markdown:
            for item in extract_tables_from_markdown(markdown, source=filename):
                candidates.append(
                    _Candidate(item.sequence, item.precision, "A", "pdf-table")
                )
            continue
        local_items = extract_tables_from_markdown(local_md, source=filename)
        ocr_items = extract_tables_from_markdown(markdown, source=filename)
        agreement = agree_sequences(local_items, ocr_items, tol=_AGREEMENT_TOL)
        for item in agreement.items:
            if item.status in ("agree", "partial") and item.agreed_values:
                base = item.local if item.local is not None else item.ocr
                if base is None:
                    continue
                location = base.sequence.location
                suffix = f"agreement={item.status}"
                location = f"{location};{suffix}" if location else suffix
                sequence = CandidateSequence(
                    values=list(item.agreed_values),
                    document=base.sequence.document,
                    location=location,
                )
                candidates.append(
                    _Candidate(
                        sequence,
                        base.precision,
                        item.grade_cap,
                        "pdf-table-dual",
                    )
                )
            else:
                base = item.local if item.local is not None else item.ocr
                where = base.sequence.location if base is not None else filename
                limitations.append(
                    f"数值取证弱线索：{filename} 表格双通道不一致或仅单通道"
                    f"（{item.status}，{where}），未计证据。"
                )
    return candidates


def _collect_vector_candidates(
    paper: PaperSpec,
    vector_max_pages: int,
    limitations: list[str],
) -> list[_Candidate]:
    """从 PDF 矢量图形层收集散点/柱标记坐标候选（上限 A）。

    Args:
        paper: 论文规格。
        vector_max_pages: 每个 PDF 最多扫描的页数（0 表示禁用矢量通道）。
        limitations: 采集失败说明追加到此列表（原地写）。

    Returns:
        矢量通道候选列表。
    """
    candidates: list[_Candidate] = []
    if vector_max_pages <= 0:
        return candidates
    for doc in paper.documents:
        try:
            document = pdfium.PdfDocument(str(doc.path))
        except Exception as exc:
            limitations.append(
                f"数值取证：无法打开 PDF 矢量层 {doc.path.name}：{exc}"
            )
            continue
        try:
            page_count = len(document)
        finally:
            document.close()
        for page_index in range(min(page_count, vector_max_pages)):
            try:
                items = extract_vector_coordinates(
                    doc.path, page_index=page_index
                )
            except PdfAcquisitionError as exc:
                limitations.append(f"数值取证：矢量坐标提取失败：{exc}")
                break
            for item in items:
                candidates.append(
                    _Candidate(item.sequence, item.precision, "A", "vector")
                )
    return candidates


def _downgrade_grade(grade: ReplayGrade, cap: ReplayGrade) -> ReplayGrade:
    """按通道证据上限封顶匹配分级。

    Args:
        grade: 重放算法给出的分级。
        cap: 通道证据上限。

    Returns:
        两者中较低的分级。
    """
    return grade if _GRADE_RANK[grade] <= _GRADE_RANK[cap] else cap


def _locate_block(
    values: list[float],
    match: ReplayMatch,
    precision: int,
) -> int | None:
    """重放生成流并定位匹配块在候选序列中的起点。

    以最终仿射参数重算逐点残差，取容差内最长连续区间；长度不符时
    回退为与 ``match.residuals`` 逐点对齐搜索。

    Args:
        values: 候选数值序列。
        match: 重放匹配结果。
        precision: 打印小数位。

    Returns:
        匹配块起点（0 起）；无法定位时返回 None。
    """
    m = len(values)
    if match.n > m:
        return None
    stream = _generate_stream(
        match.generator,
        match.distribution,
        match.seed,
        match.offset + m,
    )
    window = stream[match.offset : match.offset + m]
    predicted = match.a + match.b * window
    value_range = max(values) - min(values)
    tol = tolerance(precision, value_range)
    resid = [values[i] - float(predicted[i]) for i in range(m)]
    best_start = 0
    best_len = 0
    run_start = -1
    for index, item in enumerate(resid):
        if abs(item) <= tol:
            if run_start < 0:
                run_start = index
        elif run_start >= 0:
            length = index - run_start
            if length > best_len:
                best_start, best_len = run_start, length
            run_start = -1
    if run_start >= 0:
        length = m - run_start
        if length > best_len:
            best_start, best_len = run_start, length
    if best_len == match.n:
        return best_start
    for start in range(m - match.n + 1):
        if all(
            abs(resid[start + j] - match.residuals[j]) <= 1e-8
            for j in range(match.n)
        ):
            return start
    return None


def _generator_label(generator: str) -> str:
    """返回生成器的人类可读标签。

    Args:
        generator: 生成器族名。

    Returns:
        标签文本。
    """
    return _GENERATOR_LABELS.get(generator, generator)


def _build_issue(
    candidate: _Candidate,
    match: ReplayMatch,
    grade: ReplayGrade,
) -> Issue:
    """把 A/B 级匹配映射为审查问题（措辞纪律：不写「造假」）。

    Args:
        candidate: 命中的候选序列。
        match: 重放匹配结果。
        grade: 封顶后的证据分级（A 或 B）。

    Returns:
        category=rng_seed_replay 的 Issue。
    """
    sequence = candidate.sequence
    label = _generator_label(match.generator)
    bits = match.excess_bits
    document = sequence.document or "（未知文档）"
    location = sequence.location or "数值序列"
    quote = ", ".join(repr(value) for value in sequence.values[:8])
    title = f"数值序列与 {label}(seed={match.seed}) 重放输出精确吻合"
    description = (
        f"{document} 的数值序列（{location}）中连续 {match.n} 个数值与 "
        f"{label} 在 seed={match.seed}、{match.distribution} 分布、"
        f"流偏移 {match.offset} 处的输出经仿射变换"
        f"（a={match.a:.6g}, b={match.b:.6g}）后逐点吻合，"
        f"富余证据量 {bits:.1f} bits（证据分级 {grade}）。"
    )
    rationale = (
        f"数值与生成器 {label}(seed={match.seed}) 输出精确吻合，"
        f"巧合概率 < 2^-{math.floor(bits)}"
        f"（富余 {bits:.1f} bits，n={match.n}）。"
    )
    if grade == "B":
        rationale += "需人工复核。"
    suggestion = (
        "请核对数据生成代码与随机种子设置，确认数值来源；"
        "可用报告 forensics/ 目录的复现包独立重跑验证。"
    )
    return Issue(
        category="rng_seed_replay",
        severity=_SEVERITY_BY_GRADE[grade],
        evidence_grade=grade,
        title=title,
        description=description,
        evidence=[Evidence(document=document, location=location, quote=quote)],
        rationale=rationale,
        suggestion=suggestion,
    )


def _write_compare_csv(
    path: Path,
    values: list[float],
    match: ReplayMatch,
    start: int,
) -> None:
    """写出逐点观测 vs 重放 vs 残差对照表。

    Args:
        path: compare.csv 目标路径。
        values: 候选数值序列。
        match: 重放匹配结果。
        start: 匹配块起点（0 起）。
    """
    m = len(values)
    stream = _generate_stream(
        match.generator,
        match.distribution,
        match.seed,
        match.offset + m,
    )
    window = stream[match.offset : match.offset + m]
    predicted = match.a + match.b * window
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["index", "observed", "replayed", "residual"])
        for j in range(match.n):
            i = start + j
            writer.writerow(
                [
                    i,
                    repr(float(values[i])),
                    repr(float(predicted[i])),
                    repr(float(values[i] - predicted[i])),
                ]
            )


def _write_replay_package(
    forensics_dir: Path,
    index: int,
    candidate: _Candidate,
    match: ReplayMatch,
    grade: ReplayGrade,
) -> tuple[Path, Path] | None:
    """为一条 A/B 级 finding 写自包含复现包。

    首条 finding 写 ``replay.py`` + ``compare.csv``，后续 finding 追加
    序号后缀（``replay_2.py`` 等）。replay.py 仅依赖 numpy，可独立
    子进程重跑验证。

    Args:
        forensics_dir: 复现包根目录 ``reports/<paper-id>/forensics/``。
        index: finding 序号（1 起）。
        candidate: 命中的候选序列。
        match: 重放匹配结果。
        grade: 封顶后的证据分级。

    Returns:
        ``(replay.py 路径, compare.csv 路径)``；无法定位匹配块时返回
        None。
    """
    start = _locate_block(candidate.sequence.values, match, candidate.precision)
    if start is None:
        return None
    suffix = "" if index == 1 else f"_{index}"
    replay_path = forensics_dir / f"replay{suffix}.py"
    compare_path = forensics_dir / f"compare{suffix}.csv"
    forensics_dir.mkdir(parents=True, exist_ok=True)
    script = _REPLAY_TEMPLATE.format(
        seed=match.seed,
        generator=match.generator,
        distribution=match.distribution,
        offset=match.offset,
        a=match.a,
        b=match.b,
        n=match.n,
        precision=candidate.precision,
        values=candidate.sequence.values,
        grade=grade,
        excess_bits=match.excess_bits,
    )
    replay_path.write_text(script, encoding="utf-8", newline="\n")
    _write_compare_csv(compare_path, candidate.sequence.values, match, start)
    return replay_path, compare_path


def _replay_candidate(
    candidate: _Candidate,
    cfg: AppConfig,
    cache: ForensicsCache | None,
    seeds: list[int],
    limitations: list[str],
) -> tuple[ReplayMatch, ReplayGrade] | None:
    """对单条候选枚举四种生成器×分布组合做沙箱重放。

    Args:
        candidate: 待重放候选。
        cfg: 应用配置（取 time_budget_s）。
        cache: 重放结果缓存或 None。
        seeds: 截断至 seed_budget 的常用种子列表。
        limitations: 重放失败说明追加到此列表（原地写）。

    Returns:
        最优 ``(匹配, 封顶分级)``；无达标匹配时返回 None。
    """
    best: tuple[ReplayMatch, ReplayGrade] | None = None
    for generator, distribution in _COMBOS:
        hyp = ReplayHypothesis(
            generator=generator,
            distribution=distribution,
            seeds=seeds,
            precision=candidate.precision,
        )
        try:
            matches = run_replay_sandboxed(
                candidate.sequence,
                hyp,
                timeout_s=cfg.forensics.time_budget_s,
                cache=cache,
                min_grade="C",
            )
        except SandboxError as exc:
            limitations.append(
                f"数值取证：重放失败（{candidate.sequence.location}，"
                f"{generator}/{distribution}）：{exc}"
            )
            continue
        for match in matches:
            grade = _downgrade_grade(match.grade, candidate.grade_cap)
            if best is None or (
                _GRADE_RANK[grade],
                match.excess_bits,
            ) > (_GRADE_RANK[best[1]], best[0].excess_bits):
                best = (match, grade)
    return best


def run_forensics_stage(
    paper: PaperSpec,
    *,
    markdown_by_file: Mapping[str, str],
    cfg: AppConfig,
    cache: ForensicsCache | None = None,
    local_markdown_by_file: Mapping[str, str] | None = None,
    report_dir: Path | None = None,
    vector_max_pages: int = DEFAULT_VECTOR_MAX_PAGES,
    emit: EventEmitter | None = None,
    cancel_event: threading.Event | None = None,
) -> ForensicsOutcome:
    """执行取证 stage：收集候选→披露降级→沙箱重放→分级→复现包。

    披露检测先行：任一文档 Markdown 命中披露词表时，全部候选降级为
    「已披露，不告警」（记 limitations，不进 issues，不做重放）。

    Args:
        paper: 论文规格（含 PDF 文档与 SI 数据文件）。
        markdown_by_file: 文件名到主抽取 Markdown 的映射。
        cfg: 应用配置（forensics.seed_budget/time_budget_s）。
        cache: 重放结果 sha256 幂等缓存或 None。
        local_markdown_by_file: 文件名到本地通道 Markdown 的映射；
            与主抽取文本不同时启用双通道对表。
        report_dir: 报告目录 ``reports/<paper-id>/``；None 时不写复现包。
        vector_max_pages: 每个 PDF 矢量层最多扫描页数（0 禁用）。
        emit: 事件发射器或 None。
        cancel_event: 取消事件或 None。

    Returns:
        含 issues/limitations/复现包目录与统计的 ForensicsOutcome。

    Raises:
        RunCancelled: 取消事件已置位。
    """
    _check_cancel(cancel_event)
    limitations: list[str] = []
    candidates = _collect_si_candidates(paper, limitations)
    candidates.extend(
        _collect_table_candidates(
            markdown_by_file, local_markdown_by_file, limitations
        )
    )
    candidates.extend(
        _collect_vector_candidates(paper, vector_max_pages, limitations)
    )
    combined_markdown = "\n".join(markdown_by_file.values())
    terms = find_disclosure_terms(combined_markdown)
    if terms:
        if candidates:
            limitations.append(
                "数值取证：正文/图注检测到披露关键词（"
                + "、".join(terms)
                + f"），{len(candidates)} 条候选数值序列按"
                "「已披露，不告警」降级，未计入问题。"
            )
        return ForensicsOutcome(
            limitations=limitations,
            candidate_count=len(candidates),
            disclosed_count=len(candidates),
        )
    seeds = common_seeds()[: cfg.forensics.seed_budget]
    issues: list[Issue] = []
    forensics_dir = report_dir / "forensics" if report_dir is not None else None
    report_subdir: Path | None = None
    finding_index = 0
    for candidate in candidates:
        _check_cancel(cancel_event)
        _emit(
            emit,
            "forensics_candidate",
            document=candidate.sequence.document,
            location=candidate.sequence.location,
            channel=candidate.channel,
        )
        best = _replay_candidate(candidate, cfg, cache, seeds, limitations)
        if best is None:
            continue
        match, grade = best
        if grade == "C":
            limitations.append(
                f"数值取证弱线索（C 级）：{candidate.sequence.document}"
                f"（{candidate.sequence.location}）与 "
                f"{_generator_label(match.generator)}(seed={match.seed}) "
                f"部分吻合（n={match.n}，富余 {match.excess_bits:.1f} bits），"
                "未达告警阈值，仅记录。"
            )
            continue
        finding_index += 1
        issues.append(_build_issue(candidate, match, grade))
        if forensics_dir is not None:
            written = _write_replay_package(
                forensics_dir, finding_index, candidate, match, grade
            )
            if written is None:
                limitations.append(
                    "数值取证：无法定位匹配块，未写出复现包"
                    f"（{candidate.sequence.location}）。"
                )
            else:
                report_subdir = forensics_dir
    return ForensicsOutcome(
        issues=issues,
        limitations=limitations,
        report_subdir=report_subdir,
        candidate_count=len(candidates),
        match_count=len(issues),
        disclosed_count=0,
    )
