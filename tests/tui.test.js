"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");

const core = require("../bin/tui-core");
const { TuiApp } = require("../bin/tui");

function makeApp() {
  const app = Object.create(TuiApp.prototype);
  app.version = "0.1.0";
  app.cwd = "/root";
  app.locale = "zh-CN";
  app.rows = 30;
  app.cols = 100;
  app.input = { text: "", cursor: 0 };
  app.history = [];
  app.inputScrollTop = 0;
  app.popupIndex = 0;
  app.spinnerIndex = 0;
  app.lastMaxScroll = 0;
  app.closing = false;
  app.renderTimer = null;
  app.toastTimer = null;
  app.cancelTimer = null;
  app.state = {
    ready: true,
    sessionId: "s1",
    sessionTitle: "新会话",
    workspace: "/root",
    provider: "deepseek",
    modelName: "deepseek-flash",
    model: "deepseek/deepseek-flash",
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
  app.inputDragging = false;
  app.promptLayout = null;
  app.scheduleRender = () => {};
  app.render = () => {};
  app.toast = () => {};
  return app;
}

test("width and truncate handle CJK and ANSI without losing styles", () => {
  assert.equal(core.wcwidth("你好"), 4);
  assert.equal(core.wcwidth("a你b"), 4);
  assert.equal(core.stripAnsi("\x1b[31m你好\x1b[0m"), "你好");
  assert.equal(core.truncateAnsi("hello", 10, "…"), "hello");
  const clipped = core.truncateAnsi("\x1b[31m你好世界\x1b[0m", 5, "…");
  assert.equal(core.stripAnsi(clipped), "你好…");
  assert.ok(clipped.includes("\x1b[31m"));
});

test("applyBg pads to exact visible width and keeps background after resets", () => {
  const line = core.applyBg(`${core.ansi({ fg: core.P.accent }, "你好")}`, core.P.userBg, 10);
  assert.equal(core.wcwidth(core.stripAnsi(line)), 10);
  assert.ok(line.startsWith("\x1b[48;"));
  assert.ok(line.includes("\x1b[0m\x1b[48;"));
});

test("markdown renderer covers headings, lists, code and tables", () => {
  const text = [
    "# 标题",
    "",
    "这是 **粗体** 和 `code`。",
    "",
    "- 项目一",
    "- [x] 已完成",
    "",
    "```js",
    "const x = 1;",
    "```",
    "",
    "| A | B |",
    "| --- | --- |",
    "| 1 | 2 |",
  ].join("\n");
  const lines = core.renderMarkdown(text, 40);
  const plain = lines.map(core.stripAnsi).join("\n");
  assert.match(plain, /标题/);
  assert.match(plain, /粗体/);
  assert.match(plain, /code/);
  assert.match(plain, /项目一/);
  assert.match(plain, /☑ 已完成/);
  assert.match(plain, /const x = 1;/);
  assert.match(plain, /A\s+│\s+B/);
  assert.ok(!plain.includes("**"));
});

test("markdown renderer handles embedded HTML and rich markup", () => {
  const html = [
    "<h1>标题</h1>",
    "<p>这是 <strong>粗体</strong>、<em>斜体</em> 和 <code>&lt;div&gt;</code><br>换行 &amp; &nbsp;实体</p>",
    "<ul><li>项目一</li><li><input type=\"checkbox\" checked> 已完成</li></ul>",
    "<ol start=\"3\"><li>第三</li><li>第四</li></ol>",
    "<table><tr><th>名称</th><th>值</th></tr><tr><td><b>A</b></td><td>1</td></tr></table>",
    "<details><summary>展开详情</summary><p>内部 <a href=\"https://example.com\">链接</a></p></details>",
    "<pre><code class=\"language-js\">const x = 1;\nconsole.log(x);</code></pre>",
    "<blockquote><p>引用内容</p></blockquote>",
  ].join("\n");
  const lines = core.renderMarkdown(html, 46);
  const plain = lines.map(core.stripAnsi).join("\n");
  assert.match(plain, /▌ 标题/);
  assert.match(plain, /粗体/);
  assert.match(plain, /斜体/);
  assert.match(plain, /<div>/);
  assert.match(plain, /换行 &/);
  assert.match(plain, /实体/);
  assert.match(plain, /• 项目一/);
  assert.match(plain, /☑ 已完成/);
  assert.match(plain, /3\. 第三/);
  assert.match(plain, /4\. 第四/);
  assert.match(plain, /名称\s+│\s+值/);
  assert.match(plain, /A\s+│\s+1/);
  assert.match(plain, /展开详情/);
  assert.match(plain, /链接 \(https:\/\/example\.com\)/);
  assert.match(plain, /╭─ js/);
  assert.match(plain, /const x = 1;/);
  assert.match(plain, /▕ 引用内容/);
  assert.ok(!plain.includes("<strong>"));
  assert.ok(!plain.includes("<table>"));
  assert.ok(!plain.includes("&amp;"));
});

test("markdown renderer supports inline links, images, code spans and heading variants", () => {
  const text = [
    "Setext 一级",
    "=====",
    "",
    "Setext 二级",
    "-----",
    "",
    "行内 `<b>保留</b>` 与 ``带 ` 的代码`` 与 ***粗斜体*** 与 snake_case_name",
    "",
    "![图片说明](https://x/a.png) 和 <https://example.com> 以及 https://auto.test/path.",
    "",
    "> 第一行",
    "> 第二行",
    ">> 嵌套引用",
    "",
    "- 第一项",
    "  继续说明",
    "- 第二项",
    "",
    "    indented code",
  ].join("\n");
  const lines = core.renderMarkdown(text, 60);
  const plain = lines.map(core.stripAnsi).join("\n");
  assert.match(plain, /▌ Setext 一级/);
  assert.match(plain, /▏ Setext 二级/);
  assert.match(plain, /<b>保留<\/b>/);
  assert.match(plain, /带 ` 的代码/);
  assert.match(plain, /粗斜体/);
  assert.match(plain, /snake_case_name/);
  assert.match(plain, /▧ 图片说明 \(https:\/\/x\/a\.png\)/);
  assert.match(plain, /https:\/\/example\.com/);
  assert.match(plain, /https:\/\/auto\.test\/path/);
  assert.match(plain, /▕ 第一行/);
  assert.match(plain, /嵌套引用/);
  assert.match(plain, /继续说明/);
  assert.match(plain, /indented code/);
  assert.ok(!plain.includes("***"));
});

test("syntax highlighting, diff rendering and gradients preserve content", () => {
  const tokens = core.highlightCodeLine("const x = 42; // hi", "js", core.P);
  assert.equal(tokens.map((token) => token.text).join(""), "const x = 42; // hi");
  assert.ok(tokens.some((token) => token.style && token.style.bold));

  const diff = "--- a.js\n+++ b.js\n@@ -1 +1 @@\n-old()\n+new()";
  assert.deepEqual(core.diffStats(diff), { additions: 1, deletions: 1 });
  const diffPlain = core.renderDiffLines(diff, 40, core.P).map(core.stripAnsi).join("\n");
  assert.match(diffPlain, /-old\(\)/);
  assert.match(diffPlain, /\+new\(\)/);

  const code = core
    .renderMarkdown("```js\n  const x = 1;\n```", 40, core.P)
    .map(core.stripAnsi)
    .join("\n");
  assert.match(code, /│   const x = 1;/);

  const kept = core
    .wrapTokens([{ text: "  indented", style: {} }], 20, { keepLeadingSpaces: true })
    .map(core.stripAnsi);
  assert.equal(kept[0], "  indented");

  const gradient = core.gradientText("abc", "#000000", "#ffffff");
  assert.ok(gradient.includes("38;2;"));
});

test("styled text wraps by display width without splitting CJK cells", () => {
  const lines = core.renderStyledLines("中文宽度测试内容", { fg: core.P.text }, 8);
  for (const line of lines) assert.ok(core.wcwidth(core.stripAnsi(line)) <= 8);
  assert.equal(lines.map(core.stripAnsi).join(""), "中文宽度测试内容");
});

test("tool args, token and duration formatting stay concise", () => {
  assert.equal(core.describeToolArgs("run_shell", { command: "echo hi\n&& ls" }), "echo hi && ls");
  assert.equal(core.describeToolArgs("read_file", { path: "/tmp/a.txt" }), "/tmp/a.txt");
  assert.equal(core.describeToolArgs("make_plan", { title: "世界知名软件产品" }), "世界知名软件产品");
  assert.equal(core.formatDuration(123), "123ms");
  assert.equal(core.formatDuration(1234), "1.2s");
  assert.equal(core.formatTokens({ session_total: { context_tokens: 12000, cost: 0.0012 } }), "12k tok · $0.0012");
  assert.equal(core.displayTitle("New task"), "新会话");
  assert.equal(core.displayTitle("产品计划"), "产品计划");
});

test("input visual lines map cursor across soft wraps and newlines", () => {
  const text = "你好世界\nabc";
  const segments = core.inputVisualLines(text, 4);
  assert.deepEqual(segments, [
    { start: 0, end: 2 },
    { start: 2, end: 4 },
    { start: 5, end: 8 },
  ]);
  assert.equal(core.findCursorSegment(text, segments, 0), 0);
  assert.equal(core.findCursorSegment(text, segments, 2), 1);
  assert.equal(core.findCursorSegment(text, segments, 4), 1);
  assert.equal(core.findCursorSegment(text, segments, 5), 2);
  assert.equal(core.findCursorSegment(text, segments, 8), 2);
});

test("InputParser handles bracketed paste, escape sequences and control keys", () => {
  const keys = [];
  const parser = new core.InputParser((key) => keys.push(key));
  parser.feed("\x1b[200~line1\r\nline2\x1b[201~");
  parser.feed("\x1b[A");
  parser.feed("\x1b[1;5D");
  parser.feed("\x1b[13;2u");
  parser.feed("\x03");
  parser.feed("中文");
  parser.dispose();
  assert.deepEqual(keys[0], { name: "paste", text: "line1\nline2" });
  assert.equal(keys[1].name, "up");
  assert.equal(keys[2].name, "left");
  assert.equal(keys[2].ctrl, true);
  assert.equal(keys[3].name, "enter");
  assert.equal(keys[3].newline, true);
  assert.equal(keys[4].name, "ctrl+c");
  assert.deepEqual(keys[5], { name: "text", text: "中文" });
});

test("InputParser splits a paste that arrives in chunks", () => {
  const keys = [];
  const parser = new core.InputParser((key) => keys.push(key));
  parser.feed("\x1b[200~abc");
  parser.feed("def\x1b[201~");
  parser.dispose();
  assert.deepEqual(keys, [{ name: "paste", text: "abcdef" }]);
});

test("InputParser parses SGR mouse motion/click and ignores focus events", () => {
  const keys = [];
  const parser = new core.InputParser((key) => keys.push(key));
  parser.feed("\x1b[M !!");
  parser.feed("\x1b[<35;10;20M");
  parser.feed("\x1b[<0;10;20m");
  parser.feed("\x1b[I");
  parser.feed("\x1b[O");
  parser.feed("\x1b[M");
  parser.feed(" !!");
  parser.feed("hello");
  parser.dispose();
  assert.deepEqual(keys.map((key) => key.name), ["mouse", "mouse", "text"]);
  assert.equal(keys[0].motion, true);
  assert.equal(keys[0].x, 10);
  assert.equal(keys[0].y, 20);
  assert.equal(keys[1].button, 0);
  assert.equal(keys[1].pressed, false);
  assert.deepEqual(keys[2], { name: "text", text: "hello" });
});

test("InputParser handles Shift+Enter through kitty, modifyOtherKeys and CSI u", () => {
  const keys = [];
  const parser = new core.InputParser((key) => keys.push(key));
  parser.feed("\x1b[13;2u");
  parser.feed("\x1b[27;2;13~");
  parser.feed("\x1b[99;5u");
  parser.feed("\x1b[13;5u");
  parser.dispose();
  assert.equal(keys[0].name, "enter");
  assert.equal(keys[0].newline, true);
  assert.equal(keys[1].name, "enter");
  assert.equal(keys[1].newline, true);
  assert.equal(keys[2].name, "ctrl+c");
  assert.equal(keys[3].name, "enter");
  assert.equal(keys[3].newline, true);

  const app = makeApp();
  app.input = { text: "a", cursor: 1 };
  app.onKey({ name: "enter", newline: true, shift: true });
  assert.equal(app.input.text, "a\n");
});

test("InputParser maps tracked mouse wheel events to viewport scrolling", () => {
  const keys = [];
  const parser = new core.InputParser((key) => keys.push(key));
  parser.feed("\x1b[<64;10;20M");
  parser.feed("\x1b[<65;10;20M");
  parser.feed("\x1b[M`!!");
  parser.feed("\x1b[Ma!!");
  parser.feed("\x1b[<32;10;20M");
  parser.dispose();
  assert.deepEqual(keys.map((key) => key.name), ["wheelup", "wheeldown", "wheelup", "wheeldown", "mouse"]);
  assert.equal(keys[0].x, 10);
  assert.equal(keys[0].y, 20);
});

test("prompt box height stays fixed while text wraps and scrolls internally", () => {
  const app = makeApp();
  app.rows = 30;
  app.cols = 100;
  const shortPrompt = app.buildPrompt(100);
  app.input = { text: "这是一段很长的输入内容，".repeat(30), cursor: 0 };
  const longPrompt = app.buildPrompt(100);
  assert.equal(shortPrompt.lines.length, 6);
  assert.equal(longPrompt.lines.length, shortPrompt.lines.length);
  assert.equal(shortPrompt.cursorRow, 1);
  assert.equal(longPrompt.cursorRow, 1);
  assert.equal(shortPrompt.width, longPrompt.width);
  assert.equal(shortPrompt.left, longPrompt.left);
  assert.equal(shortPrompt.width, 98);
  assert.equal(shortPrompt.left, 1);
  assert.equal(core.wcwidth(core.stripAnsi(shortPrompt.lines[0])), 98);
});

test("middle conversation and prompt fill the available main column width", () => {
  const app = makeApp();
  for (const cols of [100, 120, 150, 180]) {
    const layout = app.computeLayout(cols);
    const prompt = app.buildPrompt(layout.mainWidth);
    assert.equal(prompt.width, layout.mainWidth - 2);
    assert.equal(prompt.left, 1);
    assert.equal(core.wcwidth(core.stripAnsi(prompt.lines[0])), layout.mainWidth - 2);
  }
});

test("clipboard shortcuts paste system or OSC52 clipboard text", () => {
  const keys = [];
  const parser = new core.InputParser((key) => keys.push(key));
  parser.feed("\x16");
  parser.feed("\x1b[2~");
  const b64 = Buffer.from("粘贴测试", "utf8").toString("base64");
  parser.feed(`\x1b]52;c;${b64}\x07`);
  parser.dispose();
  assert.deepEqual(keys.map((key) => key.name), ["ctrl+v", "pasteShortcut", "clipboard"]);
  assert.equal(keys[2].text, "粘贴测试");

  const app = makeApp();
  app.readSystemClipboard = () => "hello\nworld\n";
  app.onKey({ name: "ctrl+v" });
  assert.equal(app.input.text, "hello\nworld");
  assert.equal(app.input.cursor, "hello\nworld".length);
});

test("exit, quit, /exit and /quit all quit the terminal", async () => {
  const app = makeApp();
  const exits = [];
  app.shutdown = (code) => exits.push(code);
  for (const value of ["exit", "quit", "/exit", "/quit", " EXIT "]) {
    app.input = { text: value, cursor: value.length };
    await app.submitInput();
  }
  assert.deepEqual(exits, [0, 0, 0, 0, 0]);
});

test("wheel keys scroll only the conversation viewport", () => {
  const app = makeApp();
  app.rows = 20;
  app.lastMaxScroll = 50;
  app.onKey({ name: "wheelup" });
  assert.equal(app.state.scrollOffset, 3);
  app.onKey({ name: "wheelup" });
  assert.equal(app.state.scrollOffset, 6);
  app.onKey({ name: "wheeldown" });
  assert.equal(app.state.scrollOffset, 3);
  app.onKey({ name: "wheeldown" });
  assert.equal(app.state.scrollOffset, 0);
});

test("event reducer reconciles optimistic messages and streamed assistant content", () => {
  const app = makeApp();
  app.state.items.push({ type: "user", msgId: "", content: "你好", pending: true });
  app.state.busy = true;
  app.state.busyStartedAt = Date.now();
  app.handleEvent({ id: 1, type: "message.saved", payload: { msg_id: "m1", role: "user", content: "你好" } });
  assert.equal(app.state.items.length, 1);
  assert.equal(app.state.items[0].msgId, "m1");
  assert.equal(app.state.items[0].pending, false);

  app.handleEvent({ id: 2, type: "delta", payload: { msg_id: "m2", text: "你" } });
  app.handleEvent({ id: 3, type: "reasoning", payload: { msg_id: "m2", text: "想" } });
  app.handleEvent({ id: 4, type: "delta", payload: { msg_id: "m2", text: "好" } });
  app.handleEvent({ id: 5, type: "message.saved", payload: { msg_id: "m2", role: "assistant", content: "你好" } });
  const assistant = app.state.items.find((item) => item.type === "assistant");
  assert.equal(assistant.content, "你好");
  assert.equal(assistant.reasoning, "想");
  assert.equal(assistant.streaming, false);
  assert.equal(app.state.items.filter((item) => item.type === "assistant").length, 1);

  app.state.turnStartedAt = Date.now() - 1200;
  app.state.turnToolCount = 2;
  app.handleEvent({ id: 6, type: "done", payload: { text: "你好" } });
  assert.equal(app.state.busy, false);
  assert.equal(app.state.items.filter((item) => item.type === "assistant").length, 1);
  const finished = app.state.items.find((item) => item.type === "assistant");
  assert.equal(finished.stats.tools, 2);
  assert.ok(finished.stats.ms >= 1000);
});

test("event reducer tracks tools, approvals, titles and usage", () => {
  const app = makeApp();
  app.handleEvent({ id: 1, type: "tool.start", payload: { call_id: "c1", tool: "make_plan", args: { title: "计划" } } });
  app.handleEvent({
    id: 2,
    type: "approval.required",
    payload: { approval_id: "a1", call_id: "c1", tool: "make_plan", args: { title: "计划" }, preview: "创建文件" },
  });
  assert.equal(app.state.modal.type, "approval");
  app.handleEvent({ id: 3, type: "tool.end", payload: { call_id: "c1", tool: "make_plan", ok: true, ms: 120, summary: "done" } });
  assert.equal(app.state.items[0].status, "done");
  assert.equal(app.state.items[0].ok, true);
  app.handleEvent({ id: 4, type: "approval.resolved", payload: { approval_id: "a1", approved: true } });
  assert.equal(app.state.modal, null);
  assert.equal(app.state.approval, null);

  app.handleEvent({ id: 5, type: "session.updated", payload: { title: "真实标题" } });
  assert.equal(app.state.sessionTitle, "真实标题");
  app.handleEvent({ id: 6, type: "usage", payload: { session_total: { context_tokens: 1000, cost: 0.01 } } });
  assert.equal(core.formatTokens(app.state.usage), "1.0k tok · $0.010");
});

test("plan updates render a right sidebar with progress and step states", () => {
  const app = makeApp();
  app.handleEvent({
    type: "plan.updated",
    payload: {
      title: "发布计划",
      steps: [
        { t: "调研需求", s: "done", note: "" },
        { t: "实现功能", s: "doing", note: "正在编写" },
        { t: "发布上线", s: "pending", note: "" },
      ],
    },
  });
  assert.ok(app.state.plan);
  assert.equal(app.planStats().done, 1);
  assert.equal(app.planStats().total, 3);
  assert.equal(app.planStats().phase, "执行中");
  assert.ok(app.sidebarWidthFor(120) >= 28);
  assert.equal(app.sidebarWidthFor(80), 0);
  const sidebar = app.buildPlanSidebar(34, 20).map(core.stripAnsi).join("\n");
  assert.match(sidebar, /执行计划/);
  assert.match(sidebar, /发布计划/);
  assert.match(sidebar, /调研需求/);
  assert.match(sidebar, /实现功能/);
  assert.match(sidebar, /发布上线/);
  assert.match(sidebar, /1\/3/);
  assert.match(sidebar, /当前焦点/);
  assert.match(sidebar, /执行中/);

  app.state.planVisible = false;
  assert.equal(app.sidebarWidthFor(120), 0);
  app.state.planVisible = true;

  app.handleEvent({ type: "plan.updated", payload: { title: "", steps: [] } });
  assert.equal(app.state.plan, null);
});

test("right taskbar stays available with empty plan, artifacts and session status", () => {
  const app = makeApp();
  app.state.workspace = "/workspace/hao-yuan";
  app.state.provider = "deepseek";
  app.state.modelName = "deepseek-flash";
  app.state.model = "deepseek/deepseek-flash";
  app.state.usage = { session_total: { context_tokens: 12000, cost: 0.0012 } };
  assert.ok(app.sidebarWidthFor(120) >= 28);
  assert.equal(app.sidebarWidthFor(91), 0);
  const empty = app.buildPlanSidebar(34, 22).map(core.stripAnsi).join("\n");
  assert.match(empty, /任务栏/);
  assert.match(empty, /暂无执行计划/);
  assert.match(empty, /deepseek\/deepseek-flash/);
  assert.match(empty, /12k/);
  assert.match(empty, /Ctrl\+B/);

  app.state.items.push({ type: "artifact", path: "/tmp/demo/plan.html", title: "发布计划", kind: "plan" });
  const withArtifact = app.buildPlanSidebar(34, 24).map(core.stripAnsi).join("\n");
  assert.match(withArtifact, /最近产物/);
  assert.match(withArtifact, /发布计划/);
  assert.match(withArtifact, /plan\.html/);
});

test("language selector in right taskbar switches UI language and persists", () => {
  const app = makeApp();
  app.rows = 28;
  app.cols = 150;
  app.opts = {};
  app.state.sessionId = "s1";
  app.state.workspace = "/workspace/hao-yuan";
  app.state.sessions = [
    { id: "s1", title: "当前会话", status: "done", updated_at: "2026-12-24 12:00:00" },
  ];
  app.state.plan = {
    title: "发布计划",
    steps: [
      { t: "实现语言选择", s: "doing", note: "" },
      { t: "补充测试", s: "pending", note: "" },
    ],
  };
  let persisted = "";
  app.persistLocale = (code) => {
    persisted = code;
  };
  const zhSidebar = app.buildPlanSidebar(34, 25).map(core.stripAnsi).join("\n");
  assert.match(zhSidebar, /任务栏/);
  assert.match(zhSidebar, /语言/);
  assert.match(zhSidebar, /简体中文/);
  app.render = TuiApp.prototype.render;
  const originalWrite = process.stdout.write;
  process.stdout.write = () => true;
  try {
    app.render();
  } finally {
    process.stdout.write = originalWrite;
  }
  const hit = app.languageSelectorHit;
  assert.ok(hit);
  assert.equal(hit.y, 25);
  assert.ok(hit.x1 > 100);
  assert.ok(hit.x2 <= app.cols);

  app.render = () => {};
  app.onKey({ name: "mouse", motion: false, pressed: true, button: 0, x: hit.x1 + 2, y: hit.y });
  assert.equal(app.state.modal.type, "languages");
  assert.ok(app.state.modal.items.some((item) => item.code === "en"));

  app.setLocale("en");
  assert.equal(app.locale, "en");
  assert.equal(persisted, "en");
  assert.match(core.stripAnsi(app.buildHeader(150)), /Hide history/);
  const enSidebar = app.buildPlanSidebar(34, 25).map(core.stripAnsi).join("\n");
  assert.match(enSidebar, /Taskbar/);
  assert.match(enSidebar, /Language/);
  assert.match(enSidebar, /English/);
  assert.match(enSidebar, /Plan/);

  app.openLanguagesModal();
  const modal = app.buildModalLines(80, 20);
  const modalText = modal.lines.map(core.stripAnsi).join("\n");
  assert.match(modalText, /Language/);
  assert.match(modalText, /English/);
});

test("language modal lists web locales and supports mouse selection", async () => {
  const app = makeApp();
  app.rows = 30;
  app.cols = 150;
  app.opts = {};
  app.state.workspace = "/workspace/hao-yuan";
  app.state.sessionId = "s1";
  let persisted = "";
  app.persistLocale = (code) => {
    persisted = code;
  };
  app.openLanguagesModal();
  const codes = app.state.modal.items.map((item) => item.code);
  assert.equal(codes.length, 11);
  for (const code of ["zh-CN", "zh-TW", "en", "ja", "de", "ko", "fr", "es", "pt-BR", "it", "pl"]) {
    assert.ok(codes.includes(code), `missing locale ${code}`);
  }
  let output = "";
  const originalWrite = process.stdout.write;
  process.stdout.write = (chunk) => {
    output += String(chunk);
    return true;
  };
  try {
    app.render = TuiApp.prototype.render;
    app.render();
  } finally {
    process.stdout.write = originalWrite;
  }
  assert.ok(app.modalHit);
  assert.ok(app.modalHit.rows.size >= 11);
  const targetIndex = app.state.modal.items.findIndex((item) => item.code === "ja");
  const entry = [...app.modalHit.rows.entries()].find(([, index]) => index === targetIndex);
  assert.ok(entry);
  app.render = () => {};
  app.onKey({
    name: "mouse",
    motion: false,
    pressed: true,
    button: 0,
    x: app.modalHit.x1 + 2,
    y: entry[0],
  });
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(app.locale, "ja");
  assert.equal(persisted, "ja");
  assert.equal(app.state.modal, null);
  assert.match(core.stripAnsi(app.buildHeader(150)), /Hide history/);
  const sidebar = app.buildPlanSidebar(34, 25).map(core.stripAnsi).join("\n");
  assert.match(sidebar, /日本語/);
  assert.match(sidebar, /Taskbar/);
});

test("locale detection matches system region and saved preference overrides regional default", () => {
  const { matchLocaleCode, resolveInitialLocale } = require("../bin/tui");
  assert.equal(matchLocaleCode("zh-CN"), "zh-CN");
  assert.equal(matchLocaleCode("zh-HK"), "zh-TW");
  assert.equal(matchLocaleCode("en_US.UTF-8"), "en");
  assert.equal(matchLocaleCode("ja-JP"), "ja");
  assert.equal(matchLocaleCode("de-DE"), "de");
  assert.equal(matchLocaleCode("pt-PT"), "pt-BR");
  assert.equal(matchLocaleCode("ko_KR.UTF-8"), "ko");
  assert.equal(resolveInitialLocale({}, { locale: "ja" }, {}, () => "en-US"), "ja");
  assert.equal(resolveInitialLocale({}, {}, {}, () => "de-DE"), "de");
  assert.equal(
    resolveInitialLocale({ locale: "fr" }, { locale: "ja" }, { HAOYUAN_LOCALE: "ko" }, () => "en-US"),
    "fr"
  );
  assert.equal(resolveInitialLocale({}, {}, { HAOYUAN_LOCALE: "ko" }, () => "en-US"), "ko");
});

test("language preference persists to disk and reloads on next start", () => {
  const fs = require("node:fs");
  const os = require("node:os");
  const path = require("node:path");
  const file = path.join(os.tmpdir(), `haoyuan-tui-prefs-${process.pid}-${Date.now()}.json`);
  const previous = process.env.HAOYUAN_TUI_PREFS;
  process.env.HAOYUAN_TUI_PREFS = file;
  try {
    const { saveTuiPrefs, loadTuiPrefs, resolveInitialLocale } = require("../bin/tui");
    saveTuiPrefs({ locale: "ja" });
    assert.equal(loadTuiPrefs().locale, "ja");
    assert.equal(resolveInitialLocale({}, loadTuiPrefs(), {}, () => "en-US"), "ja");
  } finally {
    if (previous === undefined) delete process.env.HAOYUAN_TUI_PREFS;
    else process.env.HAOYUAN_TUI_PREFS = previous;
    try {
      fs.unlinkSync(file);
    } catch {
      /* ignore */
    }
  }
});

test("ctrl+b toggles the right taskbar even before a plan exists", () => {
  const app = makeApp();
  app.cols = 120;
  const toasts = [];
  app.toast = (message) => toasts.push(message);
  app.onKey({ name: "ctrl+b" });
  assert.equal(app.state.planVisible, false);
  assert.equal(app.sidebarWidthFor(120), 0);
  app.onKey({ name: "ctrl+b" });
  assert.equal(app.state.planVisible, true);
  assert.ok(app.sidebarWidthFor(120) >= 28);
  assert.match(toasts[1], /显示右侧任务栏/);
});

test("full screen render keeps conversation left and taskbar right", () => {
  const app = makeApp();
  app.rows = 26;
  app.cols = 112;
  app.state.items.push({ type: "user", msgId: "u1", content: "优化终端任务栏", pending: false });
  app.state.items.push({
    type: "assistant",
    msgId: "a1",
    content: "已完成终端任务栏优化。",
    reasoning: "",
    streaming: false,
    saved: true,
  });
  app.state.plan = {
    title: "终端体验升级",
    steps: [
      { t: "梳理对话区布局", s: "done", note: "" },
      { t: "实现右侧任务栏", s: "doing", note: "正在渲染步骤" },
      { t: "完成自测", s: "pending", note: "" },
    ],
  };
  app.render = TuiApp.prototype.render;
  let output = "";
  const originalWrite = process.stdout.write;
  process.stdout.write = (chunk) => {
    output += String(chunk);
    return true;
  };
  try {
    app.render();
  } finally {
    process.stdout.write = originalWrite;
  }
  const plain = core.stripAnsi(output);
  assert.match(plain, /优化终端任务栏/);
  assert.match(plain, /已完成终端任务栏优化/);
  assert.match(plain, /任务栏/);
  assert.match(plain, /终端体验升级/);
  assert.match(plain, /实现右侧任务栏/);
});

test("three-column layout computes history, conversation and taskbar widths", () => {
  const app = makeApp();
  const wide = app.computeLayout(150);
  assert.ok(wide.historyWidth >= 28);
  assert.ok(wide.rightWidth >= 28);
  assert.ok(wide.mainWidth >= 60);
  assert.equal(wide.historyWidth + wide.rightWidth + wide.mainWidth + 6, 150);
  const medium = app.computeLayout(120);
  assert.ok(medium.historyWidth >= 22);
  assert.ok(medium.rightWidth >= 28);
  assert.equal(medium.historyWidth + medium.rightWidth + medium.mainWidth + 6, 120);
  const narrow = app.computeLayout(110);
  assert.equal(narrow.historyWidth, 0);
  assert.ok(narrow.rightWidth >= 28);
  assert.equal(narrow.rightWidth + narrow.mainWidth + 3, 110);
  app.state.historyVisible = false;
  const hidden = app.computeLayout(150);
  assert.equal(hidden.historyWidth, 0);
  assert.equal(hidden.rightWidth + hidden.mainWidth + 3, 150);
});

test("left history sidebar renders grouped sessions, statuses and filters", () => {
  const app = makeApp();
  app.state.sessionId = "s_current";
  app.state.sessions = [
    { id: "s_current", title: "当前终端优化", status: "running", updated_at: "2026-12-24 12:00:00" },
    { id: "s_old", title: "历史发布计划", status: "done", updated_at: "2020-01-01 10:00:00" },
    { id: "s_error", title: "修复错误", status: "error", updated_at: "2020-01-02 10:00:00" },
  ];
  const lines = app.buildHistorySidebar(30, 24).map(core.stripAnsi).join("\n");
  assert.match(lines, /会话历史/);
  assert.match(lines, /当前终端优化/);
  assert.match(lines, /历史发布计划/);
  assert.match(lines, /修复错误/);
  assert.match(lines, /更早/);
  assert.match(lines, /Ctrl\+F/);

  app.state.historyQuery = "发布";
  assert.equal(app.filteredSessions().length, 1);
  assert.equal(app.filteredSessions()[0].id, "s_old");
  const filtered = app.buildHistorySidebar(30, 24).map(core.stripAnsi).join("\n");
  assert.match(filtered, /历史发布计划/);
  assert.doesNotMatch(filtered, /当前终端优化/);
});

test("history sidebar keyboard interaction filters, navigates and switches sessions", async () => {
  const app = makeApp();
  app.cols = 150;
  app.opts = {};
  app.state.sessionId = "s1";
  app.state.sessions = [
    { id: "s1", title: "新会话", status: "done", updated_at: "2026-12-24 12:00:00" },
    { id: "s2", title: "发布计划", status: "done", updated_at: "2026-12-23 12:00:00" },
  ];
  app.onKey({ name: "ctrl+f" });
  assert.equal(app.state.historyFocused, true);
  assert.equal(app.state.historyCursor, 0);
  app.onKey({ name: "down" });
  assert.equal(app.state.historyCursor, 1);
  app.onKey({ name: "up" });
  assert.equal(app.state.historyCursor, 0);
  app.onKey({ name: "text", text: "发布" });
  assert.equal(app.state.historyQuery, "发布");
  assert.equal(app.filteredSessions().length, 1);
  app.onKey({ name: "backspace" });
  app.onKey({ name: "backspace" });
  assert.equal(app.state.historyQuery, "");
  app.onKey({ name: "escape" });
  assert.equal(app.state.historyFocused, false);

  const switched = [];
  app.switchSession = (id) => {
    switched.push(id);
    return Promise.resolve();
  };
  app.onKey({ name: "ctrl+f" });
  app.state.historyCursor = 1;
  app.onKey({ name: "enter" });
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(switched, ["s2"]);
});

test("mouse hover/click in history sidebar focuses it and keyboard navigates", async () => {
  const app = makeApp();
  app.rows = 28;
  app.cols = 150;
  app.opts = {};
  app.state.sessionId = "s1";
  app.state.sessions = [
    { id: "s1", title: "最新会话", status: "done", updated_at: "2026-12-24 12:00:00" },
    { id: "s2", title: "第二个会话", status: "done", updated_at: "2026-12-23 12:00:00" },
    { id: "s3", title: "第三个会话", status: "done", updated_at: "2026-12-22 12:00:00" },
  ];
  const layout = app.computeLayout(150);
  app.buildHistorySidebar(layout.historyWidth, app.rows - 3);
  const entry = [...app.historyRowMap.entries()].find(([, sessionIndex]) => sessionIndex === 1);
  assert.ok(entry);
  const y = entry[0] + 2;

  app.onKey({ name: "mouse", motion: true, pressed: true, button: 3, x: 5, y });
  assert.equal(app.state.historyFocused, true);
  assert.equal(app.state.historyCursor, 1);
  app.onKey({ name: "up" });
  assert.equal(app.state.historyCursor, 0);
  app.onKey({ name: "down" });
  assert.equal(app.state.historyCursor, 1);

  const switched = [];
  app.switchSession = (id) => {
    switched.push(id);
    return Promise.resolve();
  };
  app.onKey({ name: "mouse", motion: false, pressed: true, button: 0, x: 5, y });
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(switched, ["s2"]);

  app.state.historyFocused = true;
  app.onKey({ name: "mouse", motion: true, pressed: true, button: 3, x: 90, y: 10 });
  assert.equal(app.state.historyFocused, false);

  app.state.historyFocused = false;
  app.state.historyCursor = 0;
  app.onKey({ name: "wheeldown", x: 5, y });
  assert.equal(app.state.historyFocused, true);
  assert.equal(app.state.historyCursor, 1);
});

test("clicking history header or global history badge hides and shows the sidebar", () => {
  const app = makeApp();
  app.rows = 28;
  app.cols = 150;
  app.opts = {};
  app.state.sessionId = "s1";
  app.state.sessions = [
    { id: "s1", title: "当前会话", status: "done", updated_at: "2026-12-24 12:00:00" },
  ];
  let output = "";
  const originalWrite = process.stdout.write;
  process.stdout.write = (chunk) => {
    output += String(chunk);
    return true;
  };
  try {
    app.render = TuiApp.prototype.render;
    app.render();
    assert.ok(app.historyHeaderToggle);
    assert.ok(app.historySidebarToggle);
    assert.equal(app.historyHeaderToggle.y, 1);
    assert.equal(app.historySidebarToggle.y, 2);
    const visibleScreen = core.stripAnsi(output);
    assert.match(visibleScreen, /◀ 收起历史/);
    assert.match(visibleScreen, /◀ 收起/);

    app.onKey({
      name: "mouse",
      motion: false,
      pressed: true,
      button: 0,
      x: app.historySidebarToggle.x1 + 2,
      y: 2,
    });
    assert.equal(app.state.historyVisible, false);
    assert.equal(app.computeLayout(150).historyWidth, 0);
    output = "";
    app.render();
    assert.equal(app.historySidebarToggle, null);
    const hiddenScreen = core.stripAnsi(output);
    assert.match(hiddenScreen, /▶ 显示历史/);

    const badge = app.historyHeaderToggle;
    assert.ok(badge);
    app.onKey({
      name: "mouse",
      motion: false,
      pressed: true,
      button: 0,
      x: badge.x1 + 1,
      y: badge.y,
    });
    assert.equal(app.state.historyVisible, true);
    assert.ok(app.computeLayout(150).historyWidth >= 28);
    output = "";
    app.render();
    assert.ok(app.historySidebarToggle);
    assert.match(core.stripAnsi(output), /◀ 收起历史/);
  } finally {
    process.stdout.write = originalWrite;
  }
});

test("ctrl+x h toggles the left history sidebar", () => {
  const app = makeApp();
  app.cols = 150;
  const toasts = [];
  app.toast = (message) => toasts.push(message);
  app.onKey({ name: "ctrl+x" });
  app.onKey({ name: "text", text: "h" });
  assert.equal(app.state.historyVisible, false);
  assert.equal(app.computeLayout(150).historyWidth, 0);
  app.onKey({ name: "ctrl+x" });
  app.onKey({ name: "text", text: "h" });
  assert.equal(app.state.historyVisible, true);
  assert.ok(app.computeLayout(150).historyWidth >= 28);
  assert.match(toasts[1], /显示左侧历史栏/);
});

test("session events update the left history sidebar summary", () => {
  const app = makeApp();
  app.state.sessionId = "s1";
  app.state.sessions = [{ id: "s1", title: "旧标题", status: "done", updated_at: "2020-01-01 00:00:00" }];
  app.handleEvent({ type: "session.updated", payload: { title: "新标题" } });
  assert.equal(app.state.sessions[0].title, "新标题");
  app.handleEvent({ type: "session.status", payload: { status: "running" } });
  assert.equal(app.state.sessions[0].status, "running");
  app.handleEvent({ type: "done", payload: { text: "完成" } });
  assert.equal(app.state.sessions[0].status, "done");
});

test("full screen render composes left history, middle conversation and right taskbar", () => {
  const app = makeApp();
  app.rows = 28;
  app.cols = 150;
  app.state.sessionId = "s_current";
  app.state.sessionTitle = "当前终端优化";
  app.state.sessions = [
    { id: "s_current", title: "当前终端优化", status: "running", updated_at: "2026-12-24 12:00:00" },
    { id: "s_old", title: "旧历史会话", status: "done", updated_at: "2020-01-01 10:00:00" },
  ];
  app.state.items.push({ type: "user", msgId: "u1", content: "用户问题", pending: false });
  app.state.items.push({
    type: "assistant",
    msgId: "a1",
    content: "助手回答",
    reasoning: "",
    streaming: false,
    saved: true,
  });
  app.state.plan = {
    title: "三栏布局计划",
    steps: [
      { t: "左侧历史栏", s: "done", note: "" },
      { t: "中间对话栏", s: "doing", note: "" },
      { t: "右侧任务栏", s: "pending", note: "" },
    ],
  };
  app.render = TuiApp.prototype.render;
  let output = "";
  const originalWrite = process.stdout.write;
  process.stdout.write = (chunk) => {
    output += String(chunk);
    return true;
  };
  try {
    app.render();
  } finally {
    process.stdout.write = originalWrite;
  }
  const plain = core.stripAnsi(output);
  assert.match(plain, /会话历史/);
  assert.match(plain, /旧历史会话/);
  assert.match(plain, /用户问题/);
  assert.match(plain, /助手回答/);
  assert.match(plain, /任务栏/);
  assert.match(plain, /三栏布局计划/);
});

test("mouse drag selects and copies text inside the middle input box", () => {
  const app = makeApp();
  app.rows = 26;
  app.cols = 150;
  app.input = { text: "hello world", cursor: 11 };
  app.render = TuiApp.prototype.render;
  let output = "";
  const originalWrite = process.stdout.write;
  process.stdout.write = (chunk) => {
    output += String(chunk);
    return true;
  };
  try {
    app.render();
  } finally {
    process.stdout.write = originalWrite;
  }
  assert.ok(app.promptLayout);
  const layout = app.promptLayout;
  assert.equal(layout.resizeRow, layout.row0 + 1);
  const y = layout.row0 + 2;
  const copied = [];
  const toasts = [];
  app.copyTextToClipboard = (text) => copied.push(text);
  app.toast = (message) => toasts.push(message);

  app.onKey({ name: "mouse", motion: false, pressed: true, button: 0, x: layout.contentX + 6, y });
  app.onKey({ name: "mouse", motion: true, pressed: true, button: 0, x: layout.contentX + 11, y });
  assert.ok(app.state.inputSelection);
  app.onKey({ name: "mouse", motion: false, pressed: false, button: 0, x: layout.contentX + 11, y });
  assert.deepEqual(copied, ["world"]);
  assert.match(toasts[0], /已复制 5 个字符/);
});

test("keyboard deletion removes mouse-selected input lines", () => {
  const app = makeApp();
  app.rows = 26;
  app.cols = 120;
  app.input = { text: "line one\nline two\nline three\nline four", cursor: 0 };
  app.render = TuiApp.prototype.render;
  const originalWrite = process.stdout.write;
  process.stdout.write = () => true;
  try {
    app.render();
  } finally {
    process.stdout.write = originalWrite;
  }
  const layout = app.promptLayout;
  app.copyTextToClipboard = () => {};
  app.render = () => {};
  const y0 = layout.row0 + 2;
  const y1 = layout.row0 + 3;

  app.onKey({ name: "mouse", motion: false, pressed: true, button: 0, x: layout.contentX, y: y0 });
  app.onKey({ name: "mouse", motion: true, pressed: true, button: 0, x: layout.contentX, y: y1 });
  app.onKey({ name: "mouse", motion: false, pressed: false, button: 0, x: layout.contentX, y: y1 });
  assert.ok(app.inputSelectionRange());
  app.onKey({ name: "backspace" });
  assert.equal(app.input.text, "line two\nline three\nline four");
  assert.equal(app.input.cursor, 0);
  assert.equal(app.state.inputSelection, null);

  app.state.inputSelection = { anchor: 0, focus: app.input.text.length };
  app.onKey({ name: "delete" });
  assert.equal(app.input.text, "");
  assert.equal(app.input.cursor, 0);

  app.input = { text: "hello world", cursor: 0 };
  app.state.inputSelection = { anchor: 6, focus: 11 };
  app.onKey({ name: "text", text: "there" });
  assert.equal(app.input.text, "hello there");
  assert.equal(app.input.cursor, 11);
});

test("dragging the prompt resize handle expands and shrinks visible input rows", () => {
  const app = makeApp();
  app.rows = 26;
  app.cols = 150;
  app.input = {
    text: Array.from({ length: 24 }, (_, i) => `line ${i + 1}`).join("\n"),
    cursor: 0,
  };
  app.render = TuiApp.prototype.render;
  const originalWrite = process.stdout.write;
  process.stdout.write = () => true;
  try {
    app.render();
  } finally {
    process.stdout.write = originalWrite;
  }
  assert.equal(app.promptLayout.contentRows, 3);
  const handleX = app.promptLayout.boxLeft + 2;
  const handleY = app.promptLayout.resizeRow;
  const promptTopBefore = app.promptLayout.row0;
  assert.equal(handleY, promptTopBefore + 1);

  app.onKey({ name: "mouse", motion: false, pressed: true, button: 0, x: handleX, y: handleY - 1 });
  assert.ok(!app.inputResizeDragging);
  app.onKey({ name: "mouse", motion: false, pressed: true, button: 0, x: handleX, y: handleY });
  assert.equal(app.inputResizeDragging, true);
  app.onKey({ name: "mouse", motion: true, pressed: true, button: 0, x: handleX, y: handleY - 4 });
  assert.equal(app.promptContentRows(), 7);
  app.onKey({ name: "mouse", motion: false, pressed: false, button: 0, x: handleX, y: handleY - 4 });
  assert.equal(app.inputResizeDragging, false);

  process.stdout.write = () => true;
  try {
    app.render();
  } finally {
    process.stdout.write = originalWrite;
  }
  assert.equal(app.promptLayout.contentRows, 7);
  assert.equal(app.promptLayout.row0, promptTopBefore - 4);

  app.onKey({ name: "mouse", motion: false, pressed: true, button: 0, x: handleX, y: app.promptLayout.resizeRow });
  app.onKey({ name: "mouse", motion: true, pressed: true, button: 0, x: handleX, y: 0 });
  assert.equal(app.promptContentRows(), app.promptMaxRows());
  app.onKey({ name: "mouse", motion: true, pressed: true, button: 0, x: handleX, y: app.promptLayout.resizeRow + 60 });
  assert.equal(app.promptContentRows(), 3);
  app.onKey({ name: "mouse", motion: false, pressed: false, button: 0, x: handleX, y: app.promptLayout.resizeRow + 60 });
  assert.equal(app.promptContentRows(), 3);
});

test("mouse wheel over the prompt scrolls input content until the cursor moves", () => {
  const app = makeApp();
  app.rows = 26;
  app.cols = 120;
  const text = Array.from({ length: 12 }, (_, i) => `line ${i + 1} ${"x".repeat(160)}`).join("\n");
  app.input = { text, cursor: text.length };
  app.render = TuiApp.prototype.render;
  const originalWrite = process.stdout.write;
  process.stdout.write = () => true;
  try {
    app.render();
  } finally {
    process.stdout.write = originalWrite;
  }
  const layout = app.promptLayout;
  const bottomTop = app.inputScrollTop;
  assert.ok(bottomTop > 0);
  const x = layout.contentX + 2;
  const y = layout.row0 + 2;

  app.render = () => {};
  app.onKey({ name: "wheelup", x, y });
  assert.equal(app.inputScrollTop, bottomTop - 1);
  assert.equal(app.inputScrollPinned, true);

  process.stdout.write = () => true;
  try {
    app.render = TuiApp.prototype.render;
    app.render();
  } finally {
    process.stdout.write = originalWrite;
  }
  assert.equal(app.inputScrollTop, bottomTop - 1);

  app.input.cursor = 0;
  app.buildPrompt(app.computeLayout(app.cols).mainWidth);
  assert.equal(app.inputScrollTop, 0);
});

test("Shift+Enter sequences insert newlines without sending", () => {
  const keys = [];
  const parser = new core.InputParser((key) => keys.push(key));
  parser.feed("\x1b[13;2u");
  parser.feed("\x1b[27;2;13~");
  parser.feed("\x1b[13;2~");
  parser.dispose();
  assert.equal(keys.length, 3);
  assert.ok(keys.every((key) => key.name === "enter" && (key.newline || key.shift)));
  const app = makeApp();
  app.opts = {};
  app.input = { text: "line1", cursor: 5 };
  for (const key of keys) app.onKey(key);
  assert.equal(app.input.text, "line1\n\n\n");
});

test("selected language localizes welcome, input, hints and conversation chrome", () => {
  const app = makeApp();
  app.locale = "en";
  app.rows = 30;
  app.cols = 150;
  app.state.ready = true;
  app.welcomeTipKey = "tip3";
  const welcome = app.buildWelcome(70, 22).map(core.stripAnsi).join("\n");
  assert.match(welcome, /AI coding assistant/);
  assert.match(welcome, /Markdown rendering/);
  assert.match(welcome, /Tip/);
  assert.doesNotMatch(welcome, /[\u4e00-\u9fff]/);

  const header = core.stripAnsi(app.buildHeader(150));
  assert.match(header, /New session/);
  assert.match(header, /Ready/);
  assert.match(header, /Hide history/);

  const promptText = core.stripAnsi(app.buildPrompt(70).lines.join("\n"));
  assert.match(promptText, /Send a message/);
  const hint = core.stripAnsi(app.buildHint(120));
  assert.match(hint, /Send/);
  assert.match(hint, /New line/);
  assert.doesNotMatch(hint, /[\u4e00-\u9fff]/);

  const assistant = {
    type: "assistant",
    msgId: "m1",
    content: "Answer",
    reasoning: "First thought\nSecond thought",
    streaming: false,
    saved: true,
    stats: { ms: 1200, tools: 2 },
  };
  const itemText = app.renderItem(assistant, 70).map(core.stripAnsi).join("\n");
  assert.match(itemText, /Reasoning/);
  assert.match(itemText, /Done/);
  assert.match(itemText, /tool calls/);
  assert.doesNotMatch(itemText, /[\u4e00-\u9fff]/);

  app.locale = "ja";
  const jaWelcome = app.buildWelcome(70, 22).map(core.stripAnsi).join("\n");
  assert.doesNotMatch(jaWelcome, /[\u4e00-\u9fff]/);
});

test("Traditional Chinese locale uses real Traditional translations", () => {
  const app = makeApp();
  app.locale = "zh-TW";
  app.rows = 30;
  app.cols = 150;
  app.state.ready = true;
  app.welcomeTipKey = "tip5";
  const welcome = app.buildWelcome(70, 22).map(core.stripAnsi).join("\n");
  assert.match(welcome, /終端對話/);
  assert.match(welcome, /顯示歷史/);
  assert.match(welcome, /收起歷史/);
  assert.doesNotMatch(welcome, /终端对话|显示历史|收起历史|会話|会话/);

  const sidebar = app.buildPlanSidebar(34, 25).map(core.stripAnsi).join("\n");
  assert.match(sidebar, /任務欄/);
  assert.match(sidebar, /暫無執行計畫/);
  assert.match(sidebar, /語言/);
  assert.match(sidebar, /繁體中文/);
  assert.doesNotMatch(sidebar, /任务栏|暂无执行计划|语言/);

  assert.match(core.stripAnsi(app.buildHeader(150)), /收起歷史/);
  assert.match(core.stripAnsi(app.buildHint(120)), /傳送/);
  app.openLanguagesModal();
  const modalText = app.buildModalLines(80, 20).lines.map(core.stripAnsi).join("\n");
  assert.match(modalText, /語言/);
  assert.match(modalText, /目前/);
});

test("InputParser maps Ctrl+F for history search", () => {
  const keys = [];
  const parser = new core.InputParser((key) => keys.push(key));
  parser.feed("\x06");
  parser.dispose();
  assert.deepEqual(keys, [{ name: "ctrl+f", ctrl: true }]);
});

test("make_plan result surfaces artifact path and closes stale approval modal", () => {
  const app = makeApp();
  app.state.turnStartedAt = Date.now();
  app.showApprovalModal({ approval_id: "a1", call_id: "c1", tool: "make_plan", args: { title: "T" } });
  app.handleEvent({ type: "tool.start", payload: { call_id: "c1", tool: "make_plan", args: { title: "T" } } });
  app.handleEvent({
    type: "tool.end",
    payload: {
      call_id: "c1",
      tool: "make_plan",
      ok: true,
      ms: 500,
      summary: JSON.stringify({ ok: true, title: "测试计划", path: "/tmp/demo/plan.html", artifact_kind: "plan" }),
    },
  });
  assert.equal(app.state.modal, null);
  const tool = app.state.items.find((item) => item.type === "tool");
  assert.equal(tool.artifactPath, "/tmp/demo/plan.html");
  assert.equal(tool.summary, "已生成《测试计划》");
  app.handleEvent({ type: "done", payload: { text: "已完成" } });
  const artifact = app.state.items.find((item) => item.type === "artifact");
  assert.ok(artifact);
  assert.equal(artifact.path, "/tmp/demo/plan.html");
  const rendered = app.renderItem(artifact, 80).map(core.stripAnsi).join("\n");
  assert.match(rendered, /\/tmp\/demo\/plan\.html/);
});

test("question and approval modals expose keyboard-selectable options", () => {
  const app = makeApp();
  app.showQuestionModal({
    approval_id: "q1",
    tool: "ask_user",
    args: { question: "选哪个？", options: ["A", "B"], allow_free_text: true },
  });
  const modal = app.state.modal;
  assert.equal(modal.type, "question");
  assert.equal(modal.focus, "options");
  assert.deepEqual(modal.options.map((item) => item.id), ["option", "option", "custom", "skip"]);
  assert.equal(modal.filtered.length, 4);
  const built = app.buildModalLines(80, 20);
  assert.ok(built.lines.some((line) => core.stripAnsi(line).includes("选哪个")));
  app.showApprovalModal({ approval_id: "a1", tool: "write_file", args: { path: "a.txt" }, preview: "写入 a.txt" });
  assert.equal(app.state.modal.type, "approval");
});
