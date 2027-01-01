"""Crack story-chat ending reachability, trigger probes, and offline multi-turn session simulation."""
from __future__ import annotations

import json, math, operator, random, re
from collections import Counter
from itertools import combinations
from pathlib import Path
from typing import Any, Callable

from misen import project_state, prose_lint as pl

OPS: dict[str, Callable[[Any, Any], bool]] = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge,
                                              "==": operator.eq, "!=": operator.ne, "=": operator.eq}
VALID_SIM_MODES = ("standard", "spec_house")
TRIGGER_PROBE_INPUTS = ("{categories, situations} · [{category, situation, asset_id}] · "
                        "[{trigger: '분류_상황', asset_id}] · crack_package.json(image_triggers) · work_spec.json(media_matrix.cuts)")
_INLINE_IMAGE_REF_RE = re.compile(
    r"!\[[^\]]*\]\(([^)\s]+)\)|\{\{\s*img\s*::\s*([^}\s]+)\s*\}\}|\[(?:이미지|image)\s*:\s*([^\]]+)\]", re.I)
KOREAN_VALID_SUFFIXES: frozenset[str] = frozenset((
    "은 는 이 가 을 를 의 에 에서 에게 에게서 한테 한테서 께 께서 로 으로 로부터 으로부터 와 과 랑 이랑 하고 도 만 부터 까지 마저 "
    "조차 밖에 뿐 뿐만 처럼 같이 보다 마다 대로 커녕 은커녕 는커녕 야 아 이나 나 이라도 라도 이나마 나마 이란 란 이든 든 이든지 든지 이며 며 "
    "에는 에도 에만 에의 에서는 에서도 에서만 에서의 에게는 에게도 에게만 한테는 한테도 께는 께도 로는 로도 로만 으로는 으로도 으로만 "
    "와는 와도 와의 과는 과도 과의 만은 만이 만을 만도 만의 까지는 까지도 까지의 부터는 부터도 부터의 조차도 마저도 "
    "이다 이야 이지 지 인가 인가요 인데 인데요 이니 이니까 이면 이라 이라고 이라서 이라며 이었다 였다 이었어 였어 이었고 였고 이었지만 였지만 "
    "이었던 였던 입니다 입니까 이에요 예요 일까 일지"
).split())
_as_list, _hard, _warn, _gate, utf16_len = pl._as_list, pl._hard, pl._warn, pl._gate, pl.utf16_len


def _tf(obj: dict, key: str, default: str = "") -> str:
    if not isinstance(val := obj.get(key, default), str):
        raise ValueError(f"{key}: 문자열이 필요합니다.")
    return val

def _rw(obj: dict, key: str, item_type: type = dict) -> list:
    val = obj.get(key, [])
    if not isinstance(val, list) or any(not isinstance(item, item_type) for item in val):
        raise ValueError(f"{key}: {item_type.__name__} 배열이 필요합니다.")
    return val

def keywordbook_mode_limits(profile: dict, mode: str = "standard") -> dict[str, Any]:
    if mode not in VALID_SIM_MODES:
        raise ValueError(f"mode는 {'/'.join(VALID_SIM_MODES)} 중 하나여야 합니다 (현재: {mode!r}).")
    modes = profile.get("keywordbook_modes") if isinstance(profile.get("keywordbook_modes"), dict) else {}
    house = profile.get("spec_house_limits") if isinstance(profile.get("spec_house_limits"), dict) else {}
    sim_cap, raw = int(profile.get("keywordbook_simultaneous_active_cap", 4)), (modes.get(mode) if isinstance(modes.get(mode), dict) else {})
    if mode == "standard":
        return {"mode": "standard", "max_notes": int(raw.get("max_notes", profile.get("keywordbook_max_items", 100))),
                "simultaneous_active_cap": int(raw.get("simultaneous_active_cap", sim_cap)), "reserved_always_on": int(raw.get("reserved_always_on", 0)),
                "dynamic_active_cap": int(raw.get("dynamic_active_cap", sim_cap)), "note_max_utf16": int(raw.get("note_max_utf16", profile.get("keywordbook_prompt_max_utf16", 600)))}
    res = int(raw.get("reserved_always_on", house.get("keyword_simultaneous_reserved_always_on", 1)))
    return {"mode": "spec_house", "max_notes": int(raw.get("max_notes", house.get("keywordbook_notes", 20))),
            "simultaneous_active_cap": int(raw.get("simultaneous_active_cap", sim_cap)), "reserved_always_on": res,
            "dynamic_active_cap": int(raw.get("dynamic_active_cap", max(0, sim_cap - res))), "note_max_utf16": int(raw.get("note_max_utf16", house.get("keywordbook_note_chars", 400)))}


def analyze_korean_keyword_matches(text: str, keyword: str) -> tuple[list[str], list[str]]:
    """Classify substring hits of ``keyword`` in ``text`` into valid Korean word/particle matches vs compound collisions."""
    kw = pl.nfc(str(keyword).strip()).casefold()
    if not kw:
        return [], []
    folded = pl.nfc(text).casefold()
    valid, collisions = [], []
    for match in re.finditer(re.escape(kw), folded):
        s, e = match.span()
        left_m, right_m = re.search(r"[가-힣a-z0-9]+$", folded[:s]), re.match(r"[가-힣a-z0-9]+", folded[e:])
        prefix, suffix = (left_m.group(0) if left_m else ""), (right_m.group(0) if right_m else "")
        surface = prefix + folded[s:e] + suffix
        is_ok = not prefix and (not suffix or (bool(re.fullmatch(r"[가-힣]+", suffix)) and suffix in KOREAN_VALID_SUFFIXES))
        (valid if is_ok else collisions).append(surface)
    return valid, collisions


