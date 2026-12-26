# 豪源 · HaoYuan

**简体中文** · [繁體中文](docs/readme/README.zh-TW.md) · [English](docs/readme/README.en.md) · [日本語](docs/readme/README.ja.md) · [Deutsch](docs/readme/README.de.md) · [한국어](docs/readme/README.ko.md)  
[Français](docs/readme/README.fr.md) · [Español](docs/readme/README.es.md) · [Português (Brasil)](docs/readme/README.pt-BR.md) · [Italiano](docs/readme/README.it.md) · [Polski](docs/readme/README.pl.md) · [全部语言](docs/readme/README.md)

> 个人指挥 AI 实现多个 AI 员工异步并行工作的 AI 工作室。  
> 一个内核，一组可安装插件，一套可验证的长程任务闭环。

豪源以 **agent-harness** 为后端参考底座重写，保留并强化了 AI 助理的编程专长，同时用插件化架构重新组织了会话、工具、Agent、路由、技能、监督与编排。前端完全重写，目标是把「AI 协作」从聊天窗口升级为可指挥、可观察、可干预的工作台。

![Workbench](docs/screenshots/workbench-dark.png)

---

## 1. 核心特性

### 1.1 真正可用的编码闭环

| 能力 | 实现 |
|---|---|
| 仓库感知 | `project_scan`、`repo_map`、符号索引、`search_symbol` |
| 精准读取 | `read_file`、`read_range`、行号定位 |
| 最小编辑 | `apply_patch`（unified diff / SEARCH-REPLACE）、`edit_file`、`multi_edit` |
| 文件操作 | `write_file`、`glob`、`grep`、`list_dir`、`delete_path`、`move_path` |
| 命令验证 | `run_shell`（UTF-8、超时、结构化错误摘要）、`git` 封装；另有可直接操作的集成终端（见 1.8） |
| 验证门禁 | 代码写完后强制要求跑测试/lint/build，避免「只改不验」 |
| 测试修复环 | pytest 失败结构化解析 → 定位行 → 最小修复 → 失败指纹升级策略 |
| 子代理 | `task` 在独立上下文侦察，只回填结论，避免污染主上下文 |
| 上下文治理 | 工具结果老化、结构化摘要、轮内压缩、硬预算裁剪 |
| 上下文预装 | 需求感知 `repo_map` 排序 + 复杂题相关源码 `context_pack`（最多约 30KB），减少重复整读 |
| 长程任务 | 步数预算、自动续跑、检查点、幂等副作用登记（写操作不重复施加） |
| 人机协同 | 高风险写操作/命令弹出 diff 预览，批准或拒绝后才执行 |
| 任务契约 | 按意图分层 `T0–T3` 预算（步数 / 工具调用 / 联网次数 / 时长 / token / 成本），简单题轻量路由、复杂题才放开 |
| 工具文本治理 | 兼容模型输出的文本式工具调用解析，参数按需隐藏，调用统计与失败提示结构化 |

会话意图分层：寒暄、闲聊与通用问答直接回答，不扫描工作区、不触发工具或写入；只有编码、改文件、跑命令等明确任务才进入编码闭环。

### 1.2 多会话异步并行

- 一个会话 = 一个后台 `asyncio.Task`，切窗、关页、断线都不会停止任务。
- 全局并发闸 + FIFO 排队；等待人工审批时自动让出并发槽。
- 会话状态机：`idle → queued → running ⇄ waiting_input → done / error`。
- 工作台顶部会话标签栏：新建或打开会话自动生成标签，点击即可横向切换，`×` 仅关闭视图不删除会话，刷新后保留；右击标签可关闭当前 / 左侧 / 右侧 / 全部对话框。
- 新会话的首条消息会由模型按当前界面语言生成短标题；旧会话若仍是默认标题，则按首条消息自动显示摘要。
- 每个会话拥有独立地址 `/#/s/<session-id>`，可直接复制、刷新、分享或直接在地址栏切换。
- 刷新页面后从 SQLite 恢复消息、事件、计划、审批与产物。
- 前端实时事件主通道使用 SSE（断线重连、游标续传、无需 WebSocket 也能流式输出）；WebSocket 端点保留用于兼容；REST 支持事件回放。

### 1.3 AI 总管与多智能体编排

- **Supervisor**：跨会话健康巡检、卡死告警、自动中断、控制台对话与调度动作。
- **Orchestrator**：目标 → 任务 DAG → 每个员工独立 git worktree → 并行执行 → 合并验收。
- 员工会话共享契约文件与共享黑板，失败不阻塞同层其它任务。

### 1.4 技能库（Skills）

- Markdown + front-matter，声明 `name / title / description / kinds / triggers`。
- 按任务类型与关键词自动匹配；技能多了自动切 BM25 排序。
- 内置：核心方法论、仓库工程闭环、Debug 闭环、网页交付、方案写作。
- 支持在 UI 中新建、编辑、删除技能，保存即生效。

### 1.5 方案文档

- `make_plan`：生成独立 HTML 方案/计划书，含 KPI、章节、表格、风险、里程碑。
- 产物登记到数据目录的 `artifacts/`，工作台右侧可直接预览/下载。
- 对话与知识库中的 HTML 页面可在工作台内以标签页打开，支持最大化与还原，无需离开当前工作台。

### 1.6 插件化架构

豪源不是「一个巨大的单体」，而是：

```
Kernel（会话 / 事件 / 工具注册 / 策略 / 模型网关 / 审批）
        │
        ├── coding      编码 Agent + 工程工具 + 技能
        ├── plans       方案工具 + Planner Agent
        ├── supervisor  巡检 + 控制台路由
        ├── orchestrator 任务 DAG + worktree + 合并
        ├── web-delivery 官网/静态站生产线（gzip/br、CSP、immutable、Gallery、self-test）
        ├── community-kit 全栈社区模板（认证/RBAC/互动/通知/采纳/审核/搜索）
        ├── realtime-voice 实时语音模板（KWS/ASR、client_msg_id 去重、纯白主题）
        ├── embodied    具身 Agent Harness（默认关闭，可安装启用）
        └── evolution  自进化四层：evolution-asset（资产）/ evolution-architecture（架构）/ evolution-model（模型）/ evolution-policy（策略）
```

插件可以贡献：工具、Agent、HTTP 路由、技能目录、事件订阅、生命周期钩子、前端导航/命令元数据。单个插件加载失败不会拖垮内核。
平台级质量门禁与安全基线：链接完整性（前后端统一 URL 清洗/渲染）、密钥全链路脱敏、工作区写入隔离（根外写入硬失败）、`node web/scripts/ui-gate.mjs` 双视口回归门禁。

![Plugins](docs/screenshots/plugins.png)

### 1.7 11 种语言、浅色默认与可收起侧栏

