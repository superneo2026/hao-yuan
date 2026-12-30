# 豪源 · HaoYuan

> 个人指挥 AI 实现多个 AI 员工异步并行工作的 AI 工作室。  
> 一个内核，一组可安装插件，一套可验证的长程任务闭环。

当前版本：**v0.1.20261231-1**  
内置语言：简体中文 / 繁體中文 / English / 日本語 / Deutsch / 한국어 / Français / Español / Português (Brasil) / Italiano / Polski

![豪源工作台（浅色）](docs/screenshots/workbench-light.png)

---

## 1. 豪源是什么

豪源以 **agent-harness** 为后端参考底座重写，保留并强化了 AI 助理的编程专长，同时用插件化架构重新组织了会话、工具、Agent、路由、技能、监督与编排。前端完全重写，目标是把「AI 协作」从聊天窗口升级为**可指挥、可观察、可干预的工作台**。

- **可指挥**：一个输入框同时管理多个会话，每个会话都是独立的后台任务。
- **可观察**：计划、执行轨迹、工具调用、变更 diff、产物与用量全程可见。
- **可干预**：高风险操作弹出审批与 diff 预览，支持批准、拒绝、追加指令与中途取消。
- **可验证**：编码写完必须跑测试 / lint / build，交付产物带探活与交付清单。

---

## 2. 当前版本亮点

| 能力 | 说明 |
|---|---|
| 自进化四层体系 | 新增「进化中心」`/#/evolution`：资产层（长期记忆 / 自动技能）、策略层（工具成败统计）、架构层（运行手册 / profile）、模型层（经验样本导出） |
| 内置交互式终端 | 真实 PTY，多标签、全彩、清屏、最大化、拖拽调高；会话服务端常驻，断线按游标回放；移动端 `/m/terminal` |
| 内置代码编辑器 | PC 端 `/#/ide` 与移动端 `/#/m/ide`：资源管理器 + CodeMirror 6 多标签编辑器 + 底部集成终端 |
| 知识库 | 知识库页面 `/#/knowledge`：多知识库、文件夹、文档、版本历史、收藏、检索与 HTML 页面管理 |
| HTML 产物标签页 | 对话与知识库中的 HTML 页面可在工作台内以标签页打开，支持最大化与还原 |
| 连接器中心 | 自定义 HTTP / MCP 连接器、扩展中心连接器、OAuth、密钥保险库、调用审计与回滚 |
| 账号保护插件 | 本地账号密码保护、PBKDF2-SHA256 密码哈希、登录失败锁定、邮箱验证码找回密码、SMTP 模板 |
| 数据管理 | `/#/data` 展示本地数据库规模、表行数、数据跨度，支持按天 / 按表清理与对话浏览 |
| 图片识别 | 输入框支持上传、粘贴或拖拽图片，模型可直接识别图片内容（如 `deepseek-flash`），消息中同步展示图片缩略图 |
| 对话输入栏 | 工具栏图标化单行展示，不再换行；模型、思考强度、权限门禁使用自定义弹层选择，减少误触并保持工作台整洁 |
| 统一引擎 | npm CLI、源码脚本、桌面端与 VS Code 扩展共用同一引擎入口与同一数据目录 |

---

## 3. 核心特性

### 3.1 真正可用的编码闭环

