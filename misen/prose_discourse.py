"""Korean discourse-level prose diagnostics (stdlib only).

Three checks registered under ``misen.prose_lint``:
  - ``focal_subject_dispersion``: Tier-3 CAL WARN when 4+ distinct non-somatic, non-prop subjects share
    sentence-initial topic/subject slots (은/는/이/가) with max_share < 0.34 over >= 6 explicit subject sentences.
    Korean pro-drop sentences, somatic nouns, and declared props are exempt.
  - ``paragraph_cadence_uniformity``: Tier-3 CAL WARN when 5+ consecutive narration paragraphs have
    UTF-8 byte-length CV < 0.14.
  - ``present_cast_dialogue_leak``: verifies attributed dialogue speakers against a scene's declared
    ``present_cast`` (plus alias map) outside flashback markers. HARD when ``present_cast`` is locked,
    CAL WARN otherwise. Narration mentions and rumors are not flagged.
"""
from __future__ import annotations

from collections import Counter
import re
import statistics
import unicodedata
from typing import Any, Callable, Iterable

# Somatic nouns exempt from focal-subject dispersion (body-part anchoring is normal single-POV craft).
SOMATIC_SUBJECT_NOUNS: frozenset[str] = frozenset({
    "손", "눈", "시선", "목소리", "숨", "호흡", "어깨", "심장", "손끝", "발걸음",
    "입술", "얼굴", "턱", "고개", "등", "발", "손목", "가슴",
    "손가락", "손바닥", "손등", "손톱", "주먹", "목덜미", "목울대", "목구멍",
    "입꼬리", "입안", "혀", "어금니", "눈꺼풀", "눈썹", "눈가", "눈동자", "눈시울",
    "이마", "뺨", "귓불", "귀", "콧등", "코끝", "명치", "무릎", "다리", "발끝",
    "발목", "발등", "등줄기", "허리", "팔꿈치", "팔", "핏줄", "맥박", "땀",
    "머리칼", "머리카락", "숨결", "한숨",
})

# Sentence-initial adverbs that end in -이/-히 and are not grammatical subjects.
ADVERB_SURFACES: frozenset[str] = frozenset({
    "같이", "없이", "많이", "높이", "깊이", "멀리", "가까이", "빨리", "천천히",
    "조용히", "가만히", "살며시", "묵묵히", "은근히", "슬며시", "멍하니", "특히",
    "간단히", "분명히", "솔직히", "굳이", "이미", "차라리", "도저히", "영원히",
    "서서히", "꾸준히", "유난히", "나란히", "깨끗이", "오롯이", "가득히", "힘없이",
    "말없이", "소리없이", "변함없이", "다름없이",
})

# Demonstratives, pronouns, temporal/abstract nouns that do not name a distinct focal entity.
STOP_SUBJECT_STEMS: frozenset[str] = frozenset({
    "그녀", "그것", "이것", "저것", "여기", "거기", "저기", "어디", "누구", "무엇",
    "아무", "모두", "모든", "오늘", "내일", "어제", "지금", "그때", "이때", "순간",
    "동안", "사이", "우리", "자신", "서로", "하나", "혼자", "아무것", "무언가",
    "누군가", "어느새", "어쨌든", "그렇지만", "그러나", "하지만", "그런데", "그리고",
    "그래서", "그러자", "이윽고", "결국", "그제야", "침묵", "정적", "어둠", "바람",
    "공기", "분위기", "기분", "마음", "생각", "느낌", "이유", "사실", "결과", "문제",
    "상황", "시간", "하루", "아침", "저녁", "새벽", "소리", "빛깔", "그늘", "그림자",
    "햇빛", "달빛", "빗물", "빗소리", "밤공기", "새벽빛", "발소리", "문소리",
})

