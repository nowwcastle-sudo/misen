"""Lightweight local project state stored in ``.misen.json`` and ``state.json``."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from misen import core_io, rig

PROJECT_SCHEMA = "misen_project/1"
STATE_SCHEMA = "misen_state/1"
PROJECT_FILE = ".misen.json"
STATE_FILE = "state.json"
VALID_MODES = ("dual", "crack_compile", "novel", "crack_direct")
VALID_KINDS = ("prose", "visual")
VALID_STATUSES = ("approved", "draft")
VALID_TARGETS = ("novel", "crack")


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _read_json_obj(path: Path, label: str) -> dict[str, Any]:
    if not path.is_file():
        raise ValueError(f"{label} not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path}: invalid JSON ({exc})") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path}: JSON object required")
    return data


def _resolve_project_file(project_dir: Path, file_path: Path | str, label: str = "file") -> tuple[Path, str]:
    project = project_dir.resolve()
    raw = Path(file_path)
    if raw.is_absolute():
        resolved = raw.resolve()
        if not resolved.is_relative_to(project):
            raise ValueError(f"{label}: path escapes project directory ({file_path!r})")
        rel: Path | str = resolved.relative_to(project)
    else:
        rel = file_path
    target = core_io.safe_resolve_under(project, rel, label)
    return target, target.relative_to(project).as_posix()


def init_project(
    project_dir: Path | str,
    work_slug: str,
    *,
    mode: str = "dual",
    release_track: str = "track_b_original_unreleased",
    genre_profile: str = "thriller",
    template_id: str | None = None,
) -> dict[str, Any]:
    """Initialize ``.misen.json`` and (if absent) ``state.json`` in ``project_dir``."""
    slug = core_io.validate_identifier(work_slug, "work_slug")
    if mode not in VALID_MODES:
        raise ValueError(f"mode must be one of {', '.join(VALID_MODES)} (got {mode!r})")
    if release_track not in rig.RELEASE_TRACKS:
        raise ValueError(f"release_track must be one of {', '.join(rig.RELEASE_TRACKS)} (got {release_track!r})")
    if not isinstance(genre_profile, str) or not genre_profile.strip():
        raise ValueError("genre_profile must be a non-empty string")
    if template_id is not None and (not isinstance(template_id, str) or not template_id.strip()):
        raise ValueError("template_id must be a non-empty string when provided")

    project = Path(project_dir)
    project.mkdir(parents=True, exist_ok=True)
    meta: dict[str, Any] = {
        "schema": PROJECT_SCHEMA,
        "work_slug": slug,
        "mode": mode,
        "release_track": release_track,
        "genre_profile": genre_profile.strip(),
        "template_id": template_id.strip() if template_id else None,
        "created_utc": _utc_now(),
    }
    core_io.atomic_write_json(project / PROJECT_FILE, meta)
    state_path = project / STATE_FILE
    if not state_path.exists():
        core_io.atomic_write_json(state_path, {"schema": STATE_SCHEMA, "beats": {}})
    return meta


def load_project(project_dir: Path | str) -> dict[str, Any]:
    """Load and validate ``<project_dir>/.misen.json``."""
    project = Path(project_dir)
    data = _read_json_obj(project / PROJECT_FILE, PROJECT_FILE)
    if data.get("schema") != PROJECT_SCHEMA:
        raise ValueError(f"{project / PROJECT_FILE}: schema must be {PROJECT_SCHEMA!r}")
    core_io.validate_identifier(str(data.get("work_slug") or ""), "work_slug")
    return data


def load_state(project_dir: Path | str) -> dict[str, Any]:
    """Load and validate ``<project_dir>/state.json``."""
    project = Path(project_dir)
    state_path = project / STATE_FILE
    if not state_path.is_file():
        if (project / PROJECT_FILE).is_file():
            return {"schema": STATE_SCHEMA, "beats": {}}
        raise ValueError(f"{STATE_FILE} not found: {state_path}")
    data = _read_json_obj(state_path, STATE_FILE)
    if data.get("schema") != STATE_SCHEMA or not isinstance(data.get("beats"), dict):
        raise ValueError(f"{state_path}: expected schema {STATE_SCHEMA!r} with 'beats' object")
    return data


def approve_beat(
    project_dir: Path | str,
    beat_id: str,
    kind: str,
    file_path: Path | str,
    *,
    status: str = "approved",
) -> dict[str, Any]:
    """Record or update a beat artifact in ``state.json`` with its SHA-256 and safe relative path."""
    bid = core_io.validate_identifier(beat_id, "beat_id")
    if kind not in VALID_KINDS:
        raise ValueError(f"kind must be one of {', '.join(VALID_KINDS)} (got {kind!r})")
    if status not in VALID_STATUSES:
        raise ValueError(f"status must be one of {', '.join(VALID_STATUSES)} (got {status!r})")

    project = Path(project_dir).resolve()
    target, rel_posix = _resolve_project_file(project, file_path, "file")
    if not target.is_file():
        raise ValueError(f"file does not exist: {target}")
    digest = core_io.sha256_file(target)

    state_path = project / STATE_FILE
    state = load_state(project) if state_path.is_file() else {"schema": STATE_SCHEMA, "beats": {}}
    entry = {
        "kind": kind,
        "status": status,
        "path": rel_posix,
        "sha256": digest,
        "updated_utc": _utc_now(),
    }
    state["beats"][bid] = entry
    core_io.atomic_write_json(state_path, state)
    return {"beat_id": bid, **entry}


def approved_objects(project_dir: Path | str) -> list[dict[str, Any]]:
    """Return ``[{"beat_id", "kind", "object_path", "sha256"}, ...]`` for all approved beats."""
    project = Path(project_dir).resolve()
    state = load_state(project)
    objects: list[dict[str, Any]] = []
    for raw_id, entry in state["beats"].items():
        bid = core_io.validate_identifier(raw_id, "beat_id")
        if not isinstance(entry, dict):
            raise ValueError(f"beats[{bid}]: object required")
        kind = entry.get("kind")
        if kind not in VALID_KINDS:
            raise ValueError(f"beats[{bid}]: invalid kind {kind!r}")
        if entry.get("status") != "approved":
            continue
        raw_path = entry.get("path")
        if not isinstance(raw_path, str):
            raise ValueError(f"beats[{bid}]: missing path")
        _, rel_posix = _resolve_project_file(project, raw_path, f"beats[{bid}].path")
        digest = entry.get("sha256")
        if not isinstance(digest, str) or not digest:
            raise ValueError(f"beats[{bid}]: missing sha256")
        objects.append({
            "beat_id": bid,
            "kind": kind,
            "object_path": rel_posix,
            "sha256": digest,
        })
    return objects


def project_status(project_dir: Path | str) -> dict[str, Any]:
    """Summarize ``.misen.json`` and ``state.json`` for ``project_dir``."""
    project_meta = load_project(project_dir)
    state = load_state(project_dir)
    beats = state["beats"]
    return {
        "ok": True,
        "project": project_meta,
        "beats": beats,
        "counts": {
            "total": len(beats),
            "approved": sum(1 for b in beats.values() if isinstance(b, dict) and b.get("status") == "approved"),
            "draft": sum(1 for b in beats.values() if isinstance(b, dict) and b.get("status") == "draft"),
            "prose": sum(1 for b in beats.values() if isinstance(b, dict) and b.get("kind") == "prose"),
            "visual": sum(1 for b in beats.values() if isinstance(b, dict) and b.get("kind") == "visual"),
        },
    }


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _input_error(exc: Exception) -> int:
    print(json.dumps({"ok": False, "errors": [str(exc)]}, ensure_ascii=False), file=sys.stderr)
    return 2


def _cmd_init(args) -> int:
    try:
        meta = init_project(
            args.project,
            args.slug,
            mode=args.mode,
            release_track=args.release_track,
            genre_profile=args.genre_profile,
            template_id=args.template_id,
        )
    except (ValueError, OSError) as exc:
        return _input_error(exc)
    _emit({"ok": True, "project": meta})
    return 0


def _cmd_status(args) -> int:
    try:
        report = project_status(args.project)
    except (ValueError, OSError) as exc:
        return _input_error(exc)
    _emit(report)
    return 0


def _cmd_approve(args) -> int:
    try:
        record = approve_beat(args.project, args.beat, args.kind, args.file, status=args.status)
    except (ValueError, OSError) as exc:
        return _input_error(exc)
    _emit({"ok": True, **record})
    return 0


def _cmd_release(args) -> int:
    from misen.targets import crack, novel

    try:
        project = Path(args.project)
        objects = approved_objects(project)
        out_dir = Path(args.out) if args.out else project / "release" / args.target
        if args.target == "novel":
            report = novel.build_release(objects, project, out_dir)
        else:
            report = crack.build_release(objects, project, out_dir)
    except (ValueError, OSError) as exc:
        return _input_error(exc)
    _emit(report)
    return 0 if report.get("ok") else 1


def register(cli) -> None:
    group = cli.group("project", "Lightweight local project state (.misen.json / state.json)")

    p_init = group.add_parser("init", help="initialize .misen.json and state.json in a project folder")
    p_init.add_argument("--project", required=True, help="project directory")
    p_init.add_argument("--slug", required=True, help="work slug ([A-Za-z0-9_-]+)")
    p_init.add_argument("--mode", choices=VALID_MODES, default="dual", help="work mode")
    p_init.add_argument("--release-track", choices=rig.RELEASE_TRACKS, default="track_b_original_unreleased",
                        help="release rights track")
    p_init.add_argument("--genre-profile", default="thriller", help="dramaturgy genre profile")
    p_init.add_argument("--template-id", default=None, help="visual template profile id")
    p_init.set_defaults(func=_cmd_init)

    p_status = group.add_parser("status", help="show project metadata and approved/draft beat counts")
    p_status.add_argument("--project", required=True, help="project directory")
    p_status.set_defaults(func=_cmd_status)

    p_approve = group.add_parser("approve", help="record an approved prose or visual file in state.json")
    p_approve.add_argument("--project", required=True, help="project directory")
    p_approve.add_argument("--beat", required=True, help="beat/scene/asset identifier ([A-Za-z0-9_-]+)")
    p_approve.add_argument("--kind", required=True, choices=VALID_KINDS, help="object kind")
    p_approve.add_argument("--file", required=True, help="file path inside project directory")
    p_approve.add_argument("--status", choices=VALID_STATUSES, default="approved", help="beat status")
    p_approve.set_defaults(func=_cmd_approve)

    p_release = cli.command("release", "build a novel or crack release package from approved project beats")
    p_release.add_argument("--project", required=True, help="project directory")
    p_release.add_argument("--target", required=True, choices=VALID_TARGETS, help="release target")
    p_release.add_argument("--out", help="output folder (default: <project>/release/<target>)")
    p_release.set_defaults(func=_cmd_release)