| 能力 | 实现 |
|---|---|
| 仓库感知 | `project_scan`、`repo_map`、符号索引、`search_symbol` |
| 精准读取 | `read_file`、`read_range`、行号定位 |
| 最小编辑 | `apply_patch`（unified diff / SEARCH-REPLACE）、`edit_file`、`multi_edit` |
| 文件操作 | `write_file`、`glob`、`grep`、`list_dir`、`delete_path`、`move_path` |
| 命令验证 | `run_shell`（UTF-8、超时、结构化错误摘要）、`run_shell_readonly`、`git` 封装；另有可直接操作的集成终端 |
| 验证门禁 | 代码写完后强制要求跑测试 / lint / build，避免「只改不验」 |
| 测试修复环 | pytest 失败结构化解析 → 定位行 → 最小修复 → 失败指纹升级策略 |
| 子代理 | `task` 在独立上下文侦察，支持后台子代理（`background=true`），只回填结论，避免污染主上下文 |
| 上下文治理 | 工具结果老化、结构化摘要、轮内压缩、硬预算裁剪 |
| 上下文预装 | 需求感知 `repo_map` 排序 + 复杂题相关源码 `context_pack`，减少重复整读 |
| 长程任务 | 步数预算、自动续跑、检查点、幂等副作用登记（写操作不重复施加） |
| 后台作业 | `job` 工具管理长时间运行的进程与任务，支持状态查询与回收 |
| 快照与诊断 | 文件快照 / 回滚、运行时诊断、循环策略检测、交付清单与访问链接识别 |
| 人机协同 | 高风险写操作 / 命令弹出 diff 预览，批准或拒绝后才执行 |
| 任务契约 | 按意图分层 `T0–T3` 预算（步数 / 工具调用 / 联网次数 / 时长 / token / 成本） |
| 工具文本治理 | 兼容模型输出的文本式工具调用解析，参数按需隐藏，调用统计与失败提示结构化 |

会话意图分层：寒暄、闲聊与通用问答直接回答，不扫描工作区、不触发工具或写入；只有编码、改文件、跑命令等明确任务才进入编码闭环。

### 3.2 多会话异步并行

- 一个会话 = 一个后台 `asyncio.Task`，切窗、关页、断线都不会停止任务。
- 全局并发闸 + FIFO 排队；等待人工审批时自动让出并发槽。
- 会话状态机：`idle → queued → running ⇄ waiting_input → done / error`。
- 工作台顶部会话标签栏：点击横向切换，`×` 仅关闭视图不删除会话；右击标签可关闭当前 / 左侧 / 右侧 / 全部对话框。
- 新会话首条消息按当前界面语言自动生成短标题；旧会话仍为默认标题时自动摘要。
- 每个会话拥有独立地址 `/#/s/<session-id>`，可复制、刷新、分享或在地址栏切换。
- 刷新页面后从 SQLite 恢复消息、事件、计划、审批与产物。
- 前端实时事件主通道使用 SSE（断线重连、游标续传）；WebSocket 端点保留兼容；REST 支持事件回放。

### 3.3 角色、团队与多智能体编排

- **角色与团队**：内置角色 / 团队可按需安装、克隆、编辑与版本回滚；支持从扩展中心获取角色与团队包。
- **AI 总管（Supervisor）**：跨会话健康巡检、卡死告警、自动中断、任务控制台对话与调度动作。
- **编排器（Orchestrator）**：目标 → 任务 DAG → 每个员工独立 git worktree → 并行执行 → 合并验收。
- **员工协作**：员工会话共享契约文件与共享黑板，失败不阻塞同层其它任务。
- **能力平面**：角色 / 团队 / 监督彼此解耦，能力快照失败时保留最近可用版本。

### 3.4 技能库与 AI Builder

- Markdown + front-matter，声明 `name / title / description / kinds / triggers`。
- 按任务类型与关键词自动匹配；技能多了自动切 BM25 排序。
- 内置核心方法论、仓库工程闭环、Debug 闭环、网页交付、方案写作、质量门禁、链接完整性、密钥治理、SQLite 迁移、社区模板、实时语音与交付 Kit 等技能。
- 支持在 UI 中新建、编辑、删除技能，保存即生效。
- **AI Builder**：在受限工作区内让 AI 生成技能或插件；仅开放文件工具（无 shell / git / 网络 / 子代理），生成插件默认不启用，并带 `ai_generated` 标记与快照记录。

### 3.5 方案、知识库与交付

- `make_plan` / `plan_task` / `update_plan`：生成独立 HTML 方案 / 计划书，含 KPI、章节、表格、风险与里程碑。
- 产物登记到数据目录的 `artifacts/`，工作台右侧可直接预览 / 下载。
- **知识库**：多知识库、文件夹、文档正文、版本历史与回滚、收藏、相关文档、搜索与导入导出。
- **HTML 页面**：`# 输出` 可生成知识库文档或独立 HTML 页面，并在工作台内以标签页打开。
- **交付门禁**：产物与部署访问探活校验、`web_audit`、`web_screenshot`、`web_smoke`、`delivery` 清单与访问链接发现。
- **交付 Kit**：`web-delivery`（静态站 gzip/br、CSP、immutable、Gallery、self-test）、`community-kit`（全栈社区模板）、`realtime-voice`（KWS/ASR/TTS 实时语音模板）。

