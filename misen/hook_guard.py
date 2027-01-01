"""Three-host deterministic runtime hook guard (Antigravity, Claude Code, OpenAI Codex)."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path, PureWindowsPath
from typing import Any
from urllib.parse import urlsplit

from misen import core_io, project_state

AGY_KEYS = ("toolCall", "continuationActive", "terminationReason", "hookEventName")
PROTECTED_EXACT = frozenset({"state.json", "work_spec.json", "craft_thresholds.json"})
WRITE_TOOLS = frozenset({
    "write_file", "edit_file", "write_to_file", "replace_file_content", "multi_replace_file_content",
    "write", "edit", "multiedit", "notebookedit", "apply_patch",
})
SHELL_TOOLS = frozenset({"run_command", "bash", "powershell", "shell", "exec_command"})
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

PATCH_HEADER_RE = re.compile(r"^\*\*\*\s+(?:(?:Add|Update|Delete)\s+File|Move to):\s+(.+)$", re.M)
URL_RE = re.compile(r"https?://[^\s\"'`<>|;)]+", re.I)
HTTP_CLI_RE = re.compile(
    r"(?<![A-Za-z0-9_-])(?:curl(?:\.exe)?|wget(?:\.exe)?|Invoke-WebRequest|iwr|Invoke-RestMethod|irm|"
    r"Start-BitsTransfer)(?![A-Za-z0-9_-])",
    re.I,
)
EXTERNAL_CLI_RE = re.compile(
    r"(?<![A-Za-z0-9_./\\-])(?:gh|ssh|scp|sftp|rsync|nlm)(?:\.exe)?(?=\s|$)|--backend\s+nlm\b",
    re.I,
)
OWNER_ONLY_CLI_RE = re.compile(r"\b(?:record-owner-verdict|approve-gate-a)\b")
MISEN_CLI_RE = re.compile(r"(?:\bmisen(?:\.py)?\b|-m\s+misen\b)", re.I)
SHELL_PROTECTED_WRITE_RE = re.compile(
    r"(?:>>?|\b(?:Set-Content|Add-Content|Out-File|Copy-Item|Move-Item|tee|cp|mv)\b)[^;\n]*"
    r"(?:(?<![A-Za-z0-9_-])(?:state|work_spec|craft_thresholds)\.json\b|\.holistic\.json\b)",
    re.I,
)
TRACK_B_BLOCKED_TOOL_RE = re.compile(
    r"^(?:search_web|websearch|webfetch|notebook_.*|source_add|source_sync_drive|research_.*|"
    r"studio_create|cross_notebook_query|notion-.*|gmail.*|gdrive.*)$",
    re.I,
)
TRACK_B_BLOCKED_SERVER_RE = re.compile(r"^(?:gemini-notebook-mcp|notion|notion_notion|gmail|gdrive)$", re.I)


def _is_agy(payload: dict[str, Any]) -> bool:
    return any(k in payload for k in AGY_KEYS)


def _event_name(payload: dict[str, Any], is_agy: bool) -> str:
    if is_agy:
        ev = payload.get("hookEventName")
        if isinstance(ev, str) and ev:
            return ev
        if any(k in payload for k in ("continuationActive", "terminationReason", "executionNum")):
            return "Stop"
        return "PreToolUse"
    ev = payload.get("hook_event_name")
    if isinstance(ev, str) and ev:
        return ev
    return "Stop" if "stop_hook_active" in payload else "PreToolUse"


def _allow(is_agy: bool, event: str) -> dict[str, Any]:
    if is_agy and event in ("PreToolUse", "Stop"):
        return {"decision": "allow"}
    return {}


def _deny_pre(is_agy: bool, reason: str) -> dict[str, Any]:
    if is_agy:
        return {"decision": "deny", "reason": reason}
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def _block_stop(is_agy: bool, reason: str) -> dict[str, Any]:
    if is_agy:
        return {"decision": "continue", "reason": reason}
    return {"decision": "block", "reason": reason}


def _workspace_dir(payload: dict[str, Any]) -> Path:
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        return Path(cwd)
    ws_list = payload.get("workspacePaths")
    if isinstance(ws_list, list) and ws_list and isinstance(ws_list[0], str) and ws_list[0].strip():
        return Path(ws_list[0])
    return Path.cwd()


def _session_id(payload: dict[str, Any]) -> str:
    for key in ("conversationId", "session_id", "sessionId"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            return core_io.sha256_bytes(val.strip().encode("utf-8"))[:12]
    return "default"


def _protected_hit(raw_path: str) -> str | None:
    cleaned = raw_path.strip().strip("\"'")
    if not cleaned:
        return None
    for name in (PureWindowsPath(cleaned).name, Path(cleaned).name):
        low = name.lower()
        if low in PROTECTED_EXACT or low.endswith(".holistic.json"):
            return name
    return None


def _extract_patch_paths(text: str) -> list[str]:
    return [m.group(1).strip() for m in PATCH_HEADER_RE.finditer(text) if m.group(1).strip()]


def _extract_write_paths(tool_name: str, args: Any) -> list[str]:
    paths: list[str] = []
    if isinstance(args, str):
        paths.extend(_extract_patch_paths(args))
        return paths
    if not isinstance(args, dict):
        return paths
    for key in ("Path", "TargetFile", "file_path", "path", "notebook_path"):
        val = args.get(key)
        if isinstance(val, str) and val.strip():
            paths.append(val.strip())
    for key in ("patch", "input", "command", "CommandLine", "Content", "Replacement"):
        val = args.get(key)
        if isinstance(val, str) and "*** " in val and (tool_name.lower() == "apply_patch" or key in ("patch", "input", "command", "CommandLine")):
            paths.extend(_extract_patch_paths(val))
    cmd = args.get("cmd")
    if isinstance(cmd, list):
        joined = " ".join(str(x) for x in cmd)
        if "*** " in joined:
            paths.extend(_extract_patch_paths(joined))
    return paths


def _extract_shell_command(args: Any) -> str:
    if isinstance(args, str):
        return args
    if not isinstance(args, dict):
        return ""
    for key in ("CommandLine", "command", "patch", "input"):
        val = args.get(key)
        if isinstance(val, str) and val.strip():
            return val
    cmd = args.get("cmd")
    if isinstance(cmd, list):
        return " ".join(str(x) for x in cmd)
    if isinstance(cmd, str):
        return cmd
    return ""


def _is_track_b_workspace(ws_dir: Path, extra_paths: list[str] | None = None) -> bool:
    candidates = [ws_dir]
    for raw in extra_paths or []:
        p = Path(raw)
        candidates.append(p if p.is_absolute() else (ws_dir / p))
    seen: set[Path] = set()
    for cand in candidates:
        root = project_state.find_project_root(cand)
        if root is None or root in seen:
            continue
        seen.add(root)
        try:
            meta = project_state.load_project(root)
        except ValueError:
            continue
        track = str(meta.get("release_track") or meta.get("track") or "")
        if track in ("track_b_original_unreleased", "track_b", "track_b_original"):
            return True
    return False


def _url_is_loopback(url: str) -> bool:
    try:
        parsed = urlsplit(url.rstrip(".,'\""))
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    return parsed.scheme.lower() in ("http", "https") and host in LOOPBACK_HOSTS and parsed.username is None


def _check_track_b_shell(cmd_text: str) -> str | None:
    if EXTERNAL_CLI_RE.search(cmd_text):
        return (
            "Track B (track_b_original_unreleased) workspace blocks external network/cloud CLIs "
            "(gh, ssh, scp, sftp, rsync, nlm). Keep all assets and checks local."
        )
    if HTTP_CLI_RE.search(cmd_text):
        urls = URL_RE.findall(cmd_text)
        if not urls:
            stripped = re.sub(r"\b\w+\.exe\b", "", cmd_text, flags=re.I)
            has_loopback = bool(re.search(r"\b(?:127\.0\.0\.1|localhost)\b|\[::1\]", stripped, re.I))
            has_foreign_host = bool(
                re.search(r"\b(?!(?:127\.0\.0\.1|localhost)\b)[a-z0-9-]+(?:\.[a-z0-9-]+)+(?::\d+)?(?:/|\b)", stripped, re.I)
            )
            if not has_loopback or has_foreign_host:
                return (
                    "Track B (track_b_original_unreleased) blocks external network requests. "
                    "Only explicit loopback URLs (http://127.0.0.1:PORT / localhost / [::1]) are permitted."
                )
        elif not all(_url_is_loopback(u) for u in urls):
            bad = next(u for u in urls if not _url_is_loopback(u))
            return (
                f"Track B (track_b_original_unreleased) blocks non-loopback egress ({bad}). "
                "Only local loopback endpoints (127.0.0.1, localhost, [::1], e.g. ComfyUI :8188) are allowed."
            )
    return None


def _check_track_b_tool(tool_name: str, args: Any) -> str | None:
    server = ""
    effective = tool_name
    if tool_name == "call_mcp_tool" and isinstance(args, dict):
        server = str(args.get("ServerName") or "")
        effective = str(args.get("ToolName") or "")
    elif tool_name.startswith("mcp__"):
        parts = tool_name.split("__", 2)
        if len(parts) == 3:
            server, effective = parts[1], parts[2]
    if TRACK_B_BLOCKED_SERVER_RE.match(server) or TRACK_B_BLOCKED_TOOL_RE.match(effective):
        return (
            f"Track B (track_b_original_unreleased) blocks external web/cloud tool '{effective or tool_name}'. "
            "Unreleased original material must stay 100% local."
        )
    return None


def _protected_remediation(filename: str) -> str:
    low = filename.lower()
    if low == "state.json":
        return "Direct edits to state.json are blocked. Use `misen project approve --project <dir> --beat <id> --kind prose|visual --file <path>`."
    if low == "work_spec.json":
        return "Direct edits to work_spec.json are blocked. Edit crack_package.json/scene_cards.json and run `misen crack export-work-spec` or `misen crack compile-direct`."
    if low == "craft_thresholds.json":
        return "Direct edits to craft_thresholds.json are blocked. Calibrate via `misen prose calibrate` with owner confirmation."
    return "Direct agent edits to *.holistic.json are blocked. Only the human owner may record a signed verdict via `misen scene record-owner-verdict`."


def _load_hook_state(mdir: Path) -> dict[str, Any]:
    path = mdir / project_state.HOOK_STATE_FILE
    if not path.is_file():
        return {"dirty": {}, "circuit_breaker": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {"dirty": {}, "circuit_breaker": []}
    if not isinstance(data, dict):
        return {"dirty": {}, "circuit_breaker": []}
    data.setdefault("dirty", {})
    data.setdefault("circuit_breaker", [])
    return data


def _save_hook_state(mdir: Path, data: dict[str, Any]) -> None:
    cb = data.get("circuit_breaker")
    if isinstance(cb, list) and len(cb) > 128:
        data["circuit_breaker"] = cb[-128:]
    core_io.atomic_write_json(mdir / project_state.HOOK_STATE_FILE, data)


def _record_dirty_write(ws_dir: Path, session_id: str, raw_paths: list[str]) -> None:
    for raw in raw_paths:
        cand = Path(raw) if Path(raw).is_absolute() else (ws_dir / raw)
        root = project_state.find_project_root(cand)
        if root is None:
            continue
        try:
            resolved = cand.resolve()
            rel = resolved.relative_to(root.resolve()).as_posix()
        except ValueError:
            continue
        if rel.startswith(".misen/") or rel in (".misen.json", "state.json"):
            continue
        mdir = project_state.ensure_misen_dir(root, allow_create=True)
        if mdir is None:
            continue
        hstate = _load_hook_state(mdir)
        dirty = hstate["dirty"].setdefault(session_id, [])
        if rel not in dirty:
            dirty.append(rel)
            _save_hook_state(mdir, hstate)


def _handle_pre_tool_use(payload: dict[str, Any], is_agy: bool) -> dict[str, Any]:
    if is_agy:
        tc = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
        tool_name = str(tc.get("name") or "")
        args = tc.get("args")
    else:
        tool_name = str(payload.get("tool_name") or "")
        args = payload.get("tool_input")

    ws_dir = _workspace_dir(payload)
    low_tool = tool_name.lower()

    write_paths: list[str] = []
    if low_tool in WRITE_TOOLS:
        write_paths = _extract_write_paths(tool_name, args)
        for p in write_paths:
            hit = _protected_hit(p)
            if hit:
                return _deny_pre(is_agy, _protected_remediation(hit))

    if low_tool in SHELL_TOOLS:
        cmd_text = _extract_shell_command(args)
        for p in _extract_patch_paths(cmd_text):
            hit = _protected_hit(p)
            if hit:
                return _deny_pre(is_agy, _protected_remediation(hit))
        if OWNER_ONLY_CLI_RE.search(cmd_text):
            return _deny_pre(
                is_agy,
                "Owner-only confirmation commands (`record-owner-verdict`, `approve-gate-a`) cannot be run by an agent.",
            )
        if SHELL_PROTECTED_WRITE_RE.search(cmd_text) and not MISEN_CLI_RE.search(cmd_text):
            return _deny_pre(
                is_agy,
                "Shell redirection/overwrite targeting protected misen state/verdict JSON files is blocked; use the `misen` CLI.",
            )
        if _is_track_b_workspace(ws_dir):
            egress_err = _check_track_b_shell(cmd_text)
            if egress_err:
                return _deny_pre(is_agy, egress_err)

    if _is_track_b_workspace(ws_dir, write_paths):
        tool_err = _check_track_b_tool(tool_name, args)
        if tool_err:
            return _deny_pre(is_agy, tool_err)

    if write_paths:
        _record_dirty_write(ws_dir, _session_id(payload), write_paths)

    return _allow(is_agy, "PreToolUse")


def _handle_stop(payload: dict[str, Any], is_agy: bool) -> dict[str, Any]:
    if payload.get("continuationActive") is True or bool(payload.get("stop_hook_active")):
        return _allow(is_agy, "Stop")
    term = payload.get("terminationReason")
    if term and term != "NO_TOOL_CALL":
        return _allow(is_agy, "Stop")

    ws_dir = _workspace_dir(payload)
    root = project_state.find_project_root(ws_dir)
    if root is None:
        return _allow(is_agy, "Stop")

    try:
        state = project_state.load_state(root)
    except ValueError as exc:
        drifted = [f"state.json invalid: {exc}"]
        beats: dict[str, Any] = {}
    else:
        drifted = []
        beats = state.get("beats") if isinstance(state.get("beats"), dict) else {}

    tracked_by_path: dict[str, tuple[str, str]] = {}
    for bid, entry in sorted(beats.items()):
        if not isinstance(entry, dict):
            continue
        rel_path = entry.get("path")
        expected_sha = entry.get("sha256")
        if not isinstance(rel_path, str) or not isinstance(expected_sha, str):
            drifted.append(f"{bid}: malformed state entry")
            continue
        tracked_by_path[rel_path] = (bid, expected_sha)
        try:
            target = core_io.safe_resolve_under(root, rel_path, f"beats[{bid}].path")
        except ValueError:
            drifted.append(f"{bid}: invalid path {rel_path}")
            continue
        if not target.is_file():
            drifted.append(f"{bid} ({rel_path}): file missing")
        elif core_io.sha256_file(target) != expected_sha:
            drifted.append(f"{bid} ({rel_path}): SHA-256 differs from state.json")

    session_id = _session_id(payload)
    mdir = project_state.ensure_misen_dir(root, allow_create=False)
    hstate = _load_hook_state(mdir) if mdir is not None else {"dirty": {}, "circuit_breaker": []}
    for rel in hstate.get("dirty", {}).get(session_id, []):
        if rel.startswith(("drafts/", "scenes/", "beats/")) and rel not in tracked_by_path:
            if (root / rel).is_file():
                drifted.append(f"{rel}: edited in this session without state.json SHA-256 record")

    if not drifted:
        return _allow(is_agy, "Stop")

    sig = core_io.sha256_bytes("|".join(sorted(drifted)).encode("utf-8"))[:12]
    cb_key = f"{session_id}:{sig}"
    if cb_key in hstate.get("circuit_breaker", []):
        return _allow(is_agy, "Stop")

    mdir_write = project_state.ensure_misen_dir(root, allow_create=True)
    if mdir_write is not None:
        hstate_write = _load_hook_state(mdir_write)
        hstate_write.setdefault("circuit_breaker", []).append(cb_key)
        _save_hook_state(mdir_write, hstate_write)

    summary = "; ".join(drifted[:3])
    return _block_stop(
        is_agy,
        f"Unverified misen beat state ({summary}). Run `misen prose` / `misen scene qa` and update `state.json` via `misen project approve` before finishing.",
    )


def evaluate_hook(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    is_agy = _is_agy(payload)
    event = _event_name(payload, is_agy)
    if os.environ.get("MISEN_DISABLE_HOOKS") == "1":
        return _allow(is_agy, event)
    if event == "PreToolUse":
        return _handle_pre_tool_use(payload, is_agy)
    if event == "Stop":
        return _handle_stop(payload, is_agy)
    return _allow(is_agy, event)