SOMATIC_PREFIX_RE = re.compile(r"^(?:왼|오른|두|양|그의|그녀의)")
LEADING_CONNECTOR_RE = re.compile(
    r"^(?:(?:그러나|하지만|그런데|그리고|그래서|그러자|이윽고|결국|그제야|문득|곧|다시|또|여전히|아직|이미|"
    r"잠시\s*후|그때|그\s*순간|어느새|천천히|조용히|가만히|잠시)[,]?\s+)+"
)
LEADING_MODIFIER_RE = re.compile(
    r"^(?:(?:[가-힣A-Za-z0-9]+의|왼|오른|두|양|그|이|저|새|빈|낡은|젖은|차가운|뜨거운|무거운|가벼운|어두운|밝은)\s+)+"
)
SUBJECT_SLOT_RE = re.compile(r"^(?P<stem>[가-힣A-Za-z0-9]{1,12})(?P<particle>은|는|이|가)(?=\s|$|[.,!?…])")

FLASHBACK_BLOCK_RE = re.compile(
    r"<!--\s*(?:flashback|회상)(?:\s*:\s*[^->]+)?\s*-->.*?<!--\s*/(?:flashback|회상)\s*-->",
    re.S | re.I,
)
FLASHBACK_LINE_RE = re.compile(r"\[(?:회상|flashback)\]", re.I)

_QUOTE_RE = re.compile(r'["“‘「『][^"”’」』\n]{1,300}["”’」』]')
_SPEAKER_LINE_RE = re.compile(r"^\*\*([^*\n]{1,20})\*\*\s*\|\s*(.+)$")
_SCRIPT_LINE_RE = re.compile(r"^([가-힣A-Za-z][가-힣A-Za-z0-9_ ]{0,11})\s*[:：]\s*(.+)$")
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)


def _nfc(value: str) -> str:
    return unicodedata.normalize("NFC", value or "")


def _squash(value: str) -> str:
    return re.sub(r"\s+", "", _nfc(value)).casefold()


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def collect_declared_props(cards: dict | None = None, extra_props: Iterable[str] = ()) -> set[str]:
    """Gather normalized prop tokens from ``props_used``, ``props_in_reach``, ``props[].surface`` and extras."""
    raw: list[str] = [str(p) for p in extra_props if str(p).strip()]
    if cards:
        scenes = cards.get("scenes") if isinstance(cards.get("scenes"), list) else []
        for scene in scenes:
            if not isinstance(scene, dict):
                continue
            for key in ("props_used", "props_in_reach"):
                for item in _as_list(scene.get(key)):
                    if isinstance(item, str) and item.strip():
                        raw.append(item)
            for prop in _as_list(scene.get("props")):
                if isinstance(prop, dict):
                    for key in ("surface", "id"):
                        if isinstance(prop.get(key), str) and prop[key].strip():
                            raw.append(prop[key])
                elif isinstance(prop, str) and prop.strip():
                    raw.append(prop)
    tokens: set[str] = set()
    for item in raw:
        norm = _nfc(item).strip()
        if not norm:
            continue
        squashed = _squash(norm)
        if squashed:
            tokens.add(squashed)
        for part in re.split(r"[\s_\-]+", norm):
            cleaned = part.strip()
            if len(cleaned) >= 2:
                tokens.add(cleaned.casefold())
    return tokens


def _is_somatic_stem(stem: str) -> bool:
    if stem in SOMATIC_SUBJECT_NOUNS:
        return True
    stripped = SOMATIC_PREFIX_RE.sub("", stem)
    return bool(stripped and stripped in SOMATIC_SUBJECT_NOUNS)


def _is_prop_stem(stem: str, phrase: str, prop_tokens: set[str]) -> bool:
    if not prop_tokens:
        return False
    stem_cf = _squash(stem)
    phrase_cf = _squash(phrase)
    if stem_cf in prop_tokens or phrase_cf in prop_tokens:
        return True
    return any(len(tok) >= 2 and (stem_cf == tok or phrase_cf.endswith(tok)) for tok in prop_tokens)


def _extract_subject_slot(sentence: str) -> tuple[str, str, str] | None:
    """Return ``(stem, particle, raw_prefix_phrase)`` or None when the sentence is pro-drop / non-subject."""
    text = _nfc(sentence).strip()
    text = LEADING_CONNECTOR_RE.sub("", text).strip()
    if not text:
        return None
    before_mod = text
    text = LEADING_MODIFIER_RE.sub("", text).strip()
    match = SUBJECT_SLOT_RE.match(text)
    if not match:
        return None
    stem = match.group("stem")
    particle = match.group("particle")
    surface = stem + particle
    if surface in ADVERB_SURFACES:
        return None
    if len(stem) < 2 or stem in STOP_SUBJECT_STEMS:
        return None
    prefix_len = len(before_mod) - len(text)
    phrase = (before_mod[:prefix_len] + stem).strip()
    return stem, particle, phrase