### 3.6 自进化体系（四层）

工作台「进化中心」`/#/evolution` 配套四层后台插件（默认启用，可在插件页开关）：

| 层 | 插件 | 能力 |
|---|---|---|
| 资产层 | `evolution`（Evolution · Asset Layer） | 长期记忆（`memory`）与自动学习技能（`learn_skill`）；记忆检索 / 编辑 / 删除，技能归档 / 恢复 / 回滚，提案审批、整理 curator、导入导出 |
| 架构层 | `evolution-architecture` | 版本化运行手册（runtime playbook）与按任务类型的 profile，建议可应用 / 拒绝并支持回滚 |
| 策略层 | `evolution-policy` | 按任务类型学习工具成功 / 失败统计，输出安全的决策提示，可重置 |
| 模型层 | `evolution-model` | 采集真实经验样本并导出 JSONL，供后续本地小模型训练（演示链，训练管线待优化） |

进化动作全部可观测、可回滚，不改变内核代码。

### 3.7 插件化架构

豪源不是「一个巨大的单体」：

```text
Kernel（会话 / 事件 / 工具注册 / 策略 / 模型网关 / 审批）
        │
        ├── coding                 编码 Agent + 工程工具 + 技能
        ├── plans                  方案工具 + Planner Agent
        ├── orchestrator           任务 DAG + worktree + 合并
        ├── web-delivery           官网 / 静态站生产线
        ├── community-kit          全栈社区模板
        ├── realtime-voice         实时语音模板
        ├── user-account           本地账号保护与找回密码
        ├── evolution              自进化资产层（记忆 / 技能 / 进化中心）
        ├── evolution-architecture 自进化架构层（playbook / profile）
        ├── evolution-policy       自进化策略层（工具成败统计）
        ├── evolution-model        自进化模型层（经验样本导出）
        └── connector-hub          连接器工具统一入口（HTTP / MCP）
```

插件可以贡献：工具、Agent、HTTP 路由、技能目录、事件订阅、生命周期钩子、中间件、前端导航 / 命令元数据。单个插件加载失败不会拖垮内核。

平台级质量门禁与安全基线：链接完整性（前后端统一 URL 清洗 / 渲染）、密钥全链路脱敏、工作区写入隔离（根外写入硬失败）、`node web/scripts/ui-gate.mjs` 双视口回归门禁。

![我的插件](docs/screenshots/plugins.png)

### 3.8 交互式终端与内置代码编辑器

**交互式终端**

- 工作台内嵌真实 PTY 终端，``Ctrl + ` `` 或顶栏终端按钮开关；支持多标签、全彩、清屏、最大化与拖拽调整高度。
- 会话在服务端常驻：刷新页面、关闭浏览器或客户端断线后，shell 进程与滚动缓冲仍保留（服务端进程重启除外）；重连按 `last_seq` 增量回放。
- 同一会话支持多客户端同时接入，任意一端输入，其他端实时同步；显式关闭、shell 退出或空闲超时才回收。
- 移动端独立入口 `/m/terminal`；终端 TUI 三栏界面（左侧会话历史、中间主对话、右侧计划 / 上下文栏），窗口过窄自动隐藏侧栏并显示进度。
- 平台支持：Linux / macOS 原生 PTY；Windows 使用 `pywinpty`（ConPTY）。Windows 默认启动 `cmd.exe`，可用 `HAOYUAN_TERMINAL_SHELL` 改用 PowerShell 等。
- 会话可列出与关闭（`GET /api/terminal/sessions`、`DELETE /api/terminal/sessions/{id}`）；默认最多 40 个会话、空闲 72 小时、结束后保留 24 小时，可用 `HAOYUAN_TERMINAL_*` 环境变量调整。

**内置代码编辑器**

- PC 端 `/#/ide` 与移动端 `/#/m/ide`：左侧资源管理器 + 多标签代码编辑器 + 底部复用集成终端。
- 支持打开 / 编辑 / 保存、新建文件与文件夹、重命名 / 移动、删除；应用内对话框、路径校验、脏状态与未保存确认。
- 基于 CodeMirror 6，按需加载 JS / TS / Vue / HTML / CSS / JSON / Python / Markdown / YAML / XML / SQL / C / C++ / Java / Go / Rust 等语言，深浅色主题联动。
- 写入接口基于 `SafeWorkspace`，阻止路径逃逸；保存带 mtime 冲突检测、CRLF/LF 保持；非 UTF-8 或超大文件自动只读。
- 目录树保留软链名称、广度优先遍历且不递归软链；支持切换工作区并持久化；标签支持右击批量关闭。

