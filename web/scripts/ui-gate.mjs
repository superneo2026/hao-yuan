#!/usr/bin/env node
// One-command platform UI/HTTP quality gate.
// Usage: node web/scripts/ui-gate.mjs [base_url]
// Produces a JSON report; exits non-zero when any P0 gate fails.
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "../..");

function runtimeBase() {
  try {
    const runtime = JSON.parse(fs.readFileSync(path.join(root, "api", "data", "runtime.json"), "utf8"));
    if (runtime.api_port) return `http://127.0.0.1:${runtime.api_port}`;
    if (runtime.url) return runtime.url;
  } catch {
    /* fall through */
  }
  return "http://127.0.0.1:8030";
}

const base = (process.argv[2] || process.env.BASE_URL || runtimeBase()).replace(/\/$/, "");
const reportPath = process.env.UI_GATE_REPORT || path.join(os.tmpdir(), "haoyuan-ui-gate.json");
const report = { base, started_at: new Date().toISOString(), checks: [], ok: true };

function check(name, ok, detail = "") {
  report.checks.push({ name, ok: !!ok, detail: String(detail) });
  if (!ok) report.ok = false;
}

async function httpChecks() {
  for (const [route, expected] of [
    ["/", 200],
    ["/api/health", 200],
    ["/api/models", 200],
    ["/api/__missing_gate_route__", 404],
  ]) {
    try {
      const response = await fetch(base + route, { redirect: "manual" });
      const allowed = Array.isArray(expected) ? expected : [expected];
      check(`http ${route}`, allowed.includes(response.status), response.status);
      if (route === "/") {
        check("index content-type html", (response.headers.get("content-type") || "").includes("text/html"));
        check("index has app root", (await response.text()).includes('id="app"'));
      }
    } catch (error) {
      check(`http ${route}`, false, String(error));
    }
  }
}

function browserChecks() {
  const python = process.env.PYTHON || "python";
  const script = path.join(here, "ui_gate.py");
  const result = spawnSync(python, [script, base, reportPath], { encoding: "utf8", timeout: 180000 });
  report.browser_stdout = (result.stdout || "").trim().slice(-4000);
  report.browser_stderr = (result.stderr || "").trim().slice(-4000);
  if (result.error) {
    check("browser gate executed", false, String(result.error));
    return;
  }
  if (!fs.existsSync(reportPath)) {
    check("browser gate report", false, `missing ${reportPath}: ${report.browser_stderr}`);
    return;
  }
  const browser = JSON.parse(fs.readFileSync(reportPath, "utf8"));
  report.browser = browser;
  for (const item of browser.checks || []) check(`browser: ${item.name}`, item.ok, item.detail);
}

try {
  await httpChecks();
  browserChecks();
} catch (error) {
  check("gate completed", false, String(error));
}

report.finished_at = new Date().toISOString();
fs.writeFileSync(reportPath, JSON.stringify(report, null, 2));
console.log(`ui-gate ${report.ok ? "PASS" : "FAIL"} (${report.checks.filter((c) => c.ok).length}/${report.checks.length}) -> ${reportPath}`);
for (const item of report.checks.filter((c) => !c.ok)) console.log(`  FAIL ${item.name}: ${item.detail}`);
process.exit(report.ok ? 0 : 1);