- 默认 **浅色（白色）主题**，可在设置页或侧栏底部切换为深色。
- 默认 **简体中文**，可在 **简体中文 / 繁體中文 / English / 日本語 / Deutsch / 한국어 / Français / Español / Português (Brasil) / Italiano / Polski** 之间切换。
- 终端 TUI 同样支持 11 种语言，可用 `/language` 直接切换；新版采用钻石品牌标识。
- 语言入口放在三个显眼位置：工作台顶栏、侧栏底部（所有页面可用）、设置页「外观」。
- 选择持久化到 `localStorage`，刷新和重启后保持；同时更新 `document.lang` 与页面标题。
- 侧栏可收起为 76px 图标栏；收起后顶部保留明确的「展开侧栏」按钮，会话列表自动隐藏，恢复后完整还原。
- 右侧洞察面板默认收起，给对话区留出更多空间；点击右上角按钮打开，用户选择会持久化。
- 内置技能标题、描述，插件标题、描述，状态、按钮、提示、审批、计划、用量、编排等 UI 文案均已完成 11 种语言覆盖。

### 1.8 内置交互式终端（v0.1.20261202-2）

- 工作台内嵌真实 PTY 终端，``Ctrl + ` `` 或顶栏终端按钮开关，支持多标签、全彩、清屏、最大化与拖拽调整高度。
- 会话在服务端常驻：刷新页面、关闭浏览器或客户端断线后，shell 进程与滚动缓冲仍保留在服务端（服务端进程重启除外）；重连时按 `last_seq` 增量回放，不丢输出。
- 同一会话支持多客户端同时接入，任意一端输入，其他端实时同步；显式关闭、shell 退出或空闲超时才回收。
- 移动端提供独立入口 `/m/terminal`，手机上也能直接操作服务器终端。
- 会话可列出与关闭（`GET /api/terminal/sessions`、`DELETE /api/terminal/sessions/{id}`）；默认最多 40 个会话、空闲 72 小时、结束后保留 24 小时，可用 `HAOYUAN_TERMINAL_*` 环境变量调整。
- 平台支持：Linux / macOS 使用原生 PTY；Windows 使用 `pywinpty`（ConPTY，随后端依赖自动安装），同样支持交互式输入、彩色输出与窗口尺寸同步。Windows 默认启动 `cmd.exe`，可设置 `HAOYUAN_TERMINAL_SHELL` 改用 PowerShell 等其他 shell。
- 终端三栏界面（v0.1.20261224-1）：左侧会话历史、中间主对话、右侧计划 / 上下文栏；窗口过窄时自动隐藏侧栏并在标题栏显示进度。

### 1.9 内置代码编辑器（v0.1.20261202-3）

- 新增 PC 端 `/#/ide` 与移动端 `/#/m/ide`：左侧资源管理器 + 多标签代码编辑器 + 底部复用集成终端。
- 支持打开 / 编辑 / 保存、新建文件与文件夹、重命名 / 移动、删除；使用应用内对话框、路径校验、脏状态与未保存确认。
- 基于 CodeMirror 6，按需加载 JS / TS / Vue / HTML / CSS / JSON / Python / Markdown / YAML / XML / SQL / C / C++ / Java / Go / Rust 等语言，深浅色主题联动。
- 写入接口基于 `SafeWorkspace`，阻止路径逃逸；保存带 mtime 冲突检测、CRLF/LF 保持；非 UTF-8 或超大文件自动只读。
- 目录树保留软链名称、广度优先遍历且不递归软链；支持切换工作区并持久化；标签支持右击批量关闭（当前 / 左侧 / 右侧 / 其他 / 全部）。

### 1.10 自进化体系（四层，v0.1.20261226-1）

工作台新增「进化中心」`/#/evolution`，并配套四层后台插件（默认启用，可在插件页开关）：

| 层 | 插件 | 能力 |
|---|---|---|
| 资产层 | `evolution-asset` | 长期记忆（`memory` 工具）与自动学习技能（`learn_skill` 工具）；记忆检索 / 编辑 / 删除，技能归档 / 恢复 / 回滚，提案审批、整理 curator、导入导出 |
| 架构层 | `evolution-architecture` | 版本化运行手册（runtime playbook）与按任务类型的 profile，建议可应用 / 拒绝并支持回滚 |
| 策略层 | `evolution-policy` | 按任务类型学习工具成功 / 失败统计，输出安全的决策提示，可重置 |
| 模型层 | `evolution-model` | 采集真实经验样本并导出 JSONL，供后续本地小模型训练（演示链，训练管线待优化） |

配套能力：任务契约（`core/task_contract.py`，`T0–T3` 分层预算）、交付门禁（`core/delivery.py`，产物与部署访问探活校验）、工具文本治理（`core/tool_text.py`）。进化动作全部可观测、可回滚，不改变内核代码。

---

## 2. 快速开始

### 匿名使用统计（透明声明）

豪源内置一个**完全匿名**的使用统计心跳，用于统计在线设备数与版本分布：

- **上报内容**：本地随机生成的 `install_id`（UUID）、由机器标识派生的 `device_id` 哈希（用于同一台机器多个豪源实例去重）、客户端版本号、操作系统类型（如 `Windows 11`）、客户端类型（`web` / `terminal` / `desktop` / `vscode`，仅用于分端统计）。不含用户名、邮箱、文件内容、工作区路径、对话内容等任何个人数据。
- **上报频率**：启动后及运行期间每 1 分钟一次（一次轻量 POST 请求）；正常退出时补发一次下线上报，统计端立即将其从在线列表移除（异常断电则按在线窗口自动过期）。
- **插件中心地址**：默认 `https://hao-yuan.conductorer.com`（可用 `HAOYUAN_PLUGIN_CENTER_URL` 覆盖，自建部署请指向自己的插件中心）。新版会在用户于插件市场设置中心地址后自动记住该地址，避免心跳地址与插件目录地址不一致。
- **完全可关闭**：启动前设置环境变量 `HAOYUAN_TELEMETRY=0` 即永久关闭，所有功能不受影响。
- **去重规则**：同一台设备部署多个豪源时共享 `device_id`，后台按设备去重，只算一个在线用户/一台设备。
- **隐私保障**：服务端记录来源 IP（用于区分设备与排查来源）及 IP 单向哈希，数据保留 90 天。
- **完整声明**：见插件中心隐私接口 `GET {插件中心地址}/api/plugin-center/privacy`，或源码 `api/core/telemetry.py`（约 100 行，可自行审计）。

### 环境要求

- Python 3.10+
- Node.js 18+
- Windows / Linux / macOS

### npm 安装（推荐）