### 3.9 界面、主题与语言

- 默认 **浅色（白色）主题**，可在设置页或侧栏底部切换为深色。
- 默认 **简体中文**，可在 11 种语言间切换；语言入口位于工作台顶栏、侧栏底部（所有页面可用）与设置页「外观」。
- 选择持久化到 `localStorage`，刷新和重启后保持；同时更新 `document.lang` 与页面标题。
- 侧栏可收起为 76px 图标栏，收起后保留明确的「展开侧栏」按钮；右侧洞察面板默认收起，展开状态持久化。
- 终端 TUI 同样支持 11 种语言，可用 `/language` 切换，并采用新版钻石品牌标识。
- 内置技能标题 / 描述、插件标题 / 描述、状态、按钮、提示、审批、计划、用量、编排等 UI 文案均已完成 11 种语言覆盖。

### 3.10 连接器中心

- 连接器市场 / 扩展中心（默认地址 `https://extension.hao-yuan.net`，可用 `HAOYUAN_EXTENSION_URL` 覆盖）。
- 自定义连接器：HTTP 请求、鉴权头 / 环境变量注入、MCP 工具发现与调用、测试与审计。
- 连接器连接 / 断开、启用 / 停用、回滚与卸载；OAuth 授权回调；凭据存放于本地保险库，不进入网页源码与事件日志。
- 智能体通过 `connector.list`、`connector.invoke`、`connector.mcp.tools`、`connector.mcp.call` 统一调用连接器。

### 3.11 数据与安全治理

- 所有文件工具都受会话工作区白名单约束，拒绝 `../` 与绝对路径越界。
- 高风险工具（写文件、patch、删除、移动、shell、git、机器人动作）必须经审批。
- `run_shell` 对灾难性命令做硬阻断（如 `rm -rf /`、磁盘格式化、关机）。
- 产物 HTML 通过带沙箱 CSP 的接口预览，避免模型生成页面读取本地凭据。
- 密钥只从环境变量、全局配置或 `secrets_local.py` 读取，不入库、不返回明文；消息、事件与工具参数写入前统一脱敏。
- 登录账号密码使用 PBKDF2-SHA256 加盐哈希；登录态使用 HMAC 签名 HttpOnly Cookie；连续失败自动锁定。
- AI Builder 工作区强制隔离，生成插件默认不启用，所有变更可快照回溯。

---

## 4. 快速开始

### 环境要求

- Python 3.10+（macOS 可用 `xcode-select --install` 或 `brew install python@3.12`）
- Node.js 18+（macOS 建议用 nvm / fnm / Homebrew 安装用户级 Node）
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

### macOS 安装注意事项

1. **先确认版本**：`node -v` 必须 ≥ v18，`python3 --version` 必须 ≥ 3.10。Node v16 会出现 `EBADENGINE ... required: { node: '>=18' }`，即使忽略警告继续安装，后续构建/运行也会失败；请先升级 Node（`nvm install 18 && nvm use 18` 或 `brew install node`）。
2. **不要使用 `sudo npm install -g haoyuan`**：当 `/usr/local/lib/node_modules` 属于 root 时会报 `EACCES: permission denied, mkdir ...`；用 sudo 安装还会生成 root 所有的文件，导致后续运行或升级失败。任选一种用户级方案：

```bash
# 方案 A：用 nvm / fnm 管理用户级 Node（推荐）
nvm install 18 && nvm use 18
npm install -g haoyuan

# 方案 B：把 npm 全局目录改到用户目录
npm config set prefix "$HOME/.npm-global"
echo 'export PATH="$HOME/.npm-global/bin:$PATH"' >> ~/.zshrc
source ~/.zshrc
npm install -g haoyuan
```

