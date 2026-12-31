"""Linear novel Markdown from approved ledger prose or from scene-card order plus manuscript files.

Scene order comes from ``scene_cards.json`` (``chapters[].scene_ids`` when present, else ``scenes[]``). A ledger prose
object belongs to the scene whose id equals its ``beat_id``. Scenes scoped ``crack_only`` never enter the novel.
Marker comments are removed; ``sequel`` and ``novel_only`` content stays because it is novel text.
"""
from __future__ import annotations

import json
from pathlib import Path
import re

from misen import core_io
from misen import project_state
from misen import prose_lint as pl

NOVEL_EXCLUDED_SCOPES = frozenset({"crack_only"})
SCENE_BREAK = "* * *"
BLANK_RUN_RE = re.compile(r"\n{3,}")


class LedgerMismatch(ValueError):
    """An approved ledger object no longer matches its recorded hash."""


def _resolve_object_path(project: Path, raw_path: str | Path) -> Path:
    base = project.resolve()
    p = Path(raw_path)
    rel: Path | str = p.resolve().relative_to(base) if p.is_absolute() and p.resolve().is_relative_to(base) else raw_path
    return core_io.safe_resolve_under(base, rel, "object_path")


def approved_scene_texts(project_dir: Path) -> dict[str, dict]:
    """Approved prose per beat id, read through ``misen.project_state.approved_objects`` and checked against its sha256."""
    project = Path(project_dir).resolve()
    texts: dict[str, dict] = {}
    for entry in project_state.approved_objects(project):
        if entry.get("kind") != "prose":
            continue
        path = _resolve_object_path(project, entry["object_path"])
        digest = core_io.sha256_file(path)
        if digest != entry.get("sha256"):
            raise LedgerMismatch(f"{entry.get('beat_id')}: 승인 객체 해시 불일치 ({path.name})")
        texts[str(entry["beat_id"])] = {"text": path.read_text(encoding="utf-8-sig"), "sha256": digest, "source": "ledger"}
    return texts


def split_manuscript(text: str) -> dict[str, str]:
    """Split a manuscript on ``<!-- scene: ID -->`` markers; text before the first marker is ignored."""
    parts: dict[str, list[str]] = {}
    current: str | None = None
    for line in pl.nfc(text).splitlines():
        marks = pl.SCENE_MARK_RE.findall(line)
        if marks:
            current = marks[-1]
            parts.setdefault(current, [])
            continue
        if current is not None:
            parts[current].append(line)
    return {sid: "\n".join(lines) for sid, lines in parts.items()}


def file_scene_texts(scenes_dir: str | None, manuscripts: list[str] | None, scene_ids: list[str]) -> dict[str, dict]:
    texts: dict[str, dict] = {}
    for manuscript in manuscripts or []:
        raw = Path(manuscript).read_text(encoding="utf-8-sig")
        for sid, body in split_manuscript(raw).items():
            texts[sid] = {"text": body, "sha256": core_io.sha256_bytes(body.encode("utf-8")),
                          "source": Path(manuscript).name}
    if scenes_dir:
        root = Path(scenes_dir)
        if not root.is_dir():
            raise ValueError(f"장면 폴더 없음: {root}")
        for sid in scene_ids:
            path = root / f"{sid}.md"
            if path.is_file():
                texts[sid] = {"text": path.read_text(encoding="utf-8-sig"), "sha256": core_io.sha256_file(path),
                              "source": path.name}
    return texts


def scene_order(cards: dict) -> tuple[list[tuple[str | None, list[str]]], list[str]]:
    """``[(chapter_title, [scene_id, ...]), ...]`` and the excluded scene ids."""
    scenes = pl.cards_scenes(cards)
    excluded = [str(s.get("id")) for s in scenes if s.get("scope") in NOVEL_EXCLUDED_SCOPES]
    known = [str(s.get("id")) for s in scenes if s.get("id") and str(s.get("id")) not in excluded]
    chapters = [c for c in pl._as_list(cards.get("chapters")) if isinstance(c, dict)]
    if not chapters:
        return [(None, known)], excluded
    order = []
    for chapter in chapters:
        members = [str(s) for s in pl._as_list(chapter.get("scene_ids")) if str(s) in known]
        order.append((str(chapter.get("title") or chapter.get("id") or ""), members))
    return order, excluded


def ordered_scene_ids(cards: dict) -> list[str]:
    return [sid for _, members in scene_order(cards)[0] for sid in members]


