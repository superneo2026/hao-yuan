---
name: platform-quality-gate
title: Platform Quality Gate
description: Pre-delivery gate that blocks claims of completion until P0 defects, links, secrets, sandbox writes, tests and UI checks pass.
kinds: *
triggers: 交付,验收,质量门禁,复测,审计,交付前,完成前,quality,gate,验收
version: 1.0.0
---

## P0 = 0 before declaring done
A task is not complete while any P0 issue is open:
1. **Link integrity**: every rendered `a[href]` is a valid RFC3986 http(s) URL; no ellipsis (`…`), percent-encoded CJK punctuation (`%EF%BC%88`), or trailing Chinese prose inside href. Truncated URLs downgrade to plain text. Run `tests/test_link_rendering.py`.
2. **Secrets**: tool output, events, messages, API exports and logs must not contain `sk-*`, `*_API_KEY=*`, Bearer tokens or PEM private keys; use `core.redact.redact_text/redact_value` and run `tests/test_redact.py`.
3. **Sandbox**: no write outside the unique workspace root. File tools use `SafeWorkspace`; shell writes pass `_guard_shell_writes`. Run `tests/test_quality_gates.py`.
4. **Realtime**: `client_msg_id` merge (no duplicate user bubble), KWS `status=ready`, body background `#ffffff`.
5. **Frontend**: 0 console errors, 0 page errors, 0 failed requests, 0 4xx, `overflowX == 0` at 1440x900 and 430x900; single `h1`.
6. **Tests/build**: backend `python -m pytest -q`, frontend `npm run build`, engine smoke (`serve --port 0 --detach --no-web --data-dir <tmp>` → status → stop), and `node web/scripts/ui-gate.mjs`.

## Delivery summary evidence
Report changed files, exact verification commands and results, and explicitly list anything unverified (for example live microphone/autoplay without a configured model key). Never claim live-model verification without a configured API key.