def _stat_interval_satisfiable(low: float, high: float, op_str: str, threshold: float) -> bool:
    checks = {"<": low < threshold, "<=": low <= threshold, ">": high > threshold, ">=": high >= threshold,
              "==": low <= threshold <= high, "=": low <= threshold <= high, "!=": not (low == high == threshold)}
    return checks.get(op_str, True)


def _and_conditions_satisfiable(conds: list[dict], stat_idx: dict[str, int],
                                reach_low: list[float], reach_high: list[float]) -> bool:
    lo_b, hi_b, eps = list(reach_low), list(reach_high), 1e-9
    for c in conds:
        si, op_str, t = stat_idx[c["stat_id"]], c["op"], float(c["value"])
        if op_str in ("<", "<="):
            hi_b[si] = min(hi_b[si], t - eps if op_str == "<" else t)
        elif op_str in (">", ">="):
            lo_b[si] = max(lo_b[si], t + eps if op_str == ">" else t)
        elif op_str in ("==", "="):
            lo_b[si], hi_b[si] = max(lo_b[si], t), min(hi_b[si], t)
        elif op_str == "!=" and lo_b[si] == hi_b[si] == t:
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
        return (lambda vals: op0(vals[idx0], t0) or op1(vals[idx1], t1)) if is_or else (
            lambda vals: op0(vals[idx0], t0) and op1(vals[idx1], t1))
    return (lambda vals: any(op_fn(vals[idx], th) for idx, op_fn, th in rules)) if is_or else (
        lambda vals: all(op_fn(vals[idx], th) for idx, op_fn, th in rules))


