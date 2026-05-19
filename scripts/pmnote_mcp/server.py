"""Minimal STDIO MCP server for PMNote."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from . import PMNOTE_VERSION
from .errors import NotInitializedError, PmnoteError, RevisionConflictError, ValidationError
from .service import PmnoteService

JSON = dict[str, Any]

TOOL_DEFINITIONS = [
    {
        "name": "pmnote_init",
        "description": "Initialize the repo-local PMNote sidecar directory and state files.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mode": {
                    "type": "string",
                    "enum": ["hidden", "visible"],
                    "description": "Choose '.pmnote' for hidden mode or 'pmnote' for visible mode.",
                },
                "versioning": {
                    "type": "string",
                    "enum": ["tracked"],
                    "description": "Versioning mode for the sidecar. V1 supports only 'tracked'.",
                },
                "actor": {
                    "type": "string",
                    "description": "Optional actor name stored in state.json.",
                },
            },
            "required": ["mode", "versioning"],
            "additionalProperties": False,
        },
    },
    {
        "name": "pmnote_resume",
        "description": "Load PMNote continuity with stable background, current state, update protocol, and recent daily logs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "log_window": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 30,
                    "description": "How many recent daily log files to include.",
                }
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "pmnote_update_layer",
        "description": "Update one structured PMNote layer using an optimistic revision token.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "layer": {
                    "type": "string",
                    "enum": ["senior_background", "ongoing_process", "update_protocol"],
                },
                "expected_revision": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "The current global revision from pmnote_resume or a previous write.",
                },
                "payload": {
                    "type": "object",
                    "description": "Structured JSON payload for the selected layer.",
                },
                "actor": {
                    "type": "string",
                    "description": "Optional actor name stored in state.json.",
                },
            },
            "required": ["layer", "expected_revision", "payload"],
            "additionalProperties": False,
        },
    },
    {
        "name": "pmnote_append_log",
        "description": "Append a structured milestone-style entry to today's PMNote daily log file.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "expected_revision": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "The current global revision from pmnote_resume or a previous write.",
                },
                "payload": {
                    "type": "object",
                    "description": "Structured JSON payload for a daily log entry.",
                },
                "actor": {
                    "type": "string",
                    "description": "Optional actor name stored in state.json.",
                },
            },
            "required": ["expected_revision", "payload"],
            "additionalProperties": False,
        },
    },
    {
        "name": "pmnote_validate",
        "description": "Validate PMNote structure, UTF-8 encoding, revisions, checksums, and required headings.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
]


@dataclass
class JsonRpcError(Exception):
    code: int
    message: str
    data: Any = None


class MCPServer:
    """A small MCP server that exposes PMNote tools over STDIO."""

    def __init__(self, service: PmnoteService) -> None:
        self.service = service

    def serve_forever(self) -> None:
        while True:
            message = self._read_message()
            if message is None:
                return
            if "method" not in message:
                continue
            method = message["method"]
            request_id = message.get("id")
            try:
                if request_id is None:
                    if method == "exit":
                        return
                    self._handle_notification(method, message.get("params", {}))
                    continue
                result = self._handle_request(method, message.get("params", {}))
                self._write_message({"jsonrpc": "2.0", "id": request_id, "result": result})
            except JsonRpcError as exc:
                self._write_message(
                    {
                        "jsonrpc": "2.0",
                        "id": request_id,
                        "error": {
                            "code": exc.code,
                            "message": exc.message,
                            "data": exc.data,
                        },
                    }
                )

    def _handle_notification(self, method: str, params: JSON) -> None:
        if method in {"notifications/initialized", "initialized", "$/cancelRequest"}:
            return

    def _handle_request(self, method: str, params: JSON) -> JSON:
        if method == "initialize":
            protocol_version = params.get("protocolVersion", "2024-11-05")
            return {
                "protocolVersion": protocol_version,
                "capabilities": {
                    "tools": {
                        "listChanged": False,
                    }
                },
                "serverInfo": {
                    "name": "pmnote",
                    "version": PMNOTE_VERSION,
                },
            }
        if method == "ping":
            return {}
        if method == "shutdown":
            return {}
        if method == "tools/list":
            return {"tools": TOOL_DEFINITIONS}
        if method == "tools/call":
            return self._call_tool(params)
        raise JsonRpcError(code=-32601, message=f"Method not found: {method}")

    def _call_tool(self, params: JSON) -> JSON:
        name = params.get("name")
        if not isinstance(name, str):
            raise JsonRpcError(code=-32602, message="tools/call requires a string 'name'.")
        arguments = params.get("arguments", {})
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            raise JsonRpcError(code=-32602, message="tools/call 'arguments' must be an object.")

        handlers: dict[str, Callable[[JSON], JSON]] = {
            "pmnote_init": self._tool_init,
            "pmnote_resume": self._tool_resume,
            "pmnote_update_layer": self._tool_update_layer,
            "pmnote_append_log": self._tool_append_log,
            "pmnote_validate": self._tool_validate,
        }
        if name not in handlers:
            raise JsonRpcError(code=-32602, message=f"Unknown tool: {name}")

        try:
            payload = handlers[name](arguments)
            return self._tool_success(payload)
        except (NotInitializedError, RevisionConflictError, ValidationError, PmnoteError) as exc:
            return self._tool_failure(str(exc), type(exc).__name__)

    def _tool_init(self, arguments: JSON) -> JSON:
        return self.service.init(
            mode=arguments["mode"],
            versioning=arguments["versioning"],
            actor=arguments.get("actor"),
        )

    def _tool_resume(self, arguments: JSON) -> JSON:
        return self.service.resume(log_window=arguments.get("log_window", 3))

    def _tool_update_layer(self, arguments: JSON) -> JSON:
        return self.service.update_layer(
            layer=arguments["layer"],
            expected_revision=arguments["expected_revision"],
            payload=arguments["payload"],
            actor=arguments.get("actor"),
        )

    def _tool_append_log(self, arguments: JSON) -> JSON:
        return self.service.append_log(
            expected_revision=arguments["expected_revision"],
            payload=arguments["payload"],
            actor=arguments.get("actor"),
        )

    def _tool_validate(self, arguments: JSON) -> JSON:
        if arguments:
            raise ValidationError("pmnote_validate does not accept any arguments.")
        return self.service.validate()

    def _tool_success(self, payload: JSON) -> JSON:
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        return {
            "content": [
                {
                    "type": "text",
                    "text": text,
                }
            ],
            "structuredContent": payload,
            "isError": False,
        }

    def _tool_failure(self, message: str, error_type: str) -> JSON:
        payload = {
            "error": error_type,
            "message": message,
        }
        return {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(payload, ensure_ascii=False, indent=2),
                }
            ],
            "structuredContent": payload,
            "isError": True,
        }

    def _read_message(self) -> JSON | None:
        headers: dict[str, str] = {}
        while True:
            line = sys.stdin.buffer.readline()
            if not line:
                return None
            if line in {b"\r\n", b"\n"}:
                break
            key, separator, value = line.decode("ascii").partition(":")
            if not separator:
                raise JsonRpcError(code=-32700, message="Malformed message header.")
            headers[key.strip().lower()] = value.strip()
        content_length = headers.get("content-length")
        if content_length is None:
            raise JsonRpcError(code=-32700, message="Missing Content-Length header.")
        try:
            length = int(content_length)
        except ValueError as exc:
            raise JsonRpcError(code=-32700, message="Invalid Content-Length header.") from exc
        body = sys.stdin.buffer.read(length)
        if len(body) != length:
            return None
        try:
            message = json.loads(body.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise JsonRpcError(code=-32700, message=f"Invalid JSON payload: {exc.msg}") from exc
        if not isinstance(message, dict):
            raise JsonRpcError(code=-32700, message="JSON-RPC payload must be an object.")
        return message

    def _write_message(self, payload: JSON) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        header = f"Content-Length: {len(body)}\r\n\r\n".encode("ascii")
        sys.stdout.buffer.write(header)
        sys.stdout.buffer.write(body)
        sys.stdout.buffer.flush()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run the PMNote STDIO MCP server."
    )
    parser.add_argument(
        "--project-root",
        help="Optional project root. Defaults to PMNOTE_PROJECT_ROOT, then the current working directory.",
    )
    parser.add_argument(
        "--actor",
        help="Optional actor name stored in PMNote state updates.",
    )
    args = parser.parse_args()

    service = PmnoteService(
        project_root=Path(args.project_root).expanduser().resolve() if args.project_root else None,
        actor=args.actor or "pmnote-mcp",
    )
    server = MCPServer(service)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
