# TASK-002: 输入发现与分组（discover.py）

- 状态：Accepted
- 依赖：TASK-001（包骨架与 pixi 环境）
- 设计依据：`docs/design.md` §3；`RULES.md` §5、§7
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

实现 `discover.py`：把命令行输入路径解析为论文清单（`PaperSpec` / `DocumentSpec`），严格遵守 `docs/design.md` §3 的分组规则、PDF 角色判定、sha256 与 paper-id 规则，并覆盖单元测试。

## 接口契约（`src/paper_ethical_reviewer/discover.py`）

```python
class DiscoverError(ValueError): ...

@dataclass(frozen=True)
class DocumentSpec:
    path: Path      # 绝对路径（resolve 后）
    role: str       # "main" | "si"
    sha256: str     # 文件内容 hex 摘要

@dataclass(frozen=True)
class PaperSpec:
    paper_id: str                  # 文件名安全化后的 name + "_" + 正文 sha256 前 8 位
    source_name: str               # 来源名：文件夹输入为文件夹名，文件输入为正文 PDF 的文件名 stem
    documents: tuple[DocumentSpec, ...]   # 正文在前，SI 按文件名排序（不区分大小写）

def discover_papers(paths: Sequence[Path], batch: bool = False) -> list[PaperSpec]
```

## 行为规则

1. 无输入路径 → `DiscoverError`。路径不存在 → `DiscoverError`（指明哪个路径）。
2. PDF 认定：普通文件且后缀为 `.pdf`（大小写不敏感）；只扫描目录的**直接**子项，不递归。
3. 输入为**单个文件**：必须是 PDF；输出一篇，该文件 `role="main"`。
4. 输入为**多个文件**（全部必须是 PDF，否则 `DiscoverError`）：视为同一篇的正文 + SI。
   - main = 按输入顺序第一个不匹配 SI 文件名的文件；若全部匹配 SI，则取第一个文件为 main。
   - 其余全部 `role="si"`，保持输入顺序；同一文件内 sha256 重复的文档只保留先出现的一份。
   - `source_name = main 文件的 stem`。
5. 输入为**单个目录**（多个目录或目录与文件混传 → `DiscoverError`）：
   - a) 目录直接含 PDF 且不含任何直接子目录 → 一篇论文，全部直接 PDF 参与分组。若 `batch=True` → `DiscoverError`（提示 `--batch` 只用于二级文件夹模式）。
   - b) 目录直接含 PDF 且同时含子目录 → `DiscoverError`（混合结构）。
   - c) 目录不含直接 PDF、只含子目录 → 批处理模式（`batch` 为 True 或 False 均进入；`batch=True` 表示显式强制）。
     - 每个直接子目录各成一篇：只取该子目录的直接 PDF；子目录内没有直接 PDF 则跳过（不算论文）；若某子目录没有直接 PDF 但其更深处存在 PDF → `DiscoverError`（层级过深）。
     - 子目录按名称排序（不区分大小写）；若没有任何子目录含 PDF → `DiscoverError`。
   - d) 目录为空 / 不含任何 PDF → `DiscoverError`。
6. 单篇内部的 PDF 角色判定（目录输入下的 a/c 两种）：
   - 文件名（不含路径）匹配 SI 模式 → `role="si"`；否则按文件名排序（不区分大小写）后，第一个非 SI 文件为 `role="main"`，其余（含后续非 SI）为 `role="si"`。
   - 若全部文件匹配 SI 模式 → 文件名排序第一个改为 `main`。
   - **SI 文件名模式**（对文件名 stem 做大小写不敏感匹配）：
     - 英文整词（以非字母数字或字符串边界分隔）：`si`、`esi`、`supporting`、`supplementary`、`supplement`、`appendix`，以及短语 `supporting information`、`supplementary information`、`supporting info`（空白/`_`/`-` 连接均可）；
     - 中文子串：`补充`、`附录`、`支持信息`。
     - 注意 `analysis.pdf`、`design.pdf` 内的 `si` 不得误判为 SI。
   - 单篇内 sha256 重复的 PDF 只保留先出现的一份（先按 role/文件名顺序）。
7. `sha256`：文件内容 SHA-256 小写 hex。
8. `paper_id`：`source_name` 做文件名安全化——空白及 `<>:"/\|?*` 与控制字符替换为 `_`，去掉首尾空格与结尾的点；为空时用 `paper`；再拼 `_` + 正文文档 sha256 前 8 位。source_name 保留中文与 Unicode 字母数字。
9. 所有 `path` 统一 `resolve()` 为绝对路径。
10. 不做 OCR、不读 PDF 页数、不访问网络。

## 测试（`tests/unit/test_discover.py`）

用 `tmp_path` 创建自造 PDF 文件（内容任意不同字节即可，例如 `%PDF-1.4\n<name>`），覆盖：

- 单文件；多文件（含 SI 角色、全 SI 回退、重复 sha 去重、部分重复）；
- 平铺目录（一篇，SI 角色判定、`analysis.pdf`/`design.pdf` 不误判、中文 `补充材料.pdf` 判为 SI、全 SI 回退、文件名排序）；
- 二级目录批处理（自动进入与 `batch=True` 一致；无 PDF 的子目录被跳过；子目录名排序；子目录内重复 sha）；
- 错误路径：路径不存在、空目录、无 PDF、混合结构、`batch=True` + 平铺目录、层级过深、多目录、目录与文件混传；
- `paper_id` 的安全化与 8 位哈希；`path` 为绝对路径。

## 验收标准

1. `pixi run ruff check .` 与 `pixi run ruff format --check .` 退出码 0。
2. `pixi run pytest -q` 全部通过（含 TASK-001 已有测试）。
3. 每个行为规则 3–10 均有对应测试；测试不触碰真实网络。
4. `git status --short` 只有 `src/paper_ethical_reviewer/discover.py`、`tests/unit/test_discover.py`（及必要的最小 `__init__` 导出）。

## 禁区

- 不改 `cli.py`、`config.py`、`credentials.py`、`events.py`（除确实需要的 import 修正外不碰）；不改 `pyproject.toml` / `pixi.toml`（如确需新增依赖，先确认无标准库替代，并在报告中说明）。
- 不写 OCR / LLM / 报告代码；不修改文档。
- 不 `git commit` / `git push`；不向任何人提问（**子代理禁止提问**），歧义按本卡默认执行并写入报告；临时文件只放 `scratch/`。

## 交付报告格式（≤ 300 字）

完成事项、新增/修改文件、命令结果摘要（ruff / pytest 数量）、假设与待决、未完成项。

## 验收记录

- [2026-12-29] 验收：通过。`ruff check` ✓、`ruff format --check` ✓（15 files）、`pytest -q` 124 passed；逐行审阅 `discover.py` 对照分组/角色/去重/paper-id 规则一致。接受的假设：多文件输入按参数顺序且忽略 `--batch`；批处理子目录仅取直接 PDF；英文 SI 词以 ASCII 字母数字为边界。