```bash
# 前提：Node.js 18+、Python 3.10+
npm install -g haoyuan

# 国内加速：
npm install -g haoyuan --registry=https://registry.npmmirror.com

# 终端对话（首次自动创建 venv、安装依赖）
haoyuan

# 启动服务并自动打开网页
haoyuan web
```

| 命令 | 作用 |
|---|---|
| `haoyuan` | 终端对话（交互式全屏 TUI：流式 Markdown、工具卡片、弹窗审批、模型/会话切换） |
| `haoyuan --model x/y` | 以指定模型启动对话（如 `--model deepseek/deepseek-flash`） |
| `haoyuan --plain` | 使用纯文本终端模式（也可设置 `HAOYUAN_PLAIN=1`；非 TTY 自动回退） |
| `haoyuan web` | 启动服务并自动打开网页 |
| `haoyuan web --no-open` | 启动服务但不打开浏览器 |
| `haoyuan --version` / `-V` | 查看版本号 |
| `haoyuan config` | 全局配置文件（模型 Key 等），`--open` 直接打开编辑 |
| `haoyuan login` / `haoyuan logout` | 账号保护开启时登录 / 清除本地令牌 |
| `haoyuan setup` | 仅预装依赖 |
| `haoyuan status` | 查看统一引擎状态 |
| `haoyuan stop` | 停止统一引擎 |
| `haoyuan doctor` | 诊断 Python / 依赖 / 前端 / 数据目录 |
| `haoyuan upgrade` | 检查并升级到 npm 最新版 |
| `haoyuan help` | 显示帮助 |

> 数据默认位于统一用户目录（见「数据与边界」），npm 升级不会替换它。升级前如需保险，请手动备份该数据目录（会话、工作区、数据库）。

终端交互（对齐 opencode / Hermes / Claude Code 体验）：默认进入全屏 TUI，支持真彩色（24-bit）与 256 色自动降级、渐变标题与提示框、流式 Markdown（标题/列表/引用/表格/代码块语法高亮与整宽代码底色）、可折叠思考过程（`Ctrl+O`）、带图标的彩色工具卡片、审批弹窗内 diff 变更预览与增删统计、方向键审批/提问弹窗（自定义回答与跳过）、右侧计划步骤栏（`plan.updated` 实时同步、进度条、当前步骤与完成/失败/跳过状态，`Ctrl+B` 显隐，窄屏自动隐藏并在标题栏显示进度）、`/` 命令补全、`Ctrl+P` 命令面板、`Ctrl+R` 历史消息搜索、可搜索模型选择器与会话切换、多行输入（`Ctrl+J` / `Shift+Enter`）、剪贴板粘贴（`Ctrl+V` / `Shift+Insert`，自动读取系统剪贴板或 OSC 52，网页终端同样支持 `Ctrl+V`）、上下文用量进度条与费用、完成耗时/工具次数统计、输入历史、`PgUp`/`PgDn` 与鼠标滚轮仅滚动对话区（底部输入框、右侧计划栏、顶部状态栏保持固定）、`Esc` 中断/清空输入、状态徽标、git 分支显示与终端缩放自适应。退出时自动恢复终端屏幕。

终端内命令：`/models` 或 `/model [x/y]` 选择/切换模型、`/new` 新建会话、`/sessions` 切换最近会话、`/web` 在浏览器打开当前会话、`/cancel` 取消当前任务、`/help` 查看快捷键、`/update` 检查更新、`/exit` 退出（直接输入 `exit` / `quit`、`Ctrl+C` 同样有效；`Ctrl+X N/M/L` 对应新建/模型/会话）。

网页默认地址 `http://127.0.0.1:8030`，端口被占用自动 +1。未配置模型 Key 时使用内置 `mock` 模型，会话、工具调用、审批与前端均可完整运行。

### 统一引擎（所有安装方式共用）

豪源的 npm CLI、源码脚本、桌面端和 VS Code 扩展都只调用同一个引擎入口，不再各自实现 venv、pip、npm、端口、健康检查和启停逻辑：

```bash
python api/haoyuan_engine.py serve --open   # 前台启动并打开网页
python api/haoyuan_engine.py status        # 查看状态
python api/haoyuan_engine.py stop          # 停止
python api/haoyuan_engine.py doctor        # 诊断 Python/依赖/前端/数据目录
python api/haoyuan_engine.py setup         # 仅准备依赖
python api/haoyuan_engine.py version
```

也可以使用跨平台 Node 入口：

```bash
node bin/haoyuan-engine.js serve --open
node bin/haoyuan-engine.js doctor
```

所有薄壳约定：

- 启动成功后引擎输出一行 `HAOYUAN_READY {json}`，并写入 `runtime.json`（端口、PID、数据目录等）。
- 桌面端/VS Code 通过 `--data-dir` 或 `HAOYUAN_INSTALL_MODE=desktop|vscode` 把数据、配置和用户插件放到用户可写目录。
- 打包场景可让引擎使用嵌入式 Python（`--bundled` 或 `HAOYUAN_EMBEDDED=1`），薄壳不需要安装 Node，也不需要重新实现启动逻辑。
- 引擎支持 `--detach` 后台启动、`--parent-pid` 父进程退出自动停止、`--port 0` 随机端口、`--no-web` 仅启动 API。

### Windows 一键启动

```bat
deploy/start.bat
```

脚本现在只调用统一引擎：准备 `api/env1` 与 Python 依赖 → 构建前端（缺少 `web/dist` 或前端源码比产物新时）→ 启动 API，并自动打开产品网页；若已有豪源在运行，直接复用已有实例与同一份统一数据库。npm 安装包已内置预构建前端，因此内网/离线环境也能在依赖装好后直接启动。若上次 `npm install` 因网络中断留下了不完整的 `web/node_modules`，引擎会在构建时识别并重试，无需手动删除目录。

**端口自动顺延**：后端默认 `8030`、前端默认 `8130`；启动时若端口被占用会自动 +1（8031、8032…）直到绑定成功。实际端口写入数据目录的 `runtime.json`，启动脚本会读取后直接打开正确地址。也可用环境变量 `HAOYUAN_PORT` / `HAOYUAN_WEB_PORT`（前端）、`HAOYUAN_API_PORT`（前端代理目标）显式指定基准端口。

**重复启动复用同一实例**：`deploy/start.sh` / `deploy/start.bat` 仍传 `--multi` 兼容参数，但所有安装方式共享同一个数据目录，已有健康实例时直接复用并打开其 URL，不再创建 `api/data-<端口>` 独立实例。重启：`bash deploy/start.sh --restart`（或先 `bash deploy/stop.sh` 再 `bash deploy/start.sh`）。引擎会校验锁持有者是否为真实豪源进程：进程退出或 PID 被系统复用给无关进程时，残留的 `engine.lock` 会被自动回收，无需手动删除。

停止：

```bat
deploy/stop.bat
```

### 一键更新并部署最新版本