def _normalize_sentences(sentences: Iterable[Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for entry in sentences:
        if isinstance(entry, dict):
            text = str(entry.get("text", ""))
            items.append({
                "scene": entry.get("scene"),
                "text": text,
                "file_line": entry.get("file_line"),
            })
        else:
            items.append({"scene": None, "text": str(entry), "file_line": None})
    return items


def _dispersion_for_group(
    group: list[dict[str, Any]],
    prop_tokens: set[str],
    min_distinct: int,
    max_share_ceiling: float,
    min_explicit: int,
    span_limit: int,
) -> dict[str, Any]:
    counts: Counter[str] = Counter()
    first_seen: dict[str, dict[str, Any]] = {}
    pro_drop_count = 0
    somatic_count = 0
    prop_count = 0
    for sent in group:
        extracted = _extract_subject_slot(sent["text"])
        if extracted is None:
            pro_drop_count += 1
            continue
        stem, particle, phrase = extracted
        if _is_somatic_stem(stem):
            somatic_count += 1
            continue
        if _is_prop_stem(stem, phrase, prop_tokens):
            prop_count += 1
            continue
        counts[stem] += 1
        first_seen.setdefault(stem, {
            "line": sent.get("file_line"),
            "excerpt": sent["text"][:80],
            "match": stem + particle,
        })
    explicit_count = sum(counts.values())
    distinct = len(counts)
    dominant = counts.most_common(1)[0][0] if counts else None
    max_share = (counts.most_common(1)[0][1] / explicit_count) if explicit_count else 0.0
    dispersed = (
        explicit_count >= min_explicit
        and distinct >= min_distinct
        and max_share < max_share_ceiling
    )
    spans = [first_seen[name] for name, _ in counts.most_common()][:span_limit] if dispersed else []
    return {
        "dispersed": dispersed,
        "explicit_subject_count": explicit_count,
        "distinct_subjects": distinct,
        "max_share": round(max_share, 4),
        "dominant_subject": dominant,
        "subject_counts": dict(counts.most_common()),
        "exempt_pro_drop_count": pro_drop_count,
        "exempt_somatic_count": somatic_count,
        "exempt_prop_count": prop_count,
        "spans": spans,
    }


def focal_subject_dispersion(
    sentences: Iterable[Any],
    *,
    props: Iterable[str] = (),
    cards: dict | None = None,
    min_distinct: int = 4,
    max_share_ceiling: float = 0.34,
    min_explicit_sentences: int = 6,
    span_limit: int = 8,
) -> dict[str, Any]:
    """Measure sentence-initial subject dispersion across narration sentences (per scene when marked)."""
    normalized = _normalize_sentences(sentences)
    prop_tokens = collect_declared_props(cards, props)
    groups: dict[str | None, list[dict[str, Any]]] = {}
    for sent in normalized:
        groups.setdefault(sent["scene"], []).append(sent)
    if not groups:
        return {
            "ok": True,
            "dispersed": False,
            "explicit_subject_count": 0,
            "distinct_subjects": 0,
            "max_share": 0.0,
            "dominant_subject": None,
            "subject_counts": {},
            "exempt_pro_drop_count": 0,
            "exempt_somatic_count": 0,
            "exempt_prop_count": 0,
            "triggered_scenes": [],
            "spans": [],
        }

    per_scene = {
        scene_id: _dispersion_for_group(
            group, prop_tokens, min_distinct, max_share_ceiling, min_explicit_sentences, span_limit
        )
        for scene_id, group in groups.items()
    }
    triggered = [sid for sid, res in per_scene.items() if res["dispersed"]]
    eligible = [res for res in per_scene.values() if res["explicit_subject_count"] >= min_explicit_sentences]
    # Report the most dispersed eligible scene (or the scene with the most explicit subjects if none qualify).
    if triggered:
        chosen = min((per_scene[sid] for sid in triggered), key=lambda r: (r["max_share"], -r["distinct_subjects"]))
    elif eligible:
        chosen = min(eligible, key=lambda r: (r["max_share"], -r["distinct_subjects"]))
    else:
        chosen = max(per_scene.values(), key=lambda r: r["explicit_subject_count"])

    all_spans: list[dict[str, Any]] = []
    for sid in triggered:
        for span in per_scene[sid]["spans"]:
            item = dict(span)
            if sid is not None:
                item["scene"] = sid
            all_spans.append(item)

    return {
        "ok": not triggered,
        "dispersed": bool(triggered),
        "explicit_subject_count": chosen["explicit_subject_count"],
        "distinct_subjects": chosen["distinct_subjects"],
        "max_share": chosen["max_share"],
        "dominant_subject": chosen["dominant_subject"],
        "subject_counts": chosen["subject_counts"],
        "exempt_pro_drop_count": sum(r["exempt_pro_drop_count"] for r in per_scene.values()),
        "exempt_somatic_count": sum(r["exempt_somatic_count"] for r in per_scene.values()),
        "exempt_prop_count": sum(r["exempt_prop_count"] for r in per_scene.values()),
        "triggered_scenes": [sid for sid in triggered if sid is not None],
        "spans": all_spans[:span_limit],
    }


def _narration_paragraph_text(lines: list[str]) -> str:
    kept: list[str] = []
    for raw in lines:
        ln = _HTML_COMMENT_RE.sub("", _nfc(raw)).strip()
        if not ln or ln.startswith(("#", "|", ">", "---", "***", "===")):
            continue
        if _SPEAKER_LINE_RE.match(ln):
            continue
        if not _QUOTE_RE.match(ln) and _SCRIPT_LINE_RE.match(ln):
            continue
        stripped = _QUOTE_RE.sub(" ", ln).strip()
        if re.search(r"[가-힣A-Za-z0-9]", stripped):
            kept.append(stripped)
    return " ".join(kept).strip()


def _paragraph_byte_cv(lengths: list[int]) -> float:
    if len(lengths) < 2:
        return 0.0
    mean = statistics.mean(lengths)
    if mean == 0:
        return 0.0
    return statistics.pstdev(lengths) / mean


def paragraph_cadence_uniformity(
    paragraphs: Iterable[Any],
    *,
    min_run: int = 5,
    cv_max: float = 0.14,
    paragraph_lines: list[int | None] | None = None,
    span_limit: int = 8,
) -> dict[str, Any]:
    """Flag runs of ``min_run``+ consecutive narration paragraphs whose UTF-8 byte-length CV < ``cv_max``."""
    narr_paras: list[dict[str, Any]] = []
    for idx, item in enumerate(paragraphs):
        line_no = paragraph_lines[idx] if paragraph_lines and idx < len(paragraph_lines) else None
        if isinstance(item, tuple) and len(item) == 2:
            scene_id, lines = item
            text = _narration_paragraph_text(list(lines))
        elif isinstance(item, list):
            scene_id = None
            text = _narration_paragraph_text([str(x) for x in item])
        else:
            scene_id = None
            text = _narration_paragraph_text(str(item).splitlines())
        if text:
            narr_paras.append({
                "scene": scene_id,
                "index": idx,
                "line": line_no,
                "text": text,
                "bytes": len(text.encode("utf-8")),
            })

    if len(narr_paras) < min_run:
        return {
            "ok": True,
            "uniform_runs": [],
            "paragraph_count": len(narr_paras),
            "min_run_cv": None,
            "spans": [],
        }

    runs: list[dict[str, Any]] = []
    min_cv: float | None = None
    i = 0
    while i <= len(narr_paras) - min_run:
        window = narr_paras[i:i + min_run]
        if len({p["scene"] for p in window}) > 1:
            i += 1
            continue
        lengths = [p["bytes"] for p in window]
        cv = _paragraph_byte_cv(lengths)
        if min_cv is None or cv < min_cv:
            min_cv = cv
        if cv < cv_max:
            end = i + min_run
            scene_id = window[0]["scene"]
            while end < len(narr_paras) and narr_paras[end]["scene"] == scene_id:
                ext_lengths = [p["bytes"] for p in narr_paras[i:end + 1]]
                ext_cv = _paragraph_byte_cv(ext_lengths)
                if ext_cv < cv_max:
                    end += 1
                    cv = ext_cv
                    if min_cv is None or ext_cv < min_cv:
                        min_cv = ext_cv
                else:
                    break
            chosen = narr_paras[i:end]
            runs.append({
                "scene": scene_id,
                "start_index": chosen[0]["index"],
                "length": len(chosen),
                "cv": round(cv, 4),
                "byte_lengths": [p["bytes"] for p in chosen],
                "line": chosen[0]["line"],
                "excerpt": chosen[0]["text"][:80],
            })
            i = end
        else:
            i += 1

    spans = [
        {
            "line": run["line"],
            "excerpt": run["excerpt"],
            "match": f"{run['length']}문단 CV={run['cv']}",
        }
        for run in runs[:span_limit]
    ]
    return {
        "ok": not runs,
        "uniform_runs": runs,
        "paragraph_count": len(narr_paras),
        "min_run_cv": round(min_cv, 4) if min_cv is not None else None,
        "spans": spans,
    }


def _strip_flashbacks(text: str) -> str:
    without_blocks = FLASHBACK_BLOCK_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text)
    kept = []
    for line in without_blocks.splitlines():
        kept.append("" if FLASHBACK_LINE_RE.search(line) else line)
    return "\n".join(kept)


def _split_scene_segments(text: str, scene_mark_re: re.Pattern[str]) -> list[tuple[str | None, str]]:
    segments: list[tuple[str | None, str]] = []
    current_scene: str | None = None
    buf: list[str] = []
    has_markers = False
    for line in _nfc(text).splitlines():
        marks = scene_mark_re.findall(line)
        if marks:
            has_markers = True
            if buf:
                segments.append((current_scene, "\n".join(buf)))
                buf = []
            current_scene = marks[-1]
        buf.append(line)
    if buf:
        segments.append((current_scene, "\n".join(buf)))
    if not has_markers:
        return [(None, _nfc(text))]
    return segments


def _build_alias_lookup(cards: dict | None, scene: dict | None = None) -> tuple[dict[str, list[str]], dict[str, str]]:
    """Build ``speakers`` dict for attribution and normalized ``alias -> canonical`` lookup."""
    speakers: dict[str, list[str]] = {}

    def add_entry(canonical: str, aliases: Iterable[str] = ()) -> None:
        canon = _nfc(canonical).strip()
        if not canon:
            return
        bucket = speakers.setdefault(canon, [canon])
        for alias in aliases:
            a = _nfc(str(alias)).strip()
            if a and a not in bucket:
                bucket.append(a)

    if cards:
        for person in _as_list(cards.get("cast")):
            if isinstance(person, dict) and person.get("name"):
                add_entry(person["name"], _as_list(person.get("aliases")))
        for mapping_key in ("aliases", "alias_map", "cast_aliases"):
            mapping = cards.get(mapping_key)
            if isinstance(mapping, dict):
                for key, val in mapping.items():
                    if isinstance(val, list):
                        add_entry(key, val)
                    elif isinstance(val, str):
                        add_entry(val, [key])
        scenes = cards.get("scenes") if isinstance(cards.get("scenes"), list) else []
        for s in scenes:
            if not isinstance(s, dict):
                continue
            for member in _as_list(s.get("present_cast")):
                if isinstance(member, str) and member.strip():
                    add_entry(member)
    if scene:
        for mapping_key in ("alias_map", "cast_aliases", "aliases"):
            mapping = scene.get(mapping_key)
            if isinstance(mapping, dict):
                for key, val in mapping.items():
                    if isinstance(val, list):
                        add_entry(key, val)
                    elif isinstance(val, str):
                        add_entry(val, [key])

    alias_to_canon: dict[str, str] = {}
    for canon, aliases in speakers.items():
        alias_to_canon[_squash(canon)] = canon
        for alias in aliases:
            alias_to_canon[_squash(alias)] = canon
    return speakers, alias_to_canon


def present_cast_dialogue_leak(
    text: str,
    cards: dict | None,
    *,
    alias_map: dict[str, Any] | None = None,
    locked: bool | None = None,
    extract_utterances_fn: Callable[[str, dict[str, list[str]] | None], list[dict[str, str]]] | None = None,
    span_limit: int = 8,
) -> dict[str, Any]:
    """Check dialogue speakers against each scene's non-empty ``present_cast`` outside flashback markers."""
    scenes = cards.get("scenes") if isinstance(cards, dict) and isinstance(cards.get("scenes"), list) else []
    cast_scenes: dict[str, dict[str, Any]] = {}
    for scene in scenes:
        if not isinstance(scene, dict):
            continue
        pc = scene.get("present_cast")
        if isinstance(pc, list) and any(isinstance(x, str) and x.strip() for x in pc):
            sid = scene.get("id")
            if sid:
                cast_scenes[str(sid)] = scene

    if not cast_scenes:
        return {
            "status": "SKIP",
            "ok": True,
            "locked": bool(locked) if locked is not None else False,
            "checked_scenes": [],
            "leaks": [],
            "spans": [],
        }

    if extract_utterances_fn is None:
        from misen.prose_lint import SCENE_MARK_RE, extract_attributed_utterances
        extract_utterances_fn = extract_attributed_utterances
        scene_mark_re = SCENE_MARK_RE
    else:
        scene_mark_re = re.compile(r"<!--\s*scene\s*:\s*([A-Za-z0-9_.-]+)\s*-->")

    global_locked = bool(cards.get("present_cast_locked", False)) if isinstance(cards, dict) else False
    segments = _split_scene_segments(text, scene_mark_re)
    if len(segments) == 1 and segments[0][0] is None and len(cast_scenes) == 1:
        only_id = next(iter(cast_scenes))
        segments = [(only_id, segments[0][1])]

    leaks: list[dict[str, Any]] = []
    checked: list[str] = []
    any_locked = False

    for seg_scene, seg_text in segments:
        if seg_scene not in cast_scenes:
            continue
        scene = cast_scenes[seg_scene]
        checked.append(seg_scene)
        scene_locked = (
            locked if locked is not None
            else bool(scene["present_cast_locked"]) if "present_cast_locked" in scene
            else global_locked
        )
        if scene_locked:
            any_locked = True
        enriched_cards = dict(cards or {})
        if alias_map:
            merged_aliases = dict(enriched_cards.get("alias_map") or {})
            merged_aliases.update(alias_map)
            enriched_cards["alias_map"] = merged_aliases
        speakers, alias_to_canon = _build_alias_lookup(enriched_cards, scene)
        allowed: set[str] = set()
        for member in scene.get("present_cast", []):
            if not isinstance(member, str) or not member.strip():
                continue
            key = _squash(member)
            allowed.add(key)
            canon = alias_to_canon.get(key)
            if canon:
                allowed.add(_squash(canon))

        clean_seg = _strip_flashbacks(seg_text)
        utterances = extract_utterances_fn(clean_seg, speakers)
        for utt in utterances:
            speaker = _nfc(str(utt.get("speaker", ""))).strip()
            if not speaker or speaker == "_unlisted":
                continue
            spk_key = _squash(speaker)
            canon = alias_to_canon.get(spk_key, speaker)
            canon_key = _squash(canon)
            if spk_key not in allowed and canon_key not in allowed:
                leaks.append({
                    "scene": seg_scene,
                    "speaker": speaker,
                    "text": str(utt.get("text", ""))[:80],
                    "locked": scene_locked,
                })

    spans = [
        {"scene": leak["scene"], "match": leak["speaker"], "excerpt": leak["text"]}
        for leak in leaks[:span_limit]
    ]
    return {
        "status": "PASS" if not leaks else ("FAIL" if any_locked else "WARN"),
        "ok": not leaks,
        "locked": any_locked,
        "checked_scenes": list(dict.fromkeys(checked)),
        "leaks": leaks,
        "spans": spans,
    }
