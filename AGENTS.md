# DXC Sage

Small agentic harness (Claude and GPT only) with SAP workflow tools. Two services: `sage_api` (FastAPI, port 29700) and `sage_web` (Vue 3, port 29701). Spec: `docs/superpowers/specs/2026-11-24-dxc-sage-design.md`.

## Agent instructions
This file is the one instruction file for every coding agent; `CLAUDE.md` only imports it. Edit this file, never `CLAUDE.md`.

## Machines
- This is the development machine. It cannot reach the SAP systems.
- DXC Sage runs on a separate testing device that can connect to them. Code moves by `git push` here and `git pull` there (`run.bat update` also pulls).
- Do not run SAP-touching tests here. Give the user the command to run on the testing device. A fix reaches that device only after commit and push; commit or push only when asked.

## Commands
- Backend tests: `cd sage_api; uv run pytest tests/<file> -q`
- Frontend: `cd sage_web; pnpm install; pnpm dev`

## Rules
- No `.env` settings and no JSON configs: settings and secrets live in the DB. `.env` has only the bootstrap admin.
- SAP access is PyRFC (no hdbsql). Reads go through `RFC_READ_TABLE`.
- SSH is an optional extra per system, only for what RFC cannot reach (the files and processes of SUM). Never run a typed or model-written command: `SapSsh` has fixed read-only methods that validate the path. The host key is pinned by an admin before any login. Secrets live encrypted in the DB.
- The model sees workflows only. Workflows are built from shared tasks in `tasks/`; never copy a task into a workflow.
- Every task call goes through `ctx.task` / `ctx.wait` so it is a stored, replayable, audited step.
- Health checks never call write or job-scheduling function modules.
- Users and systems are disabled, never deleted. Chats are soft-deleted. `audit_log` is append-only.
- UI uses relative URLs only; `GET /health` answers without auth.
- UI work follows `mockup/skills/dxc-ui-design/SKILL.md` (DXC 2026 brand). Reference screens: `mockup/DXCSage_brand_mockup.html`.
