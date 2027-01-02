"""Leak gate behaviour on synthetic payloads, release-verifier detectors, and whole-repository hygiene scans.

Every payload that looks like personal data is assembled at run time from fragments, so this file never contains
a complete leak literal and the repository scan stays clean.
"""
from __future__ import annotations

import contextlib
import fnmatch
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.base import MisenTestCase, ROOT

SCRIPTS = ROOT / "scripts"
LEAK_GATE = SCRIPTS / "leak_gate.py"


def load_script(name: str):
    spec = importlib.util.spec_from_file_location(f"_script_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def fragments(*parts: str) -> str:
    return "".join(parts)


WIN_USER_PATH = fragments("C", ":", "\\", "Users", "\\", "jdoe42", "\\", "notes.txt")
WIN_DRIVE_PATH = fragments("D", ":", "/", "projects", "/", "secret-work", "/", "cover.png")
UNIX_HOME_PATH = fragments("/", "home", "/", "jdoe42", "/", ".config")
EMAIL = fragments("jdoe42", "@", "corp-mail.io")
UUID_ID = fragments("3f2a9c1e-", "7b4d-4e8a-", "9c5b-", "1d2e3f4a5b6c")
HEX32_ID = fragments("0123456789", "abcdef") * 2
NEAR_SYNTHETIC_UUID = fragments("00000000-0000-4000-8000-", "0000000000aa")
API_KEY = fragments("sk-", "A1b2C3d4" * 4)
GH_TOKEN = fragments("gh", "p_", "a1B2" * 10)
ASSIGNED_SECRET = fragments("api_", "key = ", "Zx81" * 5)
PRIVATE_IP = fragments("10", ".", "20.30", ".40")
RRN = fragments("900101", "-", "1234567")
PRIVATE_KEY_HEADER = fragments("-----", "BEGIN ", "RSA ", "PRIVATE ", "KEY", "-----")

CATEGORIES = {
    "windows_user_path": WIN_USER_PATH,
    "windows_drive_path": WIN_DRIVE_PATH,
    "unix_home_path": UNIX_HOME_PATH,
    "email_address": EMAIL,
    "uuid_like_id": UUID_ID,
    "hex32_page_id": HEX32_ID,
    "api_key_or_token": API_KEY,
    "credential_assignment": ASSIGNED_SECRET,
    "private_ip": PRIVATE_IP,
    "resident_registration_number": RRN,
}

REDACTION_RE = re.compile(r"^(?:.{2})?\*\*\* \(len=(\d+), sha256:([0-9a-f]{8})\)$", re.S)


def png_chunk(tag: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)


def text_chunk(keyword: str, text: str) -> bytes:
    return png_chunk(b"tEXt", keyword.encode("latin-1") + b"\0" + text.encode("latin-1"))


def ztxt_chunk(keyword: str, text: str) -> bytes:
    return png_chunk(b"zTXt", keyword.encode("latin-1") + b"\0\0" + zlib.compress(text.encode("utf-8")))


def itxt_chunk(keyword: str, text: str, compressed: bool = False) -> bytes:
    body = zlib.compress(text.encode("utf-8")) if compressed else text.encode("utf-8")
    return png_chunk(b"iTXt", keyword.encode("utf-8") + b"\0" + bytes([int(compressed), 0]) + b"\0\0" + body)


def png_bytes(*extra: bytes) -> bytes:
    header = struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)
    pixels = zlib.compress((b"\x00" + b"\x40" * 6) * 2)
    return (b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", header) + png_chunk(b"IDAT", pixels) + b"".join(extra)
            + png_chunk(b"IEND", b""))


