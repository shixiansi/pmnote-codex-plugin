"""Tests for the PMNote service."""

from __future__ import annotations

import json
import os
import sys
import shutil
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPT_ROOT = Path(__file__).resolve().parents[1]
if str(SCRIPT_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRIPT_ROOT))

from pmnote_mcp.errors import RevisionConflictError, ValidationError
from pmnote_mcp.service import PmnoteService


class SequentialClock:
    """Return deterministic timestamps that move forward one second per call."""

    def __init__(self, start: datetime) -> None:
        self.current = start

    def __call__(self) -> datetime:
        value = self.current
        self.current = value + timedelta(seconds=1)
        return value


class PmnoteServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_base = SCRIPT_ROOT / ".pmnote_test_projects"
        self.temp_base.mkdir(parents=True, exist_ok=True)
        self.project_root = self.temp_base / f"project-{uuid.uuid4().hex}"
        self.project_root.mkdir(parents=True, exist_ok=False)
        self.clock = SequentialClock(datetime(2026, 4, 26, 10, 30, tzinfo=timezone.utc))
        self.service = PmnoteService(project_root=self.project_root, clock=self.clock, actor="test-runner")

    def tearDown(self) -> None:
        shutil.rmtree(self.project_root, ignore_errors=True)

    def test_init_hidden_creates_tree_and_validation_succeeds(self) -> None:
        result = self.service.init(mode="hidden", versioning="tracked")
        sidecar_root = self.project_root / ".pmnote"

        self.assertTrue(result["created"])
        self.assertTrue(sidecar_root.exists())
        self.assertTrue((sidecar_root / "daily_logs").exists())
        self.assertTrue((sidecar_root / "senior_background.md").exists())
        self.assertTrue((sidecar_root / "ongoing_process.md").exists())
        self.assertTrue((sidecar_root / "update_protocol.md").exists())
        self.assertTrue((sidecar_root / "config.json").exists())
        self.assertTrue((sidecar_root / "state.json").exists())
        self.assertTrue(self.service.validate()["valid"])

    def test_init_seeds_update_protocol_with_operating_rules(self) -> None:
        self.service.init(mode="hidden", versioning="tracked")
        content = (self.project_root / ".pmnote" / "update_protocol.md").read_text(encoding="utf-8")

        self.assertIn("Resume PMNote continuity before work", content)
        self.assertIn("Run pmnote_validate after suspected manual edits", content)
        self.assertNotIn("- Not set yet.", content)

    def test_init_visible_is_idempotent(self) -> None:
        first = self.service.init(mode="visible", versioning="tracked")
        second = self.service.init(mode="visible", versioning="tracked")

        self.assertTrue(first["created"])
        self.assertFalse(second["created"])
        self.assertTrue((self.project_root / "pmnote").exists())

    def test_update_layer_increments_revisions_and_renders_sections(self) -> None:
        self.service.init()
        result = self.service.update_layer(
            layer="senior_background",
            expected_revision=0,
            payload={
                "project_summary": "Build a guarded continuity plugin.",
                "scope_boundaries": ["Repo-local only", "No arbitrary path writes"],
                "current_phase": "Implementation",
                "stable_constraints": ["UTF-8 only", "Single sidecar root"],
            },
        )

        state = json.loads((self.project_root / ".pmnote" / "state.json").read_text(encoding="utf-8"))
        content = (self.project_root / ".pmnote" / "senior_background.md").read_text(encoding="utf-8")

        self.assertEqual(result["global_revision"], 1)
        self.assertEqual(state["global_revision"], 1)
        self.assertEqual(state["layer_revisions"]["senior_background"], 1)
        self.assertIn("# Senior Background", content)
        self.assertIn("## Project Summary", content)
        self.assertIn("- Repo-local only", content)

    def test_outdated_revision_is_rejected(self) -> None:
        self.service.init()
        self.service.update_layer(
            layer="ongoing_process",
            expected_revision=0,
            payload={
                "current_state": "The plugin server is being implemented.",
                "active_workstreams": ["Build MCP tool layer"],
                "open_risks": ["Protocol mismatch"],
                "next_steps": ["Run tests"],
            },
        )

        with self.assertRaises(RevisionConflictError):
            self.service.append_log(
                expected_revision=0,
                payload={
                    "summary": "Tried to append with a stale revision.",
                    "completed": ["Nothing"],
                    "decisions": ["Need latest revision"],
                    "risks": ["Conflict"],
                    "next_steps": ["Retry"],
                    "artifacts": ["state.json"],
                },
            )

    def test_append_log_and_resume_include_recent_logs(self) -> None:
        self.service.init()
        self.service.append_log(
            expected_revision=0,
            payload={
                "summary": "Initial delivery checkpoint.",
                "completed": ["Scaffolded plugin"],
                "decisions": ["Use Python stdio server"],
                "risks": ["Need protocol validation"],
                "next_steps": ["Implement tests"],
                "artifacts": ["plugins/pmnote/.mcp.json"],
            },
        )

        resume = self.service.resume(log_window=1)

        self.assertEqual(resume["global_revision"], 1)
        self.assertEqual(len(resume["recent_logs"]), 1)
        self.assertIn("Initial delivery checkpoint.", resume["recent_logs"][0]["content"])

    def test_validate_reports_checksum_drift(self) -> None:
        self.service.init()
        layer_path = self.project_root / ".pmnote" / "ongoing_process.md"
        layer_path.write_text("# Ongoing Process\n\n## Current State\nDrifted\n", encoding="utf-8")

        result = self.service.validate()

        self.assertFalse(result["valid"])
        self.assertTrue(any("Checksum drift" in message for message in result["errors"]))

    def test_invalid_layer_payload_is_rejected(self) -> None:
        self.service.init()

        with self.assertRaises(ValidationError):
            self.service.update_layer(
                layer="update_protocol",
                expected_revision=0,
                payload={
                    "project_rules": [],
                    "required_checks": ["Run validation"],
                    "forbidden_actions": ["Direct sidecar edits"],
                    "handoff_notes": ["Keep revisions synced"],
                },
            )

    def test_service_defaults_project_root_to_current_working_directory(self) -> None:
        previous_cwd = Path.cwd()
        os.chdir(self.project_root)
        try:
            service = PmnoteService(clock=self.clock, actor="cwd-test")
            self.assertEqual(service.project_root, self.project_root.resolve())
        finally:
            os.chdir(previous_cwd)

    def test_plugin_script_cwd_falls_back_to_host_project_root_when_installed(self) -> None:
        if not (SCRIPT_ROOT.parent.name == "pmnote" and SCRIPT_ROOT.parent.parent.name == "plugins"):
            self.skipTest("Only applies to the repo-local Codex plugin layout.")

        previous_cwd = Path.cwd()
        os.chdir(SCRIPT_ROOT)
        try:
            service = PmnoteService(clock=self.clock, actor="plugin-cwd-test")
            self.assertEqual(service.project_root, SCRIPT_ROOT.parent.parent.parent.resolve())
        finally:
            os.chdir(previous_cwd)


if __name__ == "__main__":
    unittest.main()
