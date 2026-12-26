"""Ring 0 defaults merged with the Ring 1 operator rig.

Ring 0 is this package: generic profiles, schemas and strict default policies. Ring 1 is an optional private
folder that holds machine paths, personal template profiles, rights overrides and integrations. It is found
through ``$MISEN_HOME``, then ``~/.misen/rig_pointer.json``, then ``~/.misen`` when that folder has ``rig.json``.

Merge rules:
- Lookup order for a value: CLI flag, environment variable, Ring 1, Ring 0.
- ``rig.json`` objects merge key by key; arrays and scalars replace.
- Template profiles are additive: a ``profile_id`` or template id defined in both rings is an error.
- Rights policies replace only allowlisted keys.
- Project manifests may only tighten limits (``tighten_only``).
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any, Iterable, Mapping

RIG_SCHEMA = "misen_rig/1"
POINTER_SCHEMA = "misen_rig_pointer/1"
RIG_FILE = "rig.json"
POINTER_FILE = "rig_pointer.json"

DEFAULT_CONFIG: dict[str, Any] = {
    "schema": RIG_SCHEMA,
    "schema_version": "1.0",
    "comfy": {"instance_root": None, "models_root": None, "instance_models_root": None, "python": None,
              "api_url": "http://127.0.0.1:8188"},
    "angelo": {"exe": None, "user_resources": None, "blender_fallback_exe": None, "blender_user_resources": None},
    "nlm": {"exe": None},
    "python": {"visual": None},
    "typeset": {"font_paths": {}},
    "judge": {"runner": "claude", "model": None, "max_judge_calls_per_beat": 6},
    "golden_corpus_dir": None,
    "required_template_ids": [],
}

RELEASE_TRACKS = ("track_a_public_growth", "track_b_original_unreleased", "external_novel_webtoon")
DEFAULT_RIGHTS_POLICY: dict[str, Any] = {
    "schema": "misen_rights_policy/1",
    "decided": "misen default: strict commercial",
    "track_families": {
        "crack_storychat": ["track_a_public_growth", "track_b_original_unreleased"],
        "external_novel_webtoon": ["external_novel_webtoon"],
    },
    "track_policies": {track: {"unrecorded_license_policy": "block", "explicit_nc_model_weights": "block",
                               "explicit_nc_other_assets": "block"} for track in RELEASE_TRACKS},
    "sensitive_egress_keywords": [],
}
POLICY_OVERRIDABLE_KEYS = frozenset({"schema", "decided", "track_families", "track_policies",
                                     "sensitive_egress_keywords"})
POLICY_VALUES = {
    "unrecorded_license_policy": ("allow_by_default", "warn", "block"),
    "explicit_nc_model_weights": ("allow", "warn", "block"),
    "explicit_nc_other_assets": ("allow", "warn", "block"),
}


class RigError(ValueError):
    """The Ring 1 rig is malformed or collides with Ring 0."""


class NotionProtectionMissing(PermissionError):
    """Notion cleanup was requested without a non-empty protected page list."""


def resource(*parts: str):
    """A package data file or folder as an importlib Traversable."""
    return resources.files("misen").joinpath(*parts)


def read_resource_text(*parts: str) -> str:
    return resource(*parts).read_text(encoding="utf-8")


def read_resource_json(*parts: str) -> Any:
    return json.loads(read_resource_text(*parts))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def deep_merge(base: Mapping[str, Any], overlay: Mapping[str, Any]) -> dict[str, Any]:
    """Objects merge key by key; arrays and scalars from ``overlay`` replace."""
    merged = copy.deepcopy(dict(base))
    for key, value in overlay.items():
        if isinstance(value, Mapping) and isinstance(merged.get(key), Mapping):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def _type_ok(value: Any, expected: Any) -> bool:
    import math

    checks = {
        "null": lambda v: v is None,
        "boolean": lambda v: isinstance(v, bool),
        "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
        "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v),
        "string": lambda v: isinstance(v, str),
        "array": lambda v: isinstance(v, list),
        "object": lambda v: isinstance(v, dict),
    }
    kinds = expected if isinstance(expected, list) else [expected]
    return any(checks[kind](value) for kind in kinds if kind in checks)


def validate_schema(value: Any, schema: Mapping[str, Any], path: str = "$") -> list[str]:
    """Validate the JSON-schema subset misen uses: type, const, enum, bounds, pattern, items, properties."""
    import re

    if "type" in schema and not _type_ok(value, schema["type"]):
        return [f"{path}: expected {schema['type']}, got {type(value).__name__}"]
    errors: list[str] = []
    if "const" in schema and value != schema["const"]:
        errors.append(f"{path}: must equal {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: {value!r} not in {schema['enum']}")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: {value} < minimum {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path}: {value} > maximum {schema['maximum']}")
    if isinstance(value, str):
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append(f"{path}: {value!r} does not match {schema['pattern']}")
        if "minLength" in schema and len(value) < schema["minLength"]:
            errors.append(f"{path}: shorter than {schema['minLength']}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{path}: needs at least {schema['minItems']} items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append(f"{path}: allows at most {schema['maxItems']} items")
        if schema.get("uniqueItems") and len({canonical_json(v) for v in value}) != len(value):
            errors.append(f"{path}: items must be unique")
        if isinstance(schema.get("items"), Mapping):
            for index, item in enumerate(value):
                errors.extend(validate_schema(item, schema["items"], f"{path}[{index}]"))
    if isinstance(value, dict):
        errors.extend(f"{path}: missing required key {key!r}" for key in schema.get("required", []) if key not in value)
        props = schema.get("properties", {})
        for key, sub in props.items():
            if key in value:
                errors.extend(validate_schema(value[key], sub, f"{path}.{key}"))
        extra = schema.get("additionalProperties", True)
        for key in sorted(value.keys() - props.keys()):
            if extra is False:
                errors.append(f"{path}: unexpected key {key!r}")
            elif isinstance(extra, Mapping):
                errors.extend(validate_schema(value[key], extra, f"{path}.{key}"))
    return errors


def load_schema(name: str) -> dict[str, Any]:
    """A packaged schema from ``misen/profiles/schemas/<name>.schema.json``."""
    return read_resource_json("profiles", "schemas", f"{name}.schema.json")


def _read_json_file(path: Path) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise RigError(f"{path}: {exc}") from exc


def resolve_home(environ: Mapping[str, str] | None = None) -> tuple[Path | None, str]:
    """Return the Ring 1 folder and how it was found (``env``, ``pointer``, ``default`` or ``none``)."""
    env = os.environ if environ is None else environ
    if env.get("MISEN_HOME"):
        return Path(env["MISEN_HOME"]).expanduser(), "env"
    pointer = Path.home() / ".misen" / POINTER_FILE
    if pointer.is_file():
        data = _read_json_file(pointer)
        if not isinstance(data, dict) or data.get("schema") != POINTER_SCHEMA or not data.get("rig_home"):
            raise RigError(f"{pointer}: expected {{\"schema\": \"{POINTER_SCHEMA}\", \"rig_home\": ...}}")
        return Path(data["rig_home"]).expanduser(), "pointer"
    fallback = Path.home() / ".misen"
    if (fallback / RIG_FILE).is_file():
        return fallback, "default"
    return None, "none"


@dataclass(frozen=True)
class Rig:
    """The merged configuration and the layers it came from."""

    home: Path | None
    source: str
    config: dict[str, Any]
    layers: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    environ: Mapping[str, str] = field(default_factory=dict)

    @property
    def active(self) -> bool:
        return self.home is not None and (self.home / RIG_FILE).is_file()

    def path(self, *parts: str) -> Path | None:
        """A file inside Ring 1, or None when Ring 1 is inactive or the file is absent."""
        if not self.active:
            return None
        target = self.home.joinpath(*parts)
        return target if target.exists() else None

    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.config
        for part in dotted.split("."):
            if not isinstance(node, Mapping) or part not in node:
                return default
            node = node[part]
        return node

    def tool(self, name: str) -> str | None:
        """Resolve an executable: environment variable, then Ring 1, then PATH."""
        env = self.environ
        candidates: dict[str, tuple[str | None, ...]] = {
            "visual_python": (env.get("MISEN_VISUAL_PYTHON"), self.get("python.visual")),
            "comfy_python": (self.get("comfy.python"),),
            "angelo": (env.get("ANGELO_EXE"), self.get("angelo.exe")),
            "blender": (env.get("BLENDER_EXE"), self.get("angelo.blender_fallback_exe"), shutil.which("blender")),
            "nlm": (env.get("NLM_EXE"), self.get("nlm.exe"), shutil.which("nlm")),
            "claude": (env.get("MISEN_CLAUDE_EXE"), shutil.which("claude")),
            "codex": (env.get("MISEN_CODEX_EXE"), shutil.which("codex")),
            "ssh_keygen": (env.get("MISEN_SSH_KEYGEN"), shutil.which("ssh-keygen")),
        }
        if name not in candidates:
            raise KeyError(f"unknown tool {name!r}")
        return next((str(c) for c in candidates[name] if c), None)

    def receipt(self) -> dict[str, Any]:
        return {"home": str(self.home) if self.home else None, "source": self.source, "active": self.active,
                "layers": list(self.layers)}


def load_rig(environ: Mapping[str, str] | None = None) -> Rig:
    env = dict(os.environ if environ is None else environ)
    home, source = resolve_home(env)
    layers: list[dict[str, Any]] = [{"layer": "ring0", "source": "misen.rig.DEFAULT_CONFIG"}]
    config = copy.deepcopy(DEFAULT_CONFIG)
    if home is not None and (home / RIG_FILE).is_file():
        rig_file = home / RIG_FILE
        data = _read_json_file(rig_file)
        if not isinstance(data, dict) or data.get("schema") != RIG_SCHEMA:
            raise RigError(f"{rig_file}: schema must be {RIG_SCHEMA!r}")
        unknown = sorted(set(data) - set(DEFAULT_CONFIG))
        if unknown:
            raise RigError(f"{rig_file}: unknown keys {unknown}")
        config = deep_merge(config, data)
        layers.append({"layer": "ring1", "path": str(rig_file), "sha256": sha256_file(rig_file)})
    return Rig(home=home, source=source, config=config, layers=tuple(layers), environ=env)


@dataclass(frozen=True)
class TemplateRegistry:
    """Template profiles from both rings, indexed by profile id and by every template id they cover."""

    profiles: dict[str, dict[str, Any]]
    layer_of: dict[str, str]
    by_template_id: dict[str, str]

    def find(self, key: str) -> dict[str, Any]:
        if key in self.profiles:
            return self.profiles[key]
        upper = {k.upper(): v for k, v in self.by_template_id.items()}
        if key.upper() in upper:
            return self.profiles[upper[key.upper()]]
        candidate = Path(key)
        if candidate.suffix == ".json" and candidate.is_file():
            return _read_json_file(candidate)
        raise RigError(f"unknown template profile {key!r}; known: {sorted(self.profiles)}")

    def template_ids(self) -> list[str]:
        return sorted(self.by_template_id)


def _template_ids(profile: Mapping[str, Any]) -> list[str]:
    ids = list(profile.get("template_ids") or [])
    ids += [k for k in profile.get("registry_template_keys") or [] if k not in ids]
    return ids


def _ring0_template_files() -> list[tuple[str, str]]:
    folder = resource("profiles", "templates")
    return sorted((entry.name, entry.read_text(encoding="utf-8")) for entry in folder.iterdir()
                  if entry.name.endswith(".json"))


def load_templates(rig: Rig | None = None) -> TemplateRegistry:
    rig = rig or load_rig()
    sources: list[tuple[str, str, Any]] = [("ring0", name, json.loads(text)) for name, text in _ring0_template_files()]
    ring1 = rig.path("profiles", "templates")
    if ring1 is not None:
        sources += [("ring1", p.name, _read_json_file(p)) for p in sorted(ring1.glob("*.json"))]
    schema = load_schema("template_profile")
    profiles: dict[str, dict[str, Any]] = {}
    layer_of: dict[str, str] = {}
    by_template_id: dict[str, str] = {}
    for layer, name, profile in sources:
        if not isinstance(profile, dict) or not profile.get("profile_id"):
            raise RigError(f"{layer}:{name}: template profile needs a profile_id")
        errors = validate_schema(profile, schema)
        if errors:
            raise RigError(f"{layer}:{name}: invalid template profile: {'; '.join(errors)}")
        pid = profile["profile_id"]
        if pid in profiles:
            raise RigError(f"{layer}:{name}: profile_id {pid!r} already defined in {layer_of[pid]}")
        for tid in _template_ids(profile):
            if tid in by_template_id and by_template_id[tid] != pid:
                raise RigError(f"{layer}:{name}: template id {tid!r} already covered by {by_template_id[tid]!r}")
            by_template_id[tid] = pid
        profiles[pid] = profile
        layer_of[pid] = layer
    return TemplateRegistry(profiles=profiles, layer_of=layer_of, by_template_id=by_template_id)


def rights_policy(rig: Rig | None = None) -> dict[str, Any]:
    """Ring 0 strict policy, with Ring 1 ``policies/rights_override.json`` replacing allowlisted keys."""
    rig = rig or load_rig()
    policy = copy.deepcopy(DEFAULT_RIGHTS_POLICY)
    layers = ["ring0"]
    override_path = rig.path("policies", "rights_override.json")
    if override_path is not None:
        override = _read_json_file(override_path)
        if not isinstance(override, dict):
            raise RigError(f"{override_path}: JSON object required")
        unknown = sorted(set(override) - POLICY_OVERRIDABLE_KEYS)
        if unknown:
            raise RigError(f"{override_path}: keys {unknown} cannot be overridden")
        for key, value in override.items():
            if key == "track_policies":
                for track, rules in value.items():
                    if track not in RELEASE_TRACKS:
                        raise RigError(f"{override_path}: unknown release track {track!r}")
                    for rule, setting in rules.items():
                        if setting not in POLICY_VALUES.get(rule, ()):
                            raise RigError(f"{override_path}: {track}.{rule}={setting!r} not in {POLICY_VALUES.get(rule)}")
                    policy["track_policies"][track] = {**policy["track_policies"][track], **rules}
            else:
                policy[key] = copy.deepcopy(value)
        layers.append(f"ring1:{override_path}#{sha256_file(override_path)[:12]}")
    policy["_layers"] = layers
    return policy


def notion_protection(rig: Rig | None = None) -> dict[str, Any]:
    """The protected Notion pages; raise when they are not configured so cleanup fails closed."""
    rig = rig or load_rig()
    path = rig.path("integrations", "notion.json")
    if path is None:
        raise NotionProtectionMissing("integrations/notion.json is missing from the rig; Notion cleanup refuses to run")
    data = _read_json_file(path)
    ids = data.get("protected_lorebook_page_ids") if isinstance(data, dict) else None
    if not isinstance(ids, list) or not [i for i in ids if isinstance(i, str) and i.strip()]:
        raise NotionProtectionMissing(f"{path}: protected_lorebook_page_ids is empty; Notion cleanup refuses to run")
    titles = data.get("protected_titles") or []
    return {"protected_lorebook_page_ids": ids, "protected_titles": list(titles), "source": str(path)}


def leak_denylist(rig: Rig | None = None) -> dict[str, Any] | None:
    rig = rig or load_rig()
    path = rig.path("policies", "leak_denylist.json")
    return _read_json_file(path) if path is not None else None


def tighten_only(base: Mapping[str, Any], project: Mapping[str, Any], *, lower_is_stricter: Iterable[str] = (),
                 higher_is_stricter: Iterable[str] = ()) -> tuple[dict[str, Any], list[str]]:
    """Apply project values only where they are stricter; return the result and the rejected loosenings."""
    merged = dict(base)
    rejected: list[str] = []
    lower, higher = set(lower_is_stricter), set(higher_is_stricter)
    for key, value in project.items():
        current = base.get(key)
        if key in lower and current is not None and value > current:
            rejected.append(f"{key}: {value} would loosen {current}")
        elif key in higher and current is not None and value < current:
            rejected.append(f"{key}: {value} would loosen {current}")
        elif key in lower or key in higher or key not in base:
            merged[key] = value
        else:
            rejected.append(f"{key}: not a tightenable field")
    return merged, rejected


def doctor(rig: Rig | None = None) -> dict[str, Any]:
    rig = rig or load_rig()
    errors: list[str] = []
    warnings: list[str] = []
    tools = {}
    for name in ("visual_python", "comfy_python", "angelo", "blender", "nlm", "claude", "ssh_keygen"):
        resolved = rig.tool(name)
        tools[name] = {"path": resolved, "exists": bool(resolved and Path(resolved).is_file())}
    templates: dict[str, Any] = {}
    try:
        registry = load_templates(rig)
        required = list(rig.get("required_template_ids") or [])
        missing = [t for t in required if t not in registry.by_template_id]
        templates = {"profiles": len(registry.profiles), "template_ids": registry.template_ids(),
                     "required": required, "missing_required": missing}
        if missing:
            errors.append(f"required template ids missing: {missing}")
    except RigError as exc:
        errors.append(str(exc))
    try:
        policy_layers = rights_policy(rig)["_layers"]
    except RigError as exc:
        policy_layers = []
        errors.append(str(exc))
    notion: dict[str, Any]
    try:
        notion = {"ok": True, "protected_pages": len(notion_protection(rig)["protected_lorebook_page_ids"])}
    except (NotionProtectionMissing, RigError) as exc:
        notion = {"ok": False, "reason": str(exc)}
        if rig.active:
            warnings.append("Notion cleanup disabled: " + str(exc))
    if rig.active:
        for name in ("visual_python", "angelo", "nlm"):
            if rig.get({"visual_python": "python.visual", "angelo": "angelo.exe", "nlm": "nlm.exe"}[name]) \
                    and not tools[name]["exists"]:
                errors.append(f"{name} configured but not found: {tools[name]['path']}")
    return {"ok": not errors, "errors": errors, "warnings": warnings, "rig": rig.receipt(), "tools": tools,
            "templates": templates, "rights_policy_layers": policy_layers, "notion": notion,
            "leak_denylist": leak_denylist(rig) is not None, "golden_corpus_dir": rig.get("golden_corpus_dir")}


def selftest(rig: Rig | None = None) -> dict[str, Any]:
    """Run the Ring 1 personal regression suite in a child interpreter."""
    rig = rig or load_rig()
    tests = rig.path("tests")
    if tests is None:
        return {"ok": False, "errors": ["Ring 1 is inactive or has no tests/ folder"], "ran": 0}
    python = rig.tool("visual_python") or sys.executable
    root = str(Path(__file__).resolve().parents[1])
    env = dict(os.environ, MISEN_HOME=str(rig.home), MISEN_ROOT=root, PYTHONIOENCODING="utf-8")
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [root, env.get("PYTHONPATH")]))
    proc = subprocess.run([python, "-m", "unittest", "discover", "-s", str(tests), "-p", "test_*.py", "-v"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    summary = _unittest_summary(proc.stderr)
    return {"ok": proc.returncode == 0 and summary["skipped"] == 0, "exit": proc.returncode, "python": python,
            **summary, "tail": proc.stderr.strip().splitlines()[-15:]}


def _unittest_summary(text: str) -> dict[str, int]:
    import re

    ran = re.search(r"^Ran (\d+) tests?", text, re.M)
    counts = {"ran": int(ran.group(1)) if ran else 0, "failures": 0, "errors": 0, "skipped": 0}
    status = re.search(r"^(?:OK|FAILED)(?: \((.*)\))?\s*$", text, re.M)
    if status and status.group(1):
        for part in status.group(1).split(","):
            name, _, value = part.strip().partition("=")
            if name in counts and value.isdigit():
                counts[name] = int(value)
    return counts


def _emit(payload: Any, as_json: bool) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2 if as_json else None, default=str))


def _cmd_doctor(args) -> int:
    report = doctor()
    _emit(report, args.json)
    return 0 if report["ok"] else 1


def _cmd_selftest(args) -> int:
    report = selftest()
    _emit(report, args.json)
    return 0 if report["ok"] else 1


def _cmd_show(args) -> int:
    rig = load_rig()
    _emit({"rig": rig.receipt(), "config": rig.config}, args.json)
    return 0


def _cmd_templates(args) -> int:
    registry = load_templates()
    _emit({pid: {"layer": registry.layer_of[pid], "template_ids": _template_ids(p)}
           for pid, p in registry.profiles.items()}, args.json)
    return 0


def register(cli) -> None:
    group = cli.group("rig", "Ring 0 + Ring 1 configuration: doctor, selftest, show, templates")
    for name, handler, help_text in (
        ("doctor", _cmd_doctor, "check paths, template registry, policies and Notion protection"),
        ("selftest", _cmd_selftest, "run the Ring 1 personal regression suite"),
        ("show", _cmd_show, "print the merged configuration and its layers"),
        ("templates", _cmd_templates, "list template profiles and the ring that owns each"),
    ):
        parser = group.add_parser(name, help=help_text, description=help_text)
        parser.add_argument("--json", action="store_true", help="machine-readable output")
        parser.set_defaults(func=handler)
