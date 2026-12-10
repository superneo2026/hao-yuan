# HaoYuan 迭代评测 · 防作弊隔离 Harness

本目录是本轮"豪源 vs OpenCode"HTML 站点持续对标优化的评测基础设施。

## 它解决什么

在同一台服务器上做多方/多轮评测时，最大的作弊风险是**模型自己去读同级的、历史的或对方的产物并复制**（此前的评测中就实际发生过 "agent copied a peer evaluation site"）。本 Harness 用**真正的隔离**而不是口头约束来消除这个风险。

## 隔离机制（每次运行）

用 `unshare -m -p -f --mount-proc` 为每个"开发方"建立独立的 mount + PID 命名空间，然后：

1. **把整个 `/var/www/htmls`（含 testing/plan/eval/所有历史与对方站点）用 tmpfs 覆盖隐藏**，只把当前 workspace 以 bind mount 暴露到它应有的公开路径；
2. 隐藏 `/opt`、`/var/lib/haoyuan-eval`（报告/截图）、`/root/.local/share/opencode`（历史会话库）、`/root/.config/opencode`、`/root/ai-assistant`、`/root/neo-tts-src`、`/root/haoyuan-*`、引擎的旧 `api/data*` 等；
3. 参考后端 `/root/asr-tts/turn-sense` 是唯一放行的只读目录；
4. 用一个**全新的 PID 命名空间**阻断 `ls /proc/1/root/var/www/htmls/...` 这类命名空间逃逸；
5. 挂载完成后 `capsh --drop=cap_sys_admin` 降权，进程**无法再 umount 掉隐藏层**；
6. 每个 run 的 HOME/cache/tmp/引擎数据都放在 `/srv/haoyuan-eval/<run>` 的磁盘目录，运行前清空其它 run 目录（避免串读），避免 `/run`（仅 763MB）被缓存撑满导致 SQLite I/O error。

`selftest` 会实际验证：同级目录不可见、金丝雀不可读、`/proc/1/root` 逃逸被阻断。

## 防作弊检测（不止隔离）

- **金丝雀诱饵**：在隐藏区域埋随机 token，跑后扫描 workspace 与日志，命中即判失败（本轮全部为 0）。
- **产物指纹**：对每个产物的源码文件做 SHA-256，跨 run/跨开发方比对，识别"完全相同的文件"（本轮同名文件重叠 ≈ 0%，证明是独立生成）。
- **命令/日志审计**：保留引擎日志与 OpenCode 输出，便于回溯。

## 使用方法

```bash
cd /root/hao-yuan/eval
python3 harness.py selftest                       # 先证明隔离有效
python3 harness.py run --side haoyuan  --task main --run-id R1-hy-main --timeout 1400
python3 harness.py run --side opencode --task main --run-id R1-oc-main --timeout 1400
python3 harness.py run --side haoyuan  --task doc  --run-id R1-hy-doc  --timeout 1400
python3 harness.py compare --a R0-hy-main --b R1-hy-main
```

- `--task main` = hao-yuan.net 官方主站；`--task doc` = doc.hao-yuan.net 文档站。
- 产物目录：`/var/www/htmls/testing/haoyuan-site|haoyuan-doc/<side>/<timestamp>/`。
- 报告与截图：`/var/lib/haoyuan-eval/runs/<run-id>/`，并同步发布到 `/var/www/htmls/testing/eval/`。

## 评分口径（0–100）

按 nginx 真实子路径方式部署后验证：首页 200、构建产物里的 CSS/JS 资源全部 200（子路径 `base` 正确性）、1440/430 截图、金丝雀、以及设计系统/响应式/交互/无障碍/SEO/内容完整度/工程结构等确定性指标。维度权重见 `harness.py:score_metrics`。

## 已知边界（务必知情）

- 本方案防的是**模型级作弊（主动探查并复制同级/历史/对方产物）**，不是内核级对抗。进程在命名空间内仍以 root 运行、无 CAP_SYS_ADMIN；对具备内核漏洞利用能力的对手不提供强保证。
- 生产级更严格档位可再加：独立非 root 用户、cgroup 限额、seccomp、或容器（服务器已有 `unshare`/`docker`，但当前无镜像）。
- 隔离依赖 root 创建命名空间；若以后改为非 root 运行，需要相应调整挂载与降权方式。
