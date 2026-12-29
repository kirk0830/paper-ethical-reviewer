# TASK-003: 本地文本层抽取（pypdfium2）、质量检测与 sha256 缓存

- 状态：Accepted
- 依赖：TASK-001（包骨架与 pixi 环境）
- 设计依据：`docs/design.md` §4.1、§4.4、§9；ADR-0003；`RULES.md` §5、§7
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

实现 `extract/base.py`（公共数据模型与异常）、`extract/local.py`（pypdfium2 文本层抽取、双栏重排、逐页质量检测、页码锚点）、`extract/cache.py`（sha256 幂等缓存），并覆盖单元测试（使用纯字节构造的自造 PDF，禁止引入 reportlab/fpdf 等额外依赖）。

## 接口契约

### `extract/base.py`

```python
class ExtractionError(RuntimeError): ...

@dataclass(frozen=True)
class ExtractionResult:
    markdown: str
    pages: int
    backend: str                 # "pypdfium2" | "mineru-api" | "paddleocr-api"
    backend_version: str         # 对应 extractor 的 version 字符串
    quality_ok: bool = True      # 本地文本层质量结论；云端结果为 True
    warnings: tuple[str, ...] = ()

class Extractor(Protocol):
    name: str
    version: str
    def extract(self, pdf_path: Path) -> ExtractionResult: ...
```

### `extract/local.py`

```python
LOCAL_BACKEND = "pypdfium2"
LOCAL_EXTRACTOR_VERSION = "1"      # 重排/质量逻辑变更时递增，用于缓存失效

class LocalTextExtractor:
    name = LOCAL_BACKEND
    version = LOCAL_EXTRACTOR_VERSION
    def extract(self, pdf_path: Path) -> ExtractionResult
```

行为：

1. 用 `pypdfium2` 打开 PDF；页数 = 文档页数；0 页或无法打开 → `ExtractionError`。
2. 逐页抽取文本并做读序重排：
   - 双栏页面：判定条件自拟但须写入 docstring（例如页面中部存在明显栏间空白、左右半区各有足量字符）；输出顺序为左栏全部在前、右栏在后；跨栏行（如标题）不得插入栏内造成错序；不得把左右两栏同一 y 的行拼成一行。
   - 单栏页面按自上而下、自左向右输出。
   - 不得输出乱序的字符级碎片；行内用空格合并词间空隙。
3. 每页输出页码锚点：`<!-- page: N -->`（N 从 1 开始），锚点后接该页文本。
4. 逐页质量检测（常量写入模块并写 docstring）：
   - 去空白后字符数 < 20 → 该页不合格；
   - `\ufffd` 占比 > 5% → 不合格；
   - 除空白外的控制字符占比 > 5% → 不合格。
   - `quality_ok = 所有页均合格`；不合格页的页码写入 `warnings`（如 `"low_text_pages: 2,3"`）。
5. `markdown` 始终产生（即使 `quality_ok=False`）；`pages` 为总页数；`backend=LOCAL_BACKEND`、`backend_version=LOCAL_EXTRACTOR_VERSION`。
6. 不支持 / 加密的 PDF → `ExtractionError`（消息含文件名）。
7. 只使用 `pypdfium2` 与标准库；不访问网络。

### `extract/cache.py`

```python
class ExtractCache:
    def __init__(self, root: Path) -> None          # root = 有效缓存根目录；实际路径 <root>/extract/<sha256>/<backend>-<version>/
    def get(self, pdf_sha256: str, backend: str, version: str) -> ExtractionResult | None
    def put(self, pdf_sha256: str, backend: str, version: str, result: ExtractionResult) -> Path
```

- 目录内容：`document.md`（`result.markdown`，UTF-8）与 `meta.json`（字段：`backend`、`backend_version`、`pages`、`quality_ok`、`warnings`、`created_at`（ISO 8601 UTC））。
- `put`：先写入同父目录下的临时目录，再原子改名到目标目录；已存在目标时覆盖（先写临时目录，再替换：若目标存在可先删除旧目录，但失败不得留下半截文件）；返回目标目录路径。
- `get`：目录或文件缺失、`meta.json` 损坏、字段缺失/类型错误 → 返回 `None`（视作未命中，不抛异常）；命中时由 `document.md` + `meta.json` 还原 `ExtractionResult`（`warnings` 还原为 tuple）。
- 校验 `pdf_sha256` / `backend` / `version` 为安全路径片段（不允许路径分隔符与 `..`），否则 `ValueError`。

## 自造 PDF 测试样本（`tests/fixtures/pdf_factory.py`）

- 纯 Python 构造最小 PDF 字节流（Catalog/Pages/Page/Contents/Helvetica 字体，文本操作用 `BT /F1 size Tf x y Td (text) Tj ET`），支持多页、多行、任意坐标、空内容页（模拟扫描件无文本层）。
- 至少提供：单页单栏、双栏页面（左右两栏不同文本、同一 y 多行）、多页文档、无文本页、含 `\ufffd`/乱码文本页（可用非法编码或替换字符）、损坏 PDF 字节。

## 测试（`tests/unit/`）

- `test_extract_local.py`：页数与页码锚点；单栏读序；双栏读序（左栏先于右栏、不跨栏拼接、跨栏标题不错位）；无文本页 `quality_ok=False` 且 warnings 含页码；乱码页不合格；损坏 PDF 抛 `ExtractionError`；中文/Unicode 文本保留；`backend`/`backend_version` 字段正确。
- `test_extract_cache.py`：未命中返回 None；put→get 往返一致（含 warnings）；覆盖写；损坏 meta 视作未命中；路径安全校验；临时目录不残留（检查 root 下无遗留 tmp 文件）。
- 允许为读序测试使用 `pypdfium2` 真实解析自造 PDF。

## 验收标准

1. `pixi run ruff check .` 与 `pixi run ruff format --check .` 退出码 0。
2. `pixi run pytest -q` 全部通过。
3. `git status --short` 仅含 `src/paper_ethical_reviewer/extract/`（`__init__.py`、`base.py`、`local.py`、`cache.py`）、`tests/fixtures/pdf_factory.py`、`tests/unit/test_extract_local.py`、`tests/unit/test_extract_cache.py`。

## 禁区

- 不实现云端 OCR、服务编排、CLI、LLM、报告代码；不改 `config.py` 等已有模块。
- 不新增第三方依赖（pypdfium2 已在 TASK-001 声明）。
- 不 `git commit` / `git push`；不向任何人提问（**子代理禁止提问**），歧义按本卡默认执行并写入报告；临时文件只放 `scratch/`。

## 交付报告格式（≤ 300 字）

完成事项、新增/修改文件、命令结果摘要（ruff / pytest 数量）、假设与待决、未完成项。

## 验收记录

- [2026-12-29] 验收：通过。`ruff check` ✓、`ruff format --check` ✓（22 files）、`pytest -q` 174 passed；审阅 `base.py` / `local.py` / `cache.py`：双栏判定与重排规则、质量阈值、页码锚点、缓存键与原子写入均符合契约。接受的假设：质量比例以非空白字符数为分母；`created_at` 为 `Z` 结尾 UTC ISO 8601。
