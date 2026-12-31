"""Install, check and remove the misen plugin in Claude Code, Codex, Antigravity and Hermes.

``misen install|doctor|uninstall --agents claude,codex,antigravity,hermes [--dry-run] [--json] [--source DIR]``

- Claude Code and Codex register the source folder as a local marketplace and install ``misen@misen`` through
  their own command line. Nothing in their configuration files is edited here.
- Antigravity and Hermes get a copy of the plugin payload in their plugin folder. A ``.misen-managed.json``
  marker identifies copies made by this installer; a folder without it is never overwritten or removed.
  Hermes additionally enables the plugin with ``hermes plugins enable misen`` and reads its configuration back.

Exit codes: 0 done (or planned), 1 a harness failed or is unhealthy, 2 input error or refusal to touch an
unmanaged folder.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, NamedTuple

try:
    import yaml  # type: ignore[import-not-found]
except ImportError:
    yaml = None

from misen import __version__, core_io, rig
from misen.protocol import default_root

PLUGIN_NAME = "misen"
MARKETPLACE_NAME = "misen"
PLUGIN_ID = f"{PLUGIN_NAME}@{MARKETPLACE_NAME}"
HARNESSES = ("claude", "codex", "antigravity", "hermes")
MARKER_FILE = ".misen-managed.json"
MARKER_SCHEMA = "misen_install/1"
PAYLOAD_ENTRIES = ("plugin.json", ".claude-plugin", ".codex-plugin", ".agents", "agents", "skills", "misen",
                   "pyproject.toml", "LICENSE*", "README*", "AGENT_INSTALL.md", "PRIVACY.md", "TERMS.md",
                   "THIRD_PARTY_NOTICES.md", "GLOSSARY.md", "docs")
IGNORED_NAMES = frozenset({".git", "__pycache__", "tests", ".misen-vault", ".venv", "node_modules"})
IGNORED_SUFFIXES = (".pyc", ".pyo")
SOURCE_REQUIRED = ("plugin.json", ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json",
                   ".codex-plugin/plugin.json", ".agents/plugins/marketplace.json", "misen/__init__.py")
COMMAND_TIMEOUT = 300

EXIT_OK, EXIT_FAIL, EXIT_INPUT = 0, 1, 2


class InstallError(Exception):
    """A step failed; the message is shown to the operator."""


class RunResult(NamedTuple):
    returncode: int
    stdout: str
    stderr: str


Runner = Callable[[list[str], Mapping[str, str] | None], RunResult]


def subprocess_runner(argv: list[str], env: Mapping[str, str] | None = None) -> RunResult:
    try:
        done = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=COMMAND_TIMEOUT, stdin=subprocess.DEVNULL,
                              env=dict(env) if env is not None else None)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return RunResult(127, "", f"{type(exc).__name__}: {exc}")
    return RunResult(done.returncode, done.stdout, done.stderr)


@dataclass(frozen=True)
class Roots:
    """Where each harness keeps its configuration."""

    claude: Path
    codex: Path
    antigravity_plugins: Path
    hermes: Path


def resolve_roots(environ: Mapping[str, str] | None = None, home: Path | None = None) -> Roots:
    env = os.environ if environ is None else environ
    home = Path(home) if home else Path.home()
    hermes = Path(env["HERMES_HOME"]) if env.get("HERMES_HOME") else None
    if hermes is None:
        local = env.get("LOCALAPPDATA")
        hermes = Path(local) / "hermes" if local and (Path(local) / "hermes").is_dir() else home / ".hermes"
    return Roots(
        claude=Path(env["CLAUDE_CONFIG_DIR"]) if env.get("CLAUDE_CONFIG_DIR") else home / ".claude",
        codex=Path(env["CODEX_HOME"]) if env.get("CODEX_HOME") else home / ".codex",
        antigravity_plugins=(Path(env["MISEN_ANTIGRAVITY_PLUGINS"]) if env.get("MISEN_ANTIGRAVITY_PLUGINS")
                             else home / ".gemini" / "config" / "plugins"),
        hermes=hermes,
    )


@dataclass
class Context:
    """Everything environment-dependent, injectable for tests."""

    roots: Roots
    runner: Runner = subprocess_runner
    environ: Mapping[str, str] = field(default_factory=lambda: dict(os.environ))
    which: Callable[[str], str | None] | None = None

    @classmethod
    def from_env(cls) -> "Context":
        return cls(roots=resolve_roots())

    def exe(self, name: str) -> str | None:
        if self.which is not None:
            return self.which(name)
        if name in ("claude", "codex"):
            return rig.load_rig(self.environ).tool(name)
        found = shutil.which(name, path=self.environ.get("PATH"))
        if found:
            return found
        candidate = self.roots.hermes / "bin" / ("hermes.exe" if os.name == "nt" else "hermes")
        return str(candidate) if candidate.is_file() else None

    def run(self, argv: list[str], env: Mapping[str, str] | None = None) -> str:
        result = self.runner(argv, env)
        if result.returncode != 0:
            tail = (result.stderr or result.stdout).strip().splitlines()[-1:] or ["no output"]
            raise InstallError(f"`{Path(argv[0]).stem} {' '.join(argv[1:4])}` exit {result.returncode}: {tail[0]}")
        return result.stdout


@dataclass
class Step:
    text: str
    run: Callable[[], None] | None = None


@dataclass
class Plan:
    harness: str
    path: str | None = None
    steps: list[Step] = field(default_factory=list)
    refusal: str | None = None
    blocked: str | None = None
    skipped: str | None = None
    unchanged: str | None = None


def _plain(path: str | Path) -> str:
    text = str(path)
    return text[4:] if text.startswith("\\\\?\\") else text


def same_path(a: str | Path, b: str | Path) -> bool:
    return os.path.normcase(os.path.realpath(_plain(a))) == os.path.normcase(os.path.realpath(_plain(b)))


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def _strip_yaml_comment(line: str) -> str:
    in_single = in_double = False
    for i, ch in enumerate(line):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double and (i == 0 or line[i - 1].isspace()):
            return line[:i]
    return line


def _unquote_yaml_scalar(value: str) -> str:
    val = value.strip()
    if len(val) >= 2 and ((val[0] == val[-1] == "'") or (val[0] == val[-1] == '"')):
        return val[1:-1]
    return val


def _hermes_enabled_fallback(text: str) -> list[str]:
    names: list[str] = []
    plugins_indent: int | None = None
    enabled_indent: int | None = None
    for raw in text.splitlines():
        cleaned = _strip_yaml_comment(raw).rstrip()
        stripped = cleaned.strip()
        if not stripped:
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        if plugins_indent is None:
            if indent == 0 and stripped == "plugins:":
                plugins_indent = 0
            continue
        if indent <= plugins_indent and not stripped.startswith("-"):
            break
        if enabled_indent is not None:
            if stripped.startswith("-") and indent >= enabled_indent:
                item = _unquote_yaml_scalar(stripped[1:])
                if item:
                    names.append(item)
                continue
            if indent <= enabled_indent:
                enabled_indent = None
        if enabled_indent is None and stripped.startswith("enabled:"):
            inline = stripped[len("enabled:"):].strip()
            if inline.startswith("[") and inline.endswith("]"):
                for item in inline[1:-1].split(","):
                    val = _unquote_yaml_scalar(item)
                    if val:
                        names.append(val)
            elif not inline:
                enabled_indent = indent
    return names


def hermes_enabled(home: Path) -> list[str]:
    """Names under ``plugins.enabled`` in Hermes' ``config.yaml`` (block or inline list)."""
    path = home / "config.yaml"
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return []
    if yaml is not None:
        try:
            data = yaml.safe_load(text)
        except Exception:
            data = None
        if isinstance(data, dict):
            plugins = data.get("plugins")
            if isinstance(plugins, dict):
                enabled = plugins.get("enabled")
                if isinstance(enabled, list):
                    return [str(item) for item in enabled if item is not None and str(item).strip()]
            return []
    return _hermes_enabled_fallback(text)


