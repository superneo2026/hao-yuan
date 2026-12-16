---
name: fullstack-community-kit
title: Full-stack Community Kit
description: Complete community/forum product loop with auth, RBAC, interactions, notifications, moderation, search, profiles and automated tests.
kinds: dev
triggers: 讨论区,社区,论坛,帖子,回复,评论,点赞,收藏,通知,审核,版主,登录,注册,权限,个人主页,榜单,标签,搜索
version: 1.1.0
---

## Install the kit first (mandatory)
Call `community_kit` (`action=info` then `action=install` target `.`) to copy `templates/backend/app.py`, `templates/backend/requirements.txt` and `templates/frontend/src/App.vue`. Keep the user's contract (routes, port, single project root, deploy-info.json) and adapt naming only where required. Extend the kit's existing API surface instead of replacing it: `/api/health`, `/api/auth/register` (username/password/nickname/email), `/api/auth/login`, `/api/posts` (POST fields `title`, `content`, `category_id` and/or `category_slug`, `tags`), `/api/posts/{id}`, `/api/posts/{id}/replies`, `/api/posts/{id}/like`, `/api/posts/{id}/favorite`, `/api/search`, `/api/admin/posts/{id}/moderate`. Responses use the envelope `{code, data, message}`.

## Required product loop (implement all, never a 10-route MVP)
1. Auth: register/login/HMAC token, PBKDF2 password hash with salt, login rate limiting, `/auth/me`.
2. Authorization: 401 unauth, 403 non-owner/non-admin, 404 missing, 422 validation; envelope `{code,data,message}`.
3. Posts: create/read/update/delete, categories, tags, search on the HOME page, filter/sort/pagination. Seed a `general` category and accept `category_slug` (fall back to `general` when the slug is unknown/empty) or a numeric `category_id`.
4. Interactions: replies, likes, favorites, accept best reply, notifications with unread count.
5. Moderation: pin/feature/lock/delete for admins; locked posts reject replies; non-admin 403.
6. Discovery: hot tags, stats, user profile, leaderboard.
7. Seed data: at least 6 categories (including `general`) and several realistic posts/replies so the UI is not empty.

## Frontend, tests and production delivery
- Home page has a visible search input + submit, category/hot-tag entries and stats cards.
- Use `grid-template-columns: minmax(0, 1fr)` and `min-width: 0`; 390px `overflowX == 0`; white background when requested.
- Write `tests/test_api.py` covering register → login → post → edit → reply → accept → favorite → notification → admin moderate → delete plus 401/403/404/422 and run `pytest -q`.
- Run a Playwright smoke at 1440x900 / 390x844 with zero console errors and zero failed requests.
- Ship `README.md`, `requirements.txt`, enable gzip (`GZipMiddleware`) plus immutable caching for hashed static assets (`Cache-Control: public, max-age=31536000, immutable`), and verify with HEAD/curl on the live URL that `/assets/*.js` returns compression + immutable while HTML is `no-cache`. Build the frontend with Vite default `base: '/'` when serving at the loopback root (`http://127.0.0.1:<port>/`) so `/assets/...` references are absolute; use `./` only for sub-path deployments. Write `deploy-info.json` (url/host/port/pid/health_url/status/start_command) and keep the service running.
- Unknown `/api/*` routes MUST return HTTP 404 JSON — SPA fallback is only for non-API page routes. Keep every source file under 1200 lines; ship a runnable `tests/test_api.py` and a `tests/selftest.py` (or pytest) that passes.
- `POST /api/posts` must tolerate `category_id` as either an integer or a category slug string (e.g. `"general"`), and `category_slug` as a fallback; default to the seeded `general` category when unknown.
