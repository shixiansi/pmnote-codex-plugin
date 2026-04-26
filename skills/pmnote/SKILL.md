---
name: pmnote
description: Maintain project continuity in a guarded sidecar directory by reading and updating PMNote layers through MCP tools instead of editing continuity files directly.
---

# PMNote Skill

Use this skill when the task involves recovering project continuity, updating stable project context, or recording milestone-style progress for the current repository.

## Operating Rules

1. Start by calling `pmnote_resume` when continuity matters and the sidecar is already initialized.
2. If PMNote is not initialized yet, call `pmnote_init` with `mode="hidden"` unless the user explicitly asked for visible mode.
3. Write continuity only through the MCP tools:
   - `pmnote_update_layer` for `senior_background`, `ongoing_process`, or `update_protocol`
   - `pmnote_append_log` for milestone and daily evidence
4. Do not directly edit `.pmnote/` or `pmnote/` files from the shell or with regular file-edit tools unless the user explicitly asks for maintenance on the plugin itself.
5. Keep project continuity out of source files, README files, and random notes unless the user explicitly wants those documents changed too.
6. Before a write, use the latest `global_revision` returned by `pmnote_resume`, `pmnote_init`, or a previous write tool.
7. After important decisions or delivery milestones, append a log entry with risks and next steps so the next session can recover quickly.

## Layer Shape

- `senior_background`
  - `project_summary`
  - `scope_boundaries`
  - `current_phase`
  - `stable_constraints`
- `ongoing_process`
  - `current_state`
  - `active_workstreams`
  - `open_risks`
  - `next_steps`
- `update_protocol`
  - `project_rules`
  - `required_checks`
  - `forbidden_actions`
  - `handoff_notes`
- `daily_log`
  - `summary`
  - `completed`
  - `decisions`
  - `risks`
  - `next_steps`
  - `artifacts`

## Why This Exists

PMNote keeps stable background, current state, and daily evidence separate so long-running projects do not collapse into one noisy `memory.md` file.
