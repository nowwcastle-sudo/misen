"""Lightweight local project state stored in ``.misen.json``, ``state.json``, and ``.misen/``."""
from __future__ import annotations

import json
import os
import re
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from misen import core_io, rig

PROJECT_SCHEMA = "misen_project/1"
STATE_SCHEMA = "misen_state/1"
PROJECT_FILE = ".misen.json"
STATE_FILE = "state.json"
MISEN_DIR = ".misen"
TELEMETRY_FILE = "telemetry.jsonl"
SNAPSHOTS_DIR = "snapshots"
OWNER_KEY_FILE = "owner_verdict.key"
HOOK_STATE_FILE = "hook_state.json"
TELEMETRY_CAP = 500
VALID_MODES = ("dual", "crack_compile", "novel", "crack_direct")
VALID_KINDS = ("prose", "visual")
VALID_STATUSES = ("approved", "draft")
VALID_TARGETS = ("novel", "crack")
SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_.:-]+$")
HEX12_RE = re.compile(r"^[0-9a-f]{12}$")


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
    target = core_io.safe_resolve_under(project_dir, file_path, label)
    return target, target.relative_to(project).as_posix()


def find_project_root(path: Path | str | None, *, max_up: int = 4) -> Path | None:
    if path is None:
        return None
    try:
        p = Path(path).resolve()
    except OSError:
        return None
    cur = p if p.is_dir() else p.parent
    for _ in range(max_up + 1):
        if (cur / PROJECT_FILE).is_file():
            return cur
        if cur.parent == cur:
            break
        cur = cur.parent
    return None

def ensure_misen_dir(project_dir: Path | str | None, *, allow_create: bool = True) -> Path | None:
    if (root := find_project_root(project_dir)) is None:
        return None
    mdir = root / MISEN_DIR
    if not allow_create:
        return mdir if mdir.is_dir() else None
    mdir.mkdir(parents=True, exist_ok=True)
    gi = mdir / ".gitignore"
    if not gi.is_file() or gi.read_text(encoding="utf-8") != "*\n":
        core_io.atomic_write_text(gi, "*\n")
    return mdir

def _safe_enum_list(values: Any) -> list[str]:
    if not isinstance(values, (list, tuple)):
        return []
    return [t for item in values if (t := str(item).strip()) and len(t) <= 64 and SAFE_TOKEN_RE.fullmatch(t)][:32]

def _safe_rel_posix(root: Path, raw_path: Path | str | None) -> str | None:
    if raw_path is None:
        return None
    try:
        cand = Path(raw_path)
        rel = core_io.safe_resolve_under(root, cand if cand.is_absolute() else (root / cand), "rel_path").relative_to(root.resolve()).as_posix()
    except ValueError:
        rel = str(raw_path).replace("\\", "/").lstrip("./")
        if not rel or ":" in rel or rel.startswith("/") or ".." in rel.split("/"):
            return None
    return rel if len(rel) <= 160 else None

def read_telemetry(project_dir: Path | str | None) -> list[dict[str, Any]]:
    if (mdir := ensure_misen_dir(project_dir, allow_create=False)) is None or not (tpath := mdir / TELEMETRY_FILE).is_file():
        return []
    records: list[dict[str, Any]] = []
    for line in tpath.read_text(encoding="utf-8", errors="replace").splitlines():
        if stripped := line.strip():
            try:
                obj = json.loads(stripped)
            except ValueError:
                continue
            if isinstance(obj, dict) and isinstance(obj.get("event"), str):
                records.append(obj)
    return records

def telemetry_suppressed() -> bool:
    return os.environ.get("MISEN_RECORD_TELEMETRY") != "1" and (
        os.environ.get("CI", "").strip().lower() in ("1", "true", "yes") or bool(os.environ.get("PYTEST_CURRENT_TEST")))

