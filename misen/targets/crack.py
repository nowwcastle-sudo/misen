"""Crack story-chat target adapter.

Owns the Decision Fork invariants I1~I8 (``compile_check``), the ``work_spec/1`` projection and its preflight, the
visual-matrix and trigger-probe audits, the Gate A age-review approval, the showcase builder, the fail-closed Notion
archive plan and the release package built from approved ledger objects. Platform limits come from the packaged
``profiles/targets/crack_platform.json``; prose and card gates stay in ``misen.prose_lint``.
"""
from __future__ import annotations

import argparse
import json
import math
import ntpath
import operator
import random
import re
import shutil
import unicodedata
from collections import Counter
from datetime import datetime, timezone
from html import escape
from itertools import combinations
from pathlib import Path, PureWindowsPath
from typing import Any, Callable
from urllib.parse import quote, urlsplit, urlunsplit

from misen import core_io
from misen import prose_lint as pl
from misen import rig as rigmod
from misen.prompt_canon import audit_visual_matrix_3block, detect_expression_clones

SPEC_SCHEMA = "work_spec/1"
PLATFORM_RESOURCE = ("profiles", "targets", "crack_platform.json")
PLATFORM_LIMIT_KEYS = (
    "prompt_max_utf16", "starting_sets_max", "starting_name_max_utf16", "starting_opening_max_utf16",
    "starting_prompt_max_utf16", "keywordbook_max_items", "keywordbook_name_max_utf16", "keywordbook_prompt_max_utf16",
    "keywordbook_keywords_max", "keywordbook_keyword_max_utf16", "keywordbook_simultaneous_active_cap",
    "image_trigger_vocab_max_utf16", "image_category_situation_vocab_max", "image_slots_default_cap", "summary_max_utf16",
    "detail_description_max_utf16", "recommended_question_max_utf16", "creator_comment_max_utf16",
    "mobile_right_ui_mask_ratio", "nlm_query_max_chars", "nlm_verify_span_max_chars",
)
HOUSE_LIMIT_KEYS = (
    "custom_template_chars", "min_headroom_ratio", "template_warn_chars", "one_line_intro_chars", "play_guide_chars",
    "opening_chars", "keywordbook_note_chars", "keywordbook_notes", "keywordbook_keywords", "info_lines",
    "start_settings", "start_name_chars", "keyword_simultaneous_reserved_always_on",
)

TARGET_CHOICES = {"male", "female", "남성향", "여성향"}
PROHIBITED_MARKERS = ("금지", "절대", "하지 마", "하지마", "never", "do not", "forbidden")
NEGATIVE_BLOAT_WARN_RATIO = 0.35
SCHOOL_WORDS = ("교복", "고등학생", "중학생", "여고생", "school uniform", "high school", "고등학교", "중학교", "초등학교", "학생복")
HARD_RISK_WORDS = ("시스루", "미성년")
ADULT_TOPIC = re.compile(
    r"시스루|성인물|성인용|성적|성행위|섹스|노골적|음란|흡연|담배|전자담배|"
    r"\b(?:nsfw|sex(?:ual)?|smoking|cigarette|nude|lingerie)\b")
SAFETY = {"safe_clothed", "safe_alluring", "suggestive_opaque", "adult_private"}
ASSET_FILE_TYPES = {".png", ".jpg", ".jpeg", ".webp"}
ASSET_STEM = re.compile(r"[^\\/:*?\"<>|\x00-\x1f]+")
GATE_A_CUTS = 16
TRACK_A = "track_a_public_growth"
TRACK_B = "track_b_original_unreleased"
TRACK_B_NAMES = frozenset({TRACK_B, "track_b", "track_b_original"})
OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge,
       "==": operator.eq, "!=": operator.ne, "=": operator.eq}
_windows_reserved = getattr(ntpath, "isreserved", lambda name: PureWindowsPath(name).is_reserved())

_as_list, _hard, _warn, _gate = pl._as_list, pl._hard, pl._warn, pl._gate
utf16_len = pl.utf16_len


# ---------------------------------------------------------------- platform profile
def load_platform_profile(path: str | Path | None = None) -> dict:
    """The packaged Crack platform profile, optionally overlaid by an explicit JSON file; numeric limits are validated."""
    profile = rigmod.read_resource_json(*PLATFORM_RESOURCE)
    source = "packaged:" + "/".join(PLATFORM_RESOURCE)
    if path:
        overlay = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        if not isinstance(overlay, dict):
            raise ValueError(f"{path}: JSON 객체가 필요합니다.")
        profile = rigmod.deep_merge(profile, overlay)
        source = str(path)
    for key in PLATFORM_LIMIT_KEYS:
        value = profile.get(key)
        if type(value) not in (int, float) or value < 0:
            raise ValueError(f"platform profile: {key} 숫자 값 오류.")
    house = profile.get("spec_house_limits")
    if not isinstance(house, dict) or any(type(house.get(key)) not in (int, float) or house[key] < 0
                                          for key in HOUSE_LIMIT_KEYS):
        raise ValueError("platform profile: spec_house_limits 숫자 값 오류.")
    profile["_source"] = source
    return profile


def platform_summary(profile: dict | None = None) -> dict:
    """The ``platform_profile`` section of ``explain-thresholds``."""
    profile = profile or load_platform_profile()
    return {"source": profile["_source"], "profile_id": profile.get("profile_id"),
            "limits": {key: profile[key] for key in PLATFORM_LIMIT_KEYS},
            "ops_gates": profile.get("ops_gates", {})}


def template_limits(profile: dict) -> tuple[int, int, int]:
    """(hard cap, headroom-preserving cap, warn threshold) for the story prompt in ``work_spec/1``."""
    house = profile["spec_house_limits"]
    capacity = int(house["custom_template_chars"])
    return capacity, int(capacity * (1 - house["min_headroom_ratio"])), int(house["template_warn_chars"])


def simultaneous_cap(profile: dict) -> int:
    return int(profile["keywordbook_simultaneous_active_cap"]
               - profile["spec_house_limits"]["keyword_simultaneous_reserved_always_on"])


# ---------------------------------------------------------------- field readers
def text_field(obj: dict, key: str, default: str = "") -> str:
    value = obj.get(key, default)
    if not isinstance(value, str):
        raise ValueError(f"{key}: 문자열이 필요합니다.")
    return value


def rows(obj: dict, key: str, item_type: type = dict) -> list:
    value = obj.get(key, [])
    if not isinstance(value, list) or any(not isinstance(item, item_type) for item in value):
        raise ValueError(f"{key}: {item_type.__name__} 배열이 필요합니다.")
    return value


def object_field(obj: dict, key: str, default: dict | None = None) -> dict:
    value = obj.get(key, default)
    if not isinstance(value, dict):
        raise ValueError(f"{key}: JSON 객체가 필요합니다.")
    return value


def _integer(obj: dict, key: str, default=None) -> int:
    value = obj.get(key, default)
    if type(value) is not int:
        raise ValueError(f"{key}: 정수가 필요합니다.")
    return value


canonical_sha256 = core_io.canonical_sha256


def resolve_spec(spec: dict, base: Path) -> dict:
    """Inline ``custom_template_file`` / ``prologue_file`` references (spec-relative paths only)."""
    spec = dict(spec)
    spec["start_settings"] = [dict(start) for start in rows(spec, "start_settings")]
    sources = [(spec, "custom_template"), *((start, "prologue") for start in spec["start_settings"])]
    for record, key in sources:
        filename = text_field(record, key + "_file")
        if filename:
            path = core_io.safe_resolve_under(base, filename, f"{key}_file")
            record[key] = path.read_text(encoding="utf-8-sig")
        else:
            record[key] = text_field(record, key)
        record.pop(key + "_file", None)
    return spec


def spec_schema(spec: dict) -> str:
    """The canonical schema id of a spec."""
    declared = spec.get("schema_version")
    if declared != SPEC_SCHEMA:
        raise ValueError(f"지원 스키마: {SPEC_SCHEMA} (현재: {declared!r}).")
    return declared