更新已有部署时使用更新脚本，而不是直接重复双击 `deploy/start.bat`。更新脚本会拉取最新代码、重装后端依赖、强制重新构建前端，并停止旧服务后以最新代码重新启动：

```bat
deploy/update.bat
```

```bash
bash deploy/update.sh
```

可选参数：`--no-pull`（跳过 git 拉取，直接部署当前代码）、`--no-web`（只更新后端）、`--detach`（后台启动后退出）。Linux 服务器通常无需打开浏览器；更新完成后实际地址见 `api/data/runtime.json`。

### 客户端（内部构建）

本仓库只包含引擎（`api/`）、Web 前端（`web/`）与终端客户端（`bin/`）。Windows 桌面端与 VS Code 扩展由内部构建流程维护，不在本仓库中，npm 包也不会包含客户端源码。桌面端与扩展的构建、发布请以内部流程为准。

### Linux / macOS

```bash
bash deploy/start.sh
bash deploy/stop.sh
bash deploy/update.sh
```

内网或自定义镜像环境可显式指定下载源（不指定时自动使用 `~/.npmrc`、`pip.conf` 里已配置的源）：

```bash
export HAOYUAN_NPM_REGISTRY=http://your-intranet/npm/
export HAOYUAN_PIP_INDEX_URL=http://your-intranet/pypi/simple
bash deploy/start.sh
```

Windows 对应：

```bat
set HAOYUAN_NPM_REGISTRY=http://your-intranet/npm/
set HAOYUAN_PIP_INDEX_URL=http://your-intranet/pypi/simple
deploy/start.bat
```

前端或 Python 依赖残缺（例如上次安装被 `ECONNRESET` 中断）时，`deploy/start.sh` / `deploy/start.bat` / `haoyuan setup` 会自动检测、清理 `web/node_modules` 并重装，缺少后端包时自动补装；构建失败时也会回退到已有的 `web/dist`。若镜像源尚未同步锁文件中的某个版本（常见报错 `npm error code ETARGET / No matching version found for vite@x.y.z`），脚本会自动忽略 `package-lock.json` 重新解析镜像中可用的版本；也可通过 `HAOYUAN_NPM_REGISTRY` 切换到已同步的源（如 `https://registry.npmjs.org`）。

`web/package-lock.json` 不再写死外网镜像地址；`web/.npmrc` 的 `replace-registry-host=always` 会确保安装始终走当前 npm 配置的 registry，因此不会被锁文件劫持到不可达的外网。

### 手动启动

```bash
# 后端
cd api
python -m venv env1
env1\Scripts\activate           # Linux: source env1/bin/activate
pip install -r requirements.txt
python main.py                  # http://127.0.0.1:8030，被占用时自动 +1

# 前端开发模式（热更新，可选）
cd web
npm install
npm run dev                     # http://localhost:8130，被占用时自动 +1；/api 与 /ws 代理到后端实际端口
```

生产模式由后端直接托管 `web/dist`，只需要访问后端实际端口。端口可通过环境变量覆盖：`HAOYUAN_PORT`（后端，默认 8030）、`HAOYUAN_WEB_PORT`（前端，默认 8130）、`HAOYUAN_API_PORT`（前端代理目标，默认读取数据目录的 `runtime.json`）。

前端构建使用 `base: './'` 相对资源路径（发布壳层），`web/dist` 既可部署在根路径，也可放在子路径下使用；`web/index.html` 在页面加载失败时提供壳层回退与自动恢复，避免白屏。

### 配置模型

**全局配置文件（推荐）** —— 固定用户级路径，重装/升级不受影响：

```bash
haoyuan config          # 首次运行自动创建配置文件并显示路径
haoyuan config --open   # 直接在编辑器中打开
```

路径：`~/.config/haoyuan/config.json`（Windows 即 `C:\Users\<你>\.config\haoyuan\config.json`，可用环境变量 `HAOYUAN_CONFIG` 覆盖）：

首次启动（或 npm 安装时的 postinstall）会自动生成该文件，目录不存在也会自动创建。

```json
{
  "PROVIDER": "",
  "MODEL": "",
  "DEEPSEEK_API_KEY": "",
  "DEEPSEEK_BASE_URL": "https://api.deepseek.com",
  "DEEPSEEK_MODEL": "deepseek-flash",
  "ZHIPU_API_KEY": "",
  "ZHIPU_BASE_URL": "https://open.bigmodel.cn/api/coding/paas/v4",
  "ZHIPU_MODEL": "glm-5.3-flash",
  "MIMO_API_KEY": "",
  "MIMO_BASE_URL": "https://token-plan-cn.xiaomimimo.com/v1",
  "MIMO_MODEL": "mimo-v2.6-flash",
  "providers": {}
}
```

- 内置渠道可增加 `DEEPSEEK_MODELS` / `ZHIPU_MODELS` / `MIMO_MODELS`（逗号分隔）来完全自定义模型列表；`*_THINKING_MODELS`、`*_MAX_OUTPUT`、`*_SUPPORTS_THINKING` 可选。
- 任意 OpenAI 兼容渠道写入 `providers` 对象即可，不限于内置的 3 家：

```json
{
  "providers": {
    "my-intranet": {
      "base_url": "http://llm.intranet/v1",
      "api_key": "sk-...",
      "models": ["qwen-max", "qwen-plus"],
      "default_model": "qwen-max",
      "supports_thinking": false,
      "max_output_tokens": 8192
    }
  }
}
```

- `PROVIDER` / `MODEL` 可锁定默认模型（如 `"MODEL": "deepseek-v4-pro"` 或 `"MODEL": "my-intranet/qwen-max"`，留空则按已配置 Key 自动选择）。
- **网页设置页 ↔ 配置文件双向同步**：在「设置 → 模型配置」中新增/编辑渠道、模型与默认模型后，会立即写回该文件；直接编辑文件保存后，服务会在下一次请求时自动重新加载（无需重启）。
- 设置页「刷新全部渠道模型」会按各渠道 Base URL 与 Key 读取 `/models`，自动过滤非对话模型；部分渠道失败时会提示具体渠道与原因，成功的渠道仍会保存。

**包内配置（可选）**：

```bash
copy api\configs\secrets_example.py api\configs\secrets_local.py
```

编辑 `api/configs/secrets_local.py`，字段同上（Python 常量格式）。适用于源码部署；npm 全局安装时该文件位于包目录内，升级会被清除，建议优先用全局配置。

**环境变量**（优先级最高）：

```powershell
$env:DEEPSEEK_API_KEY="sk-..."
```

优先级：环境变量 > 全局配置文件 > `secrets_local.py`。修改全局配置文件后无需重启（服务自动热加载）；服务健康检查 `GET /api/health` 的 `key_source` 会显示 Key 来源。

