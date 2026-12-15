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
  };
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
  assert.ok(line.startsWith("\x1b[48;5;236m"));
  assert.ok(line.includes("\x1b[0m\x1b[48;5;236m"));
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

test("InputParser ignores mouse and focus events so the prompt stays stable", () => {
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
  assert.deepEqual(keys, [{ name: "text", text: "hello" }]);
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
  assert.deepEqual(keys.map((key) => key.name), ["wheelup", "wheeldown", "wheelup", "wheeldown"]);
});

test("prompt box height stays fixed while text wraps and scrolls internally", () => {
  const app = makeApp();
  app.rows = 30;
  app.cols = 100;
  const shortPrompt = app.buildPrompt(100);
  app.input = { text: "这是一段很长的输入内容，".repeat(30), cursor: 0 };
  const longPrompt = app.buildPrompt(100);
  assert.equal(shortPrompt.lines.length, 5);
  assert.equal(longPrompt.lines.length, shortPrompt.lines.length);
  assert.equal(shortPrompt.cursorRow, 0);
  assert.equal(longPrompt.cursorRow, 0);
  assert.equal(shortPrompt.width, longPrompt.width);
  assert.equal(shortPrompt.left, longPrompt.left);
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

  app.state.planVisible = false;
  assert.equal(app.sidebarWidthFor(120), 0);
  app.state.planVisible = true;

  app.handleEvent({ type: "plan.updated", payload: { title: "", steps: [] } });
  assert.equal(app.state.plan, null);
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
