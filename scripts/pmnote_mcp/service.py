"""Core PMNote sidecar service."""

from __future__ import annotations

import codecs
import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from . import PMNOTE_VERSION
from .errors import NotInitializedError, RevisionConflictError, ValidationError

Clock = Callable[[], datetime]

VISIBILITY_TO_DIR = {
    "hidden": ".pmnote",
    "visible": "pmnote",
}
SUPPORTED_VERSIONING_MODES = {"tracked"}
LAYER_ORDER = (
    "senior_background",
    "ongoing_process",
    "update_protocol",
)


@dataclass(frozen=True)
class SectionSpec:
    field_name: str
    heading: str
    kind: str


@dataclass(frozen=True)
class LayerSpec:
    key: str
    file_name: str
    title: str
    sections: tuple[SectionSpec, ...]


LAYER_SPECS: dict[str, LayerSpec] = {
    "senior_background": LayerSpec(
        key="senior_background",
        file_name="senior_background.md",
        title="Senior Background",
        sections=(
            SectionSpec("project_summary", "Project Summary", "text"),
            SectionSpec("scope_boundaries", "Scope Boundaries", "list"),
            SectionSpec("current_phase", "Current Phase", "text"),
            SectionSpec("stable_constraints", "Stable Constraints", "list"),
        ),
    ),
    "ongoing_process": LayerSpec(
        key="ongoing_process",
        file_name="ongoing_process.md",
        title="Ongoing Process",
        sections=(
            SectionSpec("current_state", "Current State", "text"),
            SectionSpec("active_workstreams", "Active Workstreams", "list"),
            SectionSpec("open_risks", "Open Risks", "list"),
            SectionSpec("next_steps", "Next Steps", "list"),
        ),
    ),
    "update_protocol": LayerSpec(
        key="update_protocol",
        file_name="update_protocol.md",
        title="Update Protocol",
        sections=(
            SectionSpec("project_rules", "Project Rules", "list"),
            SectionSpec("required_checks", "Required Checks", "list"),
            SectionSpec("forbidden_actions", "Forbidden Actions", "list"),
            SectionSpec("handoff_notes", "Handoff Notes", "list"),
        ),
    ),
}

DEFAULT_LAYER_PAYLOADS: dict[str, dict[str, Any]] = {
    "update_protocol": {
        "project_rules": [
            "Resume PMNote continuity before work when the sidecar is initialized.",
            "Keep continuity repo-local in .pmnote or pmnote unless a project explicitly chooses another mode.",
            "Write stable background, active state, and protocol changes through PMNote tools.",
        ],
        "required_checks": [
            "Use the latest global_revision from pmnote_resume, pmnote_init, or the previous write before updating.",
            "Append a daily log entry after meaningful decisions, risks, or delivery milestones.",
            "Run pmnote_validate after suspected manual edits, revision conflicts, or structure drift.",
        ],
        "forbidden_actions": [
            "Do not hand-edit PMNote sidecar files during normal continuity work.",
            "Do not copy continuity content into source files or README files unless explicitly requested.",
            "Do not use PMNote as a cross-project index or arbitrary path writer.",
        ],
        "handoff_notes": [
            "Keep senior_background for stable facts, ongoing_process for current work, and daily_logs for evidence.",
            "Update this protocol layer only when project-level continuity rules change.",
        ],
    },
}

DAILY_LOG_SECTIONS = (
    SectionSpec("summary", "Summary", "text"),
    SectionSpec("completed", "Completed", "list"),
    SectionSpec("decisions", "Decisions", "list"),
    SectionSpec("risks", "Risks", "list"),
    SectionSpec("next_steps", "Next Steps", "list"),
    SectionSpec("artifacts", "Artifacts", "list"),
)

