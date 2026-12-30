"""discover 模块单元测试：输入路径发现与分组规则。"""

import hashlib
from pathlib import Path

import pytest

from paper_ethical_reviewer.discover import (
    DiscoverError,
    DocumentSpec,
    _is_si_stem,
    _sanitize_name,
    discover_papers,
)


def _write_pdf(path: Path, content: str | None = None) -> Path:
    """在指定路径写入自造 PDF 文件。

    Args:
        path: 目标文件路径，父目录不存在时自动创建。
        content: 文件字节内容；None 时以文件名生成唯一内容。

    Returns:
        写入后的文件路径。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    if content is None:
        content = f"%PDF-1.4\n{path.name}"
    path.write_bytes(content.encode("utf-8"))
    return path


def _sha(content: str) -> str:
    """返回字符串内容（UTF-8）的 SHA-256 十六进制摘要。"""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def test_empty_paths_raises() -> None:
    """无输入路径抛出 DiscoverError。"""
    with pytest.raises(DiscoverError):
        discover_papers([])


def test_missing_path_raises(tmp_path: Path) -> None:
    """路径不存在时抛出 DiscoverError 并指明路径。"""
    missing = tmp_path / "nope.pdf"
    with pytest.raises(DiscoverError, match="nope.pdf"):
        discover_papers([missing])


def test_single_file(tmp_path: Path) -> None:
    """单个 PDF 文件输出一篇，角色为 main，字段符合契约。"""
    content = "%PDF-1.4\nsingle"
    pdf = _write_pdf(tmp_path / "My Paper.pdf", content)
    papers = discover_papers([pdf])
    assert len(papers) == 1
    paper = papers[0]
    assert paper.source_name == "My Paper"
    assert paper.paper_id == f"My_Paper_{_sha(content)[:8]}"
    assert paper.documents == (
        DocumentSpec(path=pdf.resolve(), role="main", sha256=_sha(content)),
    )


def test_single_pdf_extension_case_insensitive(tmp_path: Path) -> None:
    """后缀 .PDF 大写同样视为 PDF。"""
    pdf = _write_pdf(tmp_path / "PAPER.PDF")
    papers = discover_papers([pdf])
    assert papers[0].documents[0].role == "main"


def test_single_non_pdf_raises(tmp_path: Path) -> None:
    """单个非 PDF 文件输入抛出 DiscoverError。"""
    txt = tmp_path / "paper.txt"
    txt.write_text("not a pdf", encoding="utf-8")
    with pytest.raises(DiscoverError):
        discover_papers([txt])


def test_relative_path_resolved(tmp_path: Path, monkeypatch) -> None:
    """相对输入路径的文档 path 为 resolve 后的绝对路径。"""
    _write_pdf(tmp_path / "paper.pdf", "%PDF-1.4\nrel")
    monkeypatch.chdir(tmp_path)
    papers = discover_papers([Path("paper.pdf")])
    doc = papers[0].documents[0]
    assert doc.path == (tmp_path / "paper.pdf").resolve()
    assert doc.path.is_absolute()


def test_multiple_files_main_and_si(tmp_path: Path) -> None:
    """多个文件：非 SI 为正文，其余为 SI。"""
    main = _write_pdf(tmp_path / "article.pdf", "%PDF main")
    si = _write_pdf(
        tmp_path / "supporting_information.pdf",
        "%PDF si",
    )
    papers = discover_papers([main, si])
    paper = papers[0]
    assert paper.source_name == "article"
    assert paper.paper_id == f"article_{_sha('%PDF main')[:8]}"
    assert [d.role for d in paper.documents] == ["main", "si"]
    assert [d.path for d in paper.documents] == [
        main.resolve(),
        si.resolve(),
    ]


def test_multiple_files_si_first_picks_non_si(tmp_path: Path) -> None:
    """SI 在前时正文仍取第一个不匹配 SI 的文件。"""
    si = _write_pdf(tmp_path / "paper_si.pdf", "%PDF si")
    main = _write_pdf(tmp_path / "article.pdf", "%PDF main")
    docs = discover_papers([si, main])[0].documents
    assert [d.path.name for d in docs] == ["article.pdf", "paper_si.pdf"]
    assert [d.role for d in docs] == ["main", "si"]


def test_multiple_files_all_si_falls_back_to_first(tmp_path: Path) -> None:
    """全部匹配 SI 时取输入顺序第一个为正文。"""
    first = _write_pdf(tmp_path / "b_si.pdf", "%PDF b")
    second = _write_pdf(tmp_path / "a_supplement.pdf", "%PDF a")
    docs = discover_papers([first, second])[0].documents
    assert [d.path.name for d in docs] == ["b_si.pdf", "a_supplement.pdf"]
    assert [d.role for d in docs] == ["main", "si"]


def test_multiple_files_si_keeps_input_order(tmp_path: Path) -> None:
    """多文件输入时 SI 保持输入顺序，不按文件名重排。"""
    main = _write_pdf(tmp_path / "main.pdf", "%PDF main")
    z_si = _write_pdf(tmp_path / "z_si.pdf", "%PDF z")
    a_si = _write_pdf(tmp_path / "a_si.pdf", "%PDF a")
    docs = discover_papers([main, z_si, a_si])[0].documents
    assert [d.path.name for d in docs] == [
        "main.pdf",
        "z_si.pdf",
        "a_si.pdf",
    ]


def test_multiple_files_dedup_same_sha(tmp_path: Path) -> None:
    """多文件 sha256 重复时只保留先出现的一份。"""
    main = _write_pdf(tmp_path / "main.pdf", "%PDF same")
    dup = _write_pdf(tmp_path / "copy_si.pdf", "%PDF same")
    docs = discover_papers([main, dup])[0].documents
    assert len(docs) == 1
    assert docs[0].path.name == "main.pdf"
    assert docs[0].role == "main"


def test_multiple_files_partial_duplicate(tmp_path: Path) -> None:
    """多文件部分重复时仅去掉重复的 SI。"""
    main = _write_pdf(tmp_path / "main.pdf", "%PDF main")
    si1 = _write_pdf(tmp_path / "si1_si.pdf", "%PDF si")
    si2 = _write_pdf(tmp_path / "si2_si.pdf", "%PDF si")
    docs = discover_papers([main, si1, si2])[0].documents
    assert [d.path.name for d in docs] == ["main.pdf", "si1_si.pdf"]


def test_multiple_files_non_pdf_raises(tmp_path: Path) -> None:
    """多文件输入中混入非 PDF 抛出 DiscoverError。"""
    pdf = _write_pdf(tmp_path / "a.pdf")
    txt = tmp_path / "b.txt"
    txt.write_text("x", encoding="utf-8")
    with pytest.raises(DiscoverError):
        discover_papers([pdf, txt])


def test_flat_directory_roles_and_id(tmp_path: Path) -> None:
    """平铺目录为一篇论文，文件夹名作 source_name。"""
    folder = tmp_path / "My Folder"
    main = _write_pdf(folder / "paper.pdf", "%PDF main")
    si = _write_pdf(folder / "supplementary.pdf", "%PDF si")
    papers = discover_papers([folder])
    assert len(papers) == 1
    paper = papers[0]
    assert paper.source_name == "My Folder"
    assert paper.paper_id == f"My_Folder_{_sha('%PDF main')[:8]}"
    assert [d.role for d in paper.documents] == ["main", "si"]
    assert [d.path for d in paper.documents] == [
        main.resolve(),
        si.resolve(),
    ]


def test_flat_directory_analysis_not_si(tmp_path: Path) -> None:
    """analysis.pdf 中内嵌的 si 不得误判为 SI。"""
    folder = tmp_path / "flat"
    _write_pdf(folder / "analysis.pdf", "%PDF analysis")
    _write_pdf(folder / "paper.pdf", "%PDF paper")
    docs = discover_papers([folder])[0].documents
    assert docs[0].path.name == "analysis.pdf"
    assert docs[0].role == "main"
    assert docs[1].role == "si"


def test_flat_directory_design_not_si(tmp_path: Path) -> None:
    """design.pdf 中内嵌的 si 不得误判为 SI。"""
    folder = tmp_path / "flat"
    _write_pdf(folder / "design.pdf", "%PDF design")
    _write_pdf(folder / "paper.pdf", "%PDF paper")
    docs = discover_papers([folder])[0].documents
    assert docs[0].path.name == "design.pdf"
    assert docs[0].role == "main"


def test_flat_directory_chinese_si_name(tmp_path: Path) -> None:
    """中文“补充材料.pdf”判为 SI。"""
    folder = tmp_path / "flat"
    _write_pdf(folder / "paper.pdf", "%PDF main")
    _write_pdf(folder / "补充材料.pdf", "%PDF cn")
    docs = discover_papers([folder])[0].documents
    assert [d.path.name for d in docs] == ["paper.pdf", "补充材料.pdf"]
    assert [d.role for d in docs] == ["main", "si"]


def test_flat_directory_all_si_falls_back(tmp_path: Path) -> None:
    """平铺目录全部匹配 SI 时，文件名排序第一个改为主体。"""
    folder = tmp_path / "flat"
    _write_pdf(folder / "Supplementary.pdf", "%PDF supp")
    _write_pdf(folder / "Appendix.pdf", "%PDF app")
    docs = discover_papers([folder])[0].documents
    assert [d.path.name for d in docs] == [
        "Appendix.pdf",
        "Supplementary.pdf",
    ]
    assert [d.role for d in docs] == ["main", "si"]


def test_flat_directory_sort_case_insensitive(tmp_path: Path) -> None:
    """目录内按文件名不区分大小写排序后再判角色。"""
    folder = tmp_path / "flat"
    _write_pdf(folder / "b main.pdf", "%PDF b")
    _write_pdf(folder / "A main.pdf", "%PDF a")
    _write_pdf(folder / "Z_si.pdf", "%PDF z")
    _write_pdf(folder / "a_si.pdf", "%PDF as")
    docs = discover_papers([folder])[0].documents
    assert [d.path.name for d in docs] == [
        "A main.pdf",
        "a_si.pdf",
        "b main.pdf",
        "Z_si.pdf",
    ]
    assert [d.role for d in docs] == ["main", "si", "si", "si"]


def test_flat_directory_dedup_same_sha(tmp_path: Path) -> None:
    """平铺目录内 sha256 重复的 PDF 只保留先出现的一份。"""
    folder = tmp_path / "flat"
    _write_pdf(folder / "paper.pdf", "%PDF same")
    _write_pdf(folder / "z_copy.pdf", "%PDF same")
    docs = discover_papers([folder])[0].documents
    assert [d.path.name for d in docs] == ["paper.pdf"]


def test_flat_directory_ignores_non_pdf(tmp_path: Path) -> None:
    """平铺目录中的非 PDF 文件被忽略。"""
    folder = tmp_path / "flat"
    _write_pdf(folder / "paper.pdf", "%PDF main")
    (folder / "notes.txt").write_text("x", encoding="utf-8")
    papers = discover_papers([folder])
    assert len(papers) == 1
    assert len(papers[0].documents) == 1


def test_flat_directory_with_batch_raises(tmp_path: Path) -> None:
    """平铺目录配合 batch=True 抛出 DiscoverError 并提示 --batch。"""
    folder = tmp_path / "flat"
    _write_pdf(folder / "paper.pdf")
    with pytest.raises(DiscoverError, match="--batch"):
        discover_papers([folder], batch=True)


def test_batch_directory_auto_and_forced(tmp_path: Path) -> None:
    """二级目录自动与 batch=True 结果一致，子目录名不区分大小写排序。"""
    root = tmp_path / "batch"
    _write_pdf(root / "Beta" / "paper.pdf", "%PDF beta")
    _write_pdf(root / "alpha" / "paper.pdf", "%PDF alpha")
    _write_pdf(root / "alpha" / "supplement.pdf", "%PDF alpha si")
    auto = discover_papers([root])
    forced = discover_papers([root], batch=True)
    assert auto == forced
    assert [p.source_name for p in auto] == ["alpha", "Beta"]
    assert auto[0].paper_id == f"alpha_{_sha('%PDF alpha')[:8]}"
    assert [d.role for d in auto[0].documents] == ["main", "si"]
    assert auto[1].paper_id == f"Beta_{_sha('%PDF beta')[:8]}"
    assert len(auto[1].documents) == 1


def test_batch_skips_subdir_without_pdf(tmp_path: Path) -> None:
    """子目录内没有直接 PDF 时跳过，不算论文。"""
    root = tmp_path / "batch"
    _write_pdf(root / "good" / "paper.pdf", "%PDF good")
    empty = root / "empty"
    empty.mkdir(parents=True)
    (empty / "readme.txt").write_text("x", encoding="utf-8")
    papers = discover_papers([root])
    assert [p.source_name for p in papers] == ["good"]


def test_batch_dedup_within_subdir(tmp_path: Path) -> None:
    """批处理模式下子目录内按 sha256 去重。"""
    root = tmp_path / "batch"
    _write_pdf(root / "one" / "main.pdf", "%PDF dup")
    _write_pdf(root / "one" / "z_copy.pdf", "%PDF dup")
    docs = discover_papers([root])[0].documents
    assert [d.path.name for d in docs] == ["main.pdf"]


def test_batch_deep_nesting_raises(tmp_path: Path) -> None:
    """子目录没有直接 PDF 但更深处有 PDF 时抛出层级过深错误。"""
    root = tmp_path / "batch"
    _write_pdf(root / "deep" / "nested" / "paper.pdf")
    with pytest.raises(DiscoverError, match="层级过深"):
        discover_papers([root])


def test_batch_no_pdf_in_any_subdir_raises(tmp_path: Path) -> None:
    """所有子目录都没有 PDF 时抛出 DiscoverError。"""
    root = tmp_path / "batch"
    sub = root / "empty"
    sub.mkdir(parents=True)
    (sub / "notes.txt").write_text("x", encoding="utf-8")
    with pytest.raises(DiscoverError):
        discover_papers([root])


def test_empty_directory_raises(tmp_path: Path) -> None:
    """空目录抛出 DiscoverError。"""
    folder = tmp_path / "empty"
    folder.mkdir()
    with pytest.raises(DiscoverError):
        discover_papers([folder])


def test_directory_without_pdf_raises(tmp_path: Path) -> None:
    """仅含非 PDF 文件的目录抛出 DiscoverError。"""
    folder = tmp_path / "nopdf"
    folder.mkdir()
    (folder / "a.txt").write_text("x", encoding="utf-8")
    with pytest.raises(DiscoverError):
        discover_papers([folder])


def test_directory_pdf_and_subdir_raises(tmp_path: Path) -> None:
    """混合结构报错并给出两种合法结构指引文案。"""
    root = tmp_path / "mixed"
    _write_pdf(root / "paper.pdf")
    _write_pdf(root / "sub" / "paper.pdf")
    with pytest.raises(DiscoverError) as excinfo:
        discover_papers([root])
    message = str(excinfo.value)
    assert "目录中同时存在 PDF 与子文件夹，无法判定结构。" in message
    assert "① 正文与 SI 平铺放在同一目录（视为一篇论文）" in message
    assert (
        "② 根目录下每篇论文一个子文件夹（批量审查，"
        "子文件夹内平铺正文与 SI）" in message
    )
    assert str(root.resolve()) in message


def test_multiple_directories_raise(tmp_path: Path) -> None:
    """一次传入多个目录抛出 DiscoverError。"""
    first = tmp_path / "a"
    second = tmp_path / "b"
    _write_pdf(first / "paper.pdf")
    _write_pdf(second / "paper.pdf")
    with pytest.raises(DiscoverError):
        discover_papers([first, second])


def test_directory_and_file_mixed_raise(tmp_path: Path) -> None:
    """目录与文件混传抛出 DiscoverError。"""
    folder = tmp_path / "dir"
    _write_pdf(folder / "paper.pdf")
    other = _write_pdf(tmp_path / "other.pdf")
    with pytest.raises(DiscoverError):
        discover_papers([folder, other])


def test_paper_id_digest_is_eight_hex_chars(tmp_path: Path) -> None:
    """paper_id 以 _ 加正文 sha256 前 8 位十六进制结尾。"""
    folder = tmp_path / "Paper"
    content = "%PDF-1.4\nid"
    _write_pdf(folder / "main.pdf", content)
    paper = discover_papers([folder])[0]
    prefix, _, suffix = paper.paper_id.rpartition("_")
    assert prefix == "Paper"
    assert suffix == _sha(content)[:8]
    assert len(suffix) == 8
    int(suffix, 16)


def test_sanitize_name_whitespace_and_forbidden_chars() -> None:
    """空白与非法字符逐一替换为下划线。"""
    assert _sanitize_name("My Paper") == "My_Paper"
    raw = 'a<b>c:d"e/f\\g|h?i*j'
    assert _sanitize_name(raw) == "a_b_c_d_e_f_g_h_i_j"


def test_sanitize_name_control_chars_and_trailing_dots() -> None:
    """控制字符替换为下划线，结尾的点被去掉，Unicode 保留。"""
    assert _sanitize_name("a\x00b\x1fc\x7f") == "a_b_c_"
    assert _sanitize_name("name...") == "name"
    assert _sanitize_name("论文 一") == "论文_一"


def test_sanitize_name_empty_falls_back_to_paper() -> None:
    """安全化后为空时回退为 paper。"""
    assert _sanitize_name("") == "paper"
    assert _sanitize_name("...") == "paper"


@pytest.mark.parametrize(
    "stem",
    [
        "paper_si",
        "SI",
        "esi_data",
        "supporting",
        "supplementary-material",
        "supplement",
        "appendix_A",
        "Supporting Information",
        "supporting_info",
        "supplementary-information",
        "补充材料",
        "论文附录A",
        "支持信息",
    ],
)
def test_si_stem_patterns(stem: str) -> None:
    """SI 命名模式覆盖英文整词、短语与中文关键字。"""
    assert _is_si_stem(stem)


@pytest.mark.parametrize(
    "stem",
    [
        "paper",
        "analysis",
        "design",
        "thesis",
        "physics",
        "supplemental",
    ],
)
def test_non_si_stem_patterns(stem: str) -> None:
    """普通文件名不误判为 SI。"""
    assert not _is_si_stem(stem)


def _write_bytes(path: Path, content: bytes) -> Path:
    """在指定路径写入字节内容，父目录不存在时自动创建。

    Args:
        path: 目标文件路径。
        content: 文件字节内容。

    Returns:
        写入后的文件路径。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def test_flat_directory_collects_data_documents(tmp_path: Path) -> None:
    """平铺目录收集 xlsx/csv/txt 为 data_documents，主 documents 仅 PDF。"""
    folder = tmp_path / "flat"
    pdf = _write_pdf(folder / "paper.pdf", "%PDF main")
    xlsx_data = b"fake-xlsx-bytes"
    xlsx = _write_bytes(folder / "seed42.xlsx", xlsx_data)
    csv_data = b"value\n0.1\n"
    csv = _write_bytes(folder / "seed42.CSV", csv_data)
    txt_data = b"0.1 0.2\n"
    txt = _write_bytes(folder / "notes.TXT", txt_data)
    paper = discover_papers([folder])[0]
    assert [d.path for d in paper.documents] == [pdf.resolve()]
    assert [d.role for d in paper.documents] == ["main"]
    assert [d.path for d in paper.data_documents] == [
        txt.resolve(),
        csv.resolve(),
        xlsx.resolve(),
    ]
    assert [d.role for d in paper.data_documents] == ["si", "si", "si"]
    assert [d.sha256 for d in paper.data_documents] == [
        _sha("0.1 0.2\n"),
        _sha("value\n0.1\n"),
        hashlib.sha256(xlsx_data).hexdigest(),
    ]


