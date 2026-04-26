# PMNote

PMNote is a repo-local MCP plugin that stores project continuity in a sidecar folder instead of scattering it across chat history.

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

## Local Verification

```powershell
python -m unittest discover -s plugins\pmnote\scripts\tests
```
