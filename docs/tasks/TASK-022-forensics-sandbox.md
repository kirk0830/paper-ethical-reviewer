# TASK-022: 取证重放受约束子进程沙箱（python -I -E + Job Object + 护栏 + sha256 缓存）

- 状态：Accepted
- 依赖：TASK-021（进程内重放核心 `forensics/replay.py` 等）
- 设计依据：`docs/adr/0011-seed-replay-forensics.md` §2（权威）；`docs/research/seed-replay-forensics.md` §5.3；缓存模式参考 `src/paper_ethical_reviewer/extract/cache.py`
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

把 TASK-021 的进程内重放核心包裹进**受约束子进程沙箱**：固定审计 worker（`python -I -E`）+ Windows Job Object 资源限额（墙钟超时/内存上限/父死子亡）+ `communicate(timeout=)` 双保险 + 循环护栏 + sha256 幂等缓存。LLM/上层只喂受 schema 约束的数据，不执行任意代码。提供 `run_replay_sandboxed(...)` 供 024 集成调用。

## 禁区

不改 `desktop/`、`docs/`（组长维护）、RULES/AGENTS；不接 pipeline/CLI/config（024）；不做数值提取（023）/VLM（025）；不改 TASK-021 算法语义（replay/scoring/seeds/schema 的核心逻辑保持，仅可加导出/版本常量）；不引入新第三方依赖（ctypes/subprocess/resource 为标准库）；不 git commit/push；禁止提问；临时脚本放 `scratch/`；不写真实密钥；Google Python Style；测试禁真实网络/付费 API/真实论文 PDF（tests/README）。

## 环境

pixi 管理，命令 `pixi run ruff check .` / `ruff format --check .` / `pytest -q`。平台 win-64 为主，Linux/macOS 备用路径需可导入不报错。

## 模块设计（`src/paper_ethical_reviewer/forensics/`）

### `_worker.py`（固定审计 worker，子进程入口）
- 仅 import 标准库 json/sys + numpy + 本包 forensics（replay/schema）；**不 import 网络库（httpx）/不写文件/不读凭据**。
- 从 stdin 读 JSON `{values: CandidateSequence, hypothesis: ReplayHypothesis, min_grade?}`，pydantic 解析校验 → 调 `replay_sequence` → 把 `list[ReplayMatch]` 以 JSON 写 stdout（`[m.model_dump() ...]`）。
- 异常时以非零退出码 + stderr 简短信息结束（不泄露敏感路径）；正常退出码 0。
- 可用 `python -I -E -m paper_ethical_reviewer.forensics._worker` 拉起（须验证该模块在 `-I -E` 下经 sys.executable 的 pixi 环境可导入）。

### `sandbox.py`
- `SandboxError(RuntimeError)`：超时/内存/worker 失败/输出非法。
- `run_replay_sandboxed(values, hyp, *, timeout_s=600, memory_limit_mb=512, cache=None, min_grade="B") -> list[ReplayMatch]`：
  1. 计算缓存键 sha256（values + hyp 规范化 JSON + 算法版本常量）；cache 命中直接返回。
  2. `subprocess.Popen([sys.executable, "-I", "-E", "-m", "paper_ethical_reviewer.forensics._worker"], stdin/stdout/stderr=PIPE, creationflags=CREATE_NO_WINDOW on Windows)`。
  3. **Windows Job Object**（ctypes）：`CreateJobObjectW` → `SetInformationJobObject(JobObjectExtendedLimitInformation)` 置 `LIMIT_ACTIVE_TIME`（墙钟，100ns 单位）+ `LIMIT_PROCESS_MEMORY`（字节）+ `LIMIT_KILL_ON_JOB_CLOSE` → `AssignProcessToJobObject`。父进程退出/关闭句柄即杀子（父死子亡）。
  4. `communicate(input=json_bytes, timeout=timeout_s)`；`TimeoutExpired` → kill 子进程 + 抛 SandboxError。
  5. 退出码非 0 / stdout 非合法 JSON / pydantic 校验失败 → SandboxError（附 stderr 摘要）。
  6. 成功 → 解析为 `list[ReplayMatch]`，cache.put，返回。
  - **Linux/macOS 备用**：`preexec_fn` 内 `resource.setrlimit(RLIMIT_AS/RLIMIT_CPU)`（仅 POSIX，Windows 不调用）。
- 护栏：timeout_s 与 memory_limit_mb 上限钳制；种子/点数上限沿用 schema（≤10⁶ seeds × ≤4k 点）；单文件预算默认 600s。
- 纯边界封装，不改算法；可被 024 直接调用。