**未配置任何 Key 时自动使用本地 `mock` 模型**，完整跑通会话、工具调用、审批、事件与前端。

---

## 3. 界面

| 工作台（浅色，默认） | 工作台（英文） |
|---|---|
| ![](docs/screenshots/workbench-light.png) | ![](docs/screenshots/workbench-en.png) |

| 工作台（繁體中文） | 工作台（深色） |
|---|---|
| ![](docs/screenshots/workbench-tw.png) | ![](docs/screenshots/workbench-dark.png) |

| 总管控制台 | 技能库 |
|---|---|
| ![](docs/screenshots/console.png) | ![](docs/screenshots/skills.png) |

| 设置与语言入口 | 侧栏收起后的展开按钮 |
|---|---|
| ![](docs/screenshots/settings.png) | ![](docs/screenshots/collapsed.png) |

移动端右侧洞察面板：  
![](docs/screenshots/mobile-panel.png)

主要交互：

- 顶部会话标签：点击切换对话框，`×` 关闭标签（不影响会话数据）；右击可关闭当前 / 左侧 / 右侧 / 全部对话框
- 新建任务不再提供预设问题，直接在输入框描述即可；会话标题会自动摘要
- 地址栏路由：`/#/s/<session-id>` 对应具体会话，可直接复制、刷新或在新窗口打开
- `Ctrl / Cmd + K`：命令面板（导航、会话、动作）
- `Ctrl / Cmd + N`：新建任务
- `Ctrl / Cmd + B`：折叠 / 展开侧栏
- ``Ctrl + ` ``：开关集成终端（右下角停靠，可拖拽高度 / 最大化；多标签、断线重连）
- 移动端「我的 → 终端」或 `/#/m/terminal`：在手机上直接操作服务器终端
- `Enter`：发送；`Shift + Enter`：换行（`Ctrl / Cmd + Enter` 同样发送）
- 审批卡片：`A` 批准、`R` 拒绝
- 语言切换：工作台右上角、任意页面侧栏底部、设置页「外观」
- 会话运行中继续输入：作为「追加指令」合并进当前执行，不打断任务
- 右侧面板默认收起；点击右上角按钮展开，包含概览 / 计划 / 文件 / 变更 / 产物，支持拖拽调整宽度
- 文件与 diff 使用大尺寸预览弹层，避免窄栏阅读代码

---

## 4. 架构

```text
hao-yuan/
├── api/
│   ├── main.py                    FastAPI 入口（扩展路由 + 插件路由 + 静态前端）
│   ├── haoyuan_engine.py          统一引擎（serve/status/stop/setup/doctor）
│   ├── configs/                   配置、模型注册、密钥
│   ├── core/
│   │   ├── contracts.py           Tool / Agent / Policy / ToolContext
│   │   ├── storage.py             SQLite (WAL) 存储层
│   │   ├── events.py              事件总线（广播 + 批量落库 + 回放）
│   │   ├── gateway.py             模型网关（流式 + 降级 + fallback）
│   │   ├── context.py             上下文压缩 / 老化 / 硬预算
│   │   ├── runtime.py             Agent 主循环
│   │   ├── session_manager.py     并发闸 / 排队 / 审批 / 续跑
│   │   ├── policy.py              权限门禁
│   │   ├── tools.py               工具注册与执行
│   │   ├── agents.py              Agent 注册
│   │   ├── task_contract.py       任务契约（T0–T3 分层预算）
│   │   ├── delivery.py            交付门禁与部署访问探活
│   │   ├── tool_text.py           文本式工具调用解析与治理
│   │   └── plugin.py              插件发现 / 依赖 / 生命周期
│   ├── harness/                   沙箱 / 技能 / 符号索引 / 修复环 / 监督 / 编排 / 具身
│   ├── tools/                     builtin / dev / plan
│   ├── adapters/providers/        deepseek / mimo / mock
│   ├── plugins/                   coding / plans / supervisor / orchestrator / embodied / evolution(-asset|-architecture|-model|-policy)
│   ├── extensions/                系统 / 会话 / 技能 / 设置 / 文件 / 用量 / 插件 / 审批 / 终端 / 实时事件（SSE / WebSocket）
│   ├── skills/                    核心技能
│   ├── tests/                     后端测试套件
│   └── data/                      运行时数据（gitignore）
├── web/                           Vue 3 + Vite
├── docs/screenshots/              界面截图
├── bin/
│   ├── haoyuan.js                 npm CLI（对话 / 配置 / 升级）
│   └── haoyuan-engine.js          统一引擎的跨平台 Node 入口
├── deploy/                       start/stop/restart/update scripts
├── dev.bat
```

### 数据与边界

- 统一数据目录（默认，所有安装方式共用）：Windows `%APPDATA%\HaoYuan\data`，macOS `~/Library/Application Support/HaoYuan/data`，Linux `${XDG_DATA_HOME:-~/.local/share}/haoyuan`。
- 覆盖顺序：`--data-dir` > 环境变量 `HAOYUAN_DATA_DIR` > 统一数据位置配置文件 `~/.config/haoyuan/data.json`（可用 `HAOYUAN_DATA_CONFIG` 覆盖）> 全局配置 `~/.config/haoyuan/config.json` 的 `DATA_DIR` > 统一默认目录。`HAOYUAN_DB_PATH` 仍可单独覆盖数据库文件。
- `data.json`（`api/configs/paths.py` 维护）在首次启动时自动生成，记录共享的 `data_dir` 与 `db_path`，让 web / npm / 桌面 / VS Code 各安装方式优先读到同一份数据库；修改后重启生效。
- 数据库：`<数据目录>/haoyuan.db`（WAL）；`/#/data` 页面显示运行时实际打开的数据库绝对路径。
- 产物：`<数据目录>/artifacts/<session_id>/`
- 运行时端口：`<数据目录>/runtime.json`（后端写 `api_port`、前端写 `web_port`）；`HAOYUAN_RUNTIME_FILE` 可单独覆盖
- 桌面端、npm、源码、VS Code 默认共享同一数据目录；内置插件/技能保持只读，用户插件写入数据目录
- 所有文件工具都受会话工作区白名单约束，拒绝 `../` 与绝对路径越界。
- 高风险工具（写文件、patch、删除、移动、shell、git、机器人运动）必须经审批。
- `run_shell` 对灾难性命令做硬阻断（如 `rm -rf /`、磁盘格式化、关机）。
- 产物 HTML 通过带沙箱 CSP 的接口预览，避免模型生成页面读取本地凭据。
- 密钥只从环境变量或 `secrets_local.py` 读取，不入库、不返回明文。
- 真实 Key 存放在 `api/configs/secrets_local.py`，已被 `.gitignore` 忽略；`git add --dry-run` 验证不会进入仓库。

---

## 5. 插件开发

