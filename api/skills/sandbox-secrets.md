---
name: sandbox-secrets
title: Sandbox and Secrets Guardrail
description: Workspace write isolation and credential redaction at every persistence/export boundary.
kinds: *
triggers: 沙盒,隔离,写入,唯一根,密钥,安全,脱敏,secrets,API key,敏感
version: 1.0.0
---

## Sandbox
- Only write inside the session workspace (`SafeWorkspace.resolve`); absolute paths outside the root raise `WorkspaceError` and are recorded in `SafeWorkspace.audit`.
- Shell commands with write operations targeting paths outside the workspace are rejected by `tools/dev.py::_guard_shell_writes` (set `HAOYUAN_SANDBOX_WRITE_GUARD=0` only for explicit diagnostics).
- Deliverable metadata (`deploy-info.json`, `.manifest.json`) must live in the project root inside the workspace, never in a parent test directory.

## Secrets
- Redaction lives in `core/redact.py`: URL userinfo, Authorization/Bearer, `api_key`/`token`/`password` assignments, `*_API_KEY`/`*_TOKEN` env keys, `sk-*`, GitHub tokens and PEM private key bodies.
- Applied at: `EventBus.emit`, `Storage.add_message`/`append_event`/`append_events_batch`, reads (`list_messages`, `list_events`, `conversation_messages`), `Runtime._run_tool` / `_tool_context_text` / tool logs, and `tools/dev.py::read_file`/`read_range`/`grep_search`.
- Tests use synthetic `sk-test-*` fixtures only; never put real credentials in fixtures or reports.
