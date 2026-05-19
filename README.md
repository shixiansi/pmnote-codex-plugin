# PMNote

[中文文档](./README.zh-CN.md)

PMNote is a lightweight MCP server for project continuity. It stores stable background, current state, daily evidence, and machine-readable revisions in a sidecar folder instead of scattering that context across chat history.

You can still keep the Codex plugin files, but the simplest V1 usage is as a plain MCP server configured in the target project's `.codex/config.toml`.

## What It Manages

- `senior_background.md`: stable background and constraints
- `ongoing_process.md`: current working state and next steps
- `update_protocol.md`: project-specific continuity rules
- `daily_logs/*.md`: timestamped daily evidence and milestones
- `config.json` and `state.json`: machine-readable config, revisions, and checksums

## Sidecar Location

- Hidden mode: `<project-root>/.pmnote/`
- Visible mode: `<project-root>/pmnote/`

## Tools

- `pmnote_init`
- `pmnote_resume`
- `pmnote_update_layer`
- `pmnote_append_log`
- `pmnote_validate`

## Simplest Codex Setup

In another project's `.codex/config.toml`, add:

```toml
[mcp_servers.pmnote]
command = "python"
args = ["F:/path/to/pmnote/run_pmnote_server.py"]
cwd = "."
```

Notes:

- `args[0]` should point to this repository's [run_pmnote_server.py](./run_pmnote_server.py).
- `cwd = "."` makes PMNote treat the current project as the project root.
- You only need `PMNOTE_PROJECT_ROOT` if you deliberately want PMNote to write into some directory other than the current project.

Optional explicit override:

```toml
[mcp_servers.pmnote]
command = "python"
args = [
  "F:/path/to/pmnote/run_pmnote_server.py",
  "--project-root",
  "F:/path/to/current-project"
]
```

## How To Use In Codex

1. Start Codex in the target project.
2. Call `pmnote_init` once with `mode="hidden"` and `versioning="tracked"`.
3. At the start of later sessions, call `pmnote_resume`.
4. Update continuity via `pmnote_update_layer` and `pmnote_append_log`.

## Local Verification

```powershell
python -m unittest discover -s scripts\tests
python run_pmnote_server.py --help
```