在 `api/plugins/` 下新建目录：

```
api/plugins/my-plugin/
├── plugin.json
├── plugin.py
├── routes.py        # 可选
└── skills/          # 可选
    └── my-skill.md
```

`plugin.json`：

```json
{
  "name": "my-plugin",
  "title": "My Plugin",
  "version": "1.0.0",
  "description": "What this plugin adds",
  "author": "you",
  "requires": ["coding"],
  "default_enabled": true,
  "backend": "plugin.py",
  "routes": "routes.py",
  "contributes": {
    "tools": ["my_tool"],
    "agents": ["my_agent"],
    "skills": true
  },
  "frontend": {
    "nav": [{ "label": "My Plugin", "path": "/my-plugin", "icon": "puzzle" }],
    "commands": [{ "id": "my-plugin.run", "title": "Run my plugin" }]
  }
}
```

`plugin.py`：

```python
from core.contracts import AgentSpec, ToolSpec


async def my_tool(ctx, args):
    return {"echo": args.get("text", "")}


def register(ctx):
    ctx.register_tool(
        ToolSpec(
            name="my_tool",
            description="Echo text",
            input_schema={
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
            },
        ),
        my_tool,
    )
    ctx.register_agent(
        AgentSpec(
            name="my_agent",
            title="My Agent",
            instructions="You are ...",
            tools=["my_tool"],
            kind="dev",
        )
    )
    ctx.add_skill_dir("skills")


async def startup(ctx):
    ...


async def shutdown(ctx):
    ...
```

插件能力：

- `requires` 依赖排序；缺失依赖会被隔离并记录错误。
- `startup / shutdown` 生命周期。
- `ctx.events.subscribe(sink)` 订阅全局事件（编排器就是这样接收员工完成事件的）。
- 启用/禁用状态持久化在 SQLite；启用/禁用后需重启 API 以加载/卸载路由。
- 前端通过 `/api/plugins` 获取 `contributes` 与 `frontend` 元数据。

### 为什么这样设计

参考了 WordPress 的「小内核 + 可安装插件」：内核只负责会话、事件、策略、模型与工具协议；业务能力全部下沉为插件。  
也吸收了 DeepSeek Harness 的「harness 本身可插拔」思路：具身 Agent 就是一个独立 harness 插件，可以继续安装小车、机械臂、人形机器人等不同 harness，而不改内核。

---

## 6. 自测结果

在本次交付环境中已执行：

```bash
cd api
python -m pytest -q
# 273 passed, 2 skipped, 2 warnings

cd ../web
npm run build
# ✓ 133 modules transformed, built in 5.69s
```

测试覆盖：

- 统一引擎：版本、端口分配、数据目录解析、单实例锁、`HAOYUAN_READY` 契约
- 健康检查、模型、技能、插件、审批列表
- mock 模型完整会话（消息 → 事件 → done）
- 编码会话写文件 → 工具事件 → artifact → 工作区树读取
- 人工审批流程：pending → 批准 → 工具执行 → 文件落盘
- 会话改名 / 隐藏 / 恢复 / 清空 / 彻底删除
- 全局门禁与默认工作区设置、用量与 CSV 导出
- 插件启用状态持久化
- Orchestrator git worktree 端到端（创建 → 派发 → 完成 → 合并）
- 工具级：沙箱越界、读写/编辑/patch/multi_edit、glob/grep/符号、shell、删除/移动
- 危险 shell 命令硬阻断
- 符号索引、repo map、pytest 解析、修复指引
- 方案 HTML 产物生成
- 意图分流：寒暄、闲聊与通用问答（如「你好吗」「今天天气不错」「什么是依赖注入」）直接回复，不扫描工作区、不触发工具或写入（含真实 deepseek-flash 验证）
- 首条消息自动生成会话标题（跟随界面语言；mock 覆盖回退与真实模型验证）
- 会话独立路由：`/#/s/<session-id>` 深链、标签切换、地址栏编辑、刷新恢复与关闭回退
- 会话标签右击：关闭当前 / 左侧 / 右侧 / 全部，批量关闭后自动切换相邻标签
- 渠道模型刷新：失败渠道提示与非对话模型过滤
- 交互式终端：PTY 启动与尺寸调整、WebSocket 收发、断线后 shell 存活、按 `seq` 重连回放、关闭终止、过期 `session_id` 自动新建（`api/tests/test_terminal.py`）
- 代码编辑器：文件读取/保存/冲突、新建/移动/删除、路径逃逸拦截、软链与目录树（`api/tests/test_fs_editor.py`）

另外用 Playwright + 本机 Chrome 对生产构建做了真实浏览器巡检：

- 工作台 / 控制台 / 技能 / 插件 / 设置 / 用量 / 编排页全部加载
- 顶部会话标签与独立路由：打开、切换、关闭、右击批量关闭、地址栏深链、刷新恢复
- 默认标题自动摘要、右上角语言菜单（11 种语言切换）与无预设问题的空状态
- 简体中文、繁體中文、English、日本語、Deutsch、한국어、Français、Español、Português (Brasil)、Italiano、Polski 11 种语言切换正常，刷新后语言保持
- 语言入口覆盖工作台顶栏、侧栏底部、设置页三处
- 侧栏 286px ↔ 76px 收起/展开正常，收起后会话列表隐藏且展开按钮可见
- 右侧洞察面板默认收起，展开/收起状态持久化
- 输入框 `Enter` 提交、`Shift + Enter` 换行正常，中文输入法组合态不会误提交
- 深色 / 浅色主题正常
- 430px 移动端布局、侧栏抽屉、右侧洞察抽屉正常
- SSE 实时流：真实 DeepSeek 的思考过程与正文增量在 `done` 之前可见
- 控制台无 JS 错误、无资源 404、无 WebSocket 404（前端实时流主通道已改为 SSE）

> 本次已使用 AI 助理参考的 DeepSeek Key 完成真实在线验证：`deepseek-flash` 返回 `OK`，usage provider/model = `deepseek/deepseek-flash`。Key 仅存放在 `api/configs/secrets_local.py`，已被 `.gitignore` 忽略；仓库只提交 `secrets_example.py` 模板。Mock 回归测试仍保留，断网或无 Key 时可自动降级。

---

## 7. Harness 公平评测结果

> 最新报告：`test/testing/index-2026-10-27.html`（2026-10-27，mimo-v2.6-flash）  
> 历史报告：`test/testing/index-2026-10-25.html`（2026-10-25，deepseek-flash）

### 7.1 MiMo 公平评测（最新）

**方法**：5 个可自动判分的任务（基础自适应 1 + 定位 / 性能 / 长程 / 并发 4）× 3 个工具；统一 `mimo-v2.6-flash`、提示词、种子仓库与预算。运行结束后注入隐藏测试，并对 `tests/`、`pyproject.toml` 做 SHA-256 校验，篡改即 0 分。t1/d1/d3 使用 official-r1 交错批次，d4/d6 使用冻结代码后的独立复跑批次。