def record_telemetry(project_dir: Path | str | None, event: str, *, readonly: bool = False, **fields: Any) -> dict[str, Any] | None:
    if (readonly and telemetry_suppressed()) or (root := find_project_root(project_dir)) is None or (mdir := ensure_misen_dir(root, allow_create=not readonly)) is None:
        return None
    rec: dict[str, Any] = {"ts": _utc_now(), "event": core_io.validate_identifier(event, "event")}
    if isinstance(bid := fields.get("beat_id"), str) and core_io.IDENTIFIER_RE.fullmatch(bid):
        rec["beat_id"] = bid
    if rel := _safe_rel_posix(root, fields.get("rel_path")):
        rec["rel_path"] = rel
    if HEX12_RE.fullmatch(raw_sha := str(fields.get("sha256_12") or fields.get("sha256") or "").lower()[:12]):
        rec["sha256_12"] = raw_sha
    if isinstance(fields.get("ok"), bool):
        rec["ok"] = fields["ok"]
    for k in ("pass_no", "hard_fail_count", "warn_count", "turns", "collision_count"):
        if isinstance(v := fields.get(k), int) and not isinstance(v, bool):
            rec[k] = v
    for k in ("hard_fails", "warns", "blockers"):
        if cleaned := _safe_enum_list(fields.get(k)):
            rec[k] = cleaned
    if isinstance(offsets := fields.get("span_offsets"), (list, tuple)):
        if pairs := [[int(p[0]), int(p[1])] for p in offsets if isinstance(p, (list, tuple)) and len(p) == 2
                     and all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in p)][:32]:
            rec["span_offsets"] = pairs
    for k in ("template_id", "pose_tag", "verdict"):
        if isinstance(v := fields.get(k), str) and (norm := re.sub(r"\s+", "_", v.strip())[:48]) and SAFE_TOKEN_RE.fullmatch(norm):
            rec[k] = norm
    history = (read_telemetry(root) + [rec])[-TELEMETRY_CAP:]
    core_io.atomic_write_text(mdir / TELEMETRY_FILE, "".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) + "\n" for x in history))
    return rec

def save_checked_snapshot(file_path: Path | str, text: str, *, beat_id: str | None = None, readonly: bool = False) -> Path | None:
    p = Path(file_path)
    if (readonly and telemetry_suppressed()) or (root := find_project_root(p)) is None or (mdir := ensure_misen_dir(root, allow_create=not readonly)) is None:
        return None
    if isinstance(beat_id, str) and core_io.IDENTIFIER_RE.fullmatch(beat_id):
        bid = beat_id
    else:
        stem = re.sub(r"[^A-Za-z0-9_-]+", "_", p.stem).strip("_")
        bid = stem if stem and core_io.IDENTIFIER_RE.fullmatch(stem) else "beat_" + core_io.sha256_bytes(p.name.encode("utf-8"))[:12]
    return core_io.atomic_write_text(mdir / SNAPSHOTS_DIR / f"{bid}.checked.md", text)

def owner_verdict_key(project_dir: Path | str | None, *, create: bool = False) -> bytes | None:
    if (mdir := ensure_misen_dir(project_dir, allow_create=create)) is None:
        return None
    kpath = mdir / OWNER_KEY_FILE
    if kpath.is_file() and len(raw := kpath.read_text(encoding="utf-8").strip()) >= 32:
        return raw.encode("ascii", "replace")
    if not create:
        return None
    token = secrets.token_hex(32)
    core_io.atomic_write_text(kpath, token + "\n")
    return token.encode("ascii")

def promote_to_ring1(project_dir: Path | str, overlay_name: str, payload: dict[str, Any], *, rig_obj: rig.Rig | None = None) -> Path:
    meta = load_project(project_dir)
    if str(meta.get("release_track") or meta.get("track") or "") in ("track_b_original_unreleased", "track_b", "track_b_original") or meta.get("is_original_submission") is True:
        raise PermissionError("Track B (track_b_original_unreleased) data must never promote to Ring 1 ($MISEN_HOME)")
    name = core_io.validate_identifier(overlay_name, "overlay_name")
    if core_io.has_sensitive_data(payload, strict=True):
        raise ValueError("Refusing to promote payload containing sensitive data patterns")
    active_rig = rig_obj or rig.load_rig()
    if active_rig.home is None:
        raise ValueError("Ring 1 ($MISEN_HOME) is not configured")
    return core_io.atomic_write_json(active_rig.home / "learned" / f"{name}.json", payload)


