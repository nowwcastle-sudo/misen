"""Headless 3D stage: textured semantic room plus five synchronized passes per camera.

The orchestrator is stdlib only. The ``bpy`` worker ships as package data (``misen/workers``) and runs inside
Angelo or Blender with ``-b --factory-startup --python-exit-code 1 --python <worker> -- <job.json>``. Per camera it
writes a color plate, linear Z depth, Freestyle lineart, flat object-id colors with a legend and contact AO, then
the orchestrator binds every file hash into ``stage_plate_manifest.json`` once the engine process is gone.

Before the engine starts, the asset gate hashes every mesh and texture, hard-blocks Hunyuan3D and applies the
release-track rights policy from the rig.
"""
from __future__ import annotations

import colorsys
import functools
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from typing import Any, Mapping

STANDARD_RESOLUTIONS = {(1440, 2160), (1536, 1024), (2304, 1536)}
PASS_FILES = ("pass1_color_plate.png", "pass2_zdepth.png", "pass3_lineart.png", "pass4_object_id.png",
              "pass5_contact_ao.png")
PASS_KEYS = ("pass1_sha256", "pass2_sha256", "pass3_sha256", "pass4_sha256", "pass5_sha256")
# A positive shift_x moves scene content left in frame (measured centroid 47.5 -> 39.5 px of 96 at +0.085),
# which keeps the right 17% UI overlay zone of a 3:2 plate clear; a negative shift pushes content into it.
SAFE_RIGHT_17_SHIFT_X = 0.085
ASSET_SUFFIXES = {".glb", ".gltf", ".fbx", ".obj"}
TEXTURE_SUFFIXES = {".png", ".jpg", ".jpeg", ".exr", ".tif", ".tiff", ".webp"}
SIGHTLINE_CLASSES = {"wall", "door", "bookshelf", "wardrobe", "partition", "pillar", "curtain"}
BINDING_KEYS = ("schema", "location_id", "layout_rev", "camera_id", "resolution", *PASS_KEYS,
                "object_id_legend_sha256", "layout_sha256", "blend_sha256", "blender_exit_verified")
MANIFEST_SCHEMA = "crack.stage_plate_manifest.v1"
JOB_SCHEMA = "crack.stage_job.v1"
WORKER_FILE = "blender_5pass_worker.py"
RELEASE_TRACKS = ("track_a_public_growth", "track_b_original_unreleased", "external_novel_webtoon")
USER_RESOURCES_KEY = {"angelo": "angelo.user_resources", "blender": "angelo.blender_user_resources"}


class StageSpecError(ValueError):
    """stage_spec.json or a stage argument is malformed."""


class EngineConfigError(ValueError):
    """The 3D engine or its user-resource folder is missing or not allowed."""


