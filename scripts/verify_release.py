#!/usr/bin/env python3
"""Release verifier: one JSON report, exit 1 when any check fails.

Checks: version parity across the package, manifests, marketplaces, pyproject and root docs; byte parity of the
three skill launchers and of every LICENSE copy; generated agent files against the role documents; SKILL.md size
and trigger-only description limits plus reference machine_density; marketplace sources; broken relative Markdown
links and deleted script/doc cross-references; commented-out code, section banners and history narrative in code
comments; tracked bytecode; 3-host hooks.json schema and command portability; and, with ``--wheel``, a PEP 427
wheel build plus clean-venv smoke run.
"""
from __future__ import annotations

import argparse
import ast
import base64
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tokenize
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL_NAMES = ("misen-canon", "misen-prose", "misen-scene")
SKILL_MIN_LINES, SKILL_MAX_LINES, SKILL_MAX_CHARS = 30, 180, 12000
SKILL_DESC_MAX_CHARS = 450
REF_FILE_DENSITY_MIN, REF_AGGREGATE_DENSITY_MIN = 0.55, 0.60
SKIP_DIRS = frozenset({".git", "__pycache__", "dist", "build", "release", ".misen-vault", ".misen", "node_modules",
                       ".venv", "venv", ".pytest_cache", ".mypy_cache"})
TEXT_SUFFIXES = frozenset({".py", ".md", ".json", ".toml", ".yml", ".yaml", ".sh", ".ps1", ".txt", ".cfg", ".ini"})
TEXT_NAMES = frozenset({"pre-commit", ".gitignore", ".gitattributes"})
CODE_SUFFIXES = frozenset({".py"})
DIRECTIVE_RE = re.compile(r"^\s*(?:noqa|type|pragma|pylint|pyright|fmt|isort|mypy|ruff|flake8|nosec|coding|-\*-)\b", re.I)
BANNER_COMMENT_RE = re.compile(r"^#\s*[-=~*]{4,}")
STATEMENT_NODES = (ast.Assign, ast.AugAssign, ast.Import, ast.ImportFrom, ast.Return, ast.Raise, ast.Assert,
                   ast.Delete, ast.If, ast.For, ast.While, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
                   ast.With, ast.Try)
LINK_RE = re.compile(r"(?<!!)\[[^\]\n]*\]\((?P<target><[^>\n]+>|[^)\s]+)(?:\s+\"[^\"]*\")?\)")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
DOC_VERSION_RE = re.compile(r"(?i)(?<![A-Za-z0-9_.])(?:version\s+|버전\s+|misen\s+|v)(\d+\.\d+\.\d+)\b")
DESC_WORKFLOW_RE = re.compile(r"(?:->|→|\b1\)\s+.+\b2\)\s+)")
DRIVE_PATH_RE = re.compile(r"(?<![A-Za-z])[A-Za-z]:[\\/]|/Users/|/home/")
ALLOWED_HOOK_FILES = frozenset({"hooks.json", "hooks/hooks.json"})


def _words(*parts: str) -> str:
    return "".join(parts)


HISTORY_PATTERNS = (
    ("history word", re.compile(r"(?i)\b(?:" + "|".join([
        _words("leg", "acy"), _words("depre", "cated?"), _words("wa", "ves?"),
        _words("kept for ", "compat(?:ibility)?"), _words("backward", "s?[- ]", "compat(?:ible|ibility)?"),
        _words("for", "merly"), _words("renamed ", "from")]) + r")\b")),
    ("version narrative", re.compile(r"(?i)\b(?:" + "|".join([_words("ol", "d"), _words("prev", "ious(?:ly)?"),
                                                           "earlier", "former", "prior"])
                                     + r")\s+(?:version|release|behaviou?r|implementation|name|format|schema|api|"
                                       r"code|alias|way|approach)s?\b")),
    ("dated approval aside", re.compile(_words(r"(?i)^(?=.*\bowner[- ]", "approved\\b)(?=.*\\b\\d{4}-\\d{2}-\\d{2}\\b)"))),
    ("version tag", re.compile(r"(?<![A-Za-z0-9@])_?v[4579](?![0-9.])")),
    ("issue reference", re.compile("#" + r"13(?!\d)")),
    ("korean history word", re.compile("\uad6c\ubc84\uc804|\uc61b|\ub808\uac70\uc2dc")),
)
DELETED_REF_RE = re.compile(
    r"(?:"
    + "|".join([
        _words(r"misen/", r"gate\.py"),
        _words(r"misen/", r"mcp_server\.py"),
        _words(r"gate-", r"loop\.md"),
        _words(r"FOLLOW", r"UP\.md"),
        _words(r"install", r"\.ps1"),
        _words(r"compat_", "v", "5"),
        _words(r"verdict\.", r"schema\.json"),
        _words(r"beat_contract\.", r"schema\.json"),
        _words(r"ledger_entry\.", r"schema\.json"),
        _words(r"rig_config\.", r"schema\.json"),
        _words(r"prose_rubric", r"\.json"),
    ])
    + r")"
)
CALL_START_RE = re.compile(r"[A-Za-z_][\w.]*\(")


