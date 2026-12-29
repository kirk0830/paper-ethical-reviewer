# TASK-019: 前端——OCR 设置节、证书导入/卸载与锁定、API 配置教程三 tab

- 状态：Accepted
- 依赖：TASK-018（Rust 新 Settings/命令）、TASK-015
- 设计依据：`docs/adr/0009-certificate-ocr-config-tutorials.md` §2§4§5；ADR-0007 视觉基线；`docs/research/ocr-options.md`（教程事实）
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

前端设置页新增 OCR 节与证书导入/卸载/锁定，新增「没有证书文件？如何配置API？」教程模态（三横向 tab）；默认模型空（去 hardcode）；mock 同步。不改 Rust/Python。

## 禁区

不改 src-tauri、Python、docs（组长维护）、RULES/AGENTS、vite.config/tauri.conf/capabilities；不引入框架/CDN/外链字体；运行时零网络；不 git commit/push；禁止提问；scratch/ 临时；不写真实密钥；Google TS Style；tsc strict。

## 工具链

export PATH="/e/paper-ethical-reviewer/.toolchains/node/node-v22.24.0-win-x64:/e/paper-ethical-reviewer/.toolchains/cargo/bin:$PATH"

## 0. 后端契约（TASK-018，先读 settings.rs/lib.rs 确认）

Settings 增 `ocr:{mode,cloud_provider,fallback_provider,mineru:{token},paddleocr:{api_key,url,model}}`、`cert_installed:boolean`；默认 models=[]。命令增 `import_certificate(path)`、`uninstall_certificate()`（均返回 Settings）。

## 1. types.ts / mock.ts

- types：OcrConfig/MineruCred/PaddleCred、Settings+ocr+cert_installed；OCR_MODES=['auto','always','local']、PROVIDERS=['mineru','paddleocr']。
- mock：默认 models=[]、ocr 默认、cert_installed=false；实现 import_certificate（模拟：置 cert_installed=true 并填入 dummy 证书模型/凭据，返回新 Settings）、uninstall_certificate（cert_installed=false 保留值）；save_settings 校验 ocr。

## 2. 设置页 OCR 节 + 证书条

- 新增「OCR 文本化」节：模式 select(auto/always/local，helper 说明 auto=本地文本层优先不达标走云)、主供应商 select(mineru/paddleocr)、备用 select(不降级/mineru/paddleocr)、MinerU token 密码框+眼睛、PaddleOCR API key 密码框+眼睛、PaddleOCR url/model 折叠「高级」。
- 证书条（供应商节上方或设置 body 顶部）：「导入证书」按钮（openDialog 过滤 .cert → invoke import_certificate → 成功 toast+刷新+锁定）；cert_installed 时显示徽章「已导入证书」+「卸载证书」按钮（二次确认 confirm 模态或 window.confirm → invoke uninstall_certificate → 解锁+刷新+toast）。
- **锁定**：cert_installed=true 时 LLM base_url/api_key 与 OCR mineru.token/paddleocr.api_key/url/model 输入框 disabled 且 value 显示「已通过证书进行配置」（不显示真值）；模型表格与 OCR mode/主备 select 仍可编辑。解锁后恢复真值可编辑。
- 保存设置时锁定字段不提交覆盖（以当前 currentSettings 的证书值为准）。

## 3. 教程模态（三横向 tab）

- 设置页灰色下划线可点击链接「没有证书文件？如何配置API？」（button 样式 link，aria）→ 教程模态。
- 模态上方横向 tablist 三 tab：「以Deepseek为例配置LLM供应商」「PaddleOCR API配置教程」「MinerU API配置教程」；role=tablist/tab/tabpanel、方向键切换、独立焦点陷阱/Esc/遮罩关闭。
- 每 tab 内容：先一段介绍该配置用途，再简要步骤（有序列表）。事实依据 ocr-options.md：
  - LLM tab：审查推理用 OpenAI 兼容服务；以 DeepSeek 为例：平台控制台创建 API key→填 base_url（OpenAI 兼容地址）与 key→添加模型名；提示也可导入证书免配置。
  - PaddleOCR tab：百度 PaddlePaddle 生态出品；中文/扫描件识别顶级、官网 API 每日 20000 页免费；用途=PDF 文本化云 OCR；步骤：注册 PaddleOCR/AI Studio→创建 API key→填入；说明与 MinerU 可互为主备替代。
  - MinerU tab：上海人工智能实验室/OpenDataLab 出品；学术版面/公式/表格强、扫描件自动校正、mineru.net 每日 1000 页免费高优先；步骤：注册 mineru.net→API 管理创建 Token→填入；说明与 PaddleOCR 可互替。
  - 结尾提醒：证书文件含密钥，请勿外传。
- 文案简洁专业、中文；不夸大未核实数据（免费额度以调研口径表述）。

## 4. 默认态与状态灯

- 默认 models 空 → 主页模型卡禁用+提示、状态灯红「未配置供应商…」；设置页教程链接与导入证书引导可见。导入证书/手动添加后恢复正常。
- 其余功能保持（三级联动、表格、嵌套模态、状态栏、深色、报告渲染、日志、键盘）。

## 5. 样式

沿用 ADR-0007 令牌；新增 link 样式（灰+下划线）、证书徽章、锁定输入框态、教程 tab 横向布局、OCR 节；窄屏堆叠；reduced-motion。

## 验证（同步跑完）

1. `cd desktop && npm run build` ✓。2. `cargo test`（应仍全通过）+`cargo fmt --check`。3. `npm run dev`+curl 200（验证后关闭）。4. grep dist 无 mock 残留。

## 验收标准（组长复核）

build/cargo/fmt ✓；浏览器实测：OCR 节渲染、导入证书→锁定显示「已通过证书进行配置」+徽章、卸载→解锁保留值、教程三 tab 内容与切换、默认空态红灯、三级联动/报告不回归；git status 仅前端。

## 交付报告（≤400 字）

完成事项、文件清单、命令数字、假设与待决、未验证 GUI 项。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted）**。组长复跑：`npm run build` ✓（index.html 30.31 kB / CSS 26.46 kB / JS 140.95 kB）、`cargo test` 40 passed ✓、`cargo fmt --check` ✓、dist 无 mock 残留 ✓；git status 仅 5 前端文件。types.ts 增 OcrConfig/MineruCred/PaddleCred/cert_installed/OCR_MODES/PROVIDERS ✓。代码审阅：applyLockedField（disabled+is-locked+value=「已通过证书进行配置」，解锁恢复 type/真值）、applyCertState（badge/导入/卸载可见性+hint）、save 锁定字段以 currentSettings 证书值为准不覆盖、import（openDialog .cert→invoke→刷新+toast+焦点）、uninstall（window.confirm 明确文案→invoke→保留值解锁+toast）、教程模态三 tab+panels+方向键+独立焦点陷阱+Esc/遮罩+焦点归还、OCR 节渲染与高级折叠。浏览器结构实测：设置含「服务连接/已添加/OCR 文本化」三节、证书条（导入/卸载/教程链接）、教程模态三 tab 与 LLM/PaddleOCR/MinerU 内容齐全；默认空态模型下拉禁用+红灯「未配置供应商…」live 验证。**未验证项**：019 新增 UI 的点击级交互（浏览器面板当前隐藏，screenshot/ax.click 不可用）；核心运行/设置/联动流程已在 TASK-015 点击级验收；真实窗口由用户运行确认。提交：本次 feat commit。