def _ending_simulation(starts: list[dict], stats: dict, endings: dict, target: int,
                       errors: list[str], warnings: list[str]) -> dict:
    n_sim, max_steps, results = 20, 36, {}
    for start in starts:
        candidates = [endings[eid] for eid in _rw(start, "ending_ids", str)]
        if not candidates:
            continue
        key = _tf(start, "id")
        triggers = [" ".join(_tf(end, "trigger_prompt").casefold().split()) for end in candidates]
        if any(not trigger for trigger in triggers) or len(set(triggers)) != len(triggers):
            errors.append(f"{key}: 비어 있거나 동일한 trigger_prompt가 엔딩을 가립니다.")
        active = [stats[sid] for sid in _rw(start, "stat_ids", str)]
        stat_idx = {stat["id"]: i for i, stat in enumerate(active)}
        n_stats = len(active)
        lows, highs = [float(stat["min"]) for stat in active], [float(stat["max"]) for stat in active]
        init_vals = [float(stat.get("default", stat["min"])) for stat in active]
        guides_per_stat, can_inc, can_dec, stat_step_params = [], [], [], []
        for stat in active:
            raw_guides = [delta for _, delta in sorted(stat.get("delta_guide", {}).items())]
            parsed = []
            for delta in raw_guides:
                lo_d, hi_d = (float(delta[0]), float(delta[-1])) if isinstance(delta, list) else (float(delta), float(delta))
                mode_d = float(delta[1]) if isinstance(delta, list) and len(delta) == 3 else (lo_d + hi_d) * 0.5
                parsed.append((lo_d, mode_d, hi_d, (mode_d - lo_d) / (hi_d - lo_d) if hi_d > lo_d else 0.0))
            guides_per_stat.append(parsed)
            if parsed:
                inc, dec = any(h > 0 for _, _, h, _ in parsed), any(l < 0 for l, _, _, _ in parsed)
                means = [(l + m + h) / 3.0 for l, m, h, _ in parsed]
                vars_d = [(l * l + h * h + m * m - l * h - l * m - h * m) / 18.0 for l, m, h, _ in parsed]
                mean_s = sum(means) / len(parsed)
                std_s = math.sqrt(max(0.0, sum(v + m * m for v, m in zip(vars_d, means)) / len(parsed) - mean_s * mean_s))
                step_lo, step_hi = min(l for l, _, _, _ in parsed), max(h for _, _, h, _ in parsed)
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
            eid, m_turn, is_or, conds = end["id"], end["min_turn"], end.get("logic") == "OR", end.get("conditions", [])
            rules = [(stat_idx[c["stat_id"]], OPS[c["op"]], float(c["value"])) for c in conds]
            if m_turn > horizon:
                ok_reach = False
            elif not conds:
                ok_reach = True
            elif is_or:
                ok_reach = any(_stat_interval_satisfiable(reach_low[stat_idx[c["stat_id"]]], reach_high[stat_idx[c["stat_id"]]],
                                                          c["op"], float(c["value"])) for c in conds)
            else:
                ok_reach = _and_conditions_satisfiable(conds, stat_idx, reach_low, reach_high)
            if ok_reach:
                compiled_reachable.append((eid, m_turn, _compile_ending_check(rules, is_or)))

        n_reachable = len(compiled_reachable)
        max_overlap_pairs = n_reachable * (n_reachable - 1) // 2
        max_min_turn = max((m_turn for _, m_turn, _ in compiled_reachable), default=0)
        low_ids = {end["id"] for end in candidates if end["rarity"] in {"N", "R"}}
        high_ids = {end["id"] for end in candidates if end["rarity"] in {"SR", "SSR"}}
        reach: dict[str, list[float]] = {end["id"]: [] for end in candidates}
        overlap: set[tuple[str, str]] = set()
        capture: Counter = Counter()
        if n_reachable == 0:
            for times in reach.values():
                times.extend([math.inf] * n_sim)
        else:
            if horizon <= max_steps:
                step_turns = [(t, 1, 1.0) for t in range(1, horizon + 1)]
            else:
                step = math.ceil(horizon / max_steps)
                step_turns, prev, t = [], 0, step
                while t < horizon:
                    step_turns.append((t, t - prev, math.sqrt(t - prev)))
                    prev, t = t, t + step
                step_turns.append((horizon, horizon - prev, math.sqrt(horizon - prev)))
            rng = random.Random(42)
            rand, sqrt = rng.random, math.sqrt
            active_update_indices = [i for i in range(n_stats) if guides_per_stat[i]]
            can_saturate = not any(can_inc[i] and can_dec[i] for i in range(n_stats))
            all_indices = tuple(range(n_stats))
            for _ in range(n_sim):
                vals, first = list(init_vals), {}
                for turn, dt, sqrt_dt in step_turns:
                    for i in active_update_indices:
                        if dt == 1:
                            guides = guides_per_stat[i]
                            lo_d, mode_d, hi_d, c_d = guides[int(rand() * len(guides))]
                            if lo_d == hi_d:
                                delta = lo_d
                            else:
                                u, span_d = rand(), hi_d - lo_d
                                delta = (lo_d + sqrt(u * span_d * (mode_d - lo_d))) if u < c_d else (
                                    hi_d - sqrt((1.0 - u) * span_d * (hi_d - mode_d)))
                        else:
                            mean_s, std_s, step_lo, step_hi = stat_step_params[i]
                            delta = dt * mean_s if std_s == 0.0 else max(
                                dt * step_lo, min(dt * step_hi, dt * mean_s + (rand() + rand() + rand() - 1.5) * 2.0 * sqrt_dt * std_s))
                        vals[i] = max(lows[i], min(highs[i], vals[i] + delta))
                    eligible = [eid for eid, m_turn, check_fn in compiled_reachable if turn >= m_turn and check_fn(vals)]
                    if len(eligible) > 1:
                        overlap.update(combinations(sorted(eligible), 2))
                    for eid in eligible:
                        first.setdefault(eid, turn)
                    if len(first) == n_reachable and (len(eligible) == n_reachable or len(overlap) == max_overlap_pairs):
                        break
                    if can_saturate and turn >= max_min_turn and all(
                        (not can_inc[i] and not can_dec[i]) or (vals[i] <= lows[i] and not can_inc[i])
                        or (vals[i] >= highs[i] and not can_dec[i]) for i in all_indices
                    ):
                        break
                first_low = min((first.get(eid, math.inf) for eid in low_ids), default=math.inf)
                for eid, times in reach.items():
                    t_hit = first.get(eid, math.inf)
                    times.append(t_hit)
                    if eid in high_ids and first_low < t_hit < math.inf:
                        capture[eid] += 1

        result = {}
        for ending in candidates:
            eid, times = ending["id"], sorted(reach[ending["id"]])
            n_t = len(times)
            quantiles = {f"p{q}": (t if math.isfinite(t) else None) for q in (10, 50, 90)
                         for t in [times[max(0, min(n_t - 1, round(q / 100 * (n_t - 1))))]]}
            reached = sum(math.isfinite(t) for t in times)
            rate = capture[eid] / reached if reached and eid in high_ids else None
            result[eid] = {**quantiles, "reach_rate": reached / n_sim, "capture_rate": rate}
            if rate is not None and rate > 0.05:
                warnings.append(f"{key}/{eid}: 하위 엔딩 선점률 {rate:.1%}.")
            if ending["rarity"] == "SSR" and (quantiles["p50"] is None or quantiles["p50"] > target * 1.3):
                warnings.append(f"{key}/{eid}: SSR 중앙 도달 턴이 목표의 130% 초과 또는 미도달.")
        for left, right in sorted(overlap):
            if " ".join(endings[left]["trigger_prompt"].casefold().split()) != " ".join(endings[right]["trigger_prompt"].casefold().split()):
                warnings.append(f"{key}: 엔딩 조건 중첩 {left}, {right}.")
        results[key] = {"runs": n_sim, "seed": 42, "horizon": horizon, "endings": result}
    return results


def trigger_registry(triggers) -> dict[tuple[str, str], str]:
    if isinstance(triggers, dict):
        if "categories" in triggers or "situations" in triggers:
            cats = [pl.nfc(str(c)) for c in triggers.get("categories") or []]
            sits = [pl.nfc(str(s)) for s in triggers.get("situations") or []]
            return {(c, s): f"{c}_{s}" for c in cats for s in sits}
        matrix = triggers.get("media_matrix")
        triggers = triggers.get("image_triggers", matrix.get("cuts") if isinstance(matrix, dict) else None)
    registry: dict[tuple[str, str], str] = {}
    for entry in triggers if isinstance(triggers, list) else []:
        if not isinstance(entry, dict):
            continue
        cat, sit = str(entry.get("category") or "").strip(), str(entry.get("situation") or "").strip()
        if not (cat and sit):
            cat, _, sit = str(entry.get("trigger") or "").strip().partition("_")
        if cat:
            key = (pl.nfc(cat), pl.nfc(sit))
            registry[key] = str(entry.get("asset_id") or "_".join(filter(None, key)))
    return registry