def validate_source(source: Path) -> list[str]:
    problems = [f"{name} missing" for name in SOURCE_REQUIRED if not (source / name).is_file()]
    manifest = read_json(source / "plugin.json") if (source / "plugin.json").is_file() else None
    if manifest is not None and (manifest.get("name") != PLUGIN_NAME or manifest.get("version") != __version__):
        problems.append(f"plugin.json must be {PLUGIN_NAME} {__version__}")
    return problems


def _ignored(name: str) -> bool:
    return name in IGNORED_NAMES or name.endswith(IGNORED_SUFFIXES)


def payload_files(source: Path) -> list[tuple[str, Path]]:
    """Relative POSIX path and absolute path of every file that belongs in an installed copy."""
    found: dict[str, Path] = {}
    for entry in sorted(p for p in source.iterdir() if any(fnmatch.fnmatch(p.name, pat) for pat in PAYLOAD_ENTRIES)):
        if _ignored(entry.name):
            continue
        if entry.is_file():
            found[entry.name] = entry
            continue
        for current, dirs, files in os.walk(entry):
            dirs[:] = sorted(d for d in dirs if not _ignored(d))
            for name in sorted(files):
                if not _ignored(name):
                    full = Path(current) / name
                    found[full.relative_to(source).as_posix()] = full
    return sorted(found.items())


