"""Per-work Canon Vault: eight canonical packs kept as local Markdown, optionally mirrored to NotebookLM.

L1  Local files are the single write-master (``canon_packs/<pack>.md`` and ``nlm_manifest.json``).
L2  ``local-markdown`` (default) pins a revision per pack and answers queries from the local files, offline.
    ``nlm`` mirrors each pack revision into one private notebook per work through the ``nlm`` CLI (>= 0.19.3).
L3  Queries name packs explicitly; with ``nlm`` the server answers from the active source ids only and cited text
    is stripped. Exact quotes are checked by ``verify-span`` against the local files.

NotebookLM renders an uploaded .txt as Markdown, so upload integrity compares rendered fingerprints, not bytes.
Public sharing is blocked in code regardless of transport. Tests inject a transport; no network is needed.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path, PureWindowsPath

from misen import core_io

CANONICAL_PACKS = ("P1_world", "P2_cast", "P3_plot", "P4_manuscript", "P5_system", "P6_style", "P7_visual",
                   "P8_decisions")
SPOILER_SAFE_PACKS = ("P1_world", "P2_cast", "P6_style")
READER_BRIEFING_PACKS = ("P1_world", "P2_cast")
STUDIO_ARTIFACTS = ("data_table", "mind_map", "audio_critique", "reader_briefing")
FORBIDDEN_PUBLIC_ACTIONS = frozenset({"notebook_share_public", "share_public", "set_public", "--public"})
BACKENDS = ("local-markdown", "nlm")
DEFAULT_BACKEND = "local-markdown"
NLM_MIN_VERSION = (0, 19, 3)
ALIAS_PREFIX = "misen-"
# Client pre-checks below the server's ~3,500-character query rejection and the source excerpt cap.
QUERY_MAX_CHARS = 3000
VERIFY_SPAN_MAX_CHARS = 1800
LOCAL_QUERY_LIMIT = 8
MANIFEST_SCHEMA = "nlm_manifest/1"
KST = timezone(timedelta(hours=9))
_UNSET = object()
_RENDER_MARKUP_RE = re.compile(r"[\s#*>`_|\-]+")


_nfc = core_io.nfc


def _sha256(text: str) -> str:
    return core_io.sha256_bytes(_nfc(text).encode("utf-8"))


def render_fingerprint(text: str) -> str:
    """Text identity that survives NotebookLM's Markdown rendering of an uploaded .txt.

    The remote ``source content`` rewrites headings, bold, blockquote and front-matter markers and inserts blank
    lines, so its character count differs while every content character survives: NFC, then drop whitespace and
    Markdown markers.
    """
    return _RENDER_MARKUP_RE.sub("", _nfc(text))


def remote_matches_upload(uploaded: str, meta) -> tuple[bool, str]:
    """Compare a ``source content`` response with the uploaded text.

    With ``content`` the rendered fingerprints must be equal; a count-only response falls back to ``char_count``.
    Returns (intact, mismatch reason or None).
    """
    meta = meta if isinstance(meta, dict) else {}
    content = meta.get("content")
    if isinstance(content, str):
        intact, reason = render_fingerprint(content) == render_fingerprint(uploaded), "content_fingerprint_mismatch"
    else:
        intact, reason = meta.get("char_count") == len(uploaded), "char_count_mismatch"
    return intact, None if intact else reason


def _now_kst(now: datetime | None = None) -> str:
    return (now or datetime.now(KST)).astimezone(KST).isoformat(timespec="seconds")


def _payload(data):
    """Unwrap CLI JSON envelopes ({result|data|value: {...}})."""
    while isinstance(data, dict) and len(data) <= 3:
        inner = next((data[k] for k in ("result", "data", "value") if isinstance(data.get(k), dict)), None)
        if inner is None:
            break
        data = inner
    return data


def _first(data: dict, *keys):
    for key in keys:
        if isinstance(data, dict) and data.get(key) not in (None, ""):
            return data[key]
    return None


def parse_version(text: str) -> tuple[int, int, int] | None:
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(part) for part in match.groups()) if match else None


def resolve_nlm_exe(explicit: str | None = None, rig=None) -> str | None:
    """CLI flag, then ``rig.tool("nlm")`` ($NLM_EXE, rig ``nlm.exe``, PATH), then the uv tool folder."""
    if explicit:
        return str(explicit)
    from misen.rig import load_rig

    found = (rig or load_rig()).tool("nlm")
    if found:
        return found
    uv_tool = Path.home() / ".local" / "bin" / ("nlm.exe" if os.name == "nt" else "nlm")
    return str(uv_tool) if uv_tool.is_file() else None


class NlmTransport:
    """Subprocess transport for the ``nlm`` CLI. Override ``call`` (or pass ``runner``) in tests."""

    def __init__(self, binary: str | Path, timeout: float = 900.0, runner=subprocess.run):
        self.binary = str(binary)
        self.timeout = timeout
        self.runner = runner

    @staticmethod
    def guard(action: str, argv: list[str] | tuple = ()) -> None:
        tokens = {action, *map(str, argv)}
        if tokens & FORBIDDEN_PUBLIC_ACTIONS or (len(argv) >= 2 and argv[0] == "share" and argv[1] == "public"):
            raise PermissionError("public sharing of a canon notebook is blocked (notebook_share_public)")

    @staticmethod
    def build_argv(action: str, p: dict) -> list[str]:
        ids = ",".join(p.get("source_ids") or [])
        if action == "version":
            return ["--version"]
        if action == "notebook_create":
            return ["notebook", "create", p["title"], "--json"]
        if action == "alias_set":
            return ["alias", "set", p["name"], p["notebook_id"], "--type", "notebook"]
        if action == "share_status":
            return ["share", "status", p["notebook_id"], "--json"]
        if action == "source_add":
            return ["source", "add", p["notebook_id"], "--file", p["file"], "--title", p["title"], "--wait",
                    "--wait-timeout", str(p.get("wait_timeout", 600)), "--json"]
        if action == "source_content":
            return ["source", "content", p["source_id"], "--json"]
        if action == "source_rename":
            return ["source", "rename", p["source_id"], p["title"], "--notebook", p["notebook_id"]]
        if action == "source_delete":
            return ["source", "delete", p["source_id"], "--confirm", "--json"]
        if action == "notebook_query":
            argv = ["notebook", "query", p["notebook_id"], p["question"], "--source-ids", ids, "--json",
                    "--timeout", str(p.get("timeout", 180))]
            return argv + (["--new-conversation"] if p.get("new_conversation") else [])
        if action == "studio_create":
            artifact, nb = p["artifact"], p["notebook_id"]
            if artifact == "data_table":
                return ["data-table", "create", nb, p.get("prompt") or "정본 데이터 표", "--source-ids", ids,
                        "--confirm", "--json"]
            if artifact == "mind_map":
                return ["mindmap", "create", nb, "--title", p.get("title") or "Canon Map", "--source-ids", ids,
                        "--confirm", "--json"]
            if artifact == "audio_critique":
                return ["audio", "create", nb, "--format", "critique", "--source-ids", ids, "--confirm", "--json"]
            if artifact == "reader_briefing":
                return ["report", "create", nb, "--format", "Create Your Own", "--prompt",
                        p.get("prompt") or "스포일러 없이 세계관과 인물만 소개하는 독자용 브리핑", "--source-ids", ids,
                        "--confirm", "--json"]
        raise ValueError(f"unsupported nlm action: {action}")

    def call(self, action: str, **params) -> dict:
        self.guard(action)
        argv = self.build_argv(action, params)
        self.guard(action, argv)
        proc = self.runner([self.binary, *argv], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=self.timeout)
        if proc.returncode != 0:
            raise RuntimeError(f"nlm {action} failed (exit {proc.returncode}): "
                               f"{(proc.stderr or proc.stdout or '')[-400:]}")
        out = (proc.stdout or "").strip()
        if not out:
            return {}
        try:
            return json.loads(out)
        except json.JSONDecodeError:
            return {"text": out}


class CanonVault:
    """The eight-pack vault of one work folder."""

    def __init__(self, work_dir: str | Path, transport: NlmTransport | None = None,
                 manifest_name: str = "nlm_manifest.json", *, nlm_exe: str | None = None, rig=None):
        self.work_dir = Path(work_dir)
        self.path = self.work_dir / manifest_name
        self._transport = transport
        self._nlm_exe = nlm_exe
        self._rig = rig
        self._nlm_checked = False

    @property
    def transport(self) -> NlmTransport:
        if self._transport is None:
            binary = resolve_nlm_exe(self._nlm_exe, self._rig)
            if not binary:
                raise ValueError("nlm not found; set NLM_EXE, nlm.exe in rig.json, or install nlm on PATH")
            self._transport = NlmTransport(binary)
        return self._transport

    def require_nlm(self) -> str:
        """Fail unless the nlm CLI reports a version >= 0.19.3 (the rendered-content behavior this relies on)."""
        reply = self.transport.call("version")
        text = reply.get("text") if isinstance(reply, dict) and "text" in reply else json.dumps(reply)
        version = parse_version(text)
        if version is None or version < NLM_MIN_VERSION:
            need = ".".join(map(str, NLM_MIN_VERSION))
            raise RuntimeError(f"nlm >= {need} required, found {text.strip()[:80] or 'no version'}")
        self._nlm_checked = True
        return ".".join(map(str, version))

    def _check_nlm_once(self) -> None:
        if not self._nlm_checked:
            self.require_nlm()

    # manifest
    def load(self) -> dict:
        if not self.path.is_file():
            raise ValueError(f"vault manifest missing: {self.path} (run canon provision first)")
        data = json.loads(self.path.read_text(encoding="utf-8-sig"))
        if data.get("schema") != MANIFEST_SCHEMA:
            raise ValueError(f"{self.path}: schema {MANIFEST_SCHEMA} required")
        data.setdefault("backend", "nlm" if data.get("notebook_id") else DEFAULT_BACKEND)
        return data

    def save(self, manifest: dict) -> None:
        core_io.atomic_write_json(self.path, manifest)

    def share_public(self, *_args, **_kwargs):
        raise PermissionError("notebook_share_public is blocked in code; publishing a canon notebook is manual only")

    # provision
    def provision(self, slug: str, title: str | None = None, now: datetime | None = None,
                  backend: str = DEFAULT_BACKEND) -> dict:
        if backend not in BACKENDS:
            raise ValueError(f"backend must be one of {BACKENDS}")
        core_io.validate_identifier(slug, "slug")
        manifest = self.load() if self.path.is_file() else None
        if manifest is not None and (backend == DEFAULT_BACKEND or manifest.get("notebook_id")):
            return {"ok": True, "created": False, "backend": manifest["backend"],
                    "notebook_id": manifest.get("notebook_id"), "alias": manifest.get("alias")}
        if manifest is None:
            manifest = {"schema": MANIFEST_SCHEMA, "work_slug": slug, "backend": DEFAULT_BACKEND, "alias": None,
                        "notebook_id": None, "visibility": "local",
                        "packs": {pack: {"active": None, "retired": []} for pack in CANONICAL_PACKS}}
        if backend == "nlm":
            self._check_nlm_once()
        created_files = self._pack_stubs()
        if backend == DEFAULT_BACKEND:
            self.save(manifest)
            return {"ok": True, "created": True, "backend": DEFAULT_BACKEND, "notebook_id": None, "alias": None,
                    "pack_files_created": created_files}
        alias = manifest.get("alias") or f"{ALIAS_PREFIX}{manifest.get('work_slug') or slug}"
        created = _payload(self.transport.call("notebook_create", title=title or alias))
        notebook_id = _first(created, "notebook_id", "id", "notebookId")
        if not notebook_id:
            raise RuntimeError("notebook_create returned no notebook id")
        self.transport.call("alias_set", name=alias, notebook_id=notebook_id)
        status = _payload(self.transport.call("share_status", notebook_id=notebook_id))
        if status.get("is_public") is True or str(status.get("access", "")).lower() in ("public", "anyone_with_link"):
            raise PermissionError("the new canon notebook is public; make it private and run provision again")
        manifest.update({"backend": "nlm", "alias": alias, "notebook_id": notebook_id, "visibility": "private",
                         "visibility_checked_at": _now_kst(now)})
        self.save(manifest)
        return {"ok": True, "created": True, "backend": "nlm", "notebook_id": notebook_id, "alias": alias,
                "pack_files_created": created_files}

    def _pack_stubs(self) -> list[str]:
        folder = self.work_dir / "canon_packs"
        folder.mkdir(parents=True, exist_ok=True)
        work_resolved = self.work_dir.resolve()
        created = []
        for pack in CANONICAL_PACKS:
            target = core_io.safe_resolve_under(work_resolved, Path("canon_packs") / f"{pack}.md", f"pack {pack}")
            if not target.exists():
                core_io.atomic_write_text(target, f"# {pack}\n")
                created.append(target.relative_to(work_resolved).as_posix())
        return created

    # sync
    def _pack_files(self, manifest: dict, pack: str) -> list[Path]:
        work_resolved = self.work_dir.resolve()
        patterns = (manifest.get("pack_sources") or {}).get(pack) or [f"canon_packs/{pack}.md"]
        found: set[Path] = set()
        for pattern in patterns:
            if not isinstance(pattern, str) or not pattern.strip():
                raise ValueError(f"pack {pack}: glob pattern must be a non-empty string")
            if "\x00" in pattern:
                raise ValueError(f"pack {pack}: NUL byte in glob pattern")
            if pattern.startswith(("/", "\\")):
                raise ValueError(f"pack {pack}: leading slash in glob pattern ({pattern!r})")
            win_pat = PureWindowsPath(pattern)
            if Path(pattern).anchor or win_pat.anchor or win_pat.drive:
                raise ValueError(f"pack {pack}: drive/UNC anchor in glob pattern ({pattern!r})")
            if ".." in Path(pattern).parts or ".." in win_pat.parts:
                raise ValueError(f"pack {pack}: '..' is not allowed in glob pattern ({pattern!r})")
            for match in sorted(work_resolved.glob(pattern)):
                rel = match.relative_to(work_resolved)
                resolved = core_io.safe_resolve_under(work_resolved, rel, f"pack {pack} source")
                if resolved.is_file():
                    found.add(resolved)
        return sorted(found)

    def pack_body(self, manifest: dict, pack: str) -> str | None:
        files = self._pack_files(manifest, pack)
        if not files:
            return None
        return "\n\n".join(_nfc(f.read_text(encoding="utf-8-sig")).strip() for f in files) + "\n"

    def _git_sha(self) -> str:
        try:
            proc = subprocess.run(["git", "-C", str(self.work_dir), "rev-parse", "--short", "HEAD"],
                                  capture_output=True, text=True, timeout=15)
            return proc.stdout.strip() if proc.returncode == 0 and proc.stdout.strip() else "nogit"
        except (OSError, subprocess.SubprocessError):
            return "nogit"

    @staticmethod
    def header(pack: str, slug: str, rev: str, git_sha: str, updated: str, supersedes: str | None, digest: str) -> str:
        return ("---\n"
                f"pack_id: {pack}\nwork_slug: {slug}\nrev: {rev}\ngit_sha: {git_sha}\nupdated_kst: {updated}\n"
                f"supersedes: {supersedes or 'null'}\nsha256: {digest}\n---\n\n")

    def sync(self, packs: list[str] | None = None, git_sha: str | None = None, now: datetime | None = None) -> dict:
        manifest = self.load()
        remote = manifest["backend"] == "nlm"
        selected = packs or list(CANONICAL_PACKS)
        unknown = [p for p in selected if p not in CANONICAL_PACKS]
        if unknown:
            raise ValueError(f"not canonical packs: {unknown}")
        if remote:
            self._check_nlm_once()
        sha = git_sha or self._git_sha()
        results = []
        for pack in selected:
            files = self._pack_files(manifest, pack)
            entry = manifest["packs"].setdefault(pack, {"active": None, "retired": []})
            if not files:
                results.append({"pack": pack, "status": "missing_source"})
                continue
            body = "\n\n".join(_nfc(f.read_text(encoding="utf-8-sig")).strip() for f in files) + "\n"
            digest = _sha256(body)
            file_hashes = [core_io.sha256_file(f) for f in files]
            active = entry.get("active")
            if active and active.get("sha256") == digest and (active.get("source_id") or not remote):
                results.append({"pack": pack, "status": "unchanged", "rev": active["rev"]})
                continue
            history = [*(entry.get("retired") or []), *([active] if active else [])]
            rev = f"r{max((int(r['rev'][1:]) for r in history if r.get('rev')), default=0) + 1:04d}"
            updated = _now_kst(now)
            text = self.header(pack, manifest["work_slug"], rev, sha, updated, active and active["rev"], digest) + body
            title = f"{pack} {rev}"
            record = {"rev": rev, "git_sha": sha, "sha256": digest, "file_sha256s": file_hashes,
                      "char_count": len(text), "title": title, "updated_kst": updated}
            if remote:
                record = self._upload(manifest, entry, pack, rev, text, record)
            retired = None
            if active:
                retired = self._retire(manifest, entry, active, updated)
            entry["active"] = record
            self.save(manifest)
            results.append({"pack": pack, "status": "rotated" if active else "added", "rev": rev,
                            "source_id": record.get("source_id"), "retired": retired})
        return {"ok": True, "backend": manifest["backend"], "git_sha": sha, "packs": results}

    def _upload(self, manifest: dict, entry: dict, pack: str, rev: str, text: str, record: dict) -> dict:
        fd, tmp = tempfile.mkstemp(prefix=f"{pack}_{rev}_", suffix=".txt")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(text)
            added = _payload(self.transport.call("source_add", notebook_id=manifest["notebook_id"], file=tmp,
                                                 title=record["title"], wait_timeout=600))
        finally:
            Path(tmp).unlink(missing_ok=True)
        source_id = _first(added, "source_id", "id", "sourceId")
        if not source_id:
            raise RuntimeError(f"{pack}: source_add returned no source id")
        meta = _payload(self.transport.call("source_content", source_id=source_id))
        remote_chars = meta.get("char_count") if isinstance(meta, dict) else None
        record = {"source_id": source_id, **record}
        intact, reason = remote_matches_upload(text, meta)
        if not intact:
            entry.setdefault("retired", []).append({**record, "status": "rejected", "reason": reason,
                                                    "remote_char_count": remote_chars,
                                                    "retired_at": record["updated_kst"], "delete_approved": False})
            self.save(manifest)
            raise RuntimeError(f"{pack} {rev}: indexed content differs from the upload ({reason}, local {len(text)} "
                               f"chars / remote {remote_chars} chars); manifest not activated")
        record["remote_char_count"] = remote_chars
        return record

    def _retire(self, manifest: dict, entry: dict, active: dict, updated: str) -> str:
        if active.get("source_id"):
            retired_title = f"[RETIRED {active['rev']}] {active.get('title', '')}".strip()
            self.transport.call("source_rename", source_id=active["source_id"], title=retired_title,
                                notebook_id=manifest["notebook_id"])
            entry.setdefault("retired", []).append({**active, "status": "retired", "title": retired_title,
                                                    "retired_at": updated, "delete_approved": False})
        else:
            entry.setdefault("retired", []).append({**active, "status": "superseded", "retired_at": updated})
        return active["rev"]

    # query
    def resolve_source_ids(self, packs: list[str] | None) -> tuple[list[str], dict]:
        manifest = self._checked_packs(packs)
        ids, missing = [], []
        for pack in packs:
            active = manifest["packs"].get(pack, {}).get("active")
            (ids.append(active["source_id"]) if active and active.get("source_id") else missing.append(pack))
        if missing or not ids:
            raise ValueError(f"no active source_id for {missing} (run canon sync first)")
        return ids, manifest

    def _checked_packs(self, packs: list[str] | None) -> dict:
        if not packs:
            raise ValueError("name the packs to query (querying every source is not allowed)")
        for pack in packs:
            if pack not in CANONICAL_PACKS:
                raise ValueError(f"not a canonical pack: {pack}")
        return self.load()

    def _source_index(self, manifest: dict) -> dict:
        index = {}
        for pack, entry in manifest["packs"].items():
            active = entry.get("active")
            if active and active.get("source_id"):
                index[active["source_id"]] = {"pack_id": pack, "rev": active["rev"], "state": "active"}
            for old in entry.get("retired") or []:
                if old.get("source_id"):
                    index[old["source_id"]] = {"pack_id": pack, "rev": old.get("rev"),
                                               "state": old.get("status", "retired")}
        return index

    def query(self, question: str, packs: list[str] | None = None, keep_cited_text: bool = False,
              source_ids=_UNSET, timeout: float = 180, limit: int = LOCAL_QUERY_LIMIT) -> dict:
        if source_ids is not _UNSET:
            raise ValueError("do not pass source_ids; packs resolve to the manifest's active ids")
        if not question or not question.strip():
            raise ValueError("the question is empty")
        if len(question) > QUERY_MAX_CHARS:
            raise ValueError(f"question has {len(question)} chars > {QUERY_MAX_CHARS}; move long criteria into a "
                             "source or the chat configuration")
        manifest = self._checked_packs(packs)
        if manifest["backend"] != "nlm":
            return self._local_query(manifest, question, packs, limit)
        ids, manifest = self.resolve_source_ids(packs)
        raw = self.transport.call("notebook_query", notebook_id=manifest["notebook_id"], question=question,
                                  source_ids=ids, new_conversation=True, timeout=timeout)
        data = _payload(raw)
        index = self._source_index(manifest)
        citations, stale = {}, []
        raw_citations = data.get("citations") if isinstance(data.get("citations"), dict) else {}
        for number, sid in raw_citations.items():
            sid = sid.get("source_id") if isinstance(sid, dict) else sid
            citations[str(number)] = {"source_id": sid, **{k: index.get(sid, {}).get(k) for k in ("pack_id", "rev")}}
        for ref in data.get("references") or []:
            if isinstance(ref, dict) and ref.get("citation_number") is not None:
                sid = ref.get("source_id")
                citations.setdefault(str(ref["citation_number"]),
                                     {"source_id": sid, **{k: index.get(sid, {}).get(k) for k in ("pack_id", "rev")}})
        for item in citations.values():
            if item["source_id"] not in ids:
                stale.append(item["source_id"])
        returned = {"answer": data.get("answer", data.get("text", "")), "citations": citations, "packs": list(packs),
                    "source_ids": ids, "new_conversation": True, "cited_text_stripped": not keep_cited_text}
        if keep_cited_text:
            returned["references"] = data.get("references") or []
        raw_bytes = len(json.dumps(raw, ensure_ascii=False).encode("utf-8"))
        out_bytes = len(json.dumps(returned, ensure_ascii=False).encode("utf-8"))
        returned.update({"raw_bytes": raw_bytes, "returned_bytes": out_bytes, "context_bytes_saved": raw_bytes - out_bytes,
                         "context_saving_ratio": round(1 - out_bytes / raw_bytes, 4) if raw_bytes else 0.0,
                         "ok": not stale, "stale_citations": stale})
        return returned

    def _local_query(self, manifest: dict, question: str, packs: list[str], limit: int) -> dict:
        """Offline retrieval: rank pack lines by how many question terms they contain."""
        terms = list(dict.fromkeys(t.casefold() for t in re.findall(r"\w+", _nfc(question)) if len(t) >= 2))
        if not terms:
            raise ValueError("the question has no searchable terms")
        work_resolved = self.work_dir.resolve()
        hits, missing = [], []
        for pack in packs:
            files = self._pack_files(manifest, pack)
            if not files:
                missing.append(pack)
                continue
            rev = (manifest["packs"].get(pack, {}).get("active") or {}).get("rev")
            for path in files:
                rel_file = path.relative_to(work_resolved).as_posix()
                for number, line in enumerate(_nfc(path.read_text(encoding="utf-8-sig")).splitlines(), start=1):
                    folded = line.casefold()
                    matched = [t for t in terms if t in folded or (len(t) >= 3 and t[:-1] in folded)]
                    if matched:
                        hits.append({"pack_id": pack, "rev": rev, "file": rel_file,
                                     "line": number, "text": line.strip()[:300], "terms": matched})
        if missing:
            raise ValueError(f"no local files for packs {missing}")
        hits.sort(key=lambda h: (-len(h["terms"]), packs.index(h["pack_id"]), h["file"], h["line"]))
        return {"ok": True, "backend": DEFAULT_BACKEND, "answer": None, "packs": list(packs), "terms": terms,
                "matches": hits[:max(1, limit)], "total_matches": len(hits)}

    # verify-span
    def verify_span(self, span: str, packs: list[str] | None = None, remote: bool = False) -> dict:
        span = _nfc(span).strip()
        if not span:
            raise ValueError("the span to verify is empty")
        if len(span) > VERIFY_SPAN_MAX_CHARS:
            raise ValueError(f"span has {len(span)} chars > {VERIFY_SPAN_MAX_CHARS}")
        manifest = self.load()
        if remote and manifest["backend"] != "nlm":
            raise ValueError("--remote needs the nlm backend (canon provision --backend nlm)")
        selected = packs or list(CANONICAL_PACKS)
        work_resolved = self.work_dir.resolve()
        local = []
        for pack in selected:
            for path in self._pack_files(manifest, pack):
                offset = _nfc(path.read_text(encoding="utf-8-sig")).find(span)
                if offset >= 0:
                    local.append({"pack": pack, "file": path.relative_to(work_resolved).as_posix(), "offset": offset})
        remote_result = None
        if remote:
            ids, manifest = self.resolve_source_ids(selected)
            remote_result = {}
            span_print = render_fingerprint(span)
            for pack, sid in zip(selected, ids):
                content = _payload(self.transport.call("source_content", source_id=sid))
                body = content.get("content", "") if isinstance(content, dict) else ""
                remote_result[pack] = bool(span_print) and span_print in render_fingerprint(body)
        verdict = "exact_match" if local and (remote_result is None or any(remote_result.values())) else "not_found"
        return {"ok": verdict == "exact_match", "span_chars": len(span), "local_matches": local,
                "remote": remote_result, "verdict": verdict}

    # retire-cleanup
    def retire_cleanup(self, confirm: bool = False) -> dict:
        manifest = self.load()
        plan = [(pack, old) for pack, entry in manifest["packs"].items() for old in entry.get("retired") or []
                if old.get("status") in ("retired", "rejected") and old.get("source_id")]
        listing = [{"pack": pack, "source_id": old["source_id"], "rev": old.get("rev"), "status": old.get("status")}
                   for pack, old in plan]
        if not plan:
            return {"ok": True, "deleted": []}
        if not confirm:
            raise PermissionError(json.dumps({"approval_required": True, "would_delete": listing}, ensure_ascii=False))
        deleted_at = _now_kst()
        for _, old in plan:
            self.transport.call("source_delete", source_id=old["source_id"])
            old.update(status="deleted", deleted_at=deleted_at, delete_approved=True)
        self.save(manifest)
        return {"ok": True, "deleted": listing}

    # studio-export
    def studio_export(self, artifact: str, packs: list[str] | None = None, spoiler_safe: bool = False,
                      confirm: bool = False, prompt: str | None = None, title: str | None = None) -> dict:
        if artifact not in STUDIO_ARTIFACTS:
            raise ValueError(f"supported artifacts: {STUDIO_ARTIFACTS}")
        if artifact == "reader_briefing" and not spoiler_safe:
            raise PermissionError("reader_briefing requires --spoiler-safe")
        if not confirm:
            raise PermissionError("creating a Studio artifact needs the --confirm approval gate")
        manifest = self.load()
        if manifest["backend"] != "nlm":
            raise ValueError("studio export needs the nlm backend (canon provision --backend nlm)")
        requested = packs or [p for p in CANONICAL_PACKS if (manifest["packs"].get(p, {}).get("active") or {})
                              .get("source_id")]
        allowed = READER_BRIEFING_PACKS if artifact == "reader_briefing" else SPOILER_SAFE_PACKS
        included = [p for p in requested if p in allowed] if spoiler_safe else list(requested)
        excluded = [p for p in requested if p not in included]
        if not included:
            raise ValueError("no packs remain after the spoiler filter")
        ids, manifest = self.resolve_source_ids(included)
        result = self.transport.call("studio_create", artifact=artifact, notebook_id=manifest["notebook_id"],
                                     source_ids=ids, prompt=prompt, title=title)
        return {"ok": True, "artifact": artifact, "spoiler_safe": spoiler_safe, "included_packs": included,
                "excluded_packs": excluded, "source_ids": ids, "result": _payload(result)}


def _packs(value: str | None) -> list[str] | None:
    return [p.strip() for p in value.split(",") if p.strip()] if value else None


def _text_arg(inline: str | None, path: str | None) -> str:
    return inline if inline is not None else Path(path).read_text(encoding="utf-8-sig")


def _run_command(args) -> dict:
    vault = CanonVault(args.work_dir, nlm_exe=args.nlm_exe)
    command = args.command
    if command == "provision":
        return vault.provision(args.slug, args.title, backend=args.backend)
    if command == "sync":
        return vault.sync(_packs(args.packs), args.git_sha)
    if command == "query":
        return vault.query(_text_arg(args.question, args.question_file), _packs(args.packs), args.keep_cited_text,
                           limit=args.limit)
    if command == "verify-span":
        return vault.verify_span(_text_arg(args.span, args.span_file), _packs(args.packs), args.remote)
    if command == "retire-cleanup":
        return vault.retire_cleanup(args.confirm)
    return vault.studio_export(args.artifact, _packs(args.packs), args.spoiler_safe, args.confirm, args.prompt,
                               args.title)


def _cmd(args) -> int:
    try:
        result, code = _run_command(args), None
    except PermissionError as exc:
        result, code = {"ok": False, "permission": str(exc)}, 2
    except (ValueError, OSError) as exc:
        result, code = {"ok": False, "errors": [str(exc)]}, 2
    except RuntimeError as exc:
        result, code = {"ok": False, "errors": [str(exc)]}, 1
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.report:
        core_io.atomic_write_text(args.report, text + "\n")
    print(text)
    if code is not None:
        return code
    return 0 if result.get("ok", True) else 1


def register(cli) -> None:
    group = cli.group("canon", "Canon Vault: eight canonical packs as local Markdown, optional NotebookLM mirror")

    def add(name: str, help_text: str):
        parser = group.add_parser(name, help=help_text, description=help_text)
        parser.add_argument("--work-dir", required=True, type=Path, help="work folder holding canon_packs/")
        parser.add_argument("--nlm-exe", "--nlm-bin", dest="nlm_exe",
                            help="nlm executable (default: $NLM_EXE > rig nlm.exe > nlm on PATH)")
        parser.add_argument("--report", type=Path, help="also write the JSON report to this file")
        parser.set_defaults(func=_cmd)
        return parser

    p = add("provision", "create the vault manifest and pack files; --backend nlm adds a private notebook")
    p.add_argument("--slug", required=True)
    p.add_argument("--title")
    p.add_argument("--backend", choices=BACKENDS, default=DEFAULT_BACKEND)
    p = add("sync", "pin a new revision of every changed pack (uploads it with the nlm backend)")
    p.add_argument("--packs", help="comma-separated pack ids (default: all eight)")
    p.add_argument("--git-sha")
    p = add("query", "answer a question from named packs (local search, or NotebookLM with the nlm backend)")
    p.add_argument("--packs", required=True)
    q = p.add_mutually_exclusive_group(required=True)
    q.add_argument("--question")
    q.add_argument("--question-file")
    p.add_argument("--keep-cited-text", action="store_true")
    p.add_argument("--limit", type=int, default=LOCAL_QUERY_LIMIT, help="local backend: lines returned")
    p = add("verify-span", "check that an exact quote exists in the pack files (--remote also in NotebookLM)")
    p.add_argument("--packs")
    s = p.add_mutually_exclusive_group(required=True)
    s.add_argument("--span")
    s.add_argument("--span-file")
    p.add_argument("--remote", action="store_true")
    p = add("retire-cleanup", "delete retired or rejected NotebookLM sources (needs --confirm)")
    p.add_argument("--confirm", action="store_true")
    p = add("studio-export", "create a NotebookLM Studio artifact from active packs (needs --confirm)")
    p.add_argument("--artifact", required=True, choices=STUDIO_ARTIFACTS)
    p.add_argument("--packs")
    p.add_argument("--spoiler-safe", action="store_true")
    p.add_argument("--confirm", action="store_true")
    p.add_argument("--prompt")
    p.add_argument("--title")