3. **环境排查**：`haoyuan doctor` 会检查 Node 版本、npm 全局目录是否可写、Python / venv / 前端 / 数据目录。若 npm 全局目录不可写，豪源会自动把 Python 虚拟环境放到用户数据目录（`~/Library/Application Support/HaoYuan/data/venv`），不依赖包的安装目录。
4. **也可以跳过 npm**：获取源码后在仓库根目录执行 `bash deploy/start.sh`；脚本会先校验 Python 3.10+，再由统一引擎完成依赖、前端构建与启动。

| 命令 | 作用 |
|---|---|
| `haoyuan` | 终端对话（交互式全屏 TUI：流式 Markdown、工具卡片、弹窗审批、模型 / 会话切换） |
| `haoyuan --model x/y` | 以指定模型启动对话（如 `--model deepseek/deepseek-flash`） |
| `haoyuan --plain` | 纯文本终端模式（也可设置 `HAOYUAN_PLAIN=1`；非 TTY 自动回退） |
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

网页默认地址 `http://127.0.0.1:8030`，端口被占用自动 +1。未配置模型 Key 时使用内置 `mock` 模型，会话、工具调用、审批与前端均可完整运行。

### 统一引擎（所有安装方式共用）

npm CLI、源码脚本、桌面端和 VS Code 扩展都只调用同一个引擎入口：

```bash
python api/haoyuan_engine.py serve --open   # 前台启动并打开网页
python api/haoyuan_engine.py status         # 查看状态
python api/haoyuan_engine.py stop           # 停止
python api/haoyuan_engine.py doctor         # 诊断 Python/依赖/前端/数据目录
python api/haoyuan_engine.py setup          # 仅准备依赖
python api/haoyuan_engine.py version
```

跨平台 Node 入口：

```bash
node bin/haoyuan-engine.js serve --open
node bin/haoyuan-engine.js doctor
```

薄壳约定：

- 启动成功后引擎输出一行 `HAOYUAN_READY {json}`，并写入 `runtime.json`（端口、PID、数据目录等）。
- 桌面端 / VS Code 通过 `--data-dir` 或 `HAOYUAN_INSTALL_MODE=desktop|vscode` 把数据、配置和用户插件放到用户可写目录。
- 打包场景可让引擎使用嵌入式 Python（`--bundled` 或 `HAOYUAN_EMBEDDED=1`）。
- 引擎支持 `--detach` 后台启动、`--parent-pid` 父进程退出自动停止、`--port 0` 随机端口、`--no-web` 仅启动 API。

### Windows 一键启动

```bat
deploy/start.bat
```

脚本会调用统一引擎：准备 `api/env1` 与 Python 依赖 → 构建前端（缺少 `web/dist` 或前端源码比产物新时）→ 启动 API 并自动打开产品网页；若已有豪源在运行，直接复用已有实例与同一份统一数据库。

```bat
deploy/stop.bat
```

### Linux / macOS

```bash
bash deploy/start.sh
bash deploy/stop.sh
```

### 一键更新并部署最新版本

```bat
deploy/update.bat
```

```bash
bash deploy/update.sh
```

可选参数：`--no-pull`（跳过 git 拉取，直接部署当前代码）、`--no-web`（只更新后端）、`--detach`（后台启动后退出）。更新完成后实际地址见 `api/data/runtime.json` 或统一数据目录的 `runtime.json`。