def payload_digest(files: list[tuple[str, Path]]) -> str:
    digest = hashlib.sha256()
    for relative, path in files:
        digest.update(relative.encode("utf-8") + b"\0" + core_io.sha256_file(path).encode("ascii") + b"\n")
    return digest.hexdigest()


def installed_digest(target: Path) -> str:
    files = sorted((p.relative_to(target).as_posix(), p) for p in target.rglob("*")
                   if p.is_file() and p.name != MARKER_FILE)
    return payload_digest(files)


def read_marker(target: Path) -> dict[str, Any] | None:
    data = read_json(target / MARKER_FILE)
    return data if isinstance(data, dict) and data.get("schema") == MARKER_SCHEMA and data.get("name") == PLUGIN_NAME \
        else None


def _copy_payload(source: Path, target: Path) -> None:
    files = payload_files(source)
    staging = target.parent / f".misen-staging-{os.getpid()}"
    shutil.rmtree(staging, ignore_errors=True)
    try:
        for relative, path in files:
            destination = staging / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)
        marker = {"schema": MARKER_SCHEMA, "name": PLUGIN_NAME, "version": __version__,
                  "payload_sha256": payload_digest(files), "files": len(files)}
        core_io.atomic_write_json(staging / MARKER_FILE, marker, sort_keys=False)
        if target.exists():
            shutil.rmtree(target)
        staging.rename(target)
    except OSError as exc:
        shutil.rmtree(staging, ignore_errors=True)
        raise InstallError(f"copy to {target} failed: {exc}") from exc


def _managed_state(target: Path) -> tuple[str, dict[str, Any] | None]:
    """``absent``, ``managed`` or ``unmanaged`` for a plugin folder."""
    if not (target.exists() or target.is_symlink()):
        return "absent", None
    marker = read_marker(target)
    if marker is None or target.is_symlink():
        return "unmanaged", None
    return "managed", marker


def _unmanaged_message(target: Path) -> str:
    return f"{target} exists and was not installed by misen (no {MARKER_FILE}); refusing to change it"


# ---------------------------------------------------------------- Claude Code and Codex (official CLIs)

def _manual_hint(harness: str, source: Path) -> str:
    cli = "claude" if harness == "claude" else "codex"
    return (f"{cli} CLI not found. Run manually: {cli} plugin marketplace add \"{source}\" && "
            f"{cli} plugin {'install' if harness == 'claude' else 'add'} {PLUGIN_ID}")


