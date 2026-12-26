"""Scene environment checks: drift from the measured setup, and a preflight before rendering.

Guard constants, the decoder verdict and sampler ranges were measured on one ComfyUI release and one base
checkpoint. ``environment_drift`` compares the current install with that record so an agent knows when a
constant may be stale. ``preflight`` checks everything ``scene studio`` needs before a render is attempted.
Both are fail-soft: a missing piece becomes a warning or a failed check in the JSON, never an exception.
"""
from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from hashlib import sha256
from pathlib import Path

MEASURED_ENVIRONMENT = {"comfyui_version": "0.47", "measured_at": "2026-12"}
CHECKPOINT_SUBFOLDERS = ("checkpoints", "diffusion_models", "unet")
STUDIO_NODE = "CrackStyleEngine"
VISUAL_MODULES = ("PIL", "numpy")
STUDIO_MODULES = ("aiohttp",)
FORBIDDEN_COMFY_FLAGS = ("fp16_accumulation",)
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def comfyui_version(root: Path | None) -> str | None:
    """``__version__`` from ``comfyui_version.py`` in a ComfyUI instance folder."""
    if root is None:
        return None
    try:
        text = (Path(root) / "comfyui_version.py").read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(r"__version__\s*=\s*[\"']([^\"']+)[\"']", text)
    return match.group(1) if match else None


def same_release(current: str, measured: str) -> bool:
    """True when ``current`` (``0.47.4``) is inside the measured release prefix (``0.47``)."""
    return current == measured or current.startswith(measured + ".")


def find_checkpoint(name: str, roots: list[Path]) -> Path | None:
    base = Path(str(name).replace("\\", "/")).name
    for root in roots:
        for sub in CHECKPOINT_SUBFOLDERS:
            candidate = Path(root) / sub / base
            if candidate.is_file():
                return candidate
    return None


def _file_sha256(path: Path) -> str:
    digest = sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def environment_drift(profile: dict, *, comfy_root: Path | None = None, models: list[Path] | None = None,
                      check_hash: bool = False) -> dict:
    """Compare the current ComfyUI release and base checkpoint with the setup the profile was measured on.

    status: ``match`` (nothing differs), ``drift`` (re-measure before trusting the constants) or
    ``unknown`` (the current setup could not be read; constants are unverified, not wrong).
    """
    recorded = {**MEASURED_ENVIRONMENT, **(profile.get("measured_environment") or {})}
    warnings: list[str] = []
    drift = unknown = False
    version = comfyui_version(comfy_root)
    want = str(recorded["comfyui_version"])
    if version is None:
        unknown = True
        warnings.append(f"ComfyUI version unreadable (set comfy.instance_root or $COMFY_ROOT); "
                        f"constants assume ComfyUI {want}.")
    elif not same_release(version, want):
        drift = True
        warnings.append(f"ComfyUI {version} differs from the measured {want}: re-measure guard constants and "
                        "the decoder verdict before trusting them.")
    current: dict = {"comfyui_version": version, "base_checkpoint": None}
    want_bytes, want_sha = recorded.get("base_checkpoint_bytes"), recorded.get("base_checkpoint_sha256")
    if want_bytes or want_sha:
        path = find_checkpoint(profile.get("base_checkpoint", ""), models or [])
        if path is None:
            unknown = True
            warnings.append(f"base checkpoint {profile.get('base_checkpoint')!r} not found under the models roots.")
        else:
            size = path.stat().st_size
            current["base_checkpoint"] = {"path": str(path), "bytes": size}
            if want_bytes and size != want_bytes:
                drift = True
                warnings.append(f"base checkpoint is {size} bytes, measured {want_bytes}: a different base; "
                                "re-run the 6-cut Stage-0 A/B.")
            elif want_sha and check_hash:
                current["base_checkpoint"]["sha256"] = actual = _file_sha256(path)
                if actual != want_sha:
                    drift = True
                    warnings.append("base checkpoint sha256 differs from the measured one: re-run the Stage-0 A/B.")
    status = "drift" if drift else "unknown" if unknown else "match"
    return {"status": status, "measured": recorded, "current": current, "warnings": warnings}


def _get_json(url: str, timeout: float):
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
    drift = environment_drift(profile or {}, comfy_root=comfy_root, models=models)
    server_version = checks["comfyui"].get("version")
    if server_version and not same_release(server_version, str(drift["measured"]["comfyui_version"])):
        drift["status"] = "drift"
        drift["warnings"].append(f"running ComfyUI server is {server_version}, measured "
                                 f"{drift['measured']['comfyui_version']}.")
    checks["models_root"] = {"ok": any(Path(r).is_dir() for r in models), "roots": [str(r) for r in models],
                             "fix": None if any(Path(r).is_dir() for r in models) else
                             "set comfy.models_root in the rig or pass --models-root"}
    ok = all(c["ok"] for c in checks.values())
    return {"ok": ok, "checks": checks, "environment": drift}
