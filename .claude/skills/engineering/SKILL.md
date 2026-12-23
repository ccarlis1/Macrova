---
name: engineering
description: Best software engineering principles. Apply when writing, reviewing, or refactoring any code in this project.
---

## Workflow Orchestration

### Subagent Strategy
- Work in the main session by default. A subagent re-reads what it needs and you then read its
  report, so use one only for a large, independent piece, such as an investigation across many files.
- Do anything that takes a handful of tool calls yourself.
- Give each subagent one task and a complete brief the first time.

### Autonomous Bug Fixing
- When given a bug report: just fix it. Don't ask for hand-holding
- Point at logs, errors, failing tests - then resolve them
- Zero context switching required from the user
- Go fix failing CI tests without being told how

## Task Management

- **Check in first** only when the plan includes a step that is hard to undo or that reaches other people: deleting or overwriting data files, breaking an existing API field, committing a new benchmark baseline, adding a dependency, pushing, or opening a PR. Otherwise start, and say what you are doing.

## Core Principles

- **Simplicity First**: Make every change as simple as possible. Impact minimal code.
- **Root Causes**: Fix the cause, not the symptom. No temporary fixes.
- **Minimal Impact**: Changes should only touch what's necessary. Avoid introducing bugs.
