"""Three-host deterministic runtime hook guard (Antigravity, Claude Code, OpenAI Codex)."""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path, PureWindowsPath
from typing import Any
from urllib.parse import urlsplit

from misen import core_io, project_state

AGY_KEYS = ("toolCall", "continuationActive", "terminationReason", "hookEventName")
PROTECTED_ROOT_FILES = frozenset({"state.json", "work_spec.json", "craft_thresholds.json"})
PROTECTED_MISEN_FILES = frozenset({"owner_verdict.key", "hook_state.json", "turn_receipt.json"})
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
NET_SCRIPT_RE = re.compile(
    r"\b(?:Net\.WebClient|System\.Net\.Http|HttpClient|urllib\.request|http\.client|requests\."
    r"(?:get|post|put|patch|delete|head|request)|httpx\.|aiohttp\.|fetch\s*\()",
    re.I,
)
EXTERNAL_CLI_RE = re.compile(
    r"(?<![A-Za-z0-9_./\\-])(?:gh|ssh|scp|sftp|rsync|nlm)(?:\.exe)?(?=\s|$)|--backend\s+nlm\b",
    re.I,
)
LOCAL_EXT_RE = re.compile(
    r"\b[\w.-]+\.(?:exe|py|mjs|cjs|js|ts|tsx|jsx|json|jsonl|md|txt|png|jpg|jpeg|webp|html|css|toml|yaml|yml|whl|lock|cfg|ini|sh|ps1|bat|cmd)\b",
    re.I,
)
FOREIGN_HOST_RE = re.compile(
    r"(?<![A-Za-z0-9_./\\@-])(?!(?:127\.0\.0\.1|localhost)\b)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
    r"(?:com|net|org|io|ai|dev|app|co|kr|jp|gg|xyz|me|info|biz|edu|gov|cloud|tech|site|online|example)(?::\d+)?(?=/|\s|$|[\"'])",
    re.I,
)
OWNER_ONLY_CLI_RE = re.compile(r"(?<![A-Za-z0-9_-])(?:record-owner-verdict|approve-gate-a)(?![A-Za-z0-9_-])")
MISEN_CLI_RE = re.compile(r"(?:(?:^|[\s\"'/\\])misen(?:\.py)?(?=\s|[\"']|$)|-m\s+misen\b)", re.I)
SEARCH_OR_VCS_CMD_RE = re.compile(
    r"^\s*(?:rg|grep|egrep|fgrep|ag|ack|findstr|Select-String|echo|printf|Write-Output|Write-Host|"
    r"git\s+(?:log|grep|diff|show|status|branch|rev-parse))\b",
    re.I,
)
READONLY_SHELL_RE = re.compile(
    r"^\s*(?:rg|grep|egrep|fgrep|findstr|Select-String|ls|dir|cat|type|head|tail|Get-Content|Get-ChildItem|"
    r"Get-Item|Test-Path|pwd|Get-Location|whoami|echo|printf|git\s+(?:status|diff|log|show|rev-parse|branch)|"
    r"(?:python(?:\.exe)?\s+(?:-[BS]\s+)*-m\s+pytest|pytest)\b)",
    re.I,
)
REDIRECT_TARGET_RE = re.compile(r"(?:^|[\s;|&])(?:[12]?>>?)\s*(\"[^\"]+\"|'[^']+'|[^\s;|&<>]+)")
SHELL_WRITE_VERB_RE = re.compile(
    r"\b(?:Set-Content|Add-Content|Out-File|Copy-Item|Move-Item|Remove-Item|sc|ac|cp|mv|rm|del|tee|"
    r"python(?:\d+(?:\.\d+)*)?(?:\.exe)?|py(?:\.exe)?|node(?:\.exe)?|pwsh(?:\.exe)?|powershell(?:\.exe)?)\b",
    re.I,
)
PROTECTED_TOKEN_RE = re.compile(
    r"(?:\"([^\"]*(?:state\.json|work_spec\.json|craft_thresholds\.json|owner_verdict\.key|hook_state\.json|"
    r"turn_receipt\.json|\.holistic\.json))\"|'([^']*(?:state\.json|work_spec\.json|craft_thresholds\.json|"
    r"owner_verdict\.key|hook_state\.json|turn_receipt\.json|\.holistic\.json))'|([^\s\"'();,<>|&]*(?:state\.json|"
    r"work_spec\.json|craft_thresholds\.json|owner_verdict\.key|hook_state\.json|turn_receipt\.json|\.holistic\.json)))",
    re.I,
)
TRACK_B_BLOCKED_TOOL_RE = re.compile(
    r"^(?:search_web|websearch|webfetch|notebook_.*|source_add|source_sync_drive|research_.*|"
    r"studio_create|cross_notebook_query|notion-.*|gmail.*|gdrive.*)$",
    re.I,
)
TRACK_B_BLOCKED_SERVER_RE = re.compile(
    r"^(?:plugin_[^_]+_)?(?:gemini-notebook-mcp|notion|notion_notion|gmail|gdrive)$",
    re.I,
)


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


