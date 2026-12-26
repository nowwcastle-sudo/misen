"""Direct-to-Crack workflow parser, interlocking-beat validator, and hook title tournament audit.

Reads the three-file ``crack_direct`` source pack (``RULES.md``, ``CHARACTERS.md``, ``SETTING_DICT.md``) plus
``crack_package.json`` (or an in-memory spec dict), emits a minimal ``scene_cards/1``-compatible IR with
``mode="crack_direct"``, and delegates validation and ``work_spec/1`` export straight to ``misen.targets.crack``.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable

from misen import prose_lint as pl
from misen.targets import crack as crackmod

REQUIRED_WORK_FILES = ("RULES.md", "CHARACTERS.md", "SETTING_DICT.md")
REQUIRED_SETTING_SECTIONS = (
    "address_rules",
    "relationship_milestones",
    "modern_landmarks",
    "asymmetric_secrets",
    "present_cast",
)
VALID_NARRATIVE_STRUCTURES = frozenset({
    "story_circle_8",
    "save_the_cat_15",
    "pixar_22",
    "heros_journey_12",
    "three_act",
    "freytag",
})
VALID_COMMERCIAL_ARCHETYPES = frozenset({
    "target_desire",
    "dopamine_snack",
    "snack_entry_target_core",
})

SETTING_SECTION_KEYS: dict[str, str] = {
    "addressrules": "address_rules",
    "호칭": "address_rules",
    "호칭규칙": "address_rules",
    "호칭존댓말": "address_rules",
    "relationshipmilestones": "relationship_milestones",
    "관계단계": "relationship_milestones",
    "관계마일스톤": "relationship_milestones",
    "호감도단계": "relationship_milestones",
    "modernlandmarks": "modern_landmarks",
    "현대공간": "modern_landmarks",
    "현대랜드마크": "modern_landmarks",
    "랜드마크": "modern_landmarks",
    "공간": "modern_landmarks",
    "장소": "modern_landmarks",
    "asymmetricsecrets": "asymmetric_secrets",
    "비대칭비밀": "asymmetric_secrets",
    "비밀": "asymmetric_secrets",
    "presentcast": "present_cast",
    "등장제약": "present_cast",
    "현장인물": "present_cast",
    "재실인물": "present_cast",
    "장면별인물": "present_cast",
}

HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*$")
BULLET_KV_RE = re.compile(r"^[-*+]\s+\*\*?([^*:\n]+?)\*\*?\s*:\s*(.+?)\s*$|^[-*+]\s+([^:\n]+?)\s*:\s*(.+?)\s*$")
BULLET_ITEM_RE = re.compile(r"^[-*+]\s+(.+?)\s*$")
TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$")
HOOK_CONCRETE_RE = re.compile(
    r"[0-9?!~]|"
    r"(?:팀장|과장|부장|대표|이사|사장|선배|후배|동기|상사|옆집|아랫집|윗집|룸메|동거|여사친|남사친|"
    r"사촌|형수|처제|누나|언니|변호사|의사|교수|강사|PD|셰프|작가|모델|배우|아이돌|사서|바리스타|"
    r"들켰|걸렸|잡혔|깨졌|망했|터졌|잘렸|파혼|이혼|퇴사|계약|월세|보증금|야근|회식|엘리베이터|비상계단|"
    r"옥상|편의점|원룸|오피스텔|결혼식|소개팅|맞선|잠적|고백|거절|동업|합숙|차단|연락|알바|신입|전남친|전여친)"
)


def _norm_key(text: str) -> str:
    return re.sub(r"[\s·\-_/()]+", "", pl.nfc(text)).casefold()


def _norm_text(text: str) -> str:
    return " ".join(pl.nfc(text).casefold().split())


def _split_csv(value: str) -> list[str]:
    return [part.strip() for part in re.split(r"[,;/]", value) if part.strip()]


def _parse_bool(value: str | bool | None) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().casefold() in {"true", "yes", "y", "1", "예", "참", "클라이맥스"}


def _parse_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def parse_markdown_sections(text: str) -> list[dict[str, Any]]:
    """Deterministically parse markdown headings, bullet key-values, bullet items, and tables."""
    sections: list[dict[str, Any]] = []
    current: dict[str, Any] = {
        "level": 0,
        "heading": "",
        "key": "",
        "kv": {},
        "bullets": [],
        "tables": [],
        "raw_lines": [],
    }
    lines = pl.nfc(text or "").splitlines()
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        heading = HEADING_RE.match(line)
        if heading:
            if current["heading"] or current["kv"] or current["bullets"] or current["tables"] or current["raw_lines"]:
                sections.append(current)
            title = heading.group(2).strip()
            current = {
                "level": len(heading.group(1)),
                "heading": title,
                "key": _norm_key(title),
                "kv": {},
                "bullets": [],
                "tables": [],
                "raw_lines": [],
            }
            idx += 1
            continue
        stripped = line.strip()
        if not stripped:
            idx += 1
            continue
        if "|" in stripped and idx + 1 < len(lines) and TABLE_SEP_RE.match(lines[idx + 1]):
            headers = [_norm_key(cell) for cell in _parse_table_row(stripped)]
            raw_headers = _parse_table_row(stripped)
            idx += 2
            rows: list[dict[str, str]] = []
            while idx < len(lines) and "|" in lines[idx] and lines[idx].strip():
                values = _parse_table_row(lines[idx])
                row = {
                    (headers[col] or f"col{col}"): values[col] if col < len(values) else ""
                    for col in range(len(raw_headers))
                }
                rows.append(row)
                idx += 1
            if rows:
                current["tables"].append({"headers": headers, "rows": rows})
            continue
        kv = BULLET_KV_RE.match(stripped)
        if kv:
            raw_k = (kv.group(1) or kv.group(3) or "").strip()
            raw_v = (kv.group(2) or kv.group(4) or "").strip()
            current["kv"][_norm_key(raw_k)] = raw_v
            current["bullets"].append(f"{raw_k}: {raw_v}")
            idx += 1
            continue
        bullet = BULLET_ITEM_RE.match(stripped)
        if bullet:
            current["bullets"].append(bullet.group(1).strip())
            idx += 1
            continue
        current["raw_lines"].append(stripped)
        idx += 1
    if current["heading"] or current["kv"] or current["bullets"] or current["tables"] or current["raw_lines"]:
        sections.append(current)
    return sections


def _section_has_content(section: dict[str, Any]) -> bool:
    return bool(section.get("kv") or section.get("bullets") or section.get("tables") or section.get("raw_lines"))


def parse_setting_dict(text: str) -> dict[str, Any]:
    """Parse and validate modern ``SETTING_DICT.md`` sections."""
    sections = parse_markdown_sections(text)
    found: dict[str, list[dict[str, Any]]] = {}
    for section in sections:
        canonical = SETTING_SECTION_KEYS.get(section["key"])
        if canonical is None:
            for alias_key, target_key in SETTING_SECTION_KEYS.items():
                if alias_key and alias_key in section["key"]:
                    canonical = target_key
                    break
        if canonical:
            found.setdefault(canonical, []).append(section)
    missing: list[str] = []
    empty: list[str] = []
    summary: dict[str, dict[str, Any]] = {}
    for name in REQUIRED_SETTING_SECTIONS:
        matches = found.get(name, [])
        if not matches:
            missing.append(name)
            continue
        non_empty = [sec for sec in matches if _section_has_content(sec)]
        if not non_empty:
            empty.append(name)
        summary[name] = {
            "heading": matches[0]["heading"],
            "entries": sum(len(s["bullets"]) + sum(len(t["rows"]) for t in s["tables"]) + len(s["raw_lines"])
                           for s in matches),
            "kv": {k: v for s in matches for k, v in s["kv"].items()},
            "bullets": [b for s in matches for b in s["bullets"]],
            "rows": [r for s in matches for t in s["tables"] for r in t["rows"]],
        }
    return {
        "ok": not missing and not empty,
        "missing_sections": missing,
        "empty_sections": empty,
        "sections": summary,
    }


def _row_get(row: dict[str, str], *keys: str) -> str:
    for key in keys:
        norm = _norm_key(key)
        if norm in row and row[norm].strip():
            return row[norm].strip()
    return ""


def parse_characters(text: str) -> list[dict[str, Any]]:
    """Extract deterministic cast entries from ``CHARACTERS.md``."""
    sections = parse_markdown_sections(text)
    cast: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    def add_char(cid: str, name: str, **extra: Any) -> None:
        clean_name = name.strip()
        clean_id = (cid or clean_name).strip()
        if not clean_name or clean_id in seen_ids:
            return
        seen_ids.add(clean_id)
        entry: dict[str, Any] = {"id": clean_id, "name": clean_name}
        for key, value in extra.items():
            if value:
                entry[key] = value
        cast.append(entry)

    for section in sections:
        for table in section["tables"]:
            for row in table["rows"]:
                name = _row_get(row, "name", "이름", "인물", "character")
                cid = _row_get(row, "id", "코드", "식별자") or name
                aliases = _split_csv(_row_get(row, "aliases", "별칭", "호칭"))
                role = _row_get(row, "role", "역할", "관계")
                register = _row_get(row, "speech_register", "말투", "화법")
                add_char(cid, name, aliases=aliases, role=role, speech_register=register)
        kv = section["kv"]
        if section["level"] >= 2 and (_norm_key("name") in kv or _norm_key("이름") in kv or _norm_key("id") in kv
                                      or _norm_key("역할") in kv or _norm_key("role") in kv
                                      or _norm_key("말투") in kv or _norm_key("speech_register") in kv):
            name = kv.get("name") or kv.get("이름") or section["heading"]
            cid = kv.get("id") or kv.get("코드") or f"C{len(cast) + 1}"
            aliases = _split_csv(kv.get("aliases") or kv.get("별칭") or "")
            role = kv.get("role") or kv.get("역할") or ""
            register = kv.get("speechregister") or kv.get("말투") or ""
            add_char(cid, name, aliases=aliases, role=role, speech_register=register)
    if not cast:
        for section in sections:
            for item in section["bullets"]:
                if ":" in item:
                    left, right = item.split(":", 1)
                    if left.strip() and right.strip():
                        add_char(f"C{len(cast) + 1}", left.strip(), role=right.strip())
    return cast


def _parse_beats_from_sections(sections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    beats: list[dict[str, Any]] = []
    for section in sections:
        sec_key = section["key"]
        is_beat_container = any(tok in sec_key for tok in ("beat", "scene", "비트", "장면", "사건연쇄", "시퀀스"))
        if is_beat_container:
            for table in section["tables"]:
                for idx, row in enumerate(table["rows"], 1):
                    sid = _row_get(row, "id", "scene_id", "beat_id", "장면", "비트") or f"B{idx:02d}"
                    present = _split_csv(_row_get(row, "present_cast", "등장인물", "현장인물", "재실인물", "cast"))
                    inciting = _row_get(row, "inciting_event", "trigger", "발단", "사건발단", "시작트리거")
                    resolution = _row_get(row, "resolution_trigger", "resolution", "해결", "해결트리거", "종료트리거")
                    interlock = _row_get(row, "interlocking_trigger", "연쇄트리거", "다음트리거")
                    goal = _row_get(row, "goal", "목표")
                    tokens = _split_csv(_row_get(row, "ledger_tokens", "토큰", "원장토큰"))
                    climax_raw = _row_get(row, "climax", "클라이맥스")
                    beat: dict[str, Any] = {"id": sid, "present_cast": present}
                    if inciting:
                        beat["inciting_event"] = inciting
                    if resolution:
                        beat["resolution_trigger"] = resolution
                    if interlock:
                        beat["interlocking_trigger"] = interlock
                    if goal:
                        beat["goal"] = goal
                    if tokens:
                        beat["ledger_tokens"] = tokens
                    if climax_raw:
                        beat["climax"] = _parse_bool(climax_raw)
                    beats.append(beat)
        if section["level"] >= 2 and (
            _norm_key("inciting_event") in section["kv"]
            or _norm_key("resolution_trigger") in section["kv"]
            or _norm_key("interlocking_trigger") in section["kv"]
            or _norm_key("present_cast") in section["kv"]
            or _norm_key("발단") in section["kv"]
            or _norm_key("해결트리거") in section["kv"]
        ):
            kv = section["kv"]
            sid = kv.get("id") or kv.get("sceneid") or kv.get("beatid") or section["heading"].split()[0]
            beat = {
                "id": sid.strip(),
                "present_cast": _split_csv(kv.get("presentcast") or kv.get("등장인물") or kv.get("현장인물") or ""),
            }
            for target_key, aliases in (
                ("inciting_event", ("incitingevent", "trigger", "발단", "사건발단")),
                ("resolution_trigger", ("resolutiontrigger", "resolution", "해결", "해결트리거")),
                ("interlocking_trigger", ("interlockingtrigger", "연쇄트리거", "다음트리거")),
                ("goal", ("goal", "목표")),
            ):
                for alias in aliases:
                    if kv.get(alias):
                        beat[target_key] = kv[alias]
                        break
            tokens_raw = kv.get("ledgertokens") or kv.get("원장토큰") or kv.get("토큰")
            if tokens_raw:
                beat["ledger_tokens"] = _split_csv(tokens_raw)
            if "climax" in kv or "클라이맥스" in kv:
                beat["climax"] = _parse_bool(kv.get("climax") or kv.get("클라이맥스"))
            beats.append(beat)
    return beats


def parse_rules(text: str) -> dict[str, Any]:
    """Extract rule metadata, optional narrative_structure, commercial_archetype, ledger_tokens, and beats."""
    sections = parse_markdown_sections(text)
    merged_kv: dict[str, str] = {}
    ledger_tokens: list[str] = []
    for section in sections:
        merged_kv.update(section["kv"])
        if any(tok in section["key"] for tok in ("ledgertoken", "원장토큰", "핵심토큰")):
            for item in section["bullets"]:
                if ":" not in item:
                    ledger_tokens.extend(_split_csv(item))
            for table in section["tables"]:
                for row in table["rows"]:
                    tok = _row_get(row, "token", "토큰", "키워드", "항목")
                    if tok:
                        ledger_tokens.append(tok)
    for key in ("ledgertokens", "원장토큰", "핵심토큰"):
        if merged_kv.get(key):
            ledger_tokens.extend(_split_csv(merged_kv[key]))
    ledger_tokens = list(dict.fromkeys(tok.strip() for tok in ledger_tokens if tok.strip()))
    narrative_structure = (merged_kv.get("narrativestructure") or merged_kv.get("서사구조") or "").strip() or None
    commercial_archetype = (merged_kv.get("commercialarchetype") or merged_kv.get("상업아키타입") or "").strip() or None
    beats = _parse_beats_from_sections(sections)
    errors: list[str] = []
    if narrative_structure is not None and narrative_structure not in VALID_NARRATIVE_STRUCTURES:
        errors.append(
            f"지원하지 않는 narrative_structure: {narrative_structure!r} "
            f"(허용: {', '.join(sorted(VALID_NARRATIVE_STRUCTURES))})."
        )
    if commercial_archetype is not None and commercial_archetype not in VALID_COMMERCIAL_ARCHETYPES:
        errors.append(
            f"지원하지 않는 commercial_archetype: {commercial_archetype!r} "
            f"(허용: {', '.join(sorted(VALID_COMMERCIAL_ARCHETYPES))})."
        )
    return {
        "ok": not errors,
        "errors": errors,
        "narrative_structure": narrative_structure,
        "commercial_archetype": commercial_archetype,
        "ledger_tokens": ledger_tokens,
        "beats": beats,
        "kv": merged_kv,
        "sections": sections,
    }


def _triggers_connect(prev_res: str, next_trigger: str) -> bool:
    left = _norm_text(prev_res)
    right = _norm_text(next_trigger)
    if not left or not right:
        return False
    if left == right:
        return True
    if min(len(left), len(right)) >= 4 and (left in right or right in left):
        return True
    left_tokens = {tok for tok in re.findall(r"[가-힣A-Za-z0-9]{2,}", left)}
    right_tokens = {tok for tok in re.findall(r"[가-힣A-Za-z0-9]{2,}", right)}
    if not left_tokens or not right_tokens:
        return False
    overlap = left_tokens & right_tokens
    return bool(overlap) and len(overlap) / min(len(left_tokens), len(right_tokens)) >= 0.5


def verify_interlocking_beats(scenes: list[dict[str, Any]]) -> dict[str, Any]:
    """Verify that beat ``i``'s resolution connects to beat ``i+1``'s inciting/interlocking trigger."""
    disconnected: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []
    if len(scenes) <= 1:
        return {"ok": True, "links": links, "disconnected": disconnected}
    for idx in range(len(scenes) - 1):
        curr = scenes[idx]
        nxt = scenes[idx + 1]
        from_id = str(curr.get("id") or f"B{idx + 1:02d}")
        to_id = str(nxt.get("id") or f"B{idx + 2:02d}")
        prev_res = str(curr.get("resolution_trigger") or curr.get("interlocking_trigger") or "").strip()
        next_trig = str(nxt.get("inciting_event") or nxt.get("interlocking_trigger") or "").strip()
        if not prev_res or not next_trig:
            disconnected.append({
                "from_scene": from_id,
                "to_scene": to_id,
                "resolution_trigger": prev_res,
                "next_trigger": next_trig,
                "reason": "missing_trigger",
            })
            continue
        connected = _triggers_connect(prev_res, next_trig)
        links.append({
            "from_scene": from_id,
            "to_scene": to_id,
            "resolution_trigger": prev_res,
            "next_trigger": next_trig,
            "connected": connected,
        })
        if not connected:
            disconnected.append({
                "from_scene": from_id,
                "to_scene": to_id,
                "resolution_trigger": prev_res,
                "next_trigger": next_trig,
                "reason": "disconnected_reset",
            })
    return {"ok": not disconnected, "links": links, "disconnected": disconnected}


def _normalize_beats(raw_beats: list[dict[str, Any]], fallback_cast: list[str]) -> list[dict[str, Any]]:
    scenes: list[dict[str, Any]] = []
    for idx, beat in enumerate(raw_beats, 1):
        if not isinstance(beat, dict):
            continue
        sid = str(beat.get("id") or f"B{idx:02d}").strip()
        present = beat.get("present_cast")
        if isinstance(present, str):
            present_list = _split_csv(present)
        elif isinstance(present, list):
            present_list = [str(name).strip() for name in present if str(name).strip()]
        else:
            present_list = list(fallback_cast)
        scene: dict[str, Any] = {"id": sid, "present_cast": present_list}
        for key in ("goal", "inciting_event", "resolution_trigger", "interlocking_trigger"):
            if isinstance(beat.get(key), str) and beat[key].strip():
                scene[key] = beat[key].strip()
        if "climax" in beat:
            scene["climax"] = bool(beat["climax"])
        if isinstance(beat.get("ledger_tokens"), list):
            scene["ledger_tokens"] = [str(tok).strip() for tok in beat["ledger_tokens"] if str(tok).strip()]
        scenes.append(scene)
    return scenes


def parse_direct_work_dir(work_dir: str | Path, crack_package: dict[str, Any] | None = None) -> dict[str, Any]:
    """Parse ``RULES.md``, ``CHARACTERS.md``, ``SETTING_DICT.md`` (+ crack package) into ``scene_cards/1`` IR."""
    root = Path(work_dir)
    missing_files = [name for name in REQUIRED_WORK_FILES if not (root / name).is_file()]
    if missing_files:
        raise ValueError(f"crack_direct 필수 파일 누락: {', '.join(missing_files)}")
    rules_text = (root / "RULES.md").read_text(encoding="utf-8-sig")
    chars_text = (root / "CHARACTERS.md").read_text(encoding="utf-8-sig")
    setting_text = (root / "SETTING_DICT.md").read_text(encoding="utf-8-sig")
    pkg = dict(crack_package) if isinstance(crack_package, dict) else {}
    if not pkg and (root / "crack_package.json").is_file():
        pkg = pl.load_json(root / "crack_package.json")

    rules = parse_rules(rules_text)
    cast = parse_characters(chars_text)
    settings = parse_setting_dict(setting_text)
    errors = list(rules["errors"])
    if not cast:
        errors.append("CHARACTERS.md: 최소 1명의 인물 항목(id/name)이 필요합니다.")
    if not settings["ok"]:
        if settings["missing_sections"]:
            errors.append("SETTING_DICT.md 필수 섹션 누락: " + ", ".join(settings["missing_sections"]))
        if settings["empty_sections"]:
            errors.append("SETTING_DICT.md 빈 섹션: " + ", ".join(settings["empty_sections"]))

    fallback_cast = [c["name"] for c in cast]
    raw_beats = rules["beats"] or list(pkg.get("beats") or pkg.get("scenes") or [])
    if not raw_beats:
        raw_beats = [{"id": "B01", "present_cast": fallback_cast}]
    scenes = _normalize_beats(raw_beats, fallback_cast)
    interlock = verify_interlocking_beats(scenes)
    if not interlock["ok"]:
        pairs = ", ".join(f"{d['from_scene']}->{d['to_scene']}({d['reason']})" for d in interlock["disconnected"])
        errors.append(f"비트 연쇄 단절: {pairs}")

    ledger_tokens = list(rules["ledger_tokens"])
    for tok in pkg.get("ledger_tokens") or []:
        if isinstance(tok, str) and tok.strip() and tok.strip() not in ledger_tokens:
            ledger_tokens.append(tok.strip())
    for scene in scenes:
        for tok in scene.get("ledger_tokens") or []:
            if tok not in ledger_tokens:
                ledger_tokens.append(tok)

    cards: dict[str, Any] = {
        "schema": "scene_cards/1",
        "mode": "crack_direct",
        "cast": cast,
        "ledger_tokens": ledger_tokens,
        "scenes": scenes,
    }
    if rules["narrative_structure"]:
        cards["narrative_structure"] = rules["narrative_structure"]

    return {
        "ok": not errors,
        "errors": errors,
        "cards": cards,
        "crack_package": pkg,
        "rules": {
            "narrative_structure": rules["narrative_structure"],
            "commercial_archetype": rules["commercial_archetype"],
            "ledger_tokens": ledger_tokens,
        },
        "settings": settings,
        "interlocking": interlock,
    }


def compile_direct(work_dir: str | Path, crack_package: dict[str, Any] | None = None, *,
                   profile: dict[str, Any] | None = None, thresholds: dict[str, Any] | None = None,
                   strict: bool = False, compat_v5: bool = False) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Parse a ``crack_direct`` directory and reuse ``crack.export_work_spec`` (no second compiler)."""
    profile = profile or crackmod.load_platform_profile()
    parsed = parse_direct_work_dir(work_dir, crack_package)
    if not parsed["ok"]:
        return {
            "ok": False,
            "subcommand": "compile-direct",
            "errors": parsed["errors"],
            "warnings": [],
            "settings": parsed["settings"],
            "interlocking": parsed["interlocking"],
            "rules": parsed["rules"],
            "cards": parsed["cards"],
        }, None
    report, spec = crackmod.export_work_spec(
        parsed["cards"],
        parsed["crack_package"],
        novel_text=None,
        layouts={},
        layout_checked=False,
        profile=profile,
        thresholds=thresholds,
        label=Path(work_dir).name,
        strict=strict,
        compat_v5=compat_v5,
    )
    combined = {
        **report,
        "subcommand": "compile-direct",
        "errors": list(report.get("s1_issues") or []),
        "settings": parsed["settings"],
        "interlocking": parsed["interlocking"],
        "rules": parsed["rules"],
        "cards": parsed["cards"],
    }
    return combined, spec


