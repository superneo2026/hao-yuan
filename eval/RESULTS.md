# 豪源 × OpenCode · HTML 站点迭代评测结果（R0 → R1）

> 日期：2026-12-10 ｜ 模型：deepseek-flash（双方相同）｜ 任务：豪源官方主站 + 豪源文档站（Vue3）｜ 基础设施：`/root/hao-yuan/eval/`（隔离 Harness）

## 一、结论

1. **防作弊隔离已真正落地并自测通过**：每个开发方都在独立 mount + PID 命名空间中运行，同级/历史/对方站点、plan、eval、OpenCode 历史库全部不可见，`/proc/1/root` 逃逸被阻断，挂载后降权无法 umount。本轮 5 个 run **金丝雀命中全部为 0**，跨开发方源码文件内容重叠 **≈ 0%**（无复制）。
2. **豪源官方主站：92.0 → 100.0（+8.0）**。关键修复是**子路径部署**：优化前构建产物引用 `/assets/...`，在真实子路径下 3 个资源 404（站点实际不可用）；优化后 0 个 404。
3. **豪源文档站（优化版）：97.0**。
4. **同 jail / 同模型 / 同提示词下，豪源优化版两项任务均超过 OpenCode**：主站 **100 vs 91.5**；文档 **97 vs 90.0**（OpenCode 文档站也踩了子路径 404，且缺 OG/SEO）。
5. 找到了豪源的真实不足并完成优化：**新增 Vue3 + FastAPI 全栈站点技能**，并在编程 Agent 指令中**硬约束子路径 `base`**。

## 二、方法与公平性

- 双方使用**同一模型 `deepseek-flash`、同一提示词**（仅执行方与路径不同），各自在**全新空目录**从零开发。
- 每次运行：隔离命名空间 → 启动 Agent → 实际 `npm install` / `npm run build` → 产出 `dist/` → 退出后由 Harness 按 **nginx 子路径方式**部署、截图（1440×900 / 430×900）、抓取确定性指标并打分。
- 评分维度：交付与构建 20、子路径部署 15、设计系统 15、响应式 10、交互 10、无障碍 10、SEO 5、内容完整度 10、工程质量 5。
- 防作弊：隐藏式隔离 + 金丝雀 + 产物指纹（详见 `eval/README.md`）。

### 隔离自测（`python3 harness.py selftest`）

```
SIBLINGS:   /var/www/htmls/testing -> No such file or directory
CANARY_READ: 金丝雀文件 -> No such file or directory
PROC_ESCAPE: /proc/1/root/var/www/htmls/testing -> No such file or directory
[selftest] PASS
```

## 三、结果

### 3.1 总分

| 运行 | 站点 | 执行方 | 总分 | 子路径缺失资源 | 金丝雀命中 |
| --- | --- | --- | --- | --- | --- |
| R0-hy-main | 官方主站 | 豪源（优化前） | 92.0 | **3** | 0 |
| R1-hy-main | 官方主站 | 豪源（优化后） | **100.0** | 0 | 0 |
| R1-oc-main | 官方主站 | OpenCode | 91.5 | 0 | 0 |
| R1-hy-doc | 文档站 | 豪源（优化后） | 97.0 | 0 | 0 |
| R1-oc-doc | 文档站 | OpenCode | 90.0 | **3** | 0 |

### 3.2 主站维度对比

| 维度 | 豪源 R0 | 豪源 R1 | OpenCode |
| --- | --- | --- | --- |
| 交付与构建 (20) | 20 | 20 | 20 |
| 子路径部署 (15) | **7** | **15** | 15 |
| 设计系统 (15) | 15 | 15 | 15 |
| 响应式 (10) | 10 | 10 | 10 |
| 交互 (10) | 10 | 10 | 6 |
| 无障碍 (10) | 10 | 10 | 10 |
| SEO (5) | 5 | 5 | 3 |
| 内容 (10) | 10 | 10 | 7.5 |
| 工程 (5) | 5 | 5 | 5 |
| **合计** | **92.0** | **100.0** | **91.5** |

### 3.3 文档站维度对比

| 维度 | 豪源 R1 | OpenCode |
| --- | --- | --- |
| 交付与构建 (20) | 20 | 20 |
| 子路径部署 (15) | **15** | **7** |
| 设计系统 (15) | 12 | 15 |
| 响应式/交互/无障碍 | 30 | 30 |
| SEO (5) | 5 | 3 |
| 内容 (10) | 10 | 10 |
| 工程 (5) | 5 | 5 |
| **合计** | **97.0** | **90.0** |