def init_project(project_dir: Path | str, work_slug: str, *, mode: str = "dual",
                 release_track: str = "track_b_original_unreleased", genre_profile: str = "thriller",
                 template_id: str | None = None) -> dict[str, Any]:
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
    meta: dict[str, Any] = {"schema": PROJECT_SCHEMA, "work_slug": slug, "mode": mode, "release_track": release_track,
                            "genre_profile": genre_profile.strip(), "template_id": template_id.strip() if template_id else None,
                            "created_utc": _utc_now()}
    core_io.atomic_write_json(project / PROJECT_FILE, meta)
    if not (state_path := project / STATE_FILE).exists():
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


def approve_beat(project_dir: Path | str, beat_id: str, kind: str, file_path: Path | str, *, status: str = "approved") -> dict[str, Any]:
    bid = core_io.validate_identifier(beat_id, "beat_id")
    if kind not in VALID_KINDS:
        raise ValueError(f"kind must be one of {', '.join(VALID_KINDS)} (got {kind!r})")
    if status not in VALID_STATUSES:
        raise ValueError(f"status must be one of {', '.join(VALID_STATUSES)} (got {status!r})")
    project = Path(project_dir).resolve()
    target, rel_posix = _resolve_project_file(project, file_path, "file")
    if not target.is_file():
        raise ValueError(f"file does not exist: {target}")
    digest, state_path = core_io.sha256_file(target), project / STATE_FILE
    state = load_state(project) if state_path.is_file() else {"schema": STATE_SCHEMA, "beats": {}}
    entry = {"kind": kind, "status": status, "path": rel_posix, "sha256": digest, "updated_utc": _utc_now()}
    state["beats"][bid] = entry
    core_io.atomic_write_json(state_path, state)
    if not telemetry_suppressed() or (project / MISEN_DIR).is_dir():
        record_telemetry(project, "approve", beat_id=bid, rel_path=rel_posix, sha256_12=digest[:12], ok=True)
        if kind == "prose":
            save_checked_snapshot(target, target.read_text(encoding="utf-8-sig"), beat_id=bid)
    return {"beat_id": bid, **entry}

def approved_objects(project_dir: Path | str) -> list[dict[str, Any]]:
    project = Path(project_dir).resolve()
    objects: list[dict[str, Any]] = []
    for raw_id, entry in load_state(project)["beats"].items():
        bid = core_io.validate_identifier(raw_id, "beat_id")
        if not isinstance(entry, dict):
            raise ValueError(f"beats[{bid}]: object required")
        if (kind := entry.get("kind")) not in VALID_KINDS:
            raise ValueError(f"beats[{bid}]: invalid kind {kind!r}")
        if entry.get("status") != "approved":
            continue
        if not isinstance(raw_path := entry.get("path"), str):
            raise ValueError(f"beats[{bid}]: missing path")
        _, rel_posix = _resolve_project_file(project, raw_path, f"beats[{bid}].path")
        if not isinstance(digest := entry.get("sha256"), str) or not digest:
            raise ValueError(f"beats[{bid}]: missing sha256")
        objects.append({"beat_id": bid, "kind": kind, "object_path": rel_posix, "sha256": digest})
    return objects

def project_status(project_dir: Path | str) -> dict[str, Any]:
    project_meta, beats = load_project(project_dir), load_state(project_dir)["beats"]
    return {"ok": True, "project": project_meta, "beats": beats,
            "counts": {"total": len(beats),
                       "approved": sum(1 for b in beats.values() if isinstance(b, dict) and b.get("status") == "approved"),
                       "draft": sum(1 for b in beats.values() if isinstance(b, dict) and b.get("status") == "draft"),
                       "prose": sum(1 for b in beats.values() if isinstance(b, dict) and b.get("kind") == "prose"),
                       "visual": sum(1 for b in beats.values() if isinstance(b, dict) and b.get("kind") == "visual")}}

def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))

def _input_error(exc: Exception) -> int:
    print(json.dumps({"ok": False, "errors": [str(exc)]}, ensure_ascii=False), file=sys.stderr)
    return 2

def _cmd_init(args) -> int:
    try:
        meta = init_project(args.project, args.slug, mode=args.mode, release_track=args.release_track,
                            genre_profile=args.genre_profile, template_id=args.template_id)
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