def _claude_state(roots: Roots) -> dict[str, Any]:
    markets = read_json(roots.claude / "plugins" / "known_marketplaces.json") or {}
    installed = (read_json(roots.claude / "plugins" / "installed_plugins.json") or {}).get("plugins", {})
    market = markets.get(MARKETPLACE_NAME) if isinstance(markets, dict) else None
    source = market.get("source", {}) if isinstance(market, dict) else {}
    records = installed.get(PLUGIN_ID) or []
    record = records[0] if records and isinstance(records[0], dict) else None
    return {"marketplace": market, "marketplace_kind": source.get("source"), "marketplace_path": source.get("path"),
            "record": record}


def _codex_state(roots: Roots) -> dict[str, Any]:
    try:
        text = (roots.codex / "config.toml").read_text(encoding="utf-8-sig")
        parsed = tomllib.loads(text) if text.strip() else {}
    except (OSError, tomllib.TOMLDecodeError):
        parsed = {}
    marketplaces = parsed.get("marketplaces") if isinstance(parsed, dict) else None
    plugins = parsed.get("plugins") if isinstance(parsed, dict) else None
    market = marketplaces.get(MARKETPLACE_NAME) if isinstance(marketplaces, dict) else None
    if not isinstance(market, dict):
        market = None
    plugin = plugins.get(PLUGIN_ID) if isinstance(plugins, dict) else None
    if not isinstance(plugin, dict):
        plugin = None
    cache = roots.codex / "plugins" / "cache" / MARKETPLACE_NAME / PLUGIN_NAME
    versions = sorted(p for p in cache.iterdir() if p.is_dir()) if cache.is_dir() else []
    cached = versions[-1] if versions else None
    manifest = read_json(cached / ".codex-plugin" / "plugin.json") or read_json(cached / "plugin.json") \
        if cached else None
    return {"marketplace": market, "marketplace_kind": market.get("source_type") if market else None,
            "marketplace_path": market.get("source") if market else None, "plugin": plugin,
            "cache": cached, "version": manifest.get("version") if isinstance(manifest, dict) else None}


def _cli_state(ctx: Context, harness: str) -> dict[str, Any]:
    return _claude_state(ctx.roots) if harness == "claude" else _codex_state(ctx.roots)


def _cli_installed(state: dict[str, Any], harness: str) -> bool:
    return state["record"] is not None if harness == "claude" else state["plugin"] is not None


def _cli_version(state: dict[str, Any], harness: str) -> str | None:
    return (state["record"] or {}).get("version") if harness == "claude" else state["version"]


def _cli_step(ctx: Context, exe: str, args: list[str], text: str, after: Callable[[], str | None]) -> Step:
    def run() -> None:
        ctx.run([exe, *args])
        problem = after()
        if problem:
            raise InstallError(problem)
    return Step(text + f"  ({Path(exe).stem} {' '.join(args)})", run)


def _cache_matches(source: Path, cache: Path | None) -> bool:
    """True when every payload file of ``source`` sits byte-identical in ``cache``."""
    return cache is not None and all((cache / relative).is_file()
                                     and core_io.sha256_file(cache / relative) == core_io.sha256_file(path)
                                     for relative, path in payload_files(source))