def _hook_score(title: str, head_chars: int, issues: list[str]) -> int:
    head = title[:head_chars]
    score = 0
    if HOOK_CONCRETE_RE.search(head):
        score += 2
    elif HOOK_CONCRETE_RE.search(title):
        score += 1
    if any(ch in title for ch in "?!~"):
        score += 1
    if not issues:
        score += 2
    return score


def audit_title_tournament(candidates: Iterable[str], target: str = "남성향",
                           profile: dict[str, Any] | None = None,
                           extra_ban_list: Iterable[str] = (),
                           *, min_candidates: int | None = None) -> dict[str, Any]:
    """Audit a title-tournament candidate pool against platform length, charset, abstract-stem, and hook rules."""
    profile = profile or crackmod.load_platform_profile()
    ops = profile.get("ops_gates") or {}
    title_gate = ops.get("front_door_title") or {}
    tourney = ops.get("hook_tournament") or {}

    pool_min = int(tourney.get("candidate_pool_min", 30)) if min_candidates is None else int(min_candidates)
    male_max = int(title_gate.get("male_sim_max_chars", 15))
    female_min = int(title_gate.get("female_min_chars", 6))
    female_max = int(title_gate.get("female_max_chars", 20))
    head_chars = int(title_gate.get("hook_head_chars", 10))
    allowed_punct = str(title_gate.get("allowed_punctuation", ":·-()?!,~'"))
    escaped = "".join("\\" + ch if ch in r"\]-^" else ch for ch in allowed_punct)
    charset_re = re.compile(rf"[가-힣A-Za-z0-9\s{escaped}]+")
    abstract_stems = [str(stem).strip() for stem in tourney.get("abstract_title_stems") or [] if str(stem).strip()]
    bans = [str(term).strip() for term in extra_ban_list if str(term).strip()]

    raw = [str(item).strip() for item in candidates if str(item).strip()]
    unique = list(dict.fromkeys(raw))
    errors: list[str] = []
    warnings: list[str] = []
    is_male = str(target).strip() in {"male", "남성향"}

    if len(unique) < pool_min:
        errors.append(f"후보 제목 수 부족 ({len(unique)}/{pool_min}개 이상 필요).")

    rows: list[dict[str, Any]] = []
    abstract_hits_total = 0
    for title in unique:
        u16 = crackmod.utf16_len(title)
        issues: list[str] = []
        if is_male:
            if u16 > male_max:
                issues.append(f"length_over_male_cap({u16}>{male_max})")
        else:
            if u16 < female_min:
                issues.append(f"length_under_female_min({u16}<{female_min})")
            elif u16 > female_max:
                issues.append(f"length_over_female_cap({u16}>{female_max})")
        if not charset_re.fullmatch(title):
            issues.append("disallowed_punctuation")
        matched_stems = [stem for stem in abstract_stems if stem in title]
        if matched_stems:
            abstract_hits_total += 1
            issues.append("abstract_stem:" + ",".join(matched_stems))
        matched_bans = [term for term in bans if term.casefold() in title.casefold()]
        if matched_bans:
            issues.append("banned_term:" + ",".join(matched_bans))
        hook_hit = bool(HOOK_CONCRETE_RE.search(title[:head_chars]))
        if not hook_hit:
            issues.append("weak_head_hook")
        passed = not any(
            not issue.startswith("weak_head_hook") for issue in issues
        )
        rows.append({
            "title": title,
            "utf16_len": u16,
            "abstract_stems": matched_stems,
            "banned_terms": matched_bans,
            "head_hook": hook_hit,
            "hook_score": _hook_score(title, head_chars, issues),
            "issues": issues,
            "passed": passed,
        })

    passing = [row for row in rows if row["passed"]]
    recommended = [
        row["title"]
        for row in sorted(passing, key=lambda r: (-r["hook_score"], -int(r["head_hook"]), r["utf16_len"], r["title"]))[:5]
    ]
    if not passing:
        errors.append("규격을 통과한 후보 제목이 없습니다.")
    elif not any(row["head_hook"] for row in passing):
        warnings.append(f"통과 후보 중 앞 {head_chars}자 구체 훅 신호가 있는 제목이 없습니다.")
    if abstract_hits_total:
        warnings.append(f"추상 어근 포함 후보 {abstract_hits_total}건 제외 권장.")
    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "target": target,
            "raw_count": len(raw),
            "unique_count": len(unique),
            "min_candidates": pool_min,
            "passed_count": len(passing),
            "abstract_stem_hits": abstract_hits_total,
            "head_hook_count": sum(1 for row in passing if row["head_hook"]),
            "male_sim_max_chars": male_max,
            "female_min_chars": female_min,
            "female_max_chars": female_max,
            "allowed_punctuation": allowed_punct,
        },
        "recommended": recommended,
        "candidates": rows,
    }


