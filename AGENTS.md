# AGENTS.md

## Project commands

- Unified engine: `python api/haoyuan_engine.py serve|status|stop|setup|doctor|deploy|version`
- Deploy latest: `deploy\update.bat` (Windows) / `bash deploy/update.sh` (Linux) — pulls, reinstalls deps, rebuilds web, restarts
- Engine smoke: `python api/haoyuan_engine.py serve --port 8199 --detach --no-web --data-dir <tmp>` then `status --data-dir <tmp>` and `stop --data-dir <tmp>`
- Cross-platform engine shim: `node bin/haoyuan-engine.js <command>`
- Backend tests: `cd api && python -m pytest -q` (includes `tests/test_engine.py`; dev deps: `pip install -r api/requirements-dev.txt`)
- Terminal CLI/TUI tests: `cd . && npm test` (version + TUI renderer/input/event reducer)
- Backend run: `cd api && python main.py` (base port 8030, env `HAOYUAN_PORT`; auto +1 when busy, actual port written to `<data_dir>/runtime.json`; default data dir is the unified user dir `%APPDATA%\HaoYuan\data` / `~/Library/Application Support/HaoYuan/data` / `$XDG_DATA_HOME/haoyuan`)
- Frontend dev: `cd web && npm run dev` (base port 8130, env `HAOYUAN_WEB_PORT`; auto +1 when busy, proxies `/api`, `/docs` and `/ws` to `HAOYUAN_API_PORT` or `runtime.json` `api_port`)
- Frontend build: `cd web && npm run build` (i18n key check: `cd web && npm run check:i18n`)
- Production: build the frontend, then run the API; the API serves `web/dist` at `/`.
- Extension center (separate repo `../haoyuan-extension`, service `haoyuan-extension` on port 8182): `cd ../haoyuan-extension && python main.py` (env `PLUGIN_CENTER_PORT`). The API connects to it via `HAOYUAN_PLUGIN_CENTER_URL` (default `https://extension.hao-yuan.net`).

## Architecture invariants

- Desktop and editor-extension client shells are maintained in a separate internal repository. They consume this repo's `api/`, `web/dist` and `package.json` at build time; never copy engine source into the clients repo. Build the engine here first, then build the clients through the internal release process (or point `HAOYUAN_ENGINE_DIR` at this engine).
- Client ownership: this repo owns exactly two clients — web (`web/`) and terminal (`bin/`). Desktop and editor-extension clients are maintained externally; never add their code here.
- Unified heartbeat: `api/core/telemetry.py` is the single heartbeat implementation for web, terminal, desktop and VS Code. It reports to `HAOYUAN_PLUGIN_CENTER_URL` (default `https://extension.hao-yuan.net`) and tags the source with `client=web|terminal|desktop|vscode`. Launchers set `HAOYUAN_CLIENT` (`bin/haoyuan.js` sets terminal/web; packaged shells set desktop/vscode). Do not add separate per-client heartbeat code. Set `HAOYUAN_TELEMETRY=0` to disable.
- `core/` is the kernel. It must not import from `plugins/`.
- `api/haoyuan_engine.py` is the only runtime/launcher implementation. npm CLI, `deploy/*` launch scripts, `dev.bat`, desktop and VS Code are thin shells; they must delegate venv/pip/npm/port/health/lifecycle to it instead of re-implementing. The stable shell contract is the `HAOYUAN_READY {json}` line plus `runtime.json`.
- All shells (npm, source, desktop, VS Code) default to the same unified user data directory; only an explicit `--data-dir`, `HAOYUAN_DATA_DIR`, or `DATA_DIR` in the global config changes it. Packaged shells set `HAOYUAN_INSTALL_MODE=desktop|vscode` only for client tagging; bundled plugins/skills stay read-only.
- `HAOYUAN_PORT_STRICT=1` means the API must bind exactly `HAOYUAN_PORT` (the engine has already allocated it). Do not silently fall back to another port in that mode.
- Business capabilities belong in `plugins/<name>/` and register through `register(ctx)`.
- Plugins may add routers, tools, agents, skills and middlewares through `PluginContext` (`add_router`, `add_middleware`, `on`). Toggle hooks receive `(name, enabled)`.
- Tool handlers receive `(ctx: ToolContext, args: dict)` and must respect `ctx.workspace`.
- Every state-changing tool that touches the filesystem or executes commands must be `confirm=True` and high risk.
- Events are append-only in SQLite and broadcast over WebSocket. Do not log secrets into event payloads.
- The API envelope is `{ code, data, message }`; `code` is 200 on success.
- Frontend state lives in `web/src/stores/app.js`; API calls go through `web/src/api/client.js`.

## Verification discipline

- After client-related changes: validate through the internal client build/release process. This repo only needs the engine/frontend gates below.
- After backend changes: run `python -m pytest -q` in `api/`.
- After frontend changes: run `npm run build` in `web/`.
- After engine/launcher changes: run `python api/haoyuan_engine.py doctor` and a temp-data smoke test (`serve --detach --no-web --port 0 --data-dir <tmp>` → `status` → `stop`).
- For UI changes, take Playwright screenshots at 1440x900 and 430x900 with the local Chrome executable, and verify there are no console errors or 404 resources.
- Platform quality gate: `node web/scripts/ui-gate.mjs` (HTTP + Playwright dual-viewport console/error/overflow/link-integrity checks) and `python -m pytest tests/test_quality_gates.py tests/test_kits.py tests/test_load_smoke.py -q` in `api/`.
- Delivery kits (plugins, enabled by default): `web-delivery`, `community-kit`, `realtime-voice`; reusable skills live in `api/skills/` (`platform-quality-gate.md`, `link-integrity.md`, `sandbox-secrets.md`).
- Never claim live-model verification without a configured API key; use mock-mode tests and state that limitation explicitly.