class Report:
    def __init__(self) -> None:
        self.checks: dict[str, dict] = {}
        self.errors: list[dict] = []
        self.warnings: list[dict] = []

    def check(self, name: str) -> "Check":
        return Check(self, name)

    def as_json(self) -> dict:
        return {"ok": not self.errors, "error_count": len(self.errors), "errors": self.errors,
                "warnings": self.warnings, "checks": self.checks}


class Check:
    def __init__(self, report: Report, name: str) -> None:
        self.report, self.name, self.failed = report, name, 0

    def error(self, message: str, path: str | None = None, line: int | None = None) -> None:
        self.failed += 1
        self.report.errors.append({"check": self.name, "message": message, "path": path, "line": line})

    def warn(self, message: str, path: str | None = None) -> None:
        self.report.warnings.append({"check": self.name, "message": message, "path": path})

    def done(self, **detail: object) -> None:
        self.report.checks[self.name] = {"ok": self.failed == 0, "errors": self.failed, **detail}


def rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def read_json(path: Path, check: Check):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        check.error("file is missing", rel(path))
    except (OSError, ValueError) as exc:
        check.error(f"not valid JSON: {exc}", rel(path))
    return None


def iter_files(suffixes=TEXT_SUFFIXES, names=TEXT_NAMES):
    for folder, dirs, files in os.walk(ROOT):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.endswith(".egg-info"))
        for file in sorted(files):
            path = Path(folder, file)
            if path.suffix.lower() in suffixes or file in names:
                yield path


def read_text(path: Path) -> str | None:
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if b"\0" in data[:8192]:
        return None
    return data.decode("utf-8", errors="replace")


def package_version() -> str | None:
    text = (ROOT / "misen" / "__init__.py").read_text(encoding="utf-8")
    found = re.search(r"^__version__\s*=\s*[\"']([^\"']+)[\"']", text, re.M)
    return found.group(1) if found else None