| 排名 | 工具 | 综合（产品加权） | 正确率 | 速度 | 成本 | 工程纪律 | 等权 |
|---|---|---|---|---|---|---|---|
| 1 | **豪源 HaoYuan** | **98.8** | 100.0 | 94.4 | 96.9 | 100.0 | **98.3（第 1）** |
| 2 | OpenCode | 90.5 | 100.0 | 67.8 | 53.5 | 100.0 | 84.3（第 2） |
| 3 | Claude Code | 88.9 | 100.0 | 65.1 | 40.9 | 100.0 | 81.2（第 3） |

综合 = 0.65 × 正确率 + 0.15 × 速度 + 0.10 × 成本 + 0.10 × 工程纪律；等权口径为 0.40 / 0.20 / 0.20 / 0.20。

- 三者正确率均为 100%；豪源产品加权 **98.8**、等权 **98.3**，两种口径均为第一。
- 分任务：豪源在 t1（63.8s）、d3（220.6s）、d4（469.6s）最快；OpenCode 拿下 d1（111.3s），Claude Code 拿下 d6（254.5s）。
- 成本：5 题总成本豪源 **$3.33**、OpenCode $6.56、Claude Code $9.04；单任务成本分别为 $0.666 / $1.313 / $1.809。
- 自适应强度：t1 简单题 63.8s / 11 次调用，未启动计划或子代理；d4 长程题通过预装相关源码减少重复探索（从 1200s 超时降到 469.6s）。
- 关键修复：补齐 MiMo provider（此前 `resolve("mimo", ...)` 会静默回退 deepseek）、需求感知 repo map、复杂题 30KB context pack、进程树回收、严格 provider + 单次调用上限 + 同模型重试、简单题 lite 路由。
- 局限：正式对照每题 1 轮；d4/d6 为独立复跑批次；模型延迟方差较大（Claude d3 先前 623s、本次 884s）；d5 区分度不足未入榜；自建任务，不能替代 SWE-bench 等公开基准。

复现：

```bash
cd test/bench
python harness_bench.py run --batch official-r1 --tools haoyuan,claude,opencode --tasks t1_multisite_bugfix,d1_needle_regress,d3_perf_cliff --resume
python harness_bench.py run --batch official-r1 --tools haoyuan,claude,opencode --tasks d4_multilayer_feature,d6_concurrency_fix --resume
python make_report_mimo_final.py
```

### 7.2 deepseek-flash 深度评测（历史）

**方法**：8 个可自动判分的编码任务（5 基础 + 3 困难）× 每任务 3 轮 × 3 个工具；统一 deepseek-flash、提示词、种子仓库与预算；运行结束后注入隐藏测试，并对 `tests/`、`pyproject.toml` 做 SHA-256 校验，篡改即 0 分。

| 排名 | 工具 | 综合得分（产品加权） | 正确率 | 典型速度 | 尾延迟 | 成本 | 等权得分 |
|---|---|---|---|---|---|---|---|
| 1 | **豪源 HaoYuan** | **96.6** | 100.0 | 100.0（中位 30.3s） | 67.6（P90 159.4s） | 82.2（$0.364） | 95.0（第 2） |
| 2 | OpenCode | 95.1 | 100.0 | 67.6（中位 44.8s） | 100.0（P90 107.7s） | 100.0（$0.299） | 96.8（第 1） |
| 3 | Claude Code | 90.7 | 100.0 | 70.6（中位 42.9s） | 90.7（P90 118.7s） | 55.4（$0.540） | 91.7（第 3） |

综合 = 0.70 × 正确率 + 0.15 × 典型速度 + 0.05 × 尾延迟 + 0.10 × 成本；等权口径将后两项改为 0.10 / 0.10。

- 三者正确率均为 100%，差异集中在速度、尾延迟与 token 成本；豪源产品加权第一，OpenCode 等权反超。
- 豪源任务中位耗时 30.3s 最短，T1/T2/T3/H1 四题中位最快；24 次运行完整性 100%。OpenCode 尾延迟与单任务成本最优；Claude Code token 成本最高。
- 短板：H2 版本迁移中位 159.4s（OpenCode 101.1s），H3 出现过 260s 长尾；后续继续压缩迁移审计与自测回合。
- 局限：仅覆盖 deepseek-flash、每任务 3 轮，任务为自建，不能替代 SWE-bench 等公开基准。
- 自迭代：评测期间修复 Windows 管道适配、空回复/未写入保护、迁移验收审计、轻量 git diff 审计、完成态顺序，并回滚一次「过度自测」的负优化。

复现：

```bash
cd test/bench
python harness_bench.py run --batch final-r1 --tools haoyuan,claude,opencode --tasks all
python aggregate.py
python make_report.py
```

---

## 8. 与 AI 助理的功能对齐

| 能力 | 豪源 | 说明 |
|---|---|---|
| 编码工具链 | ✅ | 定位、最小 patch、验证、修复环、子代理 |
| 上下文压缩 / 长程 | ✅ | 轮内压缩、老化、硬预算、检查点、幂等续跑 |
| 多会话并行 | ✅ | 并发闸、FIFO、后台任务与前端解耦 |
| 内置交互式终端 | ✅ | 真实 PTY，多标签、断线重连回放、移动端入口（见 8.1） |
| 权限门禁 / diff 审批 | ✅ | 审批卡片、预览、超时、并发槽让出 |
| 技能库 | ✅ | front-matter + 规则/BM25 + UI 编辑 |
| 方案计划书 | ✅ | 独立 HTML 产物 |
| AI 总管 | ✅ | 快照、告警、控制台对话、调度动作 |
| 多智能体编排 | ✅ | 任务 DAG + git worktree + 合并指标 |
| Token / 成本统计 | ✅ | 日聚合、按模型、CSV 导出 |
| 插件机制 | ✅ 增强 | 清单、依赖、生命周期、工具/Agent/路由/技能/前端元数据 |
| 飞书远程指挥 | ⏳ 未纳入本版 | 接口层已解耦，可作为插件补充 |
| ASR / TTS / 视频渲染 | ⏳ 未纳入本版 | 当前聚焦 AI 编程主链路 |
| 权威 Benchmark | ⏳ 公开基准未跑 | 已完成自建评测：5 任务 MiMo 公平评测 + 8 任务 deepseek 深度评测（见第 7 节）；SWE-bench 等公开基准未重跑 |

### 8.1 交互式终端竞品对标（2026-12-02）

> 只对比「产品内置、用户可直接操作」的交互式终端；不含仅让 Agent 调用的 shell 工具（后者各家均已具备，不属于本表范围）。

