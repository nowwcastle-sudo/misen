"""Google Colab burst runner with billing gates (stdlib only).

Wraps the local ``colab`` CLI for heavy jobs that do not fit a local consumer GPU: TRELLIS.2 (MIT) textured .glb
generation, Anima LoRA training and a headless ComfyUI batch farm.

The default is a dry run: every gate is checked and the exact ``colab run`` argv is returned with no network or VM
side effect. A live run needs explicit billing approval, a compute-unit cap, a wall-minute cap, a passed one-item
canary receipt whenever ``batch_count > 1`` and a payload free of sensitive data. Execution is always a one-shot
``colab run`` (never ``--keep``), followed by a zero-orphan session check.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
from pathlib import Path
from typing import Iterable

ALLOWED_COLAB_GPUS = ("T4", "L4", "G4", "H100", "A100")
MAX_WALL_MINUTES = 180
LOCAL_GRACE_S = 300
CANARY_MAX_AGE_DAYS = 14
TASK_PRESETS = {
    "trellis2_glb": {"default_gpu": "L4", "allowed_gpus": ("L4", "A100", "H100", "G4"), "required_model": "TRELLIS.2",
                     "model_license": "MIT", "purpose": "textured .glb from one approved 2D concept"},
    "anima_lora_train": {"default_gpu": "L4", "allowed_gpus": ("L4", "A100", "H100"),
                         "purpose": "Anima character/outfit/location LoRA"},
    "comfy_batch_farm": {"default_gpu": "L4", "allowed_gpus": ("L4", "A100", "H100", "G4", "T4"),
                         "purpose": "headless ComfyUI batch after the local 6-cut calibration and 10-cut sample"},
}
PII_PATTERNS = (
    (re.compile(r"^(?:\\\\|//)[^\\/]+[\\/]"), "UNC network share"),
    (re.compile(r"/volume\d+/|/mnt/nas\b|\bsynology\b|\bnas\b", re.I), "NAS volume path"),
    (re.compile(r"\b\d{6}-[1-4]\d{6}\b"), "resident registration number"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "email address"),
    (re.compile(r"\b(?:password|passwd|token|secret|api[_-]?key|cookie)\b\s*[:=]", re.I), "credential"),
)
KEYWORD_LABEL = "operator sensitive keyword"
SPEC_DIGEST_KEYS = ("task", "gpu", "argv", "dry_run", "timeout_s", "session_name", "gates", "auth", "config_path")


class BillingGateError(PermissionError):
    """A live Colab run was requested without the explicit billing approval and caps."""


class CanaryRequiredError(PermissionError):
    """batch_count > 1 without a receipt proving a 1-item canary passed."""


def validate_gpu(gpu: str) -> str:
    """Exact whitelist. Colab silently falls back to A100 on unknown strings, so nothing else may pass."""
    if gpu not in ALLOWED_COLAB_GPUS:
        raise ValueError(f"GPU {gpu!r} is not one of {ALLOWED_COLAB_GPUS}; colab would silently fall back to A100")
    return gpu


def _walk(value, path="$"):
    if isinstance(value, dict):
        for key, item in value.items():
            yield f"{path}.{key}", str(key)
            yield from _walk(item, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            yield from _walk(item, f"{path}[{index}]")
    elif value is not None:
        yield path, str(value)


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text).casefold()


def sensitive_keywords(rig=None) -> list[str]:
    """Operator keywords from Ring 1 ``rights_policy(rig)["sensitive_egress_keywords"]``."""
    from misen.rig import load_rig, rights_policy

    return [k for k in rights_policy(rig or load_rig()).get("sensitive_egress_keywords") or []
            if isinstance(k, str) and k.strip()]


def scan_payload_for_pii(*values, keywords: Iterable[str] = ()) -> list[str]:
    """Generic detectors plus operator keywords (case- and whitespace-insensitive substrings).

    Findings name the location and the detector, never the matched keyword.
    """
    squashed = [_squash(k) for k in keywords if _squash(k)]
    findings = []
    for value in values:
        for where, text in _walk(value):
            label = next((label for pattern, label in PII_PATTERNS if pattern.search(text)), None)
            if label is None and squashed:
                flat = _squash(text)
                label = KEYWORD_LABEL if any(k in flat for k in squashed) else None
            if label:
                findings.append(f"{where}: {label}")
    return findings


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_canary_receipt(path, task: str, script: str | None = None, max_age_days: int = CANARY_MAX_AGE_DAYS) -> dict:
    """A canary only unlocks the same job: same task, same script bytes (or name), recent, 1 item, QA passed."""
    from datetime import datetime, timezone

    receipt = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    problems = []
    if receipt.get("task") != task:
        problems.append(f"task {receipt.get('task')!r} != {task!r}")
    if receipt.get("batch_count") != 1:
        problems.append("canary batch_count must be 1")
    if receipt.get("status") != "succeeded":
        problems.append("canary status must be 'succeeded'")
    if receipt.get("qa_passed") is not True:
        problems.append("canary qa_passed must be true")
    if script is not None:
        if Path(script).is_file():
            if receipt.get("script_sha256") != _sha256_file(Path(script)):
                problems.append("canary script_sha256 does not match the job script")
        elif receipt.get("script") != str(script):
            problems.append("canary script does not match the job script")
    try:
        done = datetime.fromisoformat(str(receipt.get("completed_at")))
        if done.tzinfo is None:
            done = done.replace(tzinfo=timezone.utc)
        if (datetime.now(timezone.utc) - done).days > max_age_days:
            problems.append(f"canary older than {max_age_days} days")
    except ValueError:
        problems.append("canary completed_at must be an ISO timestamp")
    if problems:
        raise CanaryRequiredError("canary receipt rejected: " + "; ".join(problems))
    return receipt


def _finite_positive(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0


def spec_digest(spec: dict) -> str:
    payload = json.dumps({k: spec.get(k) for k in SPEC_DIGEST_KEYS}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def _session_name(task: str, script: str, args) -> str:
    digest = hashlib.sha256(json.dumps([task, script, list(args)]).encode()).hexdigest()[:8]
    return f"misen-{task.replace('_', '-')}-{digest}"


def build_colab_run_spec(task: str, script: str, *, script_args=(), payload=None, gpu: str | None = None,
                         model: str | None = None, batch_count: int = 1, canary_receipt=None,
                         billing_approved: bool = False, max_compute_units: float | None = None,
                         max_wall_minutes: int | None = None, live: bool = False, session_name: str | None = None,
                         config_path: str | None = None, auth: str = "adc", rig=None) -> dict:
    """Validate every gate and return the exact one-shot ``colab run`` argv (dry run unless live=True)."""
    from misen.prompt_canon import assert_not_kr_excluded

    if task not in TASK_PRESETS:
        raise ValueError(f"unknown task {task!r}; allowed {tuple(TASK_PRESETS)}")
    preset = TASK_PRESETS[task]
    gpu = validate_gpu(gpu or preset["default_gpu"])
    if gpu not in preset["allowed_gpus"]:
        raise ValueError(f"{task} does not run on {gpu}; allowed {preset['allowed_gpus']}")
    assert_not_kr_excluded(model, script, *[str(a) for a in script_args], json.dumps(payload or {}))
    if task == "trellis2_glb":
        model = model or preset["required_model"]
        if model != preset["required_model"]:
            raise ValueError(f"trellis2_glb requires model 'TRELLIS.2' (MIT), got {model!r}")
    if not isinstance(batch_count, int) or batch_count < 1:
        raise ValueError("batch_count must be a positive integer")
    findings = scan_payload_for_pii(script, list(script_args), payload or {}, keywords=sensitive_keywords(rig))
    if findings:
        raise PermissionError("payload carries sensitive data: " + "; ".join(findings))
    canary = None
    if batch_count > 1:
        if not canary_receipt:
            raise CanaryRequiredError(f"batch_count={batch_count} needs --canary-receipt from a passed 1-item run")
        canary = load_canary_receipt(canary_receipt, task, script)
    if live:
        _check_billing(billing_approved, max_compute_units, max_wall_minutes)
    if auth not in {"adc", "oauth2"}:
        raise ValueError("auth must be adc or oauth2")
    name = session_name or _session_name(task, script, script_args)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_\-]{0,62}", name):
        raise ValueError("session name must be [A-Za-z0-9_-]")
    timeout_s = (max_wall_minutes or MAX_WALL_MINUTES) * 60
    # colab run --timeout is a no-output window (CLI default 30 s); silent TRELLIS/LoRA phases need the whole budget.
    argv = _colab_prefix(auth, config_path) + ["run", "--gpu", gpu, "--timeout", str(float(timeout_s)), "-s", name,
                                               str(script), *[str(a) for a in script_args]]
    spec = {"ok": True, "task": task, "purpose": preset["purpose"], "gpu": gpu, "model": model,
            "model_license": preset.get("model_license"), "batch_count": batch_count, "dry_run": not live,
            "argv": argv, "session_name": name, "timeout_s": timeout_s, "auth": auth, "config_path": config_path,
            "gates": {"gpu_whitelist": True, "kr_exclusion": True, "pii_scan": True,
                      "canary": canary is not None or batch_count == 1, "billing_approved": bool(billing_approved),
                      "max_compute_units": max_compute_units, "max_wall_minutes": max_wall_minutes,
                      "one_shot_auto_teardown": "--keep" not in argv},
            "notes": ["Compute units cannot be capped by the colab CLI; the wall-minute cap and the pre-run balance "
                      "check by the user bound the spend."]}
    spec["spec_digest"] = spec_digest(spec)
    return spec


def _colab_prefix(auth: str, config_path) -> list[str]:
    return ["colab", f"--auth={auth}"] + (["--config", str(config_path)] if config_path else [])


def _check_billing(billing_approved, max_compute_units, max_wall_minutes) -> None:
    if billing_approved is not True:
        raise BillingGateError("live colab run needs --billing-approved (explicit user approval)")
    if not _finite_positive(max_compute_units):
        raise BillingGateError("live colab run needs a finite --max-compute-units > 0")
    if isinstance(max_wall_minutes, bool) or not isinstance(max_wall_minutes, int) \
            or not 0 < max_wall_minutes <= MAX_WALL_MINUTES:
        raise BillingGateError(f"live colab run needs an integer 0 < --max-wall-minutes <= {MAX_WALL_MINUTES}")


def _run(argv, timeout_s):
    proc = subprocess.run(argv, capture_output=True, timeout=timeout_s)

    def decode(raw):
        return (raw or b"").decode("utf-8", errors="replace")

    return {"returncode": proc.returncode, "stdout": decode(proc.stdout), "stderr": decode(proc.stderr)}


def parse_sessions_output(text: str) -> list[dict]:
    """Parse ``colab sessions`` output (JSON or the human table). Orphans are marked with [?]."""
    text = (text or "").strip()
    if not text:
        return []
    if text[0] in "[{":
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = None
        if data is not None:
            rows = data.get("sessions", []) if isinstance(data, dict) else data
            return [{"name": str(r.get("name", r)) if isinstance(r, dict) else str(r),
                     "orphan": bool(isinstance(r, dict) and r.get("orphan"))} for r in rows]
    sessions = []
    for line in text.splitlines():
        clean = line.strip().strip("│┃|").strip()
        if not clean or re.fullmatch(r"[─━┌┐└┘├┤┬┴┼═\-+\s]+", clean):
            continue
        if re.search(r"\bno (?:active )?sessions?\b|\b0 sessions?\b", clean, re.I):
            return []
        if re.match(r"^(?:name|session|id)\b", clean, re.I):
            continue
        sessions.append({"name": clean.split()[0].strip("[]?") or clean, "orphan": "[?]" in clean, "raw": clean})
    return sessions


def verify_zero_orphan_sessions(sessions_output: str | None = None, *, runner=None, config_path=None,
                                auth: str = "adc") -> dict:
    """After a one-shot run nothing should stay allocated. Reads ``colab sessions`` (read-only)."""
    command, error = None, None
    if sessions_output is None:
        command = _colab_prefix(auth, config_path) + ["sessions"]
        try:
            result = (runner or _run)(command, 120)
        except (OSError, subprocess.SubprocessError) as exc:
            result = {"returncode": -1, "stdout": "", "stderr": str(exc)}
        if result["returncode"] != 0:
            error = f"colab sessions failed (exit {result['returncode']}): {result.get('stderr', '')[-300:]}"
        sessions_output = result["stdout"]
    sessions = parse_sessions_output(sessions_output)
    return {"ok": error is None and not sessions, "sessions": sessions, "orphans": [s for s in sessions if s["orphan"]],
            "command": command, "error": error}


def execute_colab_run(spec: dict, *, runner=None) -> dict:
    """Run a verified live spec, then always stop its session and confirm nothing is left allocated."""
    if spec.get("dry_run", True):
        raise BillingGateError("refusing to execute a dry-run spec; rebuild it with live=True and the billing gates")
    if spec.get("spec_digest") != spec_digest(spec):
        raise BillingGateError("spec was modified after build_colab_run_spec; rebuild it")
    gates = spec.get("gates", {})
    _check_billing(gates.get("billing_approved"), gates.get("max_compute_units"), gates.get("max_wall_minutes"))
    run = runner or _run
    timed_out, result = False, {"returncode": -1, "stdout": "", "stderr": ""}
    stop = None
    try:
        result = run(spec["argv"], spec["timeout_s"] + LOCAL_GRACE_S)
    except subprocess.TimeoutExpired:
        timed_out = True
        result = {"returncode": -9, "stdout": "", "stderr": "local wall-minute cap reached; child killed"}
    finally:
        stop_argv = _colab_prefix(spec.get("auth", "adc"), spec.get("config_path")) + ["stop", "-s", spec["session_name"]]
        try:
            stop = run(stop_argv, 120)
        except (OSError, subprocess.SubprocessError) as exc:
            stop = {"returncode": -1, "stdout": "", "stderr": str(exc)}
        teardown = verify_zero_orphan_sessions(runner=runner, config_path=spec.get("config_path"),
                                               auth=spec.get("auth", "adc"))
    return {"ok": result["returncode"] == 0 and not timed_out and teardown["ok"], "returncode": result["returncode"],
            "timed_out": timed_out, "stdout_tail": result["stdout"][-4000:], "stderr_tail": result["stderr"][-4000:],
            "stop": {"argv": stop_argv, "returncode": stop["returncode"]}, "teardown": teardown}


def _cmd_colab(args) -> int:
    code = 0
    try:
        if args.verify_sessions:
            result = verify_zero_orphan_sessions(config_path=args.config, auth=args.auth)
        elif not args.task or not args.script:
            result, code = {"ok": False, "error_type": "ValueError", "errors": ["--task and --script are required"]}, 2
        else:
            payload = json.loads(args.payload.read_text(encoding="utf-8-sig")) if args.payload else None
            result = build_colab_run_spec(args.task, args.script, script_args=args.script_arg, payload=payload,
                                          gpu=args.gpu, model=args.model, batch_count=args.batch_count,
                                          canary_receipt=args.canary_receipt, billing_approved=args.billing_approved,
                                          max_compute_units=args.max_compute_units,
                                          max_wall_minutes=args.max_wall_minutes, live=args.live,
                                          session_name=args.session_name, config_path=args.config, auth=args.auth)
            if args.live:
                result = {"spec": result, "run": execute_colab_run(result)}
                result["ok"] = result["run"]["ok"]
    except (BillingGateError, CanaryRequiredError) as exc:
        result, code = {"ok": False, "error_type": type(exc).__name__, "errors": [str(exc)]}, 2
    except PermissionError as exc:
        result, code = {"ok": False, "error_type": type(exc).__name__, "errors": [str(exc)]}, 1
    except (ValueError, OSError) as exc:
        result, code = {"ok": False, "error_type": type(exc).__name__, "errors": [str(exc)]}, 2
    except subprocess.SubprocessError as exc:
        result, code = {"ok": False, "error_type": type(exc).__name__, "errors": [str(exc)]}, 1
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(text + "\n", encoding="utf-8")
    print(text)
    return code or (0 if result.get("ok") else 1)


def register(cli) -> None:
    group = cli.group("scene", "scene art: prompts, studio graph, compositing, QA, 3D stage and Colab bursts")
    parser = group.add_parser(
        "colab", help="Colab burst runner: GPU whitelist, canary and billing gates (dry run by default)",
        description="Validate a one-shot colab run (GPU whitelist, TRELLIS.2 MIT check, Hunyuan3D block, sensitive "
                    "data scan, canary and billing gates) and print its argv; --live executes it.")
    parser.add_argument("--task", choices=tuple(TASK_PRESETS))
    parser.add_argument("--script", help="local Python job file executed by colab run")
    parser.add_argument("--script-arg", action="append", default=[], help="argument forwarded to the job (repeat)")
    parser.add_argument("--payload", type=Path, help="job metadata JSON scanned for sensitive data")
    parser.add_argument("--gpu", help=" | ".join(ALLOWED_COLAB_GPUS))
    parser.add_argument("--model")
    parser.add_argument("--batch-count", type=int, default=1)
    parser.add_argument("--canary-receipt", type=Path)
    parser.add_argument("--billing-approved", action="store_true")
    parser.add_argument("--max-compute-units", type=float)
    parser.add_argument("--max-wall-minutes", type=int)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", default=True, help="default: print the colab run spec only")
    mode.add_argument("--live", action="store_true", help="execute after every gate passes")
    parser.add_argument("--session-name")
    parser.add_argument("--config", help="isolated colab --config state file")
    parser.add_argument("--auth", choices=("adc", "oauth2"), default="adc", help="colab CLI auth provider")
    parser.add_argument("--verify-sessions", action="store_true", help="only run colab sessions and check zero orphans")
    parser.add_argument("--report", type=Path, help="also write the JSON report to this file")
    parser.set_defaults(func=_cmd_colab)
