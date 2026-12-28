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

const TIP_KEYS = ["tip1", "tip2", "tip3", "tip4", "tip5", "tip6", "tip7"];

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

function sessionTimestamp(value) {
  const text = String(value || "").trim();
  if (!text) return null;
  const date = new Date(text.includes("T") ? text : text.replace(" ", "T"));
  return Number.isNaN(date.getTime()) ? null : date;
}

function sessionGroupLabel(value, locale = "zh-CN") {
  const date = sessionTimestamp(value);
  if (!date) return tr(locale, "groupOlder");
  const now = new Date();
  const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const stamp = date.getTime();
  if (stamp >= startToday) return tr(locale, "groupToday");
  if (stamp >= startToday - 86400000) return tr(locale, "groupYesterday");
  if (stamp >= startToday - 6 * 86400000) return tr(locale, "groupWeek");
  return tr(locale, "groupOlder");
}

function sessionTimeLabel(value, locale = "zh-CN") {
  const date = sessionTimestamp(value);
  if (!date) return "";
  const diff = Math.max(0, Date.now() - date.getTime());
  if (diff < 60000) return tr(locale, "timeJustNow");
  if (diff < 3600000) return tr(locale, "timeMin", { n: Math.floor(diff / 60000) });
  if (diff < 86400000) return tr(locale, "timeHour", { n: Math.floor(diff / 3600000) });
  if (diff < 7 * 86400000) return tr(locale, "timeDay", { n: Math.floor(diff / 86400000) });
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${month}-${day}`;
}

function localTimestamp(date = new Date()) {
  const pad = (value) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(
    date.getHours()
  )}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}

const COMMANDS = [
  { id: "new", cmd: "/new", title: "新建会话", desc: "创建一个新的空白会话", shortcut: "Ctrl+X N" },
  { id: "models", cmd: "/models", title: "切换模型", desc: "搜索并选择当前会话使用的模型", shortcut: "Ctrl+X M" },
  { id: "model", cmd: "/model", title: "指定模型", desc: "直接切换模型，如 /model deepseek/deepseek-flash", shortcut: "" },
  { id: "sessions", cmd: "/sessions", title: "切换会话", desc: "打开最近的会话历史并继续对话", shortcut: "Ctrl+X L" },
  { id: "history", cmd: "/history", title: "会话历史", desc: "聚焦左侧会话历史栏并搜索", shortcut: "Ctrl+F" },
  { id: "language", cmd: "/language", title: "语言", desc: "切换终端界面语言", shortcut: "" },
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

function matchLocaleCode(value) {
  const raw = String(value || "").trim().replace(/_/g, "-").toLowerCase();
  if (!raw || raw === "c" || raw === "posix") return "";
  if (raw.startsWith("zh-tw") || raw.startsWith("zh-hk") || raw.startsWith("zh-mo") || raw.startsWith("zh-hant")) {
    return "zh-TW";
  }
  if (raw.startsWith("zh")) return "zh-CN";
  if (raw === "pt" || raw.startsWith("pt-br") || raw.startsWith("pt-")) return "pt-BR";
  for (const item of TUI_LANGUAGES) {
    const code = item.code.toLowerCase();
    if (raw === code || raw.startsWith(`${code}-`) || raw.startsWith(`${code}.`)) return item.code;
  }
  const base = raw.split(/[-.]/)[0];
  const match = TUI_LANGUAGES.find((item) => item.code.toLowerCase().split("-")[0] === base);
  return match ? match.code : "";
}

function detectRegionLocale() {
  const candidates = [];
  try {
    const intl = Intl.DateTimeFormat().resolvedOptions().locale;
    if (intl) candidates.push(intl);
  } catch {
    /* ignore Intl failure */
  }
  if (process.platform === "win32" && !candidates.length) {
    try {
      const result = spawnSync(
        "powershell.exe",
        ["-NoProfile", "-Command", "[Console]::OutputEncoding=[Text.Encoding]::UTF8; (Get-Culture).Name"],
        { encoding: "utf8", timeout: 1500, stdio: ["ignore", "pipe", "ignore"], windowsHide: true }
      );
      if (result && result.status === 0 && String(result.stdout || "").trim()) {
        candidates.push(String(result.stdout || "").trim());
      }
    } catch {
      /* ignore culture lookup failure */
    }
  }
  for (const key of ["LC_ALL", "LC_MESSAGES", "LANG"]) {
    const value = String(process.env[key] || "").trim();
    if (value) candidates.push(value);
  }
  return candidates;
}

function detectLocale() {
  const explicit = String(process.env.HAOYUAN_LOCALE || "").trim();
  if (explicit) return normalizeLocaleCode(explicit);
  const candidates = detectRegionLocale();
  for (const candidate of candidates) {
    const matched = matchLocaleCode(candidate);
    if (matched) return matched;
  }
  return candidates.length ? "en" : "zh-CN";
}

function resolveInitialLocale(options = {}, prefs = loadTuiPrefs(), env = process.env, detector = detectLocale) {
  const explicit = String((options && options.locale) || "").trim();
  const envLocale = String((env && env.HAOYUAN_LOCALE) || "").trim();
  const saved = String((prefs && prefs.locale) || "").trim();
  const candidate = explicit || envLocale || saved || detector();
  return normalizeLocaleCode(candidate);
}

const TUI_LANGUAGES = [
  { code: "zh-CN", label: "简体中文", short: "中" },
  { code: "zh-TW", label: "繁體中文", short: "繁" },
  { code: "en", label: "English", short: "EN" },
  { code: "ja", label: "日本語", short: "日" },
  { code: "de", label: "Deutsch", short: "DE" },
  { code: "ko", label: "한국어", short: "한" },
  { code: "fr", label: "Français", short: "FR" },
  { code: "es", label: "Español", short: "ES" },
  { code: "pt-BR", label: "Português (Brasil)", short: "PT" },
  { code: "it", label: "Italiano", short: "IT" },
  { code: "pl", label: "Polski", short: "PL" },
];

const UI_STRINGS = {
  "zh-CN": {
    statusWaiting: "待确认",
    statusRunning: "运行中",
    statusReady: "就绪",
    historyHide: "收起历史",
    historyShow: "显示历史",
    historyTitle: "会话历史",
    historyCollapse: "收起",
    historyFilterPlaceholder: "输入关键词筛选…",
    historyLoading: "正在加载会话…",
    historyLoadFailed: "加载失败: ",
    historyNoMatch: "没有匹配的会话",
    historyEmpty: "暂无历史会话",
    historyEmptyHint: "输入 /new 创建新会话",
    historyUntitled: "未命名会话",
    historyAbove: "… 上方还有内容",
    historyBelow: "… 下方还有 {n} 行",
    historySelect: "选择",
    historyOpen: "打开",
    historyBack: "返回",
    historySearch: "搜索",
    historyFocus: "聚焦",
    groupToday: "今天",
    groupYesterday: "昨天",
    groupWeek: "近 7 天",
    groupOlder: "更早",
    timeJustNow: "刚刚",
    timeMin: "{n}分",
    timeHour: "{n}时",
    timeDay: "{n}天",
    taskbarTitle: "任务栏",
    taskbarHide: "隐藏",
    taskbarWaiting: "等待确认",
    taskbarConnecting: "连接中",
    taskbarIdle: "空闲",
    phaseDone: "已完成",
    phaseDoing: "执行中",
    phasePending: "待执行",
    phaseFailed: "有失败项",
    planTitle: "执行计划",
    planCurrent: "当前焦点",
    planNext: "下一步",
    planProgress: "步骤进度",
    planProgressRight: "{done}/{total} 完成",
    planEmptyTitle: "暂无执行计划",
    planEmptyDesc: "处理复杂任务时，豪源会自动拆解步骤，并在这里实时显示规划与执行进度。",
    artifacts: "最近产物",
    sessionSection: "当前会话",
    model: "模型",
    workspace: "目录",
    branch: "分支",
    stepDone: "完成",
    stepDoing: "执行中",
    stepFailed: "失败",
    stepSkipped: "跳过",
    stepPending: "待执行",
    stepNumber: "步骤 {n}",
    artifactFallback: "产物",
    languageSection: "语言",
    languageHint: "点击切换",
    languageTitle: "语言",
    languageSearchPlaceholder: "输入语言名称筛选…",
    languageCurrent: "当前",
    languageSearch: "搜索",
    languageChanged: "语言已切换为 {language}",
    inputPlaceholderBusy: "任务进行中，可继续输入以追加消息…",
    inputPlaceholderIdle: "发送消息开始对话，或输入 / 查看命令…",
    hintHistory: "▸ 会话历史",
    hintHistoryDefault: "输入关键词筛选 · ↑↓ 选择 · Enter 打开 · Esc 返回",
    hintHistoryFilter: "筛选：{query}",
    hintSelect: "选择",
    hintOpen: "打开",
    hintBack: "返回",
    hintSearch: "搜索",
    hintFocus: "聚焦",
    copyChars: "已复制 {n} 个字符",
    actThinking: "思考中",
    actAnalyzing: "分析中",
    actPlanning: "规划中",
    actOrganizing: "组织回答",
    actReasoning: "推理中",
    actTidying: "整理思路",
    actCancelling: "正在取消",
    actWaiting: "等待确认",
    actExecuting: "执行 {tool}",
    actGenerating: "生成回答",
    actDeepThinking: "深度思考",
    actProcessing: "处理中",
    sessionNew: "新会话",
    welcomeBrand: "豪源 HaoYuan",
    welcomeConnecting: "正在连接豪源服务…",
    welcomeTagline: "AI 编程助手 · 终端对话",
    welcomeFeatures: "Markdown 渲染 · 工具卡片 · 思考折叠 · 审批弹窗",
    welcomeTip: "提示",
    tip1: "输入 / 查看命令，Ctrl+P 打开命令面板",
    tip2: "Ctrl+X M 切换模型，Ctrl+X N 新建会话",
    tip3: "Ctrl+J 或 Shift+Enter 插入多行消息，输入框支持鼠标拖选复制",
    tip4: "Ctrl+R 搜索历史，Ctrl+O 展开思考过程",
    tip5: "点击左上角「◀ 收起历史 / ▶ 显示历史」或左栏“◀ 收起”隐藏/展开历史栏",
    tip6: "Esc 中断当前任务，PgUp/PgDn 滚动对话",
    tip7: "输入 /sessions 打开最近的会话历史",
    keySend: "发送",
    keyNewline: "换行",
    keyCommands: "命令",
    keyModel: "模型",
    keyAbort: "中断",
    keyCancel: "取消",
    keyViewing: "↑ 回看 {pct}%",
    keyToBottom: "PgDn 回到底部",
    slowNotice: "· 上游仍在处理，可按 Esc 取消",
    assistantGenerating: "生成中",
    reasoningStreaming: "思考中 · {n} 行",
    reasoningDone: "思考过程 · {n} 行",
    reasoningLast: "… 仅显示最近 {n} 行 · Ctrl+O 展开",
    reasoningAll: "已展开全部 · Ctrl+O 折叠",
    reasoningFolded: "已折叠 {n} 行 · Ctrl+O 展开",
    thinkingNow: "思考中…",
    doneDetails: "完成 · {details}",
    toolCount: "{n} 次工具调用",
    artifactLabel: "产物",
    planDoc: "计划文档",
    fileLabel: "文件",
    errorLabel: "错误",
    sendFailed: "发送失败",
    cmdNewTitle: "新建会话",
    cmdNewDesc: "创建一个新的空白会话",
    cmdModelsTitle: "切换模型",
    cmdModelsDesc: "搜索并选择当前会话使用的模型",
    cmdModelTitle: "指定模型",
    cmdModelDesc: "直接切换模型，如 /model deepseek/deepseek-flash",
    cmdSessionsTitle: "切换会话",
    cmdSessionsDesc: "打开最近的会话历史并继续对话",
    cmdHistoryTitle: "会话历史",
    cmdHistoryDesc: "聚焦左侧会话历史栏并搜索",
    cmdLanguageTitle: "语言",
    cmdLanguageDesc: "切换终端界面语言",
    cmdWebTitle: "在浏览器打开",
    cmdWebDesc: "在网页工作台打开当前会话",
    cmdCancelTitle: "取消当前任务",
    cmdCancelDesc: "停止正在运行的 AI 任务",
    cmdHelpTitle: "帮助",
    cmdHelpDesc: "查看快捷键与终端命令",
    cmdUpdateTitle: "检查更新",
    cmdUpdateDesc: "检查并应用豪源更新",
    cmdExitTitle: "退出",
    cmdExitDesc: "退出终端对话",
  },
  "zh-TW": {
    statusWaiting: "待確認",
    statusRunning: "執行中",
    statusReady: "就緒",
    historyHide: "收起歷史",
    historyShow: "顯示歷史",
    historyTitle: "會話歷史",
    historyCollapse: "收起",
    historyFilterPlaceholder: "輸入關鍵字篩選…",
    historyLoading: "正在載入會話…",
    historyLoadFailed: "載入失敗: ",
    historyNoMatch: "沒有符合的會話",
    historyEmpty: "暫無歷史會話",
    historyEmptyHint: "輸入 /new 建立新會話",
    historyUntitled: "未命名會話",
    historyAbove: "… 上方還有內容",
    historyBelow: "… 下方還有 {n} 行",
    historySelect: "選擇",
    historyOpen: "開啟",
    historyBack: "返回",
    historySearch: "搜尋",
    historyFocus: "聚焦",
    groupToday: "今天",
    groupYesterday: "昨天",
    groupWeek: "近 7 天",
    groupOlder: "更早",
    timeJustNow: "剛剛",
    timeMin: "{n}分",
    timeHour: "{n}時",
    timeDay: "{n}天",
    taskbarTitle: "任務欄",
    taskbarHide: "隱藏",
    taskbarWaiting: "等待確認",
    taskbarConnecting: "連線中",
    taskbarIdle: "閒置",
    phaseDone: "已完成",
    phaseDoing: "執行中",
    phasePending: "待執行",
    phaseFailed: "有失敗項目",
    planTitle: "執行計畫",
    planCurrent: "目前焦點",
    planNext: "下一步",
    planProgress: "步驟進度",
    planProgressRight: "{done}/{total} 完成",
    planEmptyTitle: "暫無執行計畫",
    planEmptyDesc: "處理複雜任務時，豪源會自動拆解步驟，並在這裡即時顯示規劃與執行進度。",
    artifacts: "最近產物",
    sessionSection: "目前會話",
    model: "模型",
    workspace: "目錄",
    branch: "分支",
    stepDone: "完成",
    stepDoing: "執行中",
    stepFailed: "失敗",
    stepSkipped: "跳過",
    stepPending: "待執行",
    stepNumber: "步驟 {n}",
    artifactFallback: "產物",
    languageSection: "語言",
    languageHint: "點擊切換",
    languageTitle: "語言",
    languageSearchPlaceholder: "輸入語言名稱篩選…",
    languageCurrent: "目前",
    languageSearch: "搜尋",
    languageChanged: "語言已切換為 {language}",
    inputPlaceholderBusy: "任務進行中，可繼續輸入以附加訊息…",
    inputPlaceholderIdle: "傳送訊息開始對話，或輸入 / 查看指令…",
    hintHistory: "▸ 會話歷史",
    hintHistoryDefault: "輸入關鍵字篩選 · ↑↓ 選擇 · Enter 開啟 · Esc 返回",
    hintHistoryFilter: "篩選：{query}",
    hintSelect: "選擇",
    hintOpen: "開啟",
    hintBack: "返回",
    hintSearch: "搜尋",
    hintFocus: "聚焦",
    copyChars: "已複製 {n} 個字元",
    actThinking: "思考中",
    actAnalyzing: "分析中",
    actPlanning: "規劃中",
    actOrganizing: "組織回答",
    actReasoning: "推理中",
    actTidying: "整理思路",
    actCancelling: "正在取消",
    actWaiting: "等待確認",
    actExecuting: "執行 {tool}",
    actGenerating: "產生回答",
    actDeepThinking: "深度思考",
    actProcessing: "處理中",
    sessionNew: "新會話",
    welcomeBrand: "豪源 HaoYuan",
    welcomeConnecting: "正在連線豪源服務…",
    welcomeTagline: "AI 程式設計助手 · 終端對話",
    welcomeFeatures: "Markdown 渲染 · 工具卡片 · 思考摺疊 · 審批視窗",
    welcomeTip: "提示",
    tip1: "輸入 / 查看指令，Ctrl+P 開啟指令面板",
    tip2: "Ctrl+X M 切換模型，Ctrl+X N 建立新會話",
    tip3: "Ctrl+J 或 Shift+Enter 插入多行訊息，輸入框支援滑鼠拖曳選取複製",
    tip4: "Ctrl+R 搜尋歷史，Ctrl+O 展開思考過程",
    tip5: "點擊左上角「◀ 收起歷史 / ▶ 顯示歷史」或左欄「◀ 收起」隱藏/展開歷史欄",
    tip6: "Esc 中斷目前任務，PgUp/PgDn 捲動對話",
    tip7: "輸入 /sessions 開啟最近的會話歷史",
    keySend: "傳送",
    keyNewline: "換行",
    keyCommands: "指令",
    keyModel: "模型",
    keyAbort: "中斷",
    keyCancel: "取消",
    keyViewing: "↑ 回看 {pct}%",
    keyToBottom: "PgDn 回到底部",
    slowNotice: "· 上游仍在處理，可按 Esc 取消",
    assistantGenerating: "產生中",
    reasoningStreaming: "思考中 · {n} 行",
    reasoningDone: "思考過程 · {n} 行",
    reasoningLast: "… 僅顯示最近 {n} 行 · Ctrl+O 展開",
    reasoningAll: "已展開全部 · Ctrl+O 摺疊",
    reasoningFolded: "已摺疊 {n} 行 · Ctrl+O 展開",
    thinkingNow: "思考中…",
    doneDetails: "完成 · {details}",
    toolCount: "{n} 次工具呼叫",
    artifactLabel: "產物",
    planDoc: "計畫文件",
    fileLabel: "檔案",
    errorLabel: "錯誤",
    sendFailed: "傳送失敗",
    cmdNewTitle: "新建會話",
    cmdNewDesc: "建立一個新的空白會話",
    cmdModelsTitle: "切換模型",
    cmdModelsDesc: "搜尋並選擇目前會話使用的模型",
    cmdModelTitle: "指定模型",
    cmdModelDesc: "直接切換模型，如 /model deepseek/deepseek-flash",
    cmdSessionsTitle: "切換會話",
    cmdSessionsDesc: "開啟最近的會話歷史並繼續對話",
    cmdHistoryTitle: "會話歷史",
    cmdHistoryDesc: "聚焦左側會話歷史欄並搜尋",
    cmdLanguageTitle: "語言",
    cmdLanguageDesc: "切換終端介面語言",
    cmdWebTitle: "在瀏覽器開啟",
    cmdWebDesc: "在網頁工作台開啟目前會話",
    cmdCancelTitle: "取消目前任務",
    cmdCancelDesc: "停止正在執行的 AI 任務",
    cmdHelpTitle: "說明",
    cmdHelpDesc: "查看快捷鍵與終端指令",
    cmdUpdateTitle: "檢查更新",
    cmdUpdateDesc: "檢查並套用豪源更新",
    cmdExitTitle: "結束",
    cmdExitDesc: "結束終端對話",
  },
  en: {
    statusWaiting: "Waiting",
    statusRunning: "Running",
    statusReady: "Ready",
    historyHide: "Hide history",
    historyShow: "Show history",
    historyTitle: "Sessions",
    historyCollapse: "Hide",
    historyFilterPlaceholder: "Filter sessions…",
    historyLoading: "Loading sessions…",
    historyLoadFailed: "Load failed: ",
    historyNoMatch: "No matching sessions",
    historyEmpty: "No sessions yet",
    historyEmptyHint: "Type /new to create a session",
    historyUntitled: "Untitled session",
    historyAbove: "… more above",
    historyBelow: "… {n} lines below",
    historySelect: "Select",
    historyOpen: "Open",
    historyBack: "Back",
    historySearch: "Search",
    historyFocus: "Focus",
    groupToday: "Today",
    groupYesterday: "Yesterday",
    groupWeek: "Last 7 days",
    groupOlder: "Older",
    timeJustNow: "just now",
    timeMin: "{n}m",
    timeHour: "{n}h",
    timeDay: "{n}d",
    taskbarTitle: "Taskbar",
    taskbarHide: "Hide",
    taskbarWaiting: "Waiting",
    taskbarConnecting: "Connecting",
    taskbarIdle: "Idle",
    phaseDone: "Done",
    phaseDoing: "Running",
    phasePending: "Pending",
    phaseFailed: "Has failures",
    planTitle: "Plan",
    planCurrent: "Current focus",
    planNext: "Next",
    planProgress: "Steps",
    planProgressRight: "{done}/{total} done",
    planEmptyTitle: "No active plan",
    planEmptyDesc: "For complex tasks, HaoYuan breaks work into steps and tracks progress here.",
    artifacts: "Recent artifacts",
    sessionSection: "Session",
    model: "Model",
    workspace: "Workspace",
    branch: "Branch",
    stepDone: "Done",
    stepDoing: "Running",
    stepFailed: "Failed",
    stepSkipped: "Skipped",
    stepPending: "Pending",
    stepNumber: "Step {n}",
    artifactFallback: "Artifact",
    languageSection: "Language",
    languageHint: "Click to switch",
    languageTitle: "Language",
    languageSearchPlaceholder: "Filter languages…",
    languageCurrent: "Current",
    languageSearch: "Search",
    languageChanged: "Language switched to {language}",
    inputPlaceholderBusy: "Task running — type to append a message…",
    inputPlaceholderIdle: "Send a message, or type / for commands…",
    hintHistory: "▸ Session history",
    hintHistoryDefault: "Type to filter · ↑↓ select · Enter open · Esc back",
    hintHistoryFilter: "Filter: {query}",
    hintSelect: "Select",
    hintOpen: "Open",
    hintBack: "Back",
    hintSearch: "Search",
    hintFocus: "Focus",
    copyChars: "Copied {n} characters",
    actThinking: "Thinking",
    actAnalyzing: "Analyzing",
    actPlanning: "Planning",
    actOrganizing: "Composing",
    actReasoning: "Reasoning",
    actTidying: "Refining",
    actCancelling: "Cancelling",
    actWaiting: "Waiting",
    actExecuting: "Running {tool}",
    actGenerating: "Writing answer",
    actDeepThinking: "Thinking deeply",
    actProcessing: "Working",
    sessionNew: "New session",
    welcomeBrand: "HaoYuan",
    welcomeConnecting: "Connecting to HaoYuan…",
    welcomeTagline: "AI coding assistant · Terminal chat",
    welcomeFeatures: "Markdown rendering · Tool cards · Reasoning fold · Approval dialogs",
    welcomeTip: "Tip",
    tip1: "Type / for commands · Ctrl+P opens the command palette",
    tip2: "Ctrl+X M switches model · Ctrl+X N creates a session",
    tip3: "Ctrl+J / Shift+Enter inserts a new line · drag in the input box to copy",
    tip4: "Ctrl+R searches history · Ctrl+O expands reasoning",
    tip5: "Click “◀ Hide history / ▶ Show history” or the sidebar “◀ Hide” to toggle history",
    tip6: "Esc cancels the current task · PgUp/PgDn scrolls the conversation",
    tip7: "Type /sessions to open recent session history",
    keySend: "Send",
    keyNewline: "New line",
    keyCommands: "Commands",
    keyModel: "Model",
    keyAbort: "Abort",
    keyCancel: "Cancel",
    keyViewing: "↑ Viewing {pct}%",
    keyToBottom: "PgDn to bottom",
    slowNotice: "· Upstream still working — press Esc to cancel",
    assistantGenerating: "Generating",
    reasoningStreaming: "Thinking · {n} lines",
    reasoningDone: "Reasoning · {n} lines",
    reasoningLast: "… showing last {n} lines · Ctrl+O to expand",
    reasoningAll: "Fully expanded · Ctrl+O to collapse",
    reasoningFolded: "{n} lines folded · Ctrl+O to expand",
    thinkingNow: "Thinking…",
    doneDetails: "Done · {details}",
    toolCount: "{n} tool calls",
    artifactLabel: "Artifact",
    planDoc: "Plan document",
    fileLabel: "File",
    errorLabel: "Error",
    sendFailed: "Send failed",
    cmdNewTitle: "New session",
    cmdNewDesc: "Create a new empty session",
    cmdModelsTitle: "Switch model",
    cmdModelsDesc: "Search and choose the model for this session",
    cmdModelTitle: "Set model",
    cmdModelDesc: "Switch directly, e.g. /model deepseek/deepseek-flash",
    cmdSessionsTitle: "Switch session",
    cmdSessionsDesc: "Open recent session history and continue",
    cmdHistoryTitle: "Session history",
    cmdHistoryDesc: "Focus the session history sidebar and search",
    cmdLanguageTitle: "Language",
    cmdLanguageDesc: "Switch terminal UI language",
    cmdWebTitle: "Open in browser",
    cmdWebDesc: "Open this session in the web workbench",
    cmdCancelTitle: "Cancel task",
    cmdCancelDesc: "Stop the running AI task",
    cmdHelpTitle: "Help",
    cmdHelpDesc: "View shortcuts and terminal commands",
    cmdUpdateTitle: "Check updates",
    cmdUpdateDesc: "Check for and apply HaoYuan updates",
    cmdExitTitle: "Exit",
    cmdExitDesc: "Exit terminal chat",
  },
};

function normalizeLocaleCode(value) {
  return matchLocaleCode(value) || "zh-CN";
}

function uiLocale(value) {
  const code = normalizeLocaleCode(value);
  if (code === "zh-CN" || code === "zh-TW") return code;
  return "en";
}

function tr(locale, key, vars = {}) {
  const table = UI_STRINGS[uiLocale(locale)] || UI_STRINGS["zh-CN"];
  let value = table[key];
  if (value == null) value = UI_STRINGS["zh-CN"][key];
  if (value == null) value = key;
  return String(value).replace(/\{(\w+)\}/g, (_, name) =>
    vars[name] != null ? String(vars[name]) : ""
  );
}

function tuiPrefsFile() {
  const override = String(process.env.HAOYUAN_TUI_PREFS || "").trim();
  return override
    ? path.resolve(override)
    : path.join(os.homedir(), ".haoyuan", "tui-prefs.json");
}

function loadTuiPrefs() {
  try {
    const data = JSON.parse(fs.readFileSync(tuiPrefsFile(), "utf8"));
    return data && typeof data === "object" ? data : {};
  } catch {
    return {};
  }
}

function saveTuiPrefs(prefs) {
  try {
    const file = tuiPrefsFile();
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, `${JSON.stringify(prefs || {}, null, 2)}\n`, { mode: 0o600 });
  } catch {
    /* ignore */
  }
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
    this.locale = resolveInitialLocale(this.opts);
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
    this.welcomeTipKey = TIP_KEYS[Math.floor(Math.random() * TIP_KEYS.length)];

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
      sessions: [],
      sessionsLoading: false,
      sessionsError: "",
      historyVisible: true,
      historyFocused: false,
      historyQuery: "",
      historyCursor: 0,
      inputSelection: null,
    };

    this.branchCache = new Map();
    this.inputDragging = false;
    this.inputExtraRows = 0;
    try {
      const savedExtra = Math.floor(Number(loadTuiPrefs().inputExtraRows) || 0);
      if (savedExtra > 0) this.inputExtraRows = savedExtra;
    } catch {
      this.inputExtraRows = 0;
    }
    this.inputResizeDragging = false;
    this.inputResizeStartY = 0;
    this.inputResizeStartRows = 0;
    this.inputResizeChanged = false;
    this.promptLayout = null;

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
    return this.state.model || "—";
  }

  t(key, vars = {}) {
    return tr(this.locale, key, vars);
  }

  commandsForLocale() {
    const map = {
      new: ["cmdNewTitle", "cmdNewDesc"],
      models: ["cmdModelsTitle", "cmdModelsDesc"],
      model: ["cmdModelTitle", "cmdModelDesc"],
      sessions: ["cmdSessionsTitle", "cmdSessionsDesc"],
      history: ["cmdHistoryTitle", "cmdHistoryDesc"],
      language: ["cmdLanguageTitle", "cmdLanguageDesc"],
      web: ["cmdWebTitle", "cmdWebDesc"],
      cancel: ["cmdCancelTitle", "cmdCancelDesc"],
      help: ["cmdHelpTitle", "cmdHelpDesc"],
      update: ["cmdUpdateTitle", "cmdUpdateDesc"],
      exit: ["cmdExitTitle", "cmdExitDesc"],
    };
    return COMMANDS.map((item) => {
      const pair = map[item.id];
      return pair
        ? { ...item, title: this.t(pair[0]), desc: this.t(pair[1]) }
        : item;
    });
  }

  currentLanguage() {
    const code = normalizeLocaleCode(this.locale);
    return TUI_LANGUAGES.find((item) => item.code === code) || TUI_LANGUAGES[0];
  }

  persistLocale(locale) {
    saveTuiPrefs({ ...loadTuiPrefs(), locale });
  }

  setLocale(code) {
    const next = normalizeLocaleCode(code);
    this.locale = next;
    this.persistLocale(next);
    const language = this.currentLanguage();
    this.toast(this.t("languageChanged", { language: language.label }));
    this.render();
  }

  openLanguagesModal() {
    const current = this.currentLanguage();
    const modal = {
      type: "languages",
      title: this.t("languageTitle"),
      field: { text: "", cursor: 0 },
      items: TUI_LANGUAGES.map((item) => ({
        ...item,
        label: `${item.label}  (${item.code})`,
        searchText: `${item.label} ${item.code} ${item.short}`,
      })),
      filtered: [],
      selected: 0,
      scrollTop: 0,
      onSelect: (item) => this.setLocale(item.code),
    };
    this.updateListModal(modal);
    const index = modal.items.findIndex((item) => item.code === current.code);
    modal.selected = index >= 0 ? index : 0;
    this.state.modal = modal;
    this.render();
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
    if (this.state.cancelRequested) return this.t("actCancelling");
    if (this.state.approval) return this.t("actWaiting");
    const running = [...this.state.items]
      .reverse()
      .find((item) => item.type === "tool" && item.status === "running");
    if (running) return this.t("actExecuting", { tool: running.tool });
    const last = this.state.items[this.state.items.length - 1];
    if (this.state.busy) {
      if (last && last.type === "assistant") {
        if (last.content && last.content.trim()) return this.t("actGenerating");
        if (last.reasoning && last.reasoning.trim()) return this.t("actDeepThinking");
      }
      if (last && last.type === "user") {
        const keys = ["actThinking", "actAnalyzing", "actPlanning", "actOrganizing", "actReasoning", "actTidying"];
        return this.t(keys[Math.floor(this.spinnerIndex / 8) % keys.length]);
      }
    }
    return this.t("actProcessing");
  }

  planStats() {
    const steps = (this.state.plan && this.state.plan.steps) || [];
    const total = steps.length;
    const done = steps.filter((step) => step.s === "done").length;
    const failed = steps.some((step) => step.s === "failed");
    const doing = steps.some((step) => step.s === "doing");
    const pending = steps.some((step) => step.s === "pending");
    let phase = this.t("phaseDone");
    let color = P.green;
    if (doing) {
      phase = this.t("phaseDoing");
      color = P.accent2;
    } else if (pending) {
      phase = this.t("phasePending");
      color = P.yellow;
    } else if (failed) {
      phase = this.t("phaseFailed");
      color = P.red;
    }
    return { total, done, failed, doing, pending, phase, color, percent: total ? Math.round((done / total) * 100) : 0 };
  }

  sidebarWidthFor(width) {
    if (this.state.planVisible === false || width < 92) return 0;
    return Math.max(28, Math.min(38, Math.floor(width * 0.29)));
  }

  computeLayout(width) {
    const W = Math.max(20, Number(width) || 80);
    const rightWidth = this.sidebarWidthFor(W);
    let historyWidth = 0;
    if (this.state.historyVisible !== false) {
      if (W >= 142) historyWidth = 30;
      else if (W >= 128) historyWidth = 26;
      else if (W >= 116) historyWidth = 22;
    }
    let mainWidth = W - historyWidth - rightWidth - (historyWidth ? 3 : 0) - (rightWidth ? 3 : 0);
    if (historyWidth && mainWidth < 54) {
      historyWidth = 0;
      mainWidth = W - rightWidth - (rightWidth ? 3 : 0);
    }
    return { width: W, historyWidth, rightWidth, mainWidth: Math.max(20, mainWidth) };
  }

  filteredSessions() {
    const query = String(this.state.historyQuery || "").trim().toLowerCase();
    const list = (Array.isArray(this.state.sessions) ? this.state.sessions : [])
      .filter((item) => item && item.id && !item.hidden)
      .slice()
      .sort((a, b) => String(b.updated_at || "").localeCompare(String(a.updated_at || "")));
    if (!query) return list;
    return list.filter((session) =>
      `${session.title || ""} ${session.first_question || ""} ${session.id || ""} ${session.workspace || ""}`
        .toLowerCase()
        .includes(query)
    );
  }

  historySelection() {
    const list = this.filteredSessions();
    if (!list.length) return { list, index: -1, session: null };
    const index = Math.max(0, Math.min(Number(this.state.historyCursor) || 0, list.length - 1));
    this.state.historyCursor = index;
    return { list, index, session: list[index] };
  }

  async refreshSessions() {
    if (!this.opts || typeof this.opts.apiJson !== "function") return [];
    if (this._sessionsRefreshing) return this._sessionsRefreshing;
    this.state.sessionsLoading = true;
    const task = (async () => {
      try {
        const data = await this.opts.apiJson("GET", "/api/sessions?include_hidden=false");
        const sessions = (Array.isArray(data) ? data : [])
          .filter((item) => item && item.id && !item.hidden)
          .sort((a, b) => String(b.updated_at || "").localeCompare(String(a.updated_at || "")));
        this.state.sessions = sessions;
        this.state.sessionsError = "";
        const total = this.filteredSessions().length;
        this.state.historyCursor = Math.max(
          0,
          Math.min(Number(this.state.historyCursor) || 0, Math.max(0, total - 1))
        );
        return sessions;
      } catch (err) {
        this.state.sessionsError = err && err.message ? err.message : String(err);
        return [];
      } finally {
        this.state.sessionsLoading = false;
        this._sessionsRefreshing = null;
        this.scheduleRender();
      }
    })();
    this._sessionsRefreshing = task;
    return task;
  }

  upsertSessionSummary(session) {
    if (!session || !session.id) return;
    const list = Array.isArray(this.state.sessions) ? this.state.sessions.slice() : [];
    const index = list.findIndex((item) => item && item.id === session.id);
    const merged = index >= 0 ? { ...list[index], ...session } : { ...session };
    if (index >= 0) list.splice(index, 1);
    list.unshift(merged);
    list.sort((a, b) => String(b.updated_at || "").localeCompare(String(a.updated_at || "")));
    this.state.sessions = list;
    const total = this.filteredSessions().length;
    if ((Number(this.state.historyCursor) || 0) >= total) {
      this.state.historyCursor = Math.max(0, total - 1);
    }
  }

  focusHistory() {
    if (this.state.historyVisible === false) this.state.historyVisible = true;
    const layout = this.computeLayout(this.cols || 80);
    if (!layout.historyWidth) {
      this.toast("终端宽度不足，建议 ≥ 116 列显示左侧历史栏，已打开会话搜索", 3200);
      this.openSessionsModal();
      return;
    }
    const list = this.filteredSessions();
    const index = list.findIndex((item) => item.id === this.state.sessionId);
    this.state.historyFocused = true;
    this.state.historyCursor = index >= 0 ? index : 0;
    this.refreshSessions();
    this.render();
  }

  toggleHistory() {
    this.state.historyVisible = this.state.historyVisible === false;
    if (!this.state.historyVisible) this.state.historyFocused = false;
    const layout = this.computeLayout(this.cols || 80);
    if (this.state.historyVisible && !layout.historyWidth) {
      this.toast("已开启左侧历史栏，建议终端宽度 ≥ 116 列", 3200);
    } else {
      this.toast(this.state.historyVisible ? "已显示左侧历史栏" : "已隐藏左侧历史栏");
    }
    this.render();
  }

  handleHistoryKey(key) {
    if (!this.state.historyFocused) return false;
    const { list, index } = this.historySelection();
    if (key.name === "escape") {
      if (String(this.state.historyQuery || "").trim()) {
        this.state.historyQuery = "";
        this.state.historyCursor = 0;
      } else {
        this.state.historyFocused = false;
      }
      this.render();
      return true;
    }
    if (key.name === "tab") {
      this.state.historyFocused = false;
      this.render();
      return true;
    }
    if (key.name === "up" || key.name === "wheelup" || key.name === "down" || key.name === "wheeldown") {
      if (list.length) {
        const step = key.name === "up" || key.name === "wheelup" ? -1 : 1;
        this.state.historyCursor = (index + step + list.length) % list.length;
        this.render();
      }
      return true;
    }
    if (key.name === "pageup" || key.name === "pagedown") {
      if (list.length) {
        const delta = key.name === "pageup" ? -5 : 5;
        this.state.historyCursor = Math.max(0, Math.min(list.length - 1, index + delta));
        this.render();
      }
      return true;
    }
    if (key.name === "enter") {
      const selected = list[index];
      if (selected) {
        this.state.historyFocused = false;
        this.runAction(() => this.switchSession(selected.id));
      }
      return true;
    }
    if (key.name === "backspace") {
      const chars = Array.from(String(this.state.historyQuery || ""));
      if (chars.length) {
        chars.pop();
        this.state.historyQuery = chars.join("");
        this.state.historyCursor = 0;
        this.render();
      }
      return true;
    }
    if (key.name === "text" || key.name === "char" || key.name === "paste") {
      const text = String(key.text || "");
      if (text) {
        this.state.historyQuery = String(this.state.historyQuery || "") + text;
        this.state.historyCursor = 0;
        this.render();
      }
      return true;
    }
    if (["left", "right", "home", "end", "delete"].includes(key.name)) return true;
    return false;
  }

  hitRect(rect, x, y) {
    return Boolean(rect && x >= rect.x1 && x <= rect.x2 && y === rect.y);
  }

  historyHitAt(x, y) {
    const layout = this.computeLayout(this.cols || 80);
    if (!layout.historyWidth) return null;
    const H = Math.max(8, this.rows || 24);
    if (y < 2 || y > H - 2) return null;
    if (x < 1 || x > layout.historyWidth) return null;
    const lineIndex = y - 2;
    const map = this.historyRowMap;
    return {
      lineIndex,
      sessionIndex: map && map.has(lineIndex) ? map.get(lineIndex) : -1,
    };
  }

  inputHitAt(x, y, clamp = false) {
    const layout = this.promptLayout;
    if (!layout) return null;
    const firstRow = layout.row0 + 2;
    const lastRow = firstRow + layout.contentRows - 1;
    if (!clamp && (y < firstRow || y > lastRow)) return null;
    const inBox = x >= layout.boxLeft && x < layout.boxLeft + layout.boxWidth;
    if (!clamp && !inBox) return null;
    const row = Math.max(0, Math.min(layout.contentRows - 1, y - firstRow));
    const col = Math.max(0, Math.min(layout.textWidth, x - layout.contentX));
    const text = this.input.text || "";
    const segments = inputVisualLines(text, layout.textWidth);
    const segIndex = layout.scrollTop + row;
    const seg = segments[segIndex];
    if (!seg) return { index: text.length, row, col };
    const slice = text.slice(seg.start, seg.end);
    const index = seg.start + Math.max(0, Math.min(slice.length, indexAtDisplayWidth(slice, col)));
    return { index, row, col };
  }

  inputDragIndex(key) {
    const layout = this.promptLayout;
    if (!layout) return (this.input.text || "").length;
    const firstRow = layout.row0 + 2;
    const lastRow = firstRow + layout.contentRows - 1;
    if (key.y < firstRow) return 0;
    if (key.y > lastRow) return (this.input.text || "").length;
    const hit = this.inputHitAt(key.x, key.y, true);
    return hit ? hit.index : (this.input.text || "").length;
  }

  inputSelectionRange() {
    const selection = this.state.inputSelection;
    if (!selection) return null;
    const anchor = Number(selection.anchor);
    const focus = Number(selection.focus);
    if (!Number.isFinite(anchor) || !Number.isFinite(focus)) return null;
    const length = (this.input.text || "").length;
    const start = Math.max(0, Math.min(length, Math.min(anchor, focus)));
    const end = Math.max(0, Math.min(length, Math.max(anchor, focus)));
    if (end <= start) return null;
    return { start, end };
  }

  deleteInputSelection() {
    const range = this.inputSelectionRange();
    if (!range) return false;
    const text = this.input.text || "";
    this.input.text = text.slice(0, range.start) + text.slice(range.end);
    this.input.cursor = range.start;
    this.state.inputSelection = null;
    this.inputDragging = false;
    this.afterInputChange();
    return true;
  }

  replaceInputSelection(key, allowNewlines = true) {
    const range = this.inputSelectionRange();
    if (!range) return false;
    let insert = String(key?.text || "");
    insert = insert
      .replace(/\r\n?/g, "\n")
      .replace(/\t/g, "  ")
      .replace(/[\x00-\x08\x0b\x0c\x0e-\x1f]/g, "");
    if (!allowNewlines) insert = insert.replace(/\n/g, " ");
    const text = this.input.text || "";
    this.input.text = text.slice(0, range.start) + insert + text.slice(range.end);
    this.input.cursor = range.start + insert.length;
    this.state.inputSelection = null;
    this.inputDragging = false;
    this.afterInputChange();
    return true;
  }

  finishInputSelection() {
    if (!this.inputDragging) return;
    this.inputDragging = false;
    const selection = this.state.inputSelection;
    if (!selection) return;
    const start = Math.min(Number(selection.anchor), Number(selection.focus));
    const end = Math.max(Number(selection.anchor), Number(selection.focus));
    if (end > start) {
      const text = (this.input.text || "").slice(start, end);
      if (text) {
        this.copyTextToClipboard(text);
        this.toast(this.t("copyChars", { n: Array.from(text).length }), 1800);
      }
    } else {
      this.input.cursor = start;
      this.state.inputSelection = null;
    }
    this.scheduleRender();
  }

  handleMouse(key) {
    if (!key || key.x == null || key.y == null) return;
    if (this.inputResizeDragging) {
      if (key.motion) {
        const delta = (Number(this.inputResizeStartY) || 0) - key.y;
        const base = this.promptBaseRows();
        const max = this.promptMaxRows();
        const nextRows = Math.max(base, Math.min(max, (Number(this.inputResizeStartRows) || base) + delta));
        const nextExtra = nextRows - base;
        if (nextExtra !== (Number(this.inputExtraRows) || 0)) {
          this.inputExtraRows = nextExtra;
          this.inputResizeChanged = true;
          this.scheduleRender();
        }
        return;
      }
      if (!key.pressed) {
        this.inputResizeDragging = false;
        if (this.inputResizeChanged) this.persistInputRows();
        this.inputResizeChanged = false;
        this.scheduleRender();
      }
      return;
    }
    if (this.inputResizeHitAt(key.x, key.y)) {
      if (key.motion) return;
      if (key.pressed && key.button === 0) {
        this.state.inputSelection = null;
        this.inputDragging = false;
        this.inputResizeDragging = true;
        this.inputResizeStartY = key.y;
        this.inputResizeStartRows = this.promptLayout?.contentRows || this.promptContentRows();
        this.inputResizeChanged = false;
        this.scheduleRender();
      }
      return;
    }
    if (this.inputDragging) {
      const selection = this.state.inputSelection;
      if (selection) {
        if (key.motion) {
          selection.focus = this.inputDragIndex(key);
          this.scheduleRender();
          return;
        }
        if (!key.pressed) {
          const hit = this.inputHitAt(key.x, key.y, false);
          if (hit) selection.focus = hit.index;
          this.finishInputSelection();
          return;
        }
      }
      this.inputDragging = false;
    }
    const inputHit = this.inputHitAt(key.x, key.y, false);
    if (inputHit) {
      if (key.motion) {
        if (this.state.historyFocused) {
          this.state.historyFocused = false;
          this.scheduleRender();
        }
        return;
      }
      if (key.pressed && key.button === 0) {
        this.state.historyFocused = false;
        this.inputDragging = true;
        this.state.inputSelection = { anchor: inputHit.index, focus: inputHit.index };
        this.scheduleRender();
      }
      return;
    }
    if (this.hitRect(this.languageSelectorHit, key.x, key.y)) {
      if (!key.motion && key.pressed && key.button === 0) {
        this.state.inputSelection = null;
        this.inputDragging = false;
        this.openLanguagesModal();
      }
      return;
    }
    const onToggle =
      this.hitRect(this.historyHeaderToggle, key.x, key.y) ||
      this.hitRect(this.historySidebarToggle, key.x, key.y);
    if (onToggle) {
      if (!key.motion && key.pressed && key.button === 0) {
        this.state.inputSelection = null;
        this.inputDragging = false;
        this.toggleHistory();
      }
      return;
    }
    const hit = this.historyHitAt(key.x, key.y);
    if (!hit) {
      if (this.state.historyFocused && (key.motion || (key.pressed && key.button === 0))) {
        this.state.historyFocused = false;
        this.scheduleRender();
      }
      return;
    }
    if (key.motion) {
      let changed = false;
      if (!this.state.historyFocused) {
        this.state.historyFocused = true;
        changed = true;
      }
      if (hit.sessionIndex >= 0 && (Number(this.state.historyCursor) || 0) !== hit.sessionIndex) {
        this.state.historyCursor = hit.sessionIndex;
        changed = true;
      }
      if (changed) this.scheduleRender();
      return;
    }
    if (key.pressed && key.button === 0) {
      this.state.historyFocused = true;
      if (hit.sessionIndex >= 0) {
        this.state.historyCursor = hit.sessionIndex;
        const target = this.filteredSessions()[hit.sessionIndex];
        if (target) this.runAction(() => this.switchSession(target.id));
      }
      this.scheduleRender();
    }
  }

  sidebarArtifacts(limit = 4) {
    const found = [];
    const seen = new Set();
    const add = (item) => {
      if (!item) return;
      const value = String(item.path || "").trim();
      if (!value || seen.has(value)) return;
      seen.add(value);
      found.push({
        path: value,
        title: String(item.title || "").trim(),
        kind: String(item.kind || "").trim(),
      });
    };
    for (const item of this.state.items || []) {
      if (item.type === "artifact") add(item);
      else if (item.type === "tool" && item.artifactPath) {
        add({ path: item.artifactPath, title: item.artifactTitle, kind: "plan" });
      }
    }
    for (const item of this.state.turnArtifacts || []) add(item);
    return found.slice(-limit).reverse();
  }

  sidebarSessionStatus() {
    if (
      this.state.approval ||
      (this.state.modal && (this.state.modal.type === "approval" || this.state.modal.type === "question"))
    ) {
      return { label: this.t("taskbarWaiting"), color: P.yellow, spinning: false };
    }
    if (this.state.busy) {
      return {
        label: this.activityLabel(),
        color: this.state.cancelRequested ? P.yellow : P.cyan,
        spinning: true,
      };
    }
    if (!this.state.ready) return { label: this.t("taskbarConnecting"), color: P.muted, spinning: true };
    return { label: this.t("taskbarIdle"), color: P.green, spinning: false };
  }

  gitBranch(dir) {
    const target = String(dir || this.cwd || "");
    if (!target) return "";
    if (!this.branchCache) this.branchCache = new Map();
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
        "\x1b[>1u\x1b[>4;2m" +
        "\x1b[?1000h\x1b[?1002h\x1b[?1003h\x1b[?1006h" +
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
      "\x1b[<u\x1b[>4;0m" +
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
      await this.refreshSessions();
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

  copyTextToClipboard(text) {
    const value = String(text || "");
    if (!value) return false;
    let copied = false;
    try {
      process.stdout.write(`\x1b]52;c;${Buffer.from(value, "utf8").toString("base64")}\x07`);
    } catch {
      /* ignore osc52 failure */
    }
    const b64 = Buffer.from(value, "utf8").toString("base64");
    const candidates =
      process.platform === "win32"
        ? [
            [
              "powershell.exe",
              [
                "-NoProfile",
                "-Command",
                `Set-Clipboard -Value ([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('${b64}')))`,
              ],
            ],
          ]
        : process.platform === "darwin"
          ? [["pbcopy", []]]
          : [
              ["wl-copy", []],
              ["xclip", ["-selection", "clipboard"]],
              ["xsel", ["--clipboard", "--input"]],
              ["termux-clipboard-set", []],
            ];
    for (const [cmd, args] of candidates) {
      try {
        const result = spawnSync(cmd, args, {
          input: process.platform === "win32" ? undefined : value,
          encoding: "utf8",
          timeout: 1500,
          stdio: ["pipe", "ignore", "ignore"],
          windowsHide: true,
        });
        if (result && result.status === 0 && !result.error) {
          copied = true;
          break;
        }
      } catch {
        /* try next provider */
      }
    }
    return copied;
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
    this.inputDragging = false;
    this.state.inputSelection = null;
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
    this.state.historyFocused = false;
    this.state.historyQuery = "";
    this.upsertSessionSummary({
      id: this.state.sessionId,
      title: this.state.sessionTitle,
      workspace: this.state.workspace,
      provider: this.state.provider,
      model: this.state.modelName,
      status: data.status || "idle",
      updated_at: data.updated_at || localTimestamp(),
    });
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
    this.state.historyFocused = false;
    this.state.historyQuery = "";
    this.upsertSessionSummary({
      ...session,
      id: this.state.sessionId,
      title: this.state.sessionTitle,
      workspace: this.state.workspace,
      provider: this.state.provider,
      model: this.state.modelName,
      status: session.status || (this.state.busy ? "running" : "done"),
      updated_at: session.updated_at || localTimestamp(),
    });
    const activeHistory = this.filteredSessions();
    const historyIndex = activeHistory.findIndex((item) => item.id === this.state.sessionId);
    if (historyIndex >= 0) this.state.historyCursor = historyIndex;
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
      this.upsertSessionSummary({
        id: sessionId,
        title: this.state.sessionTitle,
        workspace: this.state.workspace,
        provider: this.state.provider,
        model: this.state.modelName,
        status: "running",
        updated_at: localTimestamp(),
      });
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
    const items = this.commandsForLocale().filter(
      (item) => item.cmd.startsWith(query) || item.id.startsWith(query.slice(1))
    );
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
    if (cmd === "/history") {
      this.focusHistory();
      return;
    }
    if (cmd === "/language" || cmd === "/lang") {
      this.openLanguagesModal();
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
      title: this.t("keyCommands"),
      field: { text: "", cursor: 0 },
      items: this.commandsForLocale().map((item) => ({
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
        label: `${displayTitle(session.title, this.t("sessionNew")) || session.first_question || session.id}`,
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
      this.upsertSessionSummary({
        id: this.state.sessionId,
        status: "done",
        updated_at: localTimestamp(),
      });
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
      const patch = {
        id: this.state.sessionId,
        title: this.state.sessionTitle,
        provider: this.state.provider,
        model: this.state.modelName,
        updated_at: localTimestamp(),
      };
      if (payload.status) patch.status = String(payload.status).toLowerCase();
      this.upsertSessionSummary(patch);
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
      if (status) {
        this.upsertSessionSummary({
          id: this.state.sessionId,
          title: this.state.sessionTitle,
          status,
          updated_at: localTimestamp(),
        });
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

    if (key.name !== "mouse" && this.state.inputSelection) {
      if (!this.state.modal && !this.state.historyFocused) {
        const eraseKeys = ["backspace", "delete", "deleteWord", "ctrl+w", "ctrl+d", "ctrl+u"];
        if (eraseKeys.includes(key.name) && this.deleteInputSelection()) return;
        if ((key.name === "text" || key.name === "char" || key.name === "paste") && String(key.text || "")) {
          if (this.replaceInputSelection(key, true)) return;
        }
      }
      this.state.inputSelection = null;
      this.inputDragging = false;
      this.scheduleRender();
    }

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
      if (shortcut === "h") {
        this.toggleHistory();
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
      if (key.name === "mouse") this.handleModalMouse(key);
      else this.handleModalKey(key);
      return;
    }

    if (key.name === "mouse") {
      this.handleMouse(key);
      return;
    }

    if ((key.name === "wheelup" || key.name === "wheeldown") && key.x != null && key.y != null) {
      if (this.inputWheelHitAt(key.x, key.y)) {
        if (this.scrollInputBy(key.name === "wheelup" ? -1 : 1)) return;
      }
      const hit = this.historyHitAt(key.x, key.y);
      if (hit) {
        this.state.historyFocused = true;
        const list = this.filteredSessions();
        if (list.length) {
          const base = Math.max(0, Number(this.state.historyCursor) || 0);
          const delta = key.name === "wheelup" ? -1 : 1;
          this.state.historyCursor = (base + delta + list.length) % list.length;
        }
        this.render();
        return;
      }
      if (this.state.historyFocused) this.state.historyFocused = false;
      this.scrollBy(key.name === "wheelup" ? 1 : -1, 3);
      return;
    }

    if (key.name === "ctrl+f") {
      if (this.state.historyFocused) {
        this.state.historyFocused = false;
        this.render();
      } else {
        this.focusHistory();
      }
      return;
    }

    if (this.state.historyFocused && this.handleHistoryKey(key)) return;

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
      this.state.planVisible = this.state.planVisible === false;
      if (this.state.planVisible && this.cols < 92) {
        this.toast("已开启右侧任务栏，建议终端宽度 ≥ 92 列", 3200);
      } else {
        this.toast(this.state.planVisible ? "已显示右侧任务栏" : "已隐藏右侧任务栏");
      }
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

    if (key.name === "tab") {
      if (this.state.historyVisible !== false && this.computeLayout(this.cols || 80).historyWidth) {
        this.focusHistory();
      }
      return;
    }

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

  handleModalMouse(key) {
    if (!key || key.motion || !key.pressed || key.button !== 0) return;
    const modal = this.state.modal;
    const hit = this.modalHit;
    if (!modal || !hit || !hit.rows) return;
    if (key.x < hit.x1 || key.x > hit.x2 || key.y < hit.y1 || key.y > hit.y2) return;
    const itemIndex = hit.rows.get(key.y);
    if (itemIndex == null) return;
    const list = modal.filtered || [];
    const item = list[itemIndex];
    if (!item) return;
    modal.selected = itemIndex;
    if (typeof modal.onSelect === "function") {
      this.state.modal = null;
      this.modalHit = null;
      this.render();
      this.runAction(() => modal.onSelect(item));
    } else {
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
    const title = displayTitle(this.state.sessionTitle, this.t("sessionNew"));
    let status = "";
    if (
      this.state.approval ||
      (this.state.modal && (this.state.modal.type === "approval" || this.state.modal.type === "question"))
    ) {
      status = ` ${ansi({ fg: P.yellow, bold: true }, `● ${this.t("statusWaiting")}`)}`;
    } else if (this.state.busy) {
      status = ` ${ansi({ fg: P.cyan, bold: true }, `● ${this.t("statusRunning")}`)}`;
    } else if (this.state.ready) {
      status = ` ${ansi({ fg: P.green }, `● ${this.t("statusReady")}`)}`;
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
    const historyOn = this.state.historyVisible !== false;
    const historyLabel = historyOn
      ? ` ◀ ${this.t("historyHide")} `
      : ` ▶ ${this.t("historyShow")} `;
    const historyToggle = ansi(
      { fg: P.cursorFg, bg: historyOn ? P.accent : P.yellow, bold: true },
      historyLabel
    );
    const toggleWidth = wcwidth(stripAnsi(historyToggle));
    this.historyHeaderToggle = { x1: 2, x2: toggleWidth + 1, y: 1 };
    const maxTitle = Math.max(4, width - 32 - rightWidth - toggleWidth - 1);
    const left =
      `${historyToggle} ` +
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
    } else if (this.state.historyFocused) {
      const query = String(this.state.historyQuery || "").trim();
      left = `${ansi({ fg: P.accent2, bold: true }, this.t("hintHistory"))} ${ansi(
        { fg: P.muted },
        query
          ? this.t("hintHistoryFilter", { query: truncateAnsi(query, 28) })
          : this.t("hintHistoryDefault")
      )}`;
    } else if (this.state.scrollOffset > 0) {
      const pct = this.lastMaxScroll
        ? Math.round((1 - this.state.scrollOffset / this.lastMaxScroll) * 100)
        : 0;
      left = `${ansi({ fg: P.yellow, bold: true }, this.t("keyViewing", { pct }))}  ${ansi(
        { fg: P.muted },
        this.t("keyToBottom")
      )}`;
    } else if (!this.state.ready) {
      left = `${ansi({ fg: P.accent }, this.spinner())} ${ansi({ fg: P.muted }, this.t("welcomeConnecting"))}`;
    } else if (this.state.busy) {
      const elapsedValue = this.state.busyStartedAt
        ? (Date.now() - this.state.busyStartedAt) / 1000
        : 0;
      const elapsed = elapsedValue.toFixed(1);
      const slowNotice =
        elapsedValue >= 15 && !this.state.approval && width >= 84
          ? ` ${ansi({ fg: P.yellow }, this.t("slowNotice"))}`
          : "";
      left =
        `${ansi({ fg: this.state.approval ? P.yellow : P.cyan }, this.spinner())} ` +
        `${ansi({ fg: this.state.approval ? P.yellow : P.cyan, bold: true }, this.activityLabel())} ` +
        `${ansi({ fg: P.muted }, `${elapsed}s`)}${slowNotice}`;
    }
    let right = "";
    if (!this.state.modal) {
      if (this.state.historyFocused) {
        right = this.keyHints([
          ["↑↓", this.t("hintSelect")],
          ["Enter", this.t("hintOpen")],
          ["Esc", this.t("hintBack")],
        ]);
      } else if (this.state.busy) {
        right =
          width >= 72
            ? this.keyHints([
                ["Esc", this.t("keyAbort")],
                ["Ctrl+C", this.t("keyCancel")],
              ])
            : `${this.keycap("Esc")} ${ansi({ fg: P.muted }, this.t("keyAbort"))}`;
      } else if (width >= 100) {
        right = this.keyHints([
          ["Enter", this.t("keySend")],
          ["Ctrl+J", this.t("keyNewline")],
          ["Ctrl+P", this.t("keyCommands")],
          ["Ctrl+X M", this.t("keyModel")],
        ]);
      } else if (width >= 68) {
        right = this.keyHints([
          ["Enter", this.t("keySend")],
          ["Ctrl+P", this.t("keyCommands")],
        ]);
      } else if (width >= 44) {
        right = `${this.keycap("Enter")} ${ansi({ fg: P.muted }, this.t("keySend"))}`;
      } else {
        right = ansi({ fg: P.muted }, `Enter ${this.t("keySend")}`);
      }
    }
    return this.leftRightLine(left, right, width, 1);
  }

  promptBaseRows() {
    return this.rows >= 24 ? 3 : this.rows >= 16 ? 2 : 1;
  }

  promptMaxRows() {
    const H = Math.max(8, this.rows || 24);
    const base = this.promptBaseRows();
    return Math.max(base, H - 9);
  }

  promptContentRows() {
    const base = this.promptBaseRows();
    const extra = Math.max(0, Number(this.inputExtraRows) || 0);
    return Math.max(base, Math.min(this.promptMaxRows(), base + extra));
  }

  persistInputRows() {
    if (!this.parser) return;
    try {
      saveTuiPrefs({ ...loadTuiPrefs(), inputExtraRows: Math.max(0, Number(this.inputExtraRows) || 0) });
    } catch {
      /* preference persistence is best-effort */
    }
  }

  inputResizeHitAt(x, y) {
    const layout = this.promptLayout;
    if (!layout) return false;
    if (y !== layout.resizeRow) return false;
    return x >= layout.boxLeft && x < layout.boxLeft + layout.boxWidth;
  }

  inputWheelHitAt(x, y) {
    const layout = this.promptLayout;
    if (!layout) return false;
    const top = layout.row0 + 1;
    const bottom = layout.row0 + layout.contentRows + 3;
    if (y < top || y > bottom) return false;
    return x >= layout.boxLeft && x < layout.boxLeft + layout.boxWidth;
  }

  scrollInputBy(delta) {
    const layout = this.promptLayout;
    if (!layout) return false;
    const segments = inputVisualLines(this.input.text || "", layout.textWidth);
    const maxTop = Math.max(0, segments.length - layout.contentRows);
    if (maxTop <= 0) return false;
    const current = Number(this.inputScrollTop) || 0;
    const next = Math.max(0, Math.min(maxTop, current + delta));
    this.inputScrollPinned = true;
    if (next !== current) {
      this.inputScrollTop = next;
      this.scheduleRender();
    }
    return true;
  }

  buildPrompt(width) {
    const boxW = Math.max(8, width - 2);
    const boxLeft = Math.max(0, Math.floor((width - boxW) / 2));
    const innerW = boxW - 1;
    const textWidth = Math.max(4, innerW - 4);
    const text = this.input.text;
    const cursor = Math.max(0, Math.min(text.length, this.input.cursor));
    const segments = inputVisualLines(text, textWidth);
    const cursorSeg = findCursorSegment(text, segments, cursor);
    const contentRows = this.promptContentRows();
    const fixedRows = contentRows;
    const scrollSignature = `${text.length}:${cursor}:${segments.length}:${fixedRows}:${textWidth}`;
    const cursorChanged = this.inputScrollSignature !== scrollSignature;
    this.inputScrollSignature = scrollSignature;
    if (cursorChanged) this.inputScrollPinned = false;
    if (!this.inputScrollPinned) {
      if (cursorSeg < this.inputScrollTop) this.inputScrollTop = cursorSeg;
      if (cursorSeg >= this.inputScrollTop + fixedRows) this.inputScrollTop = cursorSeg - fixedRows + 1;
    }
    this.inputScrollTop = Math.max(
      0,
      Math.min(Number(this.inputScrollTop) || 0, Math.max(0, segments.length - fixedRows))
    );
    const accent =
      this.state.approval ||
      (this.state.modal && this.state.modal.type === "approval")
        ? P.borderWarn
        : this.state.busy
          ? P.cyan
          : P.borderFocus;
    const cursorStyle = { fg: P.cursorFg, bg: P.cursorBg, bold: true };
      const placeholder = this.state.busy
        ? this.t("inputPlaceholderBusy")
        : this.t("inputPlaceholderIdle");
    const selection = this.state.inputSelection;
    const hasSelection =
      selection &&
      Number.isFinite(Number(selection.anchor)) &&
      Number.isFinite(Number(selection.focus));
    const selStart = hasSelection ? Math.min(Number(selection.anchor), Number(selection.focus)) : -1;
    const selEnd = hasSelection ? Math.max(Number(selection.anchor), Number(selection.focus)) : -1;
    const selectedStyle = { fg: P.cursorFg, bg: P.accent, bold: true };
    const lines = [];
    let handleLabel = innerW >= 9 ? " ⋯⋯⋯ " : innerW >= 5 ? " ⋯ " : "";
    if (text && segments.length > fixedRows && innerW >= 16) {
      const from = this.inputScrollTop + 1;
      const to = Math.min(segments.length, this.inputScrollTop + fixedRows);
      handleLabel = ` ⋯ ${from}-${to}/${segments.length} ⋯ `;
    }
    const handleLabelW = wcwidth(handleLabel);
    const handleLeft = Math.max(0, Math.floor((innerW - handleLabelW) / 2));
    const handleRight = Math.max(0, innerW - handleLabelW - handleLeft);
    const handleText = handleLabel
      ? `${ansi({ fg: P.muted }, "─".repeat(handleLeft))}${ansi(
          { fg: this.inputResizeDragging ? P.accent2 : accent, bold: true },
          handleLabel
        )}${ansi({ fg: P.muted }, "─".repeat(handleRight))}`
      : ansi({ fg: accent, bold: true }, "─".repeat(innerW));
    lines.push(
      `${ansi({ fg: accent, bold: true }, "┃")}${applyBg(handleText, P.inputBg, innerW)}`
    );
    let cursorRow = 1;
    let cursorCol = 3;
    for (let row = 0; row < fixedRows; row += 1) {
      const segIndex = this.inputScrollTop + row;
      const seg = text ? segments[segIndex] : row === 0 ? segments[0] : null;
      let content = "";
      if (!text && row === 0) {
        content =
          ansi({ fg: accent, bold: true }, "▏") +
          ansi({ fg: P.faint }, truncateAnsi(placeholder, Math.max(1, textWidth - 1)));
        cursorRow = 1;
        cursorCol = 3;
      } else if (seg && text) {
        if (segIndex === cursorSeg) {
          cursorRow = row + 1;
          const before = text.slice(seg.start, Math.min(cursor, seg.end));
          cursorCol = 3 + wcwidth(before);
        }
        let pos = seg.start;
        while (pos < seg.end) {
          const cp = text.codePointAt(pos);
          const ch = String.fromCodePoint(cp);
          const next = pos + ch.length;
          const isCursor = segIndex === cursorSeg && cursor >= pos && cursor < next;
          const isSelected = selEnd > selStart && pos >= selStart && pos < selEnd;
          const style = isCursor ? cursorStyle : isSelected ? selectedStyle : { fg: P.bright };
          content += ansi(style, ch);
          pos = next;
        }
        if (segIndex === cursorSeg && cursor >= seg.end) {
          content += ansi(cursorStyle, " ");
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
      const text = ansi({ fg: P.muted }, this.t("welcomeConnecting"));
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
      `${gradientText(this.t("welcomeBrand"), P.accent, P.accent3, { bold: true })}  ${this.keycap(`v${this.version}`)}`
    );
    lines.push(ansi({ fg: P.muted }, this.t("welcomeTagline")));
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
          ["Enter", this.t("keySend")],
          ["Ctrl+J", this.t("keyNewline")],
          ["Ctrl+P", this.t("keyCommands")],
          ["Ctrl+X M", this.t("keyModel")],
        ])
      );
    } else if (contentWidth >= 44) {
      lines.push(
        this.keyHints([
          ["/", this.t("keyCommands")],
          ["Ctrl+P", this.t("keyCommands")],
        ])
      );
    }
    if (contentWidth >= 58) {
      lines.push(ansi({ fg: P.faint }, this.t("welcomeFeatures")));
    }
    lines.push("");
    lines.push(
      `${ansi({ fg: P.yellow }, "●")} ${ansi(
        { fg: P.muted },
        `${this.t("welcomeTip")}  ${this.t(this.welcomeTipKey || "tip1")}`
      )}`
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
      this.locale,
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
          `  ${ansi({ fg: P.red, bold: true }, `✗ ${this.t("sendFailed")}`)} ${ansi({ fg: P.red }, item.error)}`
        );
      }
    } else if (item.type === "assistant") {
      const header =
        `${ansi({ fg: P.accent, bold: true }, "◆")} ${gradientText("HaoYuan", P.accent, P.accent2, {
          bold: true,
        })}` +
        (item.streaming
          ? ` ${ansi({ fg: P.yellow }, this.spinner())} ${ansi({ fg: P.yellow }, this.t("assistantGenerating"))}`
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
            item.streaming
              ? this.t("reasoningStreaming", { n: allReasoning.length })
              : this.t("reasoningDone", { n: allReasoning.length })
          )}`
        );
        for (const line of shown) {
          lines.push(`${ansi({ fg: P.border }, "  │ ")}${line}`);
        }
        if (item.streaming && !this.state.showReasoning && allReasoning.length > shown.length) {
          lines.push(ansi({ fg: P.faint }, `  └ ${this.t("reasoningLast", { n: shown.length })}`));
        } else if (!item.streaming) {
          if (allReasoning.length <= 2) {
            // short thoughts need no fold control
          } else if (this.state.showReasoning) {
            lines.push(ansi({ fg: P.faint }, `  └ ${this.t("reasoningAll")}`));
          } else if (allReasoning.length > shown.length) {
            lines.push(
              ansi(
                { fg: P.faint },
                `  └ … ${this.t("reasoningFolded", { n: allReasoning.length - shown.length })}`
              )
            );
          }
        }
      }
      if (item.content && item.content.trim()) {
        const settingsUrl = this.port ? `http://127.0.0.1:${this.port}/#/settings` : "/#/settings";
        const content = String(item.content).split("{{settings_url}}").join(settingsUrl);
        lines.push(...renderMarkdown(content, Math.max(10, contentWidth), P));
      } else if (item.streaming && !item.reasoning) {
        lines.push(`  ${ansi({ fg: P.muted }, `${this.spinner()} ${this.t("thinkingNow")}`)}`);
      }
      if (item.stats && !item.streaming && (item.stats.ms || item.stats.tools)) {
        const bits = [];
        if (item.stats.ms) bits.push(formatDuration(item.stats.ms));
        if (item.stats.tools) bits.push(this.t("toolCount", { n: item.stats.tools }));
        lines.push(
          `  ${ansi({ fg: P.green }, "✦")} ${ansi(
            { fg: P.faint },
            this.t("doneDetails", { details: bits.join(" · ") })
          )}`
        );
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
        const pathPrefix = `${ansi({ fg: P.border }, "     ↳ ")}${ansi({ fg: P.accent2 }, `${this.t("artifactLabel")} `)}`;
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
        `${ansi({ fg: P.accent2, bold: true }, "◆")} ${ansi({ fg: P.bright, bold: true }, this.t("artifactLabel"))}  ${ansi(
          { fg: P.muted },
          item.kind === "plan" ? this.t("planDoc") : item.kind || this.t("fileLabel")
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
          `${index === 0 ? `  ${ansi({ fg: P.red, bold: true }, `✗ ${this.t("errorLabel")}`)} ` : "          "}${line}`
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
      keyRow("Ctrl+F", "聚焦左侧会话历史栏 / 搜索历史"),
      keyRow("Ctrl+B", "显示 / 隐藏右侧任务栏（计划、产物、会话状态）"),
      keyRow("Ctrl+X H / N / M / L", "历史栏开关 / 新建 / 切换模型 / 会话弹窗"),
      keyRow("Tab", "在输入框与左侧历史栏之间切换焦点"),
      keyRow("PgUp / PgDn / 滚轮", "滚动对话区 / 历史栏（取决于当前焦点）"),
      keyRow("↑ / ↓", "浏览输入历史 / 选择项目"),
      keyRow("Ctrl+U / Ctrl+K", "删除光标前 / 后内容"),
      keyRow("Ctrl+W", "删除前一个词"),
      keyRow("Ctrl+V / Shift+Insert", "粘贴剪贴板文本（部分终端用 Ctrl+Shift+V）"),
      "",
      ansi({ fg: P.accent, bold: true }, "终端命令"),
      `  ${ansi({ fg: P.bright, bold: true }, "/models")}          搜索并选择模型（/model x/y 直选）`,
      `  ${ansi({ fg: P.bright, bold: true }, "/new")}             新建会话`,
      `  ${ansi({ fg: P.bright, bold: true }, "/sessions")}        打开会话搜索弹窗`,
      `  ${ansi({ fg: P.bright, bold: true }, "/history")}         聚焦左侧会话历史栏`,
      `  ${ansi({ fg: P.bright, bold: true }, "/language")}        切换终端语言`,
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

  buildHistorySidebar(width, height) {
    if (height < 1) return [];
    const contentWidth = Math.max(8, width - 2);
    const query = String(this.state.historyQuery || "");
    const { list, index: selectedIndex } = this.historySelection();
    const raw = [];

    this.historySidebarToggle = { x1: 1, x2: width, y: 2 };
    raw.push(
      this.fitInline(
        `${ansi({ fg: P.accent, bold: true }, "◎")} ${gradientText(
          this.t("historyTitle"),
          P.accent,
          P.accent2,
          { bold: true }
        )}`,
        ansi({ fg: P.cursorFg, bg: P.accent2, bold: true }, ` ◀ ${this.t("historyCollapse")} `),
        contentWidth
      )
    );
    if (this.state.historyFocused || query) {
      const label = query || (this.state.historyFocused ? this.t("historyFilterPlaceholder") : "");
      const cursor = this.state.historyFocused ? ansi({ fg: P.cursorFg, bg: P.cursorBg }, " ") : "";
      raw.push(
        applyBg(
          `${ansi({ fg: P.accent2, bold: true }, "⌕ ")}${ansi(
            { fg: query ? P.bright : P.faint },
            truncateAnsi(label, Math.max(4, contentWidth - 3))
          )}${cursor}`,
          P.inputBg,
          contentWidth
        )
      );
    }
    raw.push(ansi({ fg: P.border }, "─".repeat(contentWidth)));
    let selectedLine = raw.length;
    const rawSessionLines = new Map();

    if (this.state.sessionsLoading && !list.length) {
      raw.push(
        `${ansi({ fg: P.accent }, this.spinner())} ${ansi({ fg: P.muted }, this.t("historyLoading"))}`
      );
    } else if (this.state.sessionsError) {
      raw.push(
        ansi(
          { fg: P.red },
          truncateAnsi(
            `${this.t("historyLoadFailed")}${oneLine(this.state.sessionsError)}`,
            Math.max(4, contentWidth)
          )
        )
      );
    } else if (!list.length) {
      raw.push(ansi({ fg: P.muted }, query ? this.t("historyNoMatch") : this.t("historyEmpty")));
      raw.push(ansi({ fg: P.faint }, this.t("historyEmptyHint")));
    } else {
      let currentGroup = "";
      for (let itemIndex = 0; itemIndex < list.length; itemIndex += 1) {
        const session = list[itemIndex];
        const group = sessionGroupLabel(session.updated_at, this.locale);
        if (group !== currentGroup) {
          currentGroup = group;
          raw.push(ansi({ fg: P.faint, bold: true }, group));
        }
        if (itemIndex === selectedIndex) selectedLine = raw.length;
        const isCurrent = session.id === this.state.sessionId;
        const isCursor = this.state.historyFocused && itemIndex === selectedIndex;
        const marker = isCursor ? "▸" : isCurrent ? "▌" : " ";
        const status = String(session.status || "").toLowerCase();
        let statusGlyph = "○";
        let statusColor = P.faint;
        if (status === "running" || status === "queued") {
          statusGlyph = this.spinner();
          statusColor = P.cyan;
        } else if (status === "waiting_input") {
          statusGlyph = "●";
          statusColor = P.yellow;
        } else if (status === "error") {
          statusGlyph = "●";
          statusColor = P.red;
        } else if (status === "done") {
          statusGlyph = "●";
          statusColor = P.green;
        }
        const titleText =
          displayTitle(session.title, this.t("sessionNew")) ||
          session.first_question ||
          session.id ||
          this.t("historyUntitled");
        const timeLabel = sessionTimeLabel(session.updated_at, this.locale);
        const titleWidth = Math.max(4, contentWidth - 4 - wcwidth(timeLabel));
        const titleStyle = isCurrent || isCursor ? { fg: P.bright, bold: true } : { fg: P.text };
        const prefix =
          ansi(
            { fg: isCursor ? P.accent : isCurrent ? P.accent2 : P.faint, bold: isCursor },
            marker
          ) +
          ansi({ fg: statusColor }, statusGlyph) +
          " ";
        const line = this.fitInline(
          `${prefix}${ansi(titleStyle, truncateAnsi(titleText, titleWidth))}`,
          ansi({ fg: P.faint }, timeLabel),
          contentWidth
        );
        rawSessionLines.set(raw.length, itemIndex);
        if (isCurrent || isCursor) raw.push(applyBg(line, P.selectedBg, contentWidth));
        else raw.push(line);
      }
    }

    const available = Math.max(1, height - 1);
    let visible = raw;
    let top = 0;
    if (raw.length > available) {
      const target = Math.min(Math.max(0, selectedLine), Math.max(0, raw.length - 1));
      top = Math.max(0, Math.min(raw.length - available, target - Math.floor(available / 2)));
      visible = raw.slice(top, top + available);
      if (top > 0) visible[0] = ansi({ fg: P.faint }, this.t("historyAbove"));
      if (top + available < raw.length) {
        visible[visible.length - 1] = ansi(
          { fg: P.faint },
          this.t("historyBelow", { n: raw.length - (top + available) })
        );
      }
    }
    const visibleMap = new Map();
    for (const [rawIndex, itemIndex] of rawSessionLines.entries()) {
      const lineIndex = rawIndex - top;
      if (lineIndex >= 0 && lineIndex < visible.length) visibleMap.set(lineIndex, itemIndex);
    }
    this.historyRowMap = visibleMap;
    const lines = [];
    for (let lineIndex = 0; lineIndex < height - 1; lineIndex += 1) {
      const content = visible[lineIndex] !== undefined ? visible[lineIndex] : "";
      lines.push(applyBg(` ${truncateAnsi(content, contentWidth)}`, P.panelBg, width));
    }
    const footer = this.state.historyFocused
      ? this.keyHints([
          ["↑↓", this.t("historySelect")],
          ["Enter", this.t("historyOpen")],
          ["Esc", this.t("historyBack")],
        ])
      : this.keyHints([
          ["Ctrl+F", this.t("historySearch")],
          ["Tab", this.t("historyFocus")],
        ]);
    lines.push(applyBg(` ${truncateAnsi(footer, contentWidth)}`, P.panelBg, width));
    return lines;
  }

  buildPlanSidebar(width, height) {
    if (height < 1) return [];
    const contentWidth = Math.max(8, width - 2);
    const plan = this.state.plan;
    const steps = (plan && plan.steps) || [];
    const stats = this.planStats();
    const status = this.sidebarSessionStatus();
    const raw = [];
    const rule = () => raw.push(ansi({ fg: P.border }, "─".repeat(contentWidth)));
    const section = (icon, title, right = "") =>
      raw.push(
        this.fitInline(
          `${ansi({ fg: P.accent2, bold: true }, icon)} ${ansi({ fg: P.text, bold: true }, title)}`,
          right ? ansi({ fg: P.faint }, right) : "",
          contentWidth
        )
      );

    const statusBadge = `${status.spinning ? ansi({ fg: status.color }, this.spinner()) : ansi({ fg: status.color }, "●")} ${ansi(
      { fg: status.color, bold: true },
      status.label
    )}`;
    raw.push(
      this.fitInline(
        `${ansi({ fg: P.accent2, bold: true }, "◎")} ${gradientText(this.t("taskbarTitle"), P.accent2, P.accent3, {
          bold: true,
        })}`,
        statusBadge,
        contentWidth
      )
    );
    rule();

    let focusLine = raw.length;
    if (steps.length) {
      const titleLines = renderStyledLines(
        plan.title || this.t("planTitle"),
        { fg: P.bright, bold: true },
        contentWidth
      );
      raw.push(...titleLines.slice(0, 2));
      if (titleLines.length > 2) raw.push(ansi({ fg: P.faint }, "…"));
      const cellCount = Math.max(8, Math.min(14, contentWidth - 14));
      const filled = Math.max(0, Math.min(cellCount, Math.round((stats.percent / 100) * cellCount)));
      const bar =
        ansi({ fg: stats.color, bold: true }, "▰".repeat(filled)) +
        ansi({ fg: P.faint }, "▱".repeat(Math.max(0, cellCount - filled)));
      raw.push(
        this.fitInline(
          bar,
          `${ansi({ fg: P.muted }, `${stats.percent}%`)} ${ansi({ fg: stats.color, bold: true }, `· ${stats.phase}`)}`,
          contentWidth
        )
      );
      raw.push(
        this.fitInline(
          ansi({ fg: P.faint }, this.t("planProgress")),
          ansi({ fg: P.muted }, this.t("planProgressRight", { done: stats.done, total: stats.total })),
          contentWidth
        )
      );
      const currentIndex = steps.findIndex((step) => step.s === "doing");
      const fallbackIndex = currentIndex >= 0 ? currentIndex : steps.findIndex((step) => step.s === "pending");
      if (fallbackIndex >= 0) {
        const current = steps[fallbackIndex];
        raw.push(
          ansi(
            { fg: current.s === "doing" ? P.accent2 : P.faint, bold: true },
            current.s === "doing" ? this.t("planCurrent") : this.t("planNext")
          )
        );
        const focusLines = wrapTokens([{ text: current.t, style: { fg: P.bright, bold: true } }], contentWidth, {
          prefixFirst: ansi({ fg: stats.color, bold: true }, "▸ "),
          prefixRest: "  ",
        });
        for (const line of focusLines) raw.push(applyBg(line, P.selectedBg, contentWidth));
        if (current.note) {
          raw.push(
            ...wrapTokens(
              [{ text: current.note, style: { fg: P.faint } }],
              contentWidth,
              { prefixFirst: "  · ", prefixRest: "    " }
            )
          );
        }
      }
      rule();
      section("☰", this.t("planTitle"), `${stats.done}/${stats.total}`);
      focusLine = raw.length;
      const stateMap = {
        done: { label: this.t("stepDone"), color: P.green },
        doing: { label: this.t("stepDoing"), color: P.accent2 },
        failed: { label: this.t("stepFailed"), color: P.red },
        skipped: { label: this.t("stepSkipped"), color: P.faint },
        pending: { label: this.t("stepPending"), color: P.faint },
      };
      for (let index = 0; index < steps.length; index += 1) {
        const step = steps[index];
        const stepStatus = step.s || "pending";
        const meta = stateMap[stepStatus] || stateMap.pending;
        let marker = "○";
        let markerStyle = { fg: P.faint };
        let titleStyle = { fg: P.text };
        if (stepStatus === "done") {
          marker = "✓";
          markerStyle = { fg: P.green, bold: true };
          titleStyle = { fg: P.muted };
        } else if (stepStatus === "doing") {
          marker = this.spinner();
          markerStyle = { fg: P.accent2, bold: true };
          titleStyle = { fg: P.bright, bold: true };
        } else if (stepStatus === "failed") {
          marker = "✗";
          markerStyle = { fg: P.red, bold: true };
          titleStyle = { fg: P.red };
        } else if (stepStatus === "skipped") {
          marker = "–";
          markerStyle = { fg: P.faint };
          titleStyle = { fg: P.faint, strike: true };
        }
        if (index === fallbackIndex && stepStatus !== "doing") focusLine = raw.length;
        if (stepStatus === "doing") focusLine = raw.length;
        const stateLabel = meta.label;
        const titleWidth = Math.max(4, contentWidth - wcwidth(stateLabel) - 4);
        const wrapped = wrapTokens(
          [{ text: step.t || this.t("stepNumber", { n: index + 1 }), style: titleStyle }],
          titleWidth,
          {
            prefixFirst: ansi(markerStyle, `${marker} `),
            prefixRest: "  ",
          }
        );
        const rowLines = [];
        if (wrapped.length) {
          rowLines.push(this.fitInline(wrapped[0], ansi({ fg: meta.color, bold: stepStatus === "doing" }, stateLabel), contentWidth));
          rowLines.push(...wrapped.slice(1));
        }
        if (step.note && stepStatus !== "done" && stepStatus !== "skipped") {
          rowLines.push(
            ...wrapTokens(
              [{ text: step.note, style: { fg: stepStatus === "failed" ? P.red : P.faint } }],
              contentWidth,
              { prefixFirst: "  · ", prefixRest: "    " }
            )
          );
        }
        if (stepStatus === "doing") {
          for (const line of rowLines) raw.push(applyBg(line, P.selectedBg, contentWidth));
        } else {
          raw.push(...rowLines);
        }
      }
    } else {
      raw.push("");
      raw.push(`${ansi({ fg: P.accent2, bold: true }, "◇")} ${ansi({ fg: P.bright, bold: true }, this.t("planEmptyTitle"))}`);
      raw.push(
        ...wrapTokens(
          [
            {
              text: this.t("planEmptyDesc"),
              style: { fg: P.muted },
            },
          ],
          contentWidth
        )
      );
      focusLine = raw.length;
    }

    const artifacts = this.sidebarArtifacts(3);
    if (artifacts.length) {
      rule();
      section("▸", this.t("artifacts"), `${artifacts.length}`);
      for (const artifact of artifacts) {
        const label = artifact.title || path.basename(artifact.path || "") || this.t("artifactFallback");
        raw.push(
          ...wrapTokens(
            [{ text: label, style: { fg: P.text, bold: true } }],
            contentWidth,
            { prefixFirst: ansi({ fg: P.accent2 }, "· "), prefixRest: "  " }
          )
        );
        raw.push(
          ...wrapTokens(
            [{ text: shortPath(artifact.path), style: { fg: P.cyan } }],
            contentWidth,
            { prefixFirst: ansi({ fg: P.border }, "  "), prefixRest: "  " }
          )
        );
      }
    }

    rule();
    section("◈", this.t("sessionSection"), "");
    const modelText = truncateAnsi(this.currentModelLabel(), Math.max(4, contentWidth - 5));
    raw.push(`${ansi({ fg: P.faint }, `${this.t("model")} `)}${ansi({ fg: P.bright }, modelText)}`);
    const workspaceText = truncateAnsi(shortPath(this.state.workspace || this.cwd), Math.max(4, contentWidth - 5));
    raw.push(`${ansi({ fg: P.faint }, `${this.t("workspace")} `)}${ansi({ fg: P.muted }, workspaceText)}`);
    const branch = this.gitBranch(this.state.workspace || this.cwd);
    if (branch) {
      raw.push(
        `${ansi({ fg: P.faint }, `${this.t("branch")} `)}${ansi({ fg: P.accent2 }, truncateAnsi(branch, Math.max(4, contentWidth - 5)))}`
      );
    }
    const usage = this.usageIndicator();
    if (usage) raw.push(truncateAnsi(usage, contentWidth));

    const languageLineCount = 2;
    const available = Math.max(1, height - languageLineCount);
    let visible = raw;
    if (raw.length > available) {
      const target = Math.min(Math.max(0, focusLine), Math.max(0, raw.length - 1));
      const top = Math.max(0, Math.min(raw.length - available, target - Math.floor(available / 2)));
      visible = raw.slice(top, top + available);
      if (top > 0) visible[0] = ansi({ fg: P.faint }, this.t("historyAbove"));
      if (top + available < raw.length) {
        visible[visible.length - 1] = ansi(
          { fg: P.faint },
          this.t("historyBelow", { n: raw.length - (top + available) })
        );
      }
    }
    const lines = [];
    for (let index = 0; index < Math.max(0, height - languageLineCount); index += 1) {
      const content = visible[index] !== undefined ? visible[index] : "";
      lines.push(applyBg(` ${truncateAnsi(content, contentWidth)}`, P.panelBg, width));
    }
    const language = this.currentLanguage();
    const languageButton = ansi(
      { fg: P.cursorFg, bg: P.accent, bold: true },
      ` ${language.label} ▾ `
    );
    const languageRow = this.fitInline(
      ansi({ fg: P.faint }, `${this.t("languageSection")} `),
      languageButton,
      contentWidth
    );
    this.languageSelectorHit = { x1: 1, x2: width, y: Math.max(1, height) };
    lines.push(applyBg(` ${truncateAnsi(languageRow, contentWidth)}`, P.panelBg, width));
    lines.push(
      applyBg(
        ` ${truncateAnsi(this.keyHints([["Ctrl+B", this.t("taskbarHide")]]), contentWidth)}`,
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
              const sessionTitle =
                displayTitle(session.title, this.t("sessionNew")) || session.first_question || session.id;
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
    } else if (modal.type === "languages") {
      borderColor = P.accent;
      title = `◈ ${this.t("languageTitle")}`;
      const clickRows = new Map();
      modal._clickMap = clickRows;
      body.push(searchLine(this.t("languageSearch"), this.t("languageSearchPlaceholder")));
      body.push("");
      if (!modal.filtered.length) {
        body.push(ansi({ fg: P.muted }, this.t("historyNoMatch")));
      } else {
        const current = this.currentLanguage().code;
        const listRows = Math.max(1, maxBody - 4);
        const rows = this.windowList(
          modal,
          listRows,
          (item, index, selected, cw) => {
            const label = `${item.label}  (${item.code})`;
            const currentTag =
              item.code === current
                ? `  ${ansi({ fg: P.green, bold: true }, this.t("languageCurrent"))}`
                : "";
            return this.optionRow(`${label}${currentTag}`, selected, cw);
          },
          contentWidth
        );
        const listStart = body.length;
        rows.forEach((line, offset) => clickRows.set(listStart + offset, modal.scrollTop + offset));
        body.push(...rows);
      }
      body.push("");
      const total = (modal.filtered || []).length;
      const position = total ? `${(modal.selected || 0) + 1}/${total}` : "0/0";
      body.push(
        `${ansi({ fg: P.faint }, position)}  ${this.keyHints([
          ["↑↓", this.t("historySelect")],
          ["Enter", this.t("historyOpen")],
          ["Esc", this.t("historyBack")],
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
    const layout = this.computeLayout(W);
    const historyWidth = layout.historyWidth;
    const sidebarWidth = layout.rightWidth;
    const hasHistory = historyWidth > 0;
    const hasSidebar = sidebarWidth > 0;
    const mainOffset = hasHistory ? historyWidth + 3 : 0;
    const mainWidth = layout.mainWidth;
    const contentWidth = Math.max(16, mainWidth - 2);
    const contentLeft = Math.max(0, Math.floor((mainWidth - contentWidth) / 2));
    const rows = new Array(H).fill("");
    rows[0] = this.buildHeader(W);
    rows[H - 1] = this.buildFooter(W);
    rows[H - 2] = this.buildHint(W);

    const prompt = this.buildPrompt(mainWidth);
    const promptHeight = prompt.lines.length;
    const promptEnd = H - 3;
    const promptStart = promptEnd - promptHeight + 1;
    this.promptLayout = {
      row0: promptStart,
      resizeRow: promptStart + 1,
      contentRows: Math.max(1, prompt.lines.length - 3),
      boxLeft: mainOffset + prompt.left + 1,
      boxWidth: prompt.width,
      contentX: mainOffset + prompt.left + 4,
      textWidth: Math.max(4, prompt.width - 1 - 4),
      scrollTop: this.inputScrollTop,
    };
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

    this.modalHit = null;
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
        const clickMap = this.state.modal._clickMap;
        if (clickMap && clickMap.size) {
          const clickRows = new Map();
          for (const [bodyIndex, itemIndex] of clickMap.entries()) {
            const y0 = top + 1 + bodyIndex;
            if (y0 >= 0 && y0 < promptStart && y0 < H - 2) clickRows.set(y0 + 1, itemIndex);
          }
          if (clickRows.size) {
            this.modalHit = {
              x1: mainOffset + left + 1,
              x2: mainOffset + left + modalWidth,
              y1: top + 2,
              y2: top + modalLines.length,
              rows: clickRows,
            };
          }
        }
      }
    }

    if (hasSidebar) {
      const sidebarHeight = Math.max(1, H - 3);
      const sidebarLines = this.buildPlanSidebar(sidebarWidth, sidebarHeight);
      if (this.languageSelectorHit) {
        this.languageSelectorHit = {
          ...this.languageSelectorHit,
          x1: mainOffset + mainWidth + 3,
          x2: mainOffset + mainWidth + 2 + sidebarWidth,
        };
      }
      const separator = ansi({ fg: P.border }, "│");
      for (let y = 1; y <= H - 3; y += 1) {
        const mainRow = padAnsi(rows[y] || "", mainWidth);
        const sideLine = sidebarLines[y - 1] || applyBg("", P.panelBg, sidebarWidth);
        rows[y] = `${mainRow}${separator} ${sideLine} `;
      }
    } else {
      this.languageSelectorHit = null;
    }

    if (hasHistory) {
      const historyHeight = Math.max(1, H - 3);
      const historyLines = this.buildHistorySidebar(historyWidth, historyHeight);
      const separator = ansi({ fg: P.border }, "│");
      for (let y = 1; y <= H - 3; y += 1) {
        const leftLine = historyLines[y - 1] || applyBg("", P.panelBg, historyWidth);
        const rightPart = hasSidebar ? rows[y] || "" : padAnsi(rows[y] || "", mainWidth);
        rows[y] = `${leftLine} ${separator} ${rightPart}`;
      }
    } else {
      this.historySidebarToggle = null;
    }

    const cursorScreenRow = Math.min(
      H - 1,
      Math.max(0, promptStart + (prompt.cursorRow == null ? 0 : prompt.cursorRow))
    );
    const cursorScreenCol = Math.min(
      W - 1,
      Math.max(0, mainOffset + prompt.left + (prompt.cursorCol == null ? 3 : prompt.cursorCol))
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

module.exports = {
  TuiApp,
  runTui,
  COMMANDS,
  detectLocale,
  resolveInitialLocale,
  normalizeLocaleCode,
  matchLocaleCode,
  loadTuiPrefs,
  saveTuiPrefs,
};