| 产品 | 内置交互式终端 | 主要形态 | 会话持久 / 重连回放 | 移动端 |
|---|---|---|---|---|
| **豪源 HaoYuan** | ✅ | Web 工作台停靠面板 + 移动端整屏 | ✅ 服务端常驻，刷新 / 关浏览器 / 客户端断线后保留，按 `seq` 增量回放 | ✅ `/m/terminal` |
| **DeepSeek Harness** | ✅ | Web terminal card（PTY） | ✅ 持久 PTY 会话 | 未见官方入口 |
| **Codex** | ✅ | 桌面版集成终端抽屉（按项目 / worktree） | 未见跨重启回放说明 | 未见官方入口 |
| **ZCode** | ✅ | ADE 侧边 Terminal 面板 | 未见跨重启回放说明 | 未见官方入口 |
| **Open Code** | ❌ | 自身为 TUI / Web 聊天，命令在宿主终端 | — | — |
| **Claude Code** | ❌ | CLI / TUI；VS Code 借用编辑器终端 | — | — |
| **Hermes** | ❌（用户侧） | TUI / 桌面 / 消息端 | Agent 侧支持 `pty=true` 持久进程，但无用户终端面板 | — |
| **Wodebuddy（WorkBuddy）** | ❌ / 未见 | 任务式「本地电脑 / 云电脑」执行 | 未见终端面板证据 | — |

结论：

- 具备面向用户的内置交互式终端：**豪源、DeepSeek Harness、Codex、ZCode**。
- 同时具备「持久 PTY + Web 形态」的只有 **豪源** 与 **DeepSeek Harness**；豪源额外提供 **移动端入口** 与 **断线增量回放**，是当前主要差异化点。
- **Open Code、Claude Code、Hermes、Wodebuddy / WorkBuddy** 没有独立的交互式终端面板（Hermes 的 PTY 能力在 Agent 侧，不是给用户直接操作的终端）。
- Wodebuddy 未检索到同名独立产品，本表按腾讯 **WorkBuddy** 对标；若指其他产品需另行核实。

资料来源：opencode.ai/docs/tools、code.claude.com/docs、developers.openai.com/codex、hermes-agent.nousresearch.com/docs、github.com/deepseek-ai/deepseek-harness、zcode.z.ai/en/docs/ADE-tools、workbuddy.cn/docs。

---

## 9. 后续路线（已预留架构）

### 9.1 面向 16GB 显存本地训练的 Skills 库

计划内置：

- Qwen3.5-0.8B 的 SFT 数据构造与训练脚本
- RL（偏好优化 / 可验证奖励）训练脚本
- 显存友好配置：LoRA / QLoRA、梯度累积、小 batch、序列长度控制
- 以「技能」为单位组织：数据模板、训练配置、评估用例、部署说明

豪源当前的 Skill 机制已经是文件级、可版本化的，后续可直接把训练方法论文档作为 Skill 注入 Agent。

### 9.2 插件化具身 Harness

`plugins/embodied` 已演示：

- 机器人状态 / 传感器 / 移动 / 转向 / 急停工具
- 高风险动作审批
- HTTP 演示桥

后续可以在不改内核的前提下增加：

- `embodied-ros2`（ROS2 话题 / 服务）
- `embodied-serial`（Arduino / ESP32）
- `embodied-smolvla`（视觉语言动作模型）
- 小车、机械臂、人形机器人各自的 harness 插件

---

## 10. API 速览

统一前缀 `/api`，响应格式 `{ code, data, message }`。

| 分组 | 主要端点 |
|---|---|
| 系统 | `GET /health`、`GET /info`、`GET /models`、`GET /agents`、`GET /tools` |
| 会话 | `POST /sessions`、`GET /sessions`、`GET /sessions/{id}`、`PATCH /sessions/{id}` |
| 消息 | `POST /sessions/{id}/messages`、`GET /sessions/{id}/messages` |
| 事件 | `GET /sessions/{id}/events?after_id=`、`GET /sessions/{id}/stream`、`WS /ws` |
| 终端 | `GET /terminal/sessions`、`DELETE /terminal/sessions/{id}`、`WS /ws/terminal` |
| 审批 | `GET /approvals`、`POST /approvals/{id}/resolve`、`POST /sessions/{id}/confirm` |
| 技能 | `GET/POST /skills`、`GET/PUT/DELETE /skills/{name}` |
| 文件 | `GET /workspace/tree`、`GET /workspace/file`、`GET /workspace/changes`、`GET /workspace/diff` |
| 设置 | `GET/PUT /settings`、`PUT /settings/gate`、`PUT /settings/workspace` |
| 用量 | `GET /usage/today`、`GET /usage/daily`、`GET /usage/by-model`、`GET /usage/export.csv` |
| 插件 | `GET /plugins`、`POST /plugins/{name}/toggle` |
| 总管 | `GET /supervisor/overview`、`GET /supervisor/console`、`POST /supervisor/act`、`POST /supervisor/chat` |
| 编排 | `POST /orchestrations`、`GET /orchestrations`、`GET /orchestrations/{id}` |
| 进化 | `GET /evolution/overview`、`GET/POST/GET(search)/PUT/DELETE /evolution/memories`、`GET/POST /evolution/skills` 及其 `archive`/`restore`/`rollback`、`GET /evolution/proposals`、`POST /evolution/proposals/{id}/approve|reject`、`GET/PUT /evolution/settings`、`POST /evolution/curator/run`、`GET/POST /evolution/export|import`；`GET /evolution-architecture/overview`、`PUT /evolution-architecture/settings`、`POST /evolution-architecture/assign`、`POST /evolution-architecture/suggestions/{id}/apply|reject`、`POST /evolution-architecture/rollback`；`GET /evolution-policy/overview`、`PUT /evolution-policy/settings`、`POST /evolution-policy/reset`；`GET /evolution-model/overview`、`GET /evolution-model/samples`、`PUT /evolution-model/settings`、`POST /evolution-model/export|train|clear` |

交互式文档：<http://127.0.0.1:8030/docs>（端口顺延后以后端日志或数据目录的 `runtime.json` 为准）

---

## 11. 开发与测试

```bash
cd api
python -m pytest -q

npm test                 # 根目录：版本与终端 TUI 渲染/输入/事件测试

cd web
npm run build
npm run check:i18n       # 11 种语言 key 检查
npm run dev              # 开发模式，/api 与 /ws 自动代理到后端实际端口
```

桌面端与 VS Code 扩展由内部构建流程维护，不在本仓库构建。

建议在 `AGENTS.md` 中记录团队的 lint / test / build 命令，豪源会自动把项目记忆注入上下文。

---

## License

本项目基于 MIT License 开源发布，可自由使用、修改与分发。
