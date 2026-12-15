---
name: fullstack-community-kit
title: Full-stack Community Kit
description: Complete community/forum product loop with auth, RBAC, interactions, notifications, moderation, search, profiles and automated tests.
kinds: dev
triggers: 讨论区,社区,论坛,帖子,回复,评论,点赞,收藏,通知,审核,版主,登录,注册,权限,个人主页,榜单,标签,搜索
version: 1.0.0
---

## Use the kit
Call `community_kit` (`action=info` / `install`) to copy `templates/backend/app.py` and `templates/frontend/src/App.vue`. Keep the user's contract (routes, port, single project root, deploy-info.json) and adapt naming only where required.

## Required product loop (implement all, never a 10-route MVP)
1. Auth: register/login/HMAC token, PBKDF2 password hash with salt, login rate limiting, `/auth/me`.
2. Authorization: 401 unauth, 403 non-owner/non-admin, 404 missing, 422 validation; envelope `{code,data,message}`.
3. Posts: create/read/update/delete, categories, tags, search on the HOME page, filter/sort/pagination.
4. Interactions: replies, likes, favorites, accept best reply, notifications with unread count.
5. Moderation: pin/feature/lock/delete for admins; locked posts reject replies; non-admin 403.
6. Discovery: hot tags, stats, user profile, leaderboard.
7. Seed data: at least 6 categories and several realistic posts/replies so the UI is not empty.

## Frontend and tests
- Home page has a visible search input + submit, category/hot-tag entries and stats cards.
- Use `grid-template-columns: minmax(0, 1fr)` and `min-width: 0`; 390px `overflowX == 0`.
- Write `tests/test_api.py` covering register → login → post → edit → reply → accept → favorite → notification → admin moderate → delete plus 401/403/404/422.
- Run `pytest -q` and a Playwright smoke at 1440x900 / 390x844 with zero console errors and zero failed requests.
