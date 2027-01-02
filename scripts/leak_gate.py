#!/usr/bin/env python3
"""Zero-leak gate for the public repository.

Scans the staged diff, the working tree, every blob of the full git history and PNG text chunks for personal
paths, e-mail addresses, page ids, credentials and private network addresses. Ring 0 carries generic detectors
only; operator-specific terms come from a Ring 1 ``policies/leak_denylist.json`` (loaded through
``misen.rig.leak_denylist``) or from ``--denylist FILE`` at run time.

Exit codes: 0 clean, 1 hits, 2 input error. The JSON report never echoes a matched literal in full: a match is
shown as its first two characters, its length and a short SHA-256.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import struct
import subprocess
import sys
import unicodedata
import zlib
from pathlib import Path
from typing import Callable, Iterable, Iterator

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from misen import core_io

EXIT_CLEAN, EXIT_HITS, EXIT_INPUT = 0, 1, 2
DENYLIST_SCHEMA = "misen_leak_denylist/1"
MAX_TEXT_BYTES = 5 * 1024 * 1024
MAX_CHUNK_INFLATE = 8 * 1024 * 1024
MAX_LISTED_HITS = 500
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

PLACEHOLDER_NAMES = frozenset({"user", "username", "name", "you", "yourname", "example", "runner", "me", "public",
                               "default", "someone", "alice", "bob"})
EMAIL_SAFE_DOMAINS = ("example.com", "example.org", "example.net", "users.noreply.github.com")
EMAIL_SAFE_SUFFIXES = (".invalid", ".test", ".localhost", ".example")
EMAIL_SAFE_ADDRESSES = frozenset({"noreply@anthropic.com", "noreply@github.com"})
FILE_SUFFIX_TLDS = frozenset({"png", "jpg", "jpeg", "webp", "gif", "svg", "json", "py", "md", "txt", "toml", "yml",
                              "yaml", "js", "ts", "css", "html", "ico", "bmp", "tif", "tiff"})
SYNTHETIC_UUID_RE = re.compile(r"^00000000-0000-(?:4000-8000-00000000000[0-9A-Fa-f]|0000-0000-000000000000)$")
SYNTHETIC_HEX32 = "00000000000040008000" + "00000000000"
WORKFLOW_KEYWORDS = ("workflow", "prompt")
PARAMETER_KEYWORDS = ("parameters", "invokeai_metadata", "sd-metadata", "sd_metadata")
SENSITIVE_BASENAME_RE = re.compile(
    r"^(?:\.env(?!\.(?:example|sample|template)$)(?:\..*)?|.*\.(?:pem|p12|pfx|key)|id_(?:rsa|ed25519|ecdsa|dsa)"
    r"(?!\.pub)(?:\..*)?|rig_pointer\.json|credentials\.json|settings\.local\.json)$", re.I)
SENSITIVE_SEGMENTS = (".misen-vault", ".misen")


def _placeholder_name(name: str) -> bool:
    return name.lower() in PLACEHOLDER_NAMES


def _allow_win_user(match: re.Match) -> bool:
    return _placeholder_name(match.group("name"))


def _allow_unix_user(match: re.Match) -> bool:
    return _placeholder_name(match.group("name"))


def _allow_email(match: re.Match) -> bool:
    return email_allowed(match.group(0))


def email_allowed(address: str) -> bool:
    address = address.lower()
    domain = address.rsplit("@", 1)[1]
    tld = domain.rsplit(".", 1)[-1]
    return (address in EMAIL_SAFE_ADDRESSES or domain in EMAIL_SAFE_DOMAINS or domain.endswith(EMAIL_SAFE_SUFFIXES)
            or tld in FILE_SUFFIX_TLDS)


def _allow_drive_path(match: re.Match) -> bool:
    """A path that continues into a placeholder such as ``<name>`` or ``%USERNAME%`` is documentation."""
    following = match.string[match.end():match.end() + 1]
    return following == "<" or bool(re.search(r"[%{]|\$[A-Za-z{(]", match.group(0)))


def _allow_uuid(match: re.Match) -> bool:
    return bool(SYNTHETIC_UUID_RE.match(match.group(0)))


def _allow_hex32(match: re.Match) -> bool:
    text = match.group(0).lower()
    return text == SYNTHETIC_HEX32 or not (re.search(r"[a-f]", text) and re.search(r"\d", text))


def _allow_secret_value(match: re.Match) -> bool:
    value = match.group("value")
    return not (re.search(r"\d", value) and re.search(r"[A-Za-z]", value))


Allow = Callable[[re.Match], bool]
RULES: tuple[tuple[str, re.Pattern, Allow | None], ...] = (
    ("windows_user_path", re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/]+Users[\\/]+(?P<name>[A-Za-z0-9._-]+)", re.I),
     _allow_win_user),
    ("windows_drive_path", re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:(?:\\+|/)(?=[^\s\"'<>|*?`\\/])[^\s\"'<>|*?`]+"), _allow_drive_path),
    ("unc_path", re.compile(r"(?<![\w\\])\\\\[A-Za-z0-9_.-]+\\[A-Za-z0-9_$.-]+"), None),
    ("unix_home_path", re.compile(r"(?<![\w./~:-])/(?:home|Users)/(?P<name>[A-Za-z0-9._-]+)"), _allow_unix_user),
    ("wsl_drive_path", re.compile(r"(?<![\w./~:-])/mnt/[a-z]/[A-Za-z0-9_.$-]+"), None),
    ("email_address", core_io.EMAIL_RE, _allow_email),
    ("uuid_like_id", re.compile(r"(?<![0-9A-Za-z-])[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                                r"[0-9a-fA-F]{12}(?![0-9A-Za-z-])"), _allow_uuid),
    ("hex32_page_id", re.compile(r"(?<![0-9A-Za-z])[0-9a-fA-F]{32}(?![0-9A-Za-z])"), _allow_hex32),
    ("private_ip", re.compile(r"(?<![\d.])(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}"
                              r"|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}"
                              r"|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3})(?![\d.]*\d)"), None),
    ("api_key_or_token", core_io.API_TOKEN_RE, None),
    ("api_key_or_token", core_io.PRIVATE_KEY_RE, None),
    ("credential_assignment", core_io.CREDENTIAL_ASSIGN_RE, _allow_secret_value),
    ("resident_registration_number", core_io.RRN_RE, None),
)
RULE_NAMES = tuple(dict.fromkeys(name for name, _, _ in RULES)) + (
    "sensitive_filename", "denylist_literal", "denylist_regex", "denylist_path", "png_workflow_json",
    "png_generation_params", "png_unparseable", "commit_email", "oversize_text")


class InputError(Exception):
    """Bad arguments, an unreadable denylist, or a repository the gate cannot inspect."""


redact = core_io.redact


def _norm(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def _squash_ok(literal: str) -> bool:
    """Separator-insensitive matching is for non-ASCII or long literals; short ASCII ones match across words."""
    return len(literal) >= 8 or (len(literal) >= 3 and not literal.isascii())


def _squash(text: str) -> str:
    return re.sub(r"[\s_\-.]+", "", _norm(text))


class Denylist:
    """Operator terms: literals match case-, width- and separator-insensitively; regexes match case-insensitively."""

    def __init__(self) -> None:
        self.literals: list[tuple[str, str]] = []
        self.regexes: list[re.Pattern] = []
        self.public: list[str] = []
        self.sources: list[str] = []

    def add(self, data: object, source: str) -> None:
        if not isinstance(data, dict) or data.get("schema") != DENYLIST_SCHEMA:
            raise InputError(f"denylist {source}: expected an object with schema {DENYLIST_SCHEMA!r}")
        literals, regexes = data.get("literals", []), data.get("regexes", [])
        if not isinstance(literals, list) or not all(isinstance(v, str) for v in literals):
            raise InputError(f"denylist {source}: literals must be a list of strings")
        if not isinstance(regexes, list) or not all(isinstance(v, str) for v in regexes):
            raise InputError(f"denylist {source}: regexes must be a list of strings")
        public = data.get("public_identities", [])
        if not isinstance(public, list) or not all(isinstance(v, str) for v in public):
            raise InputError(f"denylist {source}: public_identities must be a list of strings")
        self.public.extend(_norm(value) for value in public if value.strip())
        for literal in literals:
            if literal.strip():
                self.literals.append((_norm(literal), _squash(literal)))
        for pattern in regexes:
            try:
                self.regexes.append(re.compile(pattern, re.I))
            except re.error as exc:
                raise InputError(f"denylist {source}: invalid regex ({exc})") from exc
        self.sources.append(source)

    def add_file(self, path: Path) -> None:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise InputError(f"denylist {Path(path).name}: {exc}") from exc
        self.add(data, Path(path).name)

    def find(self, text: str) -> Iterator[tuple[str, str]]:
        """Yield (rule, redacted match) for each literal or regex found in one line or value.

        Exact ``public_identities`` (the published handle a term is part of) are blanked out first.
        """
        folded = _norm(text)
        for identity in self.public:
            folded = folded.replace(identity, " ")
        squashed = _squash(folded)
        for lit, lit_squashed in self.literals:
            if lit in folded or (_squash_ok(lit_squashed) and lit_squashed in squashed):
                yield "denylist_literal", redact(lit)
        for pattern in self.regexes:
            found = pattern.search(folded if self.public else text)
            if found:
                yield "denylist_regex", redact(found.group(0))

    def summary(self) -> dict:
        return {"sources": self.sources, "literals": len(self.literals), "regexes": len(self.regexes)}


def ring1_denylist(denylist: Denylist, notes: list[str]) -> None:
    """Load the Ring 1 denylist through ``misen.rig.leak_denylist``; Ring 1 absent means nothing to load."""
    root = Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    try:
        from misen import rig
    except ImportError as exc:
        notes.append(f"misen.rig unavailable, Ring 1 denylist not loaded ({type(exc).__name__})")
        return
    try:
        data = rig.leak_denylist(rig.load_rig())
    except rig.RigError as exc:
        raise InputError(f"Ring 1 denylist: {exc}") from exc
    if data is not None:
        denylist.add(data, "ring1:policies/leak_denylist.json")


def text_findings(text: str, denylist: Denylist) -> Iterator[tuple[str, str]]:
    """Generic detectors plus operator terms over one line or value."""
    for rule, pattern, allow in RULES:
        for match in pattern.finditer(text):
            if allow is not None and allow(match):
                continue
            yield rule, redact(match.group(0))
    yield from denylist.find(text)


def path_findings(path: str, denylist: Denylist) -> Iterator[tuple[str, str]]:
    parts = [p for p in re.split(r"[\\/]", path) if p]
    base = parts[-1] if parts else path
    if SENSITIVE_BASENAME_RE.match(base) or any(seg in SENSITIVE_SEGMENTS for seg in parts):
        yield "sensitive_filename", redact(base)
    for rule, _ in denylist.find(path):
        yield "denylist_path", redact(path)
        break


def png_text_chunks(data: bytes) -> tuple[list[tuple[str, str]], str | None]:
    """Return the (keyword, text) of every tEXt, zTXt and iTXt chunk and an error string for malformed files."""
    if not data.startswith(PNG_SIGNATURE):
        return [], "missing PNG signature"
    chunks: list[tuple[str, str]] = []
    pos = len(PNG_SIGNATURE)
    while pos + 8 <= len(data):
        length, ctype = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        if len(body) != length or pos + 12 + length > len(data):
            return chunks, "truncated chunk"
        pos += 12 + length
        try:
            if ctype == b"tEXt":
                keyword, _, text = body.partition(b"\0")
                chunks.append((keyword.decode("latin-1"), text.decode("latin-1")))
            elif ctype == b"zTXt":
                keyword, _, rest = body.partition(b"\0")
                chunks.append((keyword.decode("latin-1"), _inflate(rest[1:]).decode("utf-8", "replace")))
            elif ctype == b"iTXt":
                keyword, _, rest = body.partition(b"\0")
                flag, rest = rest[0:1], rest[2:]
                _, _, rest = rest.partition(b"\0")
                _, _, text = rest.partition(b"\0")
                if flag == b"\x01":
                    text = _inflate(text)
                chunks.append((keyword.decode("utf-8", "replace"), text.decode("utf-8", "replace")))
        except (zlib.error, ValueError) as exc:
            return chunks, f"unreadable {ctype.decode('ascii', 'replace')} chunk: {exc}"
        if ctype == b"IEND":
            break
    return chunks, None


def _inflate(payload: bytes) -> bytes:
    inflater = zlib.decompressobj()
    out = inflater.decompress(payload, MAX_CHUNK_INFLATE)
    if inflater.unconsumed_tail:
        raise ValueError("compressed chunk expands beyond the size limit")
    return out


class Scanner:
    def __init__(self, denylist: Denylist, check_png: bool) -> None:
        self.denylist = denylist
        self.check_png = check_png
        self.hits: list[dict] = []
        self._seen: set[tuple] = set()
        self.counts = {"files": 0, "blobs": 0, "png": 0, "binary_skipped": 0, "oversize": 0, "commits": 0}

    def hit(self, scope: str, name: str, line: int, rule: str, match: str, **extra: object) -> None:
        key = (scope, name, line, rule, match, tuple(sorted(extra.items())))
        if key not in self._seen:
            self._seen.add(key)
            self.hits.append({"scope": scope, "file": name, "line": line, "rule": rule, "match": match, **extra})

    def scan(self, scope: str, name: str, data: bytes, **extra: object) -> None:
        self.counts["blobs" if scope == "history" else "files"] += 1
        for rule, match in path_findings(name, self.denylist):
            self.hit(scope, name, 0, rule, match, **extra)
        is_png = data.startswith(PNG_SIGNATURE)
        if is_png and self.check_png:
            self.counts["png"] += 1
            self._scan_png(scope, name, data, extra)
            return
        if b"\0" in data[:8192]:
            self.counts["binary_skipped"] += 1
            return
        if len(data) > MAX_TEXT_BYTES:
            self.counts["oversize"] += 1
            self.hit(scope, name, 0, "oversize_text", redact(f"{len(data)} bytes"), **extra)
            return
        self._scan_text(scope, name, data.decode("utf-8", errors="replace"), extra)

    def _scan_text(self, scope: str, name: str, text: str, extra: dict) -> None:
        for number, line in enumerate(text.splitlines(), start=1):
            for rule, match in text_findings(line, self.denylist):
                self.hit(scope, name, number, rule, match, **extra)

    def _scan_png(self, scope: str, name: str, data: bytes, extra: dict) -> None:
        chunks, error = png_text_chunks(data)
        if error:
            self.hit(scope, name, 0, "png_unparseable", redact(error), **extra)
        for index, (keyword, text) in enumerate(chunks, start=1):
            label = keyword.lower()
            where = {"chunk": keyword[:40], **extra}
            if label in WORKFLOW_KEYWORDS and text.lstrip().startswith(("{", "[")):
                self.hit(scope, name, index, "png_workflow_json", redact(keyword), **where)
            elif label in PARAMETER_KEYWORDS:
                self.hit(scope, name, index, "png_generation_params", redact(keyword), **where)
            for rule, match in text_findings(text, self.denylist):
                self.hit(scope, name, index, rule, match, **where)


def git(root: Path, *args: str, stdin: bytes | None = None) -> bytes:
    try:
        proc = subprocess.run(["git", "-C", str(root), *args], input=stdin, capture_output=True)
    except OSError as exc:
        raise InputError(f"git is not available: {exc}") from exc
    if proc.returncode != 0:
        raise InputError(f"git {args[0]} failed: {proc.stderr.decode('utf-8', 'replace').strip()[:200]}")
    return proc.stdout


def is_git_repo(root: Path) -> bool:
    try:
        return subprocess.run(["git", "-C", str(root), "rev-parse", "--git-dir"], capture_output=True).returncode == 0
    except OSError:
        return False


def scan_staged(scanner: Scanner, root: Path) -> None:
    names = git(root, "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").split(b"\0")
    for raw in filter(None, names):
        name = raw.decode("utf-8", "replace")
        scanner.scan("staged", name, git(root, "show", f":{name}"))


def working_tree_files(root: Path) -> Iterable[str]:
    if is_git_repo(root):
        raw = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
        for item in filter(None, raw.split(b"\0")):
            yield item.decode("utf-8", "replace")
        return
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
        for file in files:
            yield Path(folder, file).relative_to(root).as_posix()


def scan_working_tree(scanner: Scanner, root: Path) -> None:
    for name in working_tree_files(root):
        target = root / name
        if not target.is_file():
            continue
        try:
            data = target.read_bytes()
        except OSError as exc:
            raise InputError(f"cannot read {name}: {exc}") from exc
        scanner.scan("working", name, data)


def scan_history(scanner: Scanner, root: Path, commit_meta: bool) -> None:
    if not is_git_repo(root):
        raise InputError("--history needs a git repository")
    commits = git(root, "rev-list", "--all").decode("ascii", "replace").split()
    scanner.counts["commits"] = len(commits)
    if not commits:
        return
    listing = git(root, "rev-list", "--all", "--objects").decode("utf-8", "replace").splitlines()
    named: dict[str, str] = {}
    for line in listing:
        oid, _, path = line.partition(" ")
        if len(oid) in (40, 64) and path:
            named.setdefault(oid, path)
    oids = list(named)
    checked = git(root, "cat-file", "--batch-check", stdin=("\n".join(oids) + "\n").encode()).decode().splitlines()
    blobs = [oid for oid, row in zip(oids, checked) if row.split()[1:2] == ["blob"]]
    if blobs:
        stream = git(root, "cat-file", "--batch", stdin=("\n".join(blobs) + "\n").encode())
        cursor = 0
        for oid in blobs:
            end = stream.index(b"\n", cursor)
            _, _, size_text = stream[cursor:end].decode().split()
            size = int(size_text)
            scanner.scan("history", named[oid], stream[end + 1:end + 1 + size], blob=oid[:12])
            cursor = end + 1 + size + 1
    if commit_meta:
        scan_commit_meta(scanner, root)


def scan_commit_meta(scanner: Scanner, root: Path) -> None:
    """Author and committer identities plus commit messages go through the same detectors."""
    # Older public history already contains GitHub-authored metadata under the
    # previous policy. Do not rewrite it automatically; report its count while
    # enforcing the full identity check on every commit outside that fixed history.
    baseline = "1db8cb499fd5821dff8abe3c5745cdf2c74cb3be"  # v1.1.2
    try:
        historical = set(git(root, "rev-list", baseline).decode("ascii").splitlines())
        if baseline not in historical:
            historical = set()
    except InputError:
        historical = set()  # an unavailable baseline never grants an exception
    scanner.counts["historical_author_metadata"] = 0
    raw = git(root, "log", "--all", "--format=%H%x00%an%x00%ae%x00%cn%x00%ce%x00%B%x01")
    for record in raw.decode("utf-8", "replace").split("\x01"):
        fields = record.strip("\n").split("\x00")
        if len(fields) < 6:
            continue
        commit = fields[0][:12]
        gh_web_commit = (
            fields[3] == "GitHub"
            and fields[4].lower() == "noreply@github.com"
        )
        for role, email in (("author", fields[2]), ("committer", fields[4])):
            if "@" in email and not email_allowed(email):
                if role == "author" and gh_web_commit and fields[0] in historical:
                    scanner.counts["historical_author_metadata"] += 1
                else:
                    scanner.hit("history", "<commit>", 0, "commit_email", redact(email), commit=commit)
        for index, line in enumerate("\n".join([fields[1], fields[3], *fields[5:]]).splitlines(), start=1):
            for rule, match in text_findings(line, scanner.denylist):
                scanner.hit("history", "<commit>", index, rule, match, commit=commit)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="leak_gate", description=__doc__.split("\n\n")[0])
    parser.add_argument("--staged", action="store_true", help="scan the staged content (index)")
    parser.add_argument("--all", action="store_true", help="scan the working tree (tracked and untracked files)")
    parser.add_argument("--history", action="store_true", help="scan every blob and commit message in all history")
    parser.add_argument("--check-png-chunks", action="store_true", help="inspect PNG tEXt/iTXt/zTXt chunks")
    parser.add_argument("--denylist", action="append", default=[], metavar="FILE",
                        help="extra operator denylist JSON (repeatable)")
    parser.add_argument("--no-ring1", action="store_true", help="do not load the Ring 1 denylist automatically")
    parser.add_argument("--no-commit-meta", action="store_true", help="skip author identities and commit messages")
    parser.add_argument("--root", default=".", help="repository or folder to scan (default: current directory)")
    parser.add_argument("--out", help="also write the JSON report to this file")
    return parser


def run(args: argparse.Namespace) -> tuple[dict, int]:
    root = Path(args.root).resolve()
    if not root.is_dir():
        raise InputError("--root is not a folder")
    modes = [m for m in ("staged", "all", "history") if getattr(args, m)]
    if not modes and not args.check_png_chunks:
        raise InputError("choose at least one of --staged, --all, --history")
    if "staged" in modes and not is_git_repo(root):
        raise InputError("--staged needs a git repository")
    denylist, notes = Denylist(), []
    for file in args.denylist:
        denylist.add_file(Path(file))
    if not args.no_ring1:
        ring1_denylist(denylist, notes)
    scanner = Scanner(denylist, args.check_png_chunks)
    if "staged" in modes:
        scan_staged(scanner, root)
    if "all" in modes or (not modes and args.check_png_chunks):
        scan_working_tree(scanner, root)
    if "history" in modes:
        scan_history(scanner, root, not args.no_commit_meta)
    hits = sorted(scanner.hits, key=lambda h: (h["scope"], h["file"], h["line"], h["rule"]))
    code = EXIT_HITS if hits else EXIT_CLEAN
    by_rule: dict[str, int] = {}
    for item in hits:
        by_rule[item["rule"]] = by_rule.get(item["rule"], 0) + 1
    report = {"ok": not hits, "exit": code, "modes": modes, "png_chunks": bool(args.check_png_chunks),
              "scanned": scanner.counts, "denylist": denylist.summary(), "notes": notes,
              "hit_count": len(hits), "hits_by_rule": by_rule, "hits": hits[:MAX_LISTED_HITS],
              "truncated": len(hits) > MAX_LISTED_HITS}
    return report, code


def emit(report: dict, out: str | None) -> None:
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if out:
        core_io.atomic_write_text(out, text + "\n")
    sys.stdout.buffer.write((text + "\n").encode("utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return EXIT_INPUT if exc.code not in (0, None) else 0
    try:
        report, code = run(args)
    except InputError as exc:
        report, code = {"ok": False, "exit": EXIT_INPUT, "error": str(exc)}, EXIT_INPUT
    emit(report, args.out)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