### 3.4 截图

- 豪源主站（优化后）：`/testing/eval/R1-hy-main-shot-desktop.png`、`R1-hy-main-shot-mobile.png`
- 豪源主站（优化前）：`/testing/eval/R0-hy-main-shot-desktop.png`
- 豪源文档站：`/testing/eval/R1-hy-doc-shot-desktop.png`
- OpenCode 主站/文档：`/testing/eval/R1-oc-main-shot-desktop.png`、`R1-oc-doc-shot-desktop.png`

### 3.5 相似度审计（源码文件 SHA-256 完全一致的比例）

| 对比 | 相同文件 | 并集 | 重叠 |
| --- | --- | --- | --- |
| 豪源 R0 vs R1（主站） | 2 | 1763 | 0.1% |
| 豪源 R1 vs OpenCode（主站） | 0 | 30 | 0.0% |
| 豪源 R1 vs OpenCode（文档） | 0 | 83 | 0.0% |

> 结论：产物相互独立，无复制/参考他方产物的迹象；金丝雀无命中，与隔离自测一致。

## 四、关键发现

1. **最大的真实缺陷是"构建产物在真实子路径下不可用"**：默认 Vite `base:'/'` 会让 `/assets/*` 在 `/testing/.../{ts}/` 下全部 404。豪源优化前和 OpenCode 文档站都中了这个问题。这类缺陷靠"本地 localhost 能打开"是发现不了的，必须在真实子路径下逐资源验证。
2. **OpenCode 设计表现强**（文档站 CSS 变量 41、aria 59），但**路由/SEO/内容完整度弱**（主站无 vue-router、缺 OG）。豪源优化版在子路径部署、SEO、内容完整度上更稳。
3. **隔离有效**：在没有隔离的旧环境里曾发生"agent 复制同级评测站点"；本轮在隔离 + 金丝雀 + 指纹三重机制下未见任何复制。

## 五、确定的豪源优化版（已落地代码）

1. `api/plugins/coding/skills/web-app-vue.md` —— 新增《Vue3 + FastAPI 全栈站点交付》技能：项目结构、设计 token、动效、响应式、a11y、SEO、FastAPI、**子路径部署契约**、**强制构建+子路径验证**。
2. `api/plugins/coding/plugin.py` —— 编程 Agent 指令新增硬约束：子路径部署时必须把 bundler `base` 设为相对路径或精确子路径，并在真实子路径验证 index 与一个 hashed 资源。
3. `eval/harness.py` + `eval/README.md` —— 可复现的隔离评测、评分、截图、指纹与对比工具，支持继续跑 R2–R5。

## 六、局限与下一轮（R2–R5）

- 当前主站已接近评分上限（100），需**提高任务难度**才能继续拉开差距：多页面路由、真实全文搜索质量、性能预算（Lighthouse）、axe 无障碍、真实 FastAPI 前后端联调与接口测试、i18n。
- 文档站 design 12/15 是度量口径问题（文档布局很少用 `<section>`），R2 会细化文档站的设计指标（导航层级、TOC 同步、搜索命中率）。
- 安全档位：生产可用非 root 用户 + cgroup/seccomp 或容器，进一步抵抗内核级对抗（见 `README.md` 已知边界）。

## 七、访问与复现

站点（与 `/testing` 一样需要 Basic Auth）：

- 豪源主站（优化后）：`http://129.226.222.76:8080/testing/haoyuan-site/haoyuan/20261210-223036/`
- 豪源文档站（优化后）：`http://129.226.222.76:8080/testing/haoyuan-doc/haoyuan/20261210-224720/`
- OpenCode 主站：`http://129.226.222.76:8080/testing/haoyuan-site/opencode/20261210-224252/`
- OpenCode 文档站：`http://129.226.222.76:8080/testing/haoyuan-doc/opencode/20261210-225247/`（其自身子路径问题，资源可能 404）

复现：

```bash
cd /root/hao-yuan/eval
python3 harness.py selftest
python3 harness.py run --side haoyuan --task main --run-id R1-hy-main --timeout 1400
python3 harness.py compare --a R0-hy-main --b R1-hy-main
```
