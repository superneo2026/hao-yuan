#!/usr/bin/env node
// Reusable multi-viewport self-test for static/Vue sites.
// Uses Playwright when available; otherwise falls back to HTTP/security checks.
import fs from "node:fs";
import path from "node:path";

const base = (process.argv[2] || process.env.BASE_URL || "http://127.0.0.1:8137").replace(/\/$/, "");
const report = { base, started_at: new Date().toISOString(), checks: [], ok: true };

function check(name, ok, detail = "") {
  report.checks.push({ name, ok: !!ok, detail });
  if (!ok) report.ok = false;
}

async function httpChecks() {
  let html = "";
  for (const route of ["/", "/robots.txt", "/sitemap.xml", "/__missing_asset__.js"]) {
    const response = await fetch(base + route, { redirect: "manual" });
    const expected = route.endsWith("__missing_asset__.js") ? 404 : 200;
    check(`http ${route} -> ${expected}`, response.status === expected, String(response.status));
    if (route === "/") {
      html = await response.text();
      const headers = response.headers;
      check("security CSP", !!headers.get("content-security-policy"));
      check("nosniff header", headers.get("x-content-type-options") === "nosniff");
      check("frame options", !!headers.get("x-frame-options"));
      check("referrer policy", !!headers.get("referrer-policy"));
    }
  }
  check("html has title", /<title>[^<]+<\/title>/i.test(html));
  check("html has h1", /<h1[\s>]/i.test(html));
}

async function browserChecks() {
  let chromium;
  try {
    ({ chromium } = await import("playwright"));
  } catch {
    check("playwright optional", true, "playwright not installed; HTTP checks only");
    return;
  }
  const browser = await chromium.launch({ headless: true });
  for (const viewport of [
    { width: 1440, height: 900 },
    { width: 1024, height: 768 },
    { width: 430, height: 900 },
  ]) {
    const page = await browser.newPage({ viewport });
    const errors = [];
    const failed = [];
    page.on("console", (msg) => msg.type() === "error" && errors.push(msg.text()));
    page.on("pageerror", (error) => errors.push(String(error)));
    page.on("requestfailed", (request) => failed.push(request.url()));
    await page.goto(base + "/", { waitUntil: "networkidle" });
    const result = await page.evaluate(() => {
      const overflow = document.documentElement.scrollWidth - window.innerWidth;
      const badLinks = Array.from(document.querySelectorAll("a[href]"))
        .map((a) => a.getAttribute("href") || "")
        .filter((href) => /^https?:/i.test(href) && (href.includes("…") || /[\u4e00-\u9fff]/.test(href)));
      const headings = document.querySelectorAll("h1").length;
      return { overflow, badLinks, headings };
    });
    check(`${viewport.width} overflowX=0`, result.overflow <= 0, String(result.overflow));
    check(`${viewport.width} no console errors`, errors.length === 0, errors.join("; "));
    check(`${viewport.width} no failed requests`, failed.length === 0, failed.join("; "));
    check(`${viewport.width} links valid`, result.badLinks.length === 0, result.badLinks.join(","));
    check(`${viewport.width} single h1`, result.headings === 1, String(result.headings));
    await page.close();
  }
  await browser.close();
}

try {
  await httpChecks();
  await browserChecks();
} catch (error) {
  check("self-test completed", false, String(error));
}
report.finished_at = new Date().toISOString();
const out = path.resolve(process.cwd(), process.env.REPORT_PATH || "self-test-report.json");
fs.writeFileSync(out, JSON.stringify(report, null, 2));
console.log(`self-test ${report.ok ? "PASS" : "FAIL"} -> ${out}`);
process.exit(report.ok ? 0 : 1);