### `cache.py`
- `ForensicsCache(root)`：键 sha256 → `<root>/forensics/<key>/matches.json`（+ meta.json 含算法版本/created_at）；原子写（临时目录 + os.replace，参考 ExtractCache）；缺失/损坏视未命中；路径片段安全校验。

## 测试（`tests/integration/test_forensics_sandbox.py`，`@pytest.mark.integration`）

真实拉起本包 worker 子进程（属我方确定性代码，非外部可执行文件，允许；无网络/付费 API）：
1. **铁证经沙箱检出**：合成 seed-42 legacy normal（factory）→ run_replay_sandboxed 返回 A 级 seed=42。
2. **负对照经沙箱不误报**：unrelated 数据 → []。
3. **超时 kill**：timeout_s 极小（如 0.001）→ 抛 SandboxError 且子进程被终止（无残留）。
4. **缓存命中**：同输入第二次调用不再拉起子进程（可 monkeypatch Popen 计数或检查缓存目录命中），结果一致。
5. **非法输入**：worker 收到非法 JSON/超护栏参数 → SandboxError（非崩溃）。
6. **Job Object 创建（Windows）**：探针验证 job 句柄创建/赋值成功（结构性，不强制触发 OOM）。
7. 缓存损坏视未命中、路径键安全校验单元测试（可放 unit）。
- 临时文件用 tmp_path；不 mock 被测模块自身；子进程测试须确保结束无残留进程。

## 验证（同步跑完，返回真实数字）

1. `pixi run ruff check .` ✓、`ruff format --check .` ✓。
2. `pixi run pytest -q` 全通过（报告新增用例数与总 passed）；`pixi run pytest -m integration -q` 沙箱用例通过。
3. 探针：确认 `python -I -E -m paper_ethical_reviewer.forensics._worker` 在 pixi 环境可导入并跑通一条合成样本。

## 验收标准（组长复核）

ruff/fmt ✓；pytest 全绿（含沙箱集成用例）；worker 仅 import numpy+forensics+标准库、无网络/文件写；Job Object 三限额（ACTIVE_TIME/PROCESS_MEMORY/KILL_ON_JOB_CLOSE）正确设置；超时 kill 无残留；缓存幂等；未改 021 算法语义；git status 仅 src/forensics + tests；组长独立重跑铁证经沙箱检出与超时 kill。

## 交付报告（≤400 字）

完成事项、文件清单、命令真实数字、假设与待决（如内存限额测试策略、worker 导入方式）、未做项（提取/集成/VLM 属后续卡）。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted）**。组长复跑：`ruff check .` ✓、`ruff format --check .` ✓（65 文件）、`pytest -q` **511 passed**（新增 24：沙箱集成 8 + 缓存 12 + helper 4）、`pytest -m integration -q` 35 passed（沙箱 8 通过）✓。git diff 确认 replay.py 仅加 `ALGORITHM_VERSION="seed-replay-v1"` 一行、__init__.py 仅导出该常量，**021 算法语义未改**。代码审阅：_worker.py 仅 import json/sys/numpy/forensics，无网络/文件写/凭据，错误摘要截断不含路径；sandbox.py Job Object 四限额（JOB_TIME/PROCESS_TIME/PROCESS_MEMORY/KILL_ON_JOB_CLOSE，100ns 单位）、借用 proc._handle 避免 OpenProcess 竞态、communicate(timeout=) 双保险、finally 必 job.close()+terminate 无残留、输入输出双向 pydantic 校验、超时/内存钳制（0.001–600s / 32–4096MB）、POSIX RLIMIT_AS/CPU 备用；cache.py sha256 键原子写、损坏/版本不符视未命中。**组长独立探针**（全沙箱路径）：seed-42 经真实子进程→A 级 n=30 富余 154.4 bits；负对照 8675309→0 匹配；timeout_s=0.001→SandboxError 正确杀子。**采信的假设**：ADR LIMIT_ACTIVE_TIME 映射 Win32 JOB_OBJECT_LIMIT_JOB_TIME（附 PROCESS_TIME）；内存 OOM 未强制触发（Job Object 结构性探针验证句柄/三标志/赋值/父死子亡）；worker -I -E 依赖 pixi editable .pth 已验证可导入。**未做项**（后续卡）：数值提取 024、pipeline/CLI/config 集成与披露检测 025、VLM 026、桌面 UI 027。提交：本次 feat commit。