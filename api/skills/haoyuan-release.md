---
name: haoyuan-release
title: HaoYuan Release & Sync
description: Cloud-first sync, commit, unify version V0.1.YYYYMMDD-N, push to Gitee/GitHub, publish npm and deploy through connectors without exposing secrets.
kinds: dev
triggers: 发布,部署,上线,提交,推送,打版,版本,同步,灰度,回滚,release,deploy,push,publish,version,sync
version: 1.0.0
---

## Goal
Ship the current workspace to remote repositories and deploy, using connector tools so credentials never appear in the conversation, logs or commits.

## Preconditions
- `gitee` and `github` connectors are connected; `npm` is connected when a package is published.
- Credentials live only in the local connector vault. Never ask the user to paste tokens into the chat; call connector tools instead.

## Cloud-first sync
1. Check whether the remote has newer commits before committing.
2. If newer, sync first (pull/rebase) so the push is fast-forward.
3. If there is a conflict, stop and report the exact files; resolve only with explicit intent.

## Guard before commit
- Never commit secrets, keys, `.env*`, virtual environments, model weights, training data or datasets.
- Keep repository size sane; skip `node_modules`, `dist`, caches and large binaries.
- Confirm `git status` only contains intended files.

## Version
- Unify to `V0.1.YYYYMMDD-N` across the three repositories. N is the sequence of that day's commits (e.g. the third commit on 2026-01-27 is `v0.1.20260127-3`).
- Keep `package.json` and the web package version in sync.

## Publish and deploy
1. Commit with a concise message that matches the repository style.
2. Push to Gitee and GitHub using `gitee.*` / `github.*` tools.
3. Publish npm with `npm.publish` only when the task is a package release; this is high risk and waits for approval.
4. Deploy per repository (Windows / Linux paths from the task context).
5. Report the commands run and their results. Never print tokens or secret values.