def _check_trigger_vocabulary(registry: dict[tuple[str, str], str]) -> None:
    vocab = list(dict.fromkeys(word for key in registry for word in key if word))
    for left, right in combinations(vocab, 2):
        if left in right or right in left:
            raise ValueError(f"트리거 어휘 부분문자열 충돌: {left}, {right}")


def _grid_probes(registry: dict[tuple[str, str], str]) -> list[dict] | None:
    cats = list(dict.fromkeys(c for c, s in registry if s))
    sits = list(dict.fromkeys(s for _, s in registry if s))
    for cat_pair in combinations(cats, 2):
        for sit_pair in combinations(sits, 2):
            cells = [(c, s) for c in cat_pair for s in sit_pair]
            if all(cell in registry for cell in cells):
                assets = [registry[cell] for cell in cells]
                return [{"probe_id": f"P{n}", "category": c, "situation": s, "expect_asset_id": registry[(c, s)],
                         "must_not_fire": [a for a in assets if a != registry[(c, s)]],
                         "utterance": f"{c}의 {s} 장면이 화면에 나오도록 이어 가 줘."} for n, (c, s) in enumerate(cells, 1)]
    return None


def generate_2x2_trigger_probes(triggers) -> list[dict]:
    registry = trigger_registry(triggers)
    _check_trigger_vocabulary(registry)
    probes = _grid_probes(registry)
    if probes is None:
        raise ValueError("2×2 완전 격자(분류 2 × 상황 2)를 만들 수 있는 트리거 조합이 없습니다.")
    return probes


def generate_per_trigger_probes(registry: dict[tuple[str, str], str]) -> list[dict]:
    assets = list(dict.fromkeys(registry.values()))
    probes = []
    for n, ((cat, sit), asset) in enumerate(registry.items(), 1):
        phrase = f"{cat}의 {sit}" if sit else cat
        for form, utt in (("prose", f"{phrase} 장면이 화면에 나오도록 서술로 이어 가 줘."),
                          ("dialogue", f"{phrase} 장면을 인물 대사로 이어 가 줘.")):
            probes.append({"probe_id": f"T{n}-{form}", "form": form, "category": cat, "situation": sit,
                           "expect_asset_id": asset, "must_not_fire": [a for a in assets if a != asset], "utterance": utt})
    return probes


def trigger_probe_report(data) -> dict:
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


def _extract_slot_tokens(spec: dict) -> list[str]:
    tokens: list[str] = list(pl.USER_TOKENS)
    hero = spec.get("protagonist")
    if isinstance(hero, dict):
        tokens.extend(pl.nfc(v.strip()) for v in [hero.get("name"), *_as_list(hero.get("aliases"))] if isinstance(v, str) and v.strip())
    elif isinstance(hero, str) and hero.strip():
        tokens.append(pl.nfc(hero.strip()))
    for entry in spec.get("cast") if isinstance(spec.get("cast"), list) else []:
        if not isinstance(entry, dict):
            continue
        role, mode = str(entry.get("role", "")).strip().lower(), str(entry.get("mode", "")).strip().lower()
        if (entry.get("id") == "P" or role in {"protagonist", "user", "pc", "player", "주인공"}
                or mode in {"novel_pc", "user"} or entry.get("is_protagonist") is True):
            tokens.extend(pl.nfc(v.strip()) for v in [entry.get("name"), *_as_list(entry.get("aliases"))] if isinstance(v, str) and v.strip())
    return list(dict.fromkeys(tok for tok in tokens if tok))


_OPENERS = ("첫째 단서부터 확인하듯", "등불을 조금 더 낮춘 채", "문틈으로 들어오는 바람을 막으며",
            "책상 위 먼지를 손등으로 쓸어내고", "발걸음 소리가 멎은 틈을 타", "낡은 철제 상자 뚜껑을 젖히며", "젖은 바닥을 한 번 훑어본 뒤")
_CLOSERS = ("이제 숨겨 둔 시각을 밝힐 차례다.", "다음 질문에 따라 판세가 달라진다.", "빈칸 하나만 채워지면 전체가 드러난다.",
            "남은 시간이 길지 않다는 신호다.", "진실과 체면 사이에서 선을 그어야 한다.", "누가 먼저 입을 열지 공기가 팽팽해진다.",
            "잠긴 자물쇠 너머의 사실이 코앞이다.", "그 물건이 왜 여기 놓였는지 설명이 필요하다.", "단 한 번의 대답으로 오해가 갈릴 수 있다.",
            "어젯밤 흔적이 아직 마르지 않은 채 남아 있다.", "상대의 태도가 방금 전과 완전히 달라졌다.",
            "망설이는 사이 다른 단서가 사라질 수 있다.", "결정을 미룰수록 대가가 커지는 국면이다.")


def _actor_verbs(actor: str) -> tuple[str, ...]:
    return (f"{actor}의 시선이 장부 안쪽 행으로 옮겨 갔다", f"{actor}가 서랍 틈새에서 접힌 종이를 꺼내 보였다",
            f"{actor}는 창밖 부표 불빛을 가리키며 목소리를 낮췄다", f"{actor}가 문고리를 잠그고 다음 조건을 먼저 내밀었다",
            f"{actor}는 기록지 끝단을 엄지로 눌러 표시를 남겼다", f"{actor}가 탁자 건너편으로 열쇠 꾸러미를 밀어 놓았다",
            f"{actor}는 벽면 시간표를 두드리며 답을 재촉했다", f"{actor}가 코트 주머니에서 작은 수첩을 펼쳐 들었다",
            f"{actor}는 계단 아래 기척을 살피다 말을 끊었다", f"{actor}가 잉크병 마개를 열어 펜촉을 적셨다",
            f"{actor}는 촛불 심지를 다듬으며 표정을 굳혔다")