def sha256_file(path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def png_size(path) -> tuple[int, int]:
    with open(path, "rb") as stream:
        head = stream.read(24)
    if not head.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError(f"not a PNG: {path}")
    return struct.unpack(">II", head[16:24])


def id_color_for_index(index: int) -> tuple[int, int, int]:
    """Deterministic, well separated 8-bit RGB for object index >= 1 (black is background)."""
    hue = (index * 0.618033988749895) % 1.0
    sat = 0.55 + 0.4 * ((index * 7) % 5) / 4
    val = 0.55 + 0.4 * ((index * 3) % 4) / 3
    return tuple(int(round(c * 255)) for c in colorsys.hsv_to_rgb(hue, sat, val))


def default_shift_x(resolution, safe_right_17: bool) -> float:
    w, h = resolution
    return SAFE_RIGHT_17_SHIFT_X if safe_right_17 and abs(w / h - 1.5) < 0.01 else 0.0


def resolve_engine(explicit: str | None = None, rig=None) -> tuple[str | None, str]:
    """Return the engine executable and where it came from.

    Order: CLI flag, ``$ANGELO_EXE``, rig ``angelo.exe``, ``$BLENDER_EXE``, rig ``angelo.blender_fallback_exe``,
    ``blender`` on PATH.
    """
    if explicit:
        return str(explicit), "cli"
    if rig is None:
        from misen.rig import load_rig

        rig = load_rig()
    env = rig.environ
    candidates = (("env:ANGELO_EXE", env.get("ANGELO_EXE")), ("rig:angelo.exe", rig.get("angelo.exe")),
                  ("env:BLENDER_EXE", env.get("BLENDER_EXE")),
                  ("rig:angelo.blender_fallback_exe", rig.get("angelo.blender_fallback_exe")),
                  ("path", shutil.which("blender")))
    return next(((str(value), source) for source, value in candidates if value), (None, "none"))


def engine_kind(exe) -> str:
    return "angelo" if PureWindowsPath(str(exe)).name.lower().startswith("angelo") else "blender"


def _on_system_drive(folder: str, environ: Mapping[str, str]) -> bool:
    drive = PureWindowsPath(folder).drive.upper()
    return bool(drive) and drive in {"C:", environ.get("SystemDrive", "C:").upper()}


def engine_environment(exe, rig=None, environ: Mapping[str, str] | None = None,
                       platform: str | None = None) -> dict[str, Any]:
    """Child environment overrides for the engine.

    On Windows the engine keeps its user resources (add-ons, caches, preferences) off the system drive: the rig
    folder for the engine kind is passed as ``BLENDER_USER_RESOURCES`` unless the caller already set it. A rig
    folder on the C drive is refused; only an explicit caller value may point there.
    """
    environ = os.environ if environ is None else environ
    report: dict[str, Any] = {"overrides": {}, "user_resources_source": None, "warnings": []}
    if not (platform or sys.platform).startswith("win"):
        return report
    if environ.get("BLENDER_USER_RESOURCES"):
        report["user_resources_source"] = "env:BLENDER_USER_RESOURCES"
        return report
    if rig is None:
        from misen.rig import load_rig

        rig = load_rig()
    key = USER_RESOURCES_KEY[engine_kind(exe)]
    folder = rig.get(key)
    if not folder:
        report["warnings"].append(f"{key} is not set; the engine will keep user resources in its default "
                                  "folder on the system drive")
        return report
    if _on_system_drive(str(folder), environ):
        raise EngineConfigError(f"rig {key} = {folder} is on the C drive; choose another drive or set "
                                "BLENDER_USER_RESOURCES explicitly")
    report["overrides"] = {"BLENDER_USER_RESOURCES": str(folder)}
    report["user_resources_source"] = f"rig:{key}"
    return report


def load_stage_spec(path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def validate_stage_spec(spec: dict, *, strict_resolution: bool = False) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    if not isinstance(spec, dict):
        return ["stage spec must be an object"], []
    if not re.fullmatch(r"[A-Za-z0-9_\-]+", str(spec.get("location_id", ""))):
        errors.append("location_id must match [A-Za-z0-9_-]+")
    cameras = spec.get("cameras")
    if not isinstance(cameras, list) or not cameras:
        errors.append("cameras must be a non-empty list")
        cameras = []
    seen = set()
    for cam in cameras:
        cid = cam.get("camera_id") if isinstance(cam, dict) else None
        if not isinstance(cid, str) or not re.fullmatch(r"[A-Za-z0-9_\-]+", cid) or cid in seen:
            errors.append(f"camera_id invalid or duplicated: {cid!r}")
            continue
        seen.add(cid)
        res = cam.get("resolution")
        if not (isinstance(res, list) and len(res) == 2 and all(isinstance(v, int) and v >= 16 for v in res)):
            errors.append(f"{cid}: resolution must be [w, h] integers >= 16")
        elif tuple(res) not in STANDARD_RESOLUTIONS:
            (errors if strict_resolution else warnings).append(
                f"{cid}: {res[0]}x{res[1]} is not a standard plate size {sorted(STANDARD_RESOLUTIONS)}")
        if not isinstance(cam.get("lens_mm", 35), (int, float)) or cam.get("lens_mm", 35) <= 0:
            errors.append(f"{cid}: lens_mm must be positive")
        for key in ("location", "rotation_euler"):
            value = cam.get(key)
            if not (isinstance(value, list) and len(value) == 3):
                errors.append(f"{cid}: {key} must be [x, y, z]")
    ids = set()
    props = spec.get("props", [])
    if not isinstance(props, list):
        errors.append("props must be a list")
        props = []
    for prop in props:
        oid = prop.get("object_id") if isinstance(prop, dict) else None
        if not isinstance(oid, str) or not re.fullmatch(r"[A-Za-z0-9_\-]+", oid) or oid in ids:
            errors.append(f"object_id invalid or duplicated: {oid!r}")
            continue
        ids.add(oid)
        if not isinstance(prop.get("semantic_class"), str):
            errors.append(f"{oid}: semantic_class is required")
        if not prop.get("asset") and not prop.get("color") and not prop.get("texture"):
            errors.append(f"{oid}: needs a color, texture or textured asset (no gray clay props)")
    if not spec.get("room") and not props:
        errors.append("stage needs a room and/or props")
    return errors, warnings


def _resolve(base_dir: Path, value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else (base_dir / path)


def resolve_anchor_path(value, base_dir: Path, cwd: Path | None = None) -> Path:
    """A relative --anchor-2d-projection is a CLI path: current folder first, then the stage-spec folder."""
    path = Path(value)
    if path.is_absolute():
        return path.resolve()
    candidates = list(dict.fromkeys(((cwd or Path.cwd()) / path, Path(base_dir) / path)))
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise FileNotFoundError(f"anchor plate {value} not found; tried " + ", ".join(map(str, candidates)))


def _strings(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)
    elif value is not None:
        yield str(value)


def asset_license_gate(spec: dict, *, base_dir: Path, release_track: str = "track_a_public_growth",
                       extra_assets: list[dict] | None = None, rig=None) -> dict:
    """Hash every imported mesh/texture file, hard-block Hunyuan3D anywhere in props/room/assets, check licenses.

    Asset records match a file by ``path`` or by ``asset_id`` (props may reference either), and every string in
    props, room and asset records is scanned first, so metadata cannot dodge the block by being keyed differently.
    """
    from misen.prompt_canon import assert_not_kr_excluded, audit_release_track
    from misen.rig import load_rig, rights_policy

    rig = rig or load_rig()
    entries, errors = [], []
    records = [a for a in [*(spec.get("assets") or []), *(extra_assets or [])] if isinstance(a, dict)]
    assert_not_kr_excluded(*_strings([spec.get("props", []), spec.get("room", {}), records]))

    def meta_for(*keys) -> dict:
        merged = {}
        for record in records:
            if any(k and (record.get("path") == k or record.get("asset_id") == k) for k in keys):
                merged.update(record)
        return merged

    files = []
    for prop in spec.get("props", []):
        for key in ("asset", "texture"):
            if prop.get(key):
                meta = {**meta_for(prop[key], prop.get("asset_id") if key == "asset" else None),
                        **prop.get("license_info", {}), "object_id": prop.get("object_id")}
                files.append((prop[key], meta))
    room = spec.get("room") or {}
    for surface in ("wall", "floor", "ceiling"):
        if isinstance(room.get(surface), dict) and room[surface].get("texture"):
            files.append((room[surface]["texture"], meta_for(room[surface]["texture"])))
    for record in records:
        if record.get("path") and all(record["path"] != f for f, _ in files):
            files.append((record["path"], record))
    for name, meta in files:
        assert_not_kr_excluded(name, *_strings(meta))
        path = _resolve(base_dir, name)
        if not path.is_file():
            errors.append(f"asset file missing: {name}")
            continue
        suffix = path.suffix.lower()
        if suffix not in ASSET_SUFFIXES | TEXTURE_SUFFIXES:
            errors.append(f"unsupported asset type: {name}")
        digest = sha256_file(path)
        if meta.get("sha256") and meta["sha256"].lower() != digest:
            errors.append(f"sha256 mismatch for {name}")
        entry = {"name": name, "path": str(path), "sha256": digest, "license": meta.get("license"),
                 "commercial_ok": meta.get("commercial_ok"), "source_url": meta.get("source_url"),
                 "provenance": meta.get("provenance", meta.get("generator")),
                 "kind": meta.get("kind", "texture" if suffix in TEXTURE_SUFFIXES else "model_3d")}
        entry.update({k: meta[k] for k in ("allowCommercialUse", "explicit_non_commercial") if k in meta})
        entries.append(entry)
    rights = audit_release_track(release_track, asset_manifest=entries, policy=rights_policy(rig))
    errors += rights.get("errors", [])
    return {"ok": not errors, "release_track": release_track, "assets": entries, "errors": errors,
            "warnings": rights.get("warnings", []),
            "unrecorded_allowed_assets": rights.get("unrecorded_allowed_assets", [])}


def plan_job(spec: dict, out_dir: Path, *, base_dir: Path, anchor_2d_projection=None, anchor_camera=None,
             safe_right_17: bool = True, lineart_polarity: str = "white_on_black") -> dict:
    out_dir = Path(out_dir).resolve()
    props = []
    for index, prop in enumerate(spec.get("props", []), start=1):
        entry = dict(prop)
        entry["pass_index"] = index
        entry["id_color_rgb"] = list(id_color_for_index(index))
        entry.setdefault("blocks_sightline", prop.get("semantic_class") in SIGHTLINE_CLASSES)
        for key in ("asset", "texture"):
            if entry.get(key):
                entry[key] = str(_resolve(base_dir, entry[key]).resolve())
        props.append(entry)
    room = json.loads(json.dumps(spec.get("room") or {}))
    for surface in ("wall", "floor", "ceiling"):
        if isinstance(room.get(surface), dict) and room[surface].get("texture"):
            room[surface]["texture"] = str(_resolve(base_dir, room[surface]["texture"]).resolve())
    cameras = []
    for cam in spec["cameras"]:
        entry = dict(cam)
        entry.setdefault("lens_mm", 35.0)
        if "shift_x" not in entry:
            entry["shift_x"] = default_shift_x(entry["resolution"], safe_right_17)
        cameras.append(entry)
    anchor = None
    if anchor_2d_projection:
        anchor_path = resolve_anchor_path(anchor_2d_projection, base_dir)
        cam_ids = {c["camera_id"]: c for c in cameras}
        if anchor_camera not in cam_ids:
            raise StageSpecError(f"--anchor-camera {anchor_camera!r} is not a stage camera")
        w, h = png_size(anchor_path)
        cw, ch = cam_ids[anchor_camera]["resolution"]
        if abs(w / h - cw / ch) > 0.01:
            raise StageSpecError(f"anchor plate aspect {w}x{h} differs from camera {anchor_camera} {cw}x{ch}")
        anchor = {"image": str(anchor_path), "camera_id": anchor_camera, "sha256": sha256_file(anchor_path)}
    return {"schema": JOB_SCHEMA, "location_id": spec["location_id"],
            "layout_rev": int(spec.get("layout_rev", 1)), "room": room, "props": props, "cameras": cameras,
            "background_color": spec.get("background_color", "#c9d6e3"), "anchor_projection": anchor,
            "lineart_polarity": lineart_polarity, "line_thickness": float(spec.get("line_thickness", 1.2)),
            "ao_distance": float(spec.get("ao_distance", 0.6)), "ao_samples": int(spec.get("ao_samples", 32)),
            "color_samples": int(spec.get("color_samples", 16)), "depth_bits": int(spec.get("depth_bits", 16)),
            "out_dir": str(out_dir)}


def build_blender_command(engine_exe, worker_path, job_path) -> list[str]:
    return [str(engine_exe), "-b", "--factory-startup", "--python-exit-code", "1", "--python", str(worker_path),
            "--", str(job_path)]


def worker_source() -> bytes:
    """The packaged ``bpy`` worker, copied next to each job instead of being imported."""
    from misen.rig import resource

    return resource("workers", WORKER_FILE).read_bytes()


def _pid_alive(pid: int | None) -> bool:
    if pid is None:
        return False
    if sys.platform.startswith("win"):
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True,
                             timeout=30).stdout or b""
        return f'"{pid}"'.encode() in out
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _run_engine(command: list[str], timeout_s: int, env_overrides: Mapping[str, str] | None = None) -> dict:
    env = {**os.environ, **(env_overrides or {})}
    proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace", env=env)
    try:
        stdout, stderr = proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        proc.kill()
        stdout, stderr = proc.communicate()
        return {"returncode": -9, "pid": proc.pid, "timed_out": True, "stdout_tail": stdout[-4000:],
                "stderr_tail": stderr[-4000:]}
    return {"returncode": proc.returncode, "pid": proc.pid, "timed_out": False, "stdout_tail": stdout[-4000:],
            "stderr_tail": stderr[-4000:]}


def manifest_binding_digest(manifest: dict) -> str:
    binding = {key: manifest.get(key) for key in BINDING_KEYS}
    return hashlib.sha256(json.dumps(binding, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def write_stage_plate_manifest(camera_dir: Path, *, location_id: str, layout_rev: int, camera_id: str,
                               resolution, layout_path: Path, blend_path: Path | None, blender_pid,
                               blender_exit_code, blender_exit_verified: bool) -> Path:
    camera_dir = Path(camera_dir)
    manifest = {"schema": MANIFEST_SCHEMA, "location_id": location_id, "layout_rev": int(layout_rev),
                "camera_id": camera_id, "resolution": [int(resolution[0]), int(resolution[1])]}
    passes = {}
    for key, name in zip(PASS_KEYS, PASS_FILES):
        digest = sha256_file(camera_dir / name)
        manifest[key] = digest
        passes[name.removesuffix(".png")] = {"file": name, "sha256": digest}
    manifest["passes"] = passes
    manifest["object_id_legend_sha256"] = sha256_file(camera_dir / "object_id_legend.json")
    manifest["layout_sha256"] = sha256_file(layout_path)
    manifest["blend_sha256"] = sha256_file(blend_path) if blend_path and Path(blend_path).is_file() else None
    manifest.update({"blender_exit_verified": bool(blender_exit_verified), "blender_pid": blender_pid,
                     "blender_exit_code": blender_exit_code,
                     "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    manifest["binding_sha256"] = manifest_binding_digest(manifest)
    path = camera_dir / "stage_plate_manifest.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def verify_stage_plate_manifest(manifest_path: Path, *, pass1_path: Path | None = None,
                                check_all_passes: bool = False) -> dict:
    """Check the manifest's own binding digest and that pass1 (or every pass) still matches its signature."""
    manifest_path = Path(manifest_path)
    errors = []
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("schema") != MANIFEST_SCHEMA:
        errors.append("unknown stage plate manifest schema")
    if manifest.get("binding_sha256") != manifest_binding_digest(manifest):
        errors.append("manifest binding_sha256 does not match its fields (manifest edited)")
    if manifest.get("blender_exit_verified") is not True:
        errors.append("blender_exit_verified is not true")
    targets = [(PASS_KEYS[0], Path(pass1_path) if pass1_path else manifest_path.parent / PASS_FILES[0])]
    if check_all_passes:
        targets += [(key, manifest_path.parent / name) for key, name in zip(PASS_KEYS[1:], PASS_FILES[1:])]
    for key, path in targets:
        if not path.is_file():
            errors.append(f"{path.name} missing")
        elif sha256_file(path) != manifest.get(key):
            errors.append(f"{path.name} sha256 does not match {key} (tampered or different plate)")
    return {"ok": not errors, "errors": errors, "camera_id": manifest.get("camera_id")}


def run_stage_build(spec_path, out_dir, *, engine_exe=None, anchor_2d_projection=None, anchor_camera=None,
                    safe_right_17: bool = True, release_track: str = "track_a_public_growth",
                    dry_run: bool = False, timeout_s: int = 1800, strict_resolution: bool = False,
                    lineart_polarity: str = "white_on_black", assets_path=None, runner=None, rig=None) -> dict:
    from misen.rig import load_rig

    rig = rig or load_rig()
    spec_path = Path(spec_path).resolve()
    spec = load_stage_spec(spec_path)
    base_dir = spec_path.parent
    errors, warnings = validate_stage_spec(spec, strict_resolution=strict_resolution)
    if errors:
        raise StageSpecError("; ".join(errors))
    extra = load_stage_spec(assets_path).get("assets", []) if assets_path else None
    gate = asset_license_gate(spec, base_dir=base_dir, release_track=release_track, extra_assets=extra, rig=rig)
    if not gate["ok"]:
        return {"ok": False, "stage": "asset_gate", "errors": gate["errors"], "asset_gate": gate}
    out_dir = Path(out_dir).resolve()
    job = plan_job(spec, out_dir, base_dir=base_dir, anchor_2d_projection=anchor_2d_projection,
                   anchor_camera=anchor_camera, safe_right_17=safe_right_17, lineart_polarity=lineart_polarity)
    job_dir = out_dir / "_job"
    engine, engine_source = resolve_engine(engine_exe, rig)
    if engine is None:
        if not dry_run:
            raise EngineConfigError("no Angelo or Blender found; set ANGELO_EXE or BLENDER_EXE, angelo.exe in "
                                    "rig.json, or put blender on PATH")
        warnings.append("no Angelo or Blender found; the dry-run command names a bare 'blender'")
    command = build_blender_command(engine or "blender", job_dir / WORKER_FILE, job_dir / "job.json")
    engine_env = engine_environment(command[0], rig, rig.environ)
    warnings += engine_env["warnings"]
    if dry_run:
        return {"ok": True, "dry_run": True, "command": command, "engine": engine_kind(command[0]),
                "engine_source": engine_source, "env_overrides": engine_env["overrides"],
                "user_resources_source": engine_env["user_resources_source"], "job": job, "asset_gate": gate,
                "warnings": warnings}
    import time
    from uuid import uuid4

    job["run_id"] = uuid4().hex
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / WORKER_FILE).write_bytes(worker_source())
    (job_dir / "job.json").write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
    started = time.time() - 2.0
    run = (runner or functools.partial(_run_engine, env_overrides=engine_env["overrides"]))(command, timeout_s)
    exit_verified = run["returncode"] == 0 and not run.get("timed_out") and not _pid_alive(run.get("pid"))
    report_path = out_dir / "worker_report.json"
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.is_file() else {}
    if not exit_verified or not report.get("ok"):
        return {"ok": False, "stage": "blender", "run": run, "worker_report": report,
                "errors": [report.get("error", "blender worker failed")]}
    if report.get("run_id") != job["run_id"]:
        return {"ok": False, "stage": "blender", "errors": ["worker_report.json is from another run (run_id mismatch)"]}
    layout_path = out_dir / "layout.json"
    blend_path = out_dir / "stage.blend"
    cameras = {}
    for cam in job["cameras"]:
        cam_dir = out_dir / cam["camera_id"]
        stale = [name for name in (*PASS_FILES, "object_id_legend.json")
                 if not (cam_dir / name).is_file() or (cam_dir / name).stat().st_mtime < started]
        if stale:
            return {"ok": False, "stage": "pass_check", "errors": [f"{cam['camera_id']}: missing or stale {stale}"]}
        unmatched = report.get("cameras", {}).get(cam["camera_id"], {}).get("id_unmatched_pixels", 0)
        if unmatched:
            return {"ok": False, "stage": "pass_check",
                    "errors": [f"{cam['camera_id']}: {unmatched} object-id pixels match no legend color"]}
        sizes = {name: png_size(cam_dir / name) for name in PASS_FILES}
        bad = {name: size for name, size in sizes.items() if list(size) != list(cam["resolution"])}
        if bad:
            return {"ok": False, "stage": "pass_check", "errors": [f"{cam['camera_id']}: wrong pass size {bad}"]}
        manifest = write_stage_plate_manifest(
            cam_dir, location_id=job["location_id"], layout_rev=job["layout_rev"], camera_id=cam["camera_id"],
            resolution=cam["resolution"], layout_path=layout_path, blend_path=blend_path,
            blender_pid=run.get("pid"), blender_exit_code=run["returncode"], blender_exit_verified=exit_verified)
        cameras[cam["camera_id"]] = {"manifest": str(manifest),
                                     **report.get("cameras", {}).get(cam["camera_id"], {})}
    return {"ok": True, "out_dir": str(out_dir), "layout": str(layout_path), "cameras": cameras,
            "blender_exit_verified": exit_verified, "asset_gate": gate, "warnings": warnings,
            "blender_version": report.get("blender_version"), "engine": engine_kind(command[0]),
            "engine_source": engine_source}


def _emit(result: dict, report_path: Path | None) -> None:
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if report_path:
        Path(report_path).parent.mkdir(parents=True, exist_ok=True)
        Path(report_path).write_text(text + "\n", encoding="utf-8")
    print(text)


def _cmd_stage(args) -> int:
    code = 0
    try:
        if args.verify_manifest:
            result = verify_stage_plate_manifest(args.verify_manifest, check_all_passes=True)
        elif not args.stage_spec or not args.out:
            result, code = {"ok": False, "errors": ["--stage-spec and --out are required"]}, 2
        elif bool(args.anchor_2d_projection) != bool(args.anchor_camera):
            result, code = {"ok": False, "errors": ["--anchor-2d-projection and --anchor-camera go together"]}, 2
        else:
            result = run_stage_build(args.stage_spec, args.out, engine_exe=args.engine,
                                     anchor_2d_projection=args.anchor_2d_projection, anchor_camera=args.anchor_camera,
                                     safe_right_17=not args.no_safe_right_17, release_track=args.release_track,
                                     dry_run=args.dry_run, timeout_s=args.timeout,
                                     strict_resolution=args.strict_resolution,
                                     lineart_polarity=args.lineart_polarity, assets_path=args.assets)
    except PermissionError as exc:
        result = {"ok": False, "errors": [str(exc)], "permission_denied": True}
    except (StageSpecError, EngineConfigError, ValueError, OSError) as exc:
        result, code = {"ok": False, "errors": [str(exc)]}, 2
    _emit(result, args.report)
    return code or (0 if result.get("ok") else 1)


def register(cli) -> None:
    group = cli.group("scene", "scene art: prompts, studio graph, compositing, QA, 3D stage and Colab bursts")
    parser = group.add_parser(
        "stage", help="headless Angelo/Blender textured stage with 5 synchronized passes per camera",
        description="Build a textured semantic 3D stage headless and render color, depth, lineart, object-id and "
                    "contact-AO passes per camera, bound by a SHA-256 stage plate manifest.")
    parser.add_argument("--stage-spec", type=Path, help="stage_spec.json (location, room, props, cameras)")
    parser.add_argument("--assets", type=Path, help="optional assets.json with sha256/license/provenance per file")
    parser.add_argument("--out", type=Path, help="render folder")
    parser.add_argument("--engine", "--blender", dest="engine",
                        help="engine executable (default: $ANGELO_EXE > rig angelo.exe > $BLENDER_EXE > "
                             "rig angelo.blender_fallback_exe > blender on PATH)")
    parser.add_argument("--anchor-2d-projection", type=Path,
                        help="approved anchor PNG; a relative path is looked up in the current folder first, "
                             "then next to --stage-spec")
    parser.add_argument("--anchor-camera")
    parser.add_argument("--no-safe-right-17", action="store_true",
                        help="do not apply the default 3:2 shift_x +0.085 (keeps the right 17%% UI zone clear)")
    parser.add_argument("--release-track", default="track_a_public_growth", choices=RELEASE_TRACKS)
    parser.add_argument("--lineart-polarity", choices=("white_on_black", "black_on_white"), default="white_on_black")
    parser.add_argument("--strict-resolution", action="store_true")
    parser.add_argument("--timeout", type=int, default=1800)
    parser.add_argument("--dry-run", action="store_true", help="validate and print the engine command and job only")
    parser.add_argument("--verify-manifest", type=Path, help="verify one stage_plate_manifest.json and exit")
    parser.add_argument("--report", type=Path, help="also write the JSON report to this file")
    parser.set_defaults(func=_cmd_stage)
