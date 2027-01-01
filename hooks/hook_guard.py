#!/usr/bin/env python3
"""Zero-site stdlib hook shim for Antigravity, Claude Code, and OpenAI Codex."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

AGY_KEYS = ("toolCall", "continuationActive", "terminationReason", "hookEventName")


def _emit(payload: dict) -> int:
    sys.stdout.buffer.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
    return 0


def _fast_allow(data: dict, *, hint_agy: bool = False) -> dict:
    is_agy = hint_agy or any(k in data for k in AGY_KEYS)
    if not is_agy:
        return {}
    event = data.get("hookEventName") or (
        "Stop" if any(k in data for k in ("continuationActive", "terminationReason", "executionNum")) else "PreToolUse"
    )
    return {"decision": "allow"} if event in ("PreToolUse", "Stop") else {}


def main() -> int:
    hint_agy = "--agy" in sys.argv or bool(os.environ.get("ANTIGRAVITY_AGENT"))
    if os.environ.get("MISEN_DISABLE_HOOKS") == "1":
        return _emit({"decision": "allow"} if hint_agy else {})
    try:
        raw = sys.stdin.buffer.read().decode("utf-8-sig", "replace").strip()
        data = json.loads(raw) if raw else {}
    except Exception:
        return _emit({})
    if not isinstance(data, dict):
        return _emit({})
    if data.get("continuationActive") is True or bool(data.get("stop_hook_active")):
        return _emit(_fast_allow(data, hint_agy=hint_agy))
    reason = data.get("terminationReason")
    if reason and reason != "NO_TOOL_CALL":
        return _emit(_fast_allow(data, hint_agy=hint_agy))
    root = str(Path(__file__).resolve().parents[1])
    if root not in sys.path:
        sys.path.insert(0, root)
    try:
        from misen.hook_guard import evaluate_hook

        return _emit(evaluate_hook(data))
    except Exception:
        return _emit(_fast_allow(data, hint_agy=hint_agy))


if __name__ == "__main__":
    raise SystemExit(main())
