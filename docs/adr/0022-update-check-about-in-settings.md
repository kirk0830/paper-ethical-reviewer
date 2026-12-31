# ADR-0022: 更新检查（GitHub releases/latest）、关于并入设置、顶栏条件链接

- 状态：Accepted
- 日期：2026-12-31
- 关联：`docs/design.md` §10；ADR-0014（关于页）、ADR-0018（设置选项卡与顶栏顺序）
- 取代范围：ADR-0018 §3 的顶栏按钮顺序、ADR-0014 的独立关于模态形态；两条 ADR 其余条款仍有效。

## 背景

首位用户已装机 0.1.2，需要应用内感知新版本。用户裁定（2026-12-31）：拉取 GitHub 仓库最新 tag 判断有无更新；顶栏「夜晚模式」左侧增加**链接形式（非按钮）**的「有新版本可用」，灰色下划线，仅有更新时出现；点击定位到设置的「关于」选项卡——独立「关于」按钮与模态并入设置成为第五个选项卡；关于内容下加全宽分割线，线下「获取最新版本」section：第一行左对齐「最新版本：x.x.x」、右对齐「检查更新」按钮，第二行起为 release note。

四项关键选择经用户确认：① 数据源用 releases/latest API；② 启动静默检查 + 手动按钮；③ 加「前往下载页」链接（壳新增打开系统浏览器能力）；④ 0.1.3 验收后立即 push+tag+Release。

## 决策

### 1. 数据源与传输

前端 `fetch` `GET https://api.github.com/repos/kirk0830/paper-ethical-reviewer/releases/latest`（匿名；CSP 为 null，GitHub API CORS 允许任意来源，无需 Rust 新增 HTTP 依赖）。超时 10 s（AbortController）。取 `tag_name`（剥 `v` 前缀）、`body`（release note Markdown）、`html_url`（下载页）。匿名限额 60 次/小时/IP，启动一次 + 手动复查足够。

### 2. 版本比较与本机版本来源

数字三段 semver 比较（major.minor.patch 逐段数值），remote > local 判为有更新。本机版本经新 Rust 命令 `get_app_version`（tauri `package_info`）动态获取，**消除 about-version 硬编码**。tag 解析失败按检查失败处理，不显示链接。

### 3. 触发与缓存

应用启动后静默检查一次：失败不提示、不阻塞任何功能；关于选项卡「检查更新」按钮手动复查，显示检查中/成功/失败态。结果仅存会话内存，**不写入 settings.dat**（不扩展设置数据模型）。

### 4. 顶栏与关于并入设置

顶栏变为：[有新版本可用（链接，条件显示）] [夜晚模式] [使用向导] [设置]；「关于」按钮与独立模态整体移除。链接为 `<a>` 形态、灰色下划线、无更新时 hidden；点击打开设置模态并定位关于选项卡。

设置左侧纵向导航第五个选项卡「关于」（末位）：原关于内容（标识/名称/版本/简介、GitHub 仓库、问题反馈、许可证、开发者）+ 全宽 `hr.settings-divider` + 「获取最新版本」section：

- 第一行：左「最新版本：x.x.x」（未知/失败时显示状态文案），右「检查更新」按钮；
- 第二行起：release note，复用 marked + DOMPurify 渲染器（`renderReport`，不做风险徽章装饰）；
- 「前往下载页」链接：经新 Rust 命令 `open_url` 打开系统浏览器至该版本 Release 页。

状态集：未检查 / 检查中 / 已是最新版本 / 有新版本 / 检查失败（可重试）。

### 5. open_url 安全边界

仅允许 `https://github.com/kirk0830/paper-ethical-reviewer/` 前缀（覆盖 Release 页与 changelog 链接）；其余一律拒绝。release note 内锚点点击一律拦截转 `open_url`，禁止应用窗口内导航。

### 6. dev 预览与文案

mock 桥提供 `get_app_version`/`open_url` 确定性模拟；更新检查三态（有更新/已最新/失败）在 dev 预览可无真实网络确定性演示。用户可见文案遵守 content_specification：无内部排障事实、端点细节、内部路径；失败文案仅给可操作指引。

## 备选方案

| 方案 | 未采用的原因 |
|---|---|
| tags API | 只拿 tag，release note 需第二跳请求 |
| Rust reqwest 检查 | 新增依赖与编译面；前端 fetch 已满足且可 mock |
| 仅手动检查 | 用户选定启动静默检查，链接才能无操作出现 |
| 不加下载入口 | 用户选定加「前往下载页」，符合 section 语义 |

## 后果

- 使用向导 12 张截图的顶栏为旧四按钮布局（含关于）；本 ADR 后顶栏为三按钮 + 条件链接，截图与实 UI 存在一处按钮差异。是否重截由用户另行裁定，不含在本次迭代。
- 关于模态 DOM/逻辑整体移除；设置面板既有滚动容器承载 release note，不新增固定高度机构；验收含布局稳定走查（TASK-029 教训）。
- 更新检查依赖 GitHub API 可达性；失败静默降级，不影响审查主功能。
- 正向真实验证需「旧版本壳 + 新 Release」组合：0.1.3 发布后构建**仅本地测试用**的 0.1.2 版本号标记包（临时改 tauri.conf.json 版本、构建后字节级还原），装机验证链接出现与关于选项卡内容，再恢复 0.1.3 正式安装。测试包不入库、不分发。