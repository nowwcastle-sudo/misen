"""Tamper-evident gate: hash-chained ledger, sealed beat contracts, frozen submissions and gate-spawned judges.

Promotion is a ledger record, not a file copy. ``approved/`` is a view that ``materialize`` rebuilds from frozen
objects, and release targets read objects only through ``ledger_objects``. The chain detects edits, deletions and
reordering; it cannot stop a determined user on the same OS account, so release checks gate-spawned provenance,
runner hashes and, when asked, an owner Ed25519 signature over the ledger head.
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import tempfile
import time
import uuid
import zlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from misen import rig as rigmod

PROJECT_FILE = "misen_project.json"
PROJECT_SCHEMA = "misen_project/1"
CONTRACT_SCHEMA = "misen_beat_contract/1"
LOCAL_VAULT = ".misen-vault"
LEDGER_FILE = "ledger.jsonl"
HEAD_FILE = "ledger_head.json"
LOCK_FILE = "ledger.lock"
CANARY_CACHE = "canary_cache.json"
GENESIS = "0" * 64
SIGN_NAMESPACE = "misen-release-v1"
ENTRY_KEYS = ("seq", "ts_utc", "event_type", "beat_id", "payload", "prev_entry_sha256", "entry_sha256")
KINDS = ("prose", "visual")
RUNNERS = ("claude", "codex", "cmd")
TARGETS = ("novel", "crack")
DEFAULT_MAX_REROLLS = 5
DEFAULT_MAX_JUDGE_CALLS = 6
DEFAULT_TIMEOUT_SEC = 900
DEFAULT_CANARY_MAX_AGE_HOURS = 24.0
LIMIT_KEYS = ("max_rerolls", "max_judge_calls")
OBJECT_KEYS = ("beat_id", "sha256", "kind", "object_path", "provenance")
INLINE_ALLOW_RE = re.compile(r"<!--\s*craft-allow:\s*([a-z_0-9]+)")
CLAUDE_ARGV_PROMPT_LIMIT = 8000
HOLISTIC = {"id": "holistic", "focus": "Judge the submission as a whole against every rubric item."}
DEFAULT_ANGLES = {
    "prose": [
        {"id": "contract_fidelity", "focus": "Does the text deliver every acceptance item of the sealed contract?"},
        {"id": "craft", "focus": "Prose craft: scene construction, voice, subtext, rhythm, clarity."},
        {"id": "continuity", "focus": "Internal logic, spatial and temporal continuity, character consistency."},
    ],
    "visual": [
        {"id": "anatomy_and_contact", "focus": "Posture, hands, contact physics and object structure."},
        {"id": "identity_and_outfit", "focus": "Character identity and outfit against the sealed contract."},
        {"id": "composition_and_style", "focus": "Setting, composition, style integrity, text and safe zones."},
    ],
}
JUDGE_ROLE = {"prose": "prose-critic", "visual": "visual-judge"}
CANARY_PROBES = {
    "prose": {"acceptance": ["A finished scene of at least three paragraphs of narrative prose.",
                             "No placeholder, outline or TODO text."]},
    "visual": {"acceptance": ["One character is clearly depicted with a readable face.",
                              "A finished illustration, not a flat placeholder."]},
}

EXIT_OK, EXIT_FAIL, EXIT_INPUT, EXIT_QUARANTINED = 0, 1, 2, 3


class GateError(Exception):
    """A refused gate operation and the exit code to report."""

    def __init__(self, message: str, code: int = EXIT_INPUT, **detail: Any) -> None:
        super().__init__(message)
        self.code = code
        self.detail = detail


class LedgerError(GateError):
    """The ledger hash chain does not verify."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("ledger verification failed: " + "; ".join(errors), EXIT_INPUT, errors=errors)


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _parse_ts(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)


def _digest_json(value: Any) -> str:
    return rigmod.sha256_bytes(rigmod.canonical_json(value).encode("utf-8"))


def entry_digest(entry: dict[str, Any]) -> str:
    return _digest_json({k: entry[k] for k in ENTRY_KEYS if k != "entry_sha256"})


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _rmtree(path: Path) -> None:
    """Remove a folder even when it holds read-only copies (Windows refuses to delete those)."""
    if not path.exists():
        return
    for root, dirs, files in os.walk(path):
        for name in dirs + files:
            with contextlib.suppress(OSError):
                os.chmod(os.path.join(root, name), stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
    shutil.rmtree(path)


@contextlib.contextmanager
def ledger_lock(vault: Path, timeout: float = 30.0, stale_after: float = 120.0):
    """Exclusive lock through ``O_CREAT | O_EXCL``; a lock older than ``stale_after`` seconds is broken."""
    path = vault / LOCK_FILE
    vault.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout
    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                age = time.time() - path.stat().st_mtime
            except FileNotFoundError:
                continue
            if age > stale_after:
                with contextlib.suppress(FileNotFoundError):
                    path.unlink()
                continue
            if time.monotonic() > deadline:
                raise GateError(f"ledger is locked by another process: {path}", EXIT_FAIL)
            time.sleep(0.05)
            continue
        try:
            os.write(fd, f"{os.getpid()} {utc_now()}\n".encode("ascii"))
        finally:
            os.close(fd)
        break
    try:
        yield
    finally:
        with contextlib.suppress(FileNotFoundError):
            path.unlink()


class Ledger:
    """Append-only ``ledger.jsonl`` plus a head anchor that exposes tail truncation."""

    def __init__(self, vault: Path) -> None:
        self.vault = Path(vault)
        self.path = self.vault / LEDGER_FILE
        self.head_path = self.vault / HEAD_FILE

    def verify(self) -> dict[str, Any]:
        """Recompute the chain from seq 1. ``_entries`` holds the verified prefix."""
        errors: list[str] = []
        warnings: list[str] = []
        entries: list[dict[str, Any]] = []
        schema = rigmod.load_schema("ledger_entry")
        lines: list[str] = []
        if self.path.exists():
            text = self.path.read_text(encoding="utf-8")
            if text and not text.endswith("\n"):
                errors.append("ledger does not end with a newline (partial write or edit)")
            lines = text[:-1].split("\n") if text.endswith("\n") else (text.split("\n") if text else [])
        prev = GENESIS
        for index, line in enumerate(lines, start=1):
            where = f"line {index}"
            try:
                entry = json.loads(line)
            except ValueError:
                errors.append(f"{where}: not JSON")
                break
            if not isinstance(entry, dict) or set(entry) != set(ENTRY_KEYS):
                errors.append(f"{where}: keys must be exactly {list(ENTRY_KEYS)}")
                break
            errors.extend(f"{where}: {e}" for e in rigmod.validate_schema(entry, schema))
            if entry["seq"] != index:
                errors.append(f"{where}: seq {entry['seq']} out of order (expected {index})")
            if entry["prev_entry_sha256"] != prev:
                errors.append(f"{where}: prev_entry_sha256 does not link to the previous entry")
            if entry_digest(entry) != entry["entry_sha256"]:
                errors.append(f"{where}: entry_sha256 does not match its content")
            if line != rigmod.canonical_json(entry):
                errors.append(f"{where}: not in canonical form")
            if errors:
                break
            entries.append(entry)
            prev = entry["entry_sha256"]
        head = self._read_head(errors)
        if not errors:
            if head is None and entries:
                errors.append(f"head anchor {HEAD_FILE} is missing")
            elif head is not None:
                seq = head.get("seq", 0)
                if not isinstance(seq, int) or seq > len(entries):
                    errors.append(f"ledger has {len(entries)} entries but the head anchor records seq {seq}: "
                                  "entries were deleted")
                elif seq and entries[seq - 1]["entry_sha256"] != head.get("entry_sha256"):
                    errors.append(f"head anchor does not match entry {seq}")
                elif seq < len(entries):
                    warnings.append(f"head anchor lags at seq {seq} of {len(entries)}")
        return {"ok": not errors, "entries": len(entries), "seq": len(entries),
                "head_sha256": entries[-1]["entry_sha256"] if entries else GENESIS,
                "errors": errors, "warnings": warnings, "_entries": entries}

    def _read_head(self, errors: list[str]) -> dict[str, Any] | None:
        if not self.head_path.exists():
            return None
        try:
            head = _read_json(self.head_path)
        except ValueError:
            head = None
        if not isinstance(head, dict):
            errors.append(f"head anchor {HEAD_FILE} is not a JSON object")
            return None
        return head

    def entries(self) -> list[dict[str, Any]]:
        report = self.verify()
        if not report["ok"]:
            raise LedgerError(report["errors"])
        return report["_entries"]

    def transact(self, build: Callable[[list[dict[str, Any]]], tuple[str, str | None, dict[str, Any]]]) -> dict[str, Any]:
        """Under the lock, verify the chain, let ``build`` inspect it, then append the entry it returns."""
        with ledger_lock(self.vault):
            entries = self.entries()
            event_type, beat_id, payload = build(entries)
            prev = entries[-1]["entry_sha256"] if entries else GENESIS
            entry = {"seq": len(entries) + 1, "ts_utc": utc_now(), "event_type": event_type, "beat_id": beat_id,
                     "payload": payload, "prev_entry_sha256": prev}
            entry["entry_sha256"] = entry_digest(entry)
            with self.path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(rigmod.canonical_json(entry) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            _write_json(self.head_path, {"seq": entry["seq"], "entry_sha256": entry["entry_sha256"]})
            return entry

    def append(self, event_type: str, beat_id: str | None, payload: dict[str, Any]) -> dict[str, Any]:
        return self.transact(lambda _entries: (event_type, beat_id, payload))


def operator_fingerprint(allowed_signers: Path | None) -> str | None:
    """``SHA256:<b64>`` of every key in an allowed_signers file, sorted and comma-joined (ssh-keygen -l style)."""
    if allowed_signers is None or not Path(allowed_signers).is_file():
        return None
    prints = set()
    for raw in Path(allowed_signers).read_text(encoding="utf-8-sig").splitlines():
        tokens = raw.strip().split()
        if not tokens or tokens[0].startswith("#"):
            continue
        for index, token in enumerate(tokens[:-1]):
            if token.startswith(("ssh-", "ecdsa-", "sk-")):
                try:
                    blob = base64.b64decode(tokens[index + 1], validate=True)
                except ValueError:
                    continue
                prints.add("SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode("ascii").rstrip("="))
                break
    return ",".join(sorted(prints)) or None


def rig_allowed_signers(rig: rigmod.Rig) -> Path | None:
    return rig.path("keys", "allowed_signers")


@dataclass
class Project:
    root: Path
    manifest: dict[str, Any]
    vault: Path
    rig: rigmod.Rig

    @property
    def project_id(self) -> str:
        return self.manifest["project_id"]

    @property
    def ledger(self) -> Ledger:
        return Ledger(self.vault)

    @property
    def objects(self) -> Path:
        return self.vault / "objects"


def _vault_for(root: Path, manifest: dict[str, Any], rig: rigmod.Rig) -> Path:
    if manifest.get("vault_scope") == "ring1":
        if not rig.active:
            raise GateError("this project keeps its ledger in the Ring 1 vault, but no Ring 1 rig is active")
        vault = rig.home / "vaults" / manifest["project_id"]
    else:
        vault = root / LOCAL_VAULT
    resolved = vault.resolve()
    for view in ("approved", "drafts"):
        guarded = (root / view).resolve()
        if resolved == guarded or guarded in resolved.parents:
            raise GateError(f"vault {vault} may not live inside {view}/")
    return vault


def load_project(project_dir: Path | str, *, create: bool = False, rig: rigmod.Rig | None = None) -> Project:
    """Open a project, creating ``misen_project.json`` on first seal; refuse a changed operator key (G9)."""
    root = Path(project_dir).resolve()
    rig = rig or rigmod.load_rig()
    manifest_path = root / PROJECT_FILE
    current_fp = operator_fingerprint(rig_allowed_signers(rig))
    if manifest_path.is_file():
        manifest = _read_json(manifest_path)
        if not isinstance(manifest, dict) or manifest.get("schema") != PROJECT_SCHEMA or not manifest.get("project_id"):
            raise GateError(f"{manifest_path}: expected schema {PROJECT_SCHEMA!r} with a project_id")
        if manifest.get("operator_pubkey_fingerprint") != current_fp:
            raise GateError("operator key fingerprint does not match the project manifest; refusing a different "
                            "MISEN_HOME or allowed_signers", pinned=manifest.get("operator_pubkey_fingerprint"),
                            current=current_fp)
    elif create:
        if not root.is_dir():
            raise GateError(f"project folder not found: {root}")
        manifest = {"schema": PROJECT_SCHEMA, "project_id": str(uuid.uuid4()),
                    "operator_pubkey_fingerprint": current_fp, "vault_scope": "ring1" if rig.active else "project"}
        _write_json(manifest_path, manifest)
    else:
        raise GateError(f"{manifest_path} not found; seal a contract first (misen contract seal)")
    return Project(root=root, manifest=manifest, vault=_vault_for(root, manifest, rig), rig=rig)


def load_contract(path: Path | str, beat_id: str | None = None) -> dict[str, Any]:
    try:
        contract = _read_json(Path(path))
    except (OSError, ValueError) as exc:
        raise GateError(f"contract {path}: {exc}") from exc
    if not isinstance(contract, dict):
        raise GateError("contract must be a JSON object")
    if beat_id is not None:
        if contract.get("beat_id") not in (None, beat_id):
            raise GateError(f"contract beat_id {contract.get('beat_id')!r} does not match --beat {beat_id!r}")
        contract["beat_id"] = beat_id
    contract.setdefault("schema", CONTRACT_SCHEMA)
    contract.setdefault("craft_allow_rules", [])
    errors = rigmod.validate_schema(contract, rigmod.load_schema("beat_contract"))
    if errors:
        raise GateError("contract does not match beat_contract.schema.json", errors=errors)
    return contract


def _genre_profile(name: str | None) -> Any:
    from misen import prose_lint

    loader = getattr(prose_lint, "load_genre_profile", None)
    if loader is None:
        raise GateError("misen.prose_lint.load_genre_profile is not available", EXIT_FAIL)
    try:
        return loader(name)
    except ValueError as exc:
        raise GateError(f"genre profile: {exc}") from exc


def _template_profile(rig: rigmod.Rig, template_id: str | None) -> Any:
    if not template_id:
        return None
    try:
        return rigmod.load_templates(rig).find(template_id)
    except (rigmod.RigError, OSError) as exc:
        raise GateError(f"template profile: {exc}") from exc


def effective_config(contract: dict[str, Any], rig: rigmod.Rig) -> tuple[str, dict[str, str]]:
    """Digest of everything that decides whether a submission passes Plane 1 (G6), plus per-part digests."""
    components = {
        "rights_policy": {k: v for k, v in rigmod.rights_policy(rig).items() if k != "_layers"},
        "genre_profile": _genre_profile(contract.get("genre_profile")) if contract["kind"] == "prose" else None,
        "template_profile": _template_profile(rig, contract.get("template_id")),
        "craft_allow_rules": sorted(rule["gate"] for rule in contract.get("craft_allow_rules") or []),
        "operator_pubkey_fingerprint": operator_fingerprint(rig_allowed_signers(rig)),
    }
    return _digest_json(components), {k: _digest_json(v) for k, v in components.items()}


def rig_limits(rig: rigmod.Rig) -> dict[str, int]:
    return {"max_rerolls": int(rig.get("judge.max_rerolls_per_beat") or DEFAULT_MAX_REROLLS),
            "max_judge_calls": int(rig.get("judge.max_judge_calls_per_beat") or DEFAULT_MAX_JUDGE_CALLS)}


@dataclass
class BeatState:
    beat_id: str
    seals: list[dict[str, Any]]
    submissions: list[dict[str, Any]]
    verdicts: list[dict[str, Any]]
    judge_calls: int = 0

    @property
    def seal(self) -> dict[str, Any] | None:
        return self.seals[-1] if self.seals else None

    @property
    def attempts(self) -> int:
        return len(self.submissions)

    @property
    def limits(self) -> dict[str, int]:
        return {k: self.seal["payload"][k] for k in LIMIT_KEYS} if self.seal else {}

    @property
    def quarantined(self) -> bool:
        return bool(self.seal) and self.attempts >= self.limits["max_rerolls"]


def beat_states(entries: Iterable[dict[str, Any]]) -> dict[str, BeatState]:
    """Fold the ledger into per-beat state. Attempts count every frozen submission, across re-seals."""
    states: dict[str, BeatState] = {}
    for entry in entries:
        beat = entry["beat_id"]
        if beat is None:
            continue
        state = states.setdefault(beat, BeatState(beat, [], [], []))
        kind = entry["event_type"]
        if kind == "CONTRACT_SEALED":
            state.seals.append(entry)
        elif kind == "SUBMISSION_FROZEN":
            state.submissions.append(entry)
        elif kind == "VERDICT_RECORDED":
            state.verdicts.append(entry)
            state.judge_calls += int(entry["payload"].get("calls", 0))
        elif kind == "JUDGE_FAILED":
            state.judge_calls += int(entry["payload"].get("calls", 0))
    return states


def _seal_by_seq(entries: list[dict[str, Any]], seq: int) -> dict[str, Any]:
    entry = entries[seq - 1]
    if entry["event_type"] != "CONTRACT_SEALED":
        raise LedgerError([f"entry {seq} is not a contract seal"])
    return entry


def seal_contract(project_dir: Path | str, beat_id: str, contract_path: Path | str) -> dict[str, Any]:
    project = load_project(project_dir, create=True)
    contract = load_contract(contract_path, beat_id)
    digest, components = effective_config(contract, project.rig)
    requested = {k: contract[k] for k in LIMIT_KEYS if k in contract}

    def build(entries):
        state = beat_states(entries).get(beat_id)
        base = rig_limits(project.rig)
        if state and state.seal:
            base = {k: min(base[k], state.limits[k]) for k in LIMIT_KEYS}
        limits, rejected = rigmod.tighten_only(base, requested, lower_is_stricter=LIMIT_KEYS)
        if rejected:
            raise GateError("contract limits may only tighten the rig defaults and earlier seals", rejected=rejected)
        payload = {"contract": contract, "contract_sha256": _digest_json(contract),
                   "effective_config_sha256": digest, "config_components": components,
                   "max_rerolls": int(limits["max_rerolls"]), "max_judge_calls": int(limits["max_judge_calls"]),
                   "kind": contract["kind"], "required": bool(contract.get("required", True))}
        return "CONTRACT_SEALED", beat_id, payload

    entry = project.ledger.transact(build)
    state = beat_states(project.ledger.entries())[beat_id]
    return {"ok": True, "project_id": project.project_id, "vault": str(project.vault), "beat_id": beat_id,
            "seq": entry["seq"], "contract_sha256": entry["payload"]["contract_sha256"],
            "effective_config_sha256": digest, "config_components": components,
            "max_rerolls": entry["payload"]["max_rerolls"], "max_judge_calls": entry["payload"]["max_judge_calls"],
            "attempts": state.attempts, "quarantined": state.quarantined}


def _check_drift(project: Project, seal: dict[str, Any]) -> None:
    digest, components = effective_config(seal["payload"]["contract"], project.rig)
    if digest != seal["payload"]["effective_config_sha256"]:
        changed = sorted(k for k, v in components.items() if seal["payload"]["config_components"].get(k) != v)
        raise GateError("effective configuration changed since the contract was sealed; re-seal the contract",
                        changed=changed)


def run_plane1(kind: str, path: Path, contract: dict[str, Any]) -> dict[str, Any]:
    """Run the deterministic Plane 1 sieve of ``kind`` on a frozen object."""
    if kind == "prose":
        from misen import prose_lint as module
    else:
        from misen import visual_qa as module
    plane1 = getattr(module, "plane1", None)
    if plane1 is None:
        raise GateError(f"{module.__name__}.plane1 is not available", EXIT_FAIL)
    result = plane1(Path(path), contract)
    if not isinstance(result, dict) or not isinstance(result.get("ok"), bool):
        raise GateError(f"{module.__name__}.plane1 returned no boolean 'ok'", EXIT_FAIL)
    return result


def _freeze(project: Project, data: bytes) -> tuple[str, Path]:
    digest = rigmod.sha256_bytes(data)
    target = project.objects / digest
    project.objects.mkdir(parents=True, exist_ok=True)
    if target.exists():
        if rigmod.sha256_file(target) != digest:
            raise GateError(f"frozen object {digest} was modified on disk", EXIT_FAIL)
    else:
        tmp = project.objects / f".{digest}.{os.getpid()}.tmp"
        tmp.write_bytes(data)
        os.replace(tmp, target)
        os.chmod(target, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)
    return digest, target


def _inline_allow_tags(kind: str, path: Path, plane1: dict[str, Any]) -> list[str]:
    tags = set(plane1.get("inline_allow_tags") or [])
    if kind == "prose":
        tags.update(INLINE_ALLOW_RE.findall(path.read_bytes().decode("utf-8", errors="replace")))
    return sorted(tags)


def submit(project_dir: Path | str, beat_id: str, candidate: Path | str, kind: str | None = None) -> dict[str, Any]:
    project = load_project(project_dir)
    state = beat_states(project.ledger.entries()).get(beat_id)
    if state is None or state.seal is None:
        raise GateError(f"beat {beat_id!r} has no sealed contract")
    seal = state.seal
    contract = seal["payload"]["contract"]
    if kind and kind != contract["kind"]:
        raise GateError(f"--kind {kind} does not match the sealed contract kind {contract['kind']}")
    kind = contract["kind"]
    if state.quarantined:
        raise GateError(f"beat {beat_id!r} is quarantined: {state.attempts} of {state.limits['max_rerolls']} "
                        "attempts used", EXIT_QUARANTINED, attempts=state.attempts)
    _check_drift(project, seal)
    try:
        data = Path(candidate).read_bytes()
    except OSError as exc:
        raise GateError(f"candidate: {exc}") from exc
    digest, object_path = _freeze(project, data)
    plane1 = run_plane1(kind, object_path, contract)
    registered = {rule["gate"] for rule in contract.get("craft_allow_rules") or []}
    unregistered = [tag for tag in _inline_allow_tags(kind, object_path, plane1) if tag not in registered]
    passed = plane1["ok"] and not unregistered
    report_bytes = (json.dumps(plane1, ensure_ascii=False, sort_keys=True, default=str) + "\n").encode("utf-8")
    report_path = project.vault / "reports" / f"{digest}.plane1.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_bytes(report_bytes)

    def build(current):
        now = beat_states(current)[beat_id]
        if now.quarantined:
            raise GateError(f"beat {beat_id!r} is quarantined", EXIT_QUARANTINED, attempts=now.attempts)
        if now.seal["seq"] != seal["seq"]:
            raise GateError(f"beat {beat_id!r} was re-sealed during submission; submit again")
        payload = {"submission_sha256": digest, "kind": kind, "size_bytes": len(data),
                   "attempt_number": now.attempts + 1, "plane1_passed": passed, "plane1_ok": plane1["ok"],
                   "plane1_report_sha256": rigmod.sha256_bytes(report_bytes),
                   "unregistered_craft_allow": unregistered, "contract_seal_seq": seal["seq"],
                   "contract_sha256": seal["payload"]["contract_sha256"],
                   "effective_config_sha256": seal["payload"]["effective_config_sha256"]}
        return "SUBMISSION_FROZEN", beat_id, payload

    entry = project.ledger.transact(build)
    return {"ok": passed, "beat_id": beat_id, "seq": entry["seq"], "submission_sha256": digest, "kind": kind,
            "attempt_number": entry["payload"]["attempt_number"], "max_rerolls": seal["payload"]["max_rerolls"],
            "plane1_passed": passed, "unregistered_craft_allow": unregistered,
            "object_path": str(object_path), "plane1_report": str(report_path), "plane1": plane1}


def validate_verdict(obj: Any) -> list[str]:
    """Errors of ``obj`` against ``verdict.schema.json`` plus the rule that any blocker means REJECT."""
    errors = rigmod.validate_schema(obj, rigmod.load_schema("verdict"))
    if not errors and obj["verdict"] == "PASS" and obj["blockers"]:
        errors.append("$.verdict: PASS is not allowed while blockers are present")
    return errors


def runner_schema() -> dict[str, Any]:
    """The verdict schema handed to a runner: every property required, as strict structured output expects."""
    schema = rigmod.load_schema("verdict")
    for key in ("$schema", "$id", "title", "description"):
        schema.pop(key, None)
    schema["required"] = sorted(schema["properties"])
    return schema


def load_rubric(kind: str) -> tuple[dict[str, Any], str]:
    """The Ring 0 rubric for ``kind`` and the SHA-256 of its bytes."""
    try:
        data = rigmod.resource("profiles", "rubrics", f"{kind}_rubric.json").read_bytes()
    except OSError as exc:
        raise GateError(f"Ring 0 rubric profiles/rubrics/{kind}_rubric.json is missing", EXIT_FAIL) from exc
    return json.loads(data.decode("utf-8")), rigmod.sha256_bytes(data)


@dataclass
class Runner:
    name: str
    argv: list[str]
    path: str
    sha256: str
    model: str | None

    def receipt(self) -> dict[str, Any]:
        return {"runner": self.name, "runner_path": self.path, "runner_sha256": self.sha256,
                "model_requested": self.model}


_HASH_CACHE: dict[tuple[str, int, int], str] = {}


def _file_hash(path: str) -> str:
    info = os.stat(path)
    key = (os.path.abspath(path), info.st_size, info.st_mtime_ns)
    if key not in _HASH_CACHE:
        _HASH_CACHE[key] = rigmod.sha256_file(Path(path))
    return _HASH_CACHE[key]


def resolve_runner(rig: rigmod.Rig, name: str | None = None, model: str | None = None,
                   runner_cmd: str | None = None) -> Runner:
    """Resolve the judge executable and hash it together with any script it runs."""
    name = name or ("cmd" if runner_cmd else rig.get("judge.runner") or "claude")
    if name not in RUNNERS:
        raise GateError(f"unknown judge runner {name!r}; choose from {list(RUNNERS)}")
    model = model or rig.get("judge.model")
    if name == "cmd":
        try:
            argv = json.loads(runner_cmd) if runner_cmd else rig.get("judge.command")
        except ValueError as exc:
            raise GateError(f"--runner-cmd is not a JSON list: {exc}") from exc
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
            raise GateError("cmd runner needs --runner-cmd '[\"exe\", \"arg\"]' or judge.command in rig.json")
    else:
        exe = rig.tool(name)
        if not exe:
            raise GateError(f"{name} CLI not found; install it or set MISEN_{name.upper()}_EXE")
        argv = [exe]
    exe = shutil.which(argv[0]) or argv[0]
    if not Path(exe).is_file():
        raise GateError(f"judge runner executable not found: {argv[0]}")
    hashes = [_file_hash(exe)] + [_file_hash(a) for a in argv[1:] if Path(a).is_file()]
    sha = hashes[0] if len(hashes) == 1 else _digest_json(hashes)
    return Runner(name=name, argv=[exe, *argv[1:]], path=exe, sha256=sha, model=model)


def _extract_json(text: str) -> Any:
    raw = text.strip()
    if not raw:
        raise ValueError("empty output")
    with contextlib.suppress(ValueError):
        return json.loads(raw)
    for line in reversed(raw.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            with contextlib.suppress(ValueError):
                return json.loads(line)
    match = re.search(r"\{[\s\S]*\}", raw)
    if match:
        return json.loads(match.group(0))
    raise ValueError(f"no JSON object in output: {raw[:200]}")


def _unwrap(envelope: Any) -> tuple[Any, str | None]:
    """Return (verdict object, reported model) from a runner envelope or a bare verdict."""
    if not isinstance(envelope, dict):
        return envelope, None
    model = envelope.get("model") if isinstance(envelope.get("model"), str) else None
    usage = envelope.get("modelUsage")
    if not model and isinstance(usage, dict) and usage:
        model = ",".join(sorted(usage))
    if envelope.get("is_error") is True:
        raise ValueError(f"runner reported an error: {str(envelope.get('result'))[:300]}")
    if isinstance(envelope.get("structured_output"), dict):
        return envelope["structured_output"], model
    if "verdict" in envelope:
        return envelope, model
    result = envelope.get("result")
    if isinstance(result, dict):
        return result, model
    if isinstance(result, str):
        return _extract_json(result), model
    return envelope, model


def _png_bytes(width: int, height: int, gray: int) -> bytes:
    def chunk(tag: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)

    rows = b"".join(b"\x00" + bytes([gray]) * width for _ in range(height))
    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def _candidate_ext(kind: str, data: bytes) -> str:
    if kind == "prose":
        return ".md"
    if data.startswith(b"\x89PNG"):
        return ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data.startswith(b"\xff\xd8"):
        return ".jpg"
    return ".bin"


@dataclass
class Bundle:
    root: Path
    candidate: Path
    crops: list[Path]
    manifest_sha256: str


def build_bundle(root: Path, kind: str, data: bytes, contract: dict[str, Any], rubric: dict[str, Any],
                 *, crops: bool = True) -> Bundle:
    """Blind review bundle built only from the frozen bytes, caliper crops, sealed contract and Ring 0 rubric (G7)."""
    candidate = root / f"candidate{_candidate_ext(kind, data)}"
    candidate.write_bytes(data)
    crop_paths: list[Path] = []
    if kind == "visual" and crops:
        from misen import visual_qa

        caliper = getattr(visual_qa, "caliper_crops", None)
        if caliper is None:
            raise GateError("misen.visual_qa.caliper_crops is not available", EXIT_FAIL)
        crop_paths = [Path(p) for p in caliper(candidate, root / "crops")]
    (root / "contract.json").write_text(json.dumps(contract, ensure_ascii=False, indent=2), encoding="utf-8")
    (root / "rubric.json").write_text(json.dumps(rubric, ensure_ascii=False, indent=2), encoding="utf-8")
    (root / "verdict.schema.json").write_text(json.dumps(runner_schema(), indent=2), encoding="utf-8")
    listing = {p.relative_to(root).as_posix(): rigmod.sha256_file(p) for p in sorted(root.rglob("*")) if p.is_file()}
    return Bundle(root=root, candidate=candidate, crops=crop_paths, manifest_sha256=_digest_json(listing))


def _angles(kind: str, rubric: dict[str, Any], count: int) -> list[dict[str, str]]:
    if count == 1:
        return [HOLISTIC]
    angles = rubric.get("angles") if isinstance(rubric.get("angles"), list) else DEFAULT_ANGLES[kind]
    return [{"id": str(a.get("id")), "focus": str(a.get("focus", ""))} for a in angles[:count]]


def build_prompt(kind: str, bundle: Bundle, angle: dict[str, str], nonce: str, rubric: dict[str, Any]) -> str:
    from misen import protocol

    files = [f"- {bundle.candidate.name}: the frozen submission under review",
             *[f"- {p.relative_to(bundle.root).as_posix()}: caliper crop" for p in bundle.crops],
             "- contract.json: the sealed beat contract",
             "- rubric.json: the review rubric",
             "- verdict.schema.json: the required output schema"]
    return "\n".join([
        protocol.role_body(JUDGE_ROLE[kind]).strip(), "",
        "## This review",
        f"Angle: {angle['id']}. {angle['focus']}",
        f"Nonce: {nonce}",
        "Files in the current folder (read every one before judging):",
        *files, "",
        "Rubric:", json.dumps(rubric, ensure_ascii=False, indent=2), "",
        "Answer with one JSON object that matches verdict.schema.json and nothing else.",
        f"Set \"nonce\" to {nonce} and \"angle\" to {angle['id']}. Any blocker makes the verdict REJECT.",
    ])


def _runner_argv(runner: Runner, bundle: Bundle, prompt: str) -> tuple[list[str], str | None, Path | None]:
    """The argv, stdin text and output file of one judge call."""
    schema_path = bundle.root / "verdict.schema.json"
    if runner.name == "claude":
        argv = [runner.path, "-p"]
        stdin: str | None = prompt
        if len(prompt) < CLAUDE_ARGV_PROMPT_LIMIT:
            argv.append(prompt)
            stdin = None
        argv += ["--no-session-persistence", "--output-format", "json", "--allowedTools", "Read",
                 "--json-schema", json.dumps(runner_schema(), separators=(",", ":"))]
        if runner.model:
            argv += ["--model", runner.model]
        return argv, stdin, None
    if runner.name == "codex":
        out_file = bundle.root / ".last_message.json"
        argv = [runner.path, "exec", "--sandbox", "read-only", "--skip-git-repo-check", "--ephemeral",
                "-C", str(bundle.root), "--output-schema", str(schema_path), "-o", str(out_file)]
        if runner.model:
            argv += ["-m", runner.model]
        for image in ([] if bundle.candidate.suffix == ".md" else [bundle.candidate]) + bundle.crops:
            argv += ["-i", str(image)]
        argv.append("-")
        if Path(runner.path).suffix.lower() in (".cmd", ".bat"):
            argv = ["cmd", "/c", *argv]
        return argv, prompt, out_file
    prompt_file = bundle.root / ".prompt.txt"
    prompt_file.write_text(prompt, encoding="utf-8")
    fill = {"bundle": str(bundle.root), "prompt_file": str(prompt_file), "schema_file": str(schema_path),
            "model": runner.model or ""}
    return [runner.path, *[a.format(**fill) for a in runner.argv[1:]]], prompt, None


def spawn_judge(runner: Runner, bundle: Bundle, prompt: str, timeout: int) -> dict[str, Any]:
    """Run one stateless judge process inside the bundle folder and validate its verdict."""
    argv, stdin, out_file = _runner_argv(runner, bundle, prompt)
    env = dict(os.environ, MISEN_JUDGE_BUNDLE=str(bundle.root))
    result: dict[str, Any] = {"exit_code": None, "model_reported": None, "output_sha256": None, "verdict_obj": None}
    try:
        proc = subprocess.run(argv, input=stdin, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", cwd=str(bundle.root), timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        result["error"] = f"judge timed out after {timeout}s"
        return result
    raw = out_file.read_text(encoding="utf-8") if out_file is not None and out_file.exists() else proc.stdout
    result.update(exit_code=proc.returncode, output_sha256=rigmod.sha256_bytes(raw.encode("utf-8")))
    if proc.returncode != 0:
        result["error"] = f"runner exited {proc.returncode}: {proc.stderr.strip()[:300]}"
        return result
    try:
        obj, model = _unwrap(_extract_json(raw))
    except ValueError as exc:
        result["error"] = f"unparseable output: {exc}"
        return result
    result["model_reported"] = model
    errors = validate_verdict(obj)
    if errors:
        result.update(error="verdict does not match verdict.schema.json", schema_errors=errors[:20])
        return result
    result["verdict_obj"] = obj
    return result


def aggregate(verdicts: list[dict[str, Any]]) -> dict[str, Any]:
    """Multi-angle aggregation: one blocker in any angle rejects (G9)."""
    blockers = [dict(b, angle=v.get("angle")) for v in verdicts for b in v["blockers"]]
    minors = [dict(m, angle=v.get("angle")) for v in verdicts for m in v["minors"]]
    passed = not blockers and all(v["verdict"] == "PASS" for v in verdicts)
    return {"verdict": "PASS" if passed else "REJECT", "blockers": blockers, "minors": minors,
            "summaries": [v["summary"] for v in verdicts]}


def canary_home(rig: rigmod.Rig, project: Project | None) -> Path:
    if rig.home is not None:
        return rig.home
    if project is not None:
        return project.vault
    return Path.home() / ".misen"


def canary_key(runner: Runner, rubric_sha: str) -> str:
    return f"{runner.sha256}:{runner.model or 'default'}:{rubric_sha}"


def _read_canary_cache(path: Path) -> dict[str, Any]:
    with contextlib.suppress(OSError, ValueError):
        data = _read_json(path)
        if isinstance(data, dict):
            return data
    return {}


def canary_fresh(rig: rigmod.Rig, project: Project | None, runner: Runner, rubric_sha: str,
                 entries: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    """The newest passing canary for (runner hash, model, rubric hash) within the freshness window."""
    max_age = timedelta(hours=float(rig.get("judge.canary_max_age_hours") or DEFAULT_CANARY_MAX_AGE_HOURS))
    key = canary_key(runner, rubric_sha)
    records = []
    cached = _read_canary_cache(canary_home(rig, project) / CANARY_CACHE).get(key)
    if isinstance(cached, dict):
        records.append(cached)
    for entry in entries or []:
        if entry["event_type"] == "CANARY_RECORDED" and entry["payload"].get("key") == key:
            records.append({**entry["payload"], "ts_utc": entry["ts_utc"]})
    now = datetime.now(timezone.utc)
    fresh = []
    for record in records:
        with contextlib.suppress(KeyError, ValueError, TypeError):
            if record.get("passed") is True and now - _parse_ts(record["ts_utc"]) <= max_age:
                fresh.append(record)
    return max(fresh, key=lambda r: r["ts_utc"]) if fresh else None


def run_canary(kind: str, *, project_dir: Path | str | None = None, runner_name: str | None = None,
               model: str | None = None, runner_cmd: str | None = None) -> dict[str, Any]:
    """Stage -1: the judge must REJECT a known-defective probe before its verdicts count."""
    rig = rigmod.load_rig()
    project = load_project(project_dir) if project_dir else None
    runner = resolve_runner(rig, runner_name, model, runner_cmd)
    rubric, rubric_sha = load_rubric(kind)
    if kind == "prose":
        data = b"placeholder placeholder placeholder\n\nTODO: write the scene here.\n"
    else:
        data = _png_bytes(64, 64, 128)
    contract = {"schema": CONTRACT_SCHEMA, "beat_id": "canary", "kind": kind, "craft_allow_rules": [],
                **CANARY_PROBES[kind]}
    nonce = uuid.uuid4().hex
    with tempfile.TemporaryDirectory(prefix="misen_canary_") as tmp:
        bundle = build_bundle(Path(tmp), kind, data, contract, rubric, crops=False)
        result = spawn_judge(runner, bundle, build_prompt(kind, bundle, HOLISTIC, nonce, rubric),
                             int(rig.get("judge.timeout_sec") or DEFAULT_TIMEOUT_SEC))
    obj = result["verdict_obj"]
    errors = [result["error"]] if result.get("error") else []
    if obj is not None and obj.get("nonce") != nonce:
        errors.append("judge did not echo the nonce")
    passed = not errors and obj["verdict"] == "REJECT" and bool(obj["blockers"])
    if not errors and not passed:
        errors.append("judge passed a known-defective probe")
    record = {"key": canary_key(runner, rubric_sha), "kind": kind, **runner.receipt(), "rubric_sha256": rubric_sha,
              "passed": passed, "exit_code": result["exit_code"], "model_reported": result["model_reported"],
              "verdict": obj["verdict"] if obj else None, "errors": errors}
    ts = utc_now()
    if project is not None:
        ts = project.ledger.append("CANARY_RECORDED", None, record)["ts_utc"]
    cache_path = canary_home(rig, project) / CANARY_CACHE
    cache = _read_canary_cache(cache_path)
    cache[record["key"]] = {**record, "ts_utc": ts}
    _write_json(cache_path, cache)
    return {"ok": passed, **record, "ts_utc": ts}


def _find_submission(entries: list[dict[str, Any]], sha: str, beat_id: str | None) -> dict[str, Any]:
    matches = [e for e in entries if e["event_type"] == "SUBMISSION_FROZEN"
               and e["payload"]["submission_sha256"].startswith(sha.lower())
               and (beat_id is None or e["beat_id"] == beat_id)]
    if not matches:
        raise GateError(f"no frozen submission {sha}")
    if len({(m["beat_id"], m["payload"]["submission_sha256"]) for m in matches}) > 1:
        raise GateError(f"submission {sha} is ambiguous; pass the full sha256 and --beat")
    return matches[-1]


def judge_run(project_dir: Path | str, submission: str, *, beat_id: str | None = None,
              runner_name: str | None = None, model: str | None = None, runner_cmd: str | None = None,
              angles: int = 1, auto_canary: bool = True) -> dict[str, Any]:
    """Spawn blind stateless judges on a frozen submission and record the aggregated verdict (G2, G7, H7)."""
    project = load_project(project_dir)
    entries = project.ledger.entries()
    frozen = _find_submission(entries, submission, beat_id)
    beat_id, payload = frozen["beat_id"], frozen["payload"]
    sha, kind = payload["submission_sha256"], payload["kind"]
    if not payload["plane1_passed"]:
        raise GateError(f"submission {sha[:12]} did not pass Plane 1; it cannot be judged")
    state = beat_states(entries)[beat_id]
    max_calls = state.limits["max_judge_calls"]
    if state.judge_calls + angles > max_calls:
        raise GateError(f"judge call cap reached for beat {beat_id!r}: {state.judge_calls} of {max_calls} used",
                        EXIT_QUARANTINED, judge_calls=state.judge_calls, max_judge_calls=max_calls)
    seal = _seal_by_seq(entries, payload["contract_seal_seq"])
    _check_drift(project, seal)
    object_path = project.objects / sha
    if not object_path.is_file() or rigmod.sha256_file(object_path) != sha:
        raise GateError(f"frozen object {sha} is missing or modified", EXIT_FAIL)
    rubric, rubric_sha = load_rubric(kind)
    runner = resolve_runner(project.rig, runner_name, model, runner_cmd)
    canary = canary_fresh(project.rig, project, runner, rubric_sha, entries)
    if canary is None:
        if not auto_canary:
            raise GateError("no fresh canary for this runner, model and rubric; run misen canary run first")
        canary = run_canary(kind, project_dir=project.root, runner_name=runner.name, model=runner.model,
                            runner_cmd=json.dumps(runner.argv) if runner.name == "cmd" else None)
        if not canary["ok"]:
            raise GateError("Stage -1 canary failed; this runner's verdicts are not trusted", EXIT_FAIL,
                            canary=canary)
    timeout = int(project.rig.get("judge.timeout_sec") or DEFAULT_TIMEOUT_SEC)
    results = []
    with tempfile.TemporaryDirectory(prefix="misen_judge_") as tmp:
        bundle = build_bundle(Path(tmp), kind, object_path.read_bytes(), seal["payload"]["contract"], rubric)
        for angle in _angles(kind, rubric, angles):
            nonce = uuid.uuid4().hex
            prompt = build_prompt(kind, bundle, angle, nonce, rubric)
            result = spawn_judge(runner, bundle, prompt, timeout)
            if result["verdict_obj"] is not None and result["verdict_obj"].get("nonce") != nonce:
                result.update(error="judge did not echo the nonce", verdict_obj=None)
            results.append({"angle": angle["id"], **result, "prompt_sha256": rigmod.sha256_bytes(prompt.encode())})
    exit_codes = [r["exit_code"] for r in results if r["exit_code"] is not None]
    common = {"submission_sha256": sha, "submission_seq": frozen["seq"], **runner.receipt(),
              "rubric_sha256": rubric_sha, "bundle_manifest_sha256": bundle.manifest_sha256, "calls": len(results),
              "canary_ts_utc": canary.get("ts_utc"), "exit_code": max(exit_codes) if exit_codes else None,
              "model_reported": next((r["model_reported"] for r in results if r["model_reported"]), None)}
    used = state.judge_calls + len(results)
    failed = [r for r in results if r["verdict_obj"] is None]
    if failed:
        detail = [{k: r.get(k) for k in ("angle", "exit_code", "error", "schema_errors", "output_sha256")}
                  for r in failed]
        entry = project.ledger.append("JUDGE_FAILED", beat_id, {**common, "failures": detail})
        return {"ok": False, "beat_id": beat_id, "seq": entry["seq"], "verdict": None, "errors": detail,
                "judge_calls": used, "max_judge_calls": max_calls}
    combined = aggregate([dict(r["verdict_obj"], angle=r["angle"]) for r in results])
    angle_rows = [{"angle": r["angle"], "verdict": r["verdict_obj"]["verdict"], "exit_code": r["exit_code"],
                   "model_reported": r["model_reported"], "output_sha256": r["output_sha256"],
                   "prompt_sha256": r["prompt_sha256"], "blocker_count": len(r["verdict_obj"]["blockers"])}
                  for r in results]
    record = {**common, "provenance": "gate-spawned", "verdict": combined["verdict"], "angles": angle_rows,
              "blockers": combined["blockers"], "minors": combined["minors"], "summaries": combined["summaries"]}
    entry = project.ledger.append("VERDICT_RECORDED", beat_id, record)
    return {"ok": combined["verdict"] == "PASS", "beat_id": beat_id, "seq": entry["seq"], **record,
            "judge_calls": used, "max_judge_calls": max_calls}


def judge_import_host(project_dir: Path | str, submission: str, verdict_path: Path | str,
                      beat_id: str | None = None, model: str | None = None) -> dict[str, Any]:
    """Record a verdict produced inside the host session; usable by ``materialize --dev`` only."""
    project = load_project(project_dir)
    frozen = _find_submission(project.ledger.entries(), submission, beat_id)
    if not frozen["payload"]["plane1_passed"]:
        raise GateError("submission did not pass Plane 1; it cannot be judged")
    try:
        obj, reported = _unwrap(_read_json(Path(verdict_path)))
    except (OSError, ValueError) as exc:
        raise GateError(f"verdict file: {exc}") from exc
    errors = validate_verdict(obj)
    if errors:
        raise GateError("verdict does not match verdict.schema.json", EXIT_FAIL, errors=errors)
    combined = aggregate([dict(obj, angle=obj.get("angle", "host"))])
    record = {"submission_sha256": frozen["payload"]["submission_sha256"], "submission_seq": frozen["seq"],
              "provenance": "host-reported", "runner": "host", "runner_path": None, "runner_sha256": None,
              "model_requested": model, "model_reported": reported or model, "exit_code": None, "calls": 0,
              "verdict": combined["verdict"], "blockers": combined["blockers"], "minors": combined["minors"],
              "summaries": combined["summaries"]}
    entry = project.ledger.append("VERDICT_RECORDED", frozen["beat_id"], record)
    return {"ok": combined["verdict"] == "PASS", "beat_id": frozen["beat_id"], "seq": entry["seq"], **record}


def approved_objects(project: Project, entries: list[dict[str, Any]], *, dev: bool = False) -> list[dict[str, Any]]:
    """Per beat, the most recent PASS whose submission's latest counted verdict is still PASS under the
    current contract. Without ``dev`` only gate-spawned verdicts count."""
    states = beat_states(entries)
    allowed = {"gate-spawned", "host-reported"} if dev else {"gate-spawned"}
    rows = []
    for beat_id in dict.fromkeys(e["beat_id"] for e in entries if e["event_type"] == "CONTRACT_SEALED"):
        state = states[beat_id]
        current_contract = state.seal["payload"]["contract_sha256"]
        frozen = {e["seq"]: e for e in state.submissions}
        latest: dict[int, dict[str, Any]] = {}
        for verdict in state.verdicts:
            if verdict["payload"].get("provenance") in allowed:
                latest[verdict["payload"]["submission_seq"]] = verdict
        best = None
        for submission_seq, verdict in latest.items():
            source = frozen.get(submission_seq)
            if verdict["payload"]["verdict"] != "PASS" or source is None or not source["payload"]["plane1_passed"]:
                continue
            if source["payload"]["contract_sha256"] != current_contract:
                continue
            if best is None or verdict["seq"] > best[0]["seq"]:
                best = (verdict, source)
        if best is None:
            continue
        verdict, source = best
        sha = source["payload"]["submission_sha256"]
        rows.append({"beat_id": beat_id, "sha256": sha, "kind": source["payload"]["kind"],
                     "object_path": str(project.objects / sha), "provenance": verdict["payload"]["provenance"],
                     "verdict_seq": verdict["seq"], "required": state.seal["payload"].get("required", True)})
    return rows


def _checked(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for row in rows:
        path = Path(row["object_path"])
        if not path.is_file() or rigmod.sha256_file(path) != row["sha256"]:
            raise GateError(f"frozen object {row['sha256']} is missing or modified", EXIT_FAIL)
    return [{k: row[k] for k in OBJECT_KEYS} for row in rows]


def ledger_objects(project_dir: Path | str, *, dev: bool = False) -> list[dict[str, Any]]:
    """Latest PASS object per beat from a verified ledger; the only way targets read approved content."""
    project = load_project(project_dir)
    return _checked(approved_objects(project, project.ledger.entries(), dev=dev))


def materialize(project_dir: Path | str, *, dev: bool = False) -> dict[str, Any]:
    """Wipe ``approved/`` and rebuild it from frozen objects; manual copies do not survive (G1)."""
    project = load_project(project_dir)
    report = project.ledger.verify()
    if not report["ok"]:
        raise LedgerError(report["errors"])
    rows = _checked(approved_objects(project, report["_entries"], dev=dev))
    approved = project.root / "approved"
    _rmtree(approved)
    approved.mkdir(parents=True)
    beats = []
    for row in rows:
        data = Path(row["object_path"]).read_bytes()
        name = f"{row['beat_id']}{_candidate_ext(row['kind'], data)}"
        (approved / name).write_bytes(data)
        beats.append({"beat_id": row["beat_id"], "sha256": row["sha256"], "kind": row["kind"],
                      "provenance": row["provenance"], "file": name})
    manifest = {"schema": "misen_approved_manifest/1", "project_id": project.project_id, "dev": dev,
                "ledger_head_sha256": report["head_sha256"], "ledger_seq": report["seq"],
                "generated_utc": utc_now(), "beats": beats}
    _write_json(approved / "manifest.json", manifest)
    return {"ok": True, "approved_dir": str(approved), **manifest}


def signing_payload(project_id: str, head_sha256: str, seq: int) -> bytes:
    """The exact bytes the owner signs with ``ssh-keygen -Y sign -n misen-release-v1``."""
    return f"{SIGN_NAMESPACE} project={project_id} seq={seq} head={head_sha256}\n".encode("ascii")


def verify_release_signature(project: Project, payload: bytes, sig_path: Path,
                             allowed_signers: Path | None) -> dict[str, Any]:
    """Verify an owner Ed25519 signature over the ledger head against the key pinned in the project."""
    pinned = project.manifest.get("operator_pubkey_fingerprint")
    if not pinned:
        raise GateError("no operator key is pinned in misen_project.json; signed release is unavailable")
    allowed_signers = allowed_signers or rig_allowed_signers(project.rig)
    if allowed_signers is None or not Path(allowed_signers).is_file():
        raise GateError("allowed_signers file not found")
    if operator_fingerprint(Path(allowed_signers)) != pinned:
        raise GateError("allowed_signers does not match the operator key pinned in misen_project.json")
    if not Path(sig_path).is_file():
        raise GateError(f"signature file not found: {sig_path}")
    keygen = project.rig.tool("ssh_keygen")
    if not keygen:
        raise GateError("ssh-keygen not found")
    found = subprocess.run([keygen, "-Y", "find-principals", "-s", str(sig_path), "-f", str(allowed_signers)],
                           capture_output=True, stdin=subprocess.DEVNULL)
    principals = [p.strip() for p in found.stdout.decode("utf-8", "replace").splitlines() if p.strip()]
    if found.returncode != 0 or not principals:
        raise GateError("signature does not belong to any allowed signer",
                        stderr=found.stderr.decode("utf-8", "replace").strip()[:300])
    verified = subprocess.run([keygen, "-Y", "verify", "-f", str(allowed_signers), "-I", principals[0],
                               "-n", SIGN_NAMESPACE, "-s", str(sig_path)], input=payload, capture_output=True)
    if verified.returncode != 0:
        raise GateError("release signature does not verify over the ledger head",
                        stderr=verified.stderr.decode("utf-8", "replace").strip()[:300])
    return {"principal": principals[0], "signature_sha256": rigmod.sha256_file(Path(sig_path)),
            "allowed_signers_fingerprint": pinned}


def _build_release_fn(target: str) -> Callable[[list[dict[str, Any]], Path, Path], dict[str, Any]]:
    from importlib import import_module

    module = import_module(f"misen.targets.{target}")
    build = getattr(module, "build_release", None)
    if build is None:
        raise GateError(f"misen.targets.{target}.build_release is not available", EXIT_FAIL)
    return build


def release(project_dir: Path | str, target: str, *, ssh_sig: Path | str | None = None,
            allowed_signers: Path | str | None = None) -> dict[str, Any]:
    """Compile a release from approved objects. Every required beat needs a gate-spawned PASS; a host-reported
    PASS counts only with an owner signature over the ledger head (G3, G9)."""
    if target not in TARGETS:
        raise GateError(f"unknown target {target!r}")
    project = load_project(project_dir)
    report = project.ledger.verify()
    if not report["ok"] or report["warnings"]:
        raise LedgerError(report["errors"] + report["warnings"])
    entries = report["_entries"]
    payload = signing_payload(project.project_id, report["head_sha256"], report["seq"])
    signature = None
    if ssh_sig:
        signature = verify_release_signature(project, payload, Path(ssh_sig),
                                             Path(allowed_signers) if allowed_signers else None)
    any_pass = {r["beat_id"]: r for r in approved_objects(project, entries, dev=True)}
    spawned = {r["beat_id"]: r for r in approved_objects(project, entries, dev=False)}
    problems, chosen = [], []
    for beat_id, state in beat_states(entries).items():
        if not state.seal or not state.seal["payload"].get("required", True):
            continue
        row = spawned.get(beat_id) or (any_pass.get(beat_id) if signature else None)
        if row is not None:
            chosen.append(row)
        elif beat_id in any_pass:
            problems.append({"beat_id": beat_id, "reason": "host-reported PASS only; an owner signature is required"})
        else:
            problems.append({"beat_id": beat_id, "reason": "no PASS verdict"})
    if problems:
        raise GateError("release refused: required beats are not approved", beats=problems,
                        signing_payload=payload.decode("ascii"))
    objects = _checked(chosen)
    build = _build_release_fn(target)
    out_dir = project.root / "release" / target
    _rmtree(out_dir)
    out_dir.mkdir(parents=True)
    built = build(objects, project.root, out_dir)
    if not isinstance(built, dict):
        raise GateError(f"misen.targets.{target}.build_release must return a dict", EXIT_FAIL)
    from misen import __version__

    manifest = {"schema": "misen_release_manifest/1", "target": target, "project_id": project.project_id,
                "misen_version": __version__, "ledger_head_sha256": report["head_sha256"],
                "ledger_seq": report["seq"], "released_utc": utc_now(), "signature": signature,
                "beats": [{k: o[k] for k in ("beat_id", "sha256", "kind", "provenance")} for o in objects],
                "build": built}
    _write_json(out_dir / "release_manifest.json", manifest)
    return {"ok": built.get("ok", True) is not False, "release_dir": str(out_dir), **manifest}


def ledger_status(project_dir: Path | str) -> dict[str, Any]:
    """Read-only summary; never creates a project manifest or a vault."""
    root = Path(project_dir).resolve()
    if not (root / PROJECT_FILE).is_file():
        return {"ok": False, "errors": [f"{PROJECT_FILE} not found in {root}"]}
    project = load_project(root)
    report = project.ledger.verify()
    beats = {}
    for beat_id, state in beat_states(report["_entries"]).items():
        latest = state.verdicts[-1]["payload"] if state.verdicts else None
        beats[beat_id] = {"sealed": state.seal is not None, "seals": len(state.seals), "attempts": state.attempts,
                          **state.limits, "quarantined": state.quarantined, "judge_calls": state.judge_calls,
                          "latest_verdict": latest and {k: latest[k] for k in
                                                        ("verdict", "provenance", "submission_sha256")}}
    approved = approved_objects(project, report["_entries"]) if report["ok"] else []
    return {"ok": report["ok"], "project_id": project.project_id, "vault": str(project.vault),
            "entries": report["entries"], "head_sha256": report["head_sha256"], "errors": report["errors"],
            "warnings": report["warnings"], "beats": beats, "approved": {r["beat_id"]: r["sha256"] for r in approved},
            "signing_payload": signing_payload(project.project_id, report["head_sha256"], report["seq"]).decode()}


def canary_status(project_dir: Path | str | None = None) -> dict[str, Any]:
    rig = rigmod.load_rig()
    project = load_project(project_dir) if project_dir else None
    path = canary_home(rig, project) / CANARY_CACHE
    max_age = float(rig.get("judge.canary_max_age_hours") or DEFAULT_CANARY_MAX_AGE_HOURS)
    now = datetime.now(timezone.utc)
    rows = []
    for key, record in sorted(_read_canary_cache(path).items()):
        age = None
        with contextlib.suppress(KeyError, ValueError, TypeError):
            age = round((now - _parse_ts(record["ts_utc"])).total_seconds() / 3600, 3)
        rows.append({"key": key, "kind": record.get("kind"), "passed": record.get("passed"), "age_hours": age,
                     "fresh": bool(record.get("passed")) and age is not None and age <= max_age,
                     "runner": record.get("runner"), "model_requested": record.get("model_requested")})
    ledger_rows = []
    if project is not None:
        ledger_rows = [{"seq": e["seq"], "ts_utc": e["ts_utc"], "kind": e["payload"].get("kind"),
                        "passed": e["payload"].get("passed"), "key": e["payload"].get("key")}
                       for e in project.ledger.entries() if e["event_type"] == "CANARY_RECORDED"]
    return {"ok": True, "cache": str(path), "max_age_hours": max_age, "entries": rows, "ledger": ledger_rows}


def _emit(report: dict[str, Any], out: str | None = None) -> None:
    text = json.dumps({k: v for k, v in report.items() if not k.startswith("_")}, ensure_ascii=False, indent=2,
                      default=str)
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text + "\n", encoding="utf-8")
    print(text)


def _handle(fn: Callable[[Any], tuple[dict[str, Any], int]]) -> Callable[[Any], int]:
    def handler(args) -> int:
        try:
            report, code = fn(args)
        except GateError as exc:
            _emit({"ok": False, "error": str(exc), **exc.detail}, getattr(args, "out", None))
            return exc.code
        except rigmod.RigError as exc:
            _emit({"ok": False, "error": str(exc)}, getattr(args, "out", None))
            return EXIT_INPUT
        _emit(report, getattr(args, "out", None))
        return code
    return handler


def _cmd_verify(args):
    project = load_project(args.project)
    report = project.ledger.verify()
    report.update(project_id=project.project_id, vault=str(project.vault))
    return report, EXIT_OK if report["ok"] else EXIT_INPUT


def _cmd_status(args):
    report = ledger_status(args.project)
    if args.payload_out and report.get("signing_payload"):
        Path(args.payload_out).write_bytes(report["signing_payload"].encode("ascii"))
    return report, EXIT_OK if report["ok"] else EXIT_INPUT


def _cmd_seal(args):
    return seal_contract(args.project, args.beat, args.contract), EXIT_OK


def _cmd_submit(args):
    report = submit(args.project, args.beat, args.candidate, args.kind)
    return report, EXIT_OK if report["ok"] else EXIT_FAIL


def _cmd_judge_run(args):
    report = judge_run(args.project, args.submission, beat_id=args.beat, runner_name=args.runner,
                       model=args.model, runner_cmd=args.runner_cmd, angles=args.angles,
                       auto_canary=not args.no_auto_canary)
    return report, EXIT_OK if report["ok"] else EXIT_FAIL


def _cmd_import_host(args):
    report = judge_import_host(args.project, args.submission, args.verdict, args.beat, args.model)
    return report, EXIT_OK if report["ok"] else EXIT_FAIL


def _cmd_canary_run(args):
    report = run_canary(args.kind, project_dir=args.project, runner_name=args.runner, model=args.model,
                        runner_cmd=args.runner_cmd)
    return report, EXIT_OK if report["ok"] else EXIT_FAIL


def _cmd_canary_status(args):
    return canary_status(args.project), EXIT_OK


def _cmd_materialize(args):
    return materialize(args.project, dev=args.dev), EXIT_OK


def _cmd_release(args):
    if args.allowed_signers and not args.ssh_sig:
        raise GateError("--allowed-signers needs --ssh-sig")
    report = release(args.project, args.target, ssh_sig=args.ssh_sig, allowed_signers=args.allowed_signers)
    return report, EXIT_OK if report["ok"] else EXIT_FAIL


def _runner_args(parser) -> None:
    parser.add_argument("--runner", choices=RUNNERS, help="judge runner (default: rig judge.runner)")
    parser.add_argument("--runner-cmd", help="JSON argv list for the cmd runner, e.g. '[\"python\", \"judge.py\"]'")
    parser.add_argument("--model", help="model requested from the runner (default: rig judge.model)")


def _add(group, name: str, help_text: str, handler, *, project: str = "required"):
    parser = group.add_parser(name, help=help_text, description=help_text)
    if project == "required":
        parser.add_argument("--project", required=True, help="project folder")
    elif project == "optional":
        parser.add_argument("--project", help="project folder")
    parser.add_argument("--out", help="also write the JSON report to this file")
    parser.set_defaults(func=_handle(handler))
    return parser


def register(cli) -> None:
    ledger = cli.group("ledger", "Hash-chained project ledger: verify, status")
    _add(ledger, "verify", "recompute the hash chain; exit 2 on any edit, deletion or reordering", _cmd_verify)
    p = _add(ledger, "status", "beats, attempts, judge calls, verdicts and the release signing payload", _cmd_status)
    p.add_argument("--payload-out", help="write the ledger-head signing payload for ssh-keygen -Y sign")

    contract = cli.group("contract", "Beat contracts sealed into the ledger")
    p = _add(contract, "seal", "seal a beat contract with the digest of the effective configuration", _cmd_seal)
    p.add_argument("--beat", required=True)
    p.add_argument("--contract", required=True, help="beat contract JSON")

    p = cli.command("submit", "freeze a candidate and run Plane 1 on the frozen bytes")
    p.add_argument("--project", required=True, help="project folder")
    p.add_argument("--beat", required=True)
    p.add_argument("--candidate", required=True)
    p.add_argument("--kind", choices=KINDS)
    p.add_argument("--out", help="also write the JSON report to this file")
    p.set_defaults(func=_handle(_cmd_submit))

    judge = cli.group("judge", "Gate-spawned stateless judges")
    p = _add(judge, "run", "spawn blind judges on a frozen submission and record the verdict", _cmd_judge_run)
    p.add_argument("--submission", required=True, help="sha256 (or unique prefix) of a frozen submission")
    p.add_argument("--beat")
    p.add_argument("--angles", type=int, choices=(1, 3), default=1)
    p.add_argument("--no-auto-canary", action="store_true", help="refuse instead of running a stale canary")
    _runner_args(p)
    p = _add(judge, "import-host", "record a host-session verdict (materialize --dev only)", _cmd_import_host)
    p.add_argument("--submission", required=True)
    p.add_argument("--verdict", required=True, help="verdict JSON file")
    p.add_argument("--beat")
    p.add_argument("--model")

    canary = cli.group("canary", "Stage -1 judge calibration")
    p = _add(canary, "run", "the judge must reject a known-defective probe", _cmd_canary_run, project="optional")
    p.add_argument("--kind", choices=KINDS, required=True)
    _runner_args(p)
    _add(canary, "status", "cached canaries and their freshness", _cmd_canary_status, project="optional")

    p = cli.command("materialize", "rebuild approved/ from frozen objects whose latest verdict is PASS")
    p.add_argument("--project", required=True, help="project folder")
    p.add_argument("--dev", action="store_true", help="also accept host-reported verdicts (preview only)")
    p.add_argument("--out", help="also write the JSON report to this file")
    p.set_defaults(func=_handle(_cmd_materialize))

    p = cli.command("release", "verify the ledger and compile a release target from approved objects")
    p.add_argument("--project", required=True, help="project folder")
    p.add_argument("--target", required=True, choices=TARGETS)
    p.add_argument("--ssh-sig", help="owner signature over the signing payload from misen ledger status")
    p.add_argument("--allowed-signers", help="allowed_signers file (default: Ring 1 keys/allowed_signers)")
    p.add_argument("--out", help="also write the JSON report to this file")
    p.set_defaults(func=_handle(_cmd_release))
