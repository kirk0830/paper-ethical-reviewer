"""输入路径发现与分组：把命令行路径解析为论文清单。"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

_CHUNK_SIZE = 1024 * 1024
_DATA_SUFFIXES = frozenset({".xlsx", ".csv", ".txt"})

_SI_WORD_RE = re.compile(
    r"(?<![a-z0-9])"
    r"(?:supporting|supplementary|supplement|appendix|esi|si)"
    r"(?![a-z0-9])",
)
_SI_PHRASE_RE = re.compile(
    r"(?<![a-z0-9])"
    r"(?:supporting[\s_-]+(?:information|info)"
    r"|supplementary[\s_-]+information)"
    r"(?![a-z0-9])",
)
_SI_CN_KEYWORDS = ("补充", "附录", "支持信息")

_UNSAFE_NAME_RE = re.compile(r'[\s<>:"/\\|?*\x00-\x1f\x7f]')


class DiscoverError(ValueError):
    """输入路径无法按分组规则解析为论文清单。"""


@dataclass(frozen=True)
class DocumentSpec:
    """单个输入 PDF 文档。

    Attributes:
        path: 文档绝对路径（resolve 后）。
        role: 文档角色，``"main"`` 或 ``"si"``。
        sha256: 文件内容的 SHA-256 小写十六进制摘要。
    """

    path: Path
    role: str
    sha256: str


@dataclass(frozen=True)
class PaperSpec:
    """一篇待审查论文及其文档。

    Attributes:
        paper_id: 安全化来源名加下划线与正文 sha256 前 8 位。
        source_name: 来源名：文件夹名或正文 PDF 的文件名 stem。
        documents: PDF 文档元组，正文在前。
        data_documents: 同目录 SI 数据文件元组（xlsx/csv/txt，role 为
            ``"si"``），按文件名不区分大小写排序；仅目录模式收集。
    """

    paper_id: str
    source_name: str
    documents: tuple[DocumentSpec, ...]
    data_documents: tuple[DocumentSpec, ...] = ()


def discover_papers(
    paths: Sequence[Path],
    batch: bool = False,
) -> list[PaperSpec]:
    """把输入路径解析为论文清单。

    Args:
        paths: 命令行传入的路径序列（文件或目录）。
        batch: 是否显式启用二级文件夹批处理模式。

    Returns:
        论文清单；批处理模式下按子目录名（不区分大小写）排序。

    Raises:
        DiscoverError: 路径为空、不存在、类型不合法或结构不符合规则。
    """
    raw_paths = [Path(item) for item in paths]
    if not raw_paths:
        raise DiscoverError("未提供任何输入路径")
    for raw in raw_paths:
        if not raw.exists():
            raise DiscoverError(f"路径不存在: {raw}")
    if len(raw_paths) > 1 and not all(item.is_file() for item in raw_paths):
        raise DiscoverError("不能同时传入多个目录，或目录与文件混传")
    if len(raw_paths) == 1 and raw_paths[0].is_dir():
        return _discover_directory(raw_paths[0].resolve(), batch=batch)
    files = [item.resolve() for item in raw_paths]
    for file_path in files:
        if not _is_pdf(file_path):
            raise DiscoverError(f"输入文件不是 PDF: {file_path}")
    return [_build_paper_from_files(files)]


def _is_pdf(path: Path) -> bool:
    """判断路径是否为后缀 .pdf（大小写不敏感）的普通文件。"""
    return path.is_file() and path.suffix.lower() == ".pdf"


def _is_data_file(path: Path) -> bool:
    """判断路径是否为 xlsx/csv/txt（大小写不敏感）的普通文件。"""
    return path.is_file() and path.suffix.lower() in _DATA_SUFFIXES


def _is_si_stem(stem: str) -> bool:
    """判断文件名 stem 是否匹配 SI 命名模式（大小写不敏感）。"""
    lowered = stem.lower()
    if any(keyword in lowered for keyword in _SI_CN_KEYWORDS):
        return True
    if _SI_PHRASE_RE.search(lowered):
        return True
    return _SI_WORD_RE.search(lowered) is not None


def _sanitize_name(name: str) -> str:
    """把来源名安全化为可用于文件名与 paper-id 的前缀。"""
    sanitized = _UNSAFE_NAME_RE.sub("_", name)
    sanitized = sanitized.strip().rstrip(".")
    return sanitized if sanitized else "paper"


def _sha256_file(path: Path) -> str:
    """计算文件内容的 SHA-256 小写十六进制摘要。"""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(_CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def _name_sort_key(path: Path) -> tuple[str, str]:
    """排序键：文件名不区分大小写，再以原文件名保证确定性。"""
    return (path.name.lower(), path.name)


def _build_documents(
    entries: Iterable[tuple[Path, str]],
) -> tuple[DocumentSpec, ...]:
    """按给定顺序组装 DocumentSpec，并按 sha256 去重。"""
    documents: list[DocumentSpec] = []
    seen: set[str] = set()
    for path, role in entries:
        resolved = path.resolve()
        digest = _sha256_file(resolved)
        if digest in seen:
            continue
        seen.add(digest)
        documents.append(
            DocumentSpec(path=resolved, role=role, sha256=digest),
        )
    return tuple(documents)


def _build_paper(
    source_name: str,
    entries: Sequence[tuple[Path, str]],
    data_paths: Sequence[Path] = (),
) -> PaperSpec:
    """按给定顺序组装文档、按 sha256 去重并生成 PaperSpec。

    Args:
        source_name: 来源名。
        entries: PDF 路径与角色的序列，正文在前。
        data_paths: 同目录 SI 数据文件路径序列（xlsx/csv/txt）。

    Returns:
        组装好的 PaperSpec。
    """
    documents = _build_documents(entries)
    ordered_data = sorted(data_paths, key=_name_sort_key)
    data_documents = _build_documents((path, "si") for path in ordered_data)
    safe_name = _sanitize_name(source_name)
    main_sha = documents[0].sha256
    return PaperSpec(
        paper_id=f"{safe_name}_{main_sha[:8]}",
        source_name=source_name,
        documents=documents,
        data_documents=data_documents,
    )


def _build_paper_from_files(paths: Sequence[Path]) -> PaperSpec:
    """多个文件输入视为同一篇论文的正文与 SI。"""
    main_index = next(
        (
            index
            for index, path in enumerate(paths)
            if not _is_si_stem(path.stem)
        ),
        0,
    )
    main_path = paths[main_index]
    entries: list[tuple[Path, str]] = [(main_path, "main")]
    for index, path in enumerate(paths):
        if index != main_index:
            entries.append((path, "si"))
    return _build_paper(main_path.stem, entries)


def _build_directory_paper(
    source_name: str,
    pdfs: Sequence[Path],
    data_files: Sequence[Path] = (),
) -> PaperSpec:
    """对同一目录下的直接 PDF 判定正文与 SI 角色并组装。

    Args:
        source_name: 来源名。
        pdfs: 同目录直接包含的 PDF 路径序列。
        data_files: 同目录直接包含的 SI 数据文件路径序列。

    Returns:
        组装好的 PaperSpec。
    """
    ordered = sorted(pdfs, key=_name_sort_key)
    main_index = next(
        (
            index
            for index, path in enumerate(ordered)
            if not _is_si_stem(path.stem)
        ),
        None,
    )
    if main_index is None:
        main_index = 0
    main_path = ordered[main_index]
    entries: list[tuple[Path, str]] = [(main_path, "main")]
    entries.extend(
        (path, "si")
        for index, path in enumerate(ordered)
        if index != main_index
    )
    return _build_paper(source_name, entries, data_files)


def _has_pdf_below(directory: Path) -> bool:
    """判断目录更深处（不含直接子项）是否存在 PDF 文件。"""
    return any(_is_pdf(item) for item in directory.rglob("*"))


def _discover_directory(root: Path, batch: bool) -> list[PaperSpec]:
    """按目录结构（平铺单篇或二级批处理）发现论文。"""
    children = list(root.iterdir())
    pdfs = [item for item in children if _is_pdf(item)]
    subdirs = [item for item in children if item.is_dir()]
    if pdfs and subdirs:
        raise DiscoverError(
            "目录中同时存在 PDF 与子文件夹，无法判定结构。"
            "请改用以下两种结构之一："
            "① 正文与 SI 平铺放在同一目录（视为一篇论文）；"
            "② 根目录下每篇论文一个子文件夹（批量审查，"
            "子文件夹内平铺正文与 SI）。"
            f"当前目录：{root}"
        )
    if pdfs:
        if batch:
            raise DiscoverError(
                f"--batch 只用于二级文件夹模式，当前为平铺目录: {root}"
            )
        data_files = [item for item in children if _is_data_file(item)]
        return [_build_directory_paper(root.name, pdfs, data_files)]
    if not subdirs:
        raise DiscoverError(f"目录为空或不含 PDF: {root}")
    papers: list[PaperSpec] = []
    for subdir in sorted(subdirs, key=_name_sort_key):
        sub_children = list(subdir.iterdir())
        sub_pdfs = [item for item in sub_children if _is_pdf(item)]
        if not sub_pdfs:
            if _has_pdf_below(subdir):
                raise DiscoverError(f"目录层级过深，PDF 位于更深层: {subdir}")
            continue
        sub_data = [item for item in sub_children if _is_data_file(item)]
        papers.append(
            _build_directory_paper(subdir.name, sub_pdfs, sub_data),
        )
    if not papers:
        raise DiscoverError(f"没有任何子目录包含 PDF: {root}")
    return papers
