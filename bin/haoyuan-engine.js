#!/usr/bin/env node
"use strict";

const nodeCheck = require("./node-check");
if (!nodeCheck.nodeVersionSupported()) {
  process.stderr.write(`${nodeCheck.nodeVersionGuidance()}\n`);
  process.exit(1);
}

const { spawn, spawnSync } = require("child_process");
const fs = require("fs");
const path = require("path");

const ROOT = path.resolve(__dirname, "..");
const ENGINE = path.join(ROOT, "api", "haoyuan_engine.py");
const IS_WIN = process.platform === "win32";

function works(cmd, prefix = []) {
  const result = spawnSync(cmd, [...prefix, "--version"], {
    stdio: "ignore",
    timeout: 15000,
    windowsHide: true,
  });
  return !result.error && result.status === 0;
}

function findPython() {
  const explicit = (process.env.HAOYUAN_PYTHON || "").trim();
  if (explicit && works(explicit)) return { cmd: explicit, prefix: [] };

  const candidates = IS_WIN ? ["python", "python3"] : ["python3", "python"];
  for (const cmd of candidates) {
    if (works(cmd)) return { cmd, prefix: [] };
  }
  if (IS_WIN && works("py", ["-3"])) return { cmd: "py", prefix: ["-3"] };
  if (IS_WIN && works("py")) return { cmd: "py", prefix: [] };
  return null;
}

if (!fs.existsSync(ENGINE)) {
  console.error(`[HaoYuan] 找不到统一引擎: ${ENGINE}`);
  process.exit(1);
}

const python = findPython();
if (!python) {
  console.error("[HaoYuan] 未找到 Python 3.10+。请安装 Python，或设置 HAOYUAN_PYTHON。");
  process.exit(1);
}

const child = spawn(python.cmd, [...python.prefix, ENGINE, ...process.argv.slice(2)], {
  cwd: ROOT,
  stdio: "inherit",
  env: process.env,
  windowsHide: false,
});

function forward(signal) {
  try {
    child.kill(signal);
  } catch {
    /* ignore */
  }
}

for (const signal of ["SIGINT", "SIGTERM", "SIGBREAK"]) {
  try {
    process.on(signal, () => forward(signal));
  } catch {
    /* signal may not exist on this platform */
  }
}

child.on("error", (err) => {
  console.error(`[HaoYuan] 启动统一引擎失败: ${err.message}`);
  process.exit(1);
});

child.on("exit", (code, signal) => {
  if (signal) {
    try {
      process.kill(process.pid, signal);
    } catch {
      process.exit(1);
    }
    return;
  }
  process.exit(code == null ? 0 : code);
});
