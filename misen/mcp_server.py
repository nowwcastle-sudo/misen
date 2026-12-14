"""Read-only MCP server over stdio (JSON-RPC 2.0, one JSON message per line).

It exposes four inspection tools and nothing that writes, judges or releases:
``rig_doctor``, ``protocol_show``, ``ledger_status`` and ``plane1_lint``.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, TextIO

from misen import __version__

SERVER_NAME = "misen"
PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")

PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS, INTERNAL_ERROR = -32700, -32600, -32601, -32602, -32603


class ToolError(Exception):
    """A tool call that failed in a way the model can read and act on."""


def _tool_rig_doctor(arguments: dict[str, Any]) -> Any:
    from misen import rig

    return rig.doctor()


def _tool_protocol_show(arguments: dict[str, Any]) -> Any:
    from misen import protocol

    try:
        return protocol.role_info(arguments["role"])
    except ValueError as exc:
        raise ToolError(str(exc)) from exc


def _tool_ledger_status(arguments: dict[str, Any]) -> Any:
    from misen import gate, rig

    try:
        return gate.ledger_status(arguments["project_dir"])
    except (gate.GateError, rig.RigError, OSError) as exc:
        raise ToolError(str(exc)) from exc


def _tool_plane1_lint(arguments: dict[str, Any]) -> Any:
    from misen import gate, rig

    path = Path(arguments["path"])
    if not path.is_file():
        raise ToolError(f"file not found: {path}")
    contract = arguments.get("contract") or {}
    try:
        return gate.run_plane1(arguments["kind"], path, contract)
    except (gate.GateError, rig.RigError, ValueError, ImportError, OSError) as exc:
        raise ToolError(f"{type(exc).__name__}: {exc}") from exc


def _schema(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


def _tools() -> dict[str, dict[str, Any]]:
    from misen.protocol import ROLES

    return {
        "rig_doctor": {
            "description": "Check the merged Ring 0 and Ring 1 configuration: tool paths, template registry, "
                           "rights policy layers and Notion protection.",
            "inputSchema": _schema({}, []),
            "handler": _tool_rig_doctor,
        },
        "protocol_show": {
            "description": "Return the protocol document of one misen role.",
            "inputSchema": _schema({"role": {"type": "string", "enum": list(ROLES)}}, ["role"]),
            "handler": _tool_protocol_show,
        },
        "ledger_status": {
            "description": "Summarize a project's gate ledger: hash chain, beats, attempts, verdicts and approved "
                           "objects. Never creates or changes anything.",
            "inputSchema": _schema({"project_dir": {"type": "string", "description": "folder with misen_project.json"}},
                                   ["project_dir"]),
            "handler": _tool_ledger_status,
        },
        "plane1_lint": {
            "description": "Run the deterministic Plane 1 sieve on a file without freezing or submitting it.",
            "inputSchema": _schema({
                "path": {"type": "string", "description": "manuscript or image file"},
                "kind": {"type": "string", "enum": ["prose", "visual"]},
                "contract": {"type": "object", "description": "beat contract fields used by the sieve"},
            }, ["path", "kind"]),
            "handler": _tool_plane1_lint,
        },
    }


TOOLS = _tools()
TOOL_NAMES = tuple(TOOLS)


def _listing() -> list[dict[str, Any]]:
    return [{"name": name, "description": spec["description"], "inputSchema": spec["inputSchema"],
             "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True,
                             "openWorldHint": False}}
            for name, spec in TOOLS.items()]


def _check_arguments(schema: dict[str, Any], arguments: Any) -> str | None:
    from misen.rig import validate_schema

    errors = validate_schema(arguments, schema)
    return "; ".join(errors) if errors else None


def _call_tool(params: dict[str, Any]) -> dict[str, Any]:
    name = params.get("name")
    spec = TOOLS.get(name) if isinstance(name, str) else None
    if spec is None:
        raise _RpcError(INVALID_PARAMS, f"unknown tool {name!r}; tools: {', '.join(TOOL_NAMES)}")
    arguments = params.get("arguments")
    arguments = {} if arguments is None else arguments
    problem = _check_arguments(spec["inputSchema"], arguments)
    if problem:
        raise _RpcError(INVALID_PARAMS, problem)
    try:
        payload = spec["handler"](arguments)
        is_error = False
    except ToolError as exc:
        payload, is_error = {"error": str(exc)}, True
    return {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, default=str, indent=2)}],
            "isError": is_error}


class _RpcError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _initialize(params: dict[str, Any]) -> dict[str, Any]:
    requested = params.get("protocolVersion")
    version = requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
    return {"protocolVersion": version, "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": __version__},
            "instructions": "Read-only inspection tools for misen. Judging, submitting and releasing stay in the "
                            "misen command line."}


METHODS: dict[str, Callable[[dict[str, Any]], Any]] = {
    "initialize": _initialize,
    "ping": lambda params: {},
    "tools/list": lambda params: {"tools": _listing()},
    "tools/call": _call_tool,
}


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def handle_message(message: Any) -> dict[str, Any] | None:
    """Return the response for one JSON-RPC request, or None for a notification."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return _error(message.get("id") if isinstance(message, dict) else None, INVALID_REQUEST, "invalid request")
    is_notification = "id" not in message
    request_id = message.get("id")
    if is_notification:
        return None
    handler = METHODS.get(message["method"])
    if handler is None:
        return _error(request_id, METHOD_NOT_FOUND, f"method not found: {message['method']}")
    params = message.get("params") or {}
    if not isinstance(params, dict):
        return _error(request_id, INVALID_PARAMS, "params must be an object")
    try:
        return {"jsonrpc": "2.0", "id": request_id, "result": handler(params)}
    except _RpcError as exc:
        return _error(request_id, exc.code, exc.message)
    except Exception as exc:  # a tool bug must not end the session
        return _error(request_id, INTERNAL_ERROR, f"{type(exc).__name__}: {exc}")


def handle_line(line: str) -> str | None:
    """Process one line of input and return the line to write back, if any."""
    line = line.strip()
    if not line:
        return None
    try:
        message = json.loads(line)
    except ValueError:
        return json.dumps(_error(None, PARSE_ERROR, "parse error"))
    if isinstance(message, list):
        responses = [r for r in (handle_message(item) for item in message) if r is not None]
        return json.dumps(responses) if responses else None
    response = handle_message(message)
    return json.dumps(response) if response is not None else None


def serve(stdin: TextIO | None = None, stdout: TextIO | None = None) -> int:
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    if hasattr(stdin, "reconfigure"):
        stdin.reconfigure(encoding="utf-8")
    for line in stdin:
        reply = handle_line(line)
        if reply is not None:
            stdout.write(reply + "\n")
            stdout.flush()
    return 0


def _cmd_serve(args) -> int:
    return serve()


def register(cli) -> None:
    group = cli.group("mcp", "Read-only MCP server")
    parser = group.add_parser("serve", help="serve the read-only tools over stdio",
                              description="Serve rig_doctor, protocol_show, ledger_status and plane1_lint over stdio.")
    parser.set_defaults(func=_cmd_serve)