def plan_cli_install(ctx: Context, harness: str, source: Path) -> Plan:
    plan = Plan(harness, path=str(ctx.roots.claude if harness == "claude" else ctx.roots.codex))
    state = _cli_state(ctx, harness)
    if state["marketplace"] is not None and (state["marketplace_kind"] not in ("directory", "local")
                                              or not same_path(state["marketplace_path"] or "", source)):
        plan.refusal = (f"marketplace '{MARKETPLACE_NAME}' is already registered from "
                        f"{state['marketplace_path'] or state['marketplace_kind']}, not from {source}; remove it first")
        return plan
    installed = _cli_installed(state, harness)
    # Claude loads a directory marketplace in place; Codex runs from its cache, which a same-version edit leaves stale.
    current = harness == "claude" or _cache_matches(source, state["cache"])
    if installed and _cli_version(state, harness) == __version__ and state["marketplace"] is not None and current:
        plan.unchanged = f"{PLUGIN_ID} {__version__} already installed"
        return plan
    exe = ctx.exe(harness)
    if exe is None:
        plan.blocked = _manual_hint(harness, source)
        return plan
    verb = "install" if harness == "claude" else "add"

    def registered() -> str | None:
        return None if _cli_state(ctx, harness)["marketplace"] is not None else "marketplace missing after add"

    def present() -> str | None:
        current = _cli_state(ctx, harness)
        if not _cli_installed(current, harness):
            return f"{PLUGIN_ID} not found after install"
        found = _cli_version(current, harness)
        return None if found in (None, __version__) else f"{PLUGIN_ID} is {found}, expected {__version__}"

    if state["marketplace"] is None:
        plan.steps.append(_cli_step(ctx, exe, ["plugin", "marketplace", "add", str(source)],
                                    f"register marketplace '{MARKETPLACE_NAME}' from {source}", registered))
    elif harness == "claude":
        plan.steps.append(_cli_step(ctx, exe, ["plugin", "marketplace", "update", MARKETPLACE_NAME],
                                    "refresh marketplace", lambda: None))
    if installed and harness == "claude":
        plan.steps.append(_cli_step(ctx, exe, ["plugin", "update", PLUGIN_ID], f"update {PLUGIN_ID}", present))
    else:
        plan.steps.append(_cli_step(ctx, exe, ["plugin", verb, PLUGIN_ID], f"install {PLUGIN_ID}", present))
    return plan


def plan_cli_uninstall(ctx: Context, harness: str) -> Plan:
    plan = Plan(harness, path=str(ctx.roots.claude if harness == "claude" else ctx.roots.codex))
    state = _cli_state(ctx, harness)
    installed = _cli_installed(state, harness)
    if state["marketplace"] is None and not installed:
        plan.unchanged = f"{PLUGIN_ID} is not installed"
        return plan
    if state["marketplace"] is not None and state["marketplace_kind"] not in ("directory", "local"):
        plan.refusal = (f"marketplace '{MARKETPLACE_NAME}' is a {state['marketplace_kind']} source that misen did "
                        f"not register; remove it with the {harness} CLI")
        return plan
    exe = ctx.exe(harness)
    if exe is None:
        cli = harness
        plan.blocked = (f"{cli} CLI not found. Run manually: {cli} plugin "
                        f"{'uninstall' if harness == 'claude' else 'remove'} {PLUGIN_ID} && "
                        f"{cli} plugin marketplace remove {MARKETPLACE_NAME}")
        return plan

    def gone() -> str | None:
        return f"{PLUGIN_ID} still installed" if _cli_installed(_cli_state(ctx, harness), harness) else None

    def market_gone() -> str | None:
        return "marketplace still registered" if _cli_state(ctx, harness)["marketplace"] is not None else None

    if installed:
        plan.steps.append(_cli_step(ctx, exe, ["plugin", "uninstall" if harness == "claude" else "remove", PLUGIN_ID],
                                    f"uninstall {PLUGIN_ID}", gone))
    if state["marketplace"] is not None:
        plan.steps.append(_cli_step(ctx, exe, ["plugin", "marketplace", "remove", MARKETPLACE_NAME],
                                    f"remove marketplace '{MARKETPLACE_NAME}'", market_gone))
    return plan


# ---------------------------------------------------------------- Antigravity and Hermes (managed copy)

def _copy_target(ctx: Context, harness: str) -> Path:
    base = ctx.roots.antigravity_plugins if harness == "antigravity" else ctx.roots.hermes / "plugins"
    return base / PLUGIN_NAME


def _hermes_env(ctx: Context) -> dict[str, str]:
    return {**ctx.environ, "HERMES_HOME": str(ctx.roots.hermes)}


