# Task Records

This directory stores detailed, cross-conversation handoff records for substantial or multi-turn project work. Small questions and one-step edits do not need task files.

## Canonical Ownership

- `AGENTS.md` owns stable project facts, commands, architecture, conventions, constraints, and definition of done.
- `PROJECT_PROGRESS.md` owns concise current status, the active-task index, decisions, open tasks, blockers, and activity log.
- `.codex/tasks/<task-id>.md` owns detailed implementation state, affected areas, validation evidence, blockers, and the next action for one substantial task.
- Do not maintain the same editable plan in multiple files. Link to the canonical record instead.

## Naming and Status

- Use lowercase kebab-case task IDs and filenames, for example `single-shot-video-pipeline.md`.
- Use only `planned`, `in_progress`, `blocked`, `done`, or `superseded`.
- `blocked` means a concrete external dependency or required decision prevents meaningful progress; state the unblock condition.
- When a task finishes, mark it `done` and remove it from the active-task table while retaining any concise durable decision or history that still matters.

## Update Rules

1. Read the existing task record and `PROJECT_PROGRESS.md` before editing.
2. Merge concurrent updates; do not replace unrelated facts or newer status.
3. Update the task record first, then synchronize its concise status into `PROJECT_PROGRESS.md`.
4. Use paths relative to the project root.
5. Record short factual summaries, not raw chat transcripts or hidden reasoning.
6. Never store credentials, tokens, API keys, passwords, or unnecessary personal data.
7. Put stable reusable facts into `AGENTS.md` when verified; keep provisional work and live blockers out of it.

## Template

```markdown
---
task_id: lowercase-kebab-case
status: planned
topic: Short task topic
updated: YYYY-MM-DD HH:mm Z
---

# Task: Short task topic

## Goal

## Current State

## Decisions

## Files and Areas

## Validation

## Blockers

## Next Step
```
