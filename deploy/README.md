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

## 等价引擎命令

```
python api/haoyuan_engine.py serve --multi --open     # start
python api/haoyuan_engine.py stop                     # stop
python api/haoyuan_engine.py serve --restart --detach # restart
python api/haoyuan_engine.py deploy                    # update / deploy
```

服务实际地址与端口见 `api/data/runtime.json`（默认 `http://127.0.0.1:8030`）。
仓库根目录同样保留了 `start/stop/restart/update` 脚本，行为一致。