def clean_scene(text: str) -> str:
    body = pl.HTML_COMMENT_RE.sub("", pl.nfc(text))
    return BLANK_RUN_RE.sub("\n\n", body).strip()


def compile_novel(cards: dict, texts: dict[str, dict], title: str | None = None,
                  label: str = "novel") -> tuple[dict, str | None]:
    """Assemble the manuscript. Returns (report, markdown); markdown is None while any scene is missing."""
    order, excluded = scene_order(cards)
    missing = [sid for _, ids in order for sid in ids if sid not in texts]
    rows = [{"id": sid, "source": texts[sid]["source"], "sha256": texts[sid]["sha256"],
             "chars": len(clean_scene(texts[sid]["text"]))} for _, ids in order for sid in ids if sid in texts]
    report = {"ok": not missing, "subcommand": "novel-compile", "label": label, "scenes": rows, "missing": missing,
              "excluded": excluded, "chapters": sum(1 for name, _ in order if name is not None), "errors": []}
    if missing:
        report["errors"].append(f"승인·원고가 없는 장면: {', '.join(missing)}")
        return report, None
    heading = title or str(cards.get("title") or "").strip()
    blocks = [f"# {heading}"] if heading else []
    for name, ids in order:
        if name is not None:
            blocks.append(f"## {name}")
        blocks.append(f"\n\n{SCENE_BREAK}\n\n".join(clean_scene(texts[sid]["text"]) for sid in ids))
    markdown = "\n\n".join(b for b in blocks if b) + "\n"
    report["chars"] = len(re.sub(r"\s", "", markdown))
    return report, markdown


def _cmd_compile(args) -> int:
    try:
        cards = pl.load_json(args.cards)
        if args.project:
            texts = approved_scene_texts(Path(args.project))
        elif args.scenes_dir or args.manuscript:
            texts = file_scene_texts(args.scenes_dir, args.manuscript, ordered_scene_ids(cards))
        else:
            raise ValueError("--project 또는 --scenes-dir/--manuscript가 필요합니다.")
    except LedgerMismatch as exc:
        print(json.dumps({"ok": False, "errors": [str(exc)]}, ensure_ascii=False))
        return 1
    except pl.INPUT_ERRORS as exc:
        return pl.input_error(exc)
    report, markdown = compile_novel(cards, texts, args.title, Path(args.out).name)
    if markdown is not None:
        target = Path(args.out)
        core_io.atomic_write_text(target, markdown)
        report["written"] = str(target)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 3


def build_release(objects: list[dict], project_dir: Path | str, out_dir: Path | str) -> dict:
    """Compile ``release/novel/novel.md`` from approved prose objects in scene-card order."""
    project, out = Path(project_dir).resolve(), Path(out_dir)
    cards_path = project / "scene_cards.json"
    if not cards_path.is_file():
        return {"ok": False, "errors": ["scene_cards.json is missing from the project folder"]}
    cards = pl.load_json(cards_path)
    texts = {}
    for entry in objects:
        if entry.get("kind") != "prose":
            continue
        path = _resolve_object_path(project, entry["object_path"])
        if core_io.sha256_file(path) != entry["sha256"]:
            return {"ok": False, "errors": [f"{entry['beat_id']}: approved object hash mismatch"]}
        texts[str(entry["beat_id"])] = {"text": path.read_text(encoding="utf-8-sig"),
                                        "sha256": entry["sha256"], "source": "ledger"}
    report, markdown = compile_novel(cards, texts, None, "novel.md")
    if markdown is not None:
        core_io.atomic_write_text(out / "novel.md", markdown)
    return report


def register(cli) -> None:
    group = cli.group("novel", "Linear novel manuscript from approved scenes")
    p = group.add_parser("compile", help="scene_cards 순서로 승인 원고를 묶어 Markdown 소설을 만든다")
    p.add_argument("--cards", required=True, help="scene_cards.json (장면·챕터 순서)")
    p.add_argument("--project", help="원장이 있는 프로젝트 폴더(승인된 prose 객체만 읽는다)")
    p.add_argument("--scenes-dir", help="<scene_id>.md 원고 폴더")
    p.add_argument("--manuscript", action="append", help="<!-- scene: ID --> 표지가 있는 원고 파일(반복 가능)")
    p.add_argument("--title", help="책 제목(기본: scene_cards.title)")
    p.add_argument("--out", required=True, help="쓸 Markdown 경로")
    p.set_defaults(func=_cmd_compile)