def _load_driver_turns(driver: str | list[dict] | Callable | None, turns: int,
                       spec: dict, start: dict, non_static_cuts: list[dict],
                       stat_index: dict[str, dict], active_stat_ids: list[str]) -> tuple[str, list[dict]]:
    if driver is None or driver == "deterministic":
        replies = [str(r).strip() for r in _as_list(start.get("recommended_replies")) if str(r).strip()]
        books = [b for b in _as_list(spec.get("keywordbook")) if isinstance(b, dict) and not b.get("always_on")]
        book_keywords = [pl.nfc(str(k)).strip() for b in books for k in _as_list(b.get("keywords"))[:1] if str(k).strip()]
        stat_actions = [str(act).strip() for sid in active_stat_ids
                        for act in sorted((stat_index.get(sid, {}).get("delta_guide") or {})) if str(act).strip()]
        npc_names = [str(c.get("category") or c.get("name") or "").strip()
                     for c in _as_list((spec.get("media_matrix") or {}).get("characters"))
                     if isinstance(c, dict) and str(c.get("category") or c.get("name") or "").strip()]
        generated: list[dict] = []
        for turn_idx in range(1, turns + 1):
            reply = replies[(turn_idx - 1) % len(replies)] if replies else f"현장 단서 {turn_idx}번을 확인한다"
            extras: list[str] = []
            if book_keywords and (kw := book_keywords[(turn_idx - 1) % len(book_keywords)]).casefold() not in reply.casefold():
                extras.append(kw)
            if stat_actions and (act := stat_actions[(turn_idx - 1) % len(stat_actions)]).casefold() not in reply.casefold() and act not in extras:
                extras.append(act)
            user_msg = reply if not extras else f"{reply} ({', '.join(extras)})"
            cut_hint = ""
            if non_static_cuts:
                cut = non_static_cuts[(turn_idx - 1) % len(non_static_cuts)]
                trig, cat, sit, aid = (str(cut.get(k) or "").strip() for k in ("trigger", "category", "situation", "asset_id"))
                cut_hint = f" [{trig or f'{cat} {sit}'.strip() or aid}]"
            verbs = _actor_verbs(npc_names[(turn_idx - 1) % len(npc_names)] if npc_names else "상대")
            assistant_msg = (f"{_OPENERS[(turn_idx - 1) % len(_OPENERS)]} {verbs[(turn_idx - 1) % len(verbs)]}.{cut_hint} "
                             f"{_CLOSERS[(turn_idx - 1) % len(_CLOSERS)]} ({turn_idx}회차)")
            generated.append({"user": user_msg, "assistant": assistant_msg})
        return "deterministic", generated
    if isinstance(driver, str):
        path = Path(driver)
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        raw_turns = raw.get("turns") if isinstance(raw, dict) else raw if isinstance(raw, list) else None
        if raw_turns is None:
            raise ValueError("driver JSON은 [{user, assistant}, ...] 또는 {\"turns\": [...]} 형식이어야 합니다.")
        if not isinstance(raw_turns, list) or not raw_turns:
            raise ValueError("driver 턴 목록이 비어 있습니다.")
        driver_list, driver_name = raw_turns, f"json:{path.name}"
    elif isinstance(driver, list):
        if not driver:
            raise ValueError("driver 턴 목록이 비어 있습니다.")
        driver_list, driver_name = driver, "script"
    elif callable(driver):
        state, called = {"spec": spec, "start": start, "turns": turns}, []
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