内网或自定义镜像环境可显式指定下载源：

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
npm run dev                     # http://localhost:8130，/api 与 /ws 代理到后端实际端口
```

生产模式由后端直接托管 `web/dist`，只需要访问后端实际端口。端口可通过环境变量覆盖：`HAOYUAN_PORT`（后端，默认 8030）、`HAOYUAN_WEB_PORT`（前端，默认 8130）、`HAOYUAN_API_PORT`（前端代理目标）。

前端构建使用 `base: './'` 相对资源路径，`web/dist` 既可部署在根路径，也可放在子路径下使用；`web/index.html` 在页面加载失败时提供壳层回退与自动恢复，避免白屏。

### 配置模型

**全局配置文件（推荐）**：

```bash
haoyuan config          # 首次运行自动创建配置文件并显示路径
haoyuan config --open   # 直接在编辑器中打开
```

路径：`~/.config/haoyuan/config.json`（Windows 即 `C:\Users\<你>\.config\haoyuan\config.json`，可用环境变量 `HAOYUAN_CONFIG` 覆盖）：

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
- **网页设置页 ↔ 配置文件双向同步**：在「设置 → 模型配置」中新增 / 编辑渠道、模型与默认模型后立即写回该文件；直接编辑文件保存后，服务下一次请求自动重新加载（无需重启）。
- 设置页「刷新全部渠道模型」会按各渠道 Base URL 与 Key 读取 `/models`，自动过滤非对话模型。

**包内配置（可选）**：

```bash
cp api/configs/secrets_example.py api/configs/secrets_local.py     # macOS / Linux
copy api\configs\secrets_example.py api\configs\secrets_local.py   # Windows
```

**环境变量**（优先级最高）：

```powershell
$env:DEEPSEEK_API_KEY="sk-..."
```

优先级：环境变量 > 全局配置文件 > `secrets_local.py`。**未配置任何 Key 时自动使用本地 `mock` 模型**。

### 数据与边界

- 统一数据目录（默认，所有安装方式共用）：
  - Windows：`%APPDATA%\HaoYuan\data`
  - macOS：`~/Library/Application Support/HaoYuan/data`
  - Linux：`${XDG_DATA_HOME:-~/.local/share}/haoyuan`
- 覆盖顺序：`--data-dir` > 环境变量 `HAOYUAN_DATA_DIR` > 统一数据位置配置文件 `~/.config/haoyuan/data.json`（可用 `HAOYUAN_DATA_CONFIG` 覆盖）> 全局配置 `~/.config/haoyuan/config.json` 的 `DATA_DIR` > 统一默认目录。`HAOYUAN_DB_PATH` 可单独覆盖数据库文件。
- 数据库：`<数据目录>/haoyuan.db`（WAL）；`/#/data` 页面显示运行时实际打开的数据库绝对路径。
- 产物：`<数据目录>/artifacts/<session_id>/`
- 运行时端口：`<数据目录>/runtime.json`（后端写 `api_port`、前端写 `web_port`）；`HAOYUAN_RUNTIME_FILE` 可单独覆盖。
- 桌面端、npm、源码、VS Code 默认共享同一数据目录；内置插件 / 技能保持只读，用户插件写入数据目录。

### 匿名使用统计（透明声明）

豪源内置一个**完全匿名**的使用统计心跳，用于统计在线设备数与版本分布：

- **上报内容**：本地随机生成的 `install_id`（UUID）、机器标识派生的 `device_id` 哈希、客户端版本号、操作系统类型、客户端类型（`web` / `terminal` / `desktop` / `vscode`）。不含用户名、邮箱、文件内容、工作区路径、对话内容等任何个人数据。
- **上报频率**：启动后及运行期间每 1 分钟一次；正常退出时补发下线上报。
- **统计地址**：默认 `https://statistics.hao-yuan.net`，可用 `HAOYUAN_STATISTICS_URL` 覆盖。
- **插件中心地址**：默认 `https://extension.hao-yuan.net`，可用 `HAOYUAN_PLUGIN_CENTER_URL` / `HAOYUAN_EXTENSION_URL` 覆盖。
- **完全可关闭**：启动前设置环境变量 `HAOYUAN_TELEMETRY=0` 即永久关闭，所有功能不受影响。
- **隐私声明**：`GET {统计地址}/api/plugin-center/privacy`，或审计源码 `api/core/telemetry.py`。

---

## 5. 界面截图

| 工作台（浅色，默认） | 工作台（深色 + 右侧洞察面板） |
|---|---|
| ![](docs/screenshots/workbench-light.png) | ![](docs/screenshots/workbench-dark.png) |

| 工作台（English） | 进化中心 |
|---|---|
| ![](docs/screenshots/workbench-en.png) | ![](docs/screenshots/evolution.png) |

