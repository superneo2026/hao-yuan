#!/usr/bin/env node
"use strict";

const { nodeVersionSupported, nodeVersionGuidance, isRootOnUnix } = require("./node-check");

if (!nodeVersionSupported()) {
  process.stderr.write(`${nodeVersionGuidance()}\n`);
  process.exit(1);
}

if (isRootOnUnix() && String(process.env.HAOYUAN_ALLOW_ROOT || "").trim() !== "1") {
  process.stderr.write(
    [
      "[HaoYuan] 检测到以 root/sudo 身份执行 npm 安装。",
      "[HaoYuan] 请勿使用 sudo：请改用普通用户 + nvm/fnm，",
      "[HaoYuan] 或先执行 npm config set prefix \"$HOME/.npm-global\" 并把 \"$HOME/.npm-global/bin\" 加入 PATH，再运行 npm install -g haoyuan。",
      "[HaoYuan] 如确需在容器中以 root 安装，可设置 HAOYUAN_ALLOW_ROOT=1。",
    ].join("\n") + "\n"
  );
  process.exit(1);
}