def test_flat_directory_without_data_documents_empty(tmp_path: Path) -> None:
    """无数据文件的平铺目录 data_documents 为空元组（向后兼容）。"""
    folder = tmp_path / "flat"
    _write_pdf(folder / "paper.pdf", "%PDF main")
    paper = discover_papers([folder])[0]
    assert paper.data_documents == ()


def test_flat_directory_data_documents_dedup_by_sha(tmp_path: Path) -> None:
    """同类数据内容 sha256 重复时仅保留排序在先的一份。"""
    folder = tmp_path / "flat"
    _write_pdf(folder / "paper.pdf", "%PDF main")
    _write_bytes(folder / "a.csv", b"same-data")
    _write_bytes(folder / "b.csv", b"same-data")
    paper = discover_papers([folder])[0]
    assert [d.path.name for d in paper.data_documents] == ["a.csv"]


def test_flat_directory_data_file_does_not_become_pdf_document(
    tmp_path: Path,
) -> None:
    """数据文件不进入 documents，也不影响正文判定与 paper_id。"""
    folder = tmp_path / "flat"
    content = "%PDF main"
    pdf = _write_pdf(folder / "paper.pdf", content)
    _write_bytes(folder / "supplement_1.csv", b"data")
    paper = discover_papers([folder])[0]
    assert paper.paper_id == f"flat_{_sha(content)[:8]}"
    assert [(d.path, d.role) for d in paper.documents] == [
        (pdf.resolve(), "main"),
    ]