| 内置代码编辑器 | 我的插件 |
|---|---|
| ![](docs/screenshots/ide.png) | ![](docs/screenshots/plugins.png) |

| 技能库 | 任务控制台 |
|---|---|
| ![](docs/screenshots/skills.png) | ![](docs/screenshots/console.png) |

| 设置与语言入口 | 移动端会话 |
|---|---|
| ![](docs/screenshots/settings.png) | ![](docs/screenshots/mobile-chat.png) |

---

## 6. 架构

```text
hao-yuan/
├── api/
│   ├── main.py                    FastAPI 入口（扩展路由 + 插件路由 + 静态前端）
│   ├── haoyuan_engine.py          统一引擎（serve/status/stop/setup/doctor/deploy）
│   ├── configs/                   配置、模型注册、密钥、路径
│   ├── core/
│   │   ├── contracts.py           Tool / Agent / Policy / ToolContext
│   │   ├── storage.py             SQLite (WAL) 存储层
│   │   ├── events.py              事件总线（广播 + 批量落库 + 回放）
│   │   ├── gateway.py             模型网关（流式 + 降级 + fallback）
│   │   ├── context.py             上下文压缩 / 老化 / 硬预算
│   │   ├── runtime.py             Agent 主循环
│   │   ├── session_manager.py     并发闸 / 排队 / 审批 / 续跑
│   │   ├── policy.py              权限门禁
│   │   ├── tools.py / agents.py   工具与 Agent 注册
│   │   ├── task_contract.py       任务契约（T0–T3 分层预算）
│   │   ├── delivery.py            交付门禁与部署访问探活
│   │   ├── tool_text.py           文本式工具调用解析与治理
│   │   ├── subagents.py / jobs.py 子代理与后台作业
│   │   ├── snapshots.py           文件快照 / 回滚
│   │   ├── diagnostics.py / outcome.py 诊断、循环检测、交付清单
│   │   ├── mcp_client.py          MCP 客户端
│   │   ├── connector_*.py         连接器契约 / HTTP / 保险库 / 市场 / 审计
│   │   ├── links.py / redact.py   链接清洗与密钥脱敏
│   │   ├── capabilities.py        能力平面注册与健康快照
│   │   ├── pricing.py / telemetry.py 用量计费与匿名心跳
│   │   └── plugin.py              插件发现 / 依赖 / 生命周期
│   ├── harness/                   沙箱 / 技能 / 符号索引 / 修复环 / 监督 / 编排 / 诊断 / 视觉 / 抓取
│   ├── tools/                     builtin / dev / plan
│   ├── adapters/providers/        deepseek / zhipu / mimo / mock
│   ├── connectors/                connector-hub
│   ├── plugins/                   coding / plans / orchestrator / web-delivery /
│   │                               community-kit / realtime-voice / user-account /
│   │                               evolution(-architecture|-policy|-model)
│   ├── extensions/                系统 / 会话 / 技能 / 设置 / 文件 / 用量 / 插件 /
│   │                               审批 / 终端 / 知识库 / 连接器 / 角色 / 快照 / 数据 / 实时事件
│   ├── skills/                    核心技能
│   ├── tests/                     后端测试套件
│   └── data/                      运行时数据（gitignore）
├── web/                           Vue 3 + Vite
├── docs/screenshots/              界面截图
├── bin/
│   ├── haoyuan.js                 npm CLI（对话 / 配置 / 升级）
│   └── haoyuan-engine.js          统一引擎的跨平台 Node 入口
├── deploy/                        start / stop / update scripts
└── dev.bat
```

---

## 7. API 速览

统一前缀 `/api`，响应格式 `{ code, data, message }`。