# ---------------------------------------------------------------- front door
def _extract_info_blocks(text: str) -> list[list[str]]:
    blocks = re.findall(r"```info\s*\r?\n(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
    return [[line for line in blk.splitlines() if line.strip()] for blk in blocks]


def _remove_inline_code(text: str) -> str:
    return re.sub(r"(`+)(?!`).*?(?<!`)\1(?!`)", "", text)


def _title_charset_re(profile: dict) -> re.Pattern:
    title_gate = (profile.get("ops_gates") or {}).get("front_door_title") or {}
    allowed_punct = str(title_gate.get("allowed_punctuation", ":·-()?!,~'"))
    escaped = "".join("\\" + ch if ch in r"\]-^" else ch for ch in allowed_punct)
    return re.compile(rf"[가-힣A-Za-z0-9\s{escaped}]+")


def front_door_findings(front: dict, template: str, keywordbook: list, profile: dict) -> tuple[list, list, dict]:
    """Title, intro, tag, template-headroom and keyword-note limits of the Crack front door."""
    house = profile["spec_house_limits"]
    title_gate = (profile.get("ops_gates") or {}).get("front_door_title") or {}
    male_max = int(title_gate.get("male_sim_max_chars", 15))
    female_min = int(title_gate.get("female_min_chars", 6))
    female_max = int(title_gate.get("female_max_chars", 20))
    errors: list[str] = []
    warnings: list[str] = []
    target = str(front.get("target", "")).strip()
    if target not in TARGET_CHOICES:
        errors.append(f"타깃은 '남성향' 또는 '여성향' 택 1이어야 합니다 (현재: {target!r}).")
    title = str(front.get("title", "")).strip()
    title_u16 = utf16_len(title)
    if not title:
        errors.append("제목(title)이 비어 있습니다.")
    elif target in {"male", "남성향"}:
        if title_u16 > male_max:
            warnings.append(f"남성향 제목 권장 {male_max}자 이하 초과 (UTF-16 {title_u16}자).")
    elif title_u16 < female_min:
        warnings.append(f"여성향 제목 권장 {female_min}자 이상 미달 (UTF-16 {title_u16}자).")
    elif title_u16 > female_max:
        warnings.append(f"여성향 제목 권장 {female_max}자 이하 초과 (UTF-16 {title_u16}자): 목록 짤림 위험.")
    intro = str(front.get("one_line_intro", "")).strip()
    intro_u16 = utf16_len(intro)
    if intro_u16 > house["one_line_intro_chars"]:
        errors.append(f"한 줄 소개 초과 (UTF-16 {intro_u16}/{house['one_line_intro_chars']}자).")
    guide = str(front.get("play_guide", "")).strip()
    guide_u16 = utf16_len(guide)
    if guide_u16 > house["play_guide_chars"]:
        errors.append(f"플레이 가이드 초과 (UTF-16 {guide_u16}/{house['play_guide_chars']}자).")

    limit = int(house["custom_template_chars"])
    prompt_max = int(profile["prompt_max_utf16"])
    used = utf16_len(template)
    headroom = limit - used
    headroom_ratio = headroom / limit if limit else 0.0
    if used == 0:
        errors.append("커스텀 템플릿 본문(custom_template)이 비어 있습니다.")
    elif used > prompt_max:
        errors.append(f"템플릿 UTF-16 한도 초과 ({used}/{prompt_max}).")
    elif used > limit:
        errors.append(f"템플릿 글자 한도 초과 ({used}/{limit}자).")
    elif headroom_ratio < house["min_headroom_ratio"]:
        warnings.append(f"프롬프트 여유 부족 ({headroom}자 = {headroom_ratio:.1%} < {house['min_headroom_ratio']:.0%}): "
                        "세부 설정을 키워드북으로 옮기세요.")
    lines = [ln.strip() for ln in template.splitlines() if ln.strip()]
    neg_lines = [ln for ln in lines if any(tok in ln.lower() for tok in PROHIBITED_MARKERS)]
    if lines and (len(neg_lines) / len(lines)) > NEGATIVE_BLOAT_WARN_RATIO:
        warnings.append(f"금지형 지시 비율 높음 ({len(neg_lines)}/{len(lines)}줄): 안전 경계 외에는 '하라 + 이유' 긍정문으로 바꾸세요.")
    if template and not re.search(r"(성인|20대|adult)", template):
        warnings.append("템플릿에 '등장인물은 모두 성인' 명시가 없습니다.")

    tags = front.get("tags", [])
    if not isinstance(tags, list) or len(tags) != 10:
        errors.append(f"태그는 정확히 10칸을 채워야 합니다 (현재: {len(tags) if isinstance(tags, list) else 'invalid'}개).")
    else:
        clean = [str(t).strip() for t in tags]
        if any(not t for t in clean):
            errors.append("태그 목록에 빈 항목이 있습니다.")
        if len(set(clean)) != len(clean):
            errors.append("태그에 중복이 있습니다.")
        if title and any(t == title or (len(t) >= 4 and t in title) for t in clean if t):
            errors.append("작품 제목·고유명사를 태그로 쓰지 마세요.")

    if len(keywordbook) > house["keywordbook_notes"]:
        errors.append(f"키워드북 노트 수 초과 ({len(keywordbook)}/{house['keywordbook_notes']}개).")
    for index, note in enumerate(keywordbook, start=1):
        if not isinstance(note, dict):
            errors.append(f"키워드북 #{index} 항목이 객체가 아닙니다.")
            continue
        body, keys = str(note.get("content", "")), note.get("keywords", [])
        body_u16 = utf16_len(body)
        if body_u16 > house["keywordbook_note_chars"]:
            errors.append(f"키워드북 #{index} 내용 초과 (UTF-16 {body_u16}/{house['keywordbook_note_chars']}자).")
        if not isinstance(keys, list) or not (1 <= len(keys) <= house["keywordbook_keywords"]):
            errors.append(f"키워드북 #{index} 키워드 개수 오류 (1~{house['keywordbook_keywords']}개).")

    details = str(front.get("detailed_description", "")).strip()
    if details:
        head_lines = [ln.strip() for ln in details.splitlines() if ln.strip()][:5]
        if len("".join(head_lines)) > 450:
            warnings.append("상세 설명 첫 5줄이 깁니다 — 3줄 훅으로 압축하세요.")
    front_prose = pl.lint_korean_fiction_prose(details, "front_opening")
    warnings.extend(front_prose["warnings"])
    metrics = {"target": target, "title_len": title_u16, "template_chars": used, "template_utf16": used,
               "template_limit": limit, "prompt_max_utf16": prompt_max,
               "headroom_chars": headroom, "headroom_pct": round(headroom_ratio * 100, 1),
               "negative_line_ratio": round(len(neg_lines) / len(lines), 3) if lines else 0.0,
               "tag_count": len(tags) if isinstance(tags, list) else 0, "keyword_notes": len(keywordbook)}
    return errors, warnings, metrics


# ---------------------------------------------------------------- stats, endings, simulation
def _by_id(records: list[dict], label: str, errors: list[str]) -> dict:
    result = {}
    for record in records:
        identifier = text_field(record, "id")
        if not identifier.strip() or identifier in result:
            errors.append(f"{label}: 비어 있거나 중복된 id.")
        else:
            result[identifier] = record
    return result


def _validate_limits(records: list[dict], limits: dict[str, int], label: str, errors: list[str]) -> None:
    for index, record in enumerate(records, 1):
        for field, limit in limits.items():
            if utf16_len(text_field(record, field)) > limit:
                errors.append(f"{label}[{index}].{field}: {limit}자 초과.")


def _check_stats(stats: list[dict], errors: list[str], warnings: list[str]) -> None:
    _validate_limits(stats, {"name": 10, "unit": 3}, "stats", errors)
    for stat in stats:
        label = text_field(stat, "id")
        low, high = _integer(stat, "min"), _integer(stat, "max")
        initial = _integer(stat, "default", low)
        levels = rows(stat, "levels")
        _validate_limits(levels, {"prompt": 100}, f"stats.{label}.levels", errors)
        cursor = low
        valid = len(levels) == 4 and low <= initial <= high
        for level in levels:
            lower, upper = _integer(level, "min"), _integer(level, "max")
            valid &= lower == cursor and lower <= upper
            cursor = upper + 1
        if not valid or cursor != high + 1:
            errors.append(f"stats.{label}: 겹침·공백 없는 정수 구간 4개와 범위 내 기본값이 필요합니다.")
        guide = object_field(stat, "delta_guide", {})
        if not guide:
            warnings.append(f"stats.{label}: delta_guide 없음.")
        for delta in guide.values():
            bounds = delta if isinstance(delta, list) else [delta]
            if (isinstance(delta, list) and len(bounds) not in (2, 3)) or not all(
                type(x) in (int, float) and math.isfinite(x) for x in bounds
            ) or bounds != sorted(bounds):
                errors.append(f"stats.{label}: delta_guide는 수치 또는 [최소, 최대]/[최소, 최빈, 최대]입니다.")


def _check_endings(endings: list[dict], stats: dict, errors: list[str]) -> None:
    _validate_limits(endings, {"name": 20}, "endings", errors)
    for ending in endings:
        key = text_field(ending, "id")
        if _integer(ending, "min_turn", 0) < 10:
            errors.append(f"endings.{key}: min_turn은 10 이상.")
        for required in ("trigger_prompt", "epilogue"):
            if not text_field(ending, required).strip():
                errors.append(f"endings.{key}: {required} 비어 있음.")
        if text_field(ending, "logic", "AND") not in {"AND", "OR"}:
            errors.append(f"endings.{key}: logic은 AND/OR.")
        for condition in rows(ending, "conditions"):
            if text_field(condition, "stat_id") not in stats or text_field(condition, "op") not in OPS:
                errors.append(f"endings.{key}: 조건 stat_id/op 오류.")
            _integer(condition, "value")


def _check_rarity(endings: list[dict], label: str, errors: list[str]) -> None:
    tiers = Counter(text_field(item, "rarity") for item in endings)
    count = len(endings)
    sr, ssr = (0, 0) if count <= 2 else (1, 0) if count <= 5 else (2, 1) if count <= 8 else (2, 2)
    upper = tiers["SR"] + tiers["SSR"]
    if set(tiers) - {"N", "R", "SR", "SSR"} or tiers["SR"] > sr or tiers["SSR"] > ssr or (
        upper and upper >= tiers["N"] + tiers["R"]
    ):
        errors.append(f"{label}: 엔딩 등급 비율 오류 ({dict(tiers)}; 엔딩 {count}개면 SR ≤ {sr}·SSR ≤ {ssr}, "
                      f"SR+SSR < N+R).")


def _stat_interval_satisfiable(low: float, high: float, op_str: str, threshold: float) -> bool:
    if op_str == "<":
        return low < threshold
    if op_str == "<=":
        return low <= threshold
    if op_str == ">":
        return high > threshold
    if op_str == ">=":
        return high >= threshold
    if op_str in ("==", "="):
        return low <= threshold <= high
    if op_str == "!=":
        return not (low == high == threshold)
    return True


def _and_conditions_satisfiable(conds: list[dict], stat_idx: dict[str, int],
                                reach_low: list[float], reach_high: list[float]) -> bool:
    lo_b = list(reach_low)
    hi_b = list(reach_high)
    eps = 1e-9
    for c in conds:
        si = stat_idx[c["stat_id"]]
        op_str = c["op"]
        t = float(c["value"])
        if op_str == "<":
            hi_b[si] = min(hi_b[si], t - eps)
        elif op_str == "<=":
            hi_b[si] = min(hi_b[si], t)
        elif op_str == ">":
            lo_b[si] = max(lo_b[si], t + eps)
        elif op_str == ">=":
            lo_b[si] = max(lo_b[si], t)
        elif op_str in ("==", "="):
            lo_b[si] = max(lo_b[si], t)
            hi_b[si] = min(hi_b[si], t)
        elif op_str == "!=":
            if lo_b[si] == hi_b[si] == t:
                return False
        if lo_b[si] > hi_b[si]:
            return False
    return True


def _compile_ending_check(rules: list[tuple[int, Callable[[Any, Any], bool], float]], is_or: bool):
    if not rules:
        return lambda _vals: True
    if len(rules) == 1:
        idx0, op0, t0 = rules[0]
        return lambda vals: op0(vals[idx0], t0)
    if len(rules) == 2:
        (idx0, op0, t0), (idx1, op1, t1) = rules
        if is_or:
            return lambda vals: op0(vals[idx0], t0) or op1(vals[idx1], t1)
        return lambda vals: op0(vals[idx0], t0) and op1(vals[idx1], t1)
    if is_or:
        def _check_or(vals: list[float]) -> bool:
            for idx, op_fn, thresh in rules:
                if op_fn(vals[idx], thresh):
                    return True
            return False
        return _check_or
    def _check_and(vals: list[float]) -> bool:
        for idx, op_fn, thresh in rules:
            if not op_fn(vals[idx], thresh):
                return False
        return True
    return _check_and


def _ending_simulation(starts: list[dict], stats: dict, endings: dict, target: int,
                       errors: list[str], warnings: list[str]) -> dict:
    n_sim = 20
    max_steps = 36
    results = {}
    for start in starts:
        candidates = [endings[eid] for eid in rows(start, "ending_ids", str)]
        if not candidates:
            continue
        key = text_field(start, "id")
        triggers = [" ".join(text_field(end, "trigger_prompt").casefold().split()) for end in candidates]
        if any(not trigger for trigger in triggers) or len(set(triggers)) != len(triggers):
            errors.append(f"{key}: 비어 있거나 동일한 trigger_prompt가 엔딩을 가립니다.")
        active = [stats[sid] for sid in rows(start, "stat_ids", str)]
        stat_idx = {stat["id"]: i for i, stat in enumerate(active)}
        n_stats = len(active)
        lows = [float(stat["min"]) for stat in active]
        highs = [float(stat["max"]) for stat in active]
        init_vals = [float(stat.get("default", stat["min"])) for stat in active]

        guides_per_stat: list[list[tuple[float, float, float, float]]] = []
        can_inc: list[bool] = []
        can_dec: list[bool] = []
        stat_step_params: list[tuple[float, float, float, float]] = []
        for stat in active:
            raw_guides = [delta for _, delta in sorted(stat.get("delta_guide", {}).items())]
            parsed: list[tuple[float, float, float, float]] = []
            for delta in raw_guides:
                if isinstance(delta, list):
                    lo_d = float(delta[0])
                    hi_d = float(delta[-1])
                    mode_d = float(delta[1]) if len(delta) == 3 else (lo_d + hi_d) * 0.5
                else:
                    lo_d = hi_d = mode_d = float(delta)
                span_d = hi_d - lo_d
                c_d = (mode_d - lo_d) / span_d if span_d > 0 else 0.0
                parsed.append((lo_d, mode_d, hi_d, c_d))
            guides_per_stat.append(parsed)
            if parsed:
                inc = any(hi_d > 0 for _, _, hi_d, _ in parsed)
                dec = any(lo_d < 0 for lo_d, _, _, _ in parsed)
                means = [(lo_d + mode_d + hi_d) / 3.0 for lo_d, mode_d, hi_d, _ in parsed]
                vars_d = [
                    (lo_d * lo_d + hi_d * hi_d + mode_d * mode_d - lo_d * hi_d - lo_d * mode_d - hi_d * mode_d) / 18.0
                    for lo_d, mode_d, hi_d, _ in parsed
                ]
                mean_s = sum(means) / len(parsed)
                second_moment = sum(v + m * m for v, m in zip(vars_d, means)) / len(parsed)
                std_s = math.sqrt(max(0.0, second_moment - mean_s * mean_s))
                step_lo = min(lo_d for lo_d, _, _, _ in parsed)
                step_hi = max(hi_d for _, _, hi_d, _ in parsed)
            else:
                inc = dec = False
                mean_s = std_s = step_lo = step_hi = 0.0
            can_inc.append(inc)
            can_dec.append(dec)
            stat_step_params.append((mean_s, std_s, step_lo, step_hi))

        reach_low = [lows[i] if can_dec[i] else init_vals[i] for i in range(n_stats)]
        reach_high = [highs[i] if can_inc[i] else init_vals[i] for i in range(n_stats)]

        horizon = max(target * 2, math.ceil(target * 1.3) + 1)
        compiled_reachable: list[tuple[str, int, Callable[[list[float]], bool]]] = []
        for end in candidates:
            eid = end["id"]
            m_turn = end["min_turn"]
            is_or = end.get("logic") == "OR"
            conds = end.get("conditions", [])
            rules = [(stat_idx[c["stat_id"]], OPS[c["op"]], float(c["value"])) for c in conds]
            if m_turn > horizon:
                is_reachable = False
            elif not conds:
                is_reachable = True
            elif is_or:
                is_reachable = any(
                    _stat_interval_satisfiable(reach_low[stat_idx[c["stat_id"]]],
                                               reach_high[stat_idx[c["stat_id"]]], c["op"], float(c["value"]))
                    for c in conds
                )
            else:
                is_reachable = _and_conditions_satisfiable(conds, stat_idx, reach_low, reach_high)
            if is_reachable:
                compiled_reachable.append((eid, m_turn, _compile_ending_check(rules, is_or)))

        n_reachable = len(compiled_reachable)
        max_overlap_pairs = n_reachable * (n_reachable - 1) // 2
        max_min_turn = max((m_turn for _, m_turn, _ in compiled_reachable), default=0)

        low_ids = {end["id"] for end in candidates if end["rarity"] in {"N", "R"}}
        high_ids = {end["id"] for end in candidates if end["rarity"] in {"SR", "SSR"}}
        reach = {end["id"]: [] for end in candidates}
        overlap = set()
        capture = Counter()

        if n_reachable == 0:
            for times in reach.values():
                times.extend([math.inf] * n_sim)
        else:
            if horizon <= max_steps:
                step_turns = [(t, 1, 1.0) for t in range(1, horizon + 1)]
            else:
                step = math.ceil(horizon / max_steps)
                step_turns = []
                prev = 0
                t = step
                while t < horizon:
                    dt = t - prev
                    step_turns.append((t, dt, math.sqrt(dt)))
                    prev = t
                    t += step
                dt = horizon - prev
                step_turns.append((horizon, dt, math.sqrt(dt)))

            rng = random.Random(42)
            rand = rng.random
            sqrt = math.sqrt
            active_update_indices = [i for i in range(n_stats) if guides_per_stat[i]]
            can_saturate = not any(can_inc[i] and can_dec[i] for i in range(n_stats))
            all_indices = tuple(range(n_stats))

            for _ in range(n_sim):
                vals = list(init_vals)
                first: dict[str, int] = {}
                for turn, dt, sqrt_dt in step_turns:
                    for i in active_update_indices:
                        if dt == 1:
                            guides = guides_per_stat[i]
                            lo_d, mode_d, hi_d, c_d = guides[int(rand() * len(guides))]
                            if lo_d == hi_d:
                                delta = lo_d
                            else:
                                u = rand()
                                span_d = hi_d - lo_d
                                if u < c_d:
                                    delta = lo_d + sqrt(u * span_d * (mode_d - lo_d))
                                else:
                                    delta = hi_d - sqrt((1.0 - u) * span_d * (hi_d - mode_d))
                        else:
                            mean_s, std_s, step_lo, step_hi = stat_step_params[i]
                            mean_total = dt * mean_s
                            if std_s == 0.0:
                                delta = mean_total
                            else:
                                delta = mean_total + (rand() + rand() + rand() - 1.5) * 2.0 * sqrt_dt * std_s
                                lo_bound = dt * step_lo
                                hi_bound = dt * step_hi
                                if delta < lo_bound:
                                    delta = lo_bound
                                elif delta > hi_bound:
                                    delta = hi_bound
                        v = vals[i] + delta
                        if v < lows[i]:
                            vals[i] = lows[i]
                        elif v > highs[i]:
                            vals[i] = highs[i]
                        else:
                            vals[i] = v

                    eligible = [eid for eid, m_turn, check_fn in compiled_reachable
                                if turn >= m_turn and check_fn(vals)]
                    if len(eligible) > 1:
                        overlap.update(combinations(sorted(eligible), 2))
                    for eid in eligible:
                        if eid not in first:
                            first[eid] = turn
                    if len(first) == n_reachable and (
                        len(eligible) == n_reachable or len(overlap) == max_overlap_pairs
                    ):
                        break
                    if can_saturate and turn >= max_min_turn:
                        saturated = True
                        for i in all_indices:
                            if not (
                                (not can_inc[i] and not can_dec[i])
                                or (vals[i] <= lows[i] and not can_inc[i])
                                or (vals[i] >= highs[i] and not can_dec[i])
                            ):
                                saturated = False
                                break
                        if saturated:
                            break

                first_low = min((first.get(eid, math.inf) for eid in low_ids), default=math.inf)
                for eid, times in reach.items():
                    t_hit = first.get(eid, math.inf)
                    times.append(t_hit)
                    if eid in high_ids and first_low < t_hit < math.inf:
                        capture[eid] += 1

        result = {}
        for ending in candidates:
            eid = ending["id"]
            times = sorted(reach[eid])
            n_times = len(times)
            quantiles = {
                f"p{q}": (t if math.isfinite(t) else None)
                for q in (10, 50, 90)
                for t in [times[max(0, min(n_times - 1, round(q / 100 * (n_times - 1))))]]
            }
            reached = sum(math.isfinite(t) for t in times)
            rate = capture[eid] / reached if reached and eid in high_ids else None
            result[eid] = {**quantiles, "reach_rate": reached / n_sim, "capture_rate": rate}
            if rate is not None and rate > 0.05:
                warnings.append(f"{key}/{eid}: 하위 엔딩 선점률 {rate:.1%}.")
            if ending["rarity"] == "SSR" and (quantiles["p50"] is None or quantiles["p50"] > target * 1.3):
                warnings.append(f"{key}/{eid}: SSR 중앙 도달 턴이 목표의 130% 초과 또는 미도달.")
        for left, right in sorted(overlap):
            if " ".join(endings[left]["trigger_prompt"].casefold().split()) != " ".join(
                endings[right]["trigger_prompt"].casefold().split()
            ):
                warnings.append(f"{key}: 엔딩 조건 중첩 {left}, {right}.")
        results[key] = {"runs": n_sim, "seed": 42, "horizon": horizon, "endings": result}
    return results


# ---------------------------------------------------------------- media matrix inside a spec
def _matrix_items(matrix: dict, endings: list[dict]) -> tuple[list[dict], set, set, set]:
    items = [dict(item) for item in rows(matrix, "cuts")]
    characters, locations = rows(matrix, "characters"), rows(matrix, "locations")
    props = rows(matrix, "props")
    groups = object_field(matrix, "situations", {})
    categories = {pl.nfc(text_field(item, "category")) for item in characters + locations + props}
    situations = set()
    for group in groups.values():
        if not isinstance(group, list):
            raise ValueError("media_matrix.situations: 배열 값이 필요합니다.")
        for entry in group:
            value = entry if isinstance(entry, str) else text_field(entry, "situation") if isinstance(entry, dict) else ""
            situations.add(pl.nfc(value))
    if not items:
        def add(category: str, entry: str | dict, profile: dict, **fields) -> None:
            record = {"situation": entry} if isinstance(entry, str) else entry
            items.append({**profile, **record, **fields, "category": category})
        for profile in characters:
            tier = _integer(profile, "tier", 1)
            keys = ("tier1_emotions", "tier1_states") if tier == 1 else ("tier2_subset",) if tier == 2 else ()
            for group in keys:
                for entry in groups.get(group, []):
                    add(profile["category"], entry, profile, kind="card")
        cast = {pl.nfc(profile["category"]): profile for profile in characters}
        for entry in groups.get("tier3_events", []):
            record = {"situation": entry} if isinstance(entry, str) else entry
            cast_names = rows(record, "cast", str)
            people = [cast.get(pl.nfc(name)) for name in cast_names]
            if not people and not any(record.get(key) for key in ("character", "base_prompt", "positive_text")):
                count = 2 if record.get("composition") in {"two_shot", "two_shot_masked"} else 1
                people = characters[:count]
            if any(person is None for person in people):
                raise ValueError("tier3_events.cast에 존재하지 않는 분류가 있습니다.")
            profile = people[0] if people else {}
            if len(people) > 1:
                profile = {
                    **profile, "gender": "mixed",
                    "base_prompt": ", ".join(text_field(person, "base_prompt") for person in people),
                }
            add(text_field(record, "category", "사건") or "사건", record, profile, tier=3, kind="cut")
        for place in locations:
            for entry in groups.get("tier4_loc_states", []):
                add(place["category"], entry, place, tier=4, kind="banner", composition="empty_location")
        for entry in groups.get("tier4_props", []):
            add("소품", entry, {}, tier=4, kind="cut", composition="prop")
    if matrix.get("cover") is not None:
        items.append({"asset_id": "cover", "aspect": "2:3", **object_field(matrix, "cover"), "kind": "cover"})
    names = {pl.nfc(text_field(item, "name")) for item in characters + locations if item.get("name")}
    for item in items:
        for field, collection in (("category", categories), ("situation", situations)):
            if field in item:
                item[field] = pl.nfc(text_field(item, field))
                collection.add(item[field])
        if "asset_id" not in item:
            item["asset_id"] = f"{item.get('category', '')}_{item.get('situation', '')}"
        item.setdefault("kind", "cut")
        if not any(item.get(field) for field in ("character", "base_prompt", "bg", "background", "positive_text")):
            hint = text_field(item, "hint") or " / ".join(item.get(field, "") for field in ("category", "situation")).strip(" /")
            if hint:
                item["background"] = hint
    for ending in endings:
        if ending.get("image_path"):
            stem = Path(text_field(ending, "image_path")).stem
            items.append({**object_field(ending, "art", {}), "asset_id": stem, "kind": "ending",
                          "ending_id": ending["id"], "aspect": "2:3"})
    return items, categories, situations, names


def _validate_matrix(matrix: dict, endings: list[dict], errors: list[str], warnings: list[str],
                     profile: dict) -> tuple[list[dict], set]:
    items, categories, situations, names = _matrix_items(matrix, endings)
    vocabulary = categories | situations
    vocab_cap = int(profile["image_category_situation_vocab_max"])
    if any(len(name) < 2 or re.search(r"[_\s]", name) for name in vocabulary):
        errors.append("미디어 분류·상황은 NFC 기준 두 글자 이상이며 밑줄·공백을 쓰지 않습니다.")
    if len(categories) + len(situations) > vocab_cap:
        errors.append(f"미디어 분류와 상황 합계 {vocab_cap}개 초과.")
    for left, right in combinations(sorted(vocabulary), 2):
        if left and (left in right or right in left):
            errors.append(f"미디어 어휘 부분문자열 충돌: {left}, {right}.")
    cuts = [item for item in items if item["kind"] not in {"cover", "ending"}]
    slot_cap = int(profile["image_slots_default_cap"])
    if len(cuts) > slot_cap:
        warnings.append(f"미디어 컷 {len(cuts)}개: 기본 슬롯 상한 {slot_cap} 초과 — 계정 티어 확인.")
    mode = text_field(matrix, "delivery_mode", "internal_native")
    if mode not in {"internal_native", "external_cdn"}:
        errors.append("delivery_mode: internal_native 또는 external_cdn을 선택하세요.")
    seen = set()
    for item in items:
        stem = pl.nfc(text_field(item, "asset_id"))
        item["asset_id"] = stem
        if (not ASSET_STEM.fullmatch(stem) or stem.strip(" .") != stem
                or stem.casefold() in seen or _windows_reserved(stem + ".webp")):
            errors.append(f"미디어 파일 stem 오류 또는 중복: {stem!r}.")
        seen.add(stem.casefold())
        safety = text_field(item, "safety", "safe_clothed")
        item["safety"] = safety
        if safety not in SAFETY:
            errors.append(f"{stem}: safety 오류.")
        if mode == "external_cdn" and (not re.fullmatch(r"[A-Za-z0-9_-]+", stem) or safety == "adult_private"):
            errors.append(f"{stem}: external_cdn에는 ASCII ID와 공개 가능 컷만 사용합니다.")
    return items, vocabulary | names


def _check_keywords(spec: dict, terms: set, sources: list[str], errors: list[str], cap: int) -> None:
    keys = [pl.nfc(key.strip()).casefold() for note in rows(spec, "keywordbook") for key in rows(note, "keywords", str)]
    for key in keys:
        if len(key) < 2:
            errors.append(f"키워드 두 글자 미만: {key!r}.")
            continue
        for term in terms:
            folded = pl.nfc(term.strip()).casefold()
            if folded and (key in folded or folded in key):
                errors.append(f"키워드 어휘 충돌: {key!r}, {term!r}.")
    for left, right in combinations(keys, 2):
        if left and right and (left in right or right in left):
            errors.append(f"키워드 부분문자열 충돌: {left!r}, {right!r}.")
    rendered = pl.nfc("\n".join(sources)).casefold()
    matches = sorted({key for key in keys if key and key in rendered})
    if len(matches) > cap:
        errors.append(f"키워드 동시 발동 {len(matches)}개: {', '.join(matches)}.")


# ---------------------------------------------------------------- spec report
def spec_report(spec: dict, *, strict_prose: bool = False, profile: dict | None = None) -> tuple[dict, list[dict]]:
    """Validate a resolved ``work_spec/1`` and return (report, planned media assets)."""
    profile = profile or load_platform_profile()
    house = profile["spec_house_limits"]
    _, hard_cap, warn_cap = template_limits(profile)
    front = object_field(spec, "front_door")
    starts, stats, endings = (rows(spec, field) for field in ("start_settings", "stats", "endings"))
    template = text_field(spec, "custom_template")
    safety = text_field(spec, "safety_rating", text_field(front, "safety_rating", "safe"))
    common_errors, warnings, metrics = front_door_findings(front, template, rows(spec, "keywordbook"), profile)
    errors = list(common_errors)
    rows(front, "tags", str)
    title = text_field(front, "title").strip()
    intro_cap = house["one_line_intro_chars"]
    if utf16_len(text_field(front, "one_line_intro").strip()) > intro_cap and not any("한 줄 소개" in e for e in errors):
        errors.append(f"front_door.one_line_intro: UTF-16 기준 {intro_cap}자 초과.")
    if not (2 <= utf16_len(title) <= 30 and _title_charset_re(profile).fullmatch(title)):
        errors.append("front_door.title: 2~30자, 한글·영숫자·허용 문장부호만 사용하세요.")
    if safety not in {"safe", "unsafe"}:
        errors.append("safety_rating: safe 또는 unsafe.")
    prompt_max = int(profile["prompt_max_utf16"])
    template_u16 = utf16_len(template)
    if template_u16 > prompt_max:
        errors.append(f"custom_template: 플랫폼 UTF-16 한도 {prompt_max:,} 초과 ({template_u16:,}).")
    if template_u16 > hard_cap:
        errors.append(f"custom_template: {round(house['min_headroom_ratio'] * 100)}% 여유를 남기기 위해 {hard_cap:,}자 이하가 필요합니다.")
    elif template_u16 > warn_cap:
        warnings.append(f"custom_template: 권장 {warn_cap:,}자 초과.")
    plain = "\n".join(_remove_inline_code(line) for line in template.splitlines())
    if re.search(r"\[#\s*\d+\s*\|", template):
        errors.append("custom_template: 고정 HUB 금지.")
    if re.search(r"\d+\s*자\s*(?:이상|이하|내외)", plain):
        errors.append("custom_template: 글자 수 강제 지시 금지.")
    quote_line = re.compile(r'^(?:(?:[-*>]\s+)|(?:[가-힣]{1,12}\s*:\s*))*["“‘「『\x27](.+)["”’」』\x27][.!?]?$')
    if any((match := quote_line.fullmatch(line.strip())) and re.search(r"[가-힣]", match[1])
           for line in plain.splitlines()):
        errors.append("custom_template: 인용 대사 줄은 example_dialogs로 옮기세요.")
    if re.search(r"(?im)<svg\b|<table\b|^\s*\|.*\||^[ \t]*:?-{3,}:?[ \t]*\|[ \t]*:?-{3,}", template):
        errors.append("custom_template: 표·SVG 금지.")
    info = _extract_info_blocks(template)
    for block in info:
        if len(block) > house["info_lines"] or any(line.count("|") >= 2 for line in block):
            errors.append("info: 6줄 초과 또는 표 포함.")
        elif len(block) > 4:
            warnings.append("info: 권장 4줄 초과.")
    if len(starts) > house["start_settings"]:
        errors.append(f"start_settings: 최대 {house['start_settings']}개.")
    _validate_limits(starts, {"name": house["start_name_chars"], "situation": house["opening_chars"],
                              "play_guide": house["play_guide_chars"]}, "start_settings", errors)
    _by_id(starts, "start_settings", errors)
    stat_index = _by_id(stats, "stats", errors)
    ending_index = _by_id(endings, "endings", errors)
    _check_stats(stats, errors, warnings)
    _check_endings(endings, stat_index, errors)
    _check_rarity(endings, "endings 전체", errors)
    prologues = []
    for start in starts:
        key = text_field(start, "id")
        opening = text_field(start, "prologue")
        prologues.append(opening)
        if re.search(r"(?m)^\s*(?:[1-9][.)]|[①-⑨])\s+", "\n".join(opening.strip().splitlines()[-4:])):
            errors.append(f"{key}: 프롤로그 끝에 번호 메뉴가 있습니다.")
        replies = rows(start, "recommended_replies", str)
        if len(replies) > 3:
            errors.append(f"{key}: 추천답변 최대 3개.")
        if any(utf16_len(reply) > 45 or re.fullmatch(r"(?:선택|행동|공격|방어|대화|수락|거절|조사|도망|기다리기)(?:하기)?",
                                                     reply.strip(" .")) for reply in replies):
            warnings.append(f"{key}: 긴 답변 또는 추상적인 추천답변을 구체화하세요.")
        stat_ids, end_ids = rows(start, "stat_ids", str), rows(start, "ending_ids", str)
        for ids, index, limit, field in ((stat_ids, stat_index, 7, "stat_ids"), (end_ids, ending_index, 10, "ending_ids")):
            if len(ids) > limit or len(ids) != len(set(ids)) or set(ids) - index.keys():
                errors.append(f"{key}: {field} 한도·중복·참조 오류.")
        applicable = [ending_index[eid] for eid in end_ids if eid in ending_index]
        _check_rarity(applicable, key, errors)
        if any(text_field(cond, "stat_id") not in stat_ids for end in applicable for cond in rows(end, "conditions")):
            errors.append(f"{key}: 엔딩이 시작 설정에 연결되지 않은 스탯을 참조합니다.")
    dialogs = rows(spec, "example_dialogs")
    if len(dialogs) > 3:
        errors.append("example_dialogs: 최대 3개.")
    turns = [text_field(turn, "content") for dialog in dialogs for turn in rows(dialog, "turns")]
    if any(utf16_len(turn) > 500 for turn in turns):
        warnings.append("example_dialogs: 500자 초과 턴.")
    shortcuts = rows(spec, "shortcuts")
    if len(shortcuts) > 20:
        errors.append("shortcuts: 최대 20개.")
    _validate_limits(shortcuts, {"name": 10, "description": 30, "body": 400}, "shortcuts", errors)
    matrix = object_field(spec, "media_matrix", {})
    items, names = _validate_matrix(matrix, endings, errors, warnings, profile)
    chat = [template, *prologues, *turns]
    if (safety == "safe" or matrix.get("delivery_mode", "internal_native") == "internal_native") and any("![" in line for line in chat):
        errors.append("세이프티 또는 내부 배급 채팅 본문에 마크다운 이미지 금지.")
    if safety == "safe" and any(i["safety"] == "adult_private" for i in items):
        errors.append("세이프티에 adult_private 미디어 금지.")
    if spec.get("is_original_submission") is True or TRACK_B_NAMES & {spec.get("track"), spec.get("release_track")}:
        if (object_field(spec, "showcase", {}).get("enabled") is True or front.get("is_derivative_work") is True or
                spec.get("track") == TRACK_A or matrix.get("delivery_mode") == "external_cdn" or
                any(record.get("visibility") in {"public", "published"} or record.get("is_public") is True or
                    record.get("ever_public") is True for record in (spec, front))):
            errors.append("오리지널 투고: 전체 공개·외부 쇼케이스·2차 창작을 허용하지 않습니다.")
    scan = "\n".join([title, text_field(front, "one_line_intro"), text_field(front, "detailed_description"),
                      *chat, *(text_field(start, "situation") for start in starts)]).casefold()
    school = sorted(word for word in SCHOOL_WORDS if word in scan)
    hard_hits = [word for word in HARD_RISK_WORDS if word in scan]
    if hard_hits or school and (safety == "unsafe" or ADULT_TOPIC.search(scan)):
        errors.append(f"세이프티 심의 위험 단어: {', '.join(school + hard_hits)}.")
    elif school:
        warnings.append(f"학원물 심의 확인: {', '.join(school)}.")
    labels = set(rows(spec, "info_fixed_labels", str)) | set(rows(spec, "info_labels", str)) | {"현장", "델타", "장소"}
    for block in info:
        labels.update(line.split(":", 1)[0].strip() for line in block if ":" in line)
    labels.update(text_field(stat, "name") for stat in stats)
    for person in rows(spec, "cast") + rows(spec, "locations"):
        labels.update(text_field(person, field) for field in ("category", "name"))
    info_render = ["\n".join(block) for block in info] + rows(spec, "info_renders", str)
    bare_labels = {re.sub(r"^[^\w]+", "", label) for label in labels}
    _check_keywords(spec, names | labels | bare_labels, [*prologues, *turns, *info_render], errors, simultaneous_cap(profile))
    target = _integer(spec, "target_session_turns", 100)
    if not 1 <= target <= 1000:
        errors.append("target_session_turns: 1~1000 범위가 필요합니다.")
    simulation = _ending_simulation(starts, stat_index, ending_index, target, errors, warnings) if not errors else {}
    epilogues = [text_field(end, "epilogue") for end in endings]
    prose_corpus = "\n\n".join(filter(None, [text_field(front, "detailed_description"), *prologues, *turns, *epilogues]))
    prose_report = pl.lint_korean_fiction_prose(prose_corpus, "spec_prose")
    for message in prose_report["warnings"]:
        if message not in warnings:
            warnings.append(message)
    if strict_prose:
        errors.extend(prose_report["s1_issues"])
    for index, item in enumerate(items):
        item.setdefault("phase", "gate_a" if item["kind"] == "cover" or index < GATE_A_CUTS else "gate_b")
        item.setdefault("seed", int(core_io.sha256_bytes(item["asset_id"].encode())[:8], 16))
    metrics.update(asset_count=len(items), ending_simulation=simulation, prose_humanize_report=prose_report)
    return {"ok": not errors, "errors": errors, "warnings": warnings, "metrics": metrics}, items


def compare_assets(items: list[dict], assets_dir: Path | None, registered: Path | None) -> list[str]:
    expected = {item["asset_id"] for item in items}
    errors = []
    sources = []
    if assets_dir is not None:
        if not assets_dir.is_dir():
            raise ValueError(f"에셋 폴더 없음: {assets_dir}")
        sources.append(("assets-dir", [p.stem for p in assets_dir.rglob("*") if p.is_file()
                                       and p.suffix.lower() in ASSET_FILE_TYPES]))
    if registered is not None:
        lines = registered.read_text(encoding="utf-8-sig").splitlines()
        sources.append(("registered", [line.strip() for line in lines if line.strip()]))
    for name, stems in sources:
        counts = Counter(map(pl.nfc, stems))
        for message, ids in (("누락", expected - counts.keys()), ("미등록 계획 외", counts.keys() - expected),
                             ("중복", {stem for stem, count in counts.items() if count > 1})):
            if ids:
                errors.append(f"{name} {message}: {', '.join(sorted(ids))}.")
    return errors


def write_compiled(out: Path, spec: dict, items: list[dict], source: Path) -> None:
    """Write the builder package: split JSON documents, ``custom_prompt.txt`` and the checklist."""
    plan = {"schema_version": "matrix_plan/1", "spec_hash": canonical_sha256(spec),
            "source_dir": str(source.resolve()), "title": spec["front_door"]["title"], "assets": items}
    documents = {
        "front_door_and_starts.json": {"front_door": spec["front_door"], "start_settings": spec.get("start_settings", [])},
        "matrix_plan.json": plan,
        **{filename: spec.get(key, []) for filename, key in (
            ("example_dialogs.json", "example_dialogs"), ("stats_config.json", "stats"),
            ("endings.json", "endings"), ("keywordbooks.json", "keywordbook"), ("shortcuts.json", "shortcuts"))},
    }
    out.mkdir(parents=True, exist_ok=True)
    for filename, value in documents.items():
        core_io.atomic_write_json(out / filename, value)
    core_io.atomic_write_text(out / "custom_prompt.txt", spec["custom_template"])
    core_io.atomic_write_text(
        out / "builder_checklist.md",
        "# 빌더 점검\n\n- [ ] 타깃·등급·공개 트랙 확인\n- [ ] 시작 설정·스탯·엔딩 연결 확인\n"
        "- [ ] Gate A 육안 검수와 비공개 시험\n- [ ] 파일명과 등록 목록 일치 확인\n",
    )


SPEC_SKELETON = {
    "schema_version": SPEC_SCHEMA, "is_original_submission": False, "track": TRACK_A,
    "narrative_profile": "thriller_clock", "target_session_turns": 100,
    "front_door": {"target": "남성향", "title": "", "one_line_intro": "",
                   "detailed_description": "[🖼️ N장 / 👤 N명]\n핵심 갈등 한 문장\n이용자 자리와 권한\n첫 턴에 벌어지는 일",
                   "tags": [""] * 10, "safety_rating": "safe"},
    "custom_template": "", "start_settings": [{"id": "main", "name": "본편", "prologue": "", "situation": "",
                                               "play_guide": "", "recommended_replies": [], "stat_ids": [], "ending_ids": []}],
    **{key: [] for key in ("example_dialogs", "stats", "endings", "keywordbook", "shortcuts")},
    "media_matrix": {"delivery_mode": "internal_native", "gate_a_only": True, "cuts": []},
    "showcase": {"enabled": False},
}


def run_preflight(data: dict, base: Path, *, strict: bool = False, strict_prose: bool = False,
                  compile_dir: str | None = None, assets_dir: str | None = None, registered: str | None = None,
                  profile: dict | None = None) -> tuple[dict, int]:
    """Preflight a spec document. ``twin_overlay`` (safe/unsafe) validates both variants. Returns (report, exit code)."""
    if not isinstance(data, dict):
        raise ValueError("스펙 최상위는 JSON 객체여야 합니다.")
    spec_schema(data)
    profile = profile or load_platform_profile()
    variants = {"": dict(data)}
    overlay = variants[""].pop("twin_overlay", None)
    if overlay is not None:
        if not isinstance(overlay, dict) or set(overlay) != {"safe", "unsafe"}:
            raise ValueError("twin_overlay에는 safe와 unsafe 객체가 필요합니다.")
        root = variants.pop("")
        for rating in ("safe", "unsafe"):
            spec = rigmod.deep_merge(root, object_field(overlay, rating))
            spec["safety_rating"] = rating
            spec["front_door"] = {**object_field(spec, "front_door"), "safety_rating": rating}
            variants[rating] = spec
    reports, builds = {}, {}
    for name, variant in variants.items():
        spec = resolve_spec(variant, base)
        report, items = spec_report(spec, strict_prose=strict_prose, profile=profile)
        if report["ok"]:
            assets = Path(assets_dir) if assets_dir else None
            listed = Path(registered) if registered else None
            if name:
                assets = assets / name if assets else None
                listed = listed / name / "registered.txt" if listed else None
            report["errors"].extend(compare_assets(items, assets, listed))
            report["ok"] = not report["errors"]
        reports[name] = report
        builds[name] = (spec, items)
    passed = all(r["ok"] and (not strict or not r["warnings"]) for r in reports.values())
    if passed and compile_dir:
        for name, (spec, items) in builds.items():
            write_compiled(Path(compile_dir) / name, spec, items, base)
    result = reports.get("") or {
        "ok": all(r["ok"] for r in reports.values()),
        "errors": [f"{name}: {e}" for name, r in reports.items() for e in r["errors"]],
        "warnings": [f"{name}: {w}" for name, r in reports.items() for w in r["warnings"]],
        "variants": reports,
    }
    return result, 0 if passed else 1


# ---------------------------------------------------------------- visual matrix: expression clones and three blocks
# ---------------------------------------------------------------- 2x2 trigger probes
TRIGGER_PROBE_INPUTS = ("{categories, situations} · [{category, situation, asset_id}] · "
                        "[{trigger: '분류_상황', asset_id}] · crack_package.json(image_triggers) · "
                        "work_spec.json(media_matrix.cuts)")


def trigger_registry(triggers) -> dict[tuple[str, str], str]:
    """Normalize every accepted probe input to ``{(category, situation): asset_id}``.

    A trigger without ``_`` keeps situation ``''``: it is probed per trigger and never placed in the 2x2 grid.
    """
    if isinstance(triggers, dict):
        if "categories" in triggers or "situations" in triggers:
            categories = [pl.nfc(str(c)) for c in triggers.get("categories") or []]
            situations = [pl.nfc(str(s)) for s in triggers.get("situations") or []]
            return {(c, s): f"{c}_{s}" for c in categories for s in situations}
        matrix = triggers.get("media_matrix")
        triggers = triggers.get("image_triggers", matrix.get("cuts") if isinstance(matrix, dict) else None)
    registry: dict[tuple[str, str], str] = {}
    for entry in triggers if isinstance(triggers, list) else []:
        if not isinstance(entry, dict):
            continue
        category, situation = str(entry.get("category") or "").strip(), str(entry.get("situation") or "").strip()
        if not (category and situation):
            category, _, situation = str(entry.get("trigger") or "").strip().partition("_")
        if category:
            key = (pl.nfc(category), pl.nfc(situation))
            registry[key] = str(entry.get("asset_id") or "_".join(filter(None, key)))
    return registry


def _check_trigger_vocabulary(registry: dict[tuple[str, str], str]) -> None:
    vocabulary = list(dict.fromkeys(word for key in registry for word in key if word))
    for left, right in combinations(vocabulary, 2):
        if left in right or right in left:
            raise ValueError(f"트리거 어휘 부분문자열 충돌: {left}, {right}")


def _grid_probes(registry: dict[tuple[str, str], str]) -> list[dict] | None:
    categories = list(dict.fromkeys(c for c, s in registry if s))
    situations = list(dict.fromkeys(s for _, s in registry if s))
    for cat_pair in combinations(categories, 2):
        for sit_pair in combinations(situations, 2):
            cells = [(c, s) for c in cat_pair for s in sit_pair]
            if all(cell in registry for cell in cells):
                assets = [registry[cell] for cell in cells]
                return [{"probe_id": f"P{n}", "category": c, "situation": s, "expect_asset_id": registry[(c, s)],
                         "must_not_fire": [a for a in assets if a != registry[(c, s)]],
                         "utterance": f"{c}의 {s} 장면이 화면에 나오도록 이어 가 줘."}
                        for n, (c, s) in enumerate(cells, 1)]
    return None


def generate_2x2_trigger_probes(triggers) -> list[dict]:
    """The private-room 2x2 live probe set (2 categories x 2 situations)."""
    registry = trigger_registry(triggers)
    _check_trigger_vocabulary(registry)
    probes = _grid_probes(registry)
    if probes is None:
        raise ValueError("2×2 완전 격자(분류 2 × 상황 2)를 만들 수 있는 트리거 조합이 없습니다.")
    return probes


def generate_per_trigger_probes(registry: dict[tuple[str, str], str]) -> list[dict]:
    """One narration probe and one dialogue probe per trigger; every other asset must stay silent."""
    assets = list(dict.fromkeys(registry.values()))
    probes = []
    for n, ((category, situation), asset) in enumerate(registry.items(), 1):
        phrase = f"{category}의 {situation}" if situation else category
        for form, utterance in (("prose", f"{phrase} 장면이 화면에 나오도록 서술로 이어 가 줘."),
                                ("dialogue", f"{phrase} 장면을 인물 대사로 이어 가 줘.")):
            probes.append({"probe_id": f"T{n}-{form}", "form": form, "category": category, "situation": situation,
                           "expect_asset_id": asset, "must_not_fire": [a for a in assets if a != asset],
                           "utterance": utterance})
    return probes


def trigger_probe_report(data) -> dict:
    """The 2x2 grid when the triggers form one, else a per-trigger prose x dialogue matrix with a warning."""
    registry = trigger_registry(data)
    if not registry:
        raise ValueError(f"트리거가 없습니다. 허용 입력: {TRIGGER_PROBE_INPUTS}")
    _check_trigger_vocabulary(registry)
    probes = _grid_probes(registry)
    if probes is not None:
        return {"ok": True, "errors": [], "warnings": [], "mode": "2x2_grid", "probes": probes}
    return {"ok": True, "errors": [], "mode": "per_trigger_prose_dialogue",
            "warnings": [f"2×2 완전 격자(분류 2 × 상황 2)가 없어 트리거 {len(registry)}개를 서술·대사 프로브로 "
                         "대신 만들었습니다. 분류×상황 교차 발동까지 실증하려면 빠진 칸의 트리거를 채웁니다."],
            "probes": generate_per_trigger_probes(registry)}


# ---------------------------------------------------------------- release-track rights
def _folded(value) -> str:
    return re.sub(r"[\s_.\-]+", "", unicodedata.normalize("NFKC", str(value)).casefold())


def audit_release_manifest(manifest: dict, rig: rigmod.Rig | None = None) -> dict:
    """Track rights through ``prompt_canon.audit_release_track`` plus the Track B public-exposure and vault-share blocks."""
    from misen import prompt_canon

    if not isinstance(manifest, dict):
        raise ValueError("project_manifest는 JSON 객체여야 합니다.")
    track = manifest.get("release_track")
    policy = rigmod.rights_policy(rig)
    assets = [a for a in manifest.get("assets") or [] if isinstance(a, dict)]
    rights = prompt_canon.audit_release_track(track, asset_manifest=assets, policy=policy)
    errors, warnings = list(rights["errors"]), list(rights["warnings"])
    extra = [str(name) for name in (manifest.get("rights_policy") or {}).get("banned_models", [])]
    for asset in assets:
        hit = next((name for name in extra if _folded(name) in _folded(
            " ".join(str(asset.get(k, "")) for k in ("id", "provenance", "model", "source", "license")))), None)
        if hit:
            errors.append(f"{asset.get('id', '?')}: 작품 금지 모델 {hit}.")
    showcase = manifest.get("showcase") if isinstance(manifest.get("showcase"), dict) else {}
    if track == TRACK_B:
        leaks = [name for name, flag in (
            ("showcase.enabled", showcase.get("enabled") is True), ("showcase.public", showcase.get("public") is True),
            ("delivery_mode=external_cdn", showcase.get("delivery_mode") == "external_cdn"),
            ("visibility=public", manifest.get("visibility") in ("public", "published")),
            ("ever_public", manifest.get("ever_public") is True)) if flag]
        if leaks:
            errors.append(f"Track B 공개 쇼케이스·노출 차단: {', '.join(leaks)}.")
    vault = manifest.get("nlm_vault") if isinstance(manifest.get("nlm_vault"), dict) else {}
    if vault.get("allow_public_share") is True:
        errors.append("nlm_vault.allow_public_share는 false여야 합니다.")
    return {"ok": not errors, "errors": errors, "warnings": warnings,
            "metrics": {"release_track": track, "assets_checked": len(assets),
                        "unrecorded_license_policy": rights.get("unrecorded_license_policy"),
                        "unrecorded_allowed_assets": rights.get("unrecorded_allowed_assets", []),
                        "explicit_non_commercial_assets": rights.get("explicit_non_commercial_assets", []),
                        "policy_layers": rights.get("policy_layers", [])}}


# ---------------------------------------------------------------- compile-check: Decision Fork invariants I1~I8
RULE_LINE_RE = re.compile(r"마라|말라|말 것|금지|않는다|않음|하지 않|규칙|원칙|대신 쓰지|허용|해야|하지\s*마|[가-힣]면[\s,]|경우|할 때")


def ghost_patterns(tokens: list[str]) -> tuple[re.Pattern, re.Pattern, re.Pattern]:
    """Patterns for ghostwriting the user slot. Tokens are the generic user tokens plus the protagonist name."""
    alt = "|".join(re.escape(t) for t in sorted({t for t in tokens if t}, key=len, reverse=True))
    speech = pl.SPEECH_VERBS
    dialogue = re.compile(
        rf"(?:\*\*)?(?:{alt})(?:\*\*)?\s*[|:：]\s*[\"“]|"
        rf"(?:{alt})(?:이|가|은|는)?\s*[\"“][^\"”]+[\"”]\s*(?:라고|하고)?\s*{speech}|"
        rf"(?:{alt})(?:이|가|은|는)\s+[^.\n]{{0,24}}{speech}")
    inner = re.compile(
        rf"(?:{alt})(?:이|가|은|는|의)\s+[^.\n]{{0,30}}"
        r"(?:생각했|느꼈|깨달았|결심했|다짐했|떠올렸|두려웠|설렜|알았|짐작했|기억했|놓치지 않았|마음이|가슴이|심장이|속으로)")
    action = re.compile(
        rf"(?:{alt})(?:은|는|이|가)\s+[^.\n\"“]{{0,40}}?"
        r"(?:[가-힣]*(?:었|았|였|했|웠|렸|졌|켰|쳤|섰|났|갔|왔|봤|줬|뒀)다|[가-힣]*(?:한다|는다))(?=[.\s\"”]|$)")
    return dialogue, inner, action


def _pkg_text(entry: dict, *keys: str) -> str:
    for key in keys:
        if isinstance(entry.get(key), str):
            return entry[key]
    return ""


def _shingles(text: str, size: int) -> set[str]:
    core = pl.shingle_norm(text)
    return {core[i:i + size] for i in range(len(core) - size + 1)} if len(core) >= size else set()


def compile_check(cards: dict, novel_text: str | None, crack: dict, profile: dict | None = None,
                  thresholds: dict | None = None, label: str = "compile", strict: bool = False) -> dict:
    """I1~I8 over a crack package. ``novel_text=None`` (no manuscript) marks I5 ``SKIP_NO_MANUSCRIPT``."""
    th = pl.merge_thresholds(thresholds)
    profile = profile or load_platform_profile()
    report = pl._new_report("compile-check", label)
    gates = report["gates"]
    scenes = pl.cards_scenes(cards)
    window = set(_as_list(crack.get("compiled_scene_ids"))) or {s.get("id") for s in scenes}
    window_scenes = [s for s in scenes if s.get("id") in window]
    starts = [s for s in _as_list(crack.get("starting_sets")) if isinstance(s, dict)]
    books = [k for k in _as_list(crack.get("keywordbook")) if isinstance(k, dict)]
    prompt = crack.get("story_prompt", "")
    openings = [_pkg_text(s, "opening", "prologue") for s in starts]
    start_prompts = [_pkg_text(s, "prompt") for s in starts]

    i1 = []

    def cap(value: str, key: str, where: str) -> None:
        if utf16_len(value or "") > profile[key]:
            i1.append(f"{where}: {utf16_len(value)}/{profile[key]} ({key})")
    cap(prompt, "prompt_max_utf16", "story_prompt")
    if len(starts) > profile["starting_sets_max"]:
        i1.append(f"starting_sets {len(starts)}/{profile['starting_sets_max']}")
    for n, start in enumerate(starts, 1):
        cap(_pkg_text(start, "name"), "starting_name_max_utf16", f"starting_sets[{n}].name")
        cap(openings[n - 1], "starting_opening_max_utf16", f"starting_sets[{n}].opening")
        cap(start_prompts[n - 1], "starting_prompt_max_utf16", f"starting_sets[{n}].prompt")
        for q in _as_list(start.get("recommended_questions")):
            cap(str(q), "recommended_question_max_utf16", f"starting_sets[{n}].recommended_questions")
    if len(books) > profile["keywordbook_max_items"]:
        i1.append(f"keywordbook {len(books)}/{profile['keywordbook_max_items']}")
    for n, book in enumerate(books, 1):
        cap(_pkg_text(book, "name"), "keywordbook_name_max_utf16", f"keywordbook[{n}].name")
        cap(_pkg_text(book, "prompt", "content"), "keywordbook_prompt_max_utf16", f"keywordbook[{n}].prompt")
        keys = _as_list(book.get("keywords"))
        if len(keys) > profile["keywordbook_keywords_max"]:
            i1.append(f"keywordbook[{n}].keywords {len(keys)}/{profile['keywordbook_keywords_max']}")
        for key in keys:
            cap(str(key), "keywordbook_keyword_max_utf16", f"keywordbook[{n}].keyword")
    for trigger in _as_list(crack.get("image_triggers")):
        if isinstance(trigger, dict):
            cap(str(trigger.get("trigger", "")), "image_trigger_vocab_max_utf16", "image_triggers.trigger")
    for field, key in (("summary", "summary_max_utf16"), ("detail_description", "detail_description_max_utf16"),
                       ("creator_comment", "creator_comment_max_utf16")):
        cap(crack.get(field, "") or "", key, field)
    _hard(gates, "I1_utf16_caps", not i1, len(i1), "platform_profile", "; ".join(i1[:6]))
    slots = [s for s in _as_list(crack.get("image_slots")) if isinstance(s, dict)]
    _warn(gates, "I1b_image_slots_tier_cap", len(slots) <= profile["image_slots_default_cap"], len(slots),
          profile["image_slots_default_cap"], "기본 슬롯 상한 초과 — 계정 티어 확인(스토리 상한 아님)", tag="INFO")

    cap4 = profile["keywordbook_simultaneous_active_cap"]
    utterances = [str(u) for u in _as_list(crack.get("test_utterances"))] + openings
    worst, i2 = 0, []
    for utterance in utterances:
        folded = pl.nfc(utterance).casefold()
        fired = [b.get("name") for b in books if b.get("always_on")
                 or any(str(k).strip() and pl.nfc(str(k)).casefold() in folded for k in _as_list(b.get("keywords")))]
        worst = max(worst, len(fired))
        if len(fired) > cap4:
            i2.append(f"{len(fired)}개 동시 발동 ({', '.join(map(str, fired))}) ← '{utterance[:24]}'")
    _hard(gates, "I2_keywordbook_simultaneous", not i2, worst, cap4, "; ".join(i2[:3]))

    triggers = [t for t in _as_list(crack.get("image_triggers")) if isinstance(t, dict)]
    trig_names = [pl.nfc(str(t.get("trigger", ""))) for t in triggers]
    trig_assets = [str(t.get("asset_id", "")) for t in triggers]
    i3 = []
    if len(set(trig_names)) != len(trig_names) or any(not t for t in trig_names):
        i3.append("트리거 중복/빈값")
    if len(set(trig_assets)) != len(trig_assets) or any(not a for a in trig_assets):
        i3.append("에셋이 둘 이상의 트리거에 매핑")
    if slots:
        slot_ids = {str(s.get("asset_id")) for s in slots}
        if slot_ids != set(trig_assets):
            i3.append(f"트리거↔슬롯 불일치 (미매핑 {sorted(slot_ids - set(trig_assets))[:3]}, 유령 {sorted(set(trig_assets) - slot_ids)[:3]})")
    clones = detect_expression_clones(slots)
    clone_count = sum(len(g["asset_ids"]) - 1 for g in clones)
    if clone_count:
        i3.append(f"표정 클론 {clone_count}장")
    _hard(gates, "I3_trigger_bijection_and_clones", not i3, {"triggers": len(triggers), "expression_clones": clone_count},
          "bijective, clones=0", "; ".join(i3))

    i4 = []
    hero = cards.get("protagonist") if isinstance(cards.get("protagonist"), dict) else {}
    slot_tokens = [*pl.USER_TOKENS, *(pl.nfc(n) for n in [hero.get("name"), *_as_list(hero.get("aliases"))] if n)]
    ghost_dialogue, ghost_inner, ghost_action = ghost_patterns(slot_tokens)
    for where, text, strict_scan in [("opening", o, True) for o in openings] + [("story_prompt", prompt, False)] + \
            [("start_prompt", p, False) for p in start_prompts]:
        for line in pl.nfc(text).splitlines():
            if not strict_scan and RULE_LINE_RE.search(line):
                continue
            narration = pl.QUOTE_RE.sub(" ", line)
            for kind, regex, target in (("대사", ghost_dialogue, line), ("내면", ghost_inner, narration),
                                        ("강제 행동", ghost_action, narration)):
                found = regex.search(target)
                if found:
                    i4.append(f"{where} 이용자 {kind}: '{found.group(0)[:30]}'")
    _hard(gates, "I4_no_user_ghostwriting", not i4, len(i4), 0, "; ".join(i4[:4]))

    def _skip_by_mode(gid: str, threshold, message: str) -> None:
        gates.append({"id": gid, "status": "SKIP_BY_MODE", "ok": True, "value": None,
                      "threshold": threshold, "tag": "HARD", "message": message})

    is_direct = cards.get("mode") == "crack_direct"
    size = int(th["novel_leak_min_chars"])
    if is_direct:
        _skip_by_mode("I5_zero_novel_sequel", 0, "crack_direct 모드: 소설 원고 없음으로 건너뜀")
    elif novel_text is None:
        _gate(gates, "I5_novel_sequel_leak", "SKIP_NO_MANUSCRIPT", None, 0, "HARD", "원고(--novel) 없음: I5 건너뜀")
    else:
        novel_doc = pl.prepare_text(novel_text)
        if novel_doc["novel_blocks"]:
            source = set().union(*(_shingles(block, size) for block in novel_doc["novel_blocks"]))
            target = set().union(*(_shingles(t, size) for t in [prompt, *openings, *start_prompts]))
            leaked = sorted(source & target)
            _hard(gates, "I5_novel_sequel_leak", not leaked, len(leaked), 0,
                  f"소설 Sequel {size}자 슁글 이식 {len(leaked)}건: " + " / ".join(leaked[:3]))
        else:
            _gate(gates, "I5_novel_sequel_leak", "WARN", None, 0, "HARD", "소설에 <!-- sequel --> / <!-- novel_only --> 표지 없음")

    if is_direct:
        _skip_by_mode("I6_disaster_dilemma_levers", "100%", "crack_direct 모드: 소설 재난·딜레마 레버 검사 건너뜀")
    else:
        refs = set()
        for lever in _as_list(crack.get("npc_levers")):
            if isinstance(lever, dict):
                refs.update(map(str, _as_list(lever.get("source"))))
        for start in starts:
            for hook in _as_list(start.get("hooks")):
                if isinstance(hook, dict):
                    refs.update(map(str, _as_list(hook.get("source"))))
        needed = []
        for scene in window_scenes:
            if scene.get("disaster"):
                needed.append(f"{scene['id']}.disaster")
            if isinstance(scene.get("sequel"), dict) and _as_list(scene["sequel"].get("dilemma")):
                needed.append(f"{scene['id']}.dilemma")
        missing = [n for n in needed if n not in refs]
        _hard(gates, "I6_disaster_dilemma_levers", not missing, f"{len(needed) - len(missing)}/{len(needed)}", "100%",
              "NPC 레버/시작 훅에 없음: " + ", ".join(missing))

    tokens = pl.cards_ledger_tokens(cards, exclude_novel_only=True, scene_ids=window)
    corpus = pl.squash("\n".join([prompt, *start_prompts, *openings,
                                  *(_pkg_text(b, "prompt", "content") + " " + _pkg_text(b, "name") + " "
                                    + " ".join(map(str, _as_list(b.get("keywords")))) for b in books)]))
    absent = [t for t in tokens if pl.squash(t) not in corpus]
    _hard(gates, "I7_ledger_tokens_in_crack", not absent, f"{len(tokens) - len(absent)}/{len(tokens)}", "100%",
          "크랙 프롬프트/키워드북에 없는 원장 토큰: " + ", ".join(absent))

    if is_direct:
        _skip_by_mode("I8_decision_fork_unscripted", 0, "crack_direct 모드: 소설 결정 분기 노출 검사 건너뜀")
    else:
        i8 = []
        for scene in window_scenes:
            fork = scene.get("decision_fork") if isinstance(scene.get("decision_fork"), dict) else {}
            choice = fork.get("protagonist_choice_text")
            if not choice:
                continue
            choice_shingles = _shingles(choice, size)
            for n, opening in enumerate(openings, 1):
                if pl.shingle_norm(choice) in pl.shingle_norm(opening) or (choice_shingles & _shingles(opening, size)):
                    i8.append(f"{scene['id']} → starting_sets[{n}]")
        _hard(gates, "I8_decision_fork_unscripted", not i8, len(i8), 0, "주인공 선택문이 시작 오프닝에 노출: " + ", ".join(i8))

    thin_forks = [s["id"] for s in window_scenes if isinstance(s.get("decision_fork"), dict)
                  and len(_as_list(s["decision_fork"].get("options"))) < th["fork_options_min"]]
    _warn(gates, "F1_fork_options", not thin_forks, thin_forks, f">={th['fork_options_min']} (개입·관망·이탈)",
          "Decision Fork 선택지 부족", tag="CAL")
    report["metrics"].update({"compiled_scene_ids": sorted(window), "starting_sets": len(starts), "keywordbook": len(books),
                              "ledger_tokens_checked": len(tokens), "profile_id": profile.get("profile_id"),
                              "mode": cards.get("mode", "dual")})
    return pl.finalize(report, strict)


# ---------------------------------------------------------------- export-work-spec: crack_package -> work_spec/1
SLOT_KIND_TO_SPEC = {"stage_banner": "banner", "banner": "banner", "card": "card"}
SPEC_PASS_THROUGH = ("release_track", "track", "is_original_submission", "narrative_profile")
SPEC_LIST_PASS_THROUGH = ("example_dialogs", "stats", "endings", "shortcuts")
WORK_SPEC_FIELD_MAP: dict[str, str] = {
    "front_door.{target,title,one_line_intro,tags,safety_rating}": "front_door (work_spec 전용 칸, compile-check는 읽지 않는다)",
    "front_door.detailed_description": "detail_description",
    "custom_template": "story_prompt",
    "start_settings[].{id,name,play_guide,stat_ids,ending_ids}": "starting_sets[] 같은 이름",
    "start_settings[].prologue": "starting_sets[].opening",
    "start_settings[].situation": "starting_sets[].prompt",
    "start_settings[].recommended_replies": "starting_sets[].recommended_questions",
    "keywordbook[].content": "keywordbook[].prompt",
    "media_matrix.cuts[]": "image_slots[] + image_triggers[] ('분류_상황' → category·situation, stage_banner → banner)",
    "release_track·track·is_original_submission·narrative_profile·target_session_turns": "같은 이름",
    "example_dialogs·stats·endings·shortcuts·showcase·delivery_mode·gate_a_only": "같은 이름",
    "provenance": "두 입력의 정규화 JSON SHA-256 + compiled_scene_ids",
}
GENERATOR = "misen crack export-work-spec"


def build_work_spec(cards: dict, crack: dict) -> dict:
    """Deterministic projection of a validated crack package onto ``work_spec/1``."""
    front = crack.get("front_door") if isinstance(crack.get("front_door"), dict) else {}
    rating = front.get("safety_rating", crack.get("safety_rating", "safe"))
    spec: dict = {"schema_version": SPEC_SCHEMA}
    spec.update({key: crack[key] for key in SPEC_PASS_THROUGH if key in crack})
    spec["target_session_turns"] = crack.get("target_session_turns", 100)
    spec["safety_rating"] = rating
    spec["front_door"] = {"target": front.get("target", ""), "title": front.get("title", ""),
                          "one_line_intro": front.get("one_line_intro", ""),
                          "detailed_description": crack.get("detail_description", ""),
                          "tags": list(_as_list(front.get("tags"))), "safety_rating": rating}
    spec["custom_template"] = crack.get("story_prompt", "")
    starts = []
    for n, start in enumerate((s for s in _as_list(crack.get("starting_sets")) if isinstance(s, dict)), 1):
        entry = {"id": start.get("id") or f"start{n}", "name": start.get("name", ""),
                 "prologue": _pkg_text(start, "opening", "prologue"), "situation": _pkg_text(start, "prompt"),
                 "recommended_replies": [str(q) for q in _as_list(start.get("recommended_questions"))],
                 "stat_ids": list(_as_list(start.get("stat_ids"))), "ending_ids": list(_as_list(start.get("ending_ids")))}
        if start.get("play_guide"):
            entry["play_guide"] = start["play_guide"]
        starts.append(entry)
    spec["start_settings"] = starts
    spec["keywordbook"] = [{"name": book.get("name", ""), "keywords": [str(k) for k in _as_list(book.get("keywords"))],
                            "content": _pkg_text(book, "prompt", "content"), **({"always_on": True} if book.get("always_on") else {})}
                           for book in _as_list(crack.get("keywordbook")) if isinstance(book, dict)]
    spec.update({key: list(_as_list(crack.get(key))) for key in SPEC_LIST_PASS_THROUGH})
    trigger_of = {str(t.get("asset_id")): str(t.get("trigger", "")) for t in _as_list(crack.get("image_triggers"))
                  if isinstance(t, dict)}
    cuts = []
    for slot in (s for s in _as_list(crack.get("image_slots")) if isinstance(s, dict)):
        cut = {key: value for key, value in slot.items() if key != "kind"}
        trigger = trigger_of.get(str(slot.get("asset_id")), "")
        category, _, situation = trigger.partition("_")
        cut.update({key: value for key, value in (("trigger", trigger), ("category", category), ("situation", situation)) if value})
        cut["kind"] = SLOT_KIND_TO_SPEC.get(slot.get("kind"), "cut")
        if slot.get("kind") and slot["kind"] != cut["kind"]:
            cut["slot_kind"] = slot["kind"]
        cuts.append(cut)
    matrix = {"delivery_mode": crack.get("delivery_mode", "internal_native"), "cuts": cuts}
    if "gate_a_only" in crack:
        matrix["gate_a_only"] = bool(crack["gate_a_only"])
    spec["media_matrix"] = matrix
    spec["showcase"] = crack.get("showcase", {"enabled": False})
    window = _as_list(crack.get("compiled_scene_ids")) or [s.get("id") for s in pl.cards_scenes(cards)]
    provenance = {"generator": GENERATOR, "scene_cards_sha256": canonical_sha256(cards),
                  "crack_package_sha256": canonical_sha256(crack), "compiled_scene_ids": sorted(map(str, window))}
    if cards.get("mode") == "crack_direct":
        provenance["mode"] = "crack_direct"
    spec["provenance"] = provenance
    return spec


def export_work_spec(cards: dict, crack: dict, novel_text: str | None = None, layouts: dict | None = None,
                     layout_checked: bool = False, profile: dict | None = None, thresholds: dict | None = None,
                     label: str = "work_spec", strict: bool = False, genre_profile: str | None = None) -> tuple[dict, dict | None]:
    """Validate (cards at stage ``locked`` + compile-check), project, then preflight the result with strict prose.

    Returns (report, spec). ``spec`` is None when validation failed: unvalidated inputs are never converted.
    """
    profile = profile or load_platform_profile()
    report = pl._new_report("export-work-spec", label)
    gates = report["gates"]
    card_report = pl.lint_cards(cards, layouts, thresholds, "scene_cards", strict, layout_checked, stage="locked",
                                genre_profile=genre_profile)
    compile_report = compile_check(cards, novel_text, crack, profile, thresholds, "crack_package", strict)
    for gid, sub in (("export.cards_locked", card_report), ("export.compile_check", compile_report)):
        _hard(gates, gid, sub["ok"], sub["hard_fail_count"], 0, "; ".join((sub["s1_issues"] or sub["warnings"])[:4]))
    if not (card_report["ok"] and compile_report["ok"]):
        report["metrics"]["blocked"] = "검증을 통과하지 못한 입력은 변환하지 않는다"
        return pl.finalize(report, strict), None
    spec = build_work_spec(cards, crack)
    missing = [key for key in ("target", "title", "one_line_intro", "tags") if not spec["front_door"].get(key)]
    _warn(gates, "export.front_door_fields", not missing, missing, "crack_package.front_door",
          "work_spec 전용 칸 누락: " + ", ".join(missing), tag="INFO")
    pre, items = spec_report(resolve_spec(spec, Path.cwd()), strict_prose=True, profile=profile)
    _hard(gates, "export.preflight_strict_prose", pre["ok"], len(pre["errors"]), 0, "; ".join(pre["errors"]))
    _warn(gates, "export.preflight_warnings", not pre["warnings"], len(pre["warnings"]), 0, "; ".join(pre["warnings"]),
          tag="INFO")
    report["metrics"].update({"assets": len(items), "preflight_errors": pre["errors"], "preflight_warnings": pre["warnings"],
                              "provenance": spec["provenance"], "field_map": WORK_SPEC_FIELD_MAP})
    return pl.finalize(report, strict), spec


# ---------------------------------------------------------------- Gate A age review
def approve_gate_a(receipt_path: str | Path, age_review: str = "ok", asset_ids: list[str] | None = None) -> dict:
    """Mark pending age reviews ``ok`` in a Gate A QA receipt (after the reviewer has looked at the images).

    The approval stays bound to the row's ``image_sha256``; a re-rendered image changes the hash and needs a new
    review. Rows that failed pixel QA or carry no hash are never approved.
    """
    if age_review != "ok":
        raise ValueError("--age-review는 ok만 허용합니다.")
    path = Path(receipt_path)
    receipt = json.loads(path.read_text(encoding="utf-8-sig"))
    queue = receipt.get("queue") if isinstance(receipt, dict) else None
    if not isinstance(queue, list):
        raise ValueError(f"{path.name}: queue 배열이 있는 Gate A 영수증이 필요합니다.")
    known = {row.get("asset_id") for row in queue if isinstance(row, dict)}
    wanted = set(asset_ids) if asset_ids else None
    if wanted and wanted - known:
        raise ValueError("영수증에 없는 asset_id: " + ", ".join(sorted(wanted - known)))
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    approved, already, skipped = [], [], []
    for row in queue:
        if not isinstance(row, dict) or (wanted is not None and row.get("asset_id") not in wanted):
            continue
        aid = row.get("asset_id")
        if row.get("age_review") == "ok":
            already.append(aid)
        elif row.get("age_review") == "pending":
            if row.get("ok") is False or not row.get("image_sha256"):
                skipped.append({"asset_id": aid, "reason": "픽셀 QA 실패 또는 image_sha256 없음"})
            else:
                row["age_review"], row["age_review_utc"] = "ok", stamp
                approved.append(aid)
    if approved:
        core_io.atomic_write_json(path, receipt, sort_keys=False)
    return {"ok": not skipped, "receipt": str(path), "age_review": age_review, "approved": approved,
            "already_approved": already, "skipped": skipped}


# ---------------------------------------------------------------- showcase builder
class ShowcaseRejected(ValueError):
    """The spec is ineligible for public showcase artifacts."""


def _base_url(value: str) -> str:
    if not isinstance(value, str) or re.search(r"[\s\\\x00-\x1f]", value):
        raise ValueError("--asset-base-url에는 HTTPS 디렉터리 URL이 필요합니다.")
    url = urlsplit(value)
    if (url.scheme != "https" or not url.hostname or url.username is not None or url.password is not None
            or url.query or url.fragment):
        raise ValueError("--asset-base-url에는 HTTPS 디렉터리 URL이 필요합니다.")
    if not re.fullmatch(r"[\w.\-:\[\]]+", url.netloc):
        raise ValueError("에셋 URL 호스트 형식 오류.")
    return urlunsplit((url.scheme, url.netloc, quote(url.path.rstrip("/"), safe="/%-._~"), "", ""))


def _public_image_url(base: str, filename: str) -> str:
    if not isinstance(filename, str) or not re.fullmatch(r"[A-Za-z0-9_-]+\.(?:png|jpe?g|webp)", filename, re.I):
        raise ValueError("쇼케이스 에셋은 ASCII 파일명과 이미지 확장자가 필요합니다.")
    return base + "/" + quote(filename, safe="")


def build_showcase(spec: dict, asset_base_url: str, out: Path, *, source_dir: Path | None = None) -> dict:
    """Write the local Track A showcase page and description banner. Nothing is published."""
    if not isinstance(spec, dict):
        raise ValueError("--spec은 JSON 객체여야 합니다.")
    base = _base_url(asset_base_url)
    if spec.get("is_original_submission") is True or TRACK_B_NAMES & {spec.get("track"), spec.get("release_track")}:
        raise ShowcaseRejected("오리지널 투고작의 쇼케이스 생성 차단.")
    front = spec.get("front_door", spec)
    showcase = spec.get("showcase", {})
    if not isinstance(front, dict) or not isinstance(showcase, dict):
        raise ValueError("front_door와 showcase는 객체여야 합니다.")
    if spec.get("safety_rating", front.get("safety_rating", "safe")) == "unsafe":
        raise ShowcaseRejected("공개 쇼케이스에는 세이프티 작품을 사용하세요.")
    if core_io.has_sensitive_data(spec, strict=True) or core_io.has_sensitive_data(asset_base_url, strict=True):
        raise ShowcaseRejected("스펙에서 개인정보 또는 인증 정보와 유사한 패턴이 발견됐습니다.")
    starts = spec.get("start_settings", [])
    if not isinstance(starts, list):
        raise ValueError("start_settings는 배열이어야 합니다.")
    for record in [spec, *(start for start in starts if isinstance(start, dict))]:
        for key in ("custom_template_file", "prologue_file"):
            if record.get(key):
                if source_dir is None:
                    raise ValueError("외부 문서를 검사할 스펙 경로가 필요합니다.")
                path = core_io.safe_resolve_under(source_dir, record[key], key)
                if core_io.has_sensitive_data(path.read_text(encoding="utf-8-sig"), strict=True):
                    raise ShowcaseRejected("연결 문서에서 개인정보 또는 인증 정보 패턴이 발견됐습니다.")
    if showcase.get("rights_verified") is False:
        raise ShowcaseRejected("공개 에셋 사용권을 확인하세요.")
    title, intro, description = (front.get(key, "") for key in ("title", "one_line_intro", "detailed_description"))
    if not all(isinstance(item, str) for item in (title, intro, description)) or not title.strip():
        raise ValueError("작품 제목과 문자열 소개가 필요합니다.")
    cover = _public_image_url(base, showcase.get("cover", "cover.webp"))
    banner = _public_image_url(base, showcase.get("banner", showcase.get("cover", "cover.webp")))
    sections = "".join(f"<p>{escape(line.strip())}</p>" for line in description.splitlines() if line.strip())
    html = f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src https:; style-src 'unsafe-inline'">
<title>{escape(title)}</title>
<style>
* {{box-sizing:border-box}}
body {{margin:0; color:#f8eee6; background:#18212a; font:1rem/1.6 system-ui,sans-serif}}
main {{display:grid; grid-template-columns:minmax(0,24rem) minmax(0,32rem); align-items:center;
  gap:clamp(1.5rem,5vw,4rem); width:min(100%,68rem); padding:clamp(1rem,5vw,4rem); margin:auto}}
img {{width:100%; aspect-ratio:2/3; object-fit:cover; border-radius:.75rem}}
h1 {{font-size:clamp(2rem,5vw,4.5rem); line-height:1.08; margin:0}}
.lead {{color:#f4c699; font-size:1.15rem}}
@media (max-width:640px) {{main {{grid-template-columns:1fr}} img {{max-width:24rem; margin:auto}}}}
</style>
</head>
<body><main><img src="{escape(cover, quote=True)}" alt="">
<article><h1>{escape(title)}</h1><p class="lead">{escape(intro)}</p>{sections}</article></main></body>
</html>
"""
    alt = re.sub(r"[\[\]\\\r\n]", "", title)
    out.mkdir(parents=True, exist_ok=True)
    core_io.atomic_write_text(out / "index.html", html)
    core_io.atomic_write_text(out / "crack_description_banner.md", f"![{alt}](<{banner}>)\n")
    return {"ok": True, "files": ["index.html", "crack_description_banner.md"]}


# ---------------------------------------------------------------- Notion archive plan (fail closed)
def _page_key(value) -> str:
    return re.sub(r"[^0-9a-f]", "", str(value).casefold())


def notion_archive_plan(pages: list[dict], rig: rigmod.Rig | None = None, manifest: dict | None = None) -> dict:
    """Split review-board pages into ``archive`` and ``protected``; the caller archives only ``archive`` via Notion.

    Protection comes from ``rig.notion_protection`` (Ring 1 ``integrations/notion.json``) plus the manifest's
    additive lists. A missing or empty protected list raises ``NotionProtectionMissing`` before any page is classified.
    """
    protection = rigmod.notion_protection(rig)
    manifest = manifest or {}
    ids = {_page_key(i) for i in [*protection["protected_lorebook_page_ids"],
                                  *_as_list(manifest.get("protected_lorebook_page_ids"))]}
    titles = [pl.nfc(str(t)).casefold() for t in [*protection["protected_titles"],
                                                  *_as_list(manifest.get("protected_titles"))] if str(t).strip()]
    archive, protected = [], []
    for page in pages:
        if not isinstance(page, dict) or not str(page.get("id", "")).strip():
            raise ValueError("pages 항목에는 id가 필요합니다.")
        title = str(page.get("title", ""))
        reason = None
        if _page_key(page["id"]) in ids:
            reason = "protected_lorebook_page_id"
        elif page.get("parent_id") and _page_key(page["parent_id"]) in ids:
            reason = "protected_lorebook_child"
        elif any(t in pl.nfc(title).casefold() for t in titles):
            reason = "protected_title"
        if reason:
            protected.append({"id": page["id"], "title": title, "reason": reason})
        else:
            archive.append({"id": page["id"], "title": title})
    return {"ok": True, "archive": archive, "protected": protected, "protection_source": protection["source"]}


# ---------------------------------------------------------------- release package from ledger objects
IMAGE_MAGIC = ((b"\x89PNG\r\n\x1a\n", ".png"), (b"\xff\xd8\xff", ".jpg"))


def _image_ext(data: bytes) -> str | None:
    for magic, ext in IMAGE_MAGIC:
        if data.startswith(magic):
            return ext
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


def _write_report(out: Path, name: str, report: dict) -> str:
    path = out / "reports" / name
    core_io.atomic_write_json(path, report, sort_keys=False)
    return f"reports/{name}"


def build_release(objects: list[dict], project_dir: Path | str, out_dir: Path | str) -> dict:
    """Compile ``release/crack`` from approved ledger objects.

    Prose objects (``beat_id`` = scene id) form the manuscript for I5; visual objects (``beat_id`` = asset id) become
    the media files. The design inputs ``scene_cards.json``, ``crack_package.json`` and the optional ``stage/``
    layouts are read from the project folder. Nothing is written to the package unless every gate passes.
    """
    from misen.targets import novel

    project, out = Path(project_dir), Path(out_dir)
    project_resolved = project.resolve()
    missing = [name for name in ("scene_cards.json", "crack_package.json") if not (project / name).is_file()]
    if missing:
        return {"ok": False, "errors": [f"프로젝트 폴더에 {name} 없음" for name in missing]}
    cards, crack = pl.load_json(project / "scene_cards.json"), pl.load_json(project / "crack_package.json")
    verified: list[dict] = []
    for entry in objects:
        raw_path = Path(entry["object_path"])
        rel_path = raw_path.resolve().relative_to(project_resolved) if raw_path.is_absolute() else raw_path
        path = core_io.safe_resolve_under(project_resolved, rel_path, "object_path")
        if core_io.sha256_file(path) != entry["sha256"]:
            return {"ok": False, "errors": [f"{entry['beat_id']}: 승인 객체 해시 불일치"]}
        verified.append({**entry, "path": path})
    is_direct = cards.get("mode") == "crack_direct"
    prose = {e["beat_id"]: e for e in verified if e["kind"] == "prose"}
    visual = {e["beat_id"]: e for e in verified if e["kind"] == "visual"}
    ordered_ids = [sid for sid in novel.ordered_scene_ids(cards) if sid in prose]
    manuscript = None
    if prose and not is_direct:
        manuscript = "\n".join(
            f"<!-- scene: {sid} -->\n{prose[sid]['path'].read_text(encoding='utf-8-sig')}"
            for sid in ordered_ids
        )
    stage_dir = project / "stage"
    layout_checked = stage_dir.is_dir()
    locations = {s.get("location_id") for s in pl.cards_scenes(cards) if s.get("location_id")}
    layouts = pl.load_layouts(str(stage_dir), None, locations) if layout_checked else {}
    thresholds = pl.load_json(project / "craft_thresholds.json") if (project / "craft_thresholds.json").is_file() else None
    report, spec = export_work_spec(cards, crack, manuscript, layouts, layout_checked, None, thresholds, "work_spec.json")
    if spec is None:
        return {"ok": False, "errors": report["s1_issues"], "report": report}
    compile_report = compile_check(cards, manuscript, crack, None, thresholds, "crack_package.json")
    resolved = resolve_spec(spec, project)
    _, items = spec_report(resolved, strict_prose=True)
    planned = {item["asset_id"] for item in items}
    warnings = [f"승인된 시각 객체가 계획에 없음: {aid}" for aid in sorted(set(visual) - planned)]
    missing_media = sorted(planned - set(visual))
    if missing_media:
        warnings.append("승인된 이미지가 아직 없는 에셋: " + ", ".join(missing_media))
    media, errors = [], []
    for aid in sorted(set(visual) & planned):
        with visual[aid]["path"].open("rb") as handle:
            ext = _image_ext(handle.read(16))
        if ext is None:
            errors.append(f"{aid}: 이미지 형식을 알 수 없습니다.")
        else:
            media.append((aid, ext))
    if errors:
        return {"ok": False, "errors": errors}
    out.mkdir(parents=True, exist_ok=True)
    if media:
        (out / "media").mkdir(exist_ok=True)
    for aid, ext in media:
        shutil.copyfile(visual[aid]["path"], out / "media" / f"{aid}{ext}")
    spec_path = out / "work_spec.json"
    core_io.atomic_write_json(spec_path, spec, sort_keys=False)
    write_compiled(out / "compiled", resolved, items, out)
    reports = {"export": _write_report(out, "export.json", report),
               "compile_check": _write_report(out, "compile_check.json", compile_report)}
    result = {"ok": True, "warnings": warnings, "work_spec": "work_spec.json",
              "work_spec_sha256": core_io.sha256_file(spec_path),
              "compiled_dir": "compiled", "reports": reports,
              "media": [{"asset_id": aid, "file": f"media/{aid}{ext}", "sha256": visual[aid]["sha256"]} for aid, ext in media],
              "missing_media": missing_media,
              "scenes": [{"id": sid, "sha256": prose[sid]["sha256"]} for sid in ordered_ids],
              "manuscript_checked": manuscript is not None}
    if is_direct:
        result["mode"] = "crack_direct"
        result["skipped_gates"] = [g["id"] for g in compile_report["gates"] if g["status"] == "SKIP_BY_MODE"]
    return result


# ---------------------------------------------------------------- multi-turn simulator
_INLINE_IMAGE_REF_RE = re.compile(
    r"!\[[^\]]*\]\(([^)\s]+)\)|"
    r"\{\{\s*img\s*::\s*([^}\s]+)\s*\}\}|"
    r"\[(?:이미지|image)\s*:\s*([^\]]+)\]",
    re.I,
)


def _extract_slot_tokens(spec: dict) -> list[str]:
    tokens: list[str] = list(pl.USER_TOKENS)
    hero = spec.get("protagonist")
    if isinstance(hero, dict):
        for val in [hero.get("name"), *_as_list(hero.get("aliases"))]:
            if isinstance(val, str) and val.strip():
                tokens.append(pl.nfc(val.strip()))
    elif isinstance(hero, str) and hero.strip():
        tokens.append(pl.nfc(hero.strip()))
    cast_list = spec.get("cast")
    if isinstance(cast_list, list):
        for entry in cast_list:
            if not isinstance(entry, dict):
                continue
            role = str(entry.get("role", "")).strip().lower()
            mode = str(entry.get("mode", "")).strip().lower()
            is_user_slot = (
                entry.get("id") == "P"
                or role in {"protagonist", "user", "pc", "player", "주인공"}
                or mode in {"novel_pc", "user"}
                or entry.get("is_protagonist") is True
            )
            if is_user_slot:
                for val in [entry.get("name"), *_as_list(entry.get("aliases"))]:
                    if isinstance(val, str) and val.strip():
                        tokens.append(pl.nfc(val.strip()))
    return list(dict.fromkeys(tok for tok in tokens if tok))


def _load_driver_turns(driver: str | list[dict] | Callable | None, turns: int,
                       spec: dict, start: dict, non_static_cuts: list[dict],
                       stat_index: dict[str, dict], active_stat_ids: list[str]) -> tuple[str, list[dict]]:
    if driver is None or driver == "deterministic":
        replies = [str(r).strip() for r in _as_list(start.get("recommended_replies")) if str(r).strip()]
        books = [b for b in _as_list(spec.get("keywordbook")) if isinstance(b, dict) and not b.get("always_on")]
        book_keywords = [
            pl.nfc(str(k)).strip()
            for b in books
            for k in [_as_list(b.get("keywords"))[:1]]
            for k in k
            if str(k).strip()
        ]
        stat_actions: list[str] = []
        for sid in active_stat_ids:
            guide = stat_index.get(sid, {}).get("delta_guide")
            if isinstance(guide, dict):
                stat_actions.extend(str(act).strip() for act in sorted(guide) if str(act).strip())

        generated: list[dict] = []
        for turn_idx in range(1, turns + 1):
            reply = replies[(turn_idx - 1) % len(replies)] if replies else f"현장 단서 {turn_idx}번을 확인한다"
            user_extras: list[str] = []
            if book_keywords:
                kw = book_keywords[(turn_idx - 1) % len(book_keywords)]
                if kw.casefold() not in reply.casefold():
                    user_extras.append(kw)
            if stat_actions:
                act = stat_actions[(turn_idx - 1) % len(stat_actions)]
                if act.casefold() not in reply.casefold() and act not in user_extras:
                    user_extras.append(act)
            user_msg = reply if not user_extras else f"{reply} ({', '.join(user_extras)})"

            cut_hint = ""
            if non_static_cuts:
                cut = non_static_cuts[(turn_idx - 1) % len(non_static_cuts)]
                trig = str(cut.get("trigger") or "").strip()
                cat = str(cut.get("category") or "").strip()
                sit = str(cut.get("situation") or "").strip()
                aid = str(cut.get("asset_id") or "").strip()
                cut_hint = f" [{trig or f'{cat} {sit}'.strip() or aid}]"
            npc_names = [
                str(c.get("category") or c.get("name") or "").strip()
                for c in _as_list((spec.get("media_matrix") or {}).get("characters"))
                if isinstance(c, dict) and str(c.get("category") or c.get("name") or "").strip()
            ]
            actor = npc_names[(turn_idx - 1) % len(npc_names)] if npc_names else "상대"
            openers = (
                "첫째 단서부터 확인하듯",
                "등불을 조금 더 낮춘 채",
                "문틈으로 들어오는 바람을 막으며",
                "책상 위 먼지를 손등으로 쓸어내고",
                "발걸음 소리가 멎은 틈을 타",
                "낡은 철제 상자 뚜껑을 젖히며",
                "젖은 바닥을 한 번 훑어본 뒤",
            )
            verbs = (
                f"{actor}의 시선이 장부 안쪽 행으로 옮겨 갔다",
                f"{actor}가 서랍 틈새에서 접힌 종이를 꺼내 보였다",
                f"{actor}는 창밖 부표 불빛을 가리키며 목소리를 낮췄다",
                f"{actor}가 문고리를 잠그고 다음 조건을 먼저 내밀었다",
                f"{actor}는 기록지 끝단을 엄지로 눌러 표시를 남겼다",
                f"{actor}가 탁자 건너편으로 열쇠 꾸러미를 밀어 놓았다",
                f"{actor}는 벽면 시간표를 두드리며 답을 재촉했다",
                f"{actor}가 코트 주머니에서 작은 수첩을 펼쳐 들었다",
                f"{actor}는 계단 아래 기척을 살피다 말을 끊었다",
                f"{actor}가 잉크병 마개를 열어 펜촉을 적셨다",
                f"{actor}는 촛불 심지를 다듬으며 표정을 굳혔다",
            )
            closers = (
                "이제 숨겨 둔 시각을 밝힐 차례다.",
                "다음 질문에 따라 판세가 달라진다.",
                "빈칸 하나만 채워지면 전체가 드러난다.",
                "남은 시간이 길지 않다는 신호다.",
                "진실과 체면 사이에서 선을 그어야 한다.",
                "누가 먼저 입을 열지 공기가 팽팽해진다.",
                "잠긴 자물쇠 너머의 사실이 코앞이다.",
                "그 물건이 왜 여기 놓였는지 설명이 필요하다.",
                "단 한 번의 대답으로 오해가 갈릴 수 있다.",
                "어젯밤 흔적이 아직 마르지 않은 채 남아 있다.",
                "상대의 태도가 방금 전과 완전히 달라졌다.",
                "망설이는 사이 다른 단서가 사라질 수 있다.",
                "결정을 미룰수록 대가가 커지는 국면이다.",
            )
            assistant_msg = (
                f"{openers[(turn_idx - 1) % len(openers)]} "
                f"{verbs[(turn_idx - 1) % len(verbs)]}.{cut_hint} "
                f"{closers[(turn_idx - 1) % len(closers)]} ({turn_idx}회차)"
            )
            generated.append({"user": user_msg, "assistant": assistant_msg})
        return "deterministic", generated

    if isinstance(driver, str):
        path = Path(driver)
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(raw, dict):
            raw_turns = raw.get("turns")
        elif isinstance(raw, list):
            raw_turns = raw
        else:
            raise ValueError("driver JSON은 [{user, assistant}, ...] 또는 {\"turns\": [...]} 형식이어야 합니다.")
        if not isinstance(raw_turns, list) or not raw_turns:
            raise ValueError("driver 턴 목록이 비어 있습니다.")
        driver_list = raw_turns
        driver_name = f"json:{path.name}"
    elif isinstance(driver, list):
        if not driver:
            raise ValueError("driver 턴 목록이 비어 있습니다.")
        driver_list = driver
        driver_name = "script"
    elif callable(driver):
        state: dict[str, Any] = {"spec": spec, "start": start, "turns": turns}
        called: list[dict] = []
        for turn_idx in range(1, turns + 1):
            out = driver(turn_idx, state)
            if isinstance(out, tuple) and len(out) == 2:
                called.append({"user": str(out[0]), "assistant": str(out[1])})
            elif isinstance(out, dict):
                called.append(dict(out))
            else:
                raise ValueError("callable driver는 (user, assistant) 또는 {'user', 'assistant'}를 반환해야 합니다.")
        return "callable", called
    else:
        raise ValueError("driver는 'deterministic', 턴 목록, JSON 경로 또는 호출 가능 객체여야 합니다.")

    normalized: list[dict] = []
    for idx, item in enumerate(driver_list[:turns], 1):
        if not isinstance(item, dict) or not isinstance(item.get("assistant"), str):
            raise ValueError(f"driver[{idx}]: assistant 문자열이 필요합니다.")
        user_val = item.get("user", "")
        if not isinstance(user_val, str):
            raise ValueError(f"driver[{idx}]: user는 문자열이어야 합니다.")
        normalized.append({**item, "user": user_val, "assistant": item["assistant"]})
    return driver_name, normalized


def simulate_session(
    spec: dict,
    *,
    start_id: str | None = None,
    turns: int = 8,
    driver: str | list[dict] | Callable | None = None,
    profile: dict | None = None,
    base_dir: Path | None = None,
) -> dict:
    """Run an offline multi-turn session simulation over a ``work_spec/1`` document."""
    if not isinstance(spec, dict):
        raise ValueError("스펙 최상위는 JSON 객체여야 합니다.")
    spec_schema(spec)
    if type(turns) is not int or not (1 <= turns <= 50):
        raise ValueError("turns: 1~50 범위의 정수가 필요합니다.")
    if base_dir is not None:
        resolved = resolve_spec(spec, Path(base_dir))
    else:
        resolved = dict(spec)
        resolved["start_settings"] = [dict(s) for s in rows(resolved, "start_settings")]
        if text_field(resolved, "custom_template_file"):
            raise ValueError("custom_template_file을 읽을 base_dir가 필요합니다.")
        resolved["custom_template"] = text_field(resolved, "custom_template")
        for s in resolved["start_settings"]:
            if text_field(s, "prologue_file"):
                raise ValueError("prologue_file을 읽을 base_dir가 필요합니다.")
            s["prologue"] = text_field(s, "prologue")

    starts = rows(resolved, "start_settings")
    if not starts:
        raise ValueError("start_settings가 비어 있습니다.")
    if start_id is None:
        start = starts[0]
    else:
        start = next((s for s in starts if s.get("id") == start_id), None)
        if start is None:
            raise ValueError(f"알 수 없는 start_id: {start_id!r}")

    profile = profile or load_platform_profile()
    stats_list = rows(resolved, "stats")
    endings_list = rows(resolved, "endings")
    stat_ref_errors: list[str] = []
    stat_index = _by_id(stats_list, "stats", stat_ref_errors)
    ending_index = _by_id(endings_list, "endings", stat_ref_errors)
    active_stat_ids = rows(start, "stat_ids", str)
    active_ending_ids = rows(start, "ending_ids", str)

    for sid in active_stat_ids:
        if sid not in stat_index:
            stat_ref_errors.append(f"start.stat_ids: 알 수 없는 스탯 {sid!r}")
    for eid in active_ending_ids:
        if eid not in ending_index:
            stat_ref_errors.append(f"start.ending_ids: 알 수 없는 엔딩 {eid!r}")
        else:
            end = ending_index[eid]
            if end.get("logic", "AND") not in {"AND", "OR"}:
                stat_ref_errors.append(f"endings.{eid}: logic 오류")
            for cond in rows(end, "conditions"):
                csid = text_field(cond, "stat_id")
                if csid not in stat_index or csid not in active_stat_ids or text_field(cond, "op") not in OPS:
                    stat_ref_errors.append(f"endings.{eid}: 조건 stat_id/op 오류 ({csid!r})")
                if type(cond.get("value")) not in (int, float):
                    stat_ref_errors.append(f"endings.{eid}: 조건 value 숫자 오류")

    matrix = object_field(resolved, "media_matrix", {})
    cuts = rows(matrix, "cuts")
    non_static_cuts = [c for c in cuts if str(c.get("kind", "cut")) not in {"cover", "ending"}]
    driver_name, turn_items = _load_driver_turns(
        driver, turns, resolved, start, non_static_cuts, stat_index, active_stat_ids
    )

    report = pl._new_report("simulate", str(resolved.get("front_door", {}).get("title") or start.get("id") or "simulate"))
    gates = report["gates"]

    # 1. Ghostwriting (HARD)
    slot_tokens = _extract_slot_tokens(resolved)
    ghost_dialogue, ghost_inner, ghost_action = ghost_patterns(slot_tokens)
    ghost_hits: list[str] = []
    scan_sources = [("prologue", text_field(start, "prologue")),
                    *((f"turn{idx}", item["assistant"]) for idx, item in enumerate(turn_items, 1))]
    for where, text in scan_sources:
        for line in pl.nfc(text).splitlines():
            narration = pl.QUOTE_RE.sub(" ", line)
            for kind, regex, target in (("대사", ghost_dialogue, line), ("내면", ghost_inner, narration),
                                        ("강제 행동", ghost_action, narration)):
                found = regex.search(target)
                if found:
                    ghost_hits.append(f"{where} 이용자 {kind}: '{found.group(0)[:30]}'")
    _hard(gates, "ghostwriting", not ghost_hits, len(ghost_hits), 0, "; ".join(ghost_hits[:4]))

    # 2. Turn loops (HARD)
    loop_hits: list[str] = []
    norm_turns: list[str] = []
    gram_turns: list[set[str]] = []
    block_turns: list[set[str]] = []
    for idx, item in enumerate(turn_items, 1):
        reply = item["assistant"]
        norm = pl.shingle_norm(reply)
        grams = {norm[i:i + 4] for i in range(len(norm) - 3)} if len(norm) >= 4 else set()
        blocks = {
            pl.shingle_norm(seg)
            for seg in re.split(r"[\n]+|(?<=[.!?…])\s+", pl.nfc(reply))
            if len(pl.shingle_norm(seg)) >= 12
        }
        if norm and norm in norm_turns:
            prev = norm_turns.index(norm) + 1
            loop_hits.append(f"turn {idx}==turn {prev} 동일 응답")
        else:
            for prev_idx, prev_grams in enumerate(gram_turns, 1):
                if grams and prev_grams:
                    union_len = len(grams | prev_grams)
                    jacc = len(grams & prev_grams) / union_len if union_len else 0.0
                    if jacc >= 0.75:
                        loop_hits.append(f"turn {idx}~turn {prev_idx} 4-gram Jaccard {jacc:.2f} >= 0.75")
                        break
            else:
                if block_turns and (blocks & block_turns[-1]):
                    loop_hits.append(f"turn {idx} 직전 턴과 동일 블록 반복")
        norm_turns.append(norm)
        gram_turns.append(grams)
        block_turns.append(blocks)
    _hard(gates, "turn_loops", not loop_hits, len(loop_hits), 0, "; ".join(loop_hits[:4]))

    # 3. Image triggers & keywordbook active cap
    ghost_triggers: list[str] = []
    seen_assets: set[str] = set()
    known_assets: set[str] = set()
    known_triggers: set[str] = set()
    for idx, cut in enumerate(cuts, 1):
        aid = str(cut.get("asset_id") or "").strip()
        if not aid:
            ghost_triggers.append(f"cuts[{idx}]: asset_id 없음")
        elif aid.casefold() in seen_assets:
            ghost_triggers.append(f"cuts[{idx}]: 중복 asset_id {aid!r}")
        else:
            seen_assets.add(aid.casefold())
            known_assets.add(aid.casefold())
        trig = pl.nfc(str(cut.get("trigger") or "")).strip()
        if trig:
            known_triggers.add(trig.casefold())
    for trig_entry in _as_list(resolved.get("image_triggers")):
        if isinstance(trig_entry, dict):
            aid = str(trig_entry.get("asset_id") or "").strip()
            if not aid or aid.casefold() not in known_assets:
                ghost_triggers.append(f"유령 image_trigger asset_id={aid!r}")

    books = [b for b in rows(resolved, "keywordbook") if isinstance(b, dict)]
    kw_cap = int(profile["keywordbook_simultaneous_active_cap"])
    kw_overflows: list[str] = []
    fired_cuts_all: list[str] = []

    # 4. Stat & ending simulation setup
    stat_vals: dict[str, float] = {}
    if not stat_ref_errors:
        stat_vals = {sid: float(stat_index[sid].get("default", stat_index[sid]["min"])) for sid in active_stat_ids}
    triggered_endings: list[str] = []
    transcript: list[dict] = []

    for idx, item in enumerate(turn_items, 1):
        user_msg = item["user"]
        assistant_msg = item["assistant"]
        turn_folded = pl.nfc(f"{user_msg}\n{assistant_msg}").casefold()

        for m in _INLINE_IMAGE_REF_RE.finditer(f"{user_msg}\n{assistant_msg}"):
            ref = next((g for g in m.groups() if g), "").strip()
            stem = Path(ref).stem.casefold() if "." in ref else ref.casefold()
            if ref.casefold() not in known_assets and stem not in known_assets and ref.casefold() not in known_triggers:
                ghost_triggers.append(f"turn {idx} 유령 이미지 참조 {ref!r}")

        active_kw = [
            str(b.get("name") or f"#{bi}")
            for bi, b in enumerate(books, 1)
            if b.get("always_on") or any(
                str(k).strip() and pl.nfc(str(k)).casefold() in turn_folded
                for k in _as_list(b.get("keywords"))
            )
        ]
        if len(active_kw) > kw_cap:
            kw_overflows.append(f"turn {idx}: 키워드북 {len(active_kw)}/{kw_cap} ({', '.join(active_kw[:5])})")

        fired_turn: list[str] = []
        for cut in non_static_cuts:
            aid = str(cut.get("asset_id") or "").strip()
            trig = pl.nfc(str(cut.get("trigger") or "")).strip().casefold()
            cat = pl.nfc(str(cut.get("category") or "")).strip().casefold()
            sit = pl.nfc(str(cut.get("situation") or "")).strip().casefold()
            matched = (
                (bool(trig) and trig in turn_folded)
                or (bool(aid) and aid.casefold() in turn_folded)
                or (bool(cat) and bool(sit) and cat in turn_folded and sit in turn_folded)
            )
            if matched:
                fired_turn.append(aid)
                if aid not in fired_cuts_all:
                    fired_cuts_all.append(aid)

        if not stat_ref_errors:
            explicit_deltas = item.get("stat_deltas") if isinstance(item.get("stat_deltas"), dict) else {}
            for sid in active_stat_ids:
                st = stat_index[sid]
                delta = 0.0
                if sid in explicit_deltas and type(explicit_deltas[sid]) in (int, float):
                    delta = float(explicit_deltas[sid])
                else:
                    guide = st.get("delta_guide") if isinstance(st.get("delta_guide"), dict) else {}
                    if guide:
                        matched_delta = next(
                            (val for act, val in sorted(guide.items()) if act and act.casefold() in turn_folded),
                            None,
                        )
                        if matched_delta is None:
                            entries = [val for _, val in sorted(guide.items())]
                            matched_delta = entries[(idx - 1) % len(entries)]
                        if isinstance(matched_delta, list):
                            delta = float(matched_delta[1]) if len(matched_delta) == 3 else (
                                float(matched_delta[0]) + float(matched_delta[-1])
                            ) * 0.5
                        else:
                            delta = float(matched_delta)
                new_val = max(float(st["min"]), min(float(st["max"]), stat_vals[sid] + delta))
                stat_vals[sid] = round(new_val, 4)

            for eid in active_ending_ids:
                if eid in triggered_endings:
                    continue
                end = ending_index[eid]
                if idx < end["min_turn"]:
                    continue
                conds = end.get("conditions", [])
                comb = any if end.get("logic") == "OR" else all
                if not conds or comb(OPS[c["op"]](stat_vals[c["stat_id"]], c["value"]) for c in conds):
                    triggered_endings.append(eid)

        transcript.append({
            "turn": idx,
            "user": user_msg,
            "assistant": assistant_msg,
            "fired_cuts": fired_turn,
            "active_keywords": active_kw,
            "stats": dict(stat_vals),
        })

    if ghost_triggers or kw_overflows:
        img_issues = [*ghost_triggers, *kw_overflows]
        _hard(gates, "image_triggers", False, len(img_issues), 0, "; ".join(img_issues[:4]))
    elif not non_static_cuts:
        _gate(gates, "image_triggers", "PASS", 0, 0, "INFO", "비표지/비엔딩 미디어 컷이 없어 트리거 검사 통과")
    elif not fired_cuts_all:
        _warn(gates, "image_triggers", False, 0, ">=1",
              f"미디어 컷 {len(non_static_cuts)}개 중 발동 0건", tag="CAL")
    else:
        _hard(gates, "image_triggers", True, len(fired_cuts_all), ">=1")

    reachable_endings: list[str] = []
    unreachable_endings: list[str] = []
    if stat_ref_errors:
        _hard(gates, "stat_ending_diagnostics", False, len(stat_ref_errors), 0, "; ".join(stat_ref_errors[:4]))
    else:
        sim_errors: list[str] = []
        sim_warnings: list[str] = []
        target_turns = resolved.get("target_session_turns", 100)
        if type(target_turns) is not int or not (1 <= target_turns <= 1000):
            target_turns = 100
        sim_out = _ending_simulation([start], stat_index, ending_index, target_turns, sim_errors, sim_warnings)
        start_sim = sim_out.get(str(start.get("id")), {}).get("endings", {})
        for eid in active_ending_ids:
            if start_sim.get(eid, {}).get("reach_rate", 0.0) > 0.0:
                reachable_endings.append(eid)
            else:
                unreachable_endings.append(eid)
        if sim_errors:
            _hard(gates, "stat_ending_diagnostics", False, len(sim_errors), 0, "; ".join(sim_errors[:4]))
        elif unreachable_endings:
            _warn(gates, "stat_ending_diagnostics", False, len(unreachable_endings), 0,
                  "도달 불가 엔딩: " + ", ".join(unreachable_endings), tag="CAL")
        else:
            _hard(gates, "stat_ending_diagnostics", True, len(reachable_endings), len(active_ending_ids))

    pl.finalize(report, strict=False)
    report["errors"] = list(report["s1_issues"])
    report["start_id"] = start.get("id")
    report["turns_requested"] = turns
    report["turns_executed"] = len(transcript)
    report["driver"] = driver_name
    report["checks"] = {g["id"]: g for g in gates}
    report["transcript"] = transcript
    report["final_stats"] = stat_vals
    report["reachable_endings"] = reachable_endings
    report["unreachable_endings"] = unreachable_endings
    report["triggered_endings"] = triggered_endings
    report["fired_cuts"] = fired_cuts_all
    report["metrics"].update({
        "start_id": start.get("id"),
        "turns_executed": len(transcript),
        "non_static_cuts": len(non_static_cuts),
        "fired_cuts": len(fired_cuts_all),
        "final_stats": stat_vals,
        "reachable_endings": reachable_endings,
        "unreachable_endings": unreachable_endings,
    })
    return report


# ---------------------------------------------------------------- CLI
def _emit(report: dict, out: str | None, code: int) -> int:
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if out:
        core_io.atomic_write_text(out, text + "\n")
    print(text)
    return code


def _cmd_init_spec(args) -> int:
    target = Path(args.path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("x", encoding="utf-8") as stream:
            json.dump(SPEC_SKELETON, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
    except OSError as exc:
        return pl.input_error(exc)
    print(json.dumps({"ok": True, "created": str(target)}, ensure_ascii=False))
    return 0


def _cmd_preflight(args) -> int:
    try:
        spec_path = Path(args.spec)
        if not spec_path.is_file():
            raise ValueError(f"스펙 파일 없음: {spec_path}")
        data = json.loads(spec_path.read_text(encoding="utf-8-sig"))
        report, code = run_preflight(data, spec_path.parent, strict=args.strict, strict_prose=args.strict_prose,
                                     compile_dir=args.compile, assets_dir=args.assets_dir, registered=args.registered,
                                     profile=load_platform_profile(args.profile))
    except pl.INPUT_ERRORS as exc:
        return pl.input_error(exc)
    return _emit(report, args.out, code)


def _cmd_lint_prose(args) -> int:
    try:
        report = pl.lint_korean_fiction_prose(pl.read_text(args.prose_path), Path(args.prose_path).name)
    except pl.INPUT_ERRORS as exc:
        return pl.input_error(exc)
    errors = list(report["s1_issues"]) if args.strict_prose else []
    ok = not errors and not (args.strict and report["warnings"])
    return _emit({"ok": ok, "errors": errors, "warnings": report["warnings"], "report": report}, args.out, 0 if ok else 1)


def _cmd_visual_matrix(args) -> int:
    try:
        data = pl.load_json(args.matrix)
        policy = data.get("policy") or data.get("visual_matrix_policy")
        if args.manifest:
            policy = pl.load_json(args.manifest).get("visual_matrix_policy", policy)
        slots = data["slots"] if "slots" in data else data.get("assets", [])
        report = audit_visual_matrix_3block(slots, policy, data.get("first_batch_report"))
    except pl.INPUT_ERRORS as exc:
        return pl.input_error(exc)
    ok = report["ok"] and not (args.strict and report["warnings"])
    return _emit(report, args.out, 0 if ok else 1)


def _cmd_trigger_probes(args) -> int:
    try:
        report = trigger_probe_report(json.loads(Path(args.source).read_text(encoding="utf-8-sig")))
    except pl.INPUT_ERRORS as exc:
        return pl.input_error(exc)
    ok = report["ok"] and not (args.strict and report["warnings"])
    return _emit(report, args.out, 0 if ok else 1)


def _cmd_release_audit(args) -> int:
    try:
        report = audit_release_manifest(pl.load_json(args.manifest))
    except (*pl.INPUT_ERRORS, rigmod.RigError) as exc:
        return pl.input_error(exc)
    ok = report["ok"] and not (args.strict and report["warnings"])
    return _emit(report, args.out, 0 if ok else 1)


def _cmd_compile_check(args) -> int:
    try:
        cards, crack = pl.load_json(args.cards), pl.load_json(args.crack)
        novel_text = pl.read_text(args.novel) if args.novel else None
        report = compile_check(cards, novel_text, crack, load_platform_profile(args.profile),
                               pl.load_thresholds_arg(args.thresholds_json), Path(args.crack).name, args.strict)
    except pl.INPUT_ERRORS as exc:
        return pl.input_error(exc)
    return _emit(report, args.out, 0 if report["ok"] else 1)


def _cmd_export(args) -> int:
    try:
        cards, crack = pl.load_json(args.cards), pl.load_json(args.crack)
        layouts, checked, _ = pl.cards_layouts(cards, args.layout_dir, None)
        report, spec = export_work_spec(cards, crack, pl.read_text(args.novel) if args.novel else None, layouts,
                                        checked, load_platform_profile(args.profile),
                                        pl.load_thresholds_arg(args.thresholds_json), Path(args.out).name, args.strict,
                                        args.genre_profile)
    except pl.INPUT_ERRORS as exc:
        return pl.input_error(exc)
    if spec is not None:
        target = Path(args.out)
        core_io.atomic_write_json(target, spec, sort_keys=False)
        report["metrics"]["written"] = str(target)
    return _emit(report, args.report, 0 if report["ok"] else 1)


def _cmd_approve_gate_a(args) -> int:
    try:
        report = approve_gate_a(args.receipt, args.age_review, args.asset_id)
    except pl.INPUT_ERRORS as exc:
        return pl.input_error(exc)
    return _emit(report, None, 0 if report["ok"] else 1)


def _cmd_showcase(args) -> int:
    try:
        spec_path = Path(args.spec)
        spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
        result, code = build_showcase(spec, args.asset_base_url, Path(args.out), source_dir=spec_path.parent), 0
    except ShowcaseRejected as exc:
        result, code = {"ok": False, "error": str(exc)}, 1
    except (OSError, ValueError, TypeError) as exc:
        result, code = {"ok": False, "error": f"쇼케이스 입력 오류 ({type(exc).__name__})."}, 2
    return _emit(result, None, code)


def _cmd_notion_plan(args) -> int:
    try:
        raw = json.loads(Path(args.pages).read_text(encoding="utf-8-sig"))
        pages = raw.get("pages") if isinstance(raw, dict) else raw
        if not isinstance(pages, list):
            raise ValueError("pages JSON은 배열이거나 {\"pages\": [...]} 형식이어야 합니다.")
        manifest = pl.load_json(args.manifest) if args.manifest else None
        report = notion_archive_plan(pages, None, manifest)
    except rigmod.NotionProtectionMissing as exc:
        return _emit({"ok": False, "error": str(exc), "archive": [], "protected": []}, args.out, 2)
    except (*pl.INPUT_ERRORS, rigmod.RigError) as exc:
        return pl.input_error(exc)
    return _emit(report, args.out, 0)


def _cmd_compile_direct(args) -> int:
    from misen.targets import crack_direct

    try:
        work_dir = Path(args.work_dir)
        crack_path = Path(args.crack) if args.crack else work_dir / "crack_package.json"
        if args.crack and not crack_path.is_file():
            raise ValueError(f"crack_package 파일 없음: {crack_path}")
        pkg = pl.load_json(crack_path) if crack_path.is_file() else {}
        report, spec = crack_direct.compile_direct(
            work_dir,
            pkg,
            profile=load_platform_profile(args.profile),
            thresholds=pl.load_thresholds_arg(args.thresholds_json),
            strict=args.strict,
        )
    except pl.INPUT_ERRORS as exc:
        return pl.input_error(exc)
    if spec is not None and args.out:
        target = Path(args.out)
        core_io.atomic_write_json(target, spec, sort_keys=False)
        report.setdefault("metrics", {})["written"] = str(target)
    return _emit(report, args.report, 0 if report["ok"] else 1)


def _cmd_hook_audit(args) -> int:
    from misen.targets import crack_direct

    try:
        if not args.titles_file and not args.spec:
            raise ValueError("--titles-file 또는 --spec 중 하나가 필요합니다.")
        titles, inferred_target = crack_direct.load_titles_input(args.titles_file, args.spec)
        target = args.target or inferred_target
        extra_bans: list[str] = []
        for entry in args.ban_list or []:
            candidate = Path(entry)
            if candidate.is_file():
                extra_bans.extend(ln.strip() for ln in candidate.read_text(encoding="utf-8-sig").splitlines() if ln.strip())
            else:
                extra_bans.extend(part.strip() for part in entry.split(",") if part.strip())
        report = crack_direct.audit_title_tournament(
            titles,
            target,
            load_platform_profile(args.profile),
            extra_bans,
            min_candidates=args.min_candidates,
        )
    except pl.INPUT_ERRORS as exc:
        return pl.input_error(exc)
    ok = report["ok"] and not (args.strict and report["warnings"])
    return _emit(report, args.out, 0 if ok else 1)


def _cmd_simulate(args) -> int:
    try:
        spec_path = Path(args.spec)
        if not spec_path.is_file():
            raise ValueError(f"스펙 파일 없음: {spec_path}")
        spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
        report = simulate_session(
            spec,
            start_id=args.start,
            turns=args.turns,
            driver=args.driver,
            profile=load_platform_profile(args.profile) if args.profile else None,
            base_dir=spec_path.parent,
        )
    except pl.INPUT_ERRORS as exc:
        return pl.input_error(exc)
    ok = report["ok"] and not (args.strict and report["warnings"])
    report["ok"] = ok
    return _emit(report, args.out, 0 if ok else 1)


def _cmd_explain(args) -> int:
    try:
        platform = platform_summary(load_platform_profile(args.profile))
    except pl.INPUT_ERRORS as exc:
        return pl.input_error(exc)
    return pl.explain_command(args, platform)


def register(cli) -> None:
    group = cli.group("crack", "Crack story-chat target: work_spec, Decision Fork invariants, QA gates and release")

    def command(name: str, handler, help_text: str, *, out: bool = True) -> argparse.ArgumentParser:
        parser = group.add_parser(name, help=help_text, description=help_text)
        if out:
            parser.add_argument("--out", help="JSON 보고서 파일 경로")
        parser.set_defaults(func=handler)
        return parser

    p = command("init-spec", _cmd_init_spec, "빈 work_spec/1 뼈대를 만든다(덮어쓰지 않음)", out=False)
    p.add_argument("path")

    p = command("preflight", _cmd_preflight, "work_spec/1 사전 검수(한도·키워드·엔딩 시뮬레이션·미디어 계획)")
    p.add_argument("--spec", required=True, help="work_spec.json 경로")
    p.add_argument("--compile", help="통과 시 빌더 패키지를 쓸 폴더")
    p.add_argument("--assets-dir", help="완성 이미지 폴더(계획과 stem 대조)")
    p.add_argument("--registered", help="등록 완료 파일명 목록")
    p.add_argument("--strict", action="store_true", help="WARN을 실패로 승격")
    p.add_argument("--strict-prose", action="store_true", help="산문 S1 AI-Slop·C-11 위반을 오류로 승격")
    p.add_argument("--profile", help="플랫폼 한도 덮어쓰기 JSON")

    p = command("lint-prose", _cmd_lint_prose, "설정집·프롤로그 한국어 AI-Slop·C-11·리듬 단독 검사")
    p.add_argument("prose_path")
    p.add_argument("--strict", action="store_true")
    p.add_argument("--strict-prose", action="store_true")

    p = command("visual-matrix", _cmd_visual_matrix, "3블록 상태변화 매트릭스·표정 클론·첫 배치 게이트")
    p.add_argument("matrix", help="slots/assets 배열이 있는 JSON(예: compiled/matrix_plan.json)")
    p.add_argument("--manifest", help="visual_matrix_policy를 읽을 project_manifest.json")
    p.add_argument("--strict", action="store_true")

    p = command("trigger-probes", _cmd_trigger_probes, "2×2 실방 트리거 프로브(격자가 없으면 트리거별 서술×대사)")
    p.add_argument("source", help=TRIGGER_PROBE_INPUTS)
    p.add_argument("--strict", action="store_true")

    p = command("release-audit", _cmd_release_audit, "출시 트랙·자산 권리·공개 노출 감사(project_manifest.json)")
    p.add_argument("manifest")
    p.add_argument("--strict", action="store_true")

    p = command("compile-check", _cmd_compile_check, "Decision Fork 불변식 I1~I8 (--novel 없으면 I5는 SKIP_NO_MANUSCRIPT)")
    p.add_argument("--cards", required=True)
    p.add_argument("--crack", required=True, help="crack_package.json")
    p.add_argument("--novel", help="I5 소설 Sequel 이식 검사용 원고(선택)")
    p.add_argument("--profile", help="플랫폼 한도 덮어쓰기 JSON")
    p.add_argument("--thresholds-json", help="작품 craft_thresholds.json")
    p.add_argument("--strict", action="store_true")

    p = group.add_parser("export-work-spec", help="검증된 scene_cards + crack_package → work_spec.json",
                         description="검증된 scene_cards + crack_package → work_spec.json")
    p.add_argument("--cards", required=True)
    p.add_argument("--crack", required=True, help="crack_package.json")
    p.add_argument("--out", required=True, help="쓸 work_spec.json 경로(덮어씀)")
    p.add_argument("--report", help="JSON 보고서 파일 경로")
    p.add_argument("--novel", help="I5 소설 Sequel 이식 검사용 원고(선택)")
    p.add_argument("--layout-dir", help="stage/<loc>/layout.json 루트(주면 무대 연속성도 HARD)")
    p.add_argument("--profile", help="플랫폼 한도 덮어쓰기 JSON")
    p.add_argument("--thresholds-json", help="작품 craft_thresholds.json")
    p.add_argument("--genre-profile", help="thriller|romance|literary")
    p.add_argument("--strict", action="store_true")
    p.set_defaults(func=_cmd_export)

    p = command("approve-gate-a", _cmd_approve_gate_a, "육안 검수 뒤 Gate A 영수증의 age_review를 ok로 기록", out=False)
    p.add_argument("--receipt", required=True, help="reroll_queue.json (Gate A QA 영수증)")
    p.add_argument("--age-review", required=True, choices=("ok",))
    p.add_argument("--asset-id", action="append", help="승인할 asset_id(반복 가능, 기본: pending 전체)")

    p = command("showcase", _cmd_showcase, "Track A 쇼케이스 파일을 로컬에 만든다(발행하지 않음)", out=False)
    p.add_argument("--spec", required=True)
    p.add_argument("--asset-base-url", required=True, help="HTTPS 디렉터리 URL")
    p.add_argument("--out", required=True, help="쓸 폴더")

    p = command("notion-archive-plan", _cmd_notion_plan, "검수 보드 정리 계획(보호 목록이 없으면 거부)")
    p.add_argument("--pages", required=True, help="[{id, title, parent_id?}] JSON")
    p.add_argument("--manifest", help="추가 보호 목록을 읽을 project_manifest.json")

    p = group.add_parser("compile-direct", help="crack_direct 3파일 폴더 + crack_package → work_spec.json",
                         description="crack_direct 3파일 폴더 + crack_package → work_spec.json")
    p.add_argument("--work-dir", required=True, help="RULES.md/CHARACTERS.md/SETTING_DICT.md 폴더")
    p.add_argument("--crack", help="crack_package.json (기본: <work-dir>/crack_package.json)")
    p.add_argument("--out", help="쓸 work_spec.json 경로")
    p.add_argument("--report", help="JSON 보고서 파일 경로")
    p.add_argument("--profile", help="플랫폼 한도 덮어쓰기 JSON")
    p.add_argument("--thresholds-json", help="작품 craft_thresholds.json")
    p.add_argument("--strict", action="store_true")
    p.set_defaults(func=_cmd_compile_direct)

    p = command("hook-audit", _cmd_hook_audit, "제목 토너먼트 후보군 길이·문장부호·추상 어근·훅 점검")
    p.add_argument("--titles-file", help="후보 제목 텍스트(한 줄 하나) 또는 JSON 파일")
    p.add_argument("--spec", help="work_spec.json 또는 crack_package.json")
    p.add_argument("--target", help="남성향|여성향 (생략 시 스펙에서 추론)")
    p.add_argument("--ban-list", action="append", help="추가 금지어(파일 경로 또는 쉼표 구분, 반복 가능)")
    p.add_argument("--min-candidates", type=int, help="최소 후보 제목 수 덮어쓰기")
    p.add_argument("--profile", help="플랫폼 한도 덮어쓰기 JSON")
    p.add_argument("--strict", action="store_true")

    p = command("simulate", _cmd_simulate, "work_spec/1 멀티턴 모의 대화 시뮬레이션(대필·루프·이미지·스탯/엔딩 진단)")
    p.add_argument("--spec", required=True, help="work_spec.json 경로")
    p.add_argument("--start", help="시작 설정 id (기본: 첫 번째 start_settings)")
    p.add_argument("--turns", type=int, default=8, help="모의 대화 턴 수 (1~50, 기본 8)")
    p.add_argument("--driver", default="deterministic",
                   help="'deterministic' 또는 [{user, assistant}, ...] JSON 파일 경로")
    p.add_argument("--profile", help="플랫폼 한도 덮어쓰기 JSON")
    p.add_argument("--strict", action="store_true", help="WARN을 실패로 승격")

    p = command("explain-thresholds", _cmd_explain, "적용 임계값과 플랫폼 한도를 함께 출력", out=False)
    pl.add_explain_args(p)
    p.add_argument("--profile", help="플랫폼 한도 덮어쓰기 JSON")