def _strip_shell_comments(cmd_text: str) -> str:
    out_lines: list[str] = []
    for line in cmd_text.splitlines():
        in_s = in_d = escaped = False
        cut = len(line)
        for idx, ch in enumerate(line):
            if escaped:
                escaped = False
                continue
            if ch == "\\" and in_d:
                escaped = True
                continue
            if ch == "'" and not in_d:
                in_s = not in_s
            elif ch == '"' and not in_s:
                in_d = not in_d
            elif ch == "#" and not in_s and not in_d and (idx == 0 or line[idx - 1].isspace()):
                cut = idx
                break
        out_lines.append(line[:cut])
    return "\n".join(out_lines)


def _split_shell_subcommands(uncommented: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    in_s = in_d = escaped = False
    i, n = 0, len(uncommented)
    while i < n:
        ch = uncommented[i]
        if escaped:
            buf.append(ch)
            escaped = False
            i += 1
            continue
        if ch == "\\" and in_d:
            buf.append(ch)
            escaped = True
            i += 1
            continue
        if ch == "'" and not in_d:
            in_s = not in_s
            buf.append(ch)
            i += 1
        elif ch == '"' and not in_s:
            in_d = not in_d
            buf.append(ch)
            i += 1
        elif not in_s and not in_d and ch in "\n;|":
            if ch == "|" and i + 1 < n and uncommented[i + 1] == "|":
                i += 1
            if sub := "".join(buf).strip():
                parts.append(sub)
            buf = []
            i += 1
        elif not in_s and not in_d and ch == "&" and i + 1 < n and uncommented[i + 1] == "&":
            if sub := "".join(buf).strip():
                parts.append(sub)
            buf = []
            i += 2
        else:
            buf.append(ch)
            i += 1
    if sub := "".join(buf).strip():
        parts.append(sub)
    return parts


def _resolve_candidate(raw_path: str, ws_dir: Path) -> Path | None:
    cleaned = raw_path.strip().strip("\"'")
    if not cleaned:
        return None
    p = Path(cleaned)
    is_abs = p.is_absolute() or bool(PureWindowsPath(cleaned).drive)
    return p if is_abs else (ws_dir / p)


def _protected_hit(raw_path: str, ws_dir: Path) -> str | None:
    cand = _resolve_candidate(raw_path, ws_dir)
    if cand is None:
        return None
    root = project_state.find_project_root(cand, max_up=8)
    if root is None:
        return None
    try:
        rel_posix = cand.resolve(strict=False).relative_to(root.resolve(strict=False)).as_posix()
    except ValueError:
        return None
    low_rel = rel_posix.lower()
    base_name = PureWindowsPath(rel_posix).name
    low_name = base_name.lower()
    if low_rel in PROTECTED_ROOT_FILES:
        return base_name
    if low_rel.startswith(".misen/") and low_name in PROTECTED_MISEN_FILES:
        return base_name
    if low_name.endswith(".holistic.json"):
        return base_name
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
        if (c := _resolve_candidate(raw, ws_dir)) is not None:
            candidates.append(c)
    seen: set[Path] = set()
    for cand in candidates:
        root = project_state.find_project_root(cand, max_up=8)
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
    uncommented = _strip_shell_comments(cmd_text)
    if EXTERNAL_CLI_RE.search(uncommented):
        return (
            "Track B (track_b_original_unreleased) workspace blocks external network/cloud CLIs "
            "(gh, ssh, scp, sftp, rsync, nlm). Keep all assets and checks local."
        )
    urls = URL_RE.findall(uncommented)
    for u in urls:
        if not _url_is_loopback(u):
            return (
                f"Track B (track_b_original_unreleased) blocks non-loopback egress ({u}). "
                "Only local loopback endpoints (127.0.0.1, localhost, [::1], e.g. ComfyUI :8188) are allowed."
            )
    has_http_cli = bool(HTTP_CLI_RE.search(uncommented))
    has_net_script = bool(NET_SCRIPT_RE.search(uncommented))
    if has_http_cli or has_net_script:
        stripped = URL_RE.sub(" ", uncommented)
        stripped = LOCAL_EXT_RE.sub(" ", stripped)
        has_foreign_host = bool(FOREIGN_HOST_RE.search(stripped))
        has_loopback = bool(urls) or bool(re.search(r"\b(?:127\.0\.0\.1|localhost)\b|\[::1\]", stripped, re.I))
        if has_foreign_host or (has_http_cli and not has_loopback):
            return (
                "Track B (track_b_original_unreleased) blocks external network requests. "
                "Only explicit loopback URLs (http://127.0.0.1:PORT / localhost / [::1]) are permitted."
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
    if low in PROTECTED_MISEN_FILES:
        return f"Direct edits to .misen/{filename} are blocked; internal verification keys and receipts are managed exclusively by misen."
    return "Direct agent edits to *.holistic.json are blocked. Only the human owner may record a signed verdict via `misen scene record-owner-verdict`."


def _temp_hook_state_path() -> Path:
    return Path(tempfile.gettempdir()) / "misen-hook-sessions.json"


def _session_root_key(session_id: str, root: Path) -> str:
    rhash = core_io.sha256_bytes(os.path.normcase(str(root.resolve(strict=False))).encode("utf-8"))[:12]
    return f"{session_id}:{rhash}"


def _load_hook_state() -> dict[str, Any]:
    path = _temp_hook_state_path()
    if not path.is_file():
        return {"touched": [], "dirty": {}, "circuit_breaker": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {"touched": [], "dirty": {}, "circuit_breaker": []}
    if not isinstance(data, dict):
        return {"touched": [], "dirty": {}, "circuit_breaker": []}
    if not isinstance(data.get("touched"), list):
        data["touched"] = []
    if not isinstance(data.get("dirty"), dict):
        data["dirty"] = {}
    if not isinstance(data.get("circuit_breaker"), list):
        data["circuit_breaker"] = []
    return data


def _save_hook_state(data: dict[str, Any]) -> None:
    for list_key in ("touched", "circuit_breaker"):
        items = data.get(list_key)
        if isinstance(items, list) and len(items) > 256:
            data[list_key] = items[-256:]
    dirty = data.get("dirty")
    if isinstance(dirty, dict) and len(dirty) > 128:
        keep_keys = list(dirty.keys())[-128:]
        data["dirty"] = {k: dirty[k] for k in keep_keys}
    try:
        core_io.atomic_write_json(_temp_hook_state_path(), data)
    except OSError:
        pass


def _record_session_mutation(ws_dir: Path, session_id: str, raw_paths: list[str], *, shell_mutated: bool = False) -> None:
    hstate = _load_hook_state()
    changed = False
    if shell_mutated and (ws_root := project_state.find_project_root(ws_dir, max_up=8)) is not None:
        skey = _session_root_key(session_id, ws_root)
        if skey not in hstate["touched"]:
            hstate["touched"].append(skey)
            changed = True
    for raw in raw_paths:
        cand = _resolve_candidate(raw, ws_dir)
        if cand is None:
            continue
        root = project_state.find_project_root(cand, max_up=8)
        if root is None:
            continue
        try:
            rel = cand.resolve(strict=False).relative_to(root.resolve(strict=False)).as_posix()
        except ValueError:
            continue
        skey = _session_root_key(session_id, root)
        if skey not in hstate["touched"]:
            hstate["touched"].append(skey)
            changed = True
        if rel.startswith(".misen/") or rel in (".misen.json", "state.json"):
            continue
        dirty = hstate["dirty"].setdefault(skey, [])
        if rel not in dirty:
            dirty.append(rel)
            changed = True
    if changed:
        _save_hook_state(hstate)


def _check_shell_subcommands(cmd_text: str, ws_dir: Path) -> tuple[str | None, bool]:
    uncommented = _strip_shell_comments(cmd_text)
    subcommands = _split_shell_subcommands(uncommented)
    mutated = False
    for sub in subcommands:
        if not READONLY_SHELL_RE.search(sub):
            mutated = True
        if not SEARCH_OR_VCS_CMD_RE.search(sub) and MISEN_CLI_RE.search(sub) and OWNER_ONLY_CLI_RE.search(sub):
            return (
                "Owner-only confirmation commands (`record-owner-verdict`, `approve-gate-a`) cannot be run by an agent.",
                mutated,
            )
        for redir_match in REDIRECT_TARGET_RE.finditer(sub):
            hit = _protected_hit(redir_match.group(1), ws_dir)
            if hit:
                return (_protected_remediation(hit), mutated)
        if SHELL_WRITE_VERB_RE.search(sub) and not MISEN_CLI_RE.search(sub):
            for tok_match in PROTECTED_TOKEN_RE.finditer(sub):
                tok = next((g for g in tok_match.groups() if g), "")
                hit = _protected_hit(tok, ws_dir)
                if hit:
                    return (_protected_remediation(hit), mutated)
    return None, mutated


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
            hit = _protected_hit(p, ws_dir)
            if hit:
                return _deny_pre(is_agy, _protected_remediation(hit))

    shell_mutated = False
    if low_tool in SHELL_TOOLS:
        cmd_text = _extract_shell_command(args)
        for p in _extract_patch_paths(cmd_text):
            hit = _protected_hit(p, ws_dir)
            if hit:
                return _deny_pre(is_agy, _protected_remediation(hit))
        shell_err, shell_mutated = _check_shell_subcommands(cmd_text, ws_dir)
        if shell_err:
            return _deny_pre(is_agy, shell_err)
        if _is_track_b_workspace(ws_dir):
            egress_err = _check_track_b_shell(cmd_text)
            if egress_err:
                return _deny_pre(is_agy, egress_err)

    if _is_track_b_workspace(ws_dir, write_paths):
        tool_err = _check_track_b_tool(tool_name, args)
        if tool_err:
            return _deny_pre(is_agy, tool_err)

    if write_paths or shell_mutated:
        _record_session_mutation(ws_dir, _session_id(payload), write_paths, shell_mutated=shell_mutated)

    return _allow(is_agy, "PreToolUse")


def _handle_stop(payload: dict[str, Any], is_agy: bool) -> dict[str, Any]:
    if payload.get("continuationActive") is True or bool(payload.get("stop_hook_active")):
        return _allow(is_agy, "Stop")
    term = payload.get("terminationReason")
    if term and term != "NO_TOOL_CALL":
        return _allow(is_agy, "Stop")

    ws_dir = _workspace_dir(payload)
    root = project_state.find_project_root(ws_dir, max_up=8)
    if root is None:
        return _allow(is_agy, "Stop")

    session_id = _session_id(payload)
    skey = _session_root_key(session_id, root)
    hstate = _load_hook_state()
    if skey not in hstate.get("touched", []):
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

    for rel in hstate.get("dirty", {}).get(skey, []):
        if rel.startswith(("drafts/", "scenes/", "beats/")) and rel not in tracked_by_path:
            if (root / rel).is_file():
                drifted.append(f"{rel}: edited in this session without state.json SHA-256 record")

    if not drifted:
        return _allow(is_agy, "Stop")

    sig = core_io.sha256_bytes("|".join(sorted(drifted)).encode("utf-8"))[:12]
    cb_key = f"{skey}:{sig}"
    if cb_key in hstate.get("circuit_breaker", []):
        return _allow(is_agy, "Stop")

    hstate.setdefault("circuit_breaker", []).append(cb_key)
    _save_hook_state(hstate)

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
