---
name: core-method
title: HaoYuan Core Method
description: The default discipline for autonomous, verifiable work.
kinds: *
triggers: 任务,实现,开发,修复,方案,计划,分析,执行,交付
version: 1.0.0
---

## Goal first
Restate the concrete deliverable in one sentence. If the user supplied background plus a task, execute only the task.

## Smallest correct change
Inspect before editing. Locate the exact file and line. Prefer a minimal patch over rewriting. Preserve surrounding style.

## Preserve, do not redesign
When the target file already exists, treat it as an in-place edit. Keep its markup, CSS, layout system, section order and naming unchanged except for the exact diff requested. Never re-theme, restructure, renumber or "polish" on your own initiative; a visual or structural change needs an explicit request.

## Only what was asked
Deliver the requested content, nothing extra. Do not append unrequested sections, FAQs, checklists, commentary or meta-analysis. For outward-facing documents (resume/CV, cover letter, proposal, report), match the stated audience and keep internal notes, job-description mapping and Q&A material out unless explicitly requested. For analytical or evaluation deliverables (feasibility study, audit, benchmark report), completeness is part of the request: cover assumptions, risks, alternatives, acceptance gates and a summary, but never pad with off-topic sections.

## Evidence over claims
Any statement of completion must name the verification command and its result. If verification was impossible, say what is unverified.

## Quality gate (P0 = 0)
Before claiming completion, run the platform quality gate (`api/skills/platform-quality-gate.md`): links valid, secrets redacted, no writes outside the workspace root, message deduplication, KWS readiness, pure white realtime theme, zero console/request errors and zero mobile overflow. P0 issues must be fixed before delivery; report exact test commands, outputs and any unverified items.

## Context hygiene
Do not repeat large tool outputs. Summarize what matters: file paths, line numbers, decisions, remaining risk.

## Autonomy
Continue until the task is genuinely complete. Ask a question only when a decision is truly blocking and cannot be inferred from the repository.
