"""Scene environment preflight before rendering.

``preflight`` checks everything ``scene studio`` needs before a render is attempted.
It is fail-soft: a missing piece becomes a failed check in the JSON, never an exception.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from misen import core_io

STUDIO_NODE = "CrackStyleEngine"
VISUAL_MODULES = ("PIL", "numpy")
STUDIO_MODULES = ("aiohttp",)
FORBIDDEN_COMFY_FLAGS = ("fp16_accumulation",)
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _get_json(url: str, timeout: float):
    url = core_io.validate_http_url(url, label="ComfyUI URL")
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if host in _LOOPBACK_HOSTS:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _check_safe_flags(argv) -> dict:
    if isinstance(argv, (list, tuple)):
        text = " ".join(str(part) for part in argv)
    elif isinstance(argv, str):
        text = argv
    else:
        return {"ok": True, "forbidden_found": [], "fix": None}
    lowered = text.lower()
    found = [flag for flag in FORBIDDEN_COMFY_FLAGS if flag.lower() in lowered]
    return {
        "ok": not found,
        "forbidden_found": found,
        "fix": None if not found else
               f"restart ComfyUI without {', '.join(found)} (causes NaN or black-frame artifacts)",
    }


def _modules_in(python: str | None, modules: tuple[str, ...]) -> dict:
    if python is None:
        return {name: importlib.util.find_spec(name) is not None for name in modules}
    code = "import importlib.util as u, json; print(json.dumps({m: u.find_spec(m) is not None for m in %r}))" % (
        list(modules),)
    try:
        proc = subprocess.run([python, "-c", code], capture_output=True, text=True, timeout=60)
        return json.loads(proc.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {name: False for name in modules}


def preflight(*, url: str, visual_python: str | None, comfy_root: Path | None, models: list[Path],
              profile: dict | None = None, fetch=_get_json, timeout: float = 3.0) -> dict:
    """Everything ``scene studio`` needs, checked without rendering. Each failed check carries its fix."""
    checks: dict[str, dict] = {}
    here = _modules_in(None, VISUAL_MODULES + STUDIO_MODULES)
    visual = here
    if not all(here[m] for m in VISUAL_MODULES) and visual_python and Path(visual_python).is_file():
        visual = _modules_in(visual_python, VISUAL_MODULES + STUDIO_MODULES)
    missing = [m for m in VISUAL_MODULES + STUDIO_MODULES if not visual.get(m)]
    checks["python_modules"] = {"ok": not missing, "here": here, "visual_python": visual_python,
                                "fix": None if not missing else
                                f"pip install {' '.join('Pillow' if m == 'PIL' else m for m in missing)} into the "
                                "visual python, or set python.visual in the rig (misen rig show prints it)"}
    try:
        stats = fetch(url.rstrip("/") + "/system_stats", timeout)
        system = stats.get("system") or {}
        server_version = system.get("comfyui_version")
        checks["comfyui"] = {"ok": True, "url": url, "version": server_version, "fix": None}
        checks["safe_flags"] = _check_safe_flags(system.get("argv"))
    except (OSError, ValueError, urllib.error.URLError) as exc:
        checks["comfyui"] = {"ok": False, "url": url, "error": str(exc),
                             "fix": "start ComfyUI (or pass --url / set comfy.api_url), then run preflight again"}
        checks["safe_flags"] = {"ok": False, "forbidden_found": [], "fix": "needs a reachable ComfyUI first"}
    if checks["comfyui"]["ok"]:
        try:
            info = fetch(url.rstrip("/") + "/object_info/" + STUDIO_NODE, timeout)
            present = isinstance(info, dict) and STUDIO_NODE in info
        except (OSError, ValueError, urllib.error.URLError):
            present = False
        checks["studio_node"] = {"ok": present, "node": STUDIO_NODE, "fix": None if present else
                                 f"install or update the custom node that provides {STUDIO_NODE}, restart ComfyUI"}
    else:
        checks["studio_node"] = {"ok": False, "node": STUDIO_NODE, "fix": "needs a reachable ComfyUI first"}
    checks["models_root"] = {"ok": any(Path(r).is_dir() for r in models), "roots": [str(r) for r in models],
                             "fix": None if any(Path(r).is_dir() for r in models) else
                             "set comfy.models_root in the rig or pass --models-root"}
    ok = all(c["ok"] for c in checks.values())
    return {"ok": ok, "checks": checks}