def plan_copy_install(ctx: Context, harness: str, source: Path) -> Plan:
    target = _copy_target(ctx, harness)
    plan = Plan(harness, path=str(target))
    if not target.parent.is_dir():
        plan.skipped = f"{target.parent} not found; {harness} is not installed on this machine"
        return plan
    state, marker = _managed_state(target)
    if state == "unmanaged":
        plan.refusal = _unmanaged_message(target)
        return plan
    files = payload_files(source)
    digest = payload_digest(files)
    enabled_ok = harness != "hermes" or PLUGIN_NAME in hermes_enabled(ctx.roots.hermes)
    if state == "managed" and marker and marker.get("payload_sha256") == digest \
            and installed_digest(target) == digest and enabled_ok:
        plan.unchanged = f"managed copy {__version__} is current"
        return plan
    if state != "managed" or marker.get("payload_sha256") != digest or installed_digest(target) != digest:
        plan.steps.append(Step(f"copy {len(files)} payload files to {target}",
                               lambda: _copy_payload(source, target)))
    if harness == "hermes" and not enabled_ok:
        exe = ctx.exe("hermes")
        if exe is None:
            plan.blocked = f"hermes CLI not found. Run manually: hermes plugins enable {PLUGIN_NAME}"
            return plan

        def enable() -> None:
            ctx.run([exe, "plugins", "enable", PLUGIN_NAME], _hermes_env(ctx))
            if PLUGIN_NAME not in hermes_enabled(ctx.roots.hermes):
                raise InstallError("hermes config.yaml does not list misen under plugins.enabled after enable")

        plan.steps.append(Step(f"enable plugin (hermes plugins enable {PLUGIN_NAME}) and re-read config.yaml", enable))
    return plan


def plan_copy_uninstall(ctx: Context, harness: str) -> Plan:
    target = _copy_target(ctx, harness)
    plan = Plan(harness, path=str(target))
    state, _ = _managed_state(target)
    if state == "absent":
        plan.unchanged = "not installed"
        return plan
    if state == "unmanaged":
        plan.refusal = _unmanaged_message(target)
        return plan
    if harness == "hermes" and PLUGIN_NAME in hermes_enabled(ctx.roots.hermes):
        exe = ctx.exe("hermes")
        if exe is None:
            plan.blocked = f"hermes CLI not found. Run manually: hermes plugins disable {PLUGIN_NAME}"
            return plan

        def disable() -> None:
            ctx.run([exe, "plugins", "disable", PLUGIN_NAME], _hermes_env(ctx))
            if PLUGIN_NAME in hermes_enabled(ctx.roots.hermes):
                raise InstallError("hermes config.yaml still lists misen under plugins.enabled")

        plan.steps.append(Step(f"disable plugin (hermes plugins disable {PLUGIN_NAME})", disable))

    def remove() -> None:
        try:
            shutil.rmtree(target)
        except OSError as exc:
            raise InstallError(f"could not remove {target}: {exc}") from exc

    plan.steps.append(Step(f"remove managed folder {target}", remove))
    return plan


# ---------------------------------------------------------------- orchestration

def _plan(ctx: Context, action: str, harness: str, source: Path | None) -> Plan:
    if action == "install":
        assert source is not None
        return plan_cli_install(ctx, harness, source) if harness in ("claude", "codex") \
            else plan_copy_install(ctx, harness, source)
    return plan_cli_uninstall(ctx, harness) if harness in ("claude", "codex") else plan_copy_uninstall(ctx, harness)


def _report(plan: Plan, dry_run: bool, explicit: bool, done: list[str] | None = None, error: str | None = None) -> dict:
    record: dict[str, Any] = {"path": plan.path, "actions": [step.text for step in plan.steps]}
    if plan.refusal:
        record.update(status="refused", message=plan.refusal)
    elif plan.blocked:
        record.update(status="blocked", message=plan.blocked)
    elif plan.skipped:
        record.update(status="failed" if explicit else "skipped", message=plan.skipped)
    elif plan.unchanged:
        record.update(status="unchanged", message=plan.unchanged)
    elif error:
        record.update(status="failed", message=error, completed=done or [])
    else:
        record.update(status="planned" if dry_run else "done", completed=done or [])
    return record


def _exit_code(harnesses: Mapping[str, Mapping[str, Any]]) -> int:
    statuses = {record["status"] for record in harnesses.values()}
    if "refused" in statuses:
        return EXIT_INPUT
    return EXIT_FAIL if statuses & {"failed", "blocked"} else EXIT_OK


def run_action(ctx: Context, action: str, agents: list[str], *, source: Path | None, dry_run: bool,
               explicit: bool = True) -> tuple[dict[str, Any], int]:
    """Plan every selected harness first; touch nothing unless all plans are free of refusals."""
    plans = {harness: _plan(ctx, action, harness, source) for harness in agents}
    refused = any(plan.refusal for plan in plans.values())
    result: dict[str, dict[str, Any]] = {}
    for harness, plan in plans.items():
        if dry_run or refused or plan.refusal or plan.blocked or plan.skipped or plan.unchanged:
            record = _report(plan, dry_run or refused, explicit)
            if refused and not plan.refusal and record["status"] == "planned":
                record.update(status="not-run", message="not run because another harness refused")
            result[harness] = record
            continue
        done: list[str] = []
        try:
            for step in plan.steps:
                if step.run is not None:
                    step.run()
                done.append(step.text)
            result[harness] = _report(plan, False, explicit, done)
        except InstallError as exc:
            result[harness] = _report(plan, False, explicit, done, str(exc))
    code = _exit_code(result)
    payload = {"ok": code == EXIT_OK, "command": action, "dry_run": dry_run, "version": __version__,
               "source": str(source) if source else None, "harnesses": result}
    return payload, code


# ---------------------------------------------------------------- doctor

def _doctor_cli(ctx: Context, harness: str) -> dict[str, Any]:
    state = _cli_state(ctx, harness)
    installed = _cli_installed(state, harness)
    issues: list[str] = []
    version = _cli_version(state, harness)
    path = None
    if installed:
        if state["marketplace"] is None:
            issues.append(f"marketplace '{MARKETPLACE_NAME}' is not registered")
        if version != __version__:
            issues.append(f"installed version {version} differs from {__version__}")
        folder = Path(state["record"]["installPath"]) if harness == "claude" and state["record"] \
            and state["record"].get("installPath") else state["cache"]
        path = str(folder) if folder else None
        has_manifest = folder is not None and any((folder / name).exists()
                                                  for name in ("plugin.json", ".claude-plugin", ".codex-plugin"))
        if not has_manifest:
            issues.append("installed folder is missing its manifest")
        if harness == "codex":
            enabled_val = (state["plugin"] or {}).get("enabled")
            if enabled_val is False or (isinstance(enabled_val, str) and enabled_val.lower() == "false"):
                issues.append("plugin is disabled in config.toml")
    return {"installed": installed, "healthy": installed and not issues, "path": path,
            "details": {"version": version, "cli": ctx.exe(harness), "marketplace": state["marketplace_path"],
                        "issues": issues}}


def _doctor_copy(ctx: Context, harness: str) -> dict[str, Any]:
    target = _copy_target(ctx, harness)
    state, marker = _managed_state(target)
    issues: list[str] = []
    if state == "unmanaged":
        issues.append(f"folder exists without {MARKER_FILE}")
    if state == "managed" and marker:
        manifest = read_json(target / "plugin.json") or {}
        if marker.get("version") != __version__:
            issues.append(f"installed version {marker.get('version')} differs from {__version__}")
        if manifest.get("name") != PLUGIN_NAME:
            issues.append("plugin.json is missing or not misen")
        if not (target / "misen" / "__init__.py").is_file():
            issues.append("misen package is missing")
        if installed_digest(target) != marker.get("payload_sha256"):
            issues.append("installed files differ from the recorded payload")
    enabled = None
    if harness == "hermes":
        enabled = PLUGIN_NAME in hermes_enabled(ctx.roots.hermes)
        if state == "managed" and not enabled:
            issues.append("plugin is not enabled in config.yaml")
    return {"installed": state == "managed", "healthy": state == "managed" and not issues, "path": str(target),
            "details": {"version": marker.get("version") if marker else None, "enabled": enabled,
                        "host_present": target.parent.is_dir(), "issues": issues}}


