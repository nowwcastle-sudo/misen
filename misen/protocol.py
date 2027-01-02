"""Role protocols: ``misen protocol show <role>`` and the generated ``agents/*.md`` files.

The role documents in ``misen/roles/*.md`` are the single source. Claude Code agent files are generated from
them (``generate_agent``) and verified byte for byte (``check_agents``).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from misen import core_io, rig

ROLES = ("showrunner", "canon-architect", "prose-author", "visual-artisan", "prose-critic", "visual-judge")
AGENT_ROLES = tuple(role for role in ROLES if role != "showrunner")
READ_ONLY_TOOLS = "[Read, Glob, Grep]"
AGENTS_DIR = "agents"


def default_root() -> Path:
    """The plugin source folder: ``$MISEN_ROOT`` when set, else the folder that contains this package."""
    configured = os.environ.get("MISEN_ROOT")
    return Path(configured).expanduser() if configured else Path(__file__).resolve().parents[1]


def role_text(role: str) -> str:
    if role not in ROLES:
        raise ValueError(f"unknown role {role!r}; roles: {', '.join(ROLES)}")
    return rig.read_resource_text("roles", f"{role}.md").replace("\r\n", "\n")


def parse_role(text: str) -> tuple[dict[str, str], str]:
    """Split a role document into its frontmatter fields and body."""
    if not text.startswith("---\n"):
        raise ValueError("role document must start with a frontmatter block")
    head, sep, body = text[4:].partition("\n---\n")
    if not sep:
        raise ValueError("role frontmatter is not closed")
    meta: dict[str, str] = {}
    for line in head.splitlines():
        key, colon, value = line.partition(":")
        if not colon or not key.strip():
            raise ValueError(f"bad frontmatter line {line!r}")
        meta[key.strip()] = value.strip()
    return meta, body.lstrip("\n")


def role_body(role: str) -> str:
    """The role document without its frontmatter; the gate opens a judge prompt with it."""
    return parse_role(role_text(role))[1]


def role_info(role: str) -> dict[str, Any]:
    meta, body = parse_role(role_text(role))
    return {"role": role, "access": meta.get("access"), "description": meta.get("description"), "body": body}


def generate_agent(role: str) -> str:
    """Claude Code agent file for ``role``; read-only roles are limited to Read, Glob and Grep."""
    if role not in AGENT_ROLES:
        raise ValueError(f"no agent file for role {role!r}; agent roles: {', '.join(AGENT_ROLES)}")
    meta, body = parse_role(role_text(role))
    lines = ["---", f"name: {role}", f"description: {json.dumps(meta['description'], ensure_ascii=False)}"]
    if meta.get("access") == "read-only":
        lines.append(f"tools: {READ_ONLY_TOOLS}")
    lines.append("---")
    return "\n".join(lines) + "\n\n" + body.rstrip("\n") + "\n"


def check_agents(root: Path | str | None = None) -> list[str]:
    """Problems found in ``<root>/agents``; empty when every generated file matches and nothing else is there."""
    folder = Path(root or default_root()) / AGENTS_DIR
    problems: list[str] = []
    expected = {f"{role}.md": generate_agent(role) for role in AGENT_ROLES}
    for name, text in expected.items():
        path = folder / name
        if not path.is_file():
            problems.append(f"{AGENTS_DIR}/{name}: missing")
        elif path.read_bytes().decode("utf-8-sig").replace("\r\n", "\n") != text:
            problems.append(f"{AGENTS_DIR}/{name}: differs from the generated file")
    if folder.is_dir():
        problems.extend(f"{AGENTS_DIR}/{path.name}: not generated from a role"
                        for path in sorted(folder.iterdir()) if path.is_file() and path.name not in expected)
    return problems


def write_agents(root: Path | str | None = None) -> list[Path]:
    folder = Path(root or default_root()) / AGENTS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for role in AGENT_ROLES:
        target = folder / f"{role}.md"
        core_io.atomic_write_bytes(target, generate_agent(role).encode("utf-8"))
        written.append(target)
    return written


def _emit(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _cmd_show(args) -> int:
    try:
        info = role_info(args.role)
    except ValueError as exc:
        print(f"misen: {exc}", file=sys.stderr)
        return 2
    if args.json:
        _emit(info)
    else:
        print(role_text(args.role), end="")
    return 0


def _cmd_agents(args) -> int:
    root = Path(args.root) if args.root else default_root()
    if args.write:
        _emit({"ok": True, "written": [str(path) for path in write_agents(root)]})
        return 0
    problems = check_agents(root)
    _emit({"ok": not problems, "problems": problems})
    return 1 if problems else 0


def register(cli) -> None:
    group = cli.group("protocol", "Role protocols and generated agent files")
    show = group.add_parser("show", help="print a role protocol", description="Print a role protocol.")
    show.add_argument("role", choices=ROLES)
    show.add_argument("--json", action="store_true", help="print {role, access, description, body}")
    show.set_defaults(func=_cmd_show)
    agents = group.add_parser("agents", help="generate or verify agents/*.md",
                              description="Generate agents/*.md from the role documents, or verify them.")
    mode = agents.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="write agents/*.md")
    mode.add_argument("--check", action="store_true", help="exit 1 when agents/*.md differ from the roles")
    agents.add_argument("--root", help="plugin source folder (default: this checkout or $MISEN_ROOT)")
    agents.set_defaults(func=_cmd_agents)
