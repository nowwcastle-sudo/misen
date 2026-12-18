"""Manifests, generated agent files, the read-only MCP server, the installer and the built wheel.

Every environment is a temporary folder. The installer runs against fake Claude Code, Codex and Hermes
command lines; nothing here touches a real harness configuration.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import types
import zipfile
from pathlib import Path
from unittest import mock

from tests.base import ROOT, MisenTestCase

import misen
from misen import installer, mcp_server, protocol
from misen.installer import Context, Roots, RunResult

SKILLS = ("misen-canon", "misen-prose", "misen-scene")
READ_ONLY_ROLES = ("prose-critic", "visual-judge")
MCP_TOOLS = ("rig_doctor", "protocol_show", "ledger_status", "plane1_lint")


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def tree(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


class ManifestTests(MisenTestCase):
    def test_versions_and_names_match_the_package(self) -> None:
        manifests = {
            "plugin.json": read_json(ROOT / "plugin.json"),
            ".claude-plugin/plugin.json": read_json(ROOT / ".claude-plugin" / "plugin.json"),
            ".codex-plugin/plugin.json": read_json(ROOT / ".codex-plugin" / "plugin.json"),
        }
        for name, manifest in manifests.items():
            self.assertEqual(manifest["name"], "misen", name)
            self.assertEqual(manifest["version"], misen.__version__, name)
            self.assertTrue(manifest["description"], name)
        self.assertEqual(manifests["plugin.json"]["extensions"]["com.openai"]["release_version"], misen.__version__)

    def test_skills_are_listed_and_exist(self) -> None:
        listed = [f"./skills/{name}" for name in SKILLS]
        self.assertEqual(read_json(ROOT / ".claude-plugin" / "plugin.json")["skills"], listed)
        self.assertEqual(read_json(ROOT / "plugin.json")["extensions"]["com.openai"]["skills"], listed)
        self.assertEqual(read_json(ROOT / ".codex-plugin" / "plugin.json")["skills"], "./skills/")
        for name in SKILLS:
            self.assertTrue((ROOT / "skills" / name / "SKILL.md").is_file(), name)

    def test_every_reference_a_skill_names_exists(self) -> None:
        for name in SKILLS:
            folder = ROOT / "skills" / name
            text = (folder / "SKILL.md").read_text(encoding="utf-8")
            for reference in sorted(set(re.findall(r"`(?:references/)?([a-z0-9-]+\.md)`", text))):
                self.assertTrue((folder / "references" / reference).is_file(), f"{name}: {reference}")

    def test_the_length_is_asked_before_any_card(self) -> None:
        prose = ROOT / "skills" / "misen-prose"
        router = (prose / "SKILL.md").read_text(encoding="utf-8").split("## Router")[1].split("## 1 Cards")[0]
        self.assertIn("How long?", router)
        schema = read_json(ROOT / "misen" / "profiles" / "schemas" / "project_manifest.schema.json")
        tiers = schema["properties"]["narrative_scale_profile"]["properties"]["tier"]["enum"]
        cards = (prose / "references" / "cards-and-stage.md").read_text(encoding="utf-8")
        scale = cards.split("## Scale")[1].split("\n## ")[0]
        for tier in tiers:
            self.assertIn(f"`{tier}`", scale)
        unanswered = next(line for line in router.splitlines() if line.startswith("Unanswered"))
        self.assertTrue(any(f"`{tier}`" in unanswered for tier in tiers))

    def test_the_owners_topic_or_draft_is_asked_for_first(self) -> None:
        prose = ROOT / "skills" / "misen-prose"
        rows = [line for line in (prose / "SKILL.md").read_text(encoding="utf-8").split("## Router")[1]
                .split("## 1 Cards")[0].splitlines() if line.startswith("| ") and "?" in line]
        self.assertIn("topic or draft", rows[0])
        cards = (prose / "references" / "cards-and-stage.md").read_text(encoding="utf-8")
        self.assertLess(cards.index("## Source"), cards.index("## Scale"))
        source = cards.split("## Source")[1].split("\n## ")[0]
        for mode in ("`polish`", "`restructure`", "`seed`"):
            self.assertIn(mode, source)
        review = (prose / "references" / "owner-review.md").read_text(encoding="utf-8")
        self.assertIn("the owner's material", review.split("## Blueprint")[1].split("\n## ")[0])

    def test_audition_samples_are_checked_before_the_owner_sees_them(self) -> None:
        audition = (ROOT / "skills" / "misen-scene" / "references" / "style-audition.md").read_text(encoding="utf-8")
        check = audition.split("## Before showing")[1].split("\n## ")[0]
        for term in ("key light", "`negative_text`", "100%"):
            self.assertIn(term, check)
        self.assertLess(audition.index("## Before showing"), audition.index("## Showing the owner"))

    def test_the_owner_picks_the_style_from_rendered_samples(self) -> None:
        scene = ROOT / "skills" / "misen-scene"
        skill = (scene / "SKILL.md").read_text(encoding="utf-8")
        before = skill.split("## Before touching anything")[1].split("## Route")[0]
        self.assertIn("`style-audition.md`", before)
        self.assertIn("`style-audition.md`", skill.split("## Route")[1].split("## Decision tree")[0])
        audition = (scene / "references" / "style-audition.md").read_text(encoding="utf-8")
        for heading in ("## Shortlist", "## Samples", "## Showing the owner", "## NEVER"):
            self.assertIn(heading, audition)
        review = (ROOT / "skills" / "misen-prose" / "references" / "owner-review.md").read_text(encoding="utf-8")
        self.assertIn("style-audition.md", review)
        self.assertIn("style audition", protocol.role_text("showrunner"))

    def test_the_owner_sees_a_blueprint_before_any_draft(self) -> None:
        skill = (ROOT / "skills" / "misen-prose" / "SKILL.md").read_text(encoding="utf-8")
        cards_step = skill.split("## 1 Cards")[1].split("## 2 Draft")[0]
        self.assertIn("references/owner-review.md", cards_step)
        review = (ROOT / "skills" / "misen-prose" / "references" / "owner-review.md").read_text(encoding="utf-8")
        for heading in ("## Checkpoints", "## Blueprint", "## Owner-only commands"):
            self.assertIn(heading, review)
        self.assertIn("## Owner checkpoints", protocol.role_text("showrunner"))

    def test_marketplaces_point_at_the_repository_root(self) -> None:
        claude = read_json(ROOT / ".claude-plugin" / "marketplace.json")
        self.assertEqual(claude["name"], "misen")
        self.assertEqual([(p["name"], p["source"]) for p in claude["plugins"]], [("misen", "./")])
        codex = read_json(ROOT / ".agents" / "plugins" / "marketplace.json")
        self.assertEqual(codex["name"], "misen")
        self.assertEqual([(p["name"], p["source"]) for p in codex["plugins"]],
                         [("misen", {"source": "local", "path": "./"})])

    def test_pyproject_declares_packaging(self) -> None:
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertRegex(text, r'(?m)^requires-python\s*=\s*">=3\.10"')
        self.assertRegex(text, r"(?m)^dependencies\s*=\s*\[\]")
        self.assertRegex(text, r'(?m)^dynamic\s*=\s*\["version"\]')
        self.assertRegex(text, r'(?m)^version\s*=\s*\{attr\s*=\s*"misen\.__version__"\}')
        self.assertIn('"Private :: Do Not Upload"', text)
        self.assertRegex(text, r'(?m)^visual\s*=\s*\["Pillow[^"]*",\s*"numpy[^"]*"\]')
        self.assertRegex(text, r'(?m)^misen\s*=\s*"misen\.__main__:main"')
        package_data = re.search(r"(?ms)^\[tool\.setuptools\.package-data\]\s*(.*?)(?:^\[|\Z)", text).group(1)
        for pattern in ("profiles/**/*.json", "roles/*.md", "workers/*.py"):
            self.assertIn(pattern, package_data)

    def test_package_data_patterns_cover_shipped_data(self) -> None:
        self.assertTrue(list((ROOT / "misen" / "profiles").rglob("*.json")))
        self.assertEqual({p.stem for p in (ROOT / "misen" / "roles").glob("*.md")}, set(protocol.ROLES))
        self.assertTrue(list((ROOT / "misen" / "workers").glob("*.py")))

    def test_manifests_carry_no_machine_paths(self) -> None:
        files = ["plugin.json", ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json",
                 ".codex-plugin/plugin.json", ".agents/plugins/marketplace.json", "pyproject.toml"]
        for name in files:
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertNotRegex(text, r"(?<![A-Za-z])[A-Za-z]:[\\/]|/home/|@\w+\.\w+", name)

    def test_install_script_is_ascii_without_bom_and_delegates(self) -> None:
        data = (ROOT / "install.ps1").read_bytes()
        self.assertFalse(data.startswith(b"\xef\xbb\xbf"))
        data.decode("ascii")
        text = data.decode("ascii")
        self.assertIn("'-m', 'misen', 'install'", text)
        self.assertIn("--source", text)


class ProtocolTests(MisenTestCase):
    def test_agents_match_the_roles(self) -> None:
        self.assertEqual(protocol.check_agents(ROOT), [])
        self.assertEqual(sorted(p.stem for p in (ROOT / "agents").glob("*.md")), sorted(protocol.AGENT_ROLES))

    def test_frontmatter_limits_read_only_roles(self) -> None:
        self.assertNotIn("showrunner", protocol.AGENT_ROLES)
        for role in protocol.AGENT_ROLES:
            head = protocol.generate_agent(role).split("\n---\n", 1)[0].splitlines()
            keys = [line.partition(":")[0] for line in head[1:]]
            if role in READ_ONLY_ROLES:
                self.assertEqual(keys, ["name", "description", "tools"], role)
                self.assertIn("tools: Read, Glob, Grep", head)
            else:
                self.assertEqual(keys, ["name", "description"], role)
            self.assertIn(f"name: {role}", head)
        with self.assertRaises(ValueError):
            protocol.generate_agent("showrunner")

    def test_check_agents_reports_missing_edited_and_stray_files(self) -> None:
        root = self.tmp / "plugin"
        self.assertEqual(len(protocol.check_agents(root)), len(protocol.AGENT_ROLES))
        protocol.write_agents(root)
        self.assertEqual(protocol.check_agents(root), [])
        (root / "agents" / "prose-critic.md").write_text("edited\n", encoding="utf-8")
        (root / "agents" / "extra.md").write_text("x\n", encoding="utf-8")
        (root / "agents" / "visual-judge.md").unlink()
        problems = protocol.check_agents(root)
        self.assertEqual(len(problems), 3)
        self.assertTrue(any("prose-critic.md" in p and "differs" in p for p in problems))
        self.assertTrue(any("extra.md" in p for p in problems))
        self.assertTrue(any("visual-judge.md" in p and "missing" in p for p in problems))

    def test_check_agents_tolerates_crlf_checkouts(self) -> None:
        root = self.tmp / "plugin"
        protocol.write_agents(root)
        path = root / "agents" / "prose-author.md"
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual(protocol.check_agents(root), [])

    def test_agents_command_writes_and_checks(self) -> None:
        root = self.tmp / "plugin"
        code, _, _ = self.run_cli("protocol", "agents", "--check", "--root", str(root))
        self.assertEqual(code, 1)
        code, _ = self.run_cli_json("protocol", "agents", "--write", "--root", str(root))
        self.assertEqual(code, 0)
        code, report = self.run_cli_json("protocol", "agents", "--check", "--root", str(root))
        self.assertEqual((code, report), (0, {"ok": True, "problems": []}))
        code, _, _ = self.run_cli("protocol", "agents", "--root", str(root))
        self.assertEqual(code, 2)

    def test_show_prints_every_role(self) -> None:
        for role in protocol.ROLES:
            code, out, _ = self.run_cli("protocol", "show", role)
            self.assertEqual(code, 0, role)
            self.assertEqual(out, protocol.role_text(role), role)
            self.assertTrue(out.startswith(f"---\nrole: {role}\n"), role)
            code, info = self.run_cli_json("protocol", "show", role, "--json")
            self.assertEqual((code, info["role"]), (0, role))
            self.assertTrue(info["body"].startswith("# "), role)

    def test_show_rejects_unknown_roles(self) -> None:
        code, _, err = self.run_cli("protocol", "show", "producer")
        self.assertEqual(code, 2)
        self.assertIn("invalid choice", err)


class McpServerTests(MisenTestCase):
    def session(self, requests: list) -> list[dict]:
        payload = "".join((r if isinstance(r, str) else json.dumps(r)) + "\n" for r in requests)
        proc = subprocess.run([sys.executable, "-m", "misen", "mcp", "serve"], input=payload, capture_output=True,
                              text=True, encoding="utf-8", cwd=ROOT, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.count("\n"), len(proc.stdout.splitlines()))
        return [json.loads(line) for line in proc.stdout.splitlines()]

    def test_exposes_exactly_the_four_read_only_tools(self) -> None:
        self.assertEqual(mcp_server.TOOL_NAMES, MCP_TOOLS)
        reply = mcp_server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        tools = reply["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], list(MCP_TOOLS))
        for tool in tools:
            self.assertTrue(tool["annotations"]["readOnlyHint"], tool["name"])
            self.assertFalse(tool["annotations"]["destructiveHint"], tool["name"])
            self.assertEqual(tool["inputSchema"]["type"], "object")

    def test_round_trip_over_a_pipe(self) -> None:
        prose = self.tmp / "beat.md"
        prose.write_text("비가 내렸다. 그는 문을 열었다.\n", encoding="utf-8")
        project = self.tmp / "project"
        project.mkdir()
        before = tree(self.tmp)
        replies = self.session([
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "ping"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
             "params": {"name": "protocol_show", "arguments": {"role": "showrunner"}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "rig_doctor", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call",
             "params": {"name": "ledger_status", "arguments": {"project_dir": str(project)}}},
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
             "params": {"name": "plane1_lint", "arguments": {"path": str(prose), "kind": "prose"}}},
            {"jsonrpc": "2.0", "id": 8, "method": "tools/call",
             "params": {"name": "plane1_lint", "arguments": {"path": str(self.tmp / "none.md"), "kind": "prose"}}},
        ])
        by_id = {r["id"]: r for r in replies}
        self.assertEqual(sorted(by_id), [1, 2, 3, 4, 5, 6, 7, 8])
        self.assertEqual(by_id[1]["result"]["serverInfo"], {"name": "misen", "version": misen.__version__})
        self.assertEqual(by_id[1]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(by_id[2]["result"], {})
        self.assertEqual([t["name"] for t in by_id[3]["result"]["tools"]], list(MCP_TOOLS))
        shown = json.loads(by_id[4]["result"]["content"][0]["text"])
        self.assertEqual(shown["role"], "showrunner")
        self.assertFalse(by_id[4]["result"]["isError"])
        self.assertIn("ok", json.loads(by_id[5]["result"]["content"][0]["text"]))
        self.assertFalse(json.loads(by_id[6]["result"]["content"][0]["text"])["ok"])
        lint = json.loads(by_id[7]["result"]["content"][0]["text"])
        self.assertEqual(lint["kind"], "prose")
        self.assertTrue(by_id[8]["result"]["isError"])
        self.assertEqual(tree(self.tmp), before)

    def test_protocol_errors(self) -> None:
        replies = self.session([
            "not json",
            {"jsonrpc": "2.0", "id": 1, "method": "resources/list"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "judge_run", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "protocol_show", "arguments": {"role": "nobody"}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "ledger_status", "arguments": {}}},
            {"id": 5, "method": "ping"},
            {"jsonrpc": "2.0", "method": "unknown/notification"},
            {"jsonrpc": "2.0", "id": 6, "method": "ping"},
        ])
        codes = [(r["id"], r["error"]["code"]) for r in replies if "error" in r]
        self.assertEqual(codes, [(None, -32700), (1, -32601), (2, -32602), (3, -32602), (4, -32602), (5, -32600)])
        self.assertEqual(replies[-1], {"jsonrpc": "2.0", "id": 6, "result": {}})

    def test_serve_command_is_registered_under_mcp(self) -> None:
        code, out, _ = self.run_cli("mcp")
        self.assertEqual(code, 2)


def make_source(root: Path) -> Path:
    """A minimal plugin source folder with files that must and must not be copied."""
    files = {
        "plugin.json": json.dumps({"name": "misen", "version": misen.__version__}),
        ".claude-plugin/plugin.json": "{}", ".claude-plugin/marketplace.json": "{}",
        ".codex-plugin/plugin.json": json.dumps({"version": misen.__version__}),
        ".agents/plugins/marketplace.json": "{}",
        "agents/a.md": "agent", "skills/s/SKILL.md": "skill", "misen/__init__.py": "", "misen/mod.py": "x = 1\n",
        "pyproject.toml": "[project]\n", "LICENSE": "MIT", "README.md": "readme",
        "misen/__pycache__/mod.cpython-314.pyc": "pyc", "misen/tests/t.py": "t", "tests/x.py": "t",
        ".git/config": "g", ".misen-vault/ledger.jsonl": "v", ".venv/pyvenv.cfg": "v", "notes/x.md": "d",
        "notes.txt": "n",
    }
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


SYNTHETIC_PAYLOAD = {
    "plugin.json", ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json", ".codex-plugin/plugin.json",
    ".agents/plugins/marketplace.json", "agents/a.md", "skills/s/SKILL.md", "misen/__init__.py", "misen/mod.py",
    "pyproject.toml", "LICENSE", "README.md",
}


def drop_section(text: str, header: str) -> str:
    kept, skipping = [], False
    for line in text.splitlines(keepends=True):
        if line.strip().startswith("["):
            skipping = line.strip() == header
        if not skipping:
            kept.append(line)
    return "".join(kept)


class FakeHarnesses:
    """Stands in for the claude, codex and hermes command lines by editing their state files."""

    def __init__(self, roots: Roots) -> None:
        self.roots = roots
        self.calls: list[list[str]] = []
        self.fail: dict[str, str] = {}
        self.hermes_enable_noop = False
        self.hermes_enabled = ["personal"]
        self.write_hermes()

    def write_hermes(self) -> None:
        items = "".join(f"    - {name}\n" for name in self.hermes_enabled)
        (self.roots.hermes / "config.yaml").write_text(
            f"model: x\nplugins:\n  # note\n  clone_timeout_seconds: 300\n  enabled:\n{items}  disabled:\n    - inactive\n"
            "memory:\n  enabled: true\n", encoding="utf-8")

    def __call__(self, argv: list[str], env=None) -> RunResult:
        tool, args = Path(argv[0]).stem, list(argv[1:])
        self.calls.append([tool, *args])
        if tool in self.fail:
            return RunResult(1, "", self.fail[tool])
        getattr(self, f"_{tool}")(args)
        return RunResult(0, "ok", "")

    def _claude(self, args: list[str]) -> None:
        base = self.roots.claude / "plugins"
        base.mkdir(parents=True, exist_ok=True)
        markets_path, installed_path = base / "known_marketplaces.json", base / "installed_plugins.json"
        markets = read_json(markets_path) if markets_path.exists() else {}
        installed = read_json(installed_path) if installed_path.exists() else {"version": 2, "plugins": {}}
        if args[:3] == ["plugin", "marketplace", "add"]:
            markets["misen"] = {"source": {"source": "directory", "path": args[3]}, "installLocation": args[3]}
        elif args[:3] == ["plugin", "marketplace", "remove"]:
            markets.pop(args[3], None)
        elif args[:2] in (["plugin", "install"], ["plugin", "update"]):
            cache = base / "cache" / "misen" / "misen" / misen.__version__
            (cache / ".claude-plugin").mkdir(parents=True, exist_ok=True)
            (cache / ".claude-plugin" / "plugin.json").write_text("{}", encoding="utf-8")
            installed["plugins"]["misen@misen"] = [{"scope": "user", "installPath": str(cache),
                                                    "version": misen.__version__}]
        elif args[:2] == ["plugin", "uninstall"]:
            installed["plugins"].pop("misen@misen", None)
        markets_path.write_text(json.dumps(markets), encoding="utf-8")
        installed_path.write_text(json.dumps(installed), encoding="utf-8")

    def _codex(self, args: list[str]) -> None:
        self.roots.codex.mkdir(parents=True, exist_ok=True)
        path = self.roots.codex / "config.toml"
        text = path.read_text(encoding="utf-8") if path.exists() else '[plugins."other@x"]\nenabled = true\n'
        if args[:3] == ["plugin", "marketplace", "add"]:
            text += f"\n[marketplaces.misen]\nsource_type = \"local\"\nsource = '{args[3]}'\n"
        elif args[:3] == ["plugin", "marketplace", "remove"]:
            text = drop_section(text, "[marketplaces.misen]")
        elif args[:2] == ["plugin", "add"]:
            cache = self.roots.codex / "plugins" / "cache" / "misen" / "misen" / misen.__version__
            source = re.search(r"\[marketplaces\.misen\][^\[]*?source = '([^']*)'", text)
            for relative, file in installer.payload_files(Path(source.group(1))) if source else []:
                (cache / relative).parent.mkdir(parents=True, exist_ok=True)
                (cache / relative).write_bytes(file.read_bytes())
            manifest = cache / ".codex-plugin" / "plugin.json"
            if not manifest.is_file():
                manifest.parent.mkdir(parents=True, exist_ok=True)
                manifest.write_text(json.dumps({"version": misen.__version__}), encoding="utf-8")
            text += '\n[plugins."misen@misen"]\nenabled = true\n'
        elif args[:2] == ["plugin", "remove"]:
            text = drop_section(text, '[plugins."misen@misen"]')
        path.write_text(text, encoding="utf-8")

    def _hermes(self, args: list[str]) -> None:
        if args[:2] == ["plugins", "enable"] and not self.hermes_enable_noop:
            self.hermes_enabled.append(args[2])
        elif args[:2] == ["plugins", "disable"]:
            self.hermes_enabled = [n for n in self.hermes_enabled if n != args[2]]
        self.write_hermes()


class InstallerCase(MisenTestCase):
    def setUp(self) -> None:
        super().setUp()
        home = self.tmp / "home"
        self.roots = Roots(claude=home / ".claude", codex=home / ".codex",
                           antigravity_plugins=home / "gemini" / "plugins", hermes=home / "hermes")
        self.roots.antigravity_plugins.mkdir(parents=True)
        (self.roots.hermes / "plugins").mkdir(parents=True)
        self.fake = FakeHarnesses(self.roots)
        self.ctx = Context(roots=self.roots, runner=self.fake, environ={}, which=lambda name: f"/fake/{name}")
        self.source = make_source(self.tmp / "source")

    def install(self, agents=installer.HARNESSES, **kwargs):
        return installer.run_action(self.ctx, "install", list(agents), source=self.source,
                                    dry_run=kwargs.pop("dry_run", False), **kwargs)

    def uninstall(self, agents=installer.HARNESSES):
        return installer.run_action(self.ctx, "uninstall", list(agents), source=None, dry_run=False)

    def cli_env(self) -> dict[str, str]:
        (self.roots.hermes / "bin").mkdir(exist_ok=True)
        (self.roots.hermes / "bin" / ("hermes.exe" if os.name == "nt" else "hermes")).write_text("", encoding="utf-8")
        return {"CLAUDE_CONFIG_DIR": str(self.roots.claude), "CODEX_HOME": str(self.roots.codex),
                "MISEN_ANTIGRAVITY_PLUGINS": str(self.roots.antigravity_plugins),
                "HERMES_HOME": str(self.roots.hermes), "MISEN_CLAUDE_EXE": "/fake/claude",
                "MISEN_CODEX_EXE": "/fake/codex"}


class InstallerPlanTests(InstallerCase):
    def test_dry_run_reports_every_harness_and_writes_nothing(self) -> None:
        env = self.cli_env()
        before = tree(self.tmp)
        with mock.patch.dict(os.environ, env):
            code, report = self.run_cli_json("install", "--agents", "claude,codex,antigravity,hermes", "--dry-run",
                                             "--json", "--source", str(self.source))
        self.assertEqual(code, 0)
        self.assertEqual((report["command"], report["dry_run"], report["version"]), ("install", True, misen.__version__))
        self.assertEqual(list(report["harnesses"]), ["claude", "codex", "antigravity", "hermes"])
        for name, record in report["harnesses"].items():
            self.assertEqual(record["status"], "planned", name)
            self.assertTrue(record["actions"], name)
        claude = " | ".join(report["harnesses"]["claude"]["actions"])
        self.assertIn("claude plugin marketplace add", claude)
        self.assertIn("claude plugin install misen@misen", claude)
        self.assertIn("codex plugin add misen@misen", " | ".join(report["harnesses"]["codex"]["actions"]))
        self.assertTrue(report["harnesses"]["antigravity"]["path"].endswith("misen"))
        self.assertIn("hermes plugins enable misen", " | ".join(report["harnesses"]["hermes"]["actions"]))
        self.assertEqual(tree(self.tmp), before)

    def test_human_output_lists_actions(self) -> None:
        with mock.patch.dict(os.environ, self.cli_env()):
            code, out, _ = self.run_cli("install", "--agents", "antigravity", "--dry-run", "--source", str(self.source))
        self.assertEqual(code, 0)
        self.assertIn("antigravity: planned", out)
        self.assertIn("(dry run)", out)

    def test_dry_run_flags_a_refusal(self) -> None:
        target = self.roots.antigravity_plugins / "misen"
        target.mkdir()
        (target / "mine.txt").write_text("keep", encoding="utf-8")
        with mock.patch.dict(os.environ, self.cli_env()):
            code, report = self.run_cli_json("install", "--agents", "antigravity", "--dry-run", "--json",
                                             "--source", str(self.source))
        self.assertEqual(code, 2)
        self.assertEqual(report["harnesses"]["antigravity"]["status"], "refused")

    def test_bad_arguments_exit_2(self) -> None:
        with mock.patch.dict(os.environ, self.cli_env()):
            self.assertEqual(self.run_cli("install", "--agents", "claude,bogus", "--dry-run")[0], 2)
            self.assertEqual(self.run_cli("install", "--agents", "claude", "--dry-run",
                                          "--source", str(self.tmp / "empty"))[0], 2)
        self.assertEqual(installer.parse_agents(None), (list(installer.HARNESSES), False))
        self.assertEqual(installer.parse_agents("hermes, claude,hermes"), (["hermes", "claude"], True))
        self.assertEqual(installer.parse_agents("all"), (list(installer.HARNESSES), True))

    def test_roots_follow_the_resolution_order(self) -> None:
        home = self.tmp / "h"
        local = self.tmp / "local"
        (local / "hermes").mkdir(parents=True)
        roots = installer.resolve_roots({"LOCALAPPDATA": str(local)}, home)
        self.assertEqual(roots.hermes, local / "hermes")
        self.assertEqual(roots.claude, home / ".claude")
        self.assertEqual(roots.codex, home / ".codex")
        self.assertEqual(roots.antigravity_plugins, home / ".gemini" / "config" / "plugins")
        roots = installer.resolve_roots({"LOCALAPPDATA": str(local), "HERMES_HOME": str(self.tmp / "hh"),
                                         "CLAUDE_CONFIG_DIR": str(self.tmp / "c"), "CODEX_HOME": str(self.tmp / "x")},
                                        home)
        self.assertEqual((roots.hermes, roots.claude, roots.codex), (self.tmp / "hh", self.tmp / "c", self.tmp / "x"))
        self.assertEqual(installer.resolve_roots({}, home).hermes, home / ".hermes")

    def test_hermes_enabled_reads_block_and_inline_lists(self) -> None:
        self.assertEqual(installer.hermes_enabled(self.roots.hermes), ["personal"])
        (self.roots.hermes / "config.yaml").write_text(
            "plugins:\n  enabled: [a, 'b']\n  disabled:\n    - c\ntools:\n  enabled:\n    - d\n", encoding="utf-8")
        self.assertEqual(installer.hermes_enabled(self.roots.hermes), ["a", "b"])
        self.assertEqual(installer.hermes_enabled(self.tmp / "missing"), [])


class InstallerExecutionTests(InstallerCase):
    def test_full_round_trip_with_mocked_clis(self) -> None:
        payload, code = self.install()
        self.assertEqual(code, 0, payload)
        self.assertEqual({n: r["status"] for n, r in payload["harnesses"].items()},
                         {"claude": "done", "codex": "done", "antigravity": "done", "hermes": "done"})
        self.assertEqual([c for c in self.fake.calls if c[0] == "claude"],
                         [["claude", "plugin", "marketplace", "add", str(self.source)],
                          ["claude", "plugin", "install", "misen@misen"]])
        self.assertEqual([c for c in self.fake.calls if c[0] == "codex"],
                         [["codex", "plugin", "marketplace", "add", str(self.source)],
                          ["codex", "plugin", "add", "misen@misen"]])
        self.assertEqual([c for c in self.fake.calls if c[0] == "hermes"], [["hermes", "plugins", "enable", "misen"]])
        self.assertEqual(installer.hermes_enabled(self.roots.hermes), ["personal", "misen"])

        report, code = installer.run_doctor(self.ctx, list(installer.HARNESSES))
        self.assertEqual(code, 0, report)
        for name, record in report["harnesses"].items():
            self.assertEqual(sorted(record), ["details", "healthy", "installed", "path"], name)
            self.assertTrue(record["installed"] and record["healthy"], name)

        calls = len(self.fake.calls)
        payload, code = self.install()
        self.assertEqual(code, 0)
        self.assertEqual({r["status"] for r in payload["harnesses"].values()}, {"unchanged"})
        self.assertEqual(len(self.fake.calls), calls)

        payload, code = self.uninstall()
        self.assertEqual(code, 0, payload)
        self.assertEqual({r["status"] for r in payload["harnesses"].values()}, {"done"})
        self.assertFalse((self.roots.antigravity_plugins / "misen").exists())
        self.assertFalse((self.roots.hermes / "plugins" / "misen").exists())
        self.assertEqual(installer.hermes_enabled(self.roots.hermes), ["personal"])
        self.assertIn('[plugins."other@x"]', (self.roots.codex / "config.toml").read_text(encoding="utf-8"))
        report, code = installer.run_doctor(self.ctx, list(installer.HARNESSES))
        self.assertEqual(code, 1)
        self.assertFalse(any(r["installed"] for r in report["harnesses"].values()))
        payload, code = self.uninstall()
        self.assertEqual((code, {r["status"] for r in payload["harnesses"].values()}), (0, {"unchanged"}))

    def test_copy_honours_the_ignore_list_and_writes_a_marker(self) -> None:
        payload, code = self.install(["antigravity"])
        self.assertEqual(code, 0, payload)
        target = self.roots.antigravity_plugins / "misen"
        self.assertEqual(tree(target), SYNTHETIC_PAYLOAD | {installer.MARKER_FILE})
        marker = read_json(target / installer.MARKER_FILE)
        self.assertEqual((marker["schema"], marker["name"], marker["version"]),
                         (installer.MARKER_SCHEMA, "misen", misen.__version__))
        self.assertEqual(marker["files"], len(SYNTHETIC_PAYLOAD))
        self.assertEqual(list(self.roots.antigravity_plugins.glob(".misen-staging-*")), [])

    def test_real_source_payload_is_complete_and_clean(self) -> None:
        names = {rel for rel, _ in installer.payload_files(ROOT)}
        for required in ("plugin.json", ".claude-plugin/plugin.json", ".codex-plugin/plugin.json", "pyproject.toml",
                         "LICENSE", "misen/__init__.py", "misen/roles/showrunner.md", "agents/prose-critic.md",
                         "skills/misen-canon/SKILL.md", ".agents/plugins/marketplace.json",
                         "misen/profiles/schemas/verdict.schema.json"):
            self.assertIn(required, names)
        for name in names:
            parts = set(name.split("/"))
            self.assertFalse(parts & {".git", "__pycache__", "tests", ".misen-vault", ".venv"}, name)
            self.assertFalse(name.endswith(".pyc"), name)
        self.assertEqual(installer.validate_source(ROOT), [])

    def test_copied_readme_links_resolve_inside_the_payload(self) -> None:
        names = {rel for rel, _ in installer.payload_files(ROOT)}
        for doc in ("PRIVACY.md", "TERMS.md", "THIRD_PARTY_NOTICES.md", "AGENT_INSTALL.md"):
            self.assertIn(doc, names)
        for readme in ("README.md", "README.ko.md"):
            text = (ROOT / readme).read_text(encoding="utf-8")
            for target in re.findall(r"\]\(([^)#\s]+)", text):
                if "://" in target:
                    continue
                target = target.rstrip("/")
                self.assertTrue(target in names or any(n.startswith(target + "/") for n in names),
                                f"{readme} links {target}, which a managed copy would not carry")

    def test_unmanaged_folders_are_never_overwritten_or_removed(self) -> None:
        for harness, folder in (("antigravity", self.roots.antigravity_plugins / "misen"),
                                ("hermes", self.roots.hermes / "plugins" / "misen")):
            folder.mkdir(parents=True)
            (folder / "mine.txt").write_text("keep", encoding="utf-8")
            payload, code = self.install([harness])
            self.assertEqual((code, payload["harnesses"][harness]["status"]), (2, "refused"), harness)
            payload, code = self.uninstall([harness])
            self.assertEqual((code, payload["harnesses"][harness]["status"]), (2, "refused"), harness)
            self.assertEqual(tree(folder), {"mine.txt"}, harness)
        self.assertEqual(self.fake.calls, [])

    def test_a_refusal_stops_every_harness(self) -> None:
        folder = self.roots.antigravity_plugins / "misen"
        folder.mkdir()
        (folder / "mine.txt").write_text("keep", encoding="utf-8")
        payload, code = self.install(["claude", "antigravity", "hermes"])
        self.assertEqual(code, 2)
        self.assertEqual({n: r["status"] for n, r in payload["harnesses"].items()},
                         {"claude": "not-run", "antigravity": "refused", "hermes": "not-run"})
        self.assertEqual(self.fake.calls, [])
        self.assertFalse((self.roots.hermes / "plugins" / "misen").exists())

    def test_foreign_marketplaces_are_refused(self) -> None:
        base = self.roots.claude / "plugins"
        base.mkdir(parents=True)
        (base / "known_marketplaces.json").write_text(json.dumps(
            {"misen": {"source": {"source": "github", "repo": "someone/else"}}}), encoding="utf-8")
        self.roots.codex.mkdir(parents=True)
        (self.roots.codex / "config.toml").write_text(
            "[marketplaces.misen]\nsource_type = \"local\"\nsource = '" + str(self.tmp / "elsewhere") + "'\n",
            encoding="utf-8")
        for action in ("install", "uninstall"):
            payload, code = (self.install(["claude"]) if action == "install" else self.uninstall(["claude"]))
            self.assertEqual((code, payload["harnesses"]["claude"]["status"]), (2, "refused"), action)
        payload, code = self.install(["codex"])
        self.assertEqual((code, payload["harnesses"]["codex"]["status"]), (2, "refused"))
        self.assertEqual(self.fake.calls, [])

    def test_missing_cli_falls_back_to_a_manual_command(self) -> None:
        self.ctx.which = lambda name: None
        payload, code = self.install(["claude", "codex", "hermes"])
        self.assertEqual(code, 1)
        for name in ("claude", "codex"):
            record = payload["harnesses"][name]
            self.assertEqual(record["status"], "blocked", name)
            self.assertIn(f"{name} plugin marketplace add", record["message"])
        self.assertIn("hermes plugins enable misen", payload["harnesses"]["hermes"]["message"])
        self.assertEqual(self.fake.calls, [])

    def test_cli_failure_is_reported(self) -> None:
        self.fake.fail["claude"] = "boom: network down"
        payload, code = self.install(["claude"])
        self.assertEqual(code, 1)
        record = payload["harnesses"]["claude"]
        self.assertEqual(record["status"], "failed")
        self.assertIn("boom: network down", record["message"])

    def test_hermes_enable_is_verified_by_reading_the_config_back(self) -> None:
        self.fake.hermes_enable_noop = True
        payload, code = self.install(["hermes"])
        self.assertEqual(code, 1)
        self.assertEqual(payload["harnesses"]["hermes"]["status"], "failed")
        self.assertIn("plugins.enabled", payload["harnesses"]["hermes"]["message"])

    def test_same_version_edit_refreshes_the_codex_cache(self) -> None:
        payload, code = self.install(["codex"])
        self.assertEqual(code, 0, payload)
        (self.source / "skills" / "s" / "SKILL.md").write_text("skill, edited", encoding="utf-8")
        payload, code = self.install(["codex"])
        self.assertEqual((code, payload["harnesses"]["codex"]["status"]), (0, "done"), payload)
        cache = self.roots.codex / "plugins" / "cache" / "misen" / "misen" / misen.__version__
        self.assertEqual((cache / "skills" / "s" / "SKILL.md").read_text(encoding="utf-8"), "skill, edited")
        payload, code = self.install(["codex"])
        self.assertEqual(payload["harnesses"]["codex"]["status"], "unchanged")

    def test_absent_hosts_are_skipped_unless_named(self) -> None:
        (self.roots.hermes / "plugins").rmdir()
        payload, code = self.install(explicit=False)
        self.assertEqual(payload["harnesses"]["hermes"]["status"], "skipped")
        self.assertEqual(code, 0)
        payload, code = self.install(["hermes"], explicit=True)
        self.assertEqual((code, payload["harnesses"]["hermes"]["status"]), (1, "failed"))

    def test_doctor_detects_drift_and_install_repairs_it(self) -> None:
        self.install(["antigravity"])
        target = self.roots.antigravity_plugins / "misen"
        (target / "misen" / "mod.py").write_text("x = 2\n", encoding="utf-8")
        report, code = installer.run_doctor(self.ctx, ["antigravity"])
        self.assertEqual(code, 1)
        self.assertTrue(report["harnesses"]["antigravity"]["installed"])
        self.assertFalse(report["harnesses"]["antigravity"]["healthy"])
        self.assertTrue(any("differ" in issue for issue in report["harnesses"]["antigravity"]["details"]["issues"]))
        payload, code = self.install(["antigravity"])
        self.assertEqual((code, payload["harnesses"]["antigravity"]["status"]), (0, "done"))
        self.assertEqual(installer.run_doctor(self.ctx, ["antigravity"])[1], 0)

    def test_doctor_reports_unmanaged_and_missing(self) -> None:
        report, code = installer.run_doctor(self.ctx, list(installer.HARNESSES))
        self.assertEqual(code, 1)
        for record in report["harnesses"].values():
            self.assertEqual((record["installed"], record["healthy"]), (False, False))
        folder = self.roots.hermes / "plugins" / "misen"
        folder.mkdir()
        record = installer.run_doctor(self.ctx, ["hermes"])[0]["harnesses"]["hermes"]
        self.assertEqual((record["installed"], record["healthy"]), (False, False))
        self.assertTrue(any("without" in issue for issue in record["details"]["issues"]))

    def test_doctor_command_prints_the_json_report(self) -> None:
        with mock.patch.dict(os.environ, self.cli_env()):
            code, report = self.run_cli_json("doctor", "--agents", "antigravity,hermes", "--json")
        self.assertEqual(code, 1)
        self.assertEqual(list(report["harnesses"]), ["antigravity", "hermes"])


class VisualReexecTests(MisenTestCase):
    """`__main__` re-executes pixel commands once under python.visual and never loops."""

    def fake_registrar(self, calls: list) -> types.ModuleType:
        module = types.ModuleType("misen_test_visual")

        def register(cli) -> None:
            parser = cli.command("fakevis", "pixel command")
            parser.set_defaults(func=lambda args: calls.append("ran") or 0, visual=True)
            plain = cli.command("fakeplain", "plain command")
            plain.set_defaults(func=lambda args: calls.append("plain") or 0)

        module.register = register
        return module

    def run_main(self, argv: list[str], *, visual_available: bool, exit_code: int = 0):
        from misen import __main__ as entry

        calls: list = []
        with mock.patch.dict(sys.modules, {"misen_test_visual": self.fake_registrar(calls)}), \
                mock.patch.object(entry, "REGISTRARS", ("misen_test_visual",)), \
                mock.patch.object(entry, "has_visual_runtime", return_value=visual_available), \
                mock.patch.object(entry.subprocess, "call", return_value=exit_code) as call:
            code, _, err = self.run_cli(*argv)
        return code, err, calls, call

    def test_runs_in_process_when_pillow_and_numpy_import(self) -> None:
        code, _, calls, call = self.run_main(["fakevis"], visual_available=True)
        self.assertEqual((code, calls), (0, ["ran"]))
        call.assert_not_called()

    def test_plain_commands_never_need_the_visual_runtime(self) -> None:
        code, _, calls, call = self.run_main(["fakeplain"], visual_available=False)
        self.assertEqual((code, calls), (0, ["plain"]))
        call.assert_not_called()

    def test_reexecs_once_under_the_environment_interpreter(self) -> None:
        fake_python = self.tmp / "visual-python"
        fake_python.write_text("", encoding="utf-8")
        os.environ["MISEN_VISUAL_PYTHON"] = str(fake_python)
        code, _, calls, call = self.run_main(["fakevis"], visual_available=False, exit_code=7)
        self.assertEqual((code, calls), (7, []))
        call.assert_called_once()
        argv, env = call.call_args.args[0], call.call_args.kwargs["env"]
        self.assertEqual(argv, [str(fake_python), "-m", "misen", "fakevis"])
        self.assertEqual(env["_MISEN_VISUAL_REEXEC"], "1")
        self.assertTrue((Path(env["MISEN_ROOT"]) / "misen" / "__init__.py").is_file())
        self.assertIn(env["MISEN_ROOT"], env["PYTHONPATH"].split(os.pathsep))

    def test_resolves_python_visual_from_the_rig(self) -> None:
        fake_python = self.tmp / "rig-python"
        fake_python.write_text("", encoding="utf-8")
        rig_home = self.use_rig_fixture()
        rig_json = read_json(rig_home / "rig.json")
        rig_json["python"] = {"visual": str(fake_python)}
        (rig_home / "rig.json").write_text(json.dumps(rig_json), encoding="utf-8")
        code, _, _, call = self.run_main(["fakevis"], visual_available=False)
        self.assertEqual(code, 0)
        self.assertEqual(call.call_args.args[0][0], str(fake_python))

    def test_refuses_to_loop(self) -> None:
        fake_python = self.tmp / "visual-python"
        fake_python.write_text("", encoding="utf-8")
        os.environ["MISEN_VISUAL_PYTHON"] = str(fake_python)
        os.environ["_MISEN_VISUAL_REEXEC"] = "1"
        code, err, calls, call = self.run_main(["fakevis"], visual_available=False)
        self.assertEqual((code, calls), (2, []))
        self.assertIn("still missing after re-exec", err)
        call.assert_not_called()

    def test_reports_a_missing_interpreter(self) -> None:
        code, err, _, call = self.run_main(["fakevis"], visual_available=False)
        self.assertEqual(code, 2)
        self.assertIn("Pillow and numpy", err)
        call.assert_not_called()
        os.environ["MISEN_VISUAL_PYTHON"] = str(self.tmp / "absent-python")
        code, _, _, call = self.run_main(["fakevis"], visual_available=False)
        self.assertEqual(code, 2)
        call.assert_not_called()

    def test_real_subprocess_hands_over_to_the_visual_interpreter_once(self) -> None:
        blocker = self.tmp / "blocker" / "PIL"
        blocker.mkdir(parents=True)
        (blocker / "__init__.py").write_text("raise ImportError('blocked for the test')\n", encoding="utf-8")
        log = self.tmp / "launcher.log"
        if os.name == "nt":
            launcher = self.tmp / "visual.cmd"
            launcher.write_text(f'@echo off\r\necho %_MISEN_VISUAL_REEXEC%^|%*>"{log}"\r\nexit /b 7\r\n',
                                encoding="ascii")
        else:
            launcher = self.tmp / "visual.sh"
            launcher.write_text(f'#!/bin/sh\necho "$_MISEN_VISUAL_REEXEC|$*" > "{log}"\nexit 7\n', encoding="ascii")
            launcher.chmod(0o755)
        script = ("import sys, types\nimport misen.__main__ as entry\nmodule = types.ModuleType('fake_visual')\n"
                  "def register(cli):\n    cli.command('fakevis', 'x').set_defaults(func=lambda a: 0, visual=True)\n"
                  "module.register = register\nsys.modules['fake_visual'] = module\n"
                  "entry.REGISTRARS = ('fake_visual',)\nsys.exit(entry.main(['fakevis']))\n")
        work = self.tmp / "elsewhere"
        work.mkdir()
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(blocker.parent), str(ROOT)]),
                   MISEN_VISUAL_PYTHON=str(launcher))
        env.pop("_MISEN_VISUAL_REEXEC", None)
        done = subprocess.run([sys.executable, "-c", script], cwd=work, env=env, capture_output=True, text=True,
                              timeout=120)
        self.assertEqual(done.returncode, 7, done.stderr)
        self.assertEqual(log.read_text(encoding="utf-8", errors="replace").strip(), "1|-m misen fakevis")
        log.unlink()
        env["_MISEN_VISUAL_REEXEC"] = "1"
        done = subprocess.run([sys.executable, "-c", script], cwd=work, env=env, capture_output=True, text=True,
                              timeout=120)
        self.assertEqual(done.returncode, 2)
        self.assertIn("still missing after re-exec", done.stderr)
        self.assertFalse(log.exists())


class SkillLauncherTests(MisenTestCase):
    """skills/*/scripts/misen.py: an explicit MISEN_ROOT must be a plugin folder or the launcher exits 2."""

    def launch(self, misen_root: str | None) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if k not in ("MISEN_ROOT", "PYTHONPATH")}
        env["PYTHONPATH"] = str(ROOT)
        if misen_root is not None:
            env["MISEN_ROOT"] = misen_root
        return subprocess.run([sys.executable, str(ROOT / "skills" / "misen-prose" / "scripts" / "misen.py"),
                               "--version"], cwd=self.tmp, env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=120)

    def test_valid_or_unset_root_runs(self) -> None:
        for value in (None, "", str(ROOT)):
            with self.subTest(misen_root=value):
                proc = self.launch(value)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn(misen.__version__, proc.stdout)

    def test_invalid_root_fails_fast_without_fallback(self) -> None:
        for value in (str(self.tmp), str(self.tmp / "missing"), str(ROOT / "misen")):
            with self.subTest(misen_root=value):
                proc = self.launch(value)
                self.assertEqual(proc.returncode, 2)
                self.assertIn("is not a misen plugin folder", proc.stderr)
                self.assertEqual(proc.stdout, "")


class WheelTests(MisenTestCase):
    """Build the wheel outside the repository, install it into a fresh venv and run it from another folder."""

    def run_tool(self, argv: list, *, cwd: Path, **extra) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items()
               if k not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "MISEN_ROOT", "_MISEN_VISUAL_REEXEC")}
        env.update(MISEN_HOME=str(self.misen_home), PYTHONIOENCODING="utf-8", PIP_DISABLE_PIP_VERSION_CHECK="1",
                   **extra)
        return subprocess.run([str(a) for a in argv], cwd=cwd, env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=600)

    def test_wheel_installs_and_runs_from_any_folder(self) -> None:
        try:
            import setuptools  # noqa: F401
        except ImportError:
            self.fail("setuptools is required in the test interpreter to build the wheel offline")
        src = self.tmp / "src"
        src.mkdir()
        import shutil

        shutil.copy2(ROOT / "pyproject.toml", src / "pyproject.toml")
        shutil.copytree(ROOT / "misen", src / "misen", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        wheels = self.tmp / "wheels"
        wheels.mkdir()
        built = self.run_tool([sys.executable, "-c",
                               "import sys; from setuptools.build_meta import build_wheel; build_wheel(sys.argv[1])",
                               wheels], cwd=src)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        wheel = next(wheels.glob("misen-*.whl"))
        self.assertEqual(wheel.name.split("-")[1], misen.__version__)

        with zipfile.ZipFile(wheel) as archive:
            names = set(archive.namelist())
            metadata = archive.read(next(n for n in names if n.endswith("METADATA"))).decode("utf-8")
        for required in ("misen/__main__.py", "misen/roles/showrunner.md", "misen/roles/visual-judge.md",
                         "misen/profiles/genres.json", "misen/profiles/schemas/verdict.schema.json",
                         "misen/profiles/templates/anima_base_clean.json", "misen/profiles/targets/crack_platform.json",
                         "misen/workers/blender_5pass_worker.py"):
            self.assertIn(required, names)
        self.assertFalse([n for n in names if "__pycache__" in n or n.startswith("tests/")])
        self.assertIn(f"Version: {misen.__version__}", metadata)
        self.assertIn("Classifier: Private :: Do Not Upload", metadata)
        self.assertIn("Provides-Extra: visual", metadata)
        self.assertNotRegex(metadata, r"Requires-Dist: (?!.*extra == )")
        self.assertRegex(metadata, r'Requires-Dist: Pillow>=10\.0; extra == "visual"')

        venv = self.tmp / "venv"
        created = self.run_tool([sys.executable, "-m", "venv", venv], cwd=self.tmp)
        self.assertEqual(created.returncode, 0, created.stdout + created.stderr)
        python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        installed = self.run_tool([python, "-m", "pip", "install", "--no-index", "--no-deps", wheel], cwd=self.tmp)
        self.assertEqual(installed.returncode, 0, installed.stdout + installed.stderr)

        elsewhere = self.tmp / "elsewhere"
        elsewhere.mkdir()
        where = self.run_tool([python, "-I", "-c", "import misen; print(misen.__file__)"], cwd=elsewhere)
        self.assertEqual(where.returncode, 0, where.stderr)
        self.assertTrue(Path(where.stdout.strip()).resolve().is_relative_to(venv.resolve()), where.stdout)

        shown = self.run_tool([python, "-I", "-m", "misen", "protocol", "show", "showrunner"], cwd=elsewhere)
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertEqual(shown.stdout, protocol.role_text("showrunner"))

        doctor = self.run_tool([python, "-I", "-m", "misen", "rig", "doctor", "--json"], cwd=elsewhere)
        self.assertEqual(doctor.returncode, 0, doctor.stdout + doctor.stderr)
        self.assertTrue(json.loads(doctor.stdout)["ok"])

        thresholds = self.run_tool([python, "-I", "-m", "misen", "prose", "explain-thresholds"], cwd=elsewhere)
        self.assertEqual(thresholds.returncode, 0, thresholds.stderr)
        self.assertIn("craft thresholds", thresholds.stdout)

        script = venv / ("Scripts/misen.exe" if os.name == "nt" else "bin/misen")
        self.assertTrue(script.is_file())
        version = self.run_tool([script, "--version"], cwd=elsewhere)
        self.assertEqual((version.returncode, version.stdout.strip()), (0, f"misen {misen.__version__}"))

        served = subprocess.run([str(python), "-I", "-m", "misen", "mcp", "serve"], cwd=elsewhere,
                                input=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}) + "\n",
                                capture_output=True, text=True, encoding="utf-8", timeout=120,
                                env={**os.environ, "MISEN_HOME": str(self.misen_home)})
        self.assertEqual([t["name"] for t in json.loads(served.stdout)["result"]["tools"]], list(MCP_TOOLS))


if __name__ == "__main__":
    import unittest

    unittest.main()