def pyproject_version(path: Path) -> tuple[str | None, bool]:
    """Return (static version, version is read dynamically from the package)."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    project = data.get("project", {})
    return project.get("version"), "version" in project.get("dynamic", [])


def versions_in(value, found: list[tuple[str, str]], where: str) -> None:
    if isinstance(value, dict):
        for key in ("version", "release_version"):
            if isinstance(value.get(key), str):
                found.append((f"{where}.{key}" if key != "version" else where, value[key]))
        for key, item in value.items():
            if isinstance(item, (dict, list)):
                versions_in(item, found, f"{where}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            versions_in(item, found, f"{where}[{index}]")


def check_versions(report: Report) -> None:
    check = report.check("version_parity")
    expected = package_version() if (ROOT / "misen" / "__init__.py").is_file() else None
    if expected is None:
        check.error("misen/__init__.py has no __version__", "misen/__init__.py")
    seen: dict[str, list[str]] = {}
    manifests = ("plugin.json", ".codex-plugin/plugin.json", ".claude-plugin/plugin.json",
                 ".claude-plugin/marketplace.json", ".agents/plugins/marketplace.json")
    for name in manifests:
        data = read_json(ROOT / name, check)
        if data is None:
            continue
        found: list[tuple[str, str]] = []
        versions_in(data, found, "$")
        if not found and name.endswith("marketplace.json"):
            check.warn("marketplace entries carry no version; parity checked on the manifests", name)
        elif not found:
            check.error("no version field", name)
        for where, version in found:
            seen.setdefault(version, []).append(f"{name}{where[1:]}")
            if expected and version != expected:
                check.error(f"version {version} != package version {expected} at {where}", name)
    pyproject = ROOT / "pyproject.toml"
    if not pyproject.is_file():
        check.error("file is missing", "pyproject.toml")
    else:
        static, dynamic = pyproject_version(pyproject)
        if static is not None:
            seen.setdefault(static, []).append("pyproject.toml")
            if expected and static != expected:
                check.error(f"version {static} != package version {expected}", "pyproject.toml")
        elif not dynamic:
            check.error("pyproject.toml declares no version", "pyproject.toml")
    for doc_name in ("README.md", "README.ko.md", "AGENT_INSTALL.md"):
        doc_path = ROOT / doc_name
        if not doc_path.is_file():
            check.error("file is missing", doc_name)
            continue
        doc_matches: list[tuple[int, str]] = []
        for line_no, line in enumerate(doc_path.read_text(encoding="utf-8").splitlines(), start=1):
            for match in DOC_VERSION_RE.finditer(line):
                doc_matches.append((line_no, match.group(1)))
        if not doc_matches:
            check.error("no version reference", doc_name)
        for line_no, version in doc_matches:
            seen.setdefault(version, []).append(f"{doc_name}:{line_no}")
            if expected and version != expected:
                check.error(f"version {version} != package version {expected}", doc_name, line_no)
    check.done(version=expected, seen={k: v for k, v in seen.items()})


def check_launchers(report: Report) -> None:
    check = report.check("launcher_parity")
    digests: dict[str, list[str]] = {}
    for skill in SKILL_NAMES:
        path = ROOT / "skills" / skill / "scripts" / "misen.py"
        if not path.is_file():
            check.error("launcher is missing", rel(path))
            continue
        digests.setdefault(hashlib.sha256(path.read_bytes()).hexdigest(), []).append(skill)
    if len(digests) > 1:
        check.error("skill launchers are not byte-identical: " + " | ".join(",".join(v) for v in digests.values()),
                    "skills/*/scripts/misen.py")
    check.done(groups=list(digests.values()))


def check_licenses(report: Report) -> None:
    check = report.check("license_parity")
    root_license = ROOT / "LICENSE"
    if not root_license.is_file():
        check.error("file is missing", "LICENSE")
        check.done()
        return
    for skill in SKILL_NAMES:
        path = ROOT / "skills" / skill / "LICENSE"
        if not path.is_file():
            check.error("file is missing", rel(path))
        elif path.read_bytes() != root_license.read_bytes():
            check.error("differs from the root LICENSE", rel(path))
    check.done()


def split_frontmatter(text: str) -> tuple[dict[str, str], str]:
    if not text.startswith("---\n"):
        return {}, text
    head, sep, body = text[4:].partition("\n---\n")
    if not sep:
        return {}, text
    meta = {}
    for line in head.splitlines():
        key, colon, value = line.partition(":")
        if colon:
            meta[key.strip()] = value.strip()
    return meta, body.lstrip("\n")


def machine_density(text: str) -> tuple[int, int, float]:
    """Compute (machine_lines, content_lines, ratio) under the Gate 2 anti-gaming equation."""
    norm = text.replace("\r\n", "\n")
    norm = re.sub(r"^---\n[\s\S]*?\n---\n", "", norm)
    in_fence = False
    fence_tok = ""
    machine = 0
    content = 0
    for line in norm.split("\n"):
        stripped = line.strip()
        m_fence = FENCE_RE.match(line)
        if m_fence:
            tok = m_fence.group(1)
            if not in_fence:
                in_fence = True
                fence_tok = tok
            elif tok == fence_tok:
                in_fence = False
            continue
        if in_fence:
            if stripped:
                content += 1
                machine += 1
            continue
        if not stripped or re.match(r"^#{1,6}\s", line):
            continue
        if re.match(r"^\s*\|[\s:|-]+\|\s*$", line):
            continue
        content += 1
        if re.match(r"^\s*\|.*\|\s*$", line):
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            if len(cells) >= 2 and all(len(c.split()) <= 28 for c in cells):
                machine += 1
                continue
        if re.match(r"^\s*(?:[-*+]|\d+\.)\s+", line):
            stops = len(re.findall(r"[.!?。]\s", line + " "))
            if len(line) <= 240 and stops <= 2:
                machine += 1
                continue
    return machine, content, (machine / content if content else 1.0)


def check_agents(report: Report) -> None:
    check = report.check("agents_parity")
    env = dict(os.environ, MISEN_ROOT=str(ROOT), PYTHONDONTWRITEBYTECODE="1",
               PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get("PYTHONPATH")])))
    env.pop("MISEN_HOME", None)
    proc = subprocess.run([sys.executable, "-m", "misen", "protocol", "agents", "--check"], cwd=ROOT, env=env,
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode == 0:
        check.done(method="misen protocol agents --check")
        return
    unsupported = proc.returncode == 2 and re.search(r"invalid choice|unrecognized|unknown|not available",
                                                     proc.stderr + proc.stdout, re.I)
    if not unsupported:
        detail = (proc.stdout.strip() or proc.stderr.strip())[-400:]
        check.error(f"misen protocol agents --check failed (exit {proc.returncode}): {detail}", "agents")
        check.done(method="misen protocol agents --check")
        return
    roles_dir, agents_dir = ROOT / "misen" / "roles", ROOT / "agents"
    roles = {p.stem: p for p in sorted(roles_dir.glob("*.md")) if p.stem != "showrunner"}
    agents = {p.stem: p for p in sorted(agents_dir.glob("*.md"))}
    for name in sorted(set(roles) - set(agents)):
        check.error("role has no agent file", f"agents/{name}.md")
    for name in sorted(set(agents) - set(roles)):
        check.error("agent file has no role document", rel(agents[name]))
    for name in sorted(set(roles) & set(agents)):
        _, role_body = split_frontmatter(roles[name].read_text(encoding="utf-8").replace("\r\n", "\n"))
        meta, agent_body = split_frontmatter(agents[name].read_text(encoding="utf-8").replace("\r\n", "\n"))
        if meta.get("name") != name:
            check.error(f"frontmatter name {meta.get('name')!r} != {name!r}", rel(agents[name]))
        if role_body.strip() not in agent_body:
            check.error("body does not contain the role document", rel(agents[name]))
    check.done(method="frontmatter and body comparison")


def check_skill_sizes(report: Report) -> None:
    check = report.check("skill_size")
    sizes = {}
    tot_machine = tot_content = 0
    ref_files = 0
    for skill in SKILL_NAMES:
        path = ROOT / "skills" / skill / "SKILL.md"
        if not path.is_file():
            check.error("file is missing", rel(path))
            continue
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        lines = len(text.splitlines())
        sizes[skill] = {"lines": lines, "chars": len(text)}
        if not SKILL_MIN_LINES <= lines <= SKILL_MAX_LINES:
            check.error(f"{lines} lines; allowed {SKILL_MIN_LINES}..{SKILL_MAX_LINES}", rel(path))
        if len(text) >= SKILL_MAX_CHARS:
            check.error(f"{len(text)} chars; must be under {SKILL_MAX_CHARS}", rel(path))
        if text.startswith("---\n"):
            head, sep, _ = text[4:].partition("\n---\n")
            if not sep:
                check.error("unclosed YAML frontmatter", rel(path))
            else:
                desc_lines = [ln for ln in head.splitlines() if ln.lstrip().startswith("description:")]
                if not desc_lines:
                    check.error("frontmatter missing description", rel(path))
                else:
                    raw_desc = desc_lines[0].partition(":")[2].strip()
                    if raw_desc in (">", ">-", "|", "|-") or not raw_desc:
                        check.error("description must be single-line trigger-only", rel(path))
                    else:
                        unquoted = raw_desc[1:-1] if len(raw_desc) >= 2 and raw_desc[0] == raw_desc[-1] and raw_desc[0] in "\"'" else raw_desc
                        if len(unquoted) > SKILL_DESC_MAX_CHARS:
                            check.error(f"description {len(unquoted)} chars > {SKILL_DESC_MAX_CHARS}", rel(path))
                        if DESC_WORKFLOW_RE.search(unquoted):
                            check.error("description contains workflow chain instead of trigger-only summary", rel(path))
        refs_dir = ROOT / "skills" / skill / "references"
        if refs_dir.is_dir():
            for ref_path in sorted(refs_dir.glob("*.md")):
                ref_files += 1
                m_cnt, c_cnt, ratio = machine_density(ref_path.read_text(encoding="utf-8"))
                tot_machine += m_cnt
                tot_content += c_cnt
                if ratio < REF_FILE_DENSITY_MIN:
                    check.error(f"machine_density {ratio:.3f} < {REF_FILE_DENSITY_MIN}", rel(ref_path))
    agg_ratio = (tot_machine / tot_content) if tot_content else 1.0
    if ref_files and agg_ratio < REF_AGGREGATE_DENSITY_MIN:
        check.error(f"aggregate reference machine_density {agg_ratio:.3f} < {REF_AGGREGATE_DENSITY_MIN}", "skills/*/references")
    check.done(sizes=sizes, ref_files=ref_files, ref_machine_density=round(agg_ratio, 4))


def check_marketplaces(report: Report) -> None:
    check = report.check("marketplace_source")
    claude = read_json(ROOT / ".claude-plugin" / "marketplace.json", check)
    if isinstance(claude, dict):
        plugins = claude.get("plugins")
        if not isinstance(plugins, list) or not plugins:
            check.error("no plugins listed", ".claude-plugin/marketplace.json")
        for entry in plugins or []:
            if entry.get("source") != "./":
                check.error(f"source must be \"./\", got {entry.get('source')!r}", ".claude-plugin/marketplace.json")
    codex_path = ROOT / ".agents" / "plugins" / "marketplace.json"
    codex = read_json(codex_path, check)
    if isinstance(codex, dict):
        for entry in codex.get("plugins") or []:
            source = entry.get("source")
            if not (isinstance(source, dict) and source.get("path") == "./") and source != "./":
                check.error(f"source must point at \"./\", got {source!r}", rel(codex_path))
    for name in ("plugin.json", ".codex-plugin/plugin.json", ".claude-plugin/plugin.json"):
        data = read_json(ROOT / name, check)
        if isinstance(data, dict) and "hooks" in data:
            check.error("plugin manifests must not declare hooks", name)
    check.done()


def check_links(report: Report) -> None:
    check = report.check("markdown_links")
    count = 0
    tests_root = ROOT / "tests"
    for path in iter_files(suffixes={".md"}, names=frozenset()):
        text = read_text(path)
        if text is None:
            continue
        is_test = tests_root in path.parents
        fenced = False
        for number, line in enumerate(text.splitlines(), start=1):
            if FENCE_RE.match(line):
                fenced = not fenced
                continue
            if fenced:
                continue
            for match in LINK_RE.finditer(re.sub(r"`[^`\n]*`", "", line)):
                target = match.group("target").strip("<>")
                if re.match(r"^(?:[A-Za-z][A-Za-z0-9+.-]*:|#|//)", target):
                    continue
                count += 1
                destination = (path.parent / target.split("#", 1)[0].split("?", 1)[0]).resolve()
                if not destination.exists():
                    check.error(f"broken link {target!r}", rel(path), number)
            if not is_test:
                bad_ref = DELETED_REF_RE.search(line)
                if bad_ref:
                    check.error(f"reference to deleted artifact {bad_ref.group(0)!r}", rel(path), number)
    check.done(links_checked=count)


def comment_tokens(source: str) -> list[tuple[int, str, bool]]:
    out: list[tuple[int, str, bool]] = []
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return out
    for token in tokens:
        if token.type == tokenize.COMMENT:
            trailing = bool(token.line[:token.start[1]].strip())
            out.append((token.start[0], token.string, trailing))
    return out


def comment_blocks(source: str) -> list[tuple[int, list[str], bool]]:
    """Comment runs as (first line, lines without the marker, trailing). Trailing comments follow code."""
    blocks: list[tuple[int, list[str], bool]] = []
    previous_line = -2
    for row, raw, trailing in comment_tokens(source):
        text = raw[1:]
        text = text[1:] if text.startswith(" ") else text
        if not trailing and blocks and not blocks[-1][2] and row == previous_line + 1:
            blocks[-1][1].append(text)
        else:
            blocks.append((row, [text], trailing))
        previous_line = row
    return blocks


def is_code(text: str) -> bool:
    if DIRECTIVE_RE.match(text) or not text.strip():
        return False
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return False
    for node in ast.walk(tree):
        if isinstance(node, STATEMENT_NODES):
            return True
        if isinstance(node, ast.AnnAssign) and not DIRECTIVE_RE.match(text):
            return True
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and CALL_START_RE.match(text.strip()):
            return True
    return False


def commented_out_code(source: str) -> list[int]:
    if "#" not in source:
        return []
    found = []
    for row, lines, trailing in comment_blocks(source):
        joined = "\n".join(lines)
        if trailing:
            hit = is_code(joined)
        else:
            hit = is_code(joined) or any(is_code(line) for line in lines)
        if hit:
            found.append(row)
    return found


def check_clean_code(report: Report) -> None:
    check = report.check("clean_code")
    scanned = 0
    self_path = Path(__file__).resolve()
    tests_root = ROOT / "tests"
    for path in iter_files():
        text = read_text(path)
        if text is None:
            continue
        scanned += 1
        is_test = tests_root in path.parents
        if path.suffix in CODE_SUFFIXES:
            for row in commented_out_code(text):
                check.error("commented-out code", rel(path), row)
            if path != self_path:
                for row, raw_comment, _ in comment_tokens(text):
                    if BANNER_COMMENT_RE.match(raw_comment):
                        check.error("section-ruler banner comment", rel(path), row)
                        continue
                    for label, pattern in HISTORY_PATTERNS:
                        if pattern.search(raw_comment):
                            check.error(label, rel(path), row)
                            break
        check_deleted = not is_test and path != self_path
        if check_deleted and DELETED_REF_RE.search(text):
            for number, line in enumerate(text.splitlines(), start=1):
                bad_ref = DELETED_REF_RE.search(line)
                if bad_ref:
                    check.error(f"reference to deleted artifact {bad_ref.group(0)!r}", rel(path), number)
    check.done(files_scanned=scanned)


def _validate_handler_obj(handler: object, where: str, check: Check, *, require_relative: bool = False) -> None:
    if not isinstance(handler, dict):
        check.error("hook handler must be an object", where)
        return
    if handler.get("type", "command") != "command":
        check.error("hook handler type must be 'command'", where)
    cmd = handler.get("command")
    if not isinstance(cmd, str) or not cmd.strip():
        check.error("hook handler requires a non-empty command string", where)
        return
    if "if" in handler and (not isinstance(handler["if"], str) or not handler["if"].strip()):
        check.error("hook handler 'if' must be a non-empty permission rule string", where)
    for field_name in ("command", "commandWindows"):
        val = handler.get(field_name)
        if isinstance(val, str) and DRIVE_PATH_RE.search(val):
            check.error(f"{field_name} contains a non-portable machine path", where)
    if require_relative and "${" in cmd:
        check.error("Antigravity root hooks.json command must use relative plugin paths without ${VAR}", where)


def validate_hooks_json(path: Path, check: Check) -> None:
    relative = rel(path)
    if relative not in ALLOWED_HOOK_FILES:
        check.error("hooks.json is only allowed at hooks.json or hooks/hooks.json", relative)
        return
    data = read_json(path, check)
    if not isinstance(data, dict) or not data:
        check.error("hooks.json must be a non-empty JSON object", relative)
        return
    if relative == "hooks.json":
        for guard_name, spec in data.items():
            if not isinstance(spec, dict):
                check.error(f"{guard_name}: expected hook configuration object", relative)
                continue
            for ev in ("PreToolUse", "PostToolUse"):
                if ev in spec:
                    groups = spec[ev]
                    if not isinstance(groups, list) or not groups:
                        check.error(f"{guard_name}.{ev} must be a non-empty grouped list", relative)
                        continue
                    for grp in groups:
                        if not isinstance(grp, dict) or not isinstance(grp.get("matcher"), str) or not isinstance(grp.get("hooks"), list) or not grp["hooks"]:
                            check.error(f"{guard_name}.{ev} entries require matcher and hooks[]", relative)
                            continue
                        for h in grp["hooks"]:
                            _validate_handler_obj(h, relative, check, require_relative=True)
            for ev in ("Stop", "SessionStart"):
                if ev in spec:
                    flat = spec[ev]
                    if not isinstance(flat, list) or not flat:
                        check.error(f"{guard_name}.{ev} must be a non-empty flat handler list", relative)
                        continue
                    for h in flat:
                        if isinstance(h, dict) and "hooks" in h:
                            check.error(f"{guard_name}.{ev} must be flat (no grouped hooks wrapper)", relative)
                        else:
                            _validate_handler_obj(h, relative, check, require_relative=True)
    else:
        hooks_map = data.get("hooks")
        if not isinstance(hooks_map, dict) or not hooks_map:
            check.error("hooks/hooks.json requires a non-empty top-level 'hooks' object", relative)
            return
        for ev, groups in hooks_map.items():
            if not isinstance(groups, list) or not groups:
                check.error(f"hooks.{ev} must be a non-empty grouped list", relative)
                continue
            for grp in groups:
                if not isinstance(grp, dict) or not isinstance(grp.get("hooks"), list) or not grp["hooks"]:
                    check.error(f"hooks.{ev} entries require hooks[] wrapper", relative)
                    continue
                for h in grp["hooks"]:
                    _validate_handler_obj(h, relative, check, require_relative=False)


def check_hooks(report: Report) -> None:
    check = report.check("hooks_contract")
    for required in ("hooks.json", "hooks/hooks.json", "hooks/hook_guard.py"):
        target = ROOT / required
        if not target.is_file():
            check.error("file is missing", required)
    if (ROOT / "hooks" / "hook_guard.py").is_file():
        shim_lines = len((ROOT / "hooks" / "hook_guard.py").read_text(encoding="utf-8").splitlines())
        if shim_lines >= 80:
            check.error(f"hook_guard.py shim is {shim_lines} lines; must be < 80", "hooks/hook_guard.py")
    for folder, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        if "hooks.json" in files:
            validate_hooks_json(Path(folder, "hooks.json"), check)
    check.done()


def git_lines(*args: str) -> list[str] | None:
    try:
        proc = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True)
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    return [p.decode("utf-8", "replace") for p in proc.stdout.split(b"\0") if p]


def check_repo_hygiene(report: Report) -> None:
    check = report.check("repo_hygiene")
    ignore = ROOT / ".gitignore"
    ignored = ignore.read_text(encoding="utf-8") if ignore.is_file() else ""
    if not ignore.is_file():
        check.error("file is missing", ".gitignore")
    for needed in ("__pycache__/", "*.pyc", ".misen-vault/", ".misen/"):
        if needed not in ignored.splitlines():
            check.error(f".gitignore does not list {needed}", ".gitignore")
    tracked = git_lines("ls-files", "-z")
    if tracked is not None:
        for name in tracked:
            if "__pycache__" in name or name.endswith((".pyc", ".pyo")):
                check.error("bytecode is tracked", name)
    hook = ROOT / ".githooks" / "pre-commit"
    if not hook.is_file():
        check.error("file is missing", ".githooks/pre-commit")
    check.done(tracked_files=None if tracked is None else len(tracked))


def run(argv, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", **kwargs)


def _record_digest(data: bytes) -> str:
    digest = hashlib.sha256(data).digest()
    return "sha256=" + base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def build_pep427_wheel(source: Path, out_dir: Path) -> Path:
    """Build a PEP 427 wheel using only stdlib zipfile and tomllib."""
    pyproject = tomllib.loads((source / "pyproject.toml").read_text(encoding="utf-8"))
    project = pyproject["project"]
    name = project["name"]
    version = project.get("version") or package_version()
    if not version:
        raise ValueError("Cannot resolve package version")
    dist = re.sub(r"[-_.]+", "_", name)
    wheel_path = out_dir / f"{dist}-{version}-py3-none-any.whl"
    dist_info = f"{dist}-{version}.dist-info"

    package_root = source / "misen"
    included: dict[str, bytes] = {}
    for file_path in sorted(package_root.rglob("*")):
        if not file_path.is_file():
            continue
        if "__pycache__" in file_path.parts or file_path.suffix in (".pyc", ".pyo"):
            continue
        rel_pkg = file_path.relative_to(package_root).as_posix()
        if (
            file_path.suffix == ".py"
            or (rel_pkg.startswith("profiles/") and file_path.suffix == ".json")
            or (rel_pkg.startswith("roles/") and file_path.suffix == ".md")
        ):
            included[file_path.relative_to(source).as_posix()] = file_path.read_bytes()

    meta_lines = [
        "Metadata-Version: 2.1",
        f"Name: {name}",
        f"Version: {version}",
        f"Summary: {project.get('description', '')}",
        f"Requires-Python: {project.get('requires-python', '>=3.11')}",
    ]
    included[f"{dist_info}/METADATA"] = ("\n".join(meta_lines) + "\n").encode("utf-8")
    included[f"{dist_info}/WHEEL"] = (
        "Wheel-Version: 1.0\nGenerator: misen-verify-release\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
    ).encode("utf-8")
    scripts = project.get("scripts") or {}
    if scripts:
        ep_lines = ["[console_scripts]"] + [f"{k} = {v}" for k, v in sorted(scripts.items())]
        included[f"{dist_info}/entry_points.txt"] = ("\n".join(ep_lines) + "\n").encode("utf-8")

    record_rows = [f"{arc},{_record_digest(data)},{len(data)}" for arc, data in sorted(included.items())]
    record_rows.append(f"{dist_info}/RECORD,,")
    included[f"{dist_info}/RECORD"] = ("\n".join(record_rows) + "\n").encode("utf-8")

    out_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(wheel_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arc, data in sorted(included.items()):
            zf.writestr(arc, data)
    return wheel_path


def check_wheel(report: Report) -> None:
    check = report.check("wheel_smoke")
    with tempfile.TemporaryDirectory(prefix="misen_wheel_") as tmp:
        work = Path(tmp)
        source = work / "src"
        shutil.copytree(ROOT, source, ignore=shutil.ignore_patterns(".git", "__pycache__", "dist", "build", "*.egg-info",
                                                                     ".misen-vault", ".misen", "release"))
        wheels = work / "wheels"
        if importlib.util.find_spec("setuptools") is not None:
            build = run([sys.executable, "-m", "pip", "wheel", ".", "--no-deps", "-w", str(wheels), "-q"], cwd=source)
            files = sorted(wheels.glob("misen-*.whl"))
            if build.returncode != 0 or not files:
                check.error("wheel build failed: " + (build.stderr.strip() or build.stdout.strip())[-400:],
                            "pyproject.toml")
                check.done()
                return
            wheel_file = files[0]
        else:
            wheel_file = build_pep427_wheel(source, wheels)

        with zipfile.ZipFile(wheel_file) as archive:
            names = set(archive.namelist())
        for needed in ("misen/profiles/genres.json", "misen/roles/showrunner.md",
                       "misen/profiles/schemas/scene_cards.schema.json", "misen/profiles/rubrics/visual_rubric.json",
                       "misen/core_io.py", "misen/hook_guard.py", "misen/workers/blender_5pass_worker.py"):
            if needed not in names:
                check.error(f"wheel lacks package data {needed}", wheel_file.name)
        for forbidden in ("misen/profiles/schemas/verdict.schema.json", "misen/profiles/schemas/beat_contract.schema.json",
                          "misen/profiles/schemas/ledger_entry.schema.json", "misen/gate.py", "misen/mcp_server.py"):
            if forbidden in names:
                check.error(f"wheel contains deleted artifact {forbidden}", wheel_file.name)

        venv = work / "venv"
        made = run([sys.executable, "-m", "venv", str(venv)])
        python = venv / ("Scripts" if os.name == "nt" else "bin") / ("python.exe" if os.name == "nt" else "python")
        if made.returncode != 0 or not python.is_file():
            check.error("venv creation failed: " + made.stderr.strip()[-300:])
            check.done()
            return
        installed = run([str(python), "-m", "pip", "install", "--no-deps", "-q", str(wheel_file)])
        if installed.returncode != 0:
            check.error("wheel install failed: " + installed.stderr.strip()[-300:])
            check.done()
            return
        neutral = work / "cwd"
        neutral.mkdir()
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "MISEN_ROOT", "MISEN_HOME")}
        env["MISEN_HOME"] = str(work / "home")
        for argv in (["protocol", "show", "showrunner"], ["rig", "doctor", "--json"], ["prose", "explain-thresholds"]):
            result = run([str(python), "-m", "misen", *argv], cwd=neutral, env=env)
            if result.returncode != 0 or not result.stdout.strip():
                check.error(f"misen {' '.join(argv)} failed (exit {result.returncode}): "
                            f"{(result.stderr or result.stdout).strip()[-300:]}")
        for skill in SKILL_NAMES:
            launcher = ROOT / "skills" / skill / "scripts" / "misen.py"
            if launcher.is_file():
                result = run([str(python), str(launcher), "--version"], cwd=neutral, env=env)
                if result.returncode != 0 or "misen" not in result.stdout:
                    check.error(f"launcher of {skill} failed (exit {result.returncode})", rel(launcher))
    check.done(wheel=wheel_file.name)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--wheel", action="store_true", help="also build a wheel and smoke-test it in a clean venv")
    parser.add_argument("--out", help="also write the JSON report to this file")
    args = parser.parse_args(argv)
    report = Report()
    steps = [check_versions, check_launchers, check_licenses, check_agents, check_skill_sizes, check_marketplaces,
             check_links, check_clean_code, check_repo_hygiene, check_hooks]
    if args.wheel:
        steps.append(check_wheel)
    for step in steps:
        try:
            step(report)
        except Exception as exc:
            report.errors.append({"check": step.__name__, "message": f"{type(exc).__name__}: {exc}", "path": None,
                                  "line": None})
    result = report.as_json()
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    sys.stdout.buffer.write((text + "\n").encode("utf-8"))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