def test_directory_without_pdf_but_with_data_raises(tmp_path: Path) -> None:
    """仅含数据文件而无 PDF 的目录仍抛出 DiscoverError。"""
    folder = tmp_path / "onlydata"
    folder.mkdir()
    _write_bytes(folder / "data.xlsx", b"xlsx")
    _write_bytes(folder / "data.csv", b"csv")
    with pytest.raises(DiscoverError):
        discover_papers([folder])


def test_batch_directory_collects_data_documents_per_subdir(
    tmp_path: Path,
) -> None:
    """批处理模式按子目录分别收集数据文件，忽略根目录数据文件。"""
    root = tmp_path / "batch"
    _write_pdf(root / "alpha" / "paper.pdf", "%PDF alpha")
    alpha_csv = _write_bytes(root / "alpha" / "values.csv", b"v\n1\n")
    _write_pdf(root / "Beta" / "paper.pdf", "%PDF beta")
    beta_xlsx = _write_bytes(root / "Beta" / "table.xlsx", b"xlsx")
    beta_txt = _write_bytes(root / "Beta" / "info.txt", b"text")
    _write_bytes(root / "root_data.csv", b"root")
    auto = discover_papers([root])
    forced = discover_papers([root], batch=True)
    assert auto == forced
    by_name = {paper.source_name: paper for paper in auto}
    assert [d.path for d in by_name["alpha"].data_documents] == [
        alpha_csv.resolve(),
    ]
    assert [d.path for d in by_name["Beta"].data_documents] == [
        beta_txt.resolve(),
        beta_xlsx.resolve(),
    ]
    assert [d.path.name for d in by_name["alpha"].documents] == [
        "paper.pdf",
    ]
    assert all(d.role == "si" for paper in auto for d in paper.data_documents)


def test_batch_directory_without_data_documents_empty(
    tmp_path: Path,
) -> None:
    """批处理模式无数据文件时 data_documents 为空元组。"""
    root = tmp_path / "batch"
    _write_pdf(root / "one" / "paper.pdf", "%PDF one")
    paper = discover_papers([root])[0]
    assert paper.data_documents == ()


def test_explicit_pdf_does_not_scan_sibling_data_files(
    tmp_path: Path,
) -> None:
    """显式传入单个 PDF 时不扫描同目录数据文件（保持原语义）。"""
    pdf = _write_pdf(tmp_path / "paper.pdf", "%PDF main")
    _write_bytes(tmp_path / "values.csv", b"v\n1\n")
    paper = discover_papers([pdf])[0]
    assert paper.data_documents == ()
    assert [d.path for d in paper.documents] == [pdf.resolve()]
