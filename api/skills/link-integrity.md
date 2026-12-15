---
name: link-integrity
title: Link Integrity Service
description: One URL normalization/validation implementation shared by backend templates and frontend Markdown/cards.
kinds: *
triggers: 链接,link,URL,href,Markdown,访问链接,预览链接,链接错误
version: 1.0.0
---

## Rules
- Backend: use `core/links.py` — `normalize_http_url`, `is_valid_http_url`, `format_access_line`, `truncate_preserving_url`. Never concatenate a URL directly with Chinese prose or truncate a goal with raw slicing.
- Access lines use Markdown autolinks separated from parentheses: `- **访问链接**：<http://host:port/>（运行中 · HTTP 200）`.
- Truncated links containing `…` (or decoded `%E2%80%A6`) are rejected and rendered as plain text, never as `a[href]`.
- Frontend: use `web/src/utils/links.js` `sanitizeHttpUrl`; `Markdown.vue` registers a marked `walkTokens` guard and a DOM fallback in `decorate()`. `DeliveryCard.vue` only renders `<a>` for sanitized URLs.
- Unit tests: `api/tests/test_link_rendering.py` covers `（运行中`, `%EF%BC%88`, `https://www.workbu…`, `(http://a/b)`, `echo 'http://x/...'` and trailing punctuation.
