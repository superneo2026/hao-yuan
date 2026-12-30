#!/usr/bin/env node
"use strict";

const MIN_NODE_MAJOR = 18;

function parseNodeMajor(version) {
  const match = /^v?(\d+)\./.exec(String(version || "").trim());
  return match ? Number.parseInt(match[1], 10) : 0;
}

function nodeVersionSupported(version = process.versions.node) {
  return parseNodeMajor(version) >= MIN_NODE_MAJOR;
}

function nodeVersionGuidance(version = process.versions.node) {
  const current = String(version || "unknown").trim();
  return [
    `[HaoYuan] Node.js 版本过低：当前 v${current.replace(/^v/, "")}，需要 Node.js ${MIN_NODE_MAJOR} 或更高版本。`,
    "[HaoYuan] npm 的 EBADENGINE 只是警告，真正的运行/构建仍会失败，请先升级 Node.js：",
    "[HaoYuan]   macOS / Linux（nvm）: nvm install 18 && nvm use 18",
    "[HaoYuan]   macOS（Homebrew）: brew install node && node -v",
    "[HaoYuan]   Windows: 使用 nvm-windows 或到 https://nodejs.org 下载 LTS 安装包",
    "[HaoYuan] 升级完成后重新执行：npm install -g haoyuan（不要使用 sudo）。",
  ].join("\n");
}

function isRootOnUnix(platform = process.platform, getuid = process.getuid) {
  if (platform === "win32" || typeof getuid !== "function") return false;
  try {
    return getuid() === 0;
  } catch {
    return false;
  }
}

module.exports = {
  MIN_NODE_MAJOR,
  parseNodeMajor,
  nodeVersionSupported,
  nodeVersionGuidance,
  isRootOnUnix,
};
