# TASK-062: 更新检查 + 关于并入设置选项卡 + 顶栏条件链接（ADR-0022）

- 状态：Accepted
- 依赖：ADR-0022（Accepted）；TASK-052（设置选项卡）、TASK-032（关于模态，本卡移除其形态）
- 派发对象：`computational-chemistry-researcher-bqiao`

## 背景

0.1.3 迭代第一卡：实现应用内更新检查。数据源、触发时机、下载入口、发布节奏四项已经用户裁定（见 ADR-0022）。本卡只做功能实现与 dev 走查，**不改版本号、不构建安装包、不发布**（后续 TASK-063/064）。

必读：AGENTS.md → RULES.md → docs/adr/0022-update-check-about-in-settings.md → docs/adr/0018-settings-tabs-usage-guide-wording.md（设置选项卡现状）→ desktop/src/bridge.ts（mock 桥模式）→ desktop/src/markdown.ts（渲染器）→ desktop/src-tauri/src/lib.rs（命令注册与 spawn_open_folder 模式）。

## 范围

### 1. Rust（desktop/src-tauri/src/lib.rs）

- 新命令 `get_app_version`：返回 `AppHandle::package_info().version()` 字符串；注册进 `generate_handler!`。
- 新命令 `open_url(url: String)`：**仅允许** `https://github.com/kirk0830/paper-ethical-reviewer/` 前缀（区分大小写按 URL 常规小写 host 处理；拒绝 http、其他 host、空串、含空白/引号/反引号等 shell 元字符的输入）；Windows 下打开系统默认浏览器（参考 `spawn_open_folder` 的 CREATE_NO_WINDOW 模式，可用 `explorer.exe <url>` 或 `cmd /C start "" <url>`，先验证后 spawn）；非 Windows 返回 Err。注册进 `generate_handler!`。
- 单元测试：allowlist 接受（`.../releases/tag/v0.1.3`、`.../compare/v0.1.2...v0.1.3`）；拒绝（`https://evil.example/...`、`http://github.com/...`、`javascript:alert(1)`、空串、含空格/引号、前缀相似但不同 host 如 `https://github.com.evil.example/`）。基线 69 不得回归。

### 2. 前端

- **新模块 `desktop/src/update.ts`**：`fetch` releases/latest（URL 见 ADR-0022 §1），10 s AbortController 超时；解析 `tag_name`（剥 `v`）、`body`、`html_url`；数字三段 semver 比较；状态机 idle/checking/uptodate/update-available/error；结果会话内存缓存；fetcher 可注入以便 dev mock 确定性模拟三态。
- **index.html**：
  - 移除 topbar `#about-btn` 与整个 `#about-modal`；
  - topbar `#theme-toggle` 之前加 `<a id="update-link" href="#" hidden>有新版本可用</a>`（灰色下划线链接形态，非按钮）；
  - 设置导航加第五项 `#settings-tab-about`（末位，文案「关于」）+ 对应 panel：原关于内容迁入（版本 span 改由 `get_app_version` 动态填充，不再硬编码）；其后全宽 `hr.settings-divider`；「获取最新版本」section：第一行左 `#latest-version-line`（「最新版本：x.x.x」或状态文案）、右 `#check-update-btn`「检查更新」按钮；下方 `#release-notes` 容器；`#download-release-link`「前往下载页」（检查成功前 hidden）。
- **main.ts**：移除关于模态全部逻辑（aboutBtn/aboutModal/openAbout/closeAbout/相关 keydown 与图标注入，tsc 保证无残留引用）；settingsTabs/panels 数组加第五项；`openSettings` 支持可选目标选项卡参数（update-link 点击 → 打开设置并定位关于）；启动初始化后静默检查一次（失败不 toast、不阻塞）；「检查更新」手动复查显示检查中/成功/失败；失败文案「检查更新失败，请检查网络后重试」，按钮恢复可用；release note 用 `renderReport` 渲染（**不**调 decorateReport）；`#release-notes` 内锚点点击一律拦截转 `open_url`（拒绝时 toast 提示，不导航应用窗口）；「前往下载页」→ `open_url(html_url)`。
- **bridge.ts / mock.ts**：`mockInvoke` 支持 `get_app_version`（返回 dev 版本）、`open_url`（日志记录）；更新检查 dev 确定性模拟三态（机制自定，如 mock 模块暴露切换入口；要求走查无需真实网络即可演示三态）。
- **style.css**：`#update-link` 灰色下划线（深浅两主题均可读）；关于选项卡样式承接原 about 样式；release note 排版复用报告样式但无徽章；设置面板既有滚动容器承载长 note，**不新增固定高度机构**。

### 3. 门禁与走查

- `cargo test`（desktop/src-tauri）：基线 69 + 新增全过；`npm run build`（tsc --noEmit + vite）零错误；`pixi run ruff check .` / `pytest -q` 不回归（本卡无 Python 改动，复跑确认）。
- dev 走查（CDP 或内置浏览器，截图存 scratch/task062/）：①三态演示（有更新→顶栏链接出现；已最新/失败→链接 hidden）；②链接点击→设置打开且关于选项卡激活；③关于内容完整 + 分割线全宽；④手动检查按钮状态流转；⑤release note 渲染与锚点拦截（mock open_url 日志为证，窗口 URL 不变）；⑥设置面板滚动稳定（scrollTop 变化时导航与模态几何不动）；⑦topbar 无关于按钮、顺序 [链接?][夜晚模式][使用向导][设置]。
- 文案审计：新增用户可见字符串按 TASK-060 禁词表（scratch/TASK-060-audit-checklist.md）零命中。

## 验收标准

cargo 基线+新增全过；build 零错误；grep `about-btn`/`about-modal` 在 desktop/ 源码零残留；七项走查证据齐全；open_url 拒绝用例测试覆盖；三态 dev 确定性可演示；文案零禁词；settings.dat 数据模型未扩展；git status 仅本卡改动。

## 禁区

- 不 commit/push/tag；不改 CLI Python 业务逻辑；不改版本号（0.1.3 同步属 TASK-063）；不动其他四个设置选项卡的控件 ID 与门控；不真实调用付费 API；密钥不入文件/日志/截图；不提问（歧义按 ADR-0022 与最合理默认执行，写入交付报告）。

## 交付报告格式

scratch/TASK-062-delivery.md：改动清单（文件+要点）、cargo/build 门禁结果、七项走查证据与截图清单、三态模拟机制说明、文案审计、假设与待决。回复 ≤150 字。

## 验收记录

- [2026-12-31] 验收：通过。组长独立复跑：cargo test --lib 71 passed（基线 69+新增 2）、npm run build 零错误（dist 无 mock chunk）、ruff check/format 过、pytest 871 passed；grep about-btn/about-modal/openAbout/closeAbout 桌面源码零残留；关键代码核查：open_url 严格 allowlist+11 拒绝用例、get_app_version 动态版本、update.ts 10s 超时/semver 数值比较/会话缓存/fetcher 可注入、main.ts 链接→设置关于选项卡/启动静默检查/release note 锚点拦截转 open_url；截图 03 目检符合裁定布局（灰色下划线链接居夜晚模式左、无关于按钮、第五选项卡、全宽分割线、第一行左版本右按钮、note Markdown 渲染无徽章）；11 张截图与 walkthrough-out/copy-audit 证据齐全，新增文案零禁词。假设 1/2/3/4/6/10（error 态清空 note、uptodate 亦显示下载链接、状态行括注、严格大小写、相对锚点拒绝、.about-body 旧样式保留）合理采纳。提交：c322a14