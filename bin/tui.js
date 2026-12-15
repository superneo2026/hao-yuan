"use strict";

const fs = require("fs");
const os = require("os");
const path = require("path");
const { spawnSync } = require("child_process");
const core = require("./tui-core");

const {
  P,
  TRUECOLOR,
  ansi,
  stripAnsi,
  wcwidth,
  truncateAnsi,
  padAnsi,
  applyBg,
  wrapTokens,
  gradientText,
  renderMarkdown,
  renderStyledLines,
  renderDiffLines,
  diffStats,
  describeToolArgs,
  formatDuration,
  formatTokens,
  shortPath,
  displayTitle,
  inputVisualLines,
  findCursorSegment,
  InputParser,
} = core;

const SPINNER = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"];

const LOGO = ["▄▀█ █ ▄▀█ █▀█ █▄█ █░█ ▄▀█ █▄░█", "█▀█ █ █▀█ █▄█ ░█░ █▄█ █▀█ █░▀█"];

const TIPS = [
  "输入 / 查看命令，Ctrl+P 打开命令面板",
  "Ctrl+X M 切换模型，Ctrl+X N 新建会话",
  "Ctrl+J 或 Shift+Enter 插入多行消息",
  "Ctrl+R 搜索历史，Ctrl+O 展开思考过程",
  "规划步骤会自动显示在右侧栏，Ctrl+B 可切换显示",
  "Esc 中断当前任务，PgUp/PgDn 滚动对话",
  "输入 /sessions 打开最近的会话历史",
];

const ACTIVITY_VERBS = ["思考中", "分析中", "规划中", "组织回答", "推理中", "整理思路"];

function toolMeta(tool) {
  const name = String(tool || "");
  if (/^(read|list_dir|reference|describe_image|project_scan)/.test(name)) {
    return { icon: "▤", color: P.cyan };
  }
  if (/^(grep|glob|search_symbol|repo_map)/.test(name)) {
    return { icon: "⌕", color: P.cyan };
  }
  if (/^(write|edit|apply_patch|multi_edit|delete|move)/.test(name)) {
    return { icon: "✎", color: P.accent2 };
  }
  if (/^(run_shell|git)/.test(name)) {
    return { icon: "▸", color: P.orange };
  }
  if (/plan/.test(name)) {
    return { icon: "◎", color: P.purple };
  }
  if (/^(task|subagent)/.test(name)) {
    return { icon: "◈", color: P.pink };
  }
  if (/^(web_fetch|web_scaffold|web_audit)/.test(name)) {
    return { icon: "↯", color: P.yellow };
  }
  if (/^ask_user/.test(name)) {
    return { icon: "?", color: P.pink };
  }
  return { icon: "•", color: P.accent };
}

function formatContextTokens(value) {
  const number = Number(value || 0);
  if (number >= 1000000) return `${(number / 1000000).toFixed(1)}M`;
  if (number >= 1000) return `${(number / 1000).toFixed(number >= 10000 ? 0 : 1)}k`;
  return String(number);
}

function normalizePlan(raw) {
  let value = raw;
  if (typeof value === "string") {
    try {
      value = JSON.parse(value || "{}");
    } catch {
      value = null;
    }
  }
  if (!value || typeof value !== "object") return null;
  const allowed = new Set(["pending", "doing", "done", "failed", "skipped"]);
  const steps = [];
  for (const item of Array.isArray(value.steps) ? value.steps : []) {
    if (typeof item === "string") {
      const text = item.trim();
      if (text) steps.push({ t: text, s: "pending", note: "" });
      continue;
    }
    if (!item || typeof item !== "object") continue;
    const text = String(item.t || item.text || item.title || "").trim();
    if (!text) continue;
    let status = String(item.s || item.status || "pending").trim().toLowerCase();
    let note = String(item.note || "").trim();
    if (!allowed.has(status)) {
      if (status) note = [status, note].filter(Boolean).join(" | ");
      status = "pending";
    }
    steps.push({ t: text, s: status, note });
  }
  if (!steps.length) return null;
  return {
    title: String(value.title || "执行计划").trim() || "执行计划",
    steps,
    updated_at: value.updated_at || "",
  };
}

const COMMANDS = [
  { id: "new", cmd: "/new", title: "新建会话", desc: "创建一个新的空白会话", shortcut: "Ctrl+X N" },
  { id: "models", cmd: "/models", title: "切换模型", desc: "搜索并选择当前会话使用的模型", shortcut: "Ctrl+X M" },
  { id: "model", cmd: "/model", title: "指定模型", desc: "直接切换模型，如 /model deepseek/deepseek-flash", shortcut: "" },
  { id: "sessions", cmd: "/sessions", title: "切换会话", desc: "打开最近的会话历史并继续对话", shortcut: "Ctrl+X L" },
  { id: "web", cmd: "/web", title: "在浏览器打开", desc: "在网页工作台打开当前会话", shortcut: "" },
  { id: "cancel", cmd: "/cancel", title: "取消当前任务", desc: "停止正在运行的 AI 任务", shortcut: "Esc" },
  { id: "help", cmd: "/help", title: "帮助", desc: "查看快捷键与终端命令", shortcut: "" },
  { id: "update", cmd: "/update", title: "检查更新", desc: "检查并应用豪源更新", shortcut: "" },
  { id: "exit", cmd: "/exit", title: "退出", desc: "退出终端对话", shortcut: "Ctrl+C" },
];

function historyFile() {
  return path.join(os.homedir(), ".haoyuan", "tui-history.json");
}

function loadHistory() {
  try {
    const data = JSON.parse(fs.readFileSync(historyFile(), "utf8"));
    if (!Array.isArray(data)) return [];
    return data.filter((item) => typeof item === "string").slice(-200);
  } catch {
    return [];
  }
}

function saveHistory(history) {
  try {
    const file = historyFile();
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, `${JSON.stringify((history || []).slice(-200), null, 2)}\n`, { mode: 0o600 });
  } catch {
    /* ignore */
  }
}

function detectLocale() {
  const explicit = (process.env.HAOYUAN_LOCALE || "").trim();
  if (explicit) return explicit;
  const raw = (process.env.LC_ALL || process.env.LC_MESSAGES || process.env.LANG || "").toLowerCase();
  if (raw.startsWith("zh_tw") || raw.startsWith("zh-hk") || raw.includes("zh_tw")) return "zh-TW";
  if (raw.startsWith("zh")) return "zh-CN";
  if (raw.startsWith("en")) return "en";
  if (raw.startsWith("ja")) return "ja";
  if (raw.startsWith("ko")) return "ko";
  if (raw.startsWith("de")) return "de";
  if (raw.startsWith("fr")) return "fr";
  if (raw.startsWith("es")) return "es";
  if (raw.startsWith("pt")) return "pt-BR";
  if (raw.startsWith("it")) return "it";
  if (raw.startsWith("pl")) return "pl";
  return "zh-CN";
}

function hashText(value) {
  const text = String(value == null ? "" : value);
  let hash = 5381;
  for (let i = 0; i < text.length; i += 1) {
    hash = ((hash << 5) + hash + text.charCodeAt(i)) | 0;
  }
  return `${text.length}:${hash}`;
}

function oneLine(value) {
  return String(value == null ? "" : value).replace(/\s+/g, " ").trim();
}

function clipText(value, limit) {
  const text = String(value == null ? "" : value);
  if (text.length <= limit) return text;
  return `${text.slice(0, Math.max(0, limit - 1))}…`;
}

function prevBoundary(text, index) {
  if (index <= 0) return 0;
  let i = index - 1;
  const code = text.charCodeAt(i);
  if (code >= 0xdc00 && code <= 0xdfff && i > 0) {
    const high = text.charCodeAt(i - 1);
    if (high >= 0xd800 && high <= 0xdbff) i -= 1;
  }
  return i;
}

function nextBoundary(text, index) {
  if (index >= text.length) return text.length;
  const cp = text.codePointAt(index);
  return index + String.fromCodePoint(cp).length;
}

function prevWordBoundary(text, index) {
  let i = index;
  while (i > 0) {
    const p = prevBoundary(text, i);
    if (!/\s/.test(text.slice(p, i))) break;
    i = p;
  }
  while (i > 0) {
    const p = prevBoundary(text, i);
    if (/\s/.test(text.slice(p, i))) break;
    i = p;
  }
  return i;
}

function nextWordBoundary(text, index) {
  let i = index;
  while (i < text.length) {
    const n = nextBoundary(text, i);
    if (!/\s/.test(text.slice(i, n))) break;
    i = n;
  }
  while (i < text.length) {
    const n = nextBoundary(text, i);
    if (/\s/.test(text.slice(i, n))) break;
    i = n;
  }
  return i;
}

function lineStartAt(text, index) {
  return text.lastIndexOf("\n", index - 1) + 1;
}

function lineEndAt(text, index) {
  const next = text.indexOf("\n", index);
  return next < 0 ? text.length : next;
}

function indexAtDisplayWidth(text, target) {
  let width = 0;
  let index = 0;
  while (index < text.length) {
    const cp = text.codePointAt(index);
    const ch = String.fromCodePoint(cp);
    const cw = core.charWidth(cp);
    if (width + cw > target) break;
    width += cw;
    index += ch.length;
  }
  return index;
}

function moveCursorVertical(text, cursor, direction) {
  if (!text.includes("\n")) return false;
  const start = lineStartAt(text, cursor);
  const end = lineEndAt(text, cursor);
  const column = wcwidth(text.slice(start, cursor));
  if (direction < 0) {
    if (start <= 0) return false;
    const prevEnd = start - 1;
    const prevStart = lineStartAt(text, prevEnd);
    return indexAtDisplayWidth(text.slice(prevStart, prevEnd), column) + prevStart;
  }
  if (end >= text.length) return false;
  const nextStart = end + 1;
  const nextEnd = lineEndAt(text, nextStart);
  return indexAtDisplayWidth(text.slice(nextStart, nextEnd), column) + nextStart;
}

class TuiApp {
  constructor(options) {
    this.opts = options || {};
    this.version = this.opts.version || "0.0.0";
    this.port = this.opts.port || 0;
    this.cwd = this.opts.cwd || process.cwd();
    this.locale = this.opts.locale || detectLocale();
    this.rows = process.stdout.rows || 24;
    this.cols = process.stdout.columns || 80;
    this.history = loadHistory();
    this.historyIndex = -1;
    this.historyDraft = "";
    this.input = { text: "", cursor: 0 };
    this.inputScrollTop = 0;
    this.popupIndex = 0;
    this.spinnerIndex = 0;
    this.spinnerTimer = null;
    this.renderTimer = null;
    this.toastTimer = null;
    this.clipboardRequest = null;
    this.clipboardTimer = null;
    this.streamTimer = null;
    this.cancelTimer = null;
    this.streamAbort = null;
    this.ctrlXUntil = 0;
    this.parser = null;
    this.closing = false;
    this.restored = false;
    this.lastMaxScroll = 0;
    this.welcomeTip = TIPS[Math.floor(Math.random() * TIPS.length)];

    this.state = {
      ready: false,
      sessionId: "",
      sessionTitle: "新会话",
      workspace: this.cwd,
      provider: "",
      modelName: "",
      model: "",
      items: [],
      lastEventId: 0,
      busy: false,
      busyStartedAt: 0,
      approval: null,
      modal: null,
      usage: null,
      scrollOffset: 0,
      toast: null,
      cancelRequested: false,
      showReasoning: false,
      turnStartedAt: 0,
      turnToolCount: 0,
      plan: null,
      planVisible: true,
      turnArtifacts: [],
    };

    this.branchCache = new Map();

    if (this.opts.modelOption) this.state.model = this.opts.modelOption;

    this.onData = (chunk) => {
      if (this.parser) this.parser.feed(chunk);
    };
    this.onResize = () => {
      this.rows = process.stdout.rows || 24;
      this.cols = process.stdout.columns || 80;
      this.render();
    };
    this.onSignal = () => this.shutdown(0);

    this.enterTerminal();
    this.setupInput();
  }

  spinner() {
    return SPINNER[this.spinnerIndex % SPINNER.length];
  }

  currentModelLabel() {
    if (this.state.provider && this.state.modelName) return `${this.state.provider}/${this.state.modelName}`;
    return this.state.model || "…";
  }

  keycap(label) {
    return ansi({ fg: P.bright, bg: P.badgeBg, bold: true }, ` ${label} `);
  }

  keyHints(items) {
    return items
      .map(([key, desc]) => `${this.keycap(key)} ${ansi({ fg: P.muted }, desc)}`)
      .join(ansi({ fg: P.faint }, "  "));
  }

  fitInline(left, right, width) {
    const leftRaw = String(left || "");
    const rightRaw = String(right || "");
    const rightWidth = wcwidth(stripAnsi(rightRaw));
    const maxLeft = Math.max(1, width - rightWidth - 1);
    const leftWidth = wcwidth(stripAnsi(leftRaw));
    if (!rightRaw) return truncateAnsi(leftRaw, width, width > 2 ? "…" : "");
    if (leftWidth + rightWidth + 1 <= width) {
      return `${leftRaw}${" ".repeat(width - leftWidth - rightWidth)}${rightRaw}`;
    }
    const clippedLeft = truncateAnsi(leftRaw, maxLeft, maxLeft > 2 ? "…" : "");
    const clippedWidth = wcwidth(stripAnsi(clippedLeft));
    const clippedRight =
      rightWidth > width ? truncateAnsi(rightRaw, width, "…") : rightRaw;
    const clippedRightWidth = wcwidth(stripAnsi(clippedRight));
    return `${clippedLeft}${" ".repeat(Math.max(1, width - clippedWidth - clippedRightWidth))}${clippedRight}`;
  }

  usageIndicator() {
    const usage = this.state.usage;
    if (!usage || typeof usage !== "object") return "";
    const source =
      usage.session_total && typeof usage.session_total === "object"
        ? usage.session_total
        : usage;
    const context = Number(source.context_tokens || source.context || source.prompt || 0);
    const cost = Number(source.cost != null ? source.cost : source.cost_est || 0);
    if (!context && !cost) return "";
    const parts = [];
    if (context > 0) {
      const ratio = Math.max(0, Math.min(1, context / 200000));
      const cells = 8;
      const filled = Math.max(ratio > 0 ? 1 : 0, Math.round(ratio * cells));
      const color = ratio < 0.5 ? P.green : ratio < 0.8 ? P.yellow : P.red;
      const bar =
        ansi({ fg: color }, "▰".repeat(filled)) +
        ansi({ fg: P.faint }, "▱".repeat(Math.max(0, cells - filled)));
      parts.push(`${bar} ${ansi({ fg: P.muted }, formatContextTokens(context))}`);
    }
    if (cost > 0) {
      const formatted =
        cost < 0.01
          ? cost.toFixed(5).replace(/0+$/, "").replace(/\.$/, "")
          : cost.toFixed(3);
      parts.push(ansi({ fg: P.muted }, `$${formatted}`));
    }
    return parts.join(ansi({ fg: P.faint }, "  "));
  }

  activityLabel() {
    if (this.state.cancelRequested) return "正在取消";
    if (this.state.approval) return "等待确认";
    const running = [...this.state.items]
      .reverse()
      .find((item) => item.type === "tool" && item.status === "running");
    if (running) return `执行 ${running.tool}`;
    const last = this.state.items[this.state.items.length - 1];
    if (this.state.busy) {
      if (last && last.type === "assistant") {
        if (last.content && last.content.trim()) return "生成回答";
        if (last.reasoning && last.reasoning.trim()) return "深度思考";
      }
      if (last && last.type === "user") {
        return ACTIVITY_VERBS[Math.floor(this.spinnerIndex / 8) % ACTIVITY_VERBS.length];
      }
    }
    return "处理中";
  }

  planStats() {
    const steps = (this.state.plan && this.state.plan.steps) || [];
    const total = steps.length;
    const done = steps.filter((step) => step.s === "done").length;
    const failed = steps.some((step) => step.s === "failed");
    const doing = steps.some((step) => step.s === "doing");
    const pending = steps.some((step) => step.s === "pending");
    let phase = "已完成";
    let color = P.green;
    if (doing) {
      phase = "执行中";
      color = P.accent2;
    } else if (pending) {
      phase = "待执行";
      color = P.yellow;
    } else if (failed) {
      phase = "有失败项";
      color = P.red;
    }
    return { total, done, failed, doing, pending, phase, color, percent: total ? Math.round((done / total) * 100) : 0 };
  }

  sidebarWidthFor(width) {
    const steps = (this.state.plan && this.state.plan.steps) || [];
    if (!steps.length || this.state.planVisible === false || width < 108) return 0;
    return Math.max(28, Math.min(38, Math.floor(width * 0.28)));
  }

  gitBranch(dir) {
    const target = String(dir || this.cwd || "");
    if (!target) return "";
    if (this.branchCache.has(target)) return this.branchCache.get(target);
    let branch = "";
    try {
      const result = spawnSync("git", ["-C", target, "rev-parse", "--abbrev-ref", "HEAD"], {
        encoding: "utf8",
        timeout: 800,
        stdio: ["ignore", "pipe", "ignore"],
      });
      if (result && result.status === 0) branch = String(result.stdout || "").trim();
      if (branch === "HEAD") branch = "";
    } catch {
      branch = "";
    }
    this.branchCache.set(target, branch);
    return branch;
  }

  enterTerminal() {
    process.stdout.write(
      "\x1b[?9l\x1b[?1000l\x1b[?1002l\x1b[?1003l\x1b[?1004l\x1b[?1005l\x1b[?1006l\x1b[?1015l" +
        "\x1b[>1u" +
        "\x1b[?1000h\x1b[?1006h" +
        "\x1b[?1049h\x1b[?25l\x1b[?2004h\x1b[2J\x1b[H"
    );
    process.stdout.on("resize", this.onResize);
    process.on("SIGTERM", this.onSignal);
  }

  setupInput() {
    try {
      process.stdin.setEncoding("utf8");
      if (process.stdin.isTTY && typeof process.stdin.setRawMode === "function") process.stdin.setRawMode(true);
      process.stdin.resume();
      this.parser = new InputParser((key) => this.onKey(key));
      process.stdin.on("data", this.onData);
    } catch {
      /* ignore */
    }
  }

  restoreTerminal() {
    if (this.restored) return;
    this.restored = true;
    try {
      if (this.parser) this.parser.dispose();
      if (process.stdin && this.onData) process.stdin.removeListener("data", this.onData);
      if (process.stdout && this.onResize) process.stdout.removeListener("resize", this.onResize);
      process.removeListener("SIGTERM", this.onSignal);
      if (process.stdin.isTTY && typeof process.stdin.setRawMode === "function") process.stdin.setRawMode(false);
      process.stdin.pause();
    } catch {
      /* ignore */
    }
    process.stdout.write(
      "\x1b[<u" +
        "\x1b[?9l\x1b[?1000l\x1b[?1002l\x1b[?1003l\x1b[?1004l\x1b[?1005l\x1b[?1006l\x1b[?1015l" +
        "\x1b[?2004l\x1b[?25h\x1b[0m\x1b[?1049l"
    );
  }

  async start() {
    this.spinnerTimer = setInterval(() => {
      if (this.state.busy || (this.state.modal && this.state.modal.loading)) {
        this.spinnerIndex = (this.spinnerIndex + 1) % SPINNER.length;
        this.scheduleRender();
      }
    }, 100);
    this.render();
    this.donePromise = new Promise((resolve) => {
      this.resolveDone = resolve;
    });
    try {
      await this.newSession(this.opts.modelOption || "", true);
      this.state.ready = true;
    } catch (err) {
      this.state.ready = true;
      this.addError(`无法创建会话: ${err.message || err}`);
    }
    this.render();
    return this.donePromise;
  }

  runAction(fn) {
    Promise.resolve()
      .then(fn)
      .catch((err) => this.addError(err && err.message ? err.message : String(err)));
  }

  shutdown(code = 0) {
    if (this.closing) return;
    this.closing = true;
    this.closeStream();
    if (this.spinnerTimer) clearInterval(this.spinnerTimer);
    if (this.renderTimer) clearTimeout(this.renderTimer);
    if (this.toastTimer) clearTimeout(this.toastTimer);
    if (this.cancelTimer) clearTimeout(this.cancelTimer);
    if (this.clipboardTimer) clearTimeout(this.clipboardTimer);
    this.clipboardRequest = null;
    saveHistory(this.history);
    const alreadyRestored = this.restored;
    this.restoreTerminal();
    if (!alreadyRestored) {
      try {
        if (this.opts.stopServer) this.opts.stopServer();
      } catch {
        /* ignore */
      }
    }
    if (this.resolveDone) this.resolveDone(code);
  }

  async exitForUpdate() {
    if (this.closing) return;
    this.closing = true;
    this.closeStream();
    if (this.spinnerTimer) clearInterval(this.spinnerTimer);
    if (this.renderTimer) clearTimeout(this.renderTimer);
    if (this.clipboardTimer) clearTimeout(this.clipboardTimer);
    this.clipboardRequest = null;
    saveHistory(this.history);
    this.restoreTerminal();
    let code = 0;
    try {
      if (this.opts.applyUpdate) {
        const ok = await this.opts.applyUpdate();
        code = ok === false ? 1 : 0;
      }
    } catch {
      code = 1;
    }
    if (this.resolveDone) this.resolveDone(code);
  }

  closeStream() {
    if (this.streamTimer) {
      clearTimeout(this.streamTimer);
      this.streamTimer = null;
    }
    if (this.streamAbort) {
      try {
        this.streamAbort.abort();
      } catch {
        /* ignore */
      }
      this.streamAbort = null;
    }
  }

  scheduleRender() {
    if (this.closing || this.renderTimer) return;
    this.renderTimer = setTimeout(() => {
      this.renderTimer = null;
      this.render();
    }, 30);
  }

  toast(message, ms = 2200) {
    this.state.toast = message;
    if (this.toastTimer) clearTimeout(this.toastTimer);
    this.toastTimer = setTimeout(() => {
      this.toastTimer = null;
      this.state.toast = null;
      this.scheduleRender();
    }, ms);
    this.scheduleRender();
  }

  addError(message) {
    const text = String(message || "未知错误");
    const items = this.state.items;
    const last = items[items.length - 1];
    if (!(last && last.type === "error" && last.content === text)) {
      items.push({ type: "error", content: text });
      if (this.state.scrollOffset > 0) this.state.scrollOffset = 0;
    }
    this.scheduleRender();
  }

  addSystem(content) {
    const text = String(content || "").trim();
    if (!text) return;
    this.state.items.push({ type: "system", content: text });
    if (this.state.scrollOffset > 0) this.state.scrollOffset = 0;
    this.scheduleRender();
  }

  addTurnArtifact(path, title = "", kind = "plan") {
    const value = String(path || "").trim();
    if (!value) return;
    if (!Array.isArray(this.state.turnArtifacts)) this.state.turnArtifacts = [];
    if (this.state.turnArtifacts.some((item) => item.path === value)) return;
    this.state.turnArtifacts.push({ path: value, title: String(title || "").trim(), kind: kind || "plan" });
  }

  clearInput() {
    this.input = { text: "", cursor: 0 };
    this.inputScrollTop = 0;
    this.popupIndex = 0;
  }

  insertText(text) {
    if (!text) return;
    const changed = this.applyEdit(this.input, { name: "paste", text }, true);
    if (changed) this.afterInputChange();
  }

  readSystemClipboard() {
    const candidates =
      process.platform === "win32"
        ? [
            [
              "powershell.exe",
              [
                "-NoProfile",
                "-Command",
                "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-Clipboard -Raw",
              ],
            ],
          ]
        : process.platform === "darwin"
          ? [["pbpaste", []]]
          : [
              ["wl-paste", ["--no-newline"]],
              ["xclip", ["-selection", "clipboard", "-o"]],
              ["xsel", ["--clipboard", "--output"]],
              ["termux-clipboard-get", []],
            ];
    for (const [cmd, args] of candidates) {
      try {
        const result = spawnSync(cmd, args, {
          encoding: "utf8",
          timeout: 1200,
          stdio: ["ignore", "pipe", "ignore"],
          windowsHide: true,
        });
        if (result && result.status === 0 && !result.error) {
          const text = String(result.stdout || "")
            .replace(/\r\n?/g, "\n")
            .replace(/\n+$/, "");
          if (text) return text;
        }
      } catch {
        /* try next provider */
      }
    }
    return "";
  }

  pasteIntoField(field, allowNewlines, after) {
    if (!field) return false;
    const changed = this.applyEdit(field, { name: "paste", text: this._clipboardText || "" }, allowNewlines);
    if (!changed) return false;
    if (after) after();
    return true;
  }

  pasteTarget() {
    const modal = this.state.modal;
    if (modal) {
      if (modal.type === "question") {
        if (modal.focus !== "input") {
          if (!modal.allowFreeText) return null;
          modal.focus = "input";
          if (!modal.input) modal.input = { text: "", cursor: 0 };
          this.render();
        }
        return {
          field: modal.input,
          allowNewlines: false,
          after: () => this.render(),
        };
      }
      if (["models", "sessions", "commands", "history"].includes(modal.type)) {
        return {
          field: modal.field,
          allowNewlines: false,
          after: () => {
            this.updateListModal(modal);
            this.render();
          },
        };
      }
      return null;
    }
    return {
      field: this.input,
      allowNewlines: true,
      after: () => this.afterInputChange(),
    };
  }

  applyClipboardText(target, text) {
    if (!target || !target.field) return false;
    this._clipboardText = String(text || "")
      .replace(/\r\n?/g, "\n")
      .replace(/\n+$/, "");
    try {
      return this.pasteIntoField(target.field, target.allowNewlines, target.after);
    } finally {
      this._clipboardText = "";
    }
  }

  pasteFromClipboard(target) {
    if (!target) {
      this.toast("当前界面不支持粘贴");
      return false;
    }
    const text = this.readSystemClipboard();
    if (text) {
      this.applyClipboardText(target, text);
      return true;
    }
    const request = { ...target };
    this.clipboardRequest = request;
    if (this.clipboardTimer) clearTimeout(this.clipboardTimer);
    try {
      process.stdout.write("\x1b]52;c;?\x07");
    } catch {
      /* ignore */
    }
    this.clipboardTimer = setTimeout(() => {
      this.clipboardTimer = null;
      if (this.clipboardRequest === request) {
        this.clipboardRequest = null;
        this.toast("无法读取剪贴板，请使用 Ctrl+Shift+V 或终端粘贴快捷键", 3600);
      }
    }, 700);
    return false;
  }

  handleClipboardResponse(text) {
    const request = this.clipboardRequest;
    if (!request) return;
    this.clipboardRequest = null;
    if (this.clipboardTimer) {
      clearTimeout(this.clipboardTimer);
      this.clipboardTimer = null;
    }
    this.applyClipboardText(request, text);
  }

  afterInputChange() {
    this.popupIndex = 0;
    this.render();
  }

  applyEdit(field, key, allowNewlines) {
    const text = field.text || "";
    let cursor = field.cursor == null ? text.length : field.cursor;
    cursor = Math.max(0, Math.min(text.length, cursor));
    const name = key.name;

    if (name === "text" || name === "paste" || (name === "char" && !key.alt)) {
      let insert = String(key.text || "");
      insert = insert
        .replace(/\r\n?/g, "\n")
        .replace(/\t/g, "  ")
        .replace(/[\x00-\x08\x0b\x0c\x0e-\x1f]/g, "");
      if (!allowNewlines) insert = insert.replace(/\n/g, " ");
      if (!insert) return false;
      field.text = text.slice(0, cursor) + insert + text.slice(cursor);
      field.cursor = cursor + insert.length;
      return true;
    }

    if (name === "backspace") {
      if (cursor <= 0) return false;
      const start = prevBoundary(text, cursor);
      field.text = text.slice(0, start) + text.slice(cursor);
      field.cursor = start;
      return true;
    }
    if (name === "delete") {
      if (cursor >= text.length) return false;
      const end = nextBoundary(text, cursor);
      field.text = text.slice(0, cursor) + text.slice(end);
      field.cursor = cursor;
      return true;
    }
    if (name === "deleteWord" || name === "ctrl+w") {
      if (cursor <= 0) return false;
      const start = prevWordBoundary(text, cursor);
      field.text = text.slice(0, start) + text.slice(cursor);
      field.cursor = start;
      return true;
    }
    if (name === "left") {
      field.cursor = key.ctrl ? prevWordBoundary(text, cursor) : prevBoundary(text, cursor);
      return false;
    }
    if (name === "right") {
      field.cursor = key.ctrl ? nextWordBoundary(text, cursor) : nextBoundary(text, cursor);
      return false;
    }
    if (name === "home" || name === "ctrl+a") {
      field.cursor = allowNewlines ? lineStartAt(text, cursor) : 0;
      return false;
    }
    if (name === "end" || name === "ctrl+e") {
      field.cursor = allowNewlines ? lineEndAt(text, cursor) : text.length;
      return false;
    }
    if (name === "ctrl+u") {
      const start = allowNewlines ? lineStartAt(text, cursor) : 0;
      if (start === cursor) return false;
      field.text = text.slice(0, start) + text.slice(cursor);
      field.cursor = start;
      return true;
    }
    if (name === "ctrl+k") {
      const end = allowNewlines ? lineEndAt(text, cursor) : text.length;
      if (end === cursor) return false;
      field.text = text.slice(0, cursor) + text.slice(end);
      field.cursor = cursor;
      return true;
    }
    if (name === "ctrl+d") {
      if (cursor >= text.length) return false;
      const end = nextBoundary(text, cursor);
      field.text = text.slice(0, cursor) + text.slice(end);
      field.cursor = cursor;
      return true;
    }
    return false;
  }

  buildModelOptions(providers) {
    const options = [
      { provider: "mock", model: "mock-deterministic", configured: true, default: false, mock: true },
    ];
    for (const provider of providers || []) {
      for (const model of provider.models || []) {
        options.push({
          provider: provider.provider,
          model,
          configured: !!provider.configured,
          default: model === provider.default_model,
          mock: provider.provider === "mock",
        });
      }
    }
    return options;
  }

  updateListModal(modal) {
    const query = (modal.field && modal.field.text ? modal.field.text : "").trim().toLowerCase();
    const items = modal.items || [];
    modal.filtered = !query
      ? items.slice()
      : items.filter((item) => String(item.searchText || item.label || "").toLowerCase().includes(query));
    if (modal.selected >= modal.filtered.length) modal.selected = Math.max(0, modal.filtered.length - 1);
    if (modal.selected < 0) modal.selected = 0;
    modal.scrollTop = 0;
  }

  async newSession(modelOption, initial = false) {
    if (!initial && this.state.busy && this.state.sessionId) {
      try {
        await this.opts.apiJson("POST", `/api/sessions/${encodeURIComponent(this.state.sessionId)}/cancel`, {});
      } catch {
        /* ignore */
      }
    }
    this.closeStream();
    if (this.cancelTimer) {
      clearTimeout(this.cancelTimer);
      this.cancelTimer = null;
    }
    if (this.opts.checkUpdate) {
      // no-op: keeps injected API symmetrical
    }
    const body = { kind: "auto", workspace: this.cwd };
    const wanted = String(modelOption || "").trim();
    if (wanted) {
      const slash = wanted.indexOf("/");
      if (slash > 0) {
        body.provider = wanted.slice(0, slash);
        body.model = wanted.slice(slash + 1);
      } else {
        body.model = wanted;
      }
    }
    const data = await this.opts.apiJson("POST", "/api/sessions", body);
    this.state.sessionId = data.id || "";
    this.state.sessionTitle = data.title || "新会话";
    this.state.workspace = data.workspace || this.cwd;
    this.state.provider = data.provider || "mock";
    this.state.modelName = data.model || "auto";
    this.state.model = `${this.state.provider}/${this.state.modelName}`;
    this.state.lastEventId = 0;
    this.state.items = [];
    this.state.approval = null;
    this.state.modal = null;
    this.state.usage = null;
    this.state.busy = ["running", "queued", "waiting_input"].includes(String(data.status || "").toLowerCase());
    this.state.busyStartedAt = this.state.busy ? Date.now() : 0;
    this.state.cancelRequested = false;
    this.state.turnStartedAt = 0;
    this.state.turnToolCount = 0;
    this.state.plan = null;
    this.state.turnArtifacts = [];
    this.state.scrollOffset = 0;
    return data;
  }

  messagesToItems(rows) {
    const items = [];
    for (const row of rows || []) {
      const role = String(row.role || "");
      if (role === "user") {
        items.push({ type: "user", msgId: row.id || "", content: row.content || "", pending: false });
      } else if (role === "assistant") {
        if ((row.content || "").trim() || (row.reasoning || "").trim()) {
          items.push({
            type: "assistant",
            msgId: row.id || "",
            content: row.content || "",
            reasoning: row.reasoning || "",
            streaming: false,
            saved: true,
          });
        }
      } else if (role === "tool") {
        let args = {};
        try {
          args = JSON.parse(row.tool_args || "{}");
        } catch {
          args = {};
        }
        let ok = true;
        let summary = "";
        let error = "";
        try {
          const parsed = JSON.parse(row.content || "");
          if (parsed && typeof parsed === "object") {
            ok = parsed.ok !== false;
            summary = typeof parsed.summary === "string" ? parsed.summary : "";
            error = typeof parsed.error === "string" ? parsed.error : "";
            if (!summary && typeof parsed.result === "string") summary = parsed.result.slice(0, 160);
          }
        } catch {
          summary = String(row.content || "").slice(0, 160);
        }
        items.push({
          type: "tool",
          callId: row.tool_call_id || "",
          tool: row.tool_name || "tool",
          args,
          status: ok ? "done" : "error",
          ok,
          summary,
          error,
          ms: null,
        });
      }
    }
    return items;
  }

  async switchSession(sessionId) {
    if (!sessionId) return;
    this.closeStream();
    if (this.cancelTimer) {
      clearTimeout(this.cancelTimer);
      this.cancelTimer = null;
    }
    const detail = await this.opts.apiJson("GET", `/api/sessions/${encodeURIComponent(sessionId)}`);
    const session = (detail && detail.session) || {};
    const messages = await this.opts.apiJson("GET", `/api/sessions/${encodeURIComponent(sessionId)}/messages`);
    this.state.sessionId = session.id || sessionId;
    this.state.sessionTitle = session.title || "新会话";
    this.state.workspace = session.workspace || this.cwd;
    this.state.provider = session.provider || "mock";
    this.state.modelName = session.model || "auto";
    this.state.model = `${this.state.provider}/${this.state.modelName}`;
    this.state.lastEventId = Number(session.last_event_id || 0);
    this.state.items = this.messagesToItems(Array.isArray(messages) ? messages : []);
    this.state.plan = normalizePlan(session.plan);
    this.state.usage = {
      session_total: {
        context_tokens: 0,
        cost: 0,
      },
    };
    this.state.approval = session.pending || null;
    this.state.modal = null;
    this.state.scrollOffset = 0;
    this.state.cancelRequested = false;
    this.state.busy = !!(
      session.active ||
      ["running", "queued", "waiting_input"].includes(String(session.status || "").toLowerCase()) ||
      session.pending
    );
    this.state.busyStartedAt = this.state.busy ? Date.now() : 0;
    this.state.turnStartedAt = 0;
    this.state.turnToolCount = 0;
    this.state.turnArtifacts = [];
    if (session.pending && session.pending.approval_id) {
      if (session.pending.tool === "ask_user") this.showQuestionModal(session.pending);
      else this.showApprovalModal(session.pending);
    }
    if (this.state.busy) this.openStream();
    this.render();
  }

  async setModelOption(option) {
    if (!option) return;
    await this.opts.apiJson("PATCH", `/api/sessions/${encodeURIComponent(this.state.sessionId)}`, {
      provider: option.provider,
      model: option.model,
    });
    this.state.provider = option.provider;
    this.state.modelName = option.model;
    this.state.model = `${option.provider}/${option.model}`;
    this.toast(`已切换模型 → ${option.provider}/${option.model}`);
    this.render();
  }

  async setModelByLabel(label) {
    const data = await this.opts.apiJson("GET", "/api/models");
    const options = this.buildModelOptions(data && data.providers);
    const wanted = String(label || "").trim();
    const slash = wanted.indexOf("/");
    const found = options.find((opt) =>
      slash > 0 ? `${opt.provider}/${opt.model}` === wanted : opt.model === wanted
    );
    if (!found) throw new Error(`未知模型: ${wanted}（/models 查看可用列表）`);
    await this.setModelOption(found);
  }

  async sendMessage(content) {
    const sessionId = this.state.sessionId;
    if (!sessionId) throw new Error("会话尚未就绪");
    const alreadyBusy = this.state.busy;
    const item = { type: "user", msgId: "", content, pending: true };
    this.state.items.push(item);
    this.state.scrollOffset = 0;
    this.state.busy = true;
    if (!alreadyBusy || !this.state.busyStartedAt) this.state.busyStartedAt = Date.now();
    if (!alreadyBusy) {
      this.state.turnStartedAt = Date.now();
      this.state.turnToolCount = 0;
      this.state.turnArtifacts = [];
      const planSteps = (this.state.plan && this.state.plan.steps) || [];
      if (planSteps.length && planSteps.every((step) => ["done", "failed", "skipped"].includes(step.s))) {
        this.state.plan = null;
      }
    }
    this.state.cancelRequested = false;
    this.addHistory(content);
    this.render();
    try {
      const data = await this.opts.apiJson("POST", `/api/sessions/${encodeURIComponent(sessionId)}/messages`, {
        content,
        locale: this.locale,
      });
      if (data && data.msg_id) item.msgId = data.msg_id;
      item.pending = false;
      if (this.state.sessionId === sessionId) this.openStream();
    } catch (err) {
      item.pending = false;
      item.error = err.message || String(err);
      if (!alreadyBusy) {
        this.state.busy = false;
        this.state.busyStartedAt = 0;
      }
      this.addError(`发送失败: ${err.message || err}`);
      this.render();
    }
  }

  async cancelRun() {
    if (!this.state.sessionId) return;
    this.state.cancelRequested = true;
    this.render();
    try {
      const data = await this.opts.apiJson("POST", `/api/sessions/${encodeURIComponent(this.state.sessionId)}/cancel`, {});
      if (!data || !data.cancelled) {
        this.state.busy = false;
        this.state.busyStartedAt = 0;
        this.state.cancelRequested = false;
        for (const item of this.state.items) {
          if (item.type === "assistant" && item.streaming) item.streaming = false;
        }
        this.render();
        return;
      }
      this.openStream();
      if (this.cancelTimer) clearTimeout(this.cancelTimer);
      this.cancelTimer = setTimeout(() => {
        this.cancelTimer = null;
        if (this.state.busy && this.state.cancelRequested) {
          this.state.busy = false;
          this.state.busyStartedAt = 0;
          this.state.cancelRequested = false;
          this.render();
        }
      }, 5000);
    } catch (err) {
      this.state.cancelRequested = false;
      this.addError(`取消失败: ${err.message || err}`);
      this.render();
    }
  }

  addHistory(content) {
    const text = String(content || "").trim();
    if (!text) return;
    if (this.history[this.history.length - 1] === text) return;
    this.history.push(text);
    if (this.history.length > 200) this.history = this.history.slice(-200);
    this.historyIndex = -1;
    this.historyDraft = "";
  }

  navigateHistory(direction) {
    if (!this.history.length) return;
    if (direction < 0) {
      if (this.historyIndex === -1) {
        this.historyDraft = this.input.text;
        this.historyIndex = this.history.length - 1;
      } else {
        this.historyIndex = Math.max(0, this.historyIndex - 1);
      }
      const value = this.history[this.historyIndex] || "";
      this.input = { text: value, cursor: value.length };
    } else {
      if (this.historyIndex === -1) return;
      if (this.historyIndex >= this.history.length - 1) {
        this.historyIndex = -1;
        const draft = this.historyDraft || "";
        this.input = { text: draft, cursor: draft.length };
      } else {
        this.historyIndex += 1;
        const value = this.history[this.historyIndex] || "";
        this.input = { text: value, cursor: value.length };
      }
    }
    this.inputScrollTop = 0;
    this.popupIndex = 0;
    this.render();
  }

  getCommandPopup() {
    if (this.state.modal) return null;
    const text = this.input.text;
    if (!text.startsWith("/") || /[\s\n]/.test(text)) return null;
    const query = text.toLowerCase();
    const items = COMMANDS.filter((item) => item.cmd.startsWith(query) || item.id.startsWith(query.slice(1)));
    if (!items.length) return null;
    const index = Math.min(this.popupIndex, items.length - 1);
    this.popupIndex = index;
    return { items, index };
  }

  acceptCommandPopup() {
    const popup = this.getCommandPopup();
    if (!popup) return;
    const chosen = popup.items[popup.index];
    this.clearInput();
    this.runCommand(chosen ? chosen.cmd : "");
  }

  async exitTerminal() {
    this.clearInput();
    if (this.state.busy && this.state.sessionId && this.opts && this.opts.apiJson) {
      try {
        await Promise.race([
          Promise.resolve(
            this.opts.apiJson("POST", `/api/sessions/${encodeURIComponent(this.state.sessionId)}/cancel`, {})
          ).catch(() => {}),
          new Promise((resolve) => setTimeout(resolve, 1200)),
        ]);
      } catch {
        /* ignore cancel failure while exiting */
      }
    }
    this.shutdown(0);
  }

  async submitInput() {
    const raw = this.input.text;
    const text = raw.trim();
    if (!text) return;
    if (/^(exit|quit)$/i.test(text)) {
      await this.exitTerminal();
      return;
    }
    if (text.startsWith("/")) {
      this.clearInput();
      await this.runCommand(text);
      return;
    }
    this.clearInput();
    this.addHistory(text);
    await this.sendMessage(text);
  }

  runCommand(text) {
    return this.executeCommand(text).catch((err) => {
      this.addError(err && err.message ? err.message : String(err));
    });
  }

  async executeCommand(raw) {
    const text = String(raw || "").trim();
    if (!text.startsWith("/")) return;
    const parts = text.split(/\s+/, 2);
    const cmd = parts[0].toLowerCase();
    const arg = (parts[1] || "").trim();
    if (cmd === "/exit" || cmd === "/quit") {
      await this.exitTerminal();
      return;
    }
    if (cmd === "/help") {
      this.openHelpModal();
      return;
    }
    if (cmd === "/new") {
      await this.newSession("", false);
      this.render();
      return;
    }
    if (cmd === "/models") {
      if (arg) await this.setModelByLabel(arg);
      else this.openModelsModal();
      return;
    }
    if (cmd === "/model") {
      if (arg) await this.setModelByLabel(arg);
      else this.openModelsModal();
      return;
    }
    if (cmd === "/sessions") {
      this.openSessionsModal();
      return;
    }
    if (cmd === "/web") {
      const url = `http://127.0.0.1:${this.port}/#/s/${this.state.sessionId}`;
      if (this.opts.openBrowser) this.opts.openBrowser(url);
      this.toast(`已在浏览器打开 ${url}`);
      return;
    }
    if (cmd === "/cancel") {
      await this.cancelRun();
      return;
    }
    if (cmd === "/update") {
      await this.runUpdateCommand();
      return;
    }
    this.addError(`未知命令: ${cmd}（/help 查看帮助）`);
  }

  async runUpdateCommand() {
    if (!this.opts.checkUpdate) {
      throw new Error("当前环境不支持检查更新");
    }
    const info = await this.opts.checkUpdate();
    if (!info) throw new Error("检查更新失败，请稍后重试");
    if (!info.available) {
      this.toast(`当前已是最新版本 v${(info.current && info.current.version) || this.version}`);
      return;
    }
    const latest = (info.latest && info.latest.version) || "新版本";
    this.state.modal = {
      type: "confirm",
      title: "发现新版本",
      message: `发现 ${latest}，是否现在更新？更新后终端会断开，服务将自动重启。`,
      options: ["立即更新", "暂不更新"],
      selected: 0,
      onConfirm: (index) => {
        if (index === 0) this.exitForUpdate();
      },
    };
    this.render();
  }

  openCommandPalette() {
    const modal = {
      type: "commands",
      title: "命令",
      field: { text: "", cursor: 0 },
      items: COMMANDS.map((item) => ({
        ...item,
        label: `${item.cmd} ${item.title}`,
        searchText: `${item.cmd} ${item.title} ${item.desc} ${item.id}`,
      })),
      filtered: [],
      selected: 0,
      scrollTop: 0,
      onSelect: (item) => this.runCommand(item.cmd),
    };
    this.updateListModal(modal);
    this.state.modal = modal;
    this.render();
  }

  openHistorySearch() {
    const items = [...this.history]
      .reverse()
      .map((text, index) => ({
        id: `h${index}`,
        text,
        label: oneLine(text),
        searchText: text,
      }));
    const modal = {
      type: "history",
      title: "搜索历史消息",
      field: { text: "", cursor: 0 },
      items,
      filtered: [],
      selected: 0,
      scrollTop: 0,
      onSelect: (item) => {
        this.input = { text: item.text, cursor: item.text.length };
        this.inputScrollTop = 0;
        this.popupIndex = 0;
        this.render();
      },
    };
    this.updateListModal(modal);
    this.state.modal = modal;
    this.render();
  }

  async openModelsModal() {
    const modal = {
      type: "models",
      title: "选择模型",
      field: { text: "", cursor: 0 },
      items: [],
      filtered: [],
      selected: 0,
      scrollTop: 0,
      loading: true,
      onSelect: (item) => this.setModelOption(item),
    };
    this.state.modal = modal;
    this.render();
    try {
      const data = await this.opts.apiJson("GET", "/api/models");
      const options = this.buildModelOptions(data && data.providers).map((option) => ({
        ...option,
        label: `${option.provider}/${option.model}`,
        searchText: `${option.provider}/${option.model} ${option.provider} ${option.model}`,
      }));
      modal.items = options;
      const current = this.currentModelLabel();
      const index = options.findIndex((option) => option.label === current);
      modal.selected = index >= 0 ? index : 0;
      modal.loading = false;
      this.updateListModal(modal);
      modal.selected = index >= 0 ? Math.min(index, Math.max(0, modal.filtered.length - 1)) : 0;
    } catch (err) {
      modal.loading = false;
      modal.error = err.message || String(err);
    }
    if (this.state.modal === modal) this.render();
  }

  async openSessionsModal() {
    const modal = {
      type: "sessions",
      title: "切换会话",
      field: { text: "", cursor: 0 },
      items: [],
      filtered: [],
      selected: 0,
      scrollTop: 0,
      loading: true,
      onSelect: (item) => this.switchSession(item.id),
    };
    this.state.modal = modal;
    this.render();
    try {
      const data = await this.opts.apiJson("GET", "/api/sessions?include_hidden=false");
      const sessions = (Array.isArray(data) ? data : [])
        .filter((item) => item && item.id && !item.hidden)
        .sort((a, b) => String(b.updated_at || "").localeCompare(String(a.updated_at || "")));
      const items = sessions.map((session) => ({
        ...session,
        label: `${displayTitle(session.title) || session.first_question || session.id}`,
        searchText: `${session.title || ""} ${session.first_question || ""} ${session.id}`,
      }));
      modal.items = items;
      const currentIndex = items.findIndex((item) => item.id === this.state.sessionId);
      modal.selected = currentIndex >= 0 ? currentIndex : 0;
      modal.loading = false;
      this.updateListModal(modal);
      modal.selected = currentIndex >= 0 ? Math.min(currentIndex, Math.max(0, modal.filtered.length - 1)) : 0;
    } catch (err) {
      modal.loading = false;
      modal.error = err.message || String(err);
    }
    if (this.state.modal === modal) this.render();
  }

  openHelpModal() {
    this.state.modal = {
      type: "help",
      title: "快捷键与命令",
      scrollTop: 0,
    };
    this.render();
  }

  showApprovalModal(payload) {
    this.state.modal = {
      type: "approval",
      payload: payload || {},
      selected: 0,
      submitting: false,
    };
    this.render();
  }

  showQuestionModal(payload) {
    const args = (payload && payload.args) || {};
    const userOptions = Array.isArray(args.options)
      ? args.options.map((item) => String(item)).filter((item) => item.trim())
      : [];
    const allowFree = args.allow_free_text !== false;
    const options = userOptions.map((option) => ({ id: "option", value: option, label: option }));
    if (allowFree) options.push({ id: "custom", label: "输入自定义回答…" });
    options.push({ id: "skip", label: "跳过，让 AI 自行判断" });
    this.state.modal = {
      type: "question",
      payload: payload || {},
      options,
      filtered: options,
      allowFreeText: allowFree,
      selected: 0,
      focus: allowFree && !userOptions.length ? "input" : "options",
      input: { text: "", cursor: 0 },
      submitting: false,
    };
    this.render();
  }

  dismissModal() {
    const modal = this.state.modal;
    if (!modal) return;
    if (modal.type === "approval") {
      this.runAction(() => this.resolveApproval("deny"));
      return;
    }
    if (modal.type === "question") {
      this.runAction(() => this.resolveQuestion("用户取消当前回答，请停止当前分支并向用户说明。"));
      return;
    }
    this.state.modal = null;
    this.render();
  }

  async resolveApproval(choice) {
    const modal = this.state.modal;
    if (!modal || modal.type !== "approval" || modal.submitting) return;
    const payload = modal.payload || {};
    const tool = payload.tool || "";
    const approvalId = payload.approval_id;
    if (!approvalId) {
      this.state.modal = null;
      this.render();
      return;
    }
    modal.submitting = true;
    this.render();
    try {
      if (choice === "deny") {
        await this.opts.apiJson("POST", `/api/approvals/${encodeURIComponent(approvalId)}/resolve`, {
          approved: false,
          reason: "rejected from CLI",
        });
        this.finishApproval(approvalId);
        this.toast("已拒绝本次操作");
        return;
      }
      if (choice === "tool") {
        let allow = [];
        try {
          const detail = await this.opts.apiJson("GET", `/api/sessions/${encodeURIComponent(this.state.sessionId)}`);
          let raw = detail && detail.session ? detail.session.gate_allow : [];
          if (typeof raw === "string") {
            try {
              raw = JSON.parse(raw || "[]");
            } catch {
              raw = [];
            }
          }
          allow = Array.isArray(raw) ? raw.filter((item) => typeof item === "string") : [];
        } catch {
          allow = [];
        }
        if (!Array.isArray(allow)) allow = [];
        allow = Array.from(new Set([...allow, tool]));
        await this.opts.apiJson("PATCH", `/api/sessions/${encodeURIComponent(this.state.sessionId)}`, {
          gate_mode: "allow_list",
          gate_allow: allow,
        });
        await this.opts.apiJson("POST", `/api/approvals/${encodeURIComponent(approvalId)}/resolve`, {
          approved: true,
          reason: "approved from CLI (tool allowlist)",
        });
        this.finishApproval(approvalId);
        this.toast(`本会话将自动允许 ${tool}`);
        return;
      }
      if (choice === "all") {
        await this.opts.apiJson("PATCH", `/api/sessions/${encodeURIComponent(this.state.sessionId)}`, {
          gate_mode: "allow_all",
          gate_allow: [],
        });
        await this.opts.apiJson("POST", `/api/approvals/${encodeURIComponent(approvalId)}/resolve`, {
          approved: true,
          reason: "approved from CLI (allow all)",
        });
        this.finishApproval(approvalId);
        this.toast("本会话后续高风险操作将自动执行");
        return;
      }
      await this.opts.apiJson("POST", `/api/approvals/${encodeURIComponent(approvalId)}/resolve`, {
        approved: true,
        reason: "approved from CLI",
      });
      this.finishApproval(approvalId);
      this.toast("已允许本次操作");
    } catch (err) {
      modal.submitting = false;
      this.addError(`审批提交失败: ${err.message || err}`);
      this.render();
    }
  }

  finishApproval(approvalId) {
    if (this.state.approval && this.state.approval.approval_id === approvalId) this.state.approval = null;
    const modal = this.state.modal;
    if (modal && modal.type === "approval" && modal.payload && modal.payload.approval_id === approvalId) {
      this.state.modal = null;
    }
    this.render();
  }

  async resolveQuestion(answer) {
    const modal = this.state.modal;
    if (!modal || modal.type !== "question" || modal.submitting) return;
    const payload = modal.payload || {};
    const approvalId = payload.approval_id;
    if (!approvalId) {
      this.state.modal = null;
      this.render();
      return;
    }
    modal.submitting = true;
    this.render();
    try {
      await this.opts.apiJson("POST", `/api/approvals/${encodeURIComponent(approvalId)}/resolve`, {
        approved: true,
        reason: String(answer || "用户跳过，请按最佳判断继续。"),
      });
      if (this.state.approval && this.state.approval.approval_id === approvalId) this.state.approval = null;
      if (this.state.modal === modal) this.state.modal = null;
      this.toast(answer === "用户跳过，请按最佳判断继续。" ? "已跳过，AI 将自行判断" : "已回复");
      this.render();
    } catch (err) {
      modal.submitting = false;
      this.addError(`提交回答失败: ${err.message || err}`);
      this.render();
    }
  }

  openStream() {
    const sessionId = this.state.sessionId;
    if (!sessionId || this.streamAbort || this.closing) return;
    if (this.streamTimer) {
      clearTimeout(this.streamTimer);
      this.streamTimer = null;
    }
    const controller = new AbortController();
    this.streamAbort = controller;
    const qs = `after_id=${Number(this.state.lastEventId) || 0}`;
    const url = `http://127.0.0.1:${this.port}/api/sessions/${encodeURIComponent(sessionId)}/stream?${qs}`;
    const headers = { Accept: "text/event-stream", ...(this.opts.headers ? this.opts.headers() : {}) };
    const run = async () => {
      try {
        const res = await fetch(url, { headers, signal: controller.signal });
        if (res.status === 401 || res.status === 403) {
          if (this.state.sessionId === sessionId) {
            this.state.busy = false;
            this.state.busyStartedAt = 0;
            this.addError("登录状态已失效，请退出后运行 haoyuan login");
          }
          return;
        }
        if (!res.ok || !res.body) throw new Error(`HTTP ${res.status}`);
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        while (!this.closing && this.state.sessionId === sessionId) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
          let index = buffer.indexOf("\n\n");
          while (index >= 0) {
            const block = buffer.slice(0, index);
            buffer = buffer.slice(index + 2);
            const dataLines = [];
            for (const line of block.split("\n")) {
              if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
            }
            if (dataLines.length) {
              const raw = dataLines.join("\n");
              if (raw !== "[DONE]") {
                try {
                  const event = JSON.parse(raw);
                  if (this.state.sessionId === sessionId) this.handleEvent(event);
                } catch (err) {
                  if (err && err.message && !/JSON|Unexpected|position/i.test(err.message)) {
                    this.addError(`事件处理异常: ${err.message}`);
                  }
                }
              }
            }
            index = buffer.indexOf("\n\n");
          }
        }
      } catch (err) {
        if (!err || err.name !== "AbortError") {
          if (!this.closing && this.state.busy && this.state.sessionId === sessionId) {
            this.scheduleRender();
          }
        }
      } finally {
        if (this.streamAbort === controller) this.streamAbort = null;
        if (!this.closing && this.state.busy && this.state.sessionId === sessionId) {
          this.streamTimer = setTimeout(() => {
            this.streamTimer = null;
            if (!this.closing && this.state.sessionId === sessionId) this.openStream();
          }, 700);
        }
      }
    };
    run();
  }

  getOrCreateAssistant(msgId) {
    const id = String(msgId || "");
    if (id) {
      const existing = this.state.items.find((item) => item.type === "assistant" && item.msgId === id);
      if (existing) return existing;
    }
    const item = {
      type: "assistant",
      msgId: id,
      content: "",
      reasoning: "",
      streaming: true,
      saved: false,
    };
    this.state.items.push(item);
    return item;
  }

  handleEvent(event) {
    if (!event) return;
    if (event.id !== undefined) {
      const id = Number(event.id);
      if (Number.isFinite(id) && id > this.state.lastEventId) this.state.lastEventId = id;
    }
    const type = event.type || event.event;
    const payload = event.payload || {};

    if (type === "stream.end") {
      if (this.state.busy) {
        this.state.busy = false;
        this.state.busyStartedAt = 0;
        this.state.cancelRequested = false;
        for (const item of this.state.items) {
          if (item.type === "assistant" && item.streaming) item.streaming = false;
        }
        if (this.cancelTimer) {
          clearTimeout(this.cancelTimer);
          this.cancelTimer = null;
        }
        if (
          this.state.modal &&
          (this.state.modal.type === "approval" || this.state.modal.type === "question")
        ) {
          this.state.modal = null;
          this.state.approval = null;
        }
      }
      this.scheduleRender();
      return;
    }

    if (type === "delta") {
      if (payload.text) {
        const item = this.getOrCreateAssistant(payload.msg_id);
        item.content += payload.text;
        if (this.state.scrollOffset > 0) this.state.scrollOffset = 0;
      }
      this.scheduleRender();
      return;
    }

    if (type === "reasoning") {
      if (payload.text) {
        const item = this.getOrCreateAssistant(payload.msg_id);
        item.reasoning += payload.text;
      }
      this.scheduleRender();
      return;
    }

    if (type === "message.saved") {
      const role = payload.role;
      if (role === "user") {
        const msgId = String(payload.msg_id || "");
        let item = msgId
          ? this.state.items.find((entry) => entry.type === "user" && entry.msgId === msgId)
          : null;
        if (!item) {
          const pending = [...this.state.items]
            .reverse()
            .find((entry) => entry.type === "user" && entry.pending && entry.content === payload.content);
          if (pending) item = pending;
        }
        if (item) {
          if (msgId) item.msgId = msgId;
          item.content = payload.content || item.content;
          item.pending = false;
        } else {
          this.state.items.push({
            type: "user",
            msgId,
            content: payload.content || "",
            pending: false,
          });
        }
      } else if (role === "assistant") {
        const msgId = String(payload.msg_id || "");
        let item = msgId
          ? this.state.items.find((entry) => entry.type === "assistant" && entry.msgId === msgId)
          : null;
        if (!item) {
          item = {
            type: "assistant",
            msgId,
            content: payload.content || "",
            reasoning: "",
            streaming: false,
            saved: true,
          };
          this.state.items.push(item);
          const text = item.content.trim();
          if (text && !text.startsWith("## 任务收尾总结")) {
            // keep
          }
        } else {
          if (payload.content != null && (payload.content !== "" || !item.content)) item.content = payload.content;
          item.streaming = false;
          item.saved = true;
        }
      }
      this.scheduleRender();
      return;
    }

    if (type === "tool.start") {
      const callId = String(payload.call_id || "");
      let item = callId
        ? this.state.items.find((entry) => entry.type === "tool" && entry.callId === callId)
        : null;
      if (!item) {
        item = {
          type: "tool",
          callId,
          tool: payload.tool || "tool",
          args: payload.args || {},
          status: "running",
          ok: null,
          summary: "",
          error: "",
          ms: null,
        };
        this.state.items.push(item);
        this.state.turnToolCount = (this.state.turnToolCount || 0) + 1;
      } else {
        item.status = "running";
        item.args = payload.args || item.args;
      }
      if (this.state.scrollOffset > 0) this.state.scrollOffset = 0;
      this.scheduleRender();
      return;
    }

    if (type === "tool.end") {
      const callId = String(payload.call_id || "");
      let item = callId
        ? this.state.items.find((entry) => entry.type === "tool" && entry.callId === callId)
        : null;
      if (!item) {
        item = [...this.state.items]
          .reverse()
          .find((entry) => entry.type === "tool" && entry.tool === payload.tool && entry.status === "running");
      }
      if (!item) {
        item = {
          type: "tool",
          callId,
          tool: payload.tool || "tool",
          args: {},
          status: "done",
          ok: true,
          summary: "",
          error: "",
          ms: null,
        };
        this.state.items.push(item);
      }
      item.status = payload.ok ? "done" : "error";
      item.ok = !!payload.ok;
      item.ms = payload.ms != null ? payload.ms : null;
      item.summary = payload.summary || "";
      item.error = payload.error || "";
      const modal = this.state.modal;
      if (
        modal &&
        (modal.type === "approval" || modal.type === "question") &&
        modal.payload &&
        ((payload.call_id && modal.payload.call_id === payload.call_id) ||
          (modal.payload.tool && modal.payload.tool === (payload.tool || item.tool)))
      ) {
        this.state.modal = null;
        this.state.approval = null;
      }
      if (payload.ok && item.tool === "make_plan") {
        try {
          const parsed = JSON.parse(String(payload.summary || ""));
          if (parsed && typeof parsed === "object" && parsed.path) {
            item.artifactPath = String(parsed.path);
            item.artifactTitle = String(parsed.title || "");
            item.summary = parsed.title ? `已生成《${parsed.title}》` : "计划文档已生成";
            this.addTurnArtifact(item.artifactPath, item.artifactTitle, parsed.artifact_kind || "plan");
          }
        } catch {
          /* keep raw summary */
        }
      }
      this.scheduleRender();
      return;
    }

    if (type === "approval.required") {
      this.state.approval = payload;
      this.toast(`需要确认：${payload.tool || "工具调用"}`, 3500);
      if (payload.tool === "ask_user") this.showQuestionModal(payload);
      else this.showApprovalModal(payload);
      return;
    }

    if (type === "approval.resolved") {
      if (!this.state.approval || this.state.approval.approval_id === payload.approval_id) {
        this.state.approval = null;
      }
      const modal = this.state.modal;
      if (
        modal &&
        (modal.type === "approval" || modal.type === "question") &&
        modal.payload &&
        modal.payload.approval_id === payload.approval_id
      ) {
        this.state.modal = null;
      }
      this.scheduleRender();
      return;
    }

    if (type === "done") {
      const turnMs = this.state.turnStartedAt ? Date.now() - this.state.turnStartedAt : 0;
      const turnTools = this.state.turnToolCount || 0;
      const turnArtifacts = Array.isArray(this.state.turnArtifacts) ? this.state.turnArtifacts.slice() : [];
      this.state.busy = false;
      this.state.busyStartedAt = 0;
      this.state.cancelRequested = false;
      this.state.turnStartedAt = 0;
      this.state.turnToolCount = 0;
      this.state.turnArtifacts = [];
      this.state.approval = null;
      if (
        this.state.modal &&
        (this.state.modal.type === "approval" || this.state.modal.type === "question")
      ) {
        this.state.modal = null;
      }
      if (this.cancelTimer) {
        clearTimeout(this.cancelTimer);
        this.cancelTimer = null;
      }
      for (const item of this.state.items) {
        if (item.type === "assistant" && item.streaming) item.streaming = false;
      }
      let lastUser = -1;
      for (let i = this.state.items.length - 1; i >= 0; i -= 1) {
        if (this.state.items[i].type === "user") {
          lastUser = i;
          break;
        }
      }
      const text = String(payload.text || "").trim();
      if (text) {
        const after = this.state.items.slice(lastUser + 1);
        const hasText = after.some((item) => item.type === "assistant" && String(item.content || "").trim());
        const duplicate = after.some(
          (item) => item.type === "assistant" && String(item.content || "").trim() === text
        );
        if (!hasText && !duplicate) {
          this.state.items.push({
            type: "assistant",
            msgId: "",
            content: payload.text,
            reasoning: "",
            streaming: false,
            saved: true,
          });
        }
      }
      const turnAssistants = this.state.items.filter(
        (item, index) => index > lastUser && item.type === "assistant"
      );
      const lastAssistant = turnAssistants[turnAssistants.length - 1];
      if (lastAssistant && (turnMs > 0 || turnTools > 0)) {
        lastAssistant.stats = { ms: turnMs, tools: turnTools };
      }
      for (const artifact of turnArtifacts) {
        if (this.state.items.some((item) => item.type === "artifact" && item.path === artifact.path)) {
          continue;
        }
        this.state.items.push({
          type: "artifact",
          path: artifact.path,
          title: artifact.title,
          kind: artifact.kind || "plan",
        });
      }
      if (this.state.scrollOffset > 0) this.state.scrollOffset = 0;
      this.scheduleRender();
      return;
    }

    if (type === "session.updated") {
      if (payload.title) this.state.sessionTitle = payload.title;
      if (payload.provider) this.state.provider = payload.provider;
      if (payload.model) this.state.modelName = payload.model;
      if (this.state.provider && this.state.modelName) this.state.model = `${this.state.provider}/${this.state.modelName}`;
      this.scheduleRender();
      return;
    }

    if (type === "session.status") {
      const status = String(payload.status || "").toLowerCase();
      if (status === "running" || status === "queued" || status === "waiting_input") {
        if (!this.state.busy) this.state.busyStartedAt = Date.now();
        this.state.busy = true;
      } else if (status === "done" || status === "error" || status === "cancelled" || status === "idle") {
        this.state.busy = false;
        this.state.busyStartedAt = 0;
        this.state.cancelRequested = false;
      }
      if (status === "error" && payload.error) this.addError(payload.error);
      this.scheduleRender();
      return;
    }

    if (type === "usage") {
      this.state.usage = payload;
      this.scheduleRender();
      return;
    }

    if (type === "error") {
      this.addError(payload.message || "未知错误");
      return;
    }

    if (type === "model.fallback") {
      this.state.provider = payload.provider || this.state.provider;
      this.state.modelName = payload.model || this.state.modelName;
      if (this.state.provider && this.state.modelName) this.state.model = `${this.state.provider}/${this.state.modelName}`;
      this.addSystem(`模型已回退至 ${this.currentModelLabel()}`);
      return;
    }

    if (type === "context.compact") {
      this.addSystem("上下文已自动压缩");
      return;
    }

    if (type === "job.notice") {
      const text = oneLine(payload.text || "");
      if (text) this.addSystem(text);
      return;
    }

    if (type === "plan.updated") {
      this.state.plan = normalizePlan(payload);
      this.scheduleRender();
      return;
    }

    if (type === "artifact.created") {
      const path = String((payload && payload.path) || "").trim();
      const kind = String((payload && payload.kind) || "").trim();
      if (path && kind === "plan") {
        this.addTurnArtifact(path, "", kind);
      }
      this.scheduleRender();
      return;
    }

    if (type === "session.cleared") {
      this.state.plan = null;
      this.scheduleRender();
      return;
    }
  }

  // ---------- key handling ----------

  onKey(key) {
    if (!key || this.closing) return;

    if (key.name === "clipboard") {
      this.handleClipboardResponse(key.text);
      return;
    }

    if (key.name === "ctrl+v" || key.name === "pasteShortcut") {
      this.pasteFromClipboard(this.pasteTarget());
      return;
    }

    if (key.name === "ctrl+c") {
      if (this.state.modal) {
        this.dismissModal();
        return;
      }
      if (this.state.busy) {
        this.runAction(() => this.cancelRun());
        return;
      }
      this.shutdown(0);
      return;
    }

    if (this.ctrlXUntil && Date.now() <= this.ctrlXUntil) {
      this.ctrlXUntil = 0;
      if (key.name === "ctrl+x") return;
      const shortcut =
        key.name === "text" || key.name === "char"
          ? String(key.text || "").trim().toLowerCase()
          : String(key.name || "").toLowerCase();
      if (shortcut === "n") {
        this.runCommand("/new");
        return;
      }
      if (shortcut === "m") {
        this.runCommand("/models");
        return;
      }
      if (shortcut === "l" || shortcut === "s") {
        this.runCommand("/sessions");
        return;
      }
      if (shortcut === "c" || shortcut === "p") {
        this.openCommandPalette();
        return;
      }
      return;
    }
    if (key.name === "ctrl+x") {
      this.ctrlXUntil = Date.now() + 1500;
      return;
    }

    if (this.state.modal) {
      this.handleModalKey(key);
      return;
    }

    if (key.name === "ctrl+p") {
      this.openCommandPalette();
      return;
    }

    if (key.name === "ctrl+r") {
      this.openHistorySearch();
      return;
    }

    if (key.name === "ctrl+o") {
      this.state.showReasoning = !this.state.showReasoning;
      this.toast(this.state.showReasoning ? "思考过程已展开" : "思考过程已折叠");
      this.render();
      return;
    }

    if (key.name === "ctrl+b") {
      if (!this.state.plan || !this.state.plan.steps || !this.state.plan.steps.length) {
        this.toast("当前会话暂无计划步骤");
        return;
      }
      this.state.planVisible = this.state.planVisible === false;
      this.toast(this.state.planVisible ? "已显示右侧计划栏" : "已隐藏右侧计划栏");
      this.render();
      return;
    }

    if (key.name === "ctrl+l") {
      this.render();
      return;
    }

    if (key.name === "escape") {
      if (this.state.busy) this.runAction(() => this.cancelRun());
      else if (this.input.text) {
        this.clearInput();
        this.render();
      }
      return;
    }

    if (key.name === "wheelup" || key.name === "wheeldown") {
      this.scrollBy(key.name === "wheelup" ? 1 : -1, 3);
      return;
    }

    if (key.name === "pageup" || key.name === "pagedown") {
      this.scrollBy(key.name === "pageup" ? 1 : -1);
      return;
    }

    const popup = this.getCommandPopup();
    if (popup) {
      if (key.name === "up") {
        this.popupIndex = (popup.index - 1 + popup.items.length) % popup.items.length;
        this.render();
        return;
      }
      if (key.name === "down") {
        this.popupIndex = (popup.index + 1) % popup.items.length;
        this.render();
        return;
      }
      if (key.name === "tab" || (key.name === "enter" && !key.newline && !key.shift)) {
        this.acceptCommandPopup();
        return;
      }
    }

    if (key.name === "enter") {
      if (key.newline || key.shift) {
        this.insertText("\n");
        return;
      }
      this.runAction(() => this.submitInput());
      return;
    }

    if (key.name === "up" || key.name === "down") {
      if (this.input.text.includes("\n")) {
        const next = moveCursorVertical(this.input.text, this.input.cursor, key.name === "up" ? -1 : 1);
        if (next !== false) {
          this.input.cursor = next;
          this.render();
        }
      } else {
        this.navigateHistory(key.name === "up" ? -1 : 1);
      }
      return;
    }

    if (key.name === "tab") return;

    if (key.name === "ctrl+d") {
      if (!this.input.text) {
        this.shutdown(0);
        return;
      }
      if (this.applyEdit(this.input, key, true)) this.afterInputChange();
      return;
    }

    if (this.applyEdit(this.input, key, true)) {
      this.afterInputChange();
    } else if (["left", "right", "home", "end"].includes(key.name) || (key.ctrl && ["left", "right"].includes(key.name))) {
      this.render();
    }
  }

  handleModalKey(key) {
    const modal = this.state.modal;
    if (!modal) return;
    if (key.name === "wheelup" || key.name === "wheeldown") {
      const direction = key.name === "wheelup" ? 1 : -1;
      if (modal.type === "help") {
        modal.scrollTop = Math.max(0, (modal.scrollTop || 0) - direction * 3);
        this.render();
        return;
      }
      if (modal.type === "confirm") return;
      if (modal.type === "question" && modal.focus === "input") return;
      const count =
        modal.type === "approval"
          ? 4
          : modal.type === "question"
            ? (modal.options || []).length
            : (modal.filtered || []).length;
      if (!count) return;
      modal.selected = Math.max(0, Math.min(count - 1, (modal.selected || 0) - direction));
      this.render();
      return;
    }
    if (modal.type === "approval") {
      this.handleApprovalKey(key);
      return;
    }
    if (modal.type === "question") {
      this.handleQuestionKey(key);
      return;
    }
    if (modal.type === "help") {
      this.handleHelpKey(key);
      return;
    }
    if (modal.type === "confirm") {
      this.handleConfirmKey(key);
      return;
    }
    this.handleListModalKey(modal, key);
  }

  handleApprovalKey(key) {
    const modal = this.state.modal;
    if (!modal || modal.type !== "approval" || modal.submitting) return;
    const options = ["once", "tool", "all", "deny"];
    if (key.name === "up") {
      modal.selected = (modal.selected - 1 + options.length) % options.length;
      this.render();
      return;
    }
    if (key.name === "down") {
      modal.selected = (modal.selected + 1) % options.length;
      this.render();
      return;
    }
    if (key.name === "escape") {
      this.runAction(() => this.resolveApproval("deny"));
      return;
    }
    if (key.name === "enter") {
      this.runAction(() => this.resolveApproval(options[modal.selected] || "once"));
      return;
    }
    if (key.name === "text" || key.name === "paste") {
      const text = String(key.text || "").trim().toLowerCase();
      if (/^[1-4]$/.test(text)) {
        this.runAction(() => this.resolveApproval(options[Number.parseInt(text, 10) - 1]));
        return;
      }
      if (text === "y" || text === "yes" || text === "是") {
        this.runAction(() => this.resolveApproval("once"));
        return;
      }
      if (text === "n" || text === "no" || text === "否") {
        this.runAction(() => this.resolveApproval("deny"));
      }
    }
  }

  handleQuestionKey(key) {
    const modal = this.state.modal;
    if (!modal || modal.type !== "question" || modal.submitting) return;
    if (key.name === "escape") {
      if (modal.focus === "input") {
        modal.focus = "options";
        this.render();
      } else {
        this.runAction(() =>
          this.resolveQuestion("用户取消当前回答，请停止当前分支并向用户说明。")
        );
      }
      return;
    }
    if (modal.focus === "input") {
      if (key.name === "tab") {
        modal.focus = "options";
        this.render();
        return;
      }
      if (key.name === "up" || key.name === "down") {
        modal.focus = "options";
        this.render();
        return;
      }
      if (key.name === "enter") {
        const answer = (modal.input.text || "").trim();
        if (!answer) {
          this.toast("请输入回答，或按 Esc 返回选项");
          return;
        }
        this.runAction(() => this.resolveQuestion(answer));
        return;
      }
      if (this.applyEdit(modal.input, key, false)) this.render();
      else if (["left", "right", "home", "end"].includes(key.name)) this.render();
      return;
    }

    const options = modal.options || [];
    if (key.name === "up") {
      modal.selected = (modal.selected - 1 + options.length) % options.length;
      this.render();
      return;
    }
    if (key.name === "down") {
      modal.selected = (modal.selected + 1) % options.length;
      this.render();
      return;
    }
    if (key.name === "tab") {
      if (modal.allowFreeText) {
        modal.focus = "input";
        this.render();
      }
      return;
    }
    if (key.name === "enter") {
      const choice = options[modal.selected];
      if (!choice) return;
      if (choice.id === "custom") {
        modal.focus = "input";
        modal.input = { text: "", cursor: 0 };
        this.render();
        return;
      }
      if (choice.id === "skip") {
        this.runAction(() => this.resolveQuestion("用户跳过，请按最佳判断继续。"));
        return;
      }
      this.runAction(() => this.resolveQuestion(choice.value));
      return;
    }
    if (key.name === "text" || key.name === "paste") {
      const text = String(key.text || "");
      if (modal.allowFreeText) {
        if (text.length === 1 && /^[1-9]$/.test(text)) {
          const idx = Number.parseInt(text, 10) - 1;
          const choice = options[idx];
          if (choice && choice.id === "option") {
            this.runAction(() => this.resolveQuestion(choice.value));
            return;
          }
        }
        modal.focus = "input";
        this.applyEdit(modal.input, key, false);
        this.render();
      }
    }
  }

  handleHelpKey(key) {
    const modal = this.state.modal;
    if (!modal || modal.type !== "help") return;
    if (key.name === "escape" || key.name === "enter") {
      this.state.modal = null;
      this.render();
      return;
    }
    const page = Math.max(3, this.rows - 12);
    if (key.name === "up") modal.scrollTop = Math.max(0, (modal.scrollTop || 0) - 1);
    else if (key.name === "down") modal.scrollTop = (modal.scrollTop || 0) + 1;
    else if (key.name === "pageup") modal.scrollTop = Math.max(0, (modal.scrollTop || 0) - page);
    else if (key.name === "pagedown") modal.scrollTop = (modal.scrollTop || 0) + page;
    else return;
    this.render();
  }

  handleConfirmKey(key) {
    const modal = this.state.modal;
    if (!modal || modal.type !== "confirm") return;
    const count = (modal.options || []).length;
    if (key.name === "escape") {
      this.state.modal = null;
      this.render();
      return;
    }
    if (key.name === "left" || key.name === "up") {
      modal.selected = (modal.selected - 1 + count) % count;
      this.render();
      return;
    }
    if (key.name === "right" || key.name === "down") {
      modal.selected = (modal.selected + 1) % count;
      this.render();
      return;
    }
    if (key.name === "enter") {
      const index = modal.selected || 0;
      this.state.modal = null;
      this.render();
      if (typeof modal.onConfirm === "function") modal.onConfirm(index);
    }
  }

  handleListModalKey(modal, key) {
    if (key.name === "escape") {
      this.state.modal = null;
      this.render();
      return;
    }
    const list = modal.filtered || [];
    if (key.name === "up") {
      if (!list.length) return;
      modal.selected = (modal.selected - 1 + list.length) % list.length;
      this.render();
      return;
    }
    if (key.name === "down") {
      if (!list.length) return;
      modal.selected = (modal.selected + 1) % list.length;
      this.render();
      return;
    }
    if (key.name === "pageup") {
      modal.selected = Math.max(0, (modal.selected || 0) - 8);
      this.render();
      return;
    }
    if (key.name === "pagedown") {
      modal.selected = Math.min(Math.max(0, list.length - 1), (modal.selected || 0) + 8);
      this.render();
      return;
    }
    if (key.name === "enter") {
      const item = list[modal.selected];
      if (!item) return;
      this.state.modal = null;
      this.render();
      if (typeof modal.onSelect === "function") {
        this.runAction(() => modal.onSelect(item));
      }
      return;
    }
    if (modal.loading) return;
    const changed = this.applyEdit(modal.field, key, false);
    if (changed) {
      this.updateListModal(modal);
      this.render();
    } else if (["left", "right", "home", "end"].includes(key.name) || key.name === "ctrl+a" || key.name === "ctrl+e") {
      this.render();
    }
  }

  scrollBy(direction, step = null) {
    const page = step != null ? Math.max(1, step) : Math.max(1, this.rows - 10);
    const maxScroll = this.lastMaxScroll || 0;
    if (direction > 0) this.state.scrollOffset = Math.min(maxScroll, this.state.scrollOffset + page);
    else this.state.scrollOffset = Math.max(0, this.state.scrollOffset - page);
    this.render();
  }

  // ---------- rendering ----------

  leftRightLine(leftRaw, rightRaw, width, pad = 1) {
    const left = String(leftRaw || "");
    let right = String(rightRaw || "");
    const avail = Math.max(1, width - pad * 2);
    let rightWidth = wcwidth(stripAnsi(right));
    if (rightWidth > Math.max(0, avail - 4)) {
      right = truncateAnsi(right, Math.max(0, avail - 4), "…");
      rightWidth = wcwidth(stripAnsi(right));
    }
    const leftWidth = wcwidth(stripAnsi(left));
    if (leftWidth + rightWidth + 1 <= avail) {
      return `${" ".repeat(pad)}${left}${" ".repeat(avail - leftWidth - rightWidth)}${right}${" ".repeat(pad)}`;
    }
    const clippedLeft = truncateAnsi(left, Math.max(0, avail - rightWidth - 1), "…");
    const clippedWidth = wcwidth(stripAnsi(clippedLeft));
    return `${" ".repeat(pad)}${clippedLeft}${" ".repeat(Math.max(0, avail - clippedWidth - rightWidth))}${right}${" ".repeat(pad)}`;
  }

  buildHeader(width) {
    const title = displayTitle(this.state.sessionTitle);
    let status = "";
    if (
      this.state.approval ||
      (this.state.modal && (this.state.modal.type === "approval" || this.state.modal.type === "question"))
    ) {
      status = ` ${ansi({ fg: P.yellow, bold: true }, "● 待确认")}`;
    } else if (this.state.busy) {
      status = ` ${ansi({ fg: P.cyan, bold: true }, "● 运行中")}`;
    } else if (this.state.ready) {
      status = ` ${ansi({ fg: P.green }, "● 就绪")}`;
    }
    if (this.state.plan && !this.sidebarWidthFor(width)) {
      const stats = this.planStats();
      status += ` ${ansi({ fg: P.accent2, bold: true }, `◎ ${stats.done}/${stats.total}`)}`;
    }
    const right = `${this.state.busy ? `${ansi({ fg: P.yellow }, this.spinner())} ` : ""}${ansi(
      { fg: P.accent2, bold: true },
      this.currentModelLabel()
    )}`;
    const rightWidth = wcwidth(stripAnsi(right));
    const maxTitle = Math.max(4, width - 32 - rightWidth);
    const left =
      `${gradientText("▌", P.accent, P.accent3, { bold: true })} ` +
      `${gradientText("豪源", P.accent, P.accent2, { bold: true })} ` +
      `${ansi({ fg: P.faint }, "/")} ` +
      `${ansi({ fg: P.bright, bold: true }, truncateAnsi(title, maxTitle, maxTitle > 2 ? "…" : ""))}` +
      status;
    return applyBg(this.leftRightLine(left, right, width, 1), P.headerBg, width);
  }

  buildFooter(width) {
    const branch = this.gitBranch(this.state.workspace || this.cwd);
    let left = ansi({ fg: P.muted }, shortPath(this.state.workspace || this.cwd));
    if (branch) left += `  ${ansi({ fg: P.accent2 }, `git:(${branch})`)}`;
    const shortId = this.state.sessionId ? String(this.state.sessionId).slice(0, 10) : "";
    const right = `${shortId ? `${ansi({ fg: P.faint }, shortId)}  ` : ""}${ansi(
      { fg: P.faint },
      `✦ v${this.version}`
    )}`;
    return applyBg(this.leftRightLine(left, right, width, 1), P.footerBg, width);
  }

  buildHint(width) {
    let left = "";
    if (this.state.toast) {
      left =
        ansi({ fg: P.yellow, bg: P.toastBg, bold: true }, " ● ") +
        ansi({ fg: P.bright, bg: P.toastBg }, ` ${this.state.toast} `);
    } else if (this.state.scrollOffset > 0) {
      const pct = this.lastMaxScroll
        ? Math.round((1 - this.state.scrollOffset / this.lastMaxScroll) * 100)
        : 0;
      left = `${ansi({ fg: P.yellow, bold: true }, `↑ 回看 ${pct}%`)}  ${ansi(
        { fg: P.muted },
        "PgDn 回到底部"
      )}`;
    } else if (!this.state.ready) {
      left = `${ansi({ fg: P.accent }, this.spinner())} ${ansi({ fg: P.muted }, "正在连接豪源服务…")}`;
    } else if (this.state.busy) {
      const elapsedValue = this.state.busyStartedAt
        ? (Date.now() - this.state.busyStartedAt) / 1000
        : 0;
      const elapsed = elapsedValue.toFixed(1);
      const slowNotice =
        elapsedValue >= 15 && !this.state.approval && width >= 84
          ? ` ${ansi({ fg: P.yellow }, "· 上游仍在处理，可按 Esc 取消")}`
          : "";
      left =
        `${ansi({ fg: this.state.approval ? P.yellow : P.cyan }, this.spinner())} ` +
        `${ansi({ fg: this.state.approval ? P.yellow : P.cyan, bold: true }, this.activityLabel())} ` +
        `${ansi({ fg: P.muted }, `${elapsed}s`)}${slowNotice}`;
    }
    let right = "";
    if (!this.state.modal) {
      if (this.state.busy) {
        right =
          width >= 72
            ? this.keyHints([
                ["Esc", "中断"],
                ["Ctrl+C", "取消"],
              ])
            : `${this.keycap("Esc")} ${ansi({ fg: P.muted }, "中断")}`;
      } else if (width >= 100) {
        right = this.keyHints([
          ["Enter", "发送"],
          ["Ctrl+J", "换行"],
          ["Ctrl+P", "命令"],
          ["Ctrl+X M", "模型"],
        ]);
      } else if (width >= 68) {
        right = this.keyHints([
          ["Enter", "发送"],
          ["Ctrl+P", "命令"],
        ]);
      } else if (width >= 44) {
        right = `${this.keycap("Enter")} ${ansi({ fg: P.muted }, "发送")}`;
      } else {
        right = ansi({ fg: P.muted }, "Enter 发送");
      }
    }
    return this.leftRightLine(left, right, width, 1);
  }

  buildPrompt(width) {
    let boxW = Math.min(Math.max(20, width - 4), 78);
    if (width < 24) boxW = Math.max(8, width - 2);
    const boxLeft = Math.max(0, Math.floor((width - boxW) / 2));
    const innerW = boxW - 1;
    const textWidth = Math.max(4, innerW - 4);
    const text = this.input.text;
    const cursor = Math.max(0, Math.min(text.length, this.input.cursor));
    const segments = inputVisualLines(text, textWidth);
    const cursorSeg = findCursorSegment(text, segments, cursor);
    const fixedRows = this.rows >= 24 ? 3 : this.rows >= 16 ? 2 : 1;
    if (cursorSeg < this.inputScrollTop) this.inputScrollTop = cursorSeg;
    if (cursorSeg >= this.inputScrollTop + fixedRows) this.inputScrollTop = cursorSeg - fixedRows + 1;
    this.inputScrollTop = Math.max(0, Math.min(this.inputScrollTop, Math.max(0, segments.length - fixedRows)));
    const accent =
      this.state.approval ||
      (this.state.modal && this.state.modal.type === "approval")
        ? P.borderWarn
        : this.state.busy
          ? P.cyan
          : P.borderFocus;
    const cursorStyle = { fg: P.cursorFg, bg: P.cursorBg, bold: true };
    const placeholder = this.state.busy
      ? "任务进行中，可继续输入以追加消息…"
      : "发送消息开始对话，或输入 / 查看命令…";
    const lines = [];
    let cursorRow = 0;
    let cursorCol = 3;
    for (let row = 0; row < fixedRows; row += 1) {
      const segIndex = this.inputScrollTop + row;
      const seg = text ? segments[segIndex] : row === 0 ? segments[0] : null;
      let content = "";
      if (!text && row === 0) {
        content =
          ansi({ fg: accent, bold: true }, "▏") +
          ansi({ fg: P.faint }, truncateAnsi(placeholder, Math.max(1, textWidth - 1)));
        cursorRow = row;
        cursorCol = 3;
      } else if (seg && text) {
        if (segIndex === cursorSeg) {
          cursorRow = row;
          if (cursor < seg.end) {
            const before = text.slice(seg.start, cursor);
            const cp = text.codePointAt(cursor);
            const ch = cp != null ? String.fromCodePoint(cp) : " ";
            const after = text.slice(cursor + ch.length, seg.end);
            cursorCol = 3 + wcwidth(before);
            content =
              ansi({ fg: P.bright }, before) +
              ansi(cursorStyle, ch) +
              ansi({ fg: P.bright }, after);
          } else {
            const before = text.slice(seg.start, Math.min(cursor, seg.end));
            cursorCol = 3 + wcwidth(before);
            content = ansi({ fg: P.bright }, before) + ansi(cursorStyle, " ");
          }
        } else {
          content = ansi({ fg: P.bright }, text.slice(seg.start, seg.end));
        }
      }
      lines.push(
        `${ansi({ fg: accent, bold: true }, "┃")}${applyBg(`  ${content}`, P.inputBg, innerW)}`
      );
    }
    const brand = ansi(
      { fg: P.cursorFg, bg: accent, bold: true },
      " ◆ HaoYuan "
    );
    const leftInfo = `${brand} ${ansi({ fg: P.faint }, "·")} ${ansi(
      { fg: P.bright, bold: true },
      this.currentModelLabel()
    )}`;
    const infoContent = this.fitInline(leftInfo, this.usageIndicator(), Math.max(4, innerW - 4));
    lines.push(
      `${ansi({ fg: accent, bold: true }, "┃")}${applyBg(`  ${infoContent}`, P.inputBg, innerW)}`
    );
    lines.push(
      `${ansi({ fg: accent, bold: true }, "╹")}${gradientText("▀".repeat(innerW), accent, P.accent2)}`
    );
    return { lines, width: boxW, left: boxLeft, cursorRow, cursorCol };
  }

  buildPopup(width, boxW) {
    const popup = this.getCommandPopup();
    if (!popup) return [];
    const maxRows = Math.max(0, Math.min(6, this.rows - 9));
    if (!maxRows) return [];
    const items = popup.items.slice(0, maxRows);
    const selected = Math.min(popup.index, items.length - 1);
    const lines = [];
    for (let i = 0; i < items.length; i += 1) {
      const item = items[i];
      const active = i === selected;
      const prefix = active ? ansi({ fg: P.accent, bold: true }, "› ") : "  ";
      const cmd = ansi(active ? { fg: P.bright, bold: true } : { fg: P.text }, item.cmd.padEnd(10));
      const desc = ansi({ fg: active ? P.text : P.muted }, item.desc);
      const raw = ` ${prefix}${cmd} ${desc}`;
      lines.push(applyBg(raw, active ? P.selectedBg : P.panelBg, boxW));
    }
    return lines;
  }

  buildWelcome(contentWidth, height) {
    const lines = [];
    if (!this.state.ready) {
      const spinner = ansi({ fg: P.accent }, this.spinner());
      const text = ansi({ fg: P.muted }, "正在连接豪源服务…");
      const raw = `${spinner} ${text}`;
      const left = Math.max(0, Math.floor((contentWidth - wcwidth(stripAnsi(raw))) / 2));
      const top = Math.max(0, Math.floor((height - 3) / 2));
      for (let i = 0; i < top; i += 1) lines.push("");
      lines.push(`${" ".repeat(left)}${raw}`);
      return lines.slice(0, height);
    }
    lines.push(gradientText(LOGO[0], P.cyan, P.accent2, { bold: true }));
    lines.push(gradientText(LOGO[1], P.accent, P.accent3, { bold: true }));
    lines.push("");
    lines.push(
      `${gradientText("豪源 HaoYuan", P.accent, P.accent3, { bold: true })}  ${this.keycap(`v${this.version}`)}`
    );
    lines.push(ansi({ fg: P.muted }, "AI 编程助手 · 终端对话"));
    lines.push(
      `  ${gradientText(
        "─".repeat(Math.min(44, Math.max(18, contentWidth - 12))),
        P.accent,
        P.accent2
      )}  `
    );
    lines.push("");
    if (contentWidth >= 68) {
      lines.push(
        this.keyHints([
          ["Enter", "发送"],
          ["Ctrl+J", "换行"],
          ["Ctrl+P", "命令"],
          ["Ctrl+X M", "模型"],
        ])
      );
    } else if (contentWidth >= 44) {
      lines.push(
        this.keyHints([
          ["/", "命令"],
          ["Ctrl+P", "面板"],
        ])
      );
    }
    if (contentWidth >= 58) {
      lines.push(ansi({ fg: P.faint }, "Markdown 渲染 · 工具卡片 · 思考折叠 · 审批弹窗"));
    }
    lines.push("");
    lines.push(
      `${ansi({ fg: P.yellow }, "●")} ${ansi({ fg: P.muted }, `提示  ${this.welcomeTip}`)}`
    );
    const centered = lines.map((line) => {
      const clipped = truncateAnsi(line, contentWidth);
      const visible = wcwidth(stripAnsi(clipped));
      const left = Math.max(0, Math.floor((contentWidth - visible) / 2));
      return left ? `${" ".repeat(left)}${clipped}` : clipped;
    });
    const top = Math.max(0, Math.floor((height - centered.length) / 2));
    const out = [];
    for (let i = 0; i < top; i += 1) out.push("");
    out.push(...centered);
    return out.slice(0, height);
  }

  renderItem(item, contentWidth) {
    const key = [
      contentWidth,
      item.type,
      hashText(item.content),
      hashText(item.reasoning),
      item.streaming ? 1 : 0,
      item.streaming || item.status === "running" ? this.spinnerIndex : "",
      this.state.showReasoning ? 1 : 0,
      item.status || "",
      item.ok == null ? "" : item.ok ? 1 : 0,
      hashText(item.summary),
      hashText(item.error),
      item.ms == null ? "" : item.ms,
      hashText(item.tool),
      hashText(item.args ? JSON.stringify(item.args) : ""),
      hashText(item.artifactPath),
      hashText(item.artifactTitle),
      hashText(item.path),
      item.stats ? `${item.stats.ms || 0}:${item.stats.tools || 0}` : "",
    ].join("|");
    if (item._cache && item._cache.key === key) return item._cache.lines;
    const lines = [];
    if (item.type === "user") {
      const wrapWidth = Math.max(4, contentWidth - 4);
      const bodyLines = renderStyledLines(item.content || "", { fg: P.bright }, wrapWidth);
      const prefix = ansi({ fg: P.accent, bold: true }, "❯ ");
      for (const line of bodyLines) {
        lines.push(applyBg(` ${prefix}${line}`, P.userBg, contentWidth));
      }
      if (item.error) {
        lines.push(
          `  ${ansi({ fg: P.red, bold: true }, "✗ 发送失败")} ${ansi({ fg: P.red }, item.error)}`
        );
      }
    } else if (item.type === "assistant") {
      const header =
        `${ansi({ fg: P.accent, bold: true }, "◆")} ${gradientText("HaoYuan", P.accent, P.accent2, {
          bold: true,
        })}` +
        (item.streaming
          ? ` ${ansi({ fg: P.yellow }, this.spinner())} ${ansi({ fg: P.yellow }, "生成中")}`
          : "");
      lines.push(header);
      if (item.reasoning && item.reasoning.trim()) {
        const allReasoning = renderStyledLines(
          item.reasoning,
          { fg: P.muted, italic: true },
          Math.max(4, contentWidth - 4)
        );
        const limit = item.streaming ? 8 : 2;
        const shown = this.state.showReasoning
          ? allReasoning
          : item.streaming
            ? allReasoning.slice(-limit)
            : allReasoning.slice(0, limit);
        lines.push(
          `${ansi({ fg: P.accent2, bold: true }, "  ∴")} ${ansi(
            { fg: P.muted },
            item.streaming ? `思考中 · ${allReasoning.length} 行` : `思考过程 · ${allReasoning.length} 行`
          )}`
        );
        for (const line of shown) {
          lines.push(`${ansi({ fg: P.border }, "  │ ")}${line}`);
        }
        if (item.streaming && !this.state.showReasoning && allReasoning.length > shown.length) {
          lines.push(ansi({ fg: P.faint }, `  └ … 仅显示最近 ${shown.length} 行 · Ctrl+O 展开`));
        } else if (!item.streaming) {
          if (allReasoning.length <= 2) {
            // short thoughts need no fold control
          } else if (this.state.showReasoning) {
            lines.push(ansi({ fg: P.faint }, "  └ 已展开全部 · Ctrl+O 折叠"));
          } else if (allReasoning.length > shown.length) {
            lines.push(
              ansi(
                { fg: P.faint },
                `  └ … 已折叠 ${allReasoning.length - shown.length} 行 · Ctrl+O 展开`
              )
            );
          }
        }
      }
      if (item.content && item.content.trim()) {
        lines.push(...renderMarkdown(item.content, Math.max(10, contentWidth), P));
      } else if (item.streaming && !item.reasoning) {
        lines.push(`  ${ansi({ fg: P.muted }, `${this.spinner()} 思考中…`)}`);
      }
      if (item.stats && !item.streaming && (item.stats.ms || item.stats.tools)) {
        const bits = [];
        if (item.stats.ms) bits.push(formatDuration(item.stats.ms));
        if (item.stats.tools) bits.push(`${item.stats.tools} 次工具调用`);
        lines.push(`  ${ansi({ fg: P.green }, "✦")} ${ansi({ fg: P.faint }, `完成 · ${bits.join(" · ")}`)}`);
      }
    } else if (item.type === "tool") {
      const meta = toolMeta(item.tool);
      const argsPreview = describeToolArgs(item.tool, item.args || {});
      const statusColor =
        item.status === "running" ? P.yellow : item.ok === false ? P.red : P.green;
      const icon =
        item.status === "running"
          ? ansi({ fg: P.yellow }, this.spinner())
          : item.ok === false
            ? ansi({ fg: P.red, bold: true }, "✗")
            : ansi({ fg: P.green, bold: true }, "✓");
      const toolIcon = ansi({ fg: statusColor === P.yellow ? P.yellow : meta.color }, meta.icon);
      let line = `  ${icon} ${toolIcon} ${ansi({ fg: P.bright, bold: true }, item.tool || "tool")}`;
      if (argsPreview) line += `  ${ansi({ fg: P.muted }, argsPreview)}`;
      if (item.ms != null) {
        line += `  ${ansi({ fg: P.faint }, "·")} ${ansi({ fg: P.muted }, formatDuration(item.ms))}`;
      }
      const detail = item.ok === false ? item.error || item.summary || "" : item.summary || "";
      if (detail && !/^(ok|done)$/i.test(detail)) {
        line += `  ${ansi(
          { fg: item.ok === false ? P.red : P.muted },
          `· ${clipText(oneLine(detail), 90)}`
        )}`;
      }
      lines.push(truncateAnsi(line, contentWidth));
      if (item.status !== "running" && item.ok === false && item.error && !/rejected/i.test(item.error)) {
        const errLines = renderStyledLines(item.error, { fg: P.red }, Math.max(4, contentWidth - 7)).slice(0, 3);
        for (const errLine of errLines) {
          lines.push(`${ansi({ fg: P.border }, "     │ ")}${errLine}`);
        }
      }
      if (item.artifactPath) {
        const pathPrefix = `${ansi({ fg: P.border }, "     ↳ ")}${ansi({ fg: P.accent2 }, "产物 ")}`;
        const pathWidth = Math.max(8, contentWidth - 9);
        const pathLines = wrapTokens(
          [{ text: item.artifactPath, style: { fg: P.cyan, underline: true } }],
          pathWidth
        );
        pathLines.forEach((pathLine, pathIndex) => {
          lines.push(
            pathIndex === 0
              ? `${pathPrefix}${pathLine}`
              : truncateAnsi(`${ansi({ fg: P.border }, "       ")}${pathLine}`, contentWidth)
          );
        });
      }
    } else if (item.type === "artifact") {
      lines.push(
        `${ansi({ fg: P.accent2, bold: true }, "◆")} ${ansi({ fg: P.bright, bold: true }, "产物")}  ${ansi(
          { fg: P.muted },
          item.kind === "plan" ? "计划文档" : item.kind || "文件"
        )}${item.title ? `  ${ansi({ fg: P.bright }, item.title)}` : ""}`
      );
      const pathLines = wrapTokens(
        [{ text: item.path || "", style: { fg: P.cyan, underline: true } }],
        Math.max(8, contentWidth - 5),
        { prefixFirst: ansi({ fg: P.border }, "  ↳ "), prefixRest: "    " }
      );
      lines.push(...pathLines);
    } else if (item.type === "system") {
      lines.push(
        `  ${ansi({ fg: P.accent2 }, "•")} ${ansi({ fg: P.muted }, truncateAnsi(item.content, contentWidth - 4))}`
      );
    } else if (item.type === "error") {
      const wrapped = renderStyledLines(item.content, { fg: P.red }, Math.max(4, contentWidth - 8));
      wrapped.forEach((line, index) => {
        lines.push(
          `${index === 0 ? `  ${ansi({ fg: P.red, bold: true }, "✗ 错误")} ` : "          "}${line}`
        );
      });
    }
    item._cache = { key, lines };
    return lines;
  }

  buildConversationLines(contentWidth) {
    const all = [];
    let previous = null;
    for (const item of this.state.items) {
      if (
        (item.type === "tool" && previous && previous.type === "tool") ||
        (item.type === "artifact" && previous && previous.type === "tool")
      ) {
        // tool batches and their artifact lines stay compact
      } else if (all.length) {
        all.push("");
      }
      all.push(...this.renderItem(item, contentWidth));
      previous = item;
    }
    return all;
  }

  cursorLine(field, width, placeholder = "") {
    const text = String((field && field.text) || "");
    const cursor = Math.max(0, Math.min(text.length, field && field.cursor != null ? field.cursor : text.length));
    const cursorStyle = { fg: P.cursorFg, bg: P.cursorBg, bold: true };
    if (!text) {
      return `${ansi(cursorStyle, " ")}${ansi(
        { fg: P.faint },
        placeholder ? ` ${truncateAnsi(placeholder, Math.max(1, width - 2))}` : ""
      )}`;
    }
    let before = text.slice(0, cursor);
    let after = text.slice(cursor);
    while (wcwidth(before) > Math.max(1, width - 2)) before = before.slice(1);
    let cp = after.codePointAt(0);
    let cursorChar = cp != null ? String.fromCodePoint(cp) : " ";
    let rest = cp != null ? after.slice(cursorChar.length) : "";
    const beforeWidth = wcwidth(before);
    const cursorWidth = wcwidth(cursorChar);
    rest = truncateAnsi(rest, Math.max(0, width - beforeWidth - cursorWidth));
    return (
      ansi({ fg: P.bright }, before) +
      ansi(cursorStyle, cursorChar) +
      ansi({ fg: P.bright }, rest)
    );
  }

  optionRow(text, selected, contentWidth) {
    if (selected) {
      const clipped = truncateAnsi(text, Math.max(1, contentWidth - 3));
      const raw = `${ansi({ fg: P.accent, bold: true }, " › ")}${ansi(
        { fg: P.bright, bold: true },
        clipped
      )}`;
      return applyBg(raw, P.selectedBg, contentWidth);
    }
    const clipped = truncateAnsi(text, Math.max(1, contentWidth - 3));
    return ansi({ fg: P.text }, `   ${clipped}`);
  }

  helpLines() {
    const keyRow = (key, desc) =>
      `  ${ansi({ fg: P.accent2, bold: true }, key.padEnd(22))}${ansi({ fg: P.muted }, desc)}`;
    return [
      ansi({ fg: P.accent, bold: true }, "键盘快捷键"),
      keyRow("Enter", "发送消息 / 确认弹窗"),
      keyRow("Ctrl+J / Shift+Enter", "插入换行"),
      keyRow("Esc", "中断任务 / 关闭弹窗 / 清空输入"),
      keyRow("Ctrl+C", "取消任务；空闲时退出"),
      keyRow("Ctrl+P", "打开命令面板"),
      keyRow("Ctrl+R", "搜索历史消息并填入输入框"),
      keyRow("Ctrl+O", "展开 / 折叠思考过程"),
      keyRow("Ctrl+B", "显示 / 隐藏右侧计划步骤栏"),
      keyRow("Ctrl+X N / M / L", "新建会话 / 切换模型 / 切换会话"),
      keyRow("PgUp / PgDn / 滚轮", "仅滚动对话区（输入框/侧栏固定）"),
      keyRow("↑ / ↓", "浏览输入历史 / 选择项目"),
      keyRow("Ctrl+U / Ctrl+K", "删除光标前 / 后内容"),
      keyRow("Ctrl+W", "删除前一个词"),
      keyRow("Ctrl+V / Shift+Insert", "粘贴剪贴板文本（部分终端用 Ctrl+Shift+V）"),
      "",
      ansi({ fg: P.accent, bold: true }, "终端命令"),
      `  ${ansi({ fg: P.bright, bold: true }, "/models")}          搜索并选择模型（/model x/y 直选）`,
      `  ${ansi({ fg: P.bright, bold: true }, "/new")}             新建会话`,
      `  ${ansi({ fg: P.bright, bold: true }, "/sessions")}        切换最近的会话`,
      `  ${ansi({ fg: P.bright, bold: true }, "/web")}             在浏览器打开当前会话`,
      `  ${ansi({ fg: P.bright, bold: true }, "/cancel")}          取消当前任务`,
      `  ${ansi({ fg: P.bright, bold: true }, "/update")}          检查并更新豪源`,
      `  ${ansi({ fg: P.bright, bold: true }, "/exit")}            退出终端对话（输入 exit / quit 同样退出）`,
    ];
  }

  windowList(modal, maxRows, rowBuilder, contentWidth) {
    const list = modal.filtered || [];
    if (!list.length) {
      modal.scrollTop = 0;
      return [];
    }
    modal.selected = Math.max(0, Math.min(modal.selected, list.length - 1));
    let top = modal.scrollTop || 0;
    if (modal.selected < top) top = modal.selected;
    if (modal.selected >= top + maxRows) top = modal.selected - maxRows + 1;
    top = Math.max(0, Math.min(top, Math.max(0, list.length - maxRows)));
    modal.scrollTop = top;
    const rows = [];
    for (let i = top; i < Math.min(list.length, top + maxRows); i += 1) {
      rows.push(rowBuilder(list[i], i, modal.selected === i, contentWidth));
    }
    return rows;
  }

  buildPlanSidebar(width, height) {
    const plan = this.state.plan;
    const steps = (plan && plan.steps) || [];
    if (!steps.length || height < 1) return [];
    const contentWidth = Math.max(8, width - 2);
    const stats = this.planStats();
    const raw = [];
    raw.push(
      `${ansi({ fg: P.accent2, bold: true }, "◎")} ${gradientText("执行计划", P.accent2, P.accent3, {
        bold: true,
      })}  ${ansi({ fg: P.faint }, `${stats.done}/${stats.total}`)}`
    );
    const titleLines = renderStyledLines(
      plan.title || "执行计划",
      { fg: P.bright, bold: true },
      contentWidth
    );
    raw.push(...titleLines.slice(0, 2));
    if (titleLines.length > 2) raw.push(ansi({ fg: P.faint }, "…"));
    const cellCount = Math.max(8, Math.min(14, contentWidth - 12));
    const filled = Math.max(0, Math.min(cellCount, Math.round((stats.percent / 100) * cellCount)));
    const bar =
      ansi({ fg: stats.color, bold: true }, "▰".repeat(filled)) +
      ansi({ fg: P.faint }, "▱".repeat(Math.max(0, cellCount - filled)));
    raw.push(
      `${bar} ${ansi({ fg: P.muted }, `${stats.percent}%`)}  ${ansi(
        { fg: stats.color, bold: true },
        `● ${stats.phase}`
      )}`
    );
    raw.push(applyBg("", P.panelBg, contentWidth));
    const currentIndex = steps.findIndex((step) => step.s === "doing");
    const fallbackIndex = currentIndex >= 0 ? currentIndex : steps.findIndex((step) => step.s === "pending");
    if (fallbackIndex >= 0) {
      const current = steps[fallbackIndex];
      raw.push(ansi({ fg: P.muted }, current.s === "doing" ? "当前步骤" : "下一步"));
      raw.push(
        ...wrapTokens([{ text: current.t, style: { fg: P.bright, bold: true } }], contentWidth, {
          prefixFirst: ansi({ fg: stats.color, bold: true }, "▸ "),
          prefixRest: "  ",
        })
      );
      if (current.note) {
        raw.push(...renderStyledLines(current.note, { fg: P.faint }, contentWidth));
      }
      raw.push(ansi({ fg: P.border }, "─".repeat(contentWidth)));
    }
    let currentLine = raw.length;
    for (let index = 0; index < steps.length; index += 1) {
      const step = steps[index];
      const status = step.s || "pending";
      let marker = "○";
      let markerStyle = { fg: P.faint };
      let titleStyle = { fg: P.text };
      if (status === "done") {
        marker = "✓";
        markerStyle = { fg: P.green, bold: true };
        titleStyle = { fg: P.muted };
      } else if (status === "doing") {
        marker = this.spinner();
        markerStyle = { fg: P.accent2, bold: true };
        titleStyle = { fg: P.bright, bold: true };
      } else if (status === "failed") {
        marker = "✗";
        markerStyle = { fg: P.red, bold: true };
        titleStyle = { fg: P.red };
      } else if (status === "skipped") {
        marker = "–";
        markerStyle = { fg: P.faint };
        titleStyle = { fg: P.faint, strike: true };
      }
      const prefix = ansi(markerStyle, `${marker} `);
      const wrapped = wrapTokens([{ text: step.t || `步骤 ${index + 1}`, style: titleStyle }], contentWidth, {
        prefixFirst: prefix,
        prefixRest: "  ",
      });
      if (index === fallbackIndex) currentLine = raw.length;
      if (index === currentIndex || status === "doing") {
        for (const line of wrapped) raw.push(applyBg(line, P.selectedBg, contentWidth));
      } else {
        raw.push(...wrapped);
      }
      if (step.note && status !== "done" && status !== "skipped") {
        raw.push(
          ...wrapTokens(
            [{ text: step.note, style: { fg: status === "failed" ? P.red : P.faint } }],
            contentWidth,
            { prefixFirst: "  · ", prefixRest: "    " }
          )
        );
      }
    }
    const available = Math.max(1, height - 1);
    let visible = raw;
    if (raw.length > available) {
      const target = Math.min(Math.max(0, currentLine), Math.max(0, raw.length - 1));
      const top = Math.max(0, Math.min(raw.length - available, target - Math.floor(available / 2)));
      visible = raw.slice(top, top + available);
      if (top > 0) visible[0] = ansi({ fg: P.faint }, "… 上方还有内容");
      if (top + available < raw.length) {
        visible[visible.length - 1] = ansi({ fg: P.faint }, `… 下方还有 ${raw.length - (top + available)} 行`);
      }
    }
    const lines = [];
    for (let index = 0; index < height - 1; index += 1) {
      const content = visible[index] !== undefined ? visible[index] : "";
      lines.push(applyBg(` ${truncateAnsi(content, contentWidth)}`, P.panelBg, width));
    }
    lines.push(
      applyBg(
        ` ${truncateAnsi(this.keyHints([["Ctrl+B", "隐藏"]]), contentWidth)}`,
        P.panelBg,
        width
      )
    );
    return lines;
  }

  buildModalLines(width, maxHeight) {
    const modal = this.state.modal;
    if (!modal) return { lines: [], width: 0 };
    const boxWidth = Math.max(
      16,
      Math.min(
        width - 4,
        modal.type === "help" ? 90 : modal.type === "approval" || modal.type === "question" ? 84 : 78
      )
    );
    const contentWidth = Math.max(8, boxWidth - 4);
    const maxBody = Math.max(2, maxHeight - 2);
    let title = modal.title || "";
    let body = [];
    let borderColor = P.borderFocus;
    const searchLine = (label, placeholder) => {
      const labelRaw = ansi({ fg: P.accent2, bold: true }, label);
      const labelWidth = wcwidth(label);
      return `${labelRaw}  ${this.cursorLine(
        modal.field,
        Math.max(6, contentWidth - labelWidth - 4),
        placeholder
      )}`;
    };

    if (modal.type === "approval") {
      const payload = modal.payload || {};
      const tool = payload.tool || "";
      borderColor = P.borderWarn;
      title = `◆ 权限确认 · ${tool}`;
      const args = payload.args || {};
      const argsPreview = describeToolArgs(tool, args);
      body.push(
        `${ansi({ fg: P.muted }, "工具  ")}${ansi({ fg: P.borderWarn, bold: true }, "◆")} ${ansi(
          { fg: P.bright, bold: true },
          tool
        )}${argsPreview ? `  ${ansi({ fg: P.muted }, argsPreview)}` : ""}`
      );
      const preview = String(payload.preview || "").trim();
      const pushPreview = (text, isDiff) => {
        body.push("");
        if (isDiff) {
          const stats = diffStats(text);
          const bits = [ansi({ fg: P.muted }, "变更预览")];
          if (stats.additions) bits.push(ansi({ fg: P.green, bold: true }, `+${stats.additions}`));
          if (stats.deletions) bits.push(ansi({ fg: P.red, bold: true }, `-${stats.deletions}`));
          body.push(bits.join("  "));
          const lines = renderDiffLines(text, Math.max(4, contentWidth), P);
          const limit = Math.max(1, Math.min(8, maxBody - 11));
          for (const line of lines.slice(0, limit)) body.push(line);
          if (lines.length > limit) body.push(ansi({ fg: P.faint }, "  …"));
        } else {
          body.push(ansi({ fg: P.muted }, "预览"));
          const lines = renderStyledLines(text, { fg: P.code }, Math.max(4, contentWidth - 2));
          const limit = Math.max(1, Math.min(6, maxBody - 11));
          for (const line of lines.slice(0, limit)) body.push(`  ${line}`);
          if (lines.length > limit) body.push(ansi({ fg: P.faint }, "  …"));
        }
      };
      if (preview) {
        const isDiff = /^(?:\+\+\+|---|@@|diff --git|[+-][^+-])/m.test(preview);
        pushPreview(preview, isDiff);
      } else if (tool === "make_plan" && args && (args.title || args.summary || args.sections)) {
        body.push("");
        body.push(ansi({ fg: P.muted }, "计划文档预览"));
        body.push(
          ...renderStyledLines(String(args.title || "方案计划书"), { fg: P.bright, bold: true }, contentWidth)
        );
        if (args.summary) {
          const summaryLines = renderStyledLines(
            String(args.summary),
            { fg: P.muted },
            Math.max(4, contentWidth - 2)
          );
          const limit = Math.max(1, Math.min(4, maxBody - 12));
          for (const line of summaryLines.slice(0, limit)) body.push(`  ${line}`);
          if (summaryLines.length > limit) body.push(ansi({ fg: P.faint }, "  …"));
        }
        const sections = Array.isArray(args.sections) ? args.sections : [];
        const kpis = Array.isArray(args.kpis) ? args.kpis : [];
        const meta = [];
        if (sections.length) meta.push(`${sections.length} 个章节`);
        if (kpis.length) meta.push(`${kpis.length} 个 KPI`);
        if (args.output_path) meta.push(`输出路径 ${args.output_path}`);
        if (meta.length) body.push(`  ${ansi({ fg: P.cyan }, meta.join(" · "))}`);
      } else if (args && Object.keys(args).length) {
        pushPreview(JSON.stringify(args, null, 2), false);
      }
      body.push("");
      const options = [
        { label: "允许本次操作", desc: "仅批准这一次工具调用" },
        { label: `本会话始终允许 ${tool}`, desc: "同类操作不再逐次确认" },
        { label: "本会话放行全部权限", desc: "后续高风险操作自动执行" },
        { label: "拒绝", desc: "跳过此操作并说明原因" },
      ];
      modal.selected = Math.max(0, Math.min(modal.selected || 0, options.length - 1));
      options.forEach((option, index) => {
        const text = `${index + 1}. ${option.label}  ${ansi({ fg: P.muted }, option.desc)}`;
        body.push(this.optionRow(text, index === modal.selected, contentWidth));
      });
      body.push("");
      body.push(
        modal.submitting
          ? `${ansi({ fg: P.yellow }, this.spinner())} ${ansi({ fg: P.yellow, bold: true }, "正在提交审批…")}`
          : this.keyHints([
              ["↑↓", "选择"],
              ["Enter", "确认"],
              ["1-4", "快捷"],
              ["Esc", "拒绝"],
            ])
      );
    } else if (modal.type === "question") {
      const payload = modal.payload || {};
      const args = payload.args || {};
      borderColor = P.cyan;
      title = "? 需要你的回答";
      const question = String(args.question || payload.preview || "").trim() || "需要你的确认";
      const context = String(args.context || "").trim();
      body.push(...renderStyledLines(question, { fg: P.bright, bold: true }, contentWidth));
      if (context) body.push(...renderStyledLines(context, { fg: P.muted }, contentWidth));
      body.push("");
      if (modal.focus === "input") {
        body.push(ansi({ fg: P.muted }, "自定义回答"));
        body.push(
          `${ansi({ fg: P.accent2, bold: true }, "› ")}${this.cursorLine(
            modal.input,
            Math.max(6, contentWidth - 2),
            "输入你的回答…"
          )}`
        );
      } else {
        const options = modal.options || [];
        modal.selected = Math.max(0, Math.min(modal.selected || 0, Math.max(0, options.length - 1)));
        const listRows = Math.max(1, maxBody - 6);
        const visible = this.windowList(
          modal,
          listRows,
          (option, index, selected, cw) => this.optionRow(`${index + 1}. ${option.label}`, selected, cw),
          contentWidth
        );
        body.push(...visible);
      }
      body.push("");
      if (modal.submitting) {
        body.push(`${ansi({ fg: P.yellow }, this.spinner())} ${ansi({ fg: P.yellow, bold: true }, "正在提交回答…")}`);
      } else if (modal.focus === "input") {
        body.push(this.keyHints([["Enter", "发送"], ["Esc", "返回选项"]]));
      } else {
        body.push(
          this.keyHints(
            modal.allowFreeText
              ? [["↑↓", "选择"], ["Enter", "确认"], ["输入", "自定义"], ["Esc", "取消"]]
              : [["↑↓", "选择"], ["Enter", "确认"], ["Esc", "取消"]]
          )
        );
      }
    } else if (modal.type === "models") {
      borderColor = P.borderFocus;
      title = "◇ 选择模型";
      body.push(searchLine("搜索", "输入模型名称筛选…"));
      body.push("");
      if (modal.loading) {
        body.push(`${ansi({ fg: P.accent }, this.spinner())} ${ansi({ fg: P.muted }, "正在加载模型列表…")}`);
      } else if (modal.error) {
        body.push(ansi({ fg: P.red, bold: true }, `✗ 加载失败: ${modal.error}`));
      } else if (!modal.filtered.length) {
        body.push(ansi({ fg: P.muted }, "没有匹配的模型"));
      } else {
        const listRows = Math.max(1, maxBody - 4);
        const current = this.currentModelLabel();
        body.push(
          ...this.windowList(
            modal,
            listRows,
            (option, index, selected, cw) => {
              const label = `${option.provider}/${option.model}`;
              const tags = [];
              if (label === current) tags.push(ansi({ fg: P.green, bold: true }, "当前"));
              if (option.mock) tags.push(ansi({ fg: P.cyan }, "本地调试"));
              else if (!option.configured) tags.push(ansi({ fg: P.red }, "Key 未配置"));
              else if (option.default) tags.push(ansi({ fg: P.muted }, "默认"));
              const text = `${label}${
                tags.length ? `  ${tags.join(ansi({ fg: P.faint }, " · "))}` : ""
              }`;
              return this.optionRow(text, selected, cw);
            },
            contentWidth
          )
        );
      }
      body.push("");
      const total = (modal.filtered || []).length;
      const position = total ? `${(modal.selected || 0) + 1}/${total}` : "0/0";
      body.push(
        modal.loading
          ? ansi({ fg: P.muted }, "正在加载…")
          : `${ansi({ fg: P.faint }, position)}  ${this.keyHints([
              ["↑↓", "选择"],
              ["Enter", "使用"],
              ["Esc", "取消"],
            ])}`
      );
    } else if (modal.type === "sessions") {
      borderColor = P.accent2;
      title = "◈ 切换会话";
      body.push(searchLine("搜索", "输入标题或会话 ID 筛选…"));
      body.push("");
      if (modal.loading) {
        body.push(`${ansi({ fg: P.accent }, this.spinner())} ${ansi({ fg: P.muted }, "正在加载会话列表…")}`);
      } else if (modal.error) {
        body.push(ansi({ fg: P.red, bold: true }, `✗ 加载失败: ${modal.error}`));
      } else if (!modal.filtered.length) {
        body.push(ansi({ fg: P.muted }, "没有匹配的会话"));
      } else {
        const listRows = Math.max(1, maxBody - 4);
        const statusText = {
          running: "运行中",
          queued: "排队中",
          waiting_input: "等待确认",
          done: "已完成",
          error: "失败",
          cancelled: "已取消",
          idle: "空闲",
        };
        const statusColor = {
          running: P.yellow,
          queued: P.yellow,
          waiting_input: P.borderWarn,
          done: P.green,
          error: P.red,
          cancelled: P.muted,
          idle: P.muted,
        };
        const kindText = {
          auto: "任务",
          dev: "开发",
          coding: "编码",
          plan: "方案",
          robot: "机器人",
          general: "对话",
        };
        body.push(
          ...this.windowList(
            modal,
            listRows,
            (session, index, selected, cw) => {
              const sessionTitle = displayTitle(session.title) || session.first_question || session.id;
              const tags = [];
              if (session.id === this.state.sessionId) tags.push(ansi({ fg: P.accent, bold: true }, "当前"));
              if (session.kind) tags.push(ansi({ fg: P.muted }, kindText[session.kind] || session.kind));
              const status = String(session.status || "").toLowerCase();
              if (status) {
                tags.push(
                  ansi({ fg: statusColor[status] || P.muted }, statusText[status] || status)
                );
              }
              const when = String(session.updated_at || "").slice(5, 16);
              if (when) tags.push(ansi({ fg: P.faint }, when));
              const text = `${sessionTitle}${
                tags.length ? `  ${tags.join(ansi({ fg: P.faint }, " · "))}` : ""
              }`;
              return this.optionRow(text, selected, cw);
            },
            contentWidth
          )
        );
      }
      body.push("");
      const total = (modal.filtered || []).length;
      const position = total ? `${(modal.selected || 0) + 1}/${total}` : "0/0";
      body.push(
        modal.loading
          ? ansi({ fg: P.muted }, "正在加载…")
          : `${ansi({ fg: P.faint }, position)}  ${this.keyHints([
              ["↑↓", "选择"],
              ["Enter", "切换"],
              ["Esc", "取消"],
            ])}`
      );
    } else if (modal.type === "commands") {
      borderColor = P.borderFocus;
      title = "› 命令面板";
      body.push(searchLine("搜索", "输入命令名称筛选…"));
      body.push("");
      if (!modal.filtered.length) {
        body.push(ansi({ fg: P.muted }, "没有匹配的命令"));
      } else {
        const listRows = Math.max(1, maxBody - 4);
        body.push(
          ...this.windowList(
            modal,
            listRows,
            (item, index, selected, cw) => {
              const cmd = ansi(selected ? { fg: P.bright, bold: true } : { fg: P.accent }, item.cmd.padEnd(11));
              const desc = ansi({ fg: selected ? P.text : P.muted }, item.desc);
              const shortcut = item.shortcut ? `  ${ansi({ fg: P.faint }, item.shortcut)}` : "";
              return this.optionRow(`${cmd} ${desc}${shortcut}`, selected, cw);
            },
            contentWidth
          )
        );
      }
      body.push("");
      const total = (modal.filtered || []).length;
      const position = total ? `${(modal.selected || 0) + 1}/${total}` : "0/0";
      body.push(
        `${ansi({ fg: P.faint }, position)}  ${this.keyHints([
          ["↑↓", "选择"],
          ["Enter", "执行"],
          ["Esc", "关闭"],
        ])}`
      );
    } else if (modal.type === "history") {
      borderColor = P.accent2;
      title = "↺ 搜索历史消息";
      body.push(searchLine("搜索", "输入关键词筛选历史输入…"));
      body.push("");
      if (!modal.filtered.length) {
        body.push(ansi({ fg: P.muted }, "没有匹配的历史消息"));
      } else {
        const listRows = Math.max(1, maxBody - 4);
        body.push(
          ...this.windowList(
            modal,
            listRows,
            (item, index, selected, cw) => {
              return this.optionRow(item.label, selected, cw);
            },
            contentWidth
          )
        );
      }
      body.push("");
      const total = (modal.filtered || []).length;
      const position = total ? `${(modal.selected || 0) + 1}/${total}` : "0/0";
      body.push(
        `${ansi({ fg: P.faint }, position)}  ${this.keyHints([
          ["↑↓", "选择"],
          ["Enter", "填入输入框"],
          ["Esc", "取消"],
        ])}`
      );
    } else if (modal.type === "help") {
      borderColor = P.accent2;
      title = "✦ 快捷键与命令";
      const all = this.helpLines();
      const rows = Math.max(1, maxBody - 1);
      const maxTop = Math.max(0, all.length - rows);
      modal.scrollTop = Math.max(0, Math.min(modal.scrollTop || 0, maxTop));
      body.push(...all.slice(modal.scrollTop, modal.scrollTop + rows));
      const from = all.length ? modal.scrollTop + 1 : 0;
      const to = Math.min(all.length, modal.scrollTop + rows);
      body.push(
        `${ansi({ fg: P.faint }, `${from}-${to}/${all.length}`)}  ${this.keyHints([
          ["↑↓", "滚动"],
          ["Esc", "关闭"],
        ])}`
      );
    } else if (modal.type === "confirm") {
      borderColor = P.borderWarn;
      title = `! ${modal.title || "确认"}`;
      const messageLines = renderStyledLines(modal.message || "", { fg: P.text }, contentWidth);
      const maxMessage = Math.max(1, maxBody - 5);
      body.push(...messageLines.slice(0, maxMessage));
      if (messageLines.length > maxMessage) body.push(ansi({ fg: P.faint }, "…"));
      body.push("");
      const options = modal.options || [];
      modal.selected = Math.max(0, Math.min(modal.selected || 0, Math.max(0, options.length - 1)));
      options.forEach((option, index) => {
        body.push(this.optionRow(option, index === modal.selected, contentWidth));
      });
      body.push("");
      body.push(
        this.keyHints([
          ["←→", "选择"],
          ["Enter", "确认"],
          ["Esc", "取消"],
        ])
      );
    }

    if (body.length > maxBody) {
      body = body.slice(0, maxBody - 1);
      body.push(ansi({ fg: P.faint }, "…"));
    }
    const clippedTitle = truncateAnsi(title, Math.max(1, boxWidth - 6));
    const titleWidth = wcwidth(stripAnsi(clippedTitle));
    const dashes = Math.max(0, boxWidth - 5 - titleWidth);
    const top =
      ansi({ fg: borderColor, bold: true }, "╭─ ") +
      ansi({ fg: P.bright, bold: true }, clippedTitle) +
      ansi({ fg: borderColor, bold: true }, ` ${"─".repeat(dashes)}╮`);
    const bottom = ansi({ fg: borderColor, bold: true }, `╰${"─".repeat(boxWidth - 2)}╯`);
    const border = ansi({ fg: borderColor }, "│");
    const lines = [top];
    for (const line of body) {
      lines.push(
        `${border}${applyBg(` ${truncateAnsi(line, contentWidth)}`, P.panelBg, boxWidth - 2)}${border}`
      );
    }
    lines.push(bottom);
    return { lines, width: boxWidth };
  }

  render() {
    if (this.closing) return;
    const W = Math.max(20, this.cols || 80);
    const H = Math.max(8, this.rows || 24);
    const sidebarWidth = this.sidebarWidthFor(W);
    const hasSidebar = sidebarWidth > 0;
    const mainWidth = hasSidebar ? Math.max(20, W - sidebarWidth - 3) : W;
    const contentWidth = Math.max(16, Math.min(mainWidth - 4, 92));
    const contentLeft = Math.max(1, Math.floor((mainWidth - contentWidth) / 2));
    const rows = new Array(H).fill("");
    rows[0] = this.buildHeader(W);
    rows[H - 1] = this.buildFooter(W);
    rows[H - 2] = this.buildHint(W);

    const prompt = this.buildPrompt(mainWidth);
    const promptHeight = prompt.lines.length;
    const promptEnd = H - 3;
    const promptStart = promptEnd - promptHeight + 1;
    for (let i = 0; i < prompt.lines.length; i += 1) {
      rows[promptStart + i] = `${" ".repeat(prompt.left)}${prompt.lines[i]}`;
    }

    const popupLines = this.state.modal ? [] : this.buildPopup(mainWidth, prompt.width);
    let popupHeight = popupLines.length;
    const viewportStart = 1;
    const popupEnd = promptStart - 1;
    let popupStart = popupEnd - popupHeight + 1;
    if (popupHeight > 0 && popupStart < 2) {
      popupHeight = Math.max(0, popupEnd - 2 + 1);
      popupStart = popupEnd - popupHeight + 1;
    }
    for (let i = 0; i < popupHeight; i += 1) {
      rows[popupStart + i] = `${" ".repeat(prompt.left)}${popupLines[i]}`;
    }

    const viewportEnd = popupHeight > 0 ? popupStart - 1 : promptStart - 1;
    const viewportHeight = Math.max(1, viewportEnd - viewportStart + 1);
    let vlines;
    if (!this.state.items.length) {
      vlines = this.buildWelcome(contentWidth, viewportHeight);
    } else {
      const all = this.buildConversationLines(contentWidth);
      const maxScroll = Math.max(0, all.length - viewportHeight);
      this.lastMaxScroll = maxScroll;
      this.state.scrollOffset = Math.max(0, Math.min(this.state.scrollOffset, maxScroll));
      const start = Math.max(0, all.length - viewportHeight - this.state.scrollOffset);
      vlines = all.slice(start, start + viewportHeight);
    }
    for (let i = 0; i < Math.min(viewportHeight, vlines.length); i += 1) {
      rows[viewportStart + i] = `${" ".repeat(contentLeft)}${vlines[i]}`;
    }

    if (this.state.modal) {
      const areaTop = 1;
      const areaHeight = Math.max(1, promptStart - 1);
      const { lines: modalLines, width: modalWidth } = this.buildModalLines(mainWidth, areaHeight);
      if (modalLines.length) {
        const left = Math.max(0, Math.floor((mainWidth - modalWidth) / 2));
        const top = areaTop + Math.max(0, Math.floor((areaHeight - modalLines.length) / 2));
        for (let i = 0; i < modalLines.length; i += 1) {
          const y = top + i;
          if (y >= 0 && y < promptStart && y < H - 2) {
            rows[y] = `${" ".repeat(left)}${modalLines[i]}`;
          }
        }
      }
    }

    if (hasSidebar) {
      const sidebarHeight = Math.max(1, H - 3);
      const sidebarLines = this.buildPlanSidebar(sidebarWidth, sidebarHeight);
      const separator = ansi({ fg: P.border }, "│");
      for (let y = 1; y <= H - 3; y += 1) {
        const mainRow = padAnsi(rows[y] || "", mainWidth);
        const sideLine = sidebarLines[y - 1] || applyBg("", P.panelBg, sidebarWidth);
        rows[y] = `${mainRow}${separator} ${sideLine} `;
      }
    }

    const cursorScreenRow = Math.min(
      H - 1,
      Math.max(0, promptStart + (prompt.cursorRow == null ? 0 : prompt.cursorRow))
    );
    const cursorScreenCol = Math.min(
      W - 1,
      Math.max(0, prompt.left + (prompt.cursorCol == null ? 3 : prompt.cursorCol))
    );
    let out = "\x1b[?2026h";
    for (let i = 0; i < H; i += 1) {
      out += `\x1b[${i + 1};1H\x1b[2K${truncateAnsi(rows[i] || "", W)}`;
    }
    out += `\x1b[J\x1b[${cursorScreenRow + 1};${cursorScreenCol + 1}H\x1b[?2026l`;
    process.stdout.write(out);
  }
}

async function runTui(options) {
  const app = new TuiApp(options);
  return app.start();
}

module.exports = { TuiApp, runTui, COMMANDS };