def run_doctor(ctx: Context, agents: list[str]) -> tuple[dict[str, Any], int]:
    result = {h: _doctor_cli(ctx, h) if h in ("claude", "codex") else _doctor_copy(ctx, h) for h in agents}
    healthy = all(record["healthy"] for record in result.values())
    return {"ok": healthy, "command": "doctor", "version": __version__, "harnesses": result}, \
        EXIT_OK if healthy else EXIT_FAIL


# ---------------------------------------------------------------- CLI

def parse_agents(value: str | None) -> tuple[list[str], bool]:
    """Selected harnesses and whether the operator named them explicitly."""
    if not value:
        return list(HARNESSES), False
    names = [part.strip().lower() for part in value.split(",") if part.strip()]
    names = list(HARNESSES) if names == ["all"] else names
    unknown = [name for name in names if name not in HARNESSES]
    if unknown or not names:
        raise ValueError(f"unknown agents {unknown or value!r}; choose from {', '.join(HARNESSES)}")
    return list(dict.fromkeys(names)), True


def _print_human(payload: dict[str, Any]) -> None:
    head = f"misen {payload['command']} {payload['version']}" + (" (dry run)" if payload.get("dry_run") else "")
    print(head)
    for harness, record in payload["harnesses"].items():
        if payload["command"] == "doctor":
            state = "healthy" if record["healthy"] else ("unhealthy" if record["installed"] else "not installed")
            print(f"  {harness}: {state}  {record['path'] or ''}".rstrip())
            for issue in record["details"]["issues"]:
                print(f"    - {issue}")
            continue
        print(f"  {harness}: {record['status']}" + (f" - {record['message']}" if record.get("message") else ""))
        for text in record["actions"]:
            print(f"    * {text}")


def _handler(action: str) -> Callable[[Any], int]:
    def handle(args) -> int:
        try:
            agents, explicit = parse_agents(args.agents)
        except ValueError as exc:
            print(f"misen: {exc}", file=sys.stderr)
            return EXIT_INPUT
        ctx = Context.from_env()
        if action == "doctor":
            payload, code = run_doctor(ctx, agents)
        else:
            source = None
            if action == "install":
                source = Path(args.source).expanduser().resolve() if args.source else default_root().resolve()
                problems = validate_source(source)
                if problems:
                    print(f"misen: {source} is not a misen plugin source: {'; '.join(problems)}. "
                          "Pass --source with a checkout or release folder.", file=sys.stderr)
                    return EXIT_INPUT
            payload, code = run_action(ctx, action, agents, source=source, dry_run=args.dry_run, explicit=explicit)
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            _print_human(payload)
        return code
    return handle


def register(cli) -> None:
    for action, help_text in (("install", "install the misen plugin into agent harnesses"),
                              ("doctor", "check the misen plugin in agent harnesses"),
                              ("uninstall", "remove the misen plugin installed by `misen install`")):
        parser = cli.command(action, help_text)
        parser.add_argument("--agents", help=f"comma-separated: {','.join(HARNESSES)} (default: all)")
        parser.add_argument("--json", action="store_true", help="machine-readable output")
        if action != "doctor":
            parser.add_argument("--dry-run", action="store_true", help="print the plan and change nothing")
        else:
            parser.set_defaults(dry_run=False)
        if action == "install":
            parser.add_argument("--source", help="plugin source folder (default: this checkout or $MISEN_ROOT)")
        parser.set_defaults(func=_handler(action))