CONFIG_REQUIRED_KEYS = {
    "pmnote_version",
    "visibility_mode",
    "sidecar_dir",
    "versioning_mode",
    "project_root",
    "initialized_at",
}
STATE_REQUIRED_KEYS = {
    "global_revision",
    "layer_revisions",
    "layer_checksums",
    "last_updated_at",
    "last_action",
    "last_actor",
}


def default_clock() -> datetime:
    """Return a timezone-aware local timestamp."""
    return datetime.now().astimezone().replace(microsecond=0)


class PmnoteService:
    """Manage repo-local PMNote continuity sidecars."""

    def __init__(
        self,
        project_root: Path | str | None = None,
        *,
        actor: str = "pmnote-mcp",
        clock: Clock = default_clock,
    ) -> None:
        self.project_root = self._resolve_project_root(project_root)
        self.actor = actor
        self.clock = clock

    @staticmethod
    def _resolve_project_root(project_root: Path | str | None) -> Path:
        if project_root is not None:
            return Path(project_root).expanduser().resolve()

        env_root = os.environ.get("PMNOTE_PROJECT_ROOT")
        if env_root:
            return Path(env_root).expanduser().resolve()

        plugin_project_root = PmnoteService._infer_plugin_project_root()
        cwd_root = Path.cwd().resolve()
        if cwd_root.exists():
            package_root = Path(__file__).resolve().parents[1]
            plugin_root = package_root.parent
            if cwd_root not in {package_root, plugin_root}:
                return cwd_root

        if plugin_project_root is not None:
            return plugin_project_root

        if cwd_root.exists():
            return cwd_root

        raise ValidationError("Unable to infer project root for repo-local PMNote plugin.")

    @staticmethod
    def _infer_plugin_project_root() -> Path | None:
        current = Path(__file__).resolve()
        for ancestor in current.parents:
            if ancestor.name == "pmnote" and ancestor.parent.name == "plugins":
                return ancestor.parent.parent.resolve()
        return None

    def init(self, mode: str = "hidden", versioning: str = "tracked", actor: str | None = None) -> dict[str, Any]:
        self._validate_mode(mode)
        self._validate_versioning(versioning)
        actor_name = self._resolve_actor(actor)
        existing_root = self._discover_sidecar_root()
        expected_dir = VISIBILITY_TO_DIR[mode]
        sidecar_root = existing_root or (self.project_root / expected_dir)
        created = existing_root is None

        if existing_root is not None:
            config = self._load_config(existing_root)
            self._ensure_existing_config_matches(config, mode=mode, versioning=versioning)
        else:
            config = self._build_config(mode=mode, versioning=versioning, sidecar_root=sidecar_root)
            self._write_json_atomic(sidecar_root / "config.json", config)

        sidecar_root.mkdir(parents=True, exist_ok=True)
        (sidecar_root / "daily_logs").mkdir(parents=True, exist_ok=True)
        missing_files_created = self._ensure_required_files(sidecar_root)

        state_path = sidecar_root / "state.json"
        if not state_path.exists():
            state = self._build_state(action="init", actor=actor_name, sidecar_root=sidecar_root)
            self._write_json_atomic(state_path, state)
        else:
            state = self._load_state(sidecar_root)
            if missing_files_created:
                state["layer_checksums"] = self._compute_layer_checksums(sidecar_root)
                state["last_updated_at"] = self._iso_now()
                state["last_action"] = "init"
                state["last_actor"] = actor_name
                self._write_json_atomic(state_path, state)

        return {
            "created": created,
            "project_root": str(self.project_root),
            "sidecar_dir": sidecar_root.name,
            "global_revision": state["global_revision"],
            "versioning_mode": config["versioning_mode"],
            "pmnote_version": config["pmnote_version"],
        }

    def resume(self, log_window: int = 3) -> dict[str, Any]:
        if log_window < 1:
            raise ValidationError("log_window must be at least 1.")
        context = self._load_context()
        sidecar_root = context["sidecar_root"]
        recent_logs = []
        log_files = sorted((sidecar_root / "daily_logs").glob("*.md"), reverse=True)
        for path in log_files[:log_window]:
            recent_logs.append(
                {
                    "path": str(path.relative_to(self.project_root)),
                    "date": path.stem,
                    "content": self._read_text_utf8(path),
                }
            )

        layers = {
            layer: self._read_text_utf8(sidecar_root / spec.file_name)
            for layer, spec in LAYER_SPECS.items()
        }

        return {
            "project_root": str(self.project_root),
            "sidecar_dir": sidecar_root.name,
            "global_revision": context["state"]["global_revision"],
            "layer_revisions": context["state"]["layer_revisions"],
            "layers": layers,
            "recent_logs": recent_logs,
        }

    def update_layer(
        self,
        layer: str,
        expected_revision: int,
        payload: dict[str, Any],
        actor: str | None = None,
    ) -> dict[str, Any]:
        if layer not in LAYER_SPECS:
            raise ValidationError(f"Unsupported layer '{layer}'.")
        context = self._load_context()
        state = context["state"]
        self._assert_revision(expected_revision, state["global_revision"])
        actor_name = self._resolve_actor(actor)
        spec = LAYER_SPECS[layer]
        rendered = self._render_layer(spec, payload)
        target_path = context["sidecar_root"] / spec.file_name
        self._write_text_atomic(target_path, rendered)

        state["global_revision"] += 1
        state["layer_revisions"][layer] += 1
        state["layer_checksums"] = self._compute_layer_checksums(context["sidecar_root"])
        state["last_updated_at"] = self._iso_now()
        state["last_action"] = f"update_layer:{layer}"
        state["last_actor"] = actor_name
        self._write_json_atomic(context["sidecar_root"] / "state.json", state)

        return {
            "layer": layer,
            "path": str(target_path.relative_to(self.project_root)),
            "global_revision": state["global_revision"],
            "layer_revision": state["layer_revisions"][layer],
            "checksum": state["layer_checksums"][layer],
            "rendered_markdown": rendered,
        }

    def append_log(
        self,
        expected_revision: int,
        payload: dict[str, Any],
        actor: str | None = None,
    ) -> dict[str, Any]:
        context = self._load_context()
        state = context["state"]
        self._assert_revision(expected_revision, state["global_revision"])
        actor_name = self._resolve_actor(actor)
        now = self.clock()
        log_path = context["sidecar_root"] / "daily_logs" / f"{now.date().isoformat()}.md"
        entry = self._render_log_entry(payload, timestamp=now)
        if log_path.exists():
            existing = self._read_text_utf8(log_path).rstrip()
            content = f"{existing}\n\n{entry}\n"
        else:
            header = f"# Daily Log - {now.date().isoformat()}\n"
            content = f"{header}\n{entry}\n"
        self._write_text_atomic(log_path, content)

        state["global_revision"] += 1
        state["layer_revisions"]["daily_logs"] += 1
        state["layer_checksums"] = self._compute_layer_checksums(context["sidecar_root"])
        state["last_updated_at"] = self._iso_now()
        state["last_action"] = "append_log"
        state["last_actor"] = actor_name
        self._write_json_atomic(context["sidecar_root"] / "state.json", state)

        return {
            "log_file": str(log_path.relative_to(self.project_root)),
            "entry_timestamp": now.isoformat(),
            "global_revision": state["global_revision"],
            "daily_logs_revision": state["layer_revisions"]["daily_logs"],
            "checksum": state["layer_checksums"]["daily_logs"],
        }

    def validate(self) -> dict[str, Any]:
        errors: list[str] = []
        warnings: list[str] = []
        sidecar_root = self._discover_sidecar_root()
        if sidecar_root is None:
            raise NotInitializedError("PMNote has not been initialized for this project.")

        try:
            config = self._load_config(sidecar_root)
        except ValidationError as exc:
            return {"valid": False, "errors": [str(exc)], "warnings": warnings}
        try:
            state = self._load_state(sidecar_root)
        except ValidationError as exc:
            return {"valid": False, "errors": [str(exc)], "warnings": warnings}

        if Path(config["project_root"]).resolve() != self.project_root:
            errors.append("config.json project_root does not match the active project root.")
        if config["sidecar_dir"] != sidecar_root.name:
            errors.append("config.json sidecar_dir does not match the actual sidecar directory.")
        if config["visibility_mode"] not in VISIBILITY_TO_DIR:
            errors.append("config.json visibility_mode is invalid.")
        if config["versioning_mode"] not in SUPPORTED_VERSIONING_MODES:
            errors.append("config.json versioning_mode is invalid.")

        for layer, spec in LAYER_SPECS.items():
            path = sidecar_root / spec.file_name
            if not path.exists():
                errors.append(f"Missing required layer file: {spec.file_name}")
                continue
            try:
                text = self._read_text_utf8(path)
                self._validate_markdown_structure(text, spec.title, [item.heading for item in spec.sections])
            except ValidationError as exc:
                errors.append(f"{spec.file_name}: {exc}")

        log_dir = sidecar_root / "daily_logs"
        if not log_dir.exists():
            errors.append("Missing required directory: daily_logs")
        else:
            for log_path in sorted(log_dir.glob("*.md")):
                try:
                    text = self._read_text_utf8(log_path)
                    if not text.startswith(f"# Daily Log - {log_path.stem}"):
                        errors.append(f"{log_path.name}: unexpected daily log header.")
                except ValidationError as exc:
                    errors.append(f"{log_path.name}: {exc}")

        computed_checksums = self._compute_layer_checksums(sidecar_root)
        expected_checksums = state["layer_checksums"]
        for layer, checksum in computed_checksums.items():
            if expected_checksums.get(layer) != checksum:
                errors.append(f"Checksum drift detected for layer '{layer}'.")

        if state["global_revision"] < max(state["layer_revisions"].values()):
            errors.append("state.json global_revision is behind one or more layer revisions.")

        return {
            "valid": not errors,
            "errors": errors,
            "warnings": warnings,
            "sidecar_dir": sidecar_root.name,
            "global_revision": state["global_revision"],
        }

    def _load_context(self) -> dict[str, Any]:
        sidecar_root = self._discover_sidecar_root()
        if sidecar_root is None:
            raise NotInitializedError("PMNote has not been initialized for this project.")
        return {
            "sidecar_root": sidecar_root,
            "config": self._load_config(sidecar_root),
            "state": self._load_state(sidecar_root),
        }

    def _discover_sidecar_root(self) -> Path | None:
        candidates = []
        for dir_name in VISIBILITY_TO_DIR.values():
            sidecar_root = self.project_root / dir_name
            if (sidecar_root / "config.json").exists() or (sidecar_root / "state.json").exists():
                candidates.append(sidecar_root)
        if len(candidates) > 1:
            raise ValidationError("Multiple PMNote sidecars detected. Keep only one of '.pmnote' or 'pmnote'.")
        return candidates[0] if candidates else None

    def _build_config(self, mode: str, versioning: str, sidecar_root: Path) -> dict[str, Any]:
        return {
            "pmnote_version": PMNOTE_VERSION,
            "visibility_mode": mode,
            "sidecar_dir": sidecar_root.name,
            "versioning_mode": versioning,
            "project_root": str(self.project_root),
            "initialized_at": self._iso_now(),
        }

    def _build_state(self, action: str, actor: str, sidecar_root: Path) -> dict[str, Any]:
        return {
            "global_revision": 0,
            "layer_revisions": {
                "senior_background": 0,
                "ongoing_process": 0,
                "update_protocol": 0,
                "daily_logs": 0,
            },
            "layer_checksums": self._compute_layer_checksums(sidecar_root),
            "last_updated_at": self._iso_now(),
            "last_action": action,
            "last_actor": actor,
        }

    def _ensure_existing_config_matches(self, config: dict[str, Any], mode: str, versioning: str) -> None:
        if config["visibility_mode"] != mode:
            raise ValidationError(
                f"PMNote already initialized in '{config['visibility_mode']}' mode; requested '{mode}'."
            )
        if config["versioning_mode"] != versioning:
            raise ValidationError(
                f"PMNote already initialized with versioning '{config['versioning_mode']}'; requested '{versioning}'."
            )

    def _ensure_required_files(self, sidecar_root: Path) -> bool:
        created_any = False
        for spec in LAYER_SPECS.values():
            path = sidecar_root / spec.file_name
            if not path.exists():
                self._write_text_atomic(path, self._render_placeholder_layer(spec))
                created_any = True
        return created_any

    def _load_config(self, sidecar_root: Path) -> dict[str, Any]:
        config = self._read_json(sidecar_root / "config.json")
        missing = sorted(CONFIG_REQUIRED_KEYS.difference(config))
        if missing:
            raise ValidationError(f"config.json missing required keys: {', '.join(missing)}")
        return config

    def _load_state(self, sidecar_root: Path) -> dict[str, Any]:
        state = self._read_json(sidecar_root / "state.json")
        missing = sorted(STATE_REQUIRED_KEYS.difference(state))
        if missing:
            raise ValidationError(f"state.json missing required keys: {', '.join(missing)}")
        for layer in (*LAYER_ORDER, "daily_logs"):
            if layer not in state["layer_revisions"]:
                raise ValidationError(f"state.json layer_revisions missing '{layer}'.")
            if layer not in state["layer_checksums"]:
                raise ValidationError(f"state.json layer_checksums missing '{layer}'.")
        return state

    def _render_placeholder_layer(self, spec: LayerSpec) -> str:
        default_payload = DEFAULT_LAYER_PAYLOADS.get(spec.key)
        if default_payload is not None:
            return self._render_layer(spec, default_payload)

        placeholder_payload: dict[str, Any] = {}
        for section in spec.sections:
            if section.kind == "text":
                placeholder_payload[section.field_name] = "Not set yet."
            else:
                placeholder_payload[section.field_name] = ["Not set yet."]
        return self._render_layer(spec, placeholder_payload)

    def _render_layer(self, spec: LayerSpec, payload: dict[str, Any]) -> str:
        lines = [f"# {spec.title}", ""]
        for section in spec.sections:
            lines.append(f"## {section.heading}")
            if section.kind == "text":
                lines.append(self._normalize_text(payload.get(section.field_name), section.field_name))
            else:
                lines.extend(self._render_bullets(payload.get(section.field_name), section.field_name))
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    def _render_log_entry(self, payload: dict[str, Any], timestamp: datetime) -> str:
        lines = [f"## Entry - {timestamp.isoformat()}", ""]
        for section in DAILY_LOG_SECTIONS:
            lines.append(f"### {section.heading}")
            if section.kind == "text":
                lines.append(self._normalize_text(payload.get(section.field_name), section.field_name))
            else:
                lines.extend(self._render_bullets(payload.get(section.field_name), section.field_name))
            lines.append("")
        return "\n".join(lines).rstrip()

    def _normalize_text(self, value: Any, field_name: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValidationError(f"Field '{field_name}' must be a non-empty string.")
        return value.strip()

    def _render_bullets(self, value: Any, field_name: str) -> list[str]:
        if isinstance(value, str):
            items = [value]
        elif isinstance(value, list):
            items = value
        else:
            raise ValidationError(f"Field '{field_name}' must be a string or a list of strings.")
        normalized = []
        for item in items:
            if not isinstance(item, str):
                raise ValidationError(f"Field '{field_name}' must contain only strings.")
            stripped = item.strip()
            if stripped:
                normalized.append(stripped)
        if not normalized:
            raise ValidationError(f"Field '{field_name}' must include at least one item.")
        return [f"- {item}" for item in normalized]

    def _validate_markdown_structure(self, text: str, title: str, headings: list[str]) -> None:
        if not text.startswith(f"# {title}"):
            raise ValidationError(f"expected '# {title}' header.")
        cursor = 0
        for heading in headings:
            marker = f"## {heading}\n"
            index = text.find(marker, cursor)
            if index == -1:
                raise ValidationError(f"missing section '{heading}'.")
            cursor = index + len(marker)

    def _compute_layer_checksums(self, sidecar_root: Path) -> dict[str, str]:
        checksums = {}
        for layer, spec in LAYER_SPECS.items():
            path = sidecar_root / spec.file_name
            checksums[layer] = self._checksum_text(self._read_text_utf8(path)) if path.exists() else self._checksum_text("")
        checksums["daily_logs"] = self._checksum_daily_logs(sidecar_root / "daily_logs")
        return checksums

    def _checksum_daily_logs(self, log_dir: Path) -> str:
        digest = hashlib.sha256()
        if log_dir.exists():
            for log_path in sorted(log_dir.glob("*.md")):
                digest.update(log_path.name.encode("utf-8"))
                digest.update(b"\0")
                digest.update(self._read_text_utf8(log_path).encode("utf-8"))
                digest.update(b"\0")
        return digest.hexdigest()

    def _read_json(self, path: Path) -> dict[str, Any]:
        text = self._read_text_utf8(path)
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValidationError(f"{path.name} is not valid JSON: {exc.msg}") from exc
        if not isinstance(data, dict):
            raise ValidationError(f"{path.name} must contain a JSON object.")
        return data

    def _read_text_utf8(self, path: Path) -> str:
        data = path.read_bytes()
        if data.startswith(codecs.BOM_UTF8):
            raise ValidationError(f"{path.name} must be UTF-8 without BOM.")
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValidationError(f"{path.name} must be valid UTF-8.") from exc

    def _write_json_atomic(self, path: Path, payload: dict[str, Any]) -> None:
        text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        self._write_text_atomic(path, text)

    def _write_text_atomic(self, path: Path, text: str) -> None:
        safe_path = path.resolve()
        if self.project_root != safe_path and self.project_root not in safe_path.parents:
            raise ValidationError(f"Refusing to write outside the project root: {path}")
        path.parent.mkdir(parents=True, exist_ok=True)
        normalized = text.replace("\r\n", "\n").replace("\r", "\n")
        if not normalized.endswith("\n"):
            normalized += "\n"
        with tempfile.NamedTemporaryFile(
            "wb",
            delete=False,
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
        ) as handle:
            handle.write(normalized.encode("utf-8"))
            temp_name = handle.name
        os.replace(temp_name, path)

    def _checksum_text(self, text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def _assert_revision(self, expected_revision: int, current_revision: int) -> None:
        if not isinstance(expected_revision, int) or expected_revision < 0:
            raise ValidationError("expected_revision must be a non-negative integer.")
        if expected_revision != current_revision:
            raise RevisionConflictError(
                f"Revision mismatch: expected {expected_revision}, current {current_revision}."
            )

    def _resolve_actor(self, actor: str | None) -> str:
        if actor and actor.strip():
            return actor.strip()
        env_actor = os.environ.get("PMNOTE_ACTOR")
        if env_actor and env_actor.strip():
            return env_actor.strip()
        return self.actor

    def _iso_now(self) -> str:
        return self.clock().isoformat()

    def _validate_mode(self, mode: str) -> None:
        if mode not in VISIBILITY_TO_DIR:
            raise ValidationError(f"mode must be one of: {', '.join(sorted(VISIBILITY_TO_DIR))}.")

    def _validate_versioning(self, versioning: str) -> None:
        if versioning not in SUPPORTED_VERSIONING_MODES:
            raise ValidationError(
                f"versioning must be one of: {', '.join(sorted(SUPPORTED_VERSIONING_MODES))}."
            )