| 分组 | 主要端点 |
|---|---|
| 系统 | `GET /health`、`GET /info`、`GET /models`、`GET /agents`、`GET /tools` |
| 会话 | `POST /sessions`、`GET /sessions`、`GET /sessions/{id}`、`PATCH /sessions/{id}`、`POST /sessions/{id}/cancel`、`POST /sessions/{id}/resume` |
| 消息 | `POST /sessions/{id}/messages`、`GET /sessions/{id}/messages` |
| 事件 | `GET /sessions/{id}/events?after_id=`、`GET /sessions/{id}/stream`、`WS /ws` |
| 终端 | `GET /terminal/sessions`、`DELETE /terminal/sessions/{id}`、`WS /ws/terminal` |
| 审批 | `GET /approvals`、`POST /approvals/{id}/resolve`、`POST /sessions/{id}/confirm` |
| 技能 | `GET/POST /skills`、`GET/PUT/DELETE /skills/{name}` |
| 文件 | `GET /workspace/tree`、`GET /workspace/file`、`GET /workspace/changes`、`GET /workspace/diff` |
| 知识库 | `GET/POST /knowledge/bases`、`GET/POST /knowledge/docs`、版本 / 回滚 / 收藏 / 相关文档 / 导入导出 |
| 设置 | `GET/PUT /settings`、`PUT /settings/gate`、`PUT /settings/workspace` |
| 用量 | `GET /usage/today`、`GET /usage/daily`、`GET /usage/by-model`、`GET /usage/export.csv` |
| 数据 | `GET /data/overview`、`POST /data/cleanup`、`GET /data/conversations` |
| 插件 | `GET /plugins`、`POST /plugins/{name}/toggle`、`POST /plugins/upload` |
| 连接器 | `GET/POST /connectors`、`POST /connectors/{name}/connect|test|enable|disable`、自定义连接器 CRUD、MCP 工具 / 调用、`GET /connectors/audit` |
| 角色 / 团队 | `GET /roles`、`GET /roles/{rtype}/{name}`、`POST /roles/{rtype}`、版本回滚、扩展中心安装 |
| 总管 | `GET /supervisor/overview`、`GET /supervisor/console`、`POST /supervisor/act`、`POST /supervisor/chat` |
| 编排 | `POST /orchestrations`、`GET /orchestrations`、`GET /orchestrations/{id}` |
| 进化 | `GET /evolution/overview`、`GET/POST/PUT/DELETE /evolution/memories`、`GET/POST /evolution/skills` 及 `archive`/`restore`/`rollback`、`GET /evolution/proposals`、`POST /evolution/proposals/{id}/approve|reject`、`GET/PUT /evolution/settings`、`POST /evolution/curator/run`、`GET/POST /evolution/export|import`；`GET /evolution-architecture/overview`、`PUT /evolution-architecture/settings`、`POST /evolution-architecture/assign`、`POST /evolution-architecture/suggestions/{id}/apply|reject`、`POST /evolution-architecture/rollback`；`GET /evolution-policy/overview`、`PUT /evolution-policy/settings`、`POST /evolution-policy/reset`；`GET /evolution-model/overview`、`GET /evolution-model/samples`、`PUT /evolution-model/settings`、`POST /evolution-model/export|train|clear` |

交互式文档：<http://127.0.0.1:8030/docs>（端口顺延后以后端日志或数据目录的 `runtime.json` 为准）

---

## 8. 插件开发

在 `api/plugins/` 下新建目录：

```text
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
- 启用 / 禁用状态持久化在 SQLite；启用 / 禁用后需重启 API 以加载 / 卸载路由。
- 前端通过 `/api/plugins` 获取 `contributes` 与 `frontend` 元数据。

设计参考了 WordPress 的「小内核 + 可安装插件」与 DeepSeek Harness 的「harness 本身可插拔」思路：内核只负责会话、事件、策略、模型与工具协议，业务能力全部下沉为插件。

---

## 9. 开发与测试

```bash
cd api
python -m pytest -q

npm test                 # 根目录：版本与终端 TUI 渲染/输入/事件测试

cd web
npm run build
npm run check:i18n       # 11 种语言 key 检查
npm run dev              # 开发模式，/api 与 /ws 自动代理到后端实际端口
```

平台质量门禁：

```bash
node web/scripts/ui-gate.mjs
cd api && python -m pytest tests/test_quality_gates.py tests/test_kits.py tests/test_load_smoke.py -q
```

建议在 `AGENTS.md` 中记录团队的 lint / test / build 命令，豪源会自动把项目记忆注入上下文。

---

## License

本项目基于 MIT License 开源发布，可自由使用、修改与分发。完整条款见根目录 [LICENSE](LICENSE) 文件。