class LeakGateCase(MisenTestCase):
    """Runs scripts/leak_gate.py in-process against folders and git repositories built in a temp dir."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.lg = load_script("leak_gate")

    def setUp(self) -> None:
        super().setUp()
        self.work = self.tmp / "work"
        self.work.mkdir()

    def gate(self, *args: str, root: Path | None = None) -> tuple[int, dict, str]:
        target_root = root or self.work
        argv = [*args, "--root", str(target_root)]
        buf = io.BytesIO()
        stdout_proxy = SimpleNamespace(buffer=buf)
        err = io.StringIO()
        has_git = (target_root / ".git").exists()
        cm = contextlib.nullcontext() if has_git else mock.patch.object(self.lg, "is_git_repo", return_value=False)
        with cm, mock.patch.object(self.lg.sys, "stdout", stdout_proxy), contextlib.redirect_stderr(err):
            code = self.lg.main(argv)
        raw = buf.getvalue().decode("utf-8", errors="replace")
        try:
            report = json.loads(raw)
        except ValueError as exc:
            raise AssertionError(f"not JSON (exit {code}): {raw}\n{err.getvalue()}") from exc
        return code, report, raw

    def write(self, name: str, content: str | bytes, root: Path | None = None) -> Path:
        path = (root or self.work) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        return path

    def rules(self, report: dict) -> set[str]:
        return {hit["rule"] for hit in report["hits"]}


class GenericRuleTest(LeakGateCase):
    def test_every_category_is_detected_and_named(self):
        for rule, payload in CATEGORIES.items():
            with self.subTest(rule=rule):
                self.write("notes.txt", f"first line\nvalue: {payload}\n")
                code, report, _ = self.gate("--all")
                self.assertEqual(code, 1, report)
                self.assertIn(rule, self.rules(report))
                hit = next(h for h in report["hits"] if h["rule"] == rule)
                self.assertEqual((hit["file"], hit["line"], hit["scope"]), ("notes.txt", 2, "working"))

    def test_private_key_header_is_detected(self):
        self.write("key.txt", PRIVATE_KEY_HEADER + "\n")
        code, report, _ = self.gate("--all")
        self.assertEqual((code, self.rules(report)), (1, {"api_key_or_token"}))

    def test_a_token_in_another_prefix_family_is_detected(self):
        self.write("a.txt", GH_TOKEN + "\n")
        self.assertEqual(self.gate("--all")[0], 1)

    def test_placeholders_and_synthetic_values_are_clean(self):
        clean = "\n".join([
            fragments("C", ":", "\\", "Users", "\\", "<name>", "\\", "file.txt"),
            fragments("/", "home", "/", "runner", "/", "work"),
            fragments("someone", "@", "example.com"),
            fragments("noreply", "@", "anthropic.com"),
            "00000000-0000-4000-8000-000000000003",
            "00000000000040008000000000000003",
            "http://127.0.0.1:8188/prompt",
            "https://example.com/path/page",
            "see icon" + "@" + "2x.png for the retina asset",
            "max_tokens = 16384 and token_budget = tokens_left",
            "a plain sentence about the weather and a lighthouse keeper",
        ])
        self.write("clean.md", clean + "\n")
        code, report, _ = self.gate("--all")
        self.assertEqual((code, report["hits"]), (0, []))

    def test_the_synthetic_page_id_pattern_is_exact(self):
        self.write("ids.txt", NEAR_SYNTHETIC_UUID + "\n")
        code, report, _ = self.gate("--all")
        self.assertEqual((code, self.rules(report)), (1, {"uuid_like_id"}))
        for suffix in "0123456789abcdefABCDEF":
            self.write("ids.txt", "00000000-0000-4000-8000-00000000000" + suffix + "\n")
            self.assertEqual(self.gate("--all")[0], 0, suffix)

    def test_matches_are_redacted_to_two_characters_and_a_hash(self):
        import hashlib

        self.write("notes.txt", f"owner {EMAIL} wrote this\n")
        code, report, raw = self.gate("--all")
        self.assertEqual(code, 1)
        match = report["hits"][0]["match"]
        parsed = REDACTION_RE.match(match)
        self.assertIsNotNone(parsed, match)
        self.assertEqual(int(parsed.group(1)), len(EMAIL))
        self.assertEqual(parsed.group(2), hashlib.sha256(EMAIL.encode()).hexdigest()[:8])
        self.assertTrue(match.startswith(EMAIL[:2]))
        self.assertNotIn(EMAIL, raw)
        self.assertNotIn(EMAIL[:6], raw)
        self.assertNotIn("corp-mail", raw)

    def test_no_report_field_echoes_a_secret(self):
        payloads = [WIN_USER_PATH, API_KEY, GH_TOKEN, ASSIGNED_SECRET, UUID_ID, RRN, PRIVATE_IP, UNIX_HOME_PATH]
        self.write("all.txt", "\n".join(payloads) + "\n")
        code, report, raw = self.gate("--all")
        self.assertEqual(code, 1)
        for payload in payloads:
            self.assertNotIn(payload, raw)
            self.assertNotIn(payload[:8], raw)
        self.assertGreaterEqual(report["hit_count"], len(payloads))

    def test_short_matches_reveal_nothing_but_the_hash(self):
        gate_module = load_script("leak_gate")
        self.assertRegex(gate_module.redact("abc"), r"^\*\*\* \(len=3, sha256:[0-9a-f]{8}\)$")
        self.assertTrue(gate_module.redact("abcdefgh").startswith("ab*** "))

    def test_report_shape_and_line_numbers(self):
        self.write("a/b.txt", "ok\nok\n" + f"x = {EMAIL}\n")
        self.write("clean.txt", "nothing here\n")
        code, report, _ = self.gate("--all")
        self.assertEqual(set(report) >= {"ok", "exit", "modes", "scanned", "denylist", "hit_count", "hits_by_rule",
                                         "hits", "truncated"}, True)
        self.assertEqual((report["exit"], report["ok"], report["modes"]), (1, False, ["all"]))
        self.assertEqual(report["scanned"]["files"], 2)
        self.assertEqual({k for k in report["hits"][0]}, {"scope", "file", "line", "rule", "match"})
        self.assertEqual((report["hits"][0]["file"], report["hits"][0]["line"]), ("a/b.txt", 3))
        self.assertEqual(report["hits_by_rule"], {"email_address": 1})

    def test_report_can_also_be_written_to_a_file(self):
        out = self.tmp / "report.json"
        self.write("a.txt", "fine\n")
        code, report, _ = self.gate("--all", "--out", str(out))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["ok"], True)

    def test_sensitive_file_names_are_flagged_but_examples_are_not(self):
        self.write(".env", "A=1\n")
        self.write(".env.example", "A=\n")
        self.write("deploy/id_ed25519", "x\n")
        self.write("deploy/id_ed25519.pub", "x\n")
        self.write(".misen-vault/ledger.jsonl", "\n")
        code, report, _ = self.gate("--all")
        flagged = {h["file"] for h in report["hits"] if h["rule"] == "sensitive_filename"}
        self.assertEqual(flagged, {".env", "deploy/id_ed25519", ".misen-vault/ledger.jsonl"})

    def test_binary_files_are_skipped_without_png_mode(self):
        self.write("blob.bin", b"\x00\x01\x02" + EMAIL.encode())
        code, report, _ = self.gate("--all")
        self.assertEqual((code, report["scanned"]["binary_skipped"]), (0, 1))

    def test_input_errors_exit_2(self):
        self.write("a.txt", "x\n")
        self.assertEqual(self.gate()[0], 2)
        self.assertEqual(self.gate("--all", "--denylist", str(self.tmp / "absent.json"))[0], 2)
        bad = self.write("bad.json", "{not json")
        self.assertEqual(self.gate("--all", "--denylist", str(bad))[0], 2)
        wrong = self.write("wrong.json", json.dumps({"schema": "other/1", "literals": []}))
        self.assertEqual(self.gate("--all", "--denylist", str(wrong))[0], 2)
        broken = self.write("regex.json", json.dumps({"schema": "misen_leak_denylist/1", "regexes": ["("]}))
        self.assertEqual(self.gate("--all", "--denylist", str(broken))[0], 2)
        self.assertEqual(self.gate("--staged")[0], 2)
        self.assertEqual(self.gate("--history")[0], 2)
        self.assertEqual(self.gate("--all", root=self.tmp / "missing")[0], 2)

    def test_exit_zero_on_a_clean_tree(self):
        self.write("a.txt", "plain text\n")
        code, report, _ = self.gate("--all")
        self.assertEqual((code, report["ok"], report["hit_count"]), (0, True, 0))


class FakeGit:
    """In-process git repo emulator for fast leak_gate unit tests."""

    def __init__(self, work: Path) -> None:
        self.work = work
        self.index: dict[str, bytes] = {}
        self.commits: list[dict] = []
        self.branch = "main"
        self.branches: dict[str, dict[str, bytes]] = {}
        self._blobs: dict[str, bytes] = {}

    def init(self) -> None:
        (self.work / ".git").mkdir(exist_ok=True)

    def add(self, target: str) -> None:
        if target == "-A":
            current: dict[str, bytes] = {}
            for p in sorted(self.work.rglob("*")):
                if p.is_file() and ".git" not in p.parts:
                    current[p.relative_to(self.work).as_posix()] = p.read_bytes()
            self.index = current
        else:
            p = self.work / target
            self.index[target] = p.read_bytes()

    def commit(self, message: str, env: dict | None = None, amend: bool = False) -> None:
        merged = {**GitScopeTest.ENV, **(env or {})}
        if not amend:
            self.add("-A")
        tree = dict(self.index)
        cid = hashlib.sha1(f"{len(self.commits)}:{message}:{merged}".encode("utf-8")).hexdigest()
        rec = {
            "id": cid,
            "an": merged["GIT_AUTHOR_NAME"],
            "ae": merged["GIT_AUTHOR_EMAIL"],
            "cn": merged["GIT_COMMITTER_NAME"],
            "ce": merged["GIT_COMMITTER_EMAIL"],
            "msg": message,
            "tree": tree,
        }
        if amend and self.commits:
            self.commits[-1] = rec
        else:
            self.commits.append(rec)
        self.branches[self.branch] = dict(self.index)

    def checkout(self, branch: str, create: bool = False) -> None:
        if create:
            self.branches[branch] = dict(self.index)
        self.branch = branch
        target_tree = self.branches.get(branch, {})
        for p in list(self.work.rglob("*")):
            if p.is_file() and ".git" not in p.parts:
                rel = p.relative_to(self.work).as_posix()
                if rel not in target_tree:
                    p.unlink()
        for rel, data in target_tree.items():
            dst = self.work / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)
        self.index = dict(target_tree)

    def ls_files(self, root: Path) -> bytes:
        gi = root / ".gitignore"
        patterns = []
        if gi.is_file():
            patterns = [ln.strip() for ln in gi.read_text(encoding="utf-8").splitlines()
                        if ln.strip() and not ln.strip().startswith("#")]
        files: list[str] = []
        for p in sorted(root.rglob("*")):
            if not p.is_file() or ".git" in p.parts:
                continue
            rel = p.relative_to(root).as_posix()
            if rel not in self.index and any(fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(p.name, pat) for pat in patterns):
                continue
            files.append(rel)
        return ("\0".join(files) + ("\0" if files else "")).encode("utf-8")

    def dispatch(self, root: Path, *args: str, stdin: bytes | None = None) -> bytes:
        cmd = args[0]
        if cmd == "diff":
            return ("\0".join(sorted(self.index)) + ("\0" if self.index else "")).encode("utf-8")
        if cmd == "show":
            name = args[1].lstrip(":")
            return self.index[name]
        if cmd == "ls-files":
            return self.ls_files(root)
        if cmd == "rev-list":
            if "--objects" in args:
                lines: list[str] = []
                for c in self.commits:
                    lines.append(c["id"])
                    for path, data in c["tree"].items():
                        oid = hashlib.sha1(path.encode("utf-8") + b"\0" + data).hexdigest()
                        self._blobs[oid] = data
                        lines.append(f"{oid} {path}")
                return ("\n".join(lines) + ("\n" if lines else "")).encode("utf-8")
            return ("\n".join(c["id"] for c in self.commits) + ("\n" if self.commits else "")).encode("utf-8")
        if cmd == "cat-file":
            oids = [ln for ln in (stdin or b"").decode("utf-8").splitlines() if ln]
            if args[1] == "--batch-check":
                return "".join(f"{oid} blob {len(self._blobs[oid])}\n" for oid in oids).encode("utf-8")
            if args[1] == "--batch":
                return b"".join(
                    f"{oid} blob {len(self._blobs[oid])}\n".encode("ascii") + self._blobs[oid] + b"\n"
                    for oid in oids
                )
        if cmd == "log":
            return b"".join(
                f"{c['id']}\x00{c['an']}\x00{c['ae']}\x00{c['cn']}\x00{c['ce']}\x00{c['msg']}\x01".encode("utf-8")
                for c in self.commits
            )
        raise AssertionError(f"Unexpected git command in FakeGit: {args}")


class GitScopeTest(LeakGateCase):
    ENV = {"GIT_AUTHOR_NAME": "Test User", "GIT_AUTHOR_EMAIL": "test@example.com",
           "GIT_COMMITTER_NAME": "Test User", "GIT_COMMITTER_EMAIL": "test@example.com"}

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._empty_repo_dir = Path(tempfile.mkdtemp(prefix="misen_empty_git_"))
        proc = subprocess.run(
            ["git", "-C", str(cls._empty_repo_dir), "init", "-q", "-b", "main"],
            capture_output=True, text=True, encoding="utf-8",
            env={**os.environ, **cls.ENV},
        )
        if proc.returncode != 0:
            raise AssertionError(f"git init template failed: {proc.stderr}")

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls._empty_repo_dir, ignore_errors=True)
        super().tearDownClass()

    def setUp(self) -> None:
        super().setUp()
        self._fake_git: FakeGit | None = None

    def git(self, *args: str, env: dict | None = None) -> str:
        if self._fake_git is not None:
            if args[0] == "add":
                self._fake_git.add(args[1])
                return ""
            if args[0] == "commit":
                amend = "--amend" in args
                msg = args[args.index("-m") + 1]
                self._fake_git.commit(msg, env=env, amend=amend)
                return ""
            if args[0] == "checkout":
                create = "-b" in args
                branch = args[-1]
                self._fake_git.checkout(branch, create=create)
                return ""
        proc = subprocess.run(["git", "-C", str(self.work), "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false",
                               *args], capture_output=True, text=True, encoding="utf-8",
                              env={**os.environ, **self.ENV, **(env or {})})
        if proc.returncode != 0:
            raise AssertionError(f"git {args} failed: {proc.stderr}")
        return proc.stdout

    def init(self, *, real: bool = False) -> None:
        if real:
            self._fake_git = None
            shutil.copytree(self._empty_repo_dir / ".git", self.work / ".git")
            return
        self._fake_git = FakeGit(self.work)
        self._fake_git.init()
        p1 = mock.patch.object(self.lg, "is_git_repo", side_effect=lambda root: (root / ".git").exists())
        p2 = mock.patch.object(self.lg, "git", side_effect=self._fake_git.dispatch)
        p1.start()
        p2.start()
        self.addCleanup(p2.stop)
        self.addCleanup(p1.stop)

    def commit(self, message: str = "change", env: dict | None = None) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message, env=env)

    def test_staged_scans_the_index_not_the_working_tree(self):
        self.init()
        path = self.write("notes.txt", f"owner {EMAIL}\n")
        self.git("add", "notes.txt")
        path.write_text("cleaned afterwards\n", encoding="utf-8")
        code, report, _ = self.gate("--staged")
        self.assertEqual((code, report["hits"][0]["scope"], report["hits"][0]["file"]), (1, "staged", "notes.txt"))
        self.assertEqual(self.gate("--all")[0], 0)

    def test_staged_ignores_a_dirty_working_tree_that_is_not_staged(self):
        self.init()
        self.write("notes.txt", "clean\n")
        self.git("add", "notes.txt")
        self.write("notes.txt", f"owner {EMAIL}\n")
        self.assertEqual(self.gate("--staged")[0], 0)
        self.assertEqual(self.gate("--all")[0], 1)

    def test_staged_finds_a_png_chunk_leak(self):
        self.init()
        self.write("cover.png", png_bytes(text_chunk("prompt", json.dumps({"1": {"inputs": {"p": WIN_DRIVE_PATH}}}))))
        self.git("add", "cover.png")
        self.assertEqual(self.gate("--staged")[0], 0)
        code, report, _ = self.gate("--staged", "--check-png-chunks")
        self.assertEqual(code, 1)
        self.assertIn("png_workflow_json", self.rules(report))

    def test_working_tree_skips_ignored_files(self):
        self.init()
        self.write(".gitignore", "ignored.txt\n")
        self.write("ignored.txt", f"owner {EMAIL}\n")
        self.write("kept.txt", "fine\n")
        code, report, _ = self.gate("--all")
        self.assertEqual((code, report["scanned"]["files"]), (0, 2))

    def test_a_history_only_leak_is_missed_by_all_and_caught_by_history(self):
        self.init()
        self.write("old_notes.txt", f"contact {EMAIL}\n")
        self.commit("add notes")
        (self.work / "old_notes.txt").unlink()
        self.write("readme.txt", "clean\n")
        self.commit("remove notes")
        self.assertEqual(self.gate("--all")[0], 0)
        code, report, raw = self.gate("--history")
        self.assertEqual(code, 1)
        hit = report["hits"][0]
        self.assertEqual((hit["scope"], hit["file"], hit["rule"]), ("history", "old_notes.txt", "email_address"))
        self.assertRegex(hit["blob"], r"^[0-9a-f]{12}$")
        self.assertNotIn(EMAIL, raw)
        self.assertEqual(report["scanned"]["commits"], 2)

    def test_history_covers_every_branch(self):
        self.init()
        self.write("a.txt", "clean\n")
        self.commit("base")
        self.git("checkout", "-q", "-b", "side")
        self.write("side.txt", f"{API_KEY}\n")
        self.commit("side work")
        self.git("checkout", "-q", "main")
        self.assertEqual(self.gate("--all")[0], 0)
        self.assertEqual(self.gate("--history")[0], 1)

    def test_a_clean_history_passes_and_an_empty_repository_passes(self):
        self.init()
        code, report, _ = self.gate("--history")
        self.assertEqual((code, report["scanned"]["commits"]), (0, 0))
        self.write("a.txt", "plain\n")
        self.commit("first")
        code, report, _ = self.gate("--all", "--history")
        self.assertEqual((code, report["modes"], report["scanned"]["commits"]), (0, ["all", "history"], 1))

    def test_commit_identity_and_messages_are_scanned(self):
        self.init()
        self.write("a.txt", "plain\n")
        self.commit("first", env={"GIT_AUTHOR_EMAIL": EMAIL})
        code, report, raw = self.gate("--history")
        self.assertEqual(code, 1)
        self.assertIn("commit_email", self.rules(report))
        self.assertNotIn(EMAIL, raw)
        self.assertEqual(self.gate("--history", "--no-commit-meta")[0], 0)
        self.write("b.txt", "more\n")
        self.commit(f"note about {WIN_USER_PATH}", env={"GIT_AUTHOR_EMAIL": "test@example.com"})
        code, report, _ = self.gate("--history", "--no-commit-meta")
        self.assertEqual(code, 0)
        self.git("commit", "-q", "--amend", "-m", f"plain message about {UNIX_HOME_PATH}",
                 env={"GIT_AUTHOR_EMAIL": "test@example.com"})
        code, report, _ = self.gate("--history")
        self.assertIn("unix_home_path", self.rules(report))

    def test_safe_commit_identities_pass(self):
        self.init()
        self.write("a.txt", "plain\n")
        self.commit("first", env={"GIT_AUTHOR_EMAIL": fragments("12345+name", "@", "users.noreply.github.com")})
        self.assertEqual(self.gate("--history")[0], 0)

    def test_new_github_web_commits_still_scan_author_email_and_body(self):
        self.init()
        gh_env = {
            "GIT_AUTHOR_NAME": "maintainer",
            "GIT_AUTHOR_EMAIL": EMAIL,
            "GIT_COMMITTER_NAME": "GitHub",
            "GIT_COMMITTER_EMAIL": fragments("noreply", "@", "github.com"),
        }
        self.write("a.txt", "one\n")
        self.commit("Merge pull request #1 from org/feat", env=gh_env)
        self.write("b.txt", "two\n")
        self.commit("fix(agents): emit YAML list (#3)\n\nCo-authored-by: bot <bot@users.noreply.invalid>", env=gh_env)
        self.write("c.txt", "three\n")
        self.commit('Revert "fix(agents): emit YAML list (#3)"', env=gh_env)
        code, report, raw = self.gate("--history")
        self.assertEqual((code, self.rules(report)), (1, {"commit_email"}))
        self.assertEqual(report["scanned"]["historical_author_metadata"], 0)
        self.assertNotIn(EMAIL, raw)
        self.write("d.txt", "four\n")
        self.commit(f"fix: squash with leaked trailer (#4)\n\nCo-authored-by: Jane <{EMAIL}>", env=gh_env)
        code, report, raw = self.gate("--history")
        self.assertEqual((code, self.rules(report)), (1, {"commit_email", "email_address"}))
        self.assertNotIn(EMAIL, raw)

    def test_non_github_committer_still_flags_author_email(self):
        self.init()
        self.write("a.txt", "one\n")
        self.commit("fix: local commit (#9)", env={
            "GIT_AUTHOR_EMAIL": EMAIL,
            "GIT_COMMITTER_NAME": "GitHub",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        })
        code, report, _ = self.gate("--history")
        self.assertEqual((code, self.rules(report)), (1, {"commit_email"}))

    def test_real_git_staged_and_history_e2e(self):
        self.init(real=True)
        self.write("old.txt", f"contact {EMAIL}\n")
        self.commit("add secret")
        (self.work / "old.txt").unlink()
        self.write("staged.txt", f"token {API_KEY}\n")
        self.git("add", "staged.txt")
        (self.work / "staged.txt").write_text("clean working\n", encoding="utf-8")
        code, report, _ = self.gate("--staged", "--history")
        self.assertEqual(code, 1)
        scopes = {h["scope"] for h in report["hits"]}
        self.assertEqual(scopes, {"staged", "history"})

    def test_pre_commit_hook_runs_the_gate_on_staged_content(self):
        hook = ROOT / ".githooks" / "pre-commit"
        self.assertTrue(hook.is_file())
        text = hook.read_text(encoding="utf-8")
        self.assertIn("scripts/leak_gate.py --staged --history", text)
        self.assertTrue(text.startswith("#!/bin/sh"))
        self.assertNotIn("\r", text)


class PngChunkTest(LeakGateCase):
    def gate_no_git(self, *args: str) -> tuple[int, dict, str]:
        with mock.patch.object(self.lg, "is_git_repo", return_value=False):
            return super().gate(*args)
    def test_workflow_and_prompt_json_chunks_are_flagged(self):
        workflow = json.dumps({"1": {"class_type": "KSampler", "inputs": {"seed": 1}}})
        for chunk in (text_chunk("prompt", workflow), ztxt_chunk("workflow", workflow),
                      itxt_chunk("workflow", workflow), itxt_chunk("prompt", workflow, compressed=True)):
            with self.subTest(chunk=chunk[4:8]):
                self.write("render.png", png_bytes(chunk))
                code, report, _ = self.gate("--all", "--check-png-chunks")
                self.assertEqual(code, 1, report)
                self.assertEqual(self.rules(report), {"png_workflow_json"})
                self.assertEqual(report["scanned"]["png"], 1)

    def test_paths_inside_compressed_chunks_are_found(self):
        payload = json.dumps({"loader": {"inputs": {"ckpt": WIN_DRIVE_PATH, "owner": UNIX_HOME_PATH}}})
        for chunk in (ztxt_chunk("Comment", payload), itxt_chunk("Description", payload, compressed=True),
                      text_chunk("Comment", payload)):
            self.write("render.png", png_bytes(chunk))
            code, report, raw = self.gate("--all", "--check-png-chunks")
            self.assertEqual(code, 1)
            self.assertTrue({"windows_drive_path", "unix_home_path"} <= self.rules(report))
            self.assertNotIn(WIN_DRIVE_PATH, raw)
            self.assertTrue(all("chunk" in h for h in report["hits"]))

    def test_generation_parameters_chunk_is_flagged_even_without_paths(self):
        self.write("render.png", png_bytes(text_chunk("parameters", "a lighthouse at dusk, steps 30")))
        code, report, _ = self.gate("--all", "--check-png-chunks")
        self.assertEqual((code, self.rules(report)), (1, {"png_generation_params"}))

    def test_harmless_chunks_and_plain_images_pass(self):
        self.write("a.png", png_bytes())
        self.write("b.png", png_bytes(text_chunk("Software", "misen"), itxt_chunk("Description", "a lighthouse")))
        code, report, _ = self.gate("--all", "--check-png-chunks")
        self.assertEqual((code, report["scanned"]["png"]), (0, 2))

    def test_a_non_json_prompt_chunk_is_judged_by_its_content_only(self):
        self.write("a.png", png_bytes(text_chunk("prompt", "a plain caption")))
        self.assertEqual(self.gate("--all", "--check-png-chunks")[0], 0)
        self.write("a.png", png_bytes(text_chunk("prompt", f"saved to {WIN_DRIVE_PATH}")))
        code, report, _ = self.gate("--all", "--check-png-chunks")
        self.assertEqual((code, self.rules(report)), (1, {"windows_drive_path"}))

    def test_chunks_are_only_read_when_asked(self):
        self.write("render.png", png_bytes(text_chunk("prompt", json.dumps({"1": {"p": WIN_DRIVE_PATH}}))))
        code, report, _ = self.gate("--all")
        self.assertEqual((code, report["scanned"]["png"], report["scanned"]["binary_skipped"]), (0, 0, 1))

    def test_check_png_chunks_alone_scans_the_working_tree(self):
        self.write("render.png", png_bytes(text_chunk("prompt", json.dumps({"1": {"p": 1}}))))
        code, report, _ = self.gate("--check-png-chunks")
        self.assertEqual(code, 1)

    def test_truncated_and_oversized_chunks_fail_closed(self):
        good = png_bytes(text_chunk("Comment", "ok"))
        self.write("cut.png", good[:-30] + b"\x00\x00\x40\x00tEXtabc")
        code, report, _ = self.gate("--all", "--check-png-chunks")
        self.assertEqual((code, self.rules(report)), (1, {"png_unparseable"}))
        bomb = zlib.compress(b"0" * (9 * 1024 * 1024))
        self.write("bomb.png", png_bytes(png_chunk(b"zTXt", b"Comment\0\0" + bomb)))
        (self.work / "cut.png").unlink()
        code, report, _ = self.gate("--all", "--check-png-chunks")
        self.assertEqual((code, self.rules(report)), (1, {"png_unparseable"}))

    def test_a_png_leak_that_exists_only_in_history_is_found(self):
        fg = FakeGit(self.work)
        fg.init()
        self.write("render.png", png_bytes(ztxt_chunk("workflow", json.dumps({"1": {"p": WIN_DRIVE_PATH}}))))
        fg.commit("add image")
        self.write("render.png", png_bytes())
        fg.commit("scrub image")
        with mock.patch.object(self.lg, "is_git_repo", return_value=True), \
                mock.patch.object(self.lg, "git", side_effect=fg.dispatch):
            self.assertEqual(self.gate("--all", "--check-png-chunks")[0], 0)
            self.assertEqual(self.gate("--history")[0], 0)
            code, report, _ = self.gate("--history", "--check-png-chunks")
        self.assertEqual(code, 1)
        self.assertEqual(report["hits"][0]["scope"], "history")
        self.assertIn("png_workflow_json", self.rules(report))

    def test_chunk_parser_unit(self):
        gate_module = load_script("leak_gate")
        data = png_bytes(text_chunk("A", "one"), ztxt_chunk("B", "two"), itxt_chunk("C", "three"),
                         itxt_chunk("D", "four", compressed=True))
        chunks, error = gate_module.png_text_chunks(data)
        self.assertIsNone(error)
        self.assertEqual(chunks, [("A", "one"), ("B", "two"), ("C", "three"), ("D", "four")])
        self.assertIsNotNone(gate_module.png_text_chunks(b"not a png")[1])


class Ring1DenylistTest(LeakGateCase):
    TERM = "Fixture Private Title"

    def test_without_a_rig_the_term_is_just_text(self):
        self.write("a.md", f"the {self.TERM} is mentioned\n")
        code, report, _ = self.gate("--all")
        self.assertEqual(code, 0)
        self.assertEqual(report["denylist"]["sources"], [])

    def test_the_ring1_denylist_is_loaded_automatically_through_the_rig(self):
        self.use_rig_fixture()
        self.write("a.md", f"line one\nthe {self.TERM.upper()} is mentioned\n")
        code, report, raw = self.gate("--all")
        self.assertEqual(code, 1)
        self.assertEqual(report["denylist"]["sources"], ["ring1:policies/leak_denylist.json"])
        self.assertEqual(report["denylist"]["literals"], 2)
        hit = report["hits"][0]
        self.assertEqual((hit["rule"], hit["file"], hit["line"]), ("denylist_literal", "a.md", 2))
        self.assertRegex(hit["match"], r"\*\*\* \(len=\d+, sha256:[0-9a-f]{8}\)$")
        self.assertNotIn(self.TERM.lower(), raw.lower())
        self.assertNotIn("fixture-private-codename", raw)

    def test_separators_and_case_do_not_hide_a_term(self):
        self.use_rig_fixture()
        for text in ("fixture-private-title", "FIXTURE_PRIVATE_TITLE", "Fixture.Private.Title", "fixtureprivatetitle"):
            self.write("a.md", f"x {text} y\n")
            self.assertEqual(self.gate("--all")[0], 1, text)
        self.write("a.md", "fixture private notes\n")
        self.assertEqual(self.gate("--all")[0], 0)

    def test_file_names_are_checked_against_the_denylist(self):
        self.use_rig_fixture()
        self.write("fixture-private-codename.txt", "harmless\n")
        code, report, raw = self.gate("--all")
        self.assertEqual((code, self.rules(report)), (1, {"denylist_path"}))
        self.assertNotIn("fixture-private-codename", raw.replace(report["hits"][0]["file"], ""))

    def test_no_ring1_flag_disables_the_automatic_load(self):
        self.use_rig_fixture()
        self.write("a.md", f"the {self.TERM} is mentioned\n")
        code, report, _ = self.gate("--all", "--no-ring1")
        self.assertEqual((code, report["denylist"]["sources"]), (0, []))

    def test_explicit_denylist_files_add_literals_and_regexes(self):
        self.write("a.md", "alpha-secret-name\nTICKET-4821\n")
        lists = self.write("mine.json", json.dumps({"schema": "misen_leak_denylist/1", "literals": ["alpha secret name"],
                                                    "regexes": [r"ticket-\d{4}"]}))
        code, report, raw = self.gate("--all", "--denylist", str(lists))
        self.assertEqual(code, 1)
        self.assertEqual(self.rules(report), {"denylist_literal", "denylist_regex"})
        self.assertEqual(report["denylist"], {"sources": ["mine.json"], "literals": 1, "regexes": 1})
        self.assertNotIn("TICKET-4821", raw)

    def test_a_public_identity_is_exempt_but_the_bare_term_is_not(self):
        lists = self.write("mine.json", json.dumps({"schema": "misen_leak_denylist/1", "literals": ["quietowl"],
                                                    "public_identities": ["quietowl-pub"]}), root=self.tmp)
        self.write("a.md", "https://example.com/QuietOwl-Pub/misen\nquietowl-pub <quietowl-pub@users.noreply.github.com>\n")
        self.assertEqual(self.gate("--all", "--denylist", str(lists))[0], 0)
        for text in ("quietowl@mail.example", "quiet-owl", "QuietOwl_Pub2 quietowl"):
            self.write("a.md", f"x {text} y\n")
            self.assertEqual(self.gate("--all", "--denylist", str(lists))[0], 1, text)
        bad = self.write("bad.json", json.dumps({"schema": "misen_leak_denylist/1", "public_identities": "x"}), root=self.tmp)
        self.assertEqual(self.gate("--all", "--denylist", str(bad))[0], 2)

    def test_denylist_terms_apply_to_png_chunks_and_history(self):
        self.use_rig_fixture()
        self.write("render.png", png_bytes(text_chunk("Comment", f"made for {self.TERM}")))
        code, report, _ = self.gate("--all", "--check-png-chunks")
        self.assertEqual((code, self.rules(report)), (1, {"denylist_literal"}))
        (self.work / "render.png").unlink()
        fg = FakeGit(self.work)
        fg.init()
        self.write("draft.md", f"working title {self.TERM}\n")
        fg.commit("draft")
        (self.work / "draft.md").write_text("renamed\n", encoding="utf-8")
        fg.commit("rename")
        with mock.patch.object(self.lg, "is_git_repo", return_value=True), \
                mock.patch.object(self.lg, "git", side_effect=fg.dispatch):
            self.assertEqual(self.gate("--all")[0], 0)
            self.assertEqual(self.gate("--history")[0], 1)

    def test_a_malformed_ring1_denylist_is_an_input_error(self):
        home = self.use_rig_fixture()
        (home / "policies" / "leak_denylist.json").write_text(json.dumps({"schema": "wrong/1"}), encoding="utf-8")
        self.write("a.md", "text\n")
        self.assertEqual(self.gate("--all")[0], 2)


class VerifyReleaseDetectorTest(MisenTestCase):
    """Detectors of scripts/verify_release.py on small synthetic trees."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.vr = load_script("verify_release")

    def setUp(self) -> None:
        super().setUp()
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        patcher = mock.patch.object(self.vr, "ROOT", self.repo)
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, name: str, content: str) -> Path:
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8"))
        return path

    def run_check(self, check) -> list[dict]:
        report = self.vr.Report()
        check(report)
        return report.errors

    def messages(self, errors: list[dict]) -> str:
        return " | ".join(f"{e['path']}:{e['line']} {e['message']}" for e in errors)

    def version_tree(self, **versions: str) -> None:
        pin = versions.get
        self.write("misen/__init__.py", '__version__ = "1.2.3"\n')
        self.write("plugin.json", json.dumps({"name": "x", "version": pin("root", "1.2.3")}))
        self.write(".codex-plugin/plugin.json", json.dumps({"name": "x", "version": pin("codex", "1.2.3")}))
        self.write(".claude-plugin/plugin.json", json.dumps({"name": "x", "version": pin("claude", "1.2.3")}))
        self.write(".claude-plugin/marketplace.json", json.dumps({"plugins": [{"name": "x", "source": "./",
                                                                              "version": pin("market", "1.2.3")}]}))
        self.write(".agents/plugins/marketplace.json", json.dumps({"plugins": [
            {"name": "x", "source": {"source": "local", "path": "./"}, "version": pin("agents", "1.2.3")}]}))
        self.write("pyproject.toml", f'[project]\nname = "x"\nversion = "{pin("pyproject", "1.2.3")}"\n')
        self.write("README.md", f'misen v{pin("readme", "1.2.3")}\n')
        self.write("README.ko.md", f'버전 {pin("readme_ko", "1.2.3")}\n')
        self.write("AGENT_INSTALL.md", f'version {pin("agent_install", "1.2.3")}\n')

    def test_version_parity_passes_and_names_each_mismatch(self):
        self.version_tree()
        self.assertEqual(self.run_check(self.vr.check_versions), [])
        for key in ("root", "codex", "claude", "market", "agents", "pyproject", "readme", "readme_ko", "agent_install"):
            self.version_tree(**{key: "9.9.9"})
            errors = self.run_check(self.vr.check_versions)
            self.assertEqual(len(errors), 1, (key, self.messages(errors)))
            self.assertIn("9.9.9", errors[0]["message"])

    def test_version_parity_reports_missing_files(self):
        self.write("misen/__init__.py", '__version__ = "1.0.0"\n')
        errors = self.run_check(self.vr.check_versions)
        self.assertGreaterEqual(len(errors), 9)

    def test_launcher_and_license_parity(self):
        for skill in self.vr.SKILL_NAMES:
            self.write(f"skills/{skill}/scripts/misen.py", "print('x')\n")
            self.write(f"skills/{skill}/LICENSE", "MIT\n")
        self.write("LICENSE", "MIT\n")
        self.assertEqual(self.run_check(self.vr.check_launchers), [])
        self.assertEqual(self.run_check(self.vr.check_licenses), [])
        self.write("skills/misen-prose/scripts/misen.py", "print('y')\n")
        self.write("skills/misen-scene/LICENSE", "MIT \n")
        self.assertEqual(len(self.run_check(self.vr.check_launchers)), 1)
        self.assertEqual(len(self.run_check(self.vr.check_licenses)), 1)
        (self.repo / "skills" / "misen-canon" / "scripts" / "misen.py").unlink()
        self.assertIn("missing", self.messages(self.run_check(self.vr.check_launchers)))

    def test_skill_size_limits(self):
        def skill(lines: int, filler: str = "word", desc: str = "Trigger summary") -> str:
            head = ["---", "name: x", f'description: "{desc}"', "---"]
            body = [f"{filler} {i}" for i in range(max(0, lines - len(head)))]
            return "\n".join(head + body) + "\n"

        for name in self.vr.SKILL_NAMES:
            self.write(f"skills/{name}/SKILL.md", skill(60))
            self.write(f"skills/{name}/references/r.md", "# Ref\n\n| A | B |\n|---|---|\n| k1 | v1 |\n| k2 | v2 |\n")
        self.assertEqual(self.run_check(self.vr.check_skill_sizes), [])
        self.write("skills/misen-canon/SKILL.md", skill(29))
        self.write("skills/misen-prose/SKILL.md", skill(181))
        self.write("skills/misen-scene/SKILL.md", skill(175, "x" * 75))
        errors = self.run_check(self.vr.check_skill_sizes)
        self.assertEqual(len(errors), 3, self.messages(errors))
        self.write("skills/misen-canon/SKILL.md", skill(30, desc="x" * 451))
        self.write("skills/misen-prose/SKILL.md", skill(180, desc="step 1 -> step 2"))
        self.write("skills/misen-scene/SKILL.md", skill(180))
        self.write("skills/misen-scene/references/r.md", "# Ref\n\nThis is plain prose.\nAnother prose line.\nThird prose line.\n")
        errors2 = self.run_check(self.vr.check_skill_sizes)
        self.assertGreaterEqual(len(errors2), 3, self.messages(errors2))
        for name in self.vr.SKILL_NAMES:
            self.write(f"skills/{name}/SKILL.md", skill(60))
            self.write(f"skills/{name}/references/r.md", "# Ref\n\n- short rule one\n- short rule two\n")
        self.assertEqual(self.run_check(self.vr.check_skill_sizes), [])

    def test_marketplace_source_must_be_the_repository_root(self):
        self.version_tree()
        self.assertEqual(self.run_check(self.vr.check_marketplaces), [])
        self.write(".claude-plugin/marketplace.json", json.dumps({"plugins": [{"name": "x", "source": "./skills"}]}))
        self.assertIn("source must be", self.messages(self.run_check(self.vr.check_marketplaces)))
        self.version_tree()
        self.write(".agents/plugins/marketplace.json", json.dumps({"plugins": [
            {"name": "x", "source": {"source": "local", "path": "./skills"}}]}))
        self.assertEqual(len(self.run_check(self.vr.check_marketplaces)), 1)

    def test_manifests_may_not_declare_hooks(self):
        self.version_tree()
        self.write("plugin.json", json.dumps({"name": "x", "version": "1.2.3", "hooks": {}}))
        self.assertIn("hooks", self.messages(self.run_check(self.vr.check_marketplaces)))

    def test_broken_relative_links_are_reported(self):
        self.write("docs/guide.md", "See [the spec](spec.md), [anchor](#top), [web](https://example.com/a), "
                                    "[image](img/a.png) and [missing](gone.md#part).\n")
        self.write("docs/spec.md", "# spec\n")
        self.write("docs/img/a.png", "x")
        errors = self.run_check(self.vr.check_links)
        self.assertEqual(len(errors), 1, self.messages(errors))
        self.assertIn("gone.md", errors[0]["message"])
        self.write("docs/fenced.md", "```\n[example](nowhere.md)\n```\nand `[inline](nowhere2.md)` text\n")
        self.assertEqual(len(self.run_check(self.vr.check_links)), 1)

    def test_commented_out_code_is_detected(self):
        flagged = [
            "# result = compute(1, 2)\n",
            "# import os\n",
            "# def helper():\n#     return 1\n",
            "# print(value)\n",
            "# return None\n",
            "x = 1  # y = 2\n",
            "def f():\n    # if ready:\n    #     run()\n    pass\n",
        ]
        fine = [
            "# This explains why the retry loop waits.\n",
            "# prose (M5)\n",
            "# TODO\n",
            "# type: ignore\n",
            "import os  # noqa: F401\n",
            "# Note: values are sorted before hashing\n",
            "x = 1  # seconds\n",
            "'''# not = a comment'''\n",
            "# 1. first step\n# 2. second step\n",
        ]
        for source in flagged:
            self.assertTrue(self.vr.commented_out_code(source), source)
        for source in fine:
            self.assertEqual(self.vr.commented_out_code(source), [], source)

    def history_lines(self) -> list[str]:
        return [
            "# " + fragments("leg", "acy") + " shim for the parser",
            "# " + fragments("depre", "cated") + " since the rename",
            "# kept for " + fragments("compat", "ibility"),
            "# " + fragments("ol", "d") + " version of the format",
            "# " + fragments("prev", "ious") + " behaviour was different",
            "# " + fragments("wa", "ve") + " 6 introduced this",
            "# " + fragments("owner ", "approved") + " 2026-12-01",
            "# " + fragments("v", "5") + " naming",
            "# see issue " + fragments("#", "13"),
            "# " + fragments("구", "버전") + " 호환",
            "# " + fragments("renamed ", "from") + " the first draft",
            "# --------",
        ]

    def test_history_narrative_is_detected_in_python_comments_only(self):
        for index, line in enumerate(self.history_lines()):
            self.write(f"src/mod{index}.py", line + "\n")
        self.write("docs/note.md", "# Notes\n\nThis " + fragments("leg", "acy") + " path is documented.\n")
        self.write("data/profile.json", json.dumps({"note": "kept for " + fragments("compat", "ibility")}))
        self.write("src/ident.py", "value = '" + fragments("work_spec_", "v", "5") + "'\nissue = '" + fragments("#", "13") + "'\n")
        self.write("tests/test_x.py", "# " + fragments("wa", "ve") + " 7 fix\n")
        errors = self.run_check(self.vr.check_clean_code)
        flagged = {e["path"] for e in errors}
        for index in range(len(self.history_lines())):
            self.assertIn(f"src/mod{index}.py", flagged, self.history_lines()[index])
        self.assertIn("tests/test_x.py", flagged)
        self.assertFalse({"docs/note.md", "data/profile.json", "src/ident.py"} & flagged, flagged)

    def test_ordinary_words_and_identifiers_are_not_history(self):
        self.write("src/ok.py", "\n".join([
            "# The threshold holds the previous_value between ticks.",
            "uuid4 = ipv4 = 'x'",
            "cold = hold = 'folder'",
            "age_text = 'twelve years old'",
            "# Waveform length is checked.",
        ]) + "\n")
        self.assertEqual(self.run_check(self.vr.check_clean_code), [])

    def test_approval_phrase_is_only_history_when_it_carries_a_date(self):
        phrase = fragments("owner-", "approved")
        self.write("docs/a.md", f"Use the {phrase} 2026-12-01 cuts when they exist.\n")
        self.assertEqual(self.run_check(self.vr.check_clean_code), [])
        self.write("src/b.py", f"# {phrase} 2026-12-01\n")
        self.assertEqual([e["path"] for e in self.run_check(self.vr.check_clean_code)], ["src/b.py"])

    def test_action_versions_are_not_history(self):
        self.write(".github/workflows/ci.yml", "steps:\n  - uses: actions/checkout@v4\n")
        self.assertEqual(self.run_check(self.vr.check_clean_code), [])

    def test_deleted_references_are_detected_while_live2d_is_allowed(self):
        self.write("src/ok_live2d.py", "name = '" + fragments("Live", "2D") + "'\n")
        self.assertEqual(self.run_check(self.vr.check_clean_code), [])
        self.write("src/a.py", "ref = '" + fragments("gate-", "loop.md") + "'\n")
        self.assertIn("reference to deleted artifact", self.messages(self.run_check(self.vr.check_clean_code)))

    def test_repo_hygiene_and_hooks_contract_validation(self):
        errors = self.run_check(self.vr.check_repo_hygiene)
        self.assertGreaterEqual(len(errors), 4)
        self.write(".gitignore", "__pycache__/\n*.pyc\n.misen-vault/\n.misen/\n")
        self.write(".githooks/pre-commit", "#!/bin/sh\n")
        self.assertEqual(self.run_check(self.vr.check_repo_hygiene), [])
        self.write("hooks.json", json.dumps({
            "misen-guard": {
                "enabled": True,
                "PreToolUse": [{"matcher": "Write", "hooks": [{"type": "command", "command": "python -B -S ./hooks/hook_guard.py"}]}],
                "Stop": [{"type": "command", "command": "python -B -S ./hooks/hook_guard.py"}],
            }
        }))
        self.write("hooks/hooks.json", json.dumps({
            "hooks": {
                "PreToolUse": [{"matcher": "Write", "hooks": [{"type": "command", "command": "python -B -S \"${CLAUDE_PLUGIN_ROOT}/hooks/hook_guard.py\""}]}],
                "Stop": [{"hooks": [{"type": "command", "command": "python -B -S \"${CLAUDE_PLUGIN_ROOT}/hooks/hook_guard.py\""}]}],
            }
        }))
        self.write("hooks/hook_guard.py", "print('{}')\n")
        self.assertEqual(self.run_check(self.vr.check_hooks), [])
        self.write("extra/hooks.json", "{}")
        self.assertIn("only allowed at hooks.json or hooks/hooks.json", self.messages(self.run_check(self.vr.check_hooks)))
        (self.repo / "extra" / "hooks.json").unlink()
        env = {**os.environ, **GitScopeTest.ENV}
        subprocess.run(["git", "-C", str(self.repo), "init", "-q"], check=True, capture_output=True, env=env)
        self.write("pkg/__pycache__/mod.cpython-314.pyc", "x")
        subprocess.run(["git", "-C", str(self.repo), "add", "-f", "-A"], check=True, capture_output=True, env=env)
        errors = self.run_check(self.vr.check_repo_hygiene)
        self.assertIn("bytecode is tracked", self.messages(errors))

    def test_agent_parity_fallback_compares_roles_and_agent_files(self):
        self.write("misen/roles/prose-critic.md", "---\nrole: prose-critic\n---\n\n# Critic\n\nRead only.\n")
        self.write("misen/roles/showrunner.md", "---\nrole: showrunner\n---\n\n# Run\n")
        self.write("agents/prose-critic.md", "---\nname: prose-critic\n---\n\n# Critic\n\nRead only.\n")
        completed = subprocess.CompletedProcess([], 2, "", "error: argument <command>: invalid choice: 'agents'")
        with mock.patch.object(self.vr.subprocess, "run", return_value=completed):
            self.assertEqual(self.run_check(self.vr.check_agents), [])
            self.write("agents/prose-critic.md", "---\nname: prose-critic\n---\n\n# Different\n")
            self.assertIn("body does not contain", self.messages(self.run_check(self.vr.check_agents)))
            self.write("agents/stray.md", "---\nname: stray\n---\n")
            self.assertIn("no role document", self.messages(self.run_check(self.vr.check_agents)))

    def test_exit_code_and_json_report_of_main(self):
        stream = mock.MagicMock()
        with mock.patch.object(self.vr.sys, "stdout", stream):
            code = self.vr.main([])
        self.assertEqual(code, 1)
        payload = json.loads(stream.buffer.write.call_args[0][0].decode("utf-8"))
        self.assertFalse(payload["ok"])
        self.assertGreater(payload["error_count"], 0)
        self.assertIn("version_parity", payload["checks"])