def load_titles_input(titles_file: str | Path | None = None, spec_path: str | Path | None = None) -> tuple[list[str], str]:
    """Load candidate titles and inferred target from a text/JSON titles file or a spec/package JSON."""
    titles: list[str] = []
    target = "남성향"
    if spec_path:
        data = pl.load_json(spec_path)
        front = data.get("front_door") if isinstance(data.get("front_door"), dict) else {}
        if front.get("target"):
            target = str(front["target"])
        for bucket in (front.get("title_candidates"), data.get("title_candidates")):
            if isinstance(bucket, list):
                titles.extend(str(item) for item in bucket if str(item).strip())
        if not titles and front.get("title"):
            titles.append(str(front["title"]))
    if titles_file:
        path = Path(titles_file)
        raw = path.read_text(encoding="utf-8-sig")
        if path.suffix.lower() == ".json":
            data = json.loads(raw)
            if isinstance(data, list):
                titles.extend(str(item) for item in data if str(item).strip())
            elif isinstance(data, dict):
                if data.get("target"):
                    target = str(data["target"])
                for key in ("titles", "candidates"):
                    if isinstance(data.get(key), list):
                        titles.extend(str(item) for item in data[key] if str(item).strip())
            else:
                raise ValueError(f"{path}: JSON 배열 또는 객체가 필요합니다.")
        else:
            for line in raw.splitlines():
                stripped = line.strip()
                if stripped and not stripped.startswith("#"):
                    titles.append(re.sub(r"^(?:[-*+]\s+|\d+[.)]\s+)", "", stripped))
    return titles, target
