# 部署命令 / Deploy commands

本目录集中存放豪源的部署与生命周期命令。所有脚本都通过统一引擎
`api/haoyuan_engine.py` 执行，不重复实现 venv/pip/npm/端口/健康检查逻辑。

## Windows

| 命令 | 作用 |
| --- | --- |
| `deploy\start.bat` | 启动服务（多实例模式，自动打开浏览器） |
| `deploy\stop.bat` | 停止当前实例 |
| `deploy\restart.bat` | 重启当前实例（后台重启后立即返回） |
| `deploy\update.bat` | 拉取最新代码、重装依赖、重建前端并重启（上线） |

## Linux / macOS

| 命令 | 作用 |
| --- | --- |
| `bash deploy/start.sh` | 启动服务（多实例模式，自动打开浏览器） |
| `bash deploy/stop.sh` | 停止当前实例 |
| `bash deploy/restart.sh` | 重启当前实例（后台重启后立即返回） |
| `bash deploy/update.sh` | 拉取最新代码、重装依赖、重建前端并重启（上线） |

脚本会先校验 Python 3.10+（可用 `HAOYUAN_PYTHON` 指定解释器），再交给统一引擎处理。

macOS 上通过 npm 全局安装（`npm install -g haoyuan`）时需注意：Node.js 必须 18+，且不要使用 `sudo`；
全局目录不可写时请改用 nvm/fnm，或执行 `npm config set prefix "$HOME/.npm-global"` 并把 `$HOME/.npm-global/bin` 加入 `PATH`。

## 等价引擎命令

```
python api/haoyuan_engine.py serve --multi --open     # start
python api/haoyuan_engine.py stop                     # stop
python api/haoyuan_engine.py serve --restart --detach # restart
python api/haoyuan_engine.py deploy                    # update / deploy
```

服务实际地址与端口见 `??????? runtime.json?Windows ?? %APPDATA%\HaoYuan\data\runtime.json?`（默认 `http://127.0.0.1:8030`）。
启动/停止/重启/更新脚本只保留在本目录，仓库根目录不再放置同名脚本。

## 关闭超时

服务以 systemd 托管时，长连接（SSE）会拖住 uvicorn 的优雅关闭。`api/main.py`
默认把 `timeout_graceful_shutdown` 设为 10 秒，可用环境变量
`HAOYUAN_SHUTDOWN_GRACE`（秒，`0` 表示立即退出，负数或非法值回落到 10 秒）
调整，避免 `systemctl restart` 被 systemd 默认的 90 秒 `SIGKILL` 超时卡住。

## 搜索引擎入口

`/robots.txt` 与 `/sitemap.xml` 由后端运行时生成（站点地址取自请求的 Host）。
部署在 nginx Basic Auth 后面时，这两个精确路径需要在站点配置里 `auth_basic off`，
否则爬虫只会拿到 401 而放弃收录；站点其余路径（`/`、`/assets/` 等）的
Basic Auth 保持不变。

## 交付门禁与发布闭环

上线前固定执行：

```
cd api && python -m pytest -q
cd web && npm run build
python api/haoyuan_engine.py doctor
python api/haoyuan_engine.py serve --port 0 --detach --no-web --data-dir <tmp>   # 然后 status → stop
node web/scripts/ui-gate.mjs http://127.0.0.1:8030
python api/haoyuan_engine.py deploy --no-pull --detach --no-open
```

部署后验证 `http://127.0.0.1:8030/`、`/api/health`、`/api/models` 返回 200，
核对 `??????? runtime.json?Windows ?? %APPDATA%\HaoYuan\data\runtime.json?` 中 `api_port`/`server_pid`/`version` 与实际监听一致。
回滚：停止服务后 `git checkout <上一版本>`，恢复 `api/data` 备份，再重新构建前端并启动。

## 通用交付 Kit（默认启用）

- `web-delivery`：`static-server.mjs`（gzip/br、CSP、immutable 缓存、SPA 回退、robots/sitemap）、平衡标题 Hero、Gallery/Lightbox、`self-test.mjs`。
- `community-kit`：FastAPI + SQLite + Vue 社区模板（认证/RBAC/发帖/回复/点赞/收藏/通知/采纳/审核/搜索/个人主页/榜单）。
- `realtime-voice`：KWS/ASR 模型管理器（`你好豪源`）、`client_msg_id` 去重、纯白主题、≥25 项自测模板。

每个 Kit 均可通过对应工具 `web_delivery_kit` / `community_kit` / `realtime_voice_kit` 查看与安装到工作区。