class CheckSkipsTest(MisenTestCase):
    SCRIPT = SCRIPTS / "check_skips.py"
    OUTPUT = (
        "test_a (tests.test_x.Case.test_a) ... ok\n"
        "test_b (tests.test_x.Case.test_b) ... skipped 'visual extras (Pillow, numpy) not installed'\n"
        "test_c (tests.test_x.Case.test_c) ... skipped 'flaky on this machine'\n"
        "\n----------------------------------------------------------------------\n"
        "Ran 3 tests in 0.001s\n\nOK (skipped=2)\n"
    )

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.cs = load_script("check_skips")

    def run_script(self, text: str, *args: str) -> tuple[int, dict]:
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(self.cs.sys, "stdin", io.StringIO(text)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.cs.main(list(args))
        return code, json.loads(out.getvalue())

    def test_default_limit_is_zero_skips(self):
        code, report = self.run_script(self.OUTPUT)
        self.assertEqual((code, report["skipped"], report["ran"]), (1, 2, 3))

    def test_limit_and_allowed_reasons(self):
        self.assertEqual(self.run_script(self.OUTPUT, "--max-skips", "2")[0], 0)
        self.assertEqual(self.run_script(self.OUTPUT, "--max-skips", "1")[0], 1)
        code, report = self.run_script(self.OUTPUT, "--max-skips", "1", "--allow-reason", "visual extras")
        self.assertEqual((code, report["skipped_allowed"], report["skipped_counted"]), (0, 1, 1))
        code, report = self.run_script(self.OUTPUT, "--allow-reason", "visual extras")
        self.assertEqual((code, report["skipped_counted"]), (1, 1))

    def test_a_clean_run_passes_and_failures_fail(self):
        clean = "test_a (m.C.test_a) ... ok\n\n----\nRan 1 test in 0.0s\n\nOK\n"
        self.assertEqual(self.run_script(clean)[0], 0)
        failed = "Ran 2 tests in 0.0s\n\nFAILED (failures=1)\n"
        code, report = self.run_script(failed)
        self.assertEqual((code, report["failures"]), (1, 1))

    def test_input_without_a_summary_fails(self):
        code, report = self.run_script("nothing useful\n")
        self.assertEqual(code, 1)
        self.assertIn("no unittest summary", " ".join(report["errors"]))

    def test_negative_limit_is_an_input_error(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(self.cs.sys, "stdin", io.StringIO("")), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.cs.main(["--max-skips", "-1"])
        self.assertEqual(code, 2)

    def test_run_mode_discovers_and_counts_real_skips(self):
        folder = self.tmp / "suite"
        folder.mkdir()
        (folder / "test_sample.py").write_text(
            "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        pass\n\n"
            "    @unittest.skip('visual extras missing')\n    def test_skip(self):\n        pass\n", encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.cs.main(["--run", "--start", str(folder)])
        report = json.loads(out.getvalue())
        self.assertEqual((code, report["ran"], report["skipped"]), (1, 2, 1))
        out2, err2 = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out2), contextlib.redirect_stderr(err2):
            code2 = self.cs.main(["--run", "--start", str(folder), "--allow-reason", "visual extras"])
        self.assertEqual(code2, 0)

    def test_the_ci_workflow_uses_the_same_skip_policy(self):
        workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("ubuntu-latest", workflow)
        self.assertIn("windows-latest", workflow)
        self.assertIn('--allow-reason "visual extras"', workflow)
        self.assertEqual(workflow.count("--max-skips 0"), 2)
        self.assertIn(".[visual]", workflow)
        self.assertEqual(workflow.count("leak_gate.py --all --check-png-chunks"), 2)
        self.assertEqual(workflow.count("leak_gate.py --history --check-png-chunks"), 2)
        self.assertEqual(workflow.count("ref: ${{ github.event.pull_request.head.sha || github.sha }}"), 2)
        self.assertEqual(workflow.count("working-directory: history-check"), 2)
        self.assertIn("verify_release.py", workflow)
        self.assertNotIn("claude plugin validate", workflow)


class RepositoryScanTest(MisenTestCase):
    """Whole-repository checks. They read the files of this repository and nothing else."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.vr = load_script("verify_release")
        cls.lg = load_script("leak_gate")
        buf = io.BytesIO()
        stdout_proxy = SimpleNamespace(buffer=buf)
        with mock.patch.object(cls.vr.sys, "stdout", stdout_proxy):
            cls._vr_code = cls.vr.main([])
        cls._vr_report = json.loads(buf.getvalue().decode("utf-8"))

    def lines(self, errors: list[dict]) -> str:
        return "\n".join(f"{e['path']}:{e['line']} {e['message']}" for e in errors[:40])

    def test_no_commented_out_code(self):
        errors = [
            f"{e['path']}:{e['line']}"
            for e in self._vr_report["errors"]
            if e["check"] == "clean_code" and e["message"] == "commented-out code"
        ]
        self.assertEqual(errors, [])

    def test_no_history_narrative_or_forbidden_references(self):
        errors = [
            e for e in self._vr_report["errors"]
            if e["check"] == "clean_code" and e["message"] != "commented-out code"
        ]
        self.assertEqual(errors, [], self.lines(errors))

    def test_gitignore_keeps_bytecode_and_vaults_out_and_nothing_tracked(self):
        ignore = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        for needed in ("__pycache__/", "*.pyc", ".misen-vault/", ".misen/", "dist/", "build/", "*.egg-info/", "release/"):
            self.assertIn(needed, ignore)
        tracked = self.vr.git_lines("ls-files", "-z")
        if tracked is not None:
            self.assertEqual([n for n in tracked if "__pycache__" in n or n.endswith(".pyc")], [])

    def test_three_host_hooks_reference_compression_and_comment_hygiene_gates(self):
        import tokenize

        found = {p.relative_to(ROOT).as_posix() for p in ROOT.rglob("hooks.json") if ".git" not in p.parts}
        self.assertEqual(found, {"hooks.json", "hooks/hooks.json"})
        shim_lines = len((ROOT / "hooks" / "hook_guard.py").read_text(encoding="utf-8").splitlines())
        self.assertLess(shim_lines, 80)
        for manifest in ("plugin.json", ".codex-plugin/plugin.json", ".claude-plugin/plugin.json"):
            self.assertNotIn("hooks", json.loads((ROOT / manifest).read_text(encoding="utf-8")))

        refs = sorted((ROOT / "skills").rglob("references/*.md"))
        total_ref_bytes = sum(p.stat().st_size for p in refs)
        self.assertLessEqual(total_ref_bytes, 55_000)
        tot_m = tot_c = 0
        for ref_path in refs:
            m_cnt, c_cnt, ratio = self.vr.machine_density(ref_path.read_text(encoding="utf-8"))
            tot_m += m_cnt
            tot_c += c_cnt
            self.assertGreaterEqual(ratio, 0.55, f"{ref_path}: {ratio:.3f}")
        self.assertGreaterEqual(tot_m / max(tot_c, 1), 0.60)

        exempt_re = re.compile(
            r"^#(?:!|\s*(?:noqa|type:\s*ignore|pragma:\s*no\s*cover|fmt:\s*(?:off|on)|pylint:|pyright:|ruff:|spdx-license-identifier:|copyright\b))",
            re.I,
        )
        total_narrative = total_non_blank = 0
        for bucket in ("misen", "scripts", "skills", "tests", "hooks"):
            for py_path in sorted((ROOT / bucket).rglob("*.py")):
                if "__pycache__" in py_path.parts:
                    continue
                src = py_path.read_text(encoding="utf-8")
                non_blank = sum(1 for ln in src.splitlines() if ln.strip())
                narrative = 0
                for tok in tokenize.generate_tokens(io.StringIO(src).readline):
                    if tok.type == tokenize.COMMENT:
                        if tok.start[0] == 1 and tok.string.startswith("#!"):
                            continue
                        if exempt_re.match(tok.string):
                            continue
                        self.assertIsNone(self.vr.BANNER_COMMENT_RE.match(tok.string), f"{py_path}:{tok.start[0]}")
                        narrative += 1
                total_narrative += narrative
                total_non_blank += non_blank
                file_ratio = narrative / max(non_blank, 1)
                self.assertLessEqual(file_ratio, 0.03, f"{py_path}: {file_ratio:.4f}")
        self.assertLessEqual(total_narrative / max(total_non_blank, 1), 0.01)

    def test_markdown_links_resolve(self):
        errors = [e for e in self._vr_report["errors"] if e["check"] == "markdown_links"]
        self.assertEqual(errors, [], self.lines(errors))

    def test_no_personal_data_in_the_working_tree(self):
        args = self.lg.build_parser().parse_args(["--all", "--no-ring1", "--root", str(ROOT)])
        report, code = self.lg.run(args)
        rows = [f"{h['file']}:{h['line']} {h['rule']}" for h in report.get("hits", [])]
        self.assertEqual((code, rows), (0, []))

    def test_the_whole_release_verifier_is_clean(self):
        self.assertEqual((self._vr_code, self._vr_report["errors"][:20]), (0, []))

    def test_script_entrypoints_subprocess_smoke(self):
        sample = self.tmp / "ep_smoke"
        sample.mkdir()
        (sample / "ok.md").write_text("clean sample\n", encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, str(LEAK_GATE), "--all", "--no-ring1", "--root", str(sample)],
            capture_output=True, text=True, encoding="utf-8", cwd=tempfile.gettempdir(),
        )
        report = json.loads(proc.stdout)
        self.assertEqual((proc.returncode, report["hit_count"]), (0, 0))


if __name__ == "__main__":
    unittest.main()