def simulate_session(spec: dict, *, start_id: str | None = None, turns: int = 8,
                     driver: str | list[dict] | Callable | None = None, profile: dict | None = None,
                     base_dir: Path | None = None, mode: str = "standard") -> dict:
    """Run an offline multi-turn session simulation over a ``work_spec/1`` document with Korean collision ``match_log``."""
    from misen.targets import crack as _crack

    if not isinstance(spec, dict):
        raise ValueError("스펙 최상위는 JSON 객체여야 합니다.")
    _crack.spec_schema(spec)
    if type(turns) is not int or not (1 <= turns <= 50):
        raise ValueError("turns: 1~50 범위의 정수가 필요합니다.")
    if mode not in VALID_SIM_MODES:
        raise ValueError(f"mode는 {'/'.join(VALID_SIM_MODES)} 중 하나여야 합니다.")
    if base_dir is not None:
        resolved = _crack.resolve_spec(spec, Path(base_dir))
    else:
        resolved = dict(spec)
        resolved["start_settings"] = [dict(s) for s in _rw(resolved, "start_settings")]
        if _tf(resolved, "custom_template_file"):
            raise ValueError("custom_template_file을 읽을 base_dir가 필요합니다.")
        resolved["custom_template"] = _tf(resolved, "custom_template")
        for s in resolved["start_settings"]:
            if _tf(s, "prologue_file"):
                raise ValueError("prologue_file을 읽을 base_dir가 필요합니다.")
            s["prologue"] = _tf(s, "prologue")

    starts = _rw(resolved, "start_settings")
    if not starts:
        raise ValueError("start_settings가 비어 있습니다.")
    start = starts[0] if start_id is None else next((s for s in starts if s.get("id") == start_id), None)
    if start is None:
        raise ValueError(f"알 수 없는 start_id: {start_id!r}")

    profile = profile or _crack.load_platform_profile()
    mode_cfg = keywordbook_mode_limits(profile, mode)
    stat_ref_errors: list[str] = []
    stat_index = _crack._by_id(_rw(resolved, "stats"), "stats", stat_ref_errors)
    ending_index = _crack._by_id(_rw(resolved, "endings"), "endings", stat_ref_errors)
    active_stat_ids, active_ending_ids = _rw(start, "stat_ids", str), _rw(start, "ending_ids", str)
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
            for cond in _rw(end, "conditions"):
                csid = _tf(cond, "stat_id")
                if csid not in stat_index or csid not in active_stat_ids or _tf(cond, "op") not in OPS:
                    stat_ref_errors.append(f"endings.{eid}: 조건 stat_id/op 오류 ({csid!r})")
                if type(cond.get("value")) not in (int, float):
                    stat_ref_errors.append(f"endings.{eid}: 조건 value 숫자 오류")

    cuts = _rw(_crack.object_field(resolved, "media_matrix", {}), "cuts")
    non_static_cuts = [c for c in cuts if str(c.get("kind", "cut")) not in {"cover", "ending"}]
    driver_name, turn_items = _load_driver_turns(driver, turns, resolved, start, non_static_cuts, stat_index, active_stat_ids)
    report = pl._new_report("simulate", str(resolved.get("front_door", {}).get("title") or start.get("id") or "simulate"))
    gates = report["gates"]

    ghost_dialogue, ghost_inner, ghost_action = _crack.ghost_patterns(_extract_slot_tokens(resolved))
    ghost_hits: list[str] = []
    for where, text in [("prologue", _tf(start, "prologue")), *((f"turn{i}", it["assistant"]) for i, it in enumerate(turn_items, 1))]:
        for line in pl.nfc(text).splitlines():
            narration = pl.QUOTE_RE.sub(" ", line)
            for kind, rx, tgt in (("대사", ghost_dialogue, line), ("내면", ghost_inner, narration), ("강제 행동", ghost_action, narration)):
                if found := rx.search(tgt):
                    ghost_hits.append(f"{where} 이용자 {kind}: '{found.group(0)[:30]}'")
    _hard(gates, "ghostwriting", not ghost_hits, len(ghost_hits), 0, "; ".join(ghost_hits[:4]))

    loop_hits, norm_turns, gram_turns, block_turns = [], [], [], []
    for idx, item in enumerate(turn_items, 1):
        reply = item["assistant"]
        norm = pl.shingle_norm(reply)
        grams = {norm[i:i + 4] for i in range(len(norm) - 3)} if len(norm) >= 4 else set()
        blocks = {pl.shingle_norm(seg) for seg in re.split(r"[\n]+|(?<=[.!?…])\s+", pl.nfc(reply)) if len(pl.shingle_norm(seg)) >= 12}
        if norm and norm in norm_turns:
            loop_hits.append(f"turn {idx}==turn {norm_turns.index(norm) + 1} 동일 응답")
        else:
            for prev_idx, prev_grams in enumerate(gram_turns, 1):
                if grams and prev_grams and (jacc := len(grams & prev_grams) / max(1, len(grams | prev_grams))) >= 0.75:
                    loop_hits.append(f"turn {idx}~turn {prev_idx} 4-gram Jaccard {jacc:.2f} >= 0.75")
                    break
            else:
                if block_turns and (blocks & block_turns[-1]):
                    loop_hits.append(f"turn {idx} 직전 턴과 동일 블록 반복")
        norm_turns.append(norm)
        gram_turns.append(grams)
        block_turns.append(blocks)
    _hard(gates, "turn_loops", not loop_hits, len(loop_hits), 0, "; ".join(loop_hits[:4]))

    ghost_triggers, seen_assets, known_assets, known_triggers = [], set(), set(), set()
    for idx, cut in enumerate(cuts, 1):
        aid = str(cut.get("asset_id") or "").strip()
        if not aid:
            ghost_triggers.append(f"cuts[{idx}]: asset_id 없음")
        elif aid.casefold() in seen_assets:
            ghost_triggers.append(f"cuts[{idx}]: 중복 asset_id {aid!r}")
        else:
            seen_assets.add(aid.casefold())
            known_assets.add(aid.casefold())
        if trig := pl.nfc(str(cut.get("trigger") or "")).strip():
            known_triggers.add(trig.casefold())
    for trig_entry in _as_list(resolved.get("image_triggers")):
        if isinstance(trig_entry, dict):
            aid = str(trig_entry.get("asset_id") or "").strip()
            if not aid or aid.casefold() not in known_assets:
                ghost_triggers.append(f"유령 image_trigger asset_id={aid!r}")

    books = [b for b in _rw(resolved, "keywordbook") if isinstance(b, dict)]
    kw_cap, dyn_cap = int(mode_cfg["simultaneous_active_cap"]), int(mode_cfg["dynamic_active_cap"])
    max_notes_cap, note_max_u16 = int(mode_cfg["max_notes"]), int(mode_cfg["note_max_utf16"])
    kw_overflows = [f"{mode} 키워드북 노트 수 초과 ({len(books)}/{max_notes_cap})"] if len(books) > max_notes_cap else []
    fired_cuts_all, slot_cap_evictions, collisions, turn_match_logs = [], [], [], []
    fired_keys_aggregate: dict[str, list[str]] = {}
    ever_fired_notes: set[str] = set()
    peak_active_notes_u16 = 0
    stat_vals = ({sid: float(stat_index[sid].get("default", stat_index[sid]["min"])) for sid in active_stat_ids}
                 if not stat_ref_errors else {})
    triggered_endings, transcript = [], []

    for idx, item in enumerate(turn_items, 1):
        user_msg, assistant_msg = item["user"], item["assistant"]
        turn_raw = f"{user_msg}\n{assistant_msg}"
        turn_folded = pl.nfc(turn_raw).casefold()
        for m in _INLINE_IMAGE_REF_RE.finditer(turn_raw):
            ref = next((g for g in m.groups() if g), "").strip()
            stem = Path(ref).stem.casefold() if "." in ref else ref.casefold()
            if ref.casefold() not in known_assets and stem not in known_assets and ref.casefold() not in known_triggers:
                ghost_triggers.append(f"turn {idx} 유령 이미지 참조 {ref!r}")

        always_hits, dynamic_hits, turn_collisions = [], [], []
        for bi, b in enumerate(books, 1):
            note_name = str(b.get("name") or f"#{bi}")
            note_u16 = utf16_len(str(b.get("content") if b.get("content") is not None else (b.get("prompt") or "")))
            is_always = bool(b.get("always_on"))
            matched_keys, valid_key_hits, note_cols = [], 0, []
            for raw_k in _as_list(b.get("keywords")):
                if kw_str := str(raw_k).strip():
                    valid_s, col_s = analyze_korean_keyword_matches(turn_raw, kw_str)
                    if valid_s or col_s:
                        matched_keys.append(kw_str)
                    valid_key_hits += len(valid_s)
                    note_cols.extend({"turn": idx, "note": note_name, "keyword": kw_str, "surface": s} for s in col_s)
            for col_rec in note_cols:
                col_rec["unintended_fire"] = not is_always and valid_key_hits == 0
                turn_collisions.append(col_rec)
                collisions.append(col_rec)
            if is_always or matched_keys:
                keys_used = ["<always_on>"] if is_always and not matched_keys else matched_keys
                ever_fired_notes.add(note_name)
                agg = fired_keys_aggregate.setdefault(note_name, [])
                agg.extend(k_u for k_u in keys_used if k_u not in agg)
                (always_hits if is_always else dynamic_hits).append((note_name, note_u16, keys_used))

        ordered_hits = always_hits + dynamic_hits
        active_kw = [n for n, _, _ in ordered_hits]
        if mode == "spec_house" and len(dynamic_hits) > dyn_cap:
            kept_dyn = dynamic_hits[:dyn_cap]
            evicted = [n for n, _, _ in dynamic_hits[dyn_cap:]]
            kept_hits = (always_hits + kept_dyn)[:kw_cap]
            evicted.extend(n for n, _, _ in (always_hits + kept_dyn)[kw_cap:] if n not in evicted)
            kw_overflows.append(f"turn {idx}: spec_house 동적 키워드북 {len(dynamic_hits)}/{dyn_cap} ({', '.join(active_kw[:5])})")
        elif len(ordered_hits) > kw_cap:
            kept_hits, evicted = ordered_hits[:kw_cap], [n for n, _, _ in ordered_hits[kw_cap:]]
            kw_overflows.append(f"turn {idx}: 키워드북 {len(active_kw)}/{kw_cap} ({', '.join(active_kw[:5])})")
        else:
            kept_hits, evicted = ordered_hits, []
        if evicted:
            slot_cap_evictions.append({"turn": idx, "kept": [n for n, _, _ in kept_hits], "evicted": evicted, "cap": kw_cap})
        kept_u16 = sum(u for _, u, _ in kept_hits)
        peak_active_notes_u16 = max(peak_active_notes_u16, kept_u16)
        turn_match_logs.append({"turn": idx, "active_notes": [n for n, _, _ in kept_hits],
                                "fired_keys": {n: ks for n, _, ks in ordered_hits}, "evicted_notes": evicted,
                                "active_notes_utf16": kept_u16, "collisions": turn_collisions})

        fired_turn: list[str] = []
        for cut in non_static_cuts:
            aid = str(cut.get("asset_id") or "").strip()
            trig, cat, sit = (pl.nfc(str(cut.get(k) or "")).strip().casefold() for k in ("trigger", "category", "situation"))
            if (trig and trig in turn_folded) or (aid and aid.casefold() in turn_folded) or (cat and sit and cat in turn_folded and sit in turn_folded):
                fired_turn.append(aid)
                if aid not in fired_cuts_all:
                    fired_cuts_all.append(aid)

        if not stat_ref_errors:
            explicit_deltas = item.get("stat_deltas") if isinstance(item.get("stat_deltas"), dict) else {}
            for sid in active_stat_ids:
                st, delta = stat_index[sid], 0.0
                if sid in explicit_deltas and type(explicit_deltas[sid]) in (int, float):
                    delta = float(explicit_deltas[sid])
                elif isinstance(guide := st.get("delta_guide"), dict) and guide:
                    md = next((v for act, v in sorted(guide.items()) if act and act.casefold() in turn_folded), None)
                    if md is None:
                        entries = [v for _, v in sorted(guide.items())]
                        md = entries[(idx - 1) % len(entries)]
                    delta = (float(md[1]) if len(md) == 3 else (float(md[0]) + float(md[-1])) * 0.5) if isinstance(md, list) else float(md)
                stat_vals[sid] = round(max(float(st["min"]), min(float(st["max"]), stat_vals[sid] + delta)), 4)
            for eid in active_ending_ids:
                if eid not in triggered_endings and idx >= (end := ending_index[eid])["min_turn"]:
                    conds, comb = end.get("conditions", []), (any if end.get("logic") == "OR" else all)
                    if not conds or comb(OPS[c["op"]](stat_vals[c["stat_id"]], c["value"]) for c in conds):
                        triggered_endings.append(eid)

        transcript.append({"turn": idx, "user": user_msg, "assistant": assistant_msg,
                           "fired_cuts": fired_turn, "active_keywords": active_kw, "stats": dict(stat_vals)})

    if ghost_triggers or kw_overflows:
        img_issues = [*ghost_triggers, *kw_overflows]
        _hard(gates, "image_triggers", False, len(img_issues), 0, "; ".join(img_issues[:4]))
    elif not non_static_cuts:
        _gate(gates, "image_triggers", "PASS", 0, 0, "INFO", "비표지/비엔딩 미디어 컷이 없어 트리거 검사 통과")
    elif not fired_cuts_all:
        _warn(gates, "image_triggers", False, 0, ">=1", f"미디어 컷 {len(non_static_cuts)}개 중 발동 0건", tag="CAL")
    else:
        _hard(gates, "image_triggers", True, len(fired_cuts_all), ">=1")

    _warn(gates, "keyword_substring_collisions", not collisions, len(collisions), 0,
          "한국어 복합어 부분문자열 오발동: " + ", ".join(f"turn{c['turn']}:{c['keyword']}→{c['surface']}" for c in collisions[:4]),
          tag="CAL")

    reachable_endings, unreachable_endings = [], []
    if stat_ref_errors:
        _hard(gates, "stat_ending_diagnostics", False, len(stat_ref_errors), 0, "; ".join(stat_ref_errors[:4]))
    else:
        sim_errors, sim_warnings = [], []
        t_turns = resolved.get("target_session_turns", 100)
        t_turns = t_turns if type(t_turns) is int and 1 <= t_turns <= 1000 else 100
        start_sim = _ending_simulation([start], stat_index, ending_index, t_turns, sim_errors, sim_warnings).get(
            str(start.get("id")), {}).get("endings", {})
        for eid in active_ending_ids:
            (reachable_endings if start_sim.get(eid, {}).get("reach_rate", 0.0) > 0.0 else unreachable_endings).append(eid)
        if sim_errors:
            _hard(gates, "stat_ending_diagnostics", False, len(sim_errors), 0, "; ".join(sim_errors[:4]))
        elif unreachable_endings:
            _warn(gates, "stat_ending_diagnostics", False, len(unreachable_endings), 0,
                  "도달 불가 엔딩: " + ", ".join(unreachable_endings), tag="CAL")
        else:
            _hard(gates, "stat_ending_diagnostics", True, len(reachable_endings), len(active_ending_ids))

    tpl_u16, pmax_u16 = utf16_len(resolved.get("custom_template", "")), int(profile["prompt_max_utf16"])
    ncap_u16 = max(1, kw_cap * note_max_u16)
    all_note_names = [str(b.get("name") or f"#{bi}") for bi, b in enumerate(books, 1)]
    match_log = {
        "mode": mode, "mode_limits": mode_cfg, "fired_keys": fired_keys_aggregate, "turns": turn_match_logs,
        "slot_cap_evictions": slot_cap_evictions, "collisions": collisions,
        "unfired_notes": [n for n in all_note_names if n not in ever_fired_notes],
        "utf16_budget": {"template_utf16": tpl_u16, "prompt_max_utf16": pmax_u16, "template_utilization": round(tpl_u16 / max(pmax_u16, 1), 4),
                         "active_notes_peak_utf16": peak_active_notes_u16, "active_notes_cap_utf16": kw_cap * note_max_u16,
                         "active_notes_utilization": round(peak_active_notes_u16 / ncap_u16, 4), "combined_peak_utf16": tpl_u16 + peak_active_notes_u16},
    }
    pl.finalize(report, strict=False)
    report.update(errors=list(report["s1_issues"]), start_id=start.get("id"), mode=mode, turns_requested=turns, turns_executed=len(transcript),
                  driver=driver_name, checks={g["id"]: g for g in gates}, transcript=transcript, match_log=match_log, final_stats=stat_vals,
                  reachable_endings=reachable_endings, unreachable_endings=unreachable_endings, triggered_endings=triggered_endings, fired_cuts=fired_cuts_all)
    report["metrics"].update(start_id=start.get("id"), mode=mode, turns_executed=len(transcript), non_static_cuts=len(non_static_cuts),
                             fired_cuts=len(fired_cuts_all), collision_count=len(collisions), eviction_turns=len(slot_cap_evictions),
                             final_stats=stat_vals, reachable_endings=reachable_endings, unreachable_endings=unreachable_endings)
    if base_dir is not None:
        project_state.record_telemetry(
            base_dir, "crack_simulate", readonly=True, ok=report["ok"], turns=len(transcript), collision_count=len(collisions),
            hard_fail_count=report["hard_fail_count"], warn_count=report["warn_count"],
            hard_fails=[g["id"] for g in gates if g["status"] == "FAIL"], warns=[g["id"] for g in gates if g["status"] == "WARN"])
    return report
