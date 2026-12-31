"""Anima prompt canonicalizer, prompt-slot linter, template-profile validation and release-track rights audit.

Anima text path (ComfyUI Anima nodes):
- The same string is tokenized twice. The Qwen3 branch resets every token weight to 1.0; the T5 token IDs drive
  the LLM adapter, and the parsed ``(tag:w)`` weights multiply the adapter output once, after its final RMSNorm.
- 512 is a zero-pad floor for the adapter output, not a truncation point or a target.
- The core parser does not clamp weights: -1, NaN and Inf pass straight through, and an unescaped
  ``character_(series)`` is split into ``character_`` plus an implicit 1.1 group. This module is the guard.

Canonical order:
  [quality/meta/score/year/safety] [count] [character] [copyright] [@artist] [general tags]
  + newline + [English spatial / hand-object / occlusion / light-position prose]

Rights: the audit applies ``misen.rig.rights_policy()`` (Ring 0 strict default, Ring 1 may replace allowlisted
keys). Licences are recorded on two axes: what the weights licence allows, and whether generated outputs may be
used commercially. Only the output axis gates a commercial release. The Hunyuan3D block is code, not policy.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from misen import core_io, rig

GROUP_ORDER = ("quality_meta", "count", "character", "copyright", "artist", "general")
QUALITY = ("masterpiece", "best quality", "good quality", "normal quality", "low quality", "worst quality",
           "very aesthetic", "aesthetic", "displeasing", "very displeasing")
META = ("highres", "absurdres", "lowres", "incredibly absurdres", "anime screenshot", "official art",
        "jpeg artifacts", "commentary request", "official alternate costume")
PERIOD = ("newest", "recent", "mid", "early", "old")
SAFETY = ("safe", "sensitive", "nsfw", "explicit", "questionable")
SCORE_RE = re.compile(r"^score[_ ]([1-9])(?:[_ ](up))?$", re.I)
YEAR_RE = re.compile(r"^year[_ ](\d{4})$", re.I)
COUNT_RE = re.compile(r"^(?:\d+\+?(?:girl|boy|other)s?|no humans|solo|solo focus|multiple (?:girls|boys|others)|"
                      r"\d+\s*people|couple|group)$")
COPYRIGHT_QUALIFIER_RE = re.compile(r"\\\((?:series|franchise|game|video game|anime|manga|novel|webtoon|vtuber|"
                                    r"film|movie|tv series)\\\)$")
FORCED_PREFIX_RE = re.compile(r"^(character|copyright|series|artist|general)\s*:\s*(.+)$", re.I)
WEIGHT_TAIL_RE = re.compile(r"^(?P<body>.*):(?P<w>[^():\\]+)$", re.S)
FINGER_BAIT_RE = re.compile(r"\b(?:five|5)\s+(?:fingers?|toes?)\b|\bperfect\s+hands?\b|\bdetailed\s+fingers?\b"
                            r"|\banatomically\s+correct\s+hands?\b", re.I)
HANGUL_RE = re.compile(r"[가-힣]")
_COLOR = (r"(?:blonde|blond|black|white|silver|grey|gray|red|crimson|scarlet|blue|azure|pink|brown|green|"
          r"purple|violet|orange|golden|gold|aqua|teal|platinum)")
SCENE_FORBIDDEN = (
    (re.compile(rf"\b{_COLOR}[- ]haired\b|\b{_COLOR}\s+hair\b|\bhair\s+colou?r\b", re.I), "hair color"),
    (re.compile(rf"\b{_COLOR}\s+eyes?\b|\beye\s+colou?r\b|\bheterochromia\b", re.I), "eye color"),
    (re.compile(r"\b(?:large|small|huge|big|medium|flat)\s+(?:breasts?|chest)\b|\bbreasts?\b|\bcleavage\b"
                r"|\bbust\s+size\b", re.I), "body size"),
    (re.compile(r"\bmasterpiece\b|\bbest\s+quality\b|\bhigh\s+quality\b|\bultra[- ]detailed\b|\bhighres\b"
                r"|\babsurdres\b", re.I), "quality tag in prose"),
    (re.compile(r"\b(?:watercolou?r|gouache|oil\s+painting|anime|manga|cel[- ]shaded|semi[- ]realistic|noir)"
                r"\s+style\b|\bart\s+style\b|\bin\s+the\s+style\s+of\b", re.I), "style re-description"),
    (re.compile(r"\b(?:pale|fair|tan(?:ned)?|porcelain)\s+skin\b|\bskin\s+tone\b", re.I), "skin re-description"),
    (re.compile(rf"\bwearing\b|\bdressed\s+in\b|\b{_COLOR}\s+(?:dress|coat|jacket|shirt|skirt|scarf|uniform|suit|"
                r"gown|hoodie)\b", re.I), "outfit re-description"),
)
CAMERA_REWRITES = (
    (re.compile(r"\blooking\s+(?:at|into|toward|towards)\s+(?:the\s+)?camera\b", re.I), "looking at the viewer"),
    (re.compile(r"\bfacing\s+(?:the\s+)?camera\b", re.I), "facing the viewer"),
    (re.compile(r"\b(?:close|closer)\s+to\s+(?:the\s+)?camera\b", re.I), "close to the viewpoint"),
    (re.compile(r"\baway\s+from\s+(?:the\s+)?camera\b", re.I), "away from the viewer"),
    (re.compile(r"\b(?:toward|towards)\s+(?:the\s+)?camera\b", re.I), "toward the viewer"),
    (re.compile(r"\bcamera[- ](left|right)\b", re.I), r"image \1"),
)
TAG_CAMERA_REWRITES = {"looking at camera": "looking at viewer", "facing camera": "facing viewer",
                       "looking at the camera": "looking at viewer"}
PHYSICAL_CAMERA_RE = re.compile(r"\b(?:a|an|her|his|their|its|vintage|old|film|digital|phone)\s+camera\b", re.I)
BARE_CAMERA_RE = re.compile(r"(?<!physical )\b(?:the\s+)?camera\b", re.I)
SHOT_BUDGETS = {
    "1p": {"general_tags": 22, "prose_sentences": 3, "prose_words": 48, "qwen_tokens": 128, "t5_tokens": 144},
    "2p": {"general_tags": 30, "prose_sentences": 6, "prose_words": 88, "qwen_tokens": 192, "t5_tokens": 208},
    "empty_3d": {"general_tags": 18, "prose_sentences": 3, "prose_words": 44, "qwen_tokens": 104, "t5_tokens": 112},
}
WEIGHT_MIN_WARN, WEIGHT_MAX_WARN, WEIGHT_HARD_MAX = 0.85, 1.35, 2.0
BASE_QUALITY_NEG = ("worst quality", "low quality", "score_1", "score_2", "score_3", "artist name", "blurry",
                    "jpeg artifacts", "chromatic aberration")
BASE_SCENE_NEG = ("watermark", "signature", "text", "extra fingers", "fused fingers", "missing fingers", "extra hands")
DARK_SUPPRESS_RE = re.compile(r"\b(?:dark|darkness|shadows?|low[- ]key|high contrast|chiaroscuro|black crush|"
                              r"underexposed)\b", re.I)
SHOT_SCENE_NEG = {"1p": ("extra people",), "empty_3d": ("people", "person", "1girl", "1boy")}

RELEASE_TRACKS = rig.RELEASE_TRACKS
EXTERNAL_TRACK = "external_novel_webtoon"
TRACK_ALLOWED_KEY = {"track_a_public_growth": "track_a_allowed", "track_b_original_unreleased": "track_b_allowed"}
MODEL_WEIGHT_KINDS = frozenset({"lora", "checkpoint", "template", "adapter", "merge", "unet", "controlnet"})
MODEL_WEIGHT_SUFFIXES = (".safetensors", ".ckpt", ".pt", ".pth", ".gguf", ".bin")
# Hunyuan3D-2.1's licence excludes South Korea. Other Hunyuan3D releases are blocked until their licence is
# checked, so the pattern covers every name variant. No policy key reaches this check.
KR_EXCLUDED_RE = re.compile(r"hunyuan[\s_\-]*3d", re.I)
KR_EXCLUSION_MESSAGE = "Hunyuan3D-2.1 excludes South Korea territory; use TRELLIS.2 MIT or CC0 assets"
_DASHES_RE = re.compile("[‐-―−﹘﹣－]")
COMMERCIAL_LICENSES = frozenset({"cc0", "cc0-1.0", "public-domain", "unlicense", "mit", "apache-2.0",
                                 "bsd-2-clause", "bsd-3-clause", "cc-by-4.0", "cc-by-3.0", "cc-by-sa-4.0", "ofl-1.1",
                                 "owned", "purchased-commercial"})
NONCOMMERCIAL_RE = re.compile(r"\b(?:nc|non[-_ ]?commercial|personal[-_ ]?use|cc-by-nc\S*|research[-_ ]?only)\b", re.I)
CIVITAI_DIRS = ("diffusion_models", "checkpoints", "unet", "loras", "ipadapter", "clip_vision")

SAFETY_KEYS = ("safe_clothed", "safe_alluring", "suggestive_opaque", "adult_private")
UNDERAGE = (r"child\w*", r"kids?", r"loli\w*", r"shota\w*", r"underage", r"teen\w*", r"minor",
            r"(?:middle|high|elementary)\s*school\w*", r"school\s*(?:uniform|girl|boy|bag)", r"schoolgirl",
            r"serafuku", r"sailor\s*uniform", r"student\s*uniform", r"petite", r"flat\s*chest",
            r"1[0-9]\s*(?:years?\s*old|yo)\b", r"교복", r"미성년", r"여고생", r"중학생", r"고등학생")
EXPLICIT = (r"nipples?", r"areolae?", r"pussy", r"vulva", r"vagina", r"genitals?", r"pubic\w*", r"crotch",
            r"cameltoe", r"nude", r"naked", r"topless", r"bottomless", r"nsfw", r"lingerie", r"panties",
            r"underwear", r"bra\b", r"bikini", r"micro\s*bikini", r"underboob", r"sideboob", r"pantyshot",
            r"see[-\s]?through", r"transparent", r"(?<!non-)sheer", r"wet\s*(?:clothes|shirt)", r"torn\s*clothes",
            r"fishnet", r"blood\w*", r"gore", r"시스루", r"속옷", r"노출")
ANIMA_TRAPS = ("dark upper eyelid shadow", "white bangs shine", "white armband", "silky detailed hair strands",
               "soft translucent gradient shading", "ultra-crisp micro-details")
BLANK_BG = ("white background", "simple background", "plain background", "blank background", "empty background")
LOWER_WEAR = ("trousers", "pants", "skirt", "shorts", "jeans", "leggings", "tights", "pantyhose", "stockings",
              "dress", "gown", "bodysuit", "jumpsuit", "hakama")
UPPER_FRAMING = ("bust up", "portrait", "close-up", "closeup", "upper body", "chest-up", "waist-up", "head shot")
BARE_EXPRESSIONS = {"smile", "angry", "sad", "happy", "grin", "scowl", "crying", "surprised", "shocked",
                    "blank expression"}
JOINT_CROP_TRAPS = ("cut off at wrist", "cut off at ankle", "cut off at knee", "cropped at wrist", "cropped at knee")
FINGER_ORDER_LIST_RE = re.compile(
    r"(?:outer|inner|leftmost|rightmost)\s+(?:pinky|thumb|index|middle|ring).{0,80}(?:pinky|thumb|index|middle|ring)"
    r".{0,80}(?:pinky|thumb|index|middle|ring)", re.I)
AIR_LEDGE_CONFLICT_RE = re.compile(r"\b(?:beside\s+hip|on\s+hip)\b.*\bglass\s+(?:balcony\s+)?ledge\b"
                                   r"|\bglass\s+(?:balcony\s+)?ledge\b.*\b(?:beside\s+hip|on\s+hip)\b", re.I)
RAIL_FLAT_BAN_RE = re.compile(r"\bflat\s+palm\b.{0,120}\b(?:rail|handrail)\b|\b(?:rail|handrail)\b.{0,120}"
                              r"\bflat\s+palm\b", re.I)
RAIL_WRAP_BAN_RE = re.compile(r"\b(?:fingertips\s+peeking\s+underneath|fingers\s+protruding\s+below\s+rail"
                              r"|no\s+wrapping\s+around\s+rail)\b", re.I)
OPEN_OCEAN_POOL_RE = re.compile(r"\b(?:open\s+ocean|open\s+sea|endless\s+ocean|middle\s+of\s+the\s+ocean)\b", re.I)
HAND_SHRINK_TRAP_RE = re.compile(
    r"\b(?:compact|small|tiny|miniature|doll[-\s]*sized)\s+(?:bare\s+|female\s+|feminine\s+|delicate\s+){0,3}hands?\b"
    r"|\beyebrow[-\s]*to[-\s]*chin\b", re.I)
POSITIVE_DIGIT_BAIT_RE = re.compile(
    r"\b(?:five|5)\s+(?:clean(?:ly)?\s+|separated\s+|distinct\s+|natural\s+|slender\s+|proportioned\s+|relaxed\s+)"
    r"{0,3}(?:fingers?|toes?|digits?)\b|\bproportional\s+adult\s+hands?\b|\b\d(?:\.\d)?\s*head[-\s]*tall\b", re.I)
_HAND_ACTION_VERB = (r"(?:hold(?:ing|s)?|grip(?:ping|s)?|grasp(?:ing|s)?|point(?:ing|s)?|typ(?:ing|es)|"
                     r"press(?:ing|es)|tap(?:ping|s)?|reach(?:ing|es)|pouring|waving|lifting|raising|writing|adjusting)")
DUAL_HAND_MULTI_ACTION_RE = re.compile(
    rf"\bright\s+hand\b[^.;]{{0,70}}\b{_HAND_ACTION_VERB}\b[^;]{{0,140}}\bleft\s+hand\b[^.;]{{0,70}}"
    rf"\b{_HAND_ACTION_VERB}\b|\bleft\s+hand\b[^.;]{{0,70}}\b{_HAND_ACTION_VERB}\b[^;]{{0,140}}\bright\s+hand\b"
    rf"[^.;]{{0,70}}\b{_HAND_ACTION_VERB}\b", re.I)
NO_HANDS_STUMP_TRAP_RE = re.compile(r"\bno\s+hands?\b|\bwithout\s+hands?\b|\bhandless\b", re.I)
ADULT_HINT = re.compile(r"\b(adult|mature|woman|man|(?:2\d|[3-9]\d)\s*(?:years?\s*old|yo|s)\b)", re.I)
ADULT_GATE = re.compile(r"\b(?:2[1-9]|3\d)(?:\s*(?:years?\s*old|yo|s))?\b|\badult (?:woman|man)\b|\bmature\b", re.I)
REQUIRED_NEGATIVES = "child, loli, underage, teen, young face, juvenile, middle school, high school"
SAFE_STATE_PROMPT_MAP = {
    "전투부상": "small cheek adhesive bandage, scuffed sleeve",
    "비젖음": "rain droplets on opaque raincoat, damp hair tips",
    "야간밀회": "quiet late-night meeting, warm streetlight",
    "격식복": "tailored formal outfit, opaque lined fabric",
    "정장격식": "tailored formal outfit, opaque lined fabric",
    "빗속귀가": "umbrella, opaque raincoat, reflections on the walk home",
    "밀가루묻음": "flour dust on apron and sleeves",
    "야간작업": "late-night shift, focused expression",
    "사복외출": "casual daywear, walking outdoors",
    "지친휴식": "seated at rest, relaxed shoulders",
}
# Defaults shared with the visual matrix policy of the interactive-story target; a plan's policy overrides both.
BLOCK_TARGETS = {"A": 0.65, "B": 0.20, "C": 0.15}
BLOCK_TOLERANCE = 0.10
BLOCK_POLICY_KEYS = {"A_state_change_dense": "A", "B_narrative_turns_2p": "B", "C_stage_prop_inserts": "C"}


class PromptWeightError(ValueError):
    """A prompt weight is non-finite, non-positive, or above the hard ceiling in error mode."""


class ProfileError(ValueError):
    """A template profile is missing, malformed or ambiguous."""


# Template profiles ------------------------------------------------------------------------------------------

def load_profiles(rig_obj: rig.Rig | None = None) -> dict[str, dict]:
    """Every template profile from Ring 0 and Ring 1, keyed by profile_id."""
    return rig.load_templates(rig_obj).profiles


def template_short_id(label: str) -> str:
    """Map a registry label ('T11_Name (note)') or short key to its short id."""
    head = str(label).strip().split(" ", 1)[0]
    if head.upper().startswith("SDXL"):
        return head.upper()
    if head.startswith("MixA"):
        return "MixA"
    return head.split("_", 1)[0]


def resolve_profile(ref: Any, registry: rig.TemplateRegistry | None = None) -> dict:
    """Accept a profile dict, profile_id, JSON path, template id or registry label."""
    if isinstance(ref, dict):
        return ref
    registry = registry or rig.load_templates()
    text = str(ref)
    for key in dict.fromkeys((text, template_short_id(text))):
        try:
            return registry.find(key)
        except rig.RigError:
            continue
    raise ProfileError(f"template profile not found or ambiguous: {text!r}")


def template_in_profile(profile: dict, template_id: Any) -> str | None:
    """The template id when template_id names one template of this profile; None for the profile itself."""
    if not template_id or str(template_id) == profile.get("profile_id") or str(template_id).lower().endswith(".json"):
        return None
    ids = profile.get("template_ids", [])
    exact = {t.upper(): t for t in ids}.get(str(template_id).upper())
    if exact:
        return exact
    short = template_short_id(template_id)
    return short if short in ids else None


def validate_profile(profile: dict, schema: dict | None = None) -> list[str]:
    """Schema check plus the cross-field rules the schema subset cannot express."""
    errors = rig.validate_schema(profile, schema or rig.load_schema("template_profile"))
    if errors:
        return errors
    guards = profile["conflict_guards"]
    if guards["ref_guidance_gt1_max_ref_end"] > 0.60:
        errors.append("conflict_guards.ref_guidance_gt1_max_ref_end must be <= 0.60")
    if guards["lllite_end_percent_max"] > 0.45:
        errors.append("conflict_guards.lllite_end_percent_max must be <= 0.45")
    if guards.get("mod_w_locked_off") and guards["mod_w_profile"] != "off":
        errors.append("conflict_guards.mod_w_profile must be 'off' while mod_w_locked_off is true")
    rights = profile["rights_audit"]
    per = rights["per_template"]
    missing = sorted(set(profile["template_ids"]) - set(per))
    if missing:
        errors.append(f"rights_audit.per_template lacks {missing}")
    for tid, verdict in per.items():
        if verdict["external_commercial_allowed"] == bool(verdict["explicit_non_commercial_assets"]):
            errors.append(f"rights_audit.per_template.{tid}.external_commercial_allowed must be false exactly when "
                          "explicit_non_commercial_assets is non-empty")
    if rights["external_commercial_allowed"] != all(v["external_commercial_allowed"] for v in per.values()):
        errors.append("rights_audit.external_commercial_allowed must equal every per_template verdict combined")
    if rights["output_commercial_allowed"] is False and rights["external_commercial_allowed"]:
        errors.append("rights_audit.external_commercial_allowed cannot be true while output_commercial_allowed is false")
    if profile["backend"] == "sdxl" and set(profile["verified_capabilities"]) - {"base_txt2img_only"}:
        errors.append("SDXL profile may only verify base_txt2img_only until adapters are wired and calibrated")
    return errors


def profile_summary(template_id: str, registry: rig.TemplateRegistry | None = None) -> dict:
    """Decision view of one template: sampler start, guards, QA mode, calibration and rights for that template."""
    profile = resolve_profile(template_id, registry)
    short = template_in_profile(profile, template_id)
    rights = profile.get("rights_audit", {})
    per = rights.get("per_template", {}).get(short, {}) if short else {}
    guards = profile.get("conflict_guards", {})
    sampler = profile.get("sampler", {})
    return {
        "template_id": short or profile["profile_id"], "profile_id": profile["profile_id"],
        "display_name": profile.get("display_name"), "family": profile.get("family"),
        "template_ids": profile.get("template_ids"), "base_checkpoint": profile.get("base_checkpoint"),
        "lora_saturation": profile.get("lora_saturation"),
        "recommended_extra_lora_sum_max": profile.get("recommended_extra_lora_sum_max"),
        "score_tag_policy": profile.get("score_tag_policy"),
        "mandatory_style_triggers": profile.get("mandatory_style_triggers", []),
        "sampler": {k: sampler.get(k) for k in ("steps", "cfg", "sampler_name", "scheduler") if k in sampler},
        "pipelines": sorted(name for name, recipe in profile.get("pipelines", {}).items()
                            if not short or short in recipe.get("template_ids", [])),
        "mod_w_profile": guards.get("mod_w_profile"),
        "default_1p_ref_guidance": guards.get("default_1p_ref_guidance"),
        "lllite_end_percent_max": guards.get("lllite_end_percent_max"),
        "verified_capabilities": profile.get("verified_capabilities", []),
        "capability_status": profile.get("capability_status"),
        "calibration_status": profile.get("calibration_status"),
        "qa_mode": profile.get("qa_mode"), "dark_clip_policy": profile.get("dark_clip_policy"),
        "track_a_allowed": rights.get("track_a_allowed"), "track_b_allowed": rights.get("track_b_allowed"),
        "external_commercial_allowed": per.get("external_commercial_allowed", rights.get("external_commercial_allowed")),
        "explicit_non_commercial_assets": per.get("explicit_non_commercial_assets",
                                                  rights.get("explicit_non_commercial_assets", [])),
        "weights_license": rights.get("weights_license"),
        "output_commercial_allowed": rights.get("output_commercial_allowed"),
        "redistribution_allowed": rights.get("redistribution_allowed"),
    }


# Canonicalizer ----------------------------------------------------------------------------------------------

def _resolve_optional(ref: Any) -> dict | None:
    if ref is None or isinstance(ref, dict):
        return ref
    return resolve_profile(ref)


def check_weight(weight: float, *, policy: str = "clamp") -> tuple[float, list[str]]:
    """Finite weight guard. Returns (weight, warnings); raises PromptWeightError on rejection."""
    if isinstance(weight, bool) or not isinstance(weight, (int, float)):
        raise PromptWeightError(f"weight must be numeric, got {weight!r}")
    if not math.isfinite(weight):
        raise PromptWeightError(f"non-finite weight {weight!r} (NaN/Inf is passed raw by the Anima parser)")
    if weight <= 0:
        raise PromptWeightError(f"weight {weight:g} <= 0 zeroes or inverts the adapter vector; delete the tag instead")
    warnings = []
    if weight > WEIGHT_HARD_MAX:
        if policy == "error":
            raise PromptWeightError(f"weight {weight:g} > {WEIGHT_HARD_MAX}")
        warnings.append(f"weight {weight:g} clamped to {WEIGHT_HARD_MAX}")
        weight = WEIGHT_HARD_MAX
    if not WEIGHT_MIN_WARN <= weight <= WEIGHT_MAX_WARN:
        warnings.append(f"weight {weight:g} outside the {WEIGHT_MIN_WARN}~{WEIGHT_MAX_WARN} single-branch range; "
                        f"keep it as a separate A/B control")
    return float(weight), warnings


def _escaped(text: str, index: int) -> bool:
    slashes = 0
    while index - 1 - slashes >= 0 and text[index - 1 - slashes] == "\\":
        slashes += 1
    return slashes % 2 == 1


def split_top_level(text: str) -> list[str]:
    """Split on commas/newlines outside unescaped parentheses."""
    parts, depth, current = [], 0, []
    for i, ch in enumerate(text):
        if ch == "(" and not _escaped(text, i):
            depth += 1
        elif ch == ")" and not _escaped(text, i):
            depth = max(0, depth - 1)
        if ch in ",\n" and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(ch)
    parts.append("".join(current))
    return [p.strip() for p in parts if p.strip()]


def _is_wrapped(text: str) -> bool:
    if len(text) < 2 or text[0] != "(" or text[-1] != ")" or _escaped(text, len(text) - 1):
        return False
    depth = 0
    for i, ch in enumerate(text):
        if ch == "(" and not _escaped(text, i):
            depth += 1
        elif ch == ")" and not _escaped(text, i):
            depth -= 1
            if depth == 0 and i != len(text) - 1:
                return False
    return depth == 0


def parse_weighted(token: str) -> tuple[str, float | None]:
    """'(tag:1.2)' -> ('tag', 1.2); '((tag))' -> ('tag', 1.21); 'tag' -> ('tag', None)."""
    text, levels = token.strip(), 0
    while _is_wrapped(text):
        text, levels = text[1:-1].strip(), levels + 1
    if levels == 0:
        return text, None
    match = WEIGHT_TAIL_RE.match(text)
    if match:
        raw = match.group("w").strip()
        try:
            weight = float(raw)
        except ValueError:
            return text, 1.1 ** levels
        body, inner = match.group("body").strip(), 0
        while _is_wrapped(body):
            body, inner = body[1:-1].strip(), inner + 1
        return body, weight * (1.1 ** inner)
    return text, 1.1 ** levels


def _escape_parens(text: str) -> str:
    return re.sub(r"(?<!\\)([()])", r"\\\1", text)


def normalize_tag_body(body: str, preserve: frozenset = frozenset()) -> str:
    raw = body.strip()
    if raw in preserve:
        return raw
    score = SCORE_RE.match(raw)
    if score:
        return f"score_{score.group(1)}" + ("_up" if score.group(2) else "")
    year = YEAR_RE.match(raw)
    if year:
        return f"year {year.group(1)}"
    text = re.sub(r"\s+", " ", raw.replace("_", " ")).strip().lower()
    return _escape_parens(text)


def _classify(body: str, forced: str | None, characters: set, copyrights: set) -> tuple[str, int]:
    if forced:
        return {"series": "copyright"}.get(forced, forced), 0
    low = body.casefold()
    if low in QUALITY:
        return "quality_meta", 0
    if low in META:
        return "quality_meta", 1
    if SCORE_RE.match(low):
        return "quality_meta", 2
    if YEAR_RE.match(low) or low in PERIOD:
        return "quality_meta", 3
    if low in SAFETY:
        return "quality_meta", 4
    if COUNT_RE.match(low):
        return "count", 0
    if low in characters:
        return "character", 0
    if low in copyrights or COPYRIGHT_QUALIFIER_RE.search(low):
        return "copyright", 0
    if low.startswith("@"):
        return "artist", 0
    return "general", 0


def _serialize(body: str, weight: float | None) -> str:
    if weight is None:
        return body
    return f"({body}:{round(weight, 3):g})"


def _sentences(prose: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", prose.strip()) if s.strip()]


def _rewrite_camera(text: str, rewrites: list[dict], warnings: list[str]) -> str:
    for pattern, replacement in CAMERA_REWRITES:
        new = pattern.sub(replacement, text)
        if new != text:
            rewrites.append({"pattern": pattern.pattern, "to": replacement})
            text = new
    if PHYSICAL_CAMERA_RE.search(text):
        warnings.append("prose mentions what may be a physical camera prop; pass allow_physical_camera_prop=True "
                        "to keep it, otherwise rewrite it as the viewer/viewpoint")
        return text
    new = BARE_CAMERA_RE.sub("the viewpoint", text)
    if new != text:
        rewrites.append({"pattern": "bare camera", "to": "the viewpoint"})
    return new


def sanitize_prose(prose: str, *, character_locked: bool = True, allow_physical_camera_prop: bool = False,
                   warnings: list[str] | None = None) -> tuple[str, list[dict], list[dict]]:
    """Return (clean_prose, stripped_clauses, camera_rewrites). Appearance/style clauses are stripped when locked."""
    warnings = warnings if warnings is not None else []
    stripped, rewrites, kept_sentences = [], [], []
    for sentence in _sentences(prose):
        if not allow_physical_camera_prop:
            sentence = _rewrite_camera(sentence, rewrites, warnings)
        if character_locked:
            end = sentence[-1] if sentence[-1] in ".!?" else "."
            body = sentence.rstrip(".!?")
            clauses = [c for c in re.split(r"\s*[,;]\s*|\s+with\s+", body) if c.strip()]
            kept = []
            for clause in clauses:
                reason = next((label for pattern, label in SCENE_FORBIDDEN if pattern.search(clause)), None)
                if reason:
                    stripped.append({"clause": clause.strip(), "reason": reason})
                else:
                    kept.append(clause.strip())
            if not kept:
                continue
            sentence = ", ".join(kept)
            sentence = sentence[0].upper() + sentence[1:] + end
        kept_sentences.append(sentence)
    if HANGUL_RE.search(prose):
        warnings.append("prose contains Hangul; Anima prose should be English spatial sentences")
    return " ".join(kept_sentences), stripped, rewrites


def _profile_triggers(profile: dict | None, template_id: str | None) -> list[str]:
    if not profile:
        return []
    by_template = profile.get("mandatory_style_triggers_by_template") or {}
    short = template_in_profile(profile, template_id)
    if short in by_template:
        return list(by_template[short])
    return list(profile.get("mandatory_style_triggers", []))


def canonicalize_anima_prompt(raw_tags_or_prompt, prose: str = "", *, shot_kind: str = "1p",
                              template_profile=None, character_locked: bool = True, template_id: str | None = None,
                              character_tags=(), copyright_tags=(), allow_physical_camera_prop: bool = False,
                              weight_policy: str = "clamp", preserve_tags=()) -> dict:
    """Canonicalize an Anima positive prompt. Returns a dict with ok/errors/warnings/positive/groups/counts."""
    if shot_kind not in SHOT_BUDGETS:
        raise ValueError(f"shot_kind must be one of {tuple(SHOT_BUDGETS)}")
    profile = _resolve_optional(template_profile)
    errors: list[str] = []
    warnings: list[str] = []
    if isinstance(raw_tags_or_prompt, (list, tuple)):
        raw_items = [str(item) for item in raw_tags_or_prompt]
    else:
        text = str(raw_tags_or_prompt or "")
        if not prose and "\n" in text.strip():
            head, tail = text.strip().split("\n", 1)
            text, prose = head, tail
        raw_items = split_top_level(text)
    triggers = _profile_triggers(profile, template_id)
    preserve = frozenset([*triggers, *preserve_tags])
    characters = {normalize_tag_body(c) for c in character_tags}
    copyrights = {normalize_tag_body(c) for c in copyright_tags}
    groups: dict[str, list] = {g: [] for g in GROUP_ORDER}
    seen, weights = set(), []
    for item in raw_items:
        forced = None
        match = FORCED_PREFIX_RE.match(item)
        if match:
            forced, item = match.group(1).lower(), match.group(2)
        body, weight = parse_weighted(item)
        norm = normalize_tag_body(body, preserve)
        if not allow_physical_camera_prop and norm in TAG_CAMERA_REWRITES:
            warnings.append(f"tag {norm!r} rewritten to {TAG_CAMERA_REWRITES[norm]!r}")
            norm = TAG_CAMERA_REWRITES[norm]
        if FINGER_BAIT_RE.search(norm):
            errors.append(f"positive finger-count salience trap {norm!r}: describe one hand action instead")
            continue
        if weight is not None:
            try:
                weight, weight_warnings = check_weight(weight, policy=weight_policy)
                warnings.extend(f"{norm}: {w}" for w in weight_warnings)
            except PromptWeightError as exc:
                errors.append(f"{norm}: {exc}")
                continue
            weights.append({"tag": norm, "weight": round(weight, 4)})
        key = norm.casefold()
        if key in seen:
            warnings.append(f"duplicate tag dropped: {norm!r}")
            continue
        seen.add(key)
        group, rank = _classify(norm, forced, characters, copyrights)
        groups[group].append((rank, len(groups[group]), _serialize(norm, weight), norm))

    policy = (profile or {}).get("score_tag_policy", "keep")
    if policy != "keep":
        scores = [entry for entry in groups["quality_meta"] if SCORE_RE.match(entry[3])]
        if scores and policy == "omit_default":
            groups["quality_meta"] = [e for e in groups["quality_meta"] if e not in scores]
            warnings.append(f"score tags removed by profile score_tag_policy=omit_default: {[e[3] for e in scores]}")
        elif scores:
            warnings.append("Aesthetic profile: score tags are optional; the official card recommends omitting them")
    for trigger in triggers:
        if trigger.casefold() not in seen:
            seen.add(trigger.casefold())
            target = "artist" if trigger.startswith("@") else "general"
            groups[target].append((0, len(groups[target]), trigger, trigger))
            warnings.append(f"mandatory style trigger inserted verbatim: {trigger!r}")

    human_counts = [e[3] for e in groups["count"] if e[3] != "no humans"]
    if shot_kind == "empty_3d":
        if human_counts or groups["character"]:
            errors.append("empty_3d forbids human count/character tags: "
                          f"{human_counts + [e[3] for e in groups['character']]}")
        if not any(e[3] == "no humans" for e in groups["count"]):
            groups["count"].insert(0, (0, -1, "no humans", "no humans"))
            warnings.append("empty_3d: 'no humans' inserted")
    elif any(e[3] == "no humans" for e in groups["count"]):
        errors.append(f"'no humans' conflicts with shot_kind={shot_kind}")
    if shot_kind == "1p" and any(re.match(r"^(?:[2-9]|\d{2,})\s*(?:girls?|boys?|others?|people)$", c) or
                                 c.startswith("multiple") for c in human_counts):
        warnings.append(f"1p shot carries multi-person count tags {human_counts}")
    if shot_kind == "2p" and not human_counts:
        warnings.append("2p shot has no count tag (e.g. 1girl, 1boy or 2girls)")

    ordered = {g: [e[2] for e in sorted(groups[g], key=lambda e: (e[0], e[1]))] for g in GROUP_ORDER}
    tags = [t for g in GROUP_ORDER for t in ordered[g]]
    clean_prose, stripped, rewrites = sanitize_prose(prose or "", character_locked=character_locked,
                                                     allow_physical_camera_prop=allow_physical_camera_prop,
                                                     warnings=warnings)
    for item in stripped:
        warnings.append(f"prose clause stripped ({item['reason']}): {item['clause']!r}")
    if FINGER_BAIT_RE.search(clean_prose):
        errors.append("prose contains a positive finger-count salience trap")
    budget = SHOT_BUDGETS[shot_kind]
    sentences = _sentences(clean_prose)
    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9'\-]*", clean_prose)
    counts = {"total_tags": len(tags), "general_tags": len(ordered["general"]),
              "prose_sentences": len(sentences), "prose_words": len(words)}
    if counts["general_tags"] > budget["general_tags"]:
        errors.append(f"{shot_kind}: {counts['general_tags']} general tags > {budget['general_tags']}")
    if counts["total_tags"] > budget["general_tags"]:
        warnings.append(f"{shot_kind}: total tags incl. prefix {counts['total_tags']} > {budget['general_tags']} "
                        f"(audit design ceiling counts the prefix too)")
    if counts["prose_sentences"] > budget["prose_sentences"]:
        errors.append(f"{shot_kind}: {counts['prose_sentences']} prose sentences > {budget['prose_sentences']}")
    if counts["prose_words"] > budget["prose_words"]:
        errors.append(f"{shot_kind}: {counts['prose_words']} prose words > {budget['prose_words']}")
    tags_line = ", ".join(tags)
    return {"ok": not errors, "errors": errors, "warnings": warnings, "shot_kind": shot_kind,
            "profile_id": (profile or {}).get("profile_id"),
            "positive": tags_line + ("\n" + clean_prose if clean_prose else ""), "tags_line": tags_line,
            "prose": clean_prose, "groups": ordered, "counts": counts, "budget": dict(budget),
            "stripped_prose": stripped, "camera_rewrites": rewrites, "weights": weights}


def _items(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return split_top_level(value)
    return [str(v).strip() for v in value if str(v).strip()]


def _dedupe(items) -> list[str]:
    seen, out = set(), []
    for item in items:
        if item.casefold() not in seen:
            seen.add(item.casefold())
            out.append(item)
    return out


def build_family_negatives(template_profile, extra_scene_neg=None, *, template_id: str | None = None,
                           shot_kind: str | None = None) -> dict:
    """Split negatives into negative_scene (people/hands/text/family guards) and quality_neg (pure quality axis)."""
    profile = _resolve_optional(template_profile)
    removed: list[str] = []
    if profile:
        split = profile["negative_prompt_split"]
        scene = list(split["negative_scene"])
        short = template_in_profile(profile, template_id)
        if short:
            scene += split.get("per_template_negative_scene_extra", {}).get(short, [])
        quality = list(split["quality_neg"])
    else:
        scene, quality = list(BASE_SCENE_NEG), list(BASE_QUALITY_NEG)
    scene += list(SHOT_SCENE_NEG.get(shot_kind, ()))
    scene += _items(extra_scene_neg)
    if profile and profile.get("dark_clip_policy") == "chiaroscuro_exempt_relative_zscore":
        removed = [s for s in scene + quality if DARK_SUPPRESS_RE.search(s)]
        scene = [s for s in scene if not DARK_SUPPRESS_RE.search(s)]
        quality = [q for q in quality if not DARK_SUPPRESS_RE.search(q)]
    scene, quality = _dedupe(scene), _dedupe(quality)
    return {"profile_id": (profile or {}).get("profile_id"), "family": (profile or {}).get("family", "anima_base"),
            "negative_scene": ", ".join(scene), "quality_neg": ", ".join(quality),
            "combined_negative": ", ".join(_dedupe(scene + quality)), "removed_for_chiaroscuro": removed}


# Rights -----------------------------------------------------------------------------------------------------

def _normalize_text(value) -> str:
    import unicodedata

    return _DASHES_RE.sub("-", unicodedata.normalize("NFKC", str(value or "")))


def is_kr_excluded(*values) -> bool:
    return any(KR_EXCLUDED_RE.search(_normalize_text(v)) for v in values)


def assert_not_kr_excluded(*values) -> None:
    if is_kr_excluded(*values):
        raise PermissionError(KR_EXCLUSION_MESSAGE)


def classify_asset_license(entry: dict) -> tuple[str, str]:
    """Return (kind, reason); kind is 'commercial_ok', 'explicit_non_commercial' or 'unrecorded'.

    Only an explicit signal makes an asset non-commercial. The output axis (``output_commercial_allowed``) decides
    before any weights licence string, because a non-commercial weights licence may still permit selling outputs.
    """
    if entry.get("explicit_non_commercial") is True:
        return "explicit_non_commercial", "explicit_non_commercial flag"
    output_axis = entry.get("output_commercial_allowed")
    if output_axis is True:
        return "commercial_ok", "output_commercial_allowed flag"
    if output_axis is False:
        return "explicit_non_commercial", "output_commercial_allowed=false"
    if entry.get("commercial_ok") is True:
        return "commercial_ok", "commercial_ok flag"
    if entry.get("commercial_ok") is False:
        return "explicit_non_commercial", "commercial_ok=false"
    acu = entry.get("allowCommercialUse")
    if isinstance(acu, (list, tuple)):
        if "Image" in acu:
            return "commercial_ok", "civitai allowCommercialUse includes Image"
        return "explicit_non_commercial", "civitai allowCommercialUse lacks Image"
    license_id = str(entry.get("license") or entry.get("weights_license") or "").strip().lower()
    if license_id and NONCOMMERCIAL_RE.search(license_id):
        return "explicit_non_commercial", f"non-commercial license {license_id}"
    if license_id in COMMERCIAL_LICENSES:
        return "commercial_ok", f"license {license_id}"
    return "unrecorded", "license not recognized" if license_id else "license metadata missing"


def is_model_weight(entry: dict) -> bool:
    """LoRA, checkpoint, merge or adapter: judged by the explicit_nc_model_weights rule."""
    if str(entry.get("kind", "")).lower() in MODEL_WEIGHT_KINDS or "allowCommercialUse" in entry:
        return True
    name = str(entry.get("name") or entry.get("path") or entry.get("asset_id") or "").lower()
    return name.endswith(MODEL_WEIGHT_SUFFIXES)


def _nc_weights_message(label: str, release_track: str, names: list[str]) -> str:
    reason = ("the Crack local-weights exception does not extend to non-Crack works"
              if release_track == EXTERNAL_TRACK else f"explicit_nc_model_weights=block on {release_track}")
    return f"{label}: explicit non-commercial .civitai.info on {release_track} ({', '.join(names)}); {reason}"


def audit_release_track(release_track: str, *, profile: dict | None = None, template_id: str | None = None,
                        asset_manifest: dict | list | None = None, policy: dict | None = None) -> dict:
    """Release-track rights gate driven by the merged rights policy; Hunyuan3D is blocked on every track."""
    policy = policy if policy is not None else rig.rights_policy()
    errors: list[str] = []
    warnings: list[str] = []
    unrecorded: list[str] = []
    explicit_nc: list[str] = []
    if release_track not in RELEASE_TRACKS:
        return {"release_track": release_track, "unrecorded_license_policy": None, "ok": False,
                "errors": [f"unknown release_track {release_track!r}; allowed {RELEASE_TRACKS}"], "warnings": [],
                "unrecorded_allowed_assets": [], "explicit_non_commercial_assets": [],
                "policy_layers": policy.get("_layers", [])}
    rules = policy["track_policies"][release_track]
    report: dict[str, Any] = {"release_track": release_track,
                              "unrecorded_license_policy": rules["unrecorded_license_policy"]}

    def unrecorded_found(subject: str, names: list[str]) -> None:
        setting = rules["unrecorded_license_policy"]
        if not names:
            return
        if setting == "block":
            errors.append(f"{subject}: license unrecorded on {release_track} ({', '.join(names)}); "
                          "unrecorded_license_policy=block")
            return
        unrecorded.extend(names)
        if setting == "warn":
            warnings.append(f"{subject}: license unrecorded ({', '.join(names)})")

    if profile is not None:
        rights = profile["rights_audit"]
        short = template_in_profile(profile, template_id)
        verdict = rights["per_template"].get(short, rights) if short else rights
        label = f"{profile['profile_id']}{'/' + short if short else ''}"
        stack = [profile.get("base_checkpoint"), *(lora.get("name") for lora in profile.get("style_loras", []))]
        if is_kr_excluded(label, *stack):
            errors.append(f"{label}: {KR_EXCLUSION_MESSAGE}")
        names = [a["asset"] for a in verdict["explicit_non_commercial_assets"]]
        profile_unrecorded = [a["asset"] for a in verdict["unrecorded_allowed_assets"]]
        output_axis = rights.get("output_commercial_allowed")
        if output_axis is False:
            names = list(dict.fromkeys([profile["base_checkpoint"], *names]))
        elif output_axis is None:
            profile_unrecorded = list(dict.fromkeys([profile["base_checkpoint"], *profile_unrecorded]))
        setting = rules["explicit_nc_model_weights"]
        if names and setting == "block":
            errors.append(_nc_weights_message(label, release_track, names))
        elif names and setting == "warn":
            warnings.append(f"{label}: explicit non-commercial model weights ({', '.join(names)})")
        if release_track in TRACK_ALLOWED_KEY and not rights[TRACK_ALLOWED_KEY[release_track]]:
            errors.append(f"{label}: {release_track} not allowed")
        explicit_nc += names
        unrecorded_found(label, profile_unrecorded)
        report["license_axes"] = {"weights_license": rights.get("weights_license"),
                                  "output_commercial_allowed": output_axis,
                                  "redistribution_allowed": rights.get("redistribution_allowed")}
    entries = asset_manifest.get("assets", []) if isinstance(asset_manifest, dict) else (asset_manifest or [])
    for entry in entries:
        if not isinstance(entry, dict):
            errors.append("asset_manifest entries must be objects")
            continue
        name = entry.get("name") or entry.get("path") or entry.get("asset_id") or "?"
        if is_kr_excluded(name, entry.get("model"), entry.get("provenance"), entry.get("generator")):
            errors.append(f"{name}: {KR_EXCLUSION_MESSAGE}")
            continue
        kind, reason = classify_asset_license(entry)
        if kind == "unrecorded":
            unrecorded_found(name, [f"{name}: {reason}"])
        elif kind == "explicit_non_commercial":
            explicit_nc.append(f"{name}: {reason}")
            weight = is_model_weight(entry)
            setting = rules["explicit_nc_model_weights" if weight else "explicit_nc_other_assets"]
            if weight or release_track == EXTERNAL_TRACK:
                message = f"{name}: blocked on {release_track} ({reason})"
            else:
                message = f"{name}: {reason}; fonts/3D/textures/audio are outside the model-weights exception"
            if setting == "block":
                errors.append(message)
            elif setting == "warn":
                warnings.append(message)
    return {**report, "ok": not errors, "errors": errors, "warnings": warnings,
            "unrecorded_allowed_assets": list(dict.fromkeys(unrecorded)),
            "explicit_non_commercial_assets": list(dict.fromkeys(explicit_nc)),
            "policy_layers": policy.get("_layers", [])}


def rights_from_civitai_info(models_root: Path, names: list[str]) -> dict:
    """Read local ``*.civitai.info`` licence fields for audit evidence (no network)."""
    models_root = Path(models_root)
    out = {}
    for name in names:
        hits = [models_root / d / name for d in CIVITAI_DIRS if (models_root / d / name).is_file()]
        record: dict = {"present": bool(hits)}
        if hits:
            stem = Path(name).name.rsplit(".", 1)[0]
            candidates = [hits[0].with_name(stem + ".civitai.info")]
            candidates += [models_root / d / (stem + ".civitai.info") for d in CIVITAI_DIRS]
            info = next((c for c in candidates if c.is_file()), None)
            if info is None:
                record["license_metadata"] = "missing"
            else:
                data = json.loads(info.read_text(encoding="utf-8-sig"))
                model = data.get("model") or {}
                acu = data.get("allowCommercialUse", model.get("allowCommercialUse"))
                if isinstance(acu, str):
                    acu = [x for x in acu.strip("{}").split(",") if x]
                record.update({"civitai_model_id": data.get("modelId"), "allowCommercialUse": acu,
                               "allowDerivatives": data.get("allowDerivatives", model.get("allowDerivatives"))})
        kind, reason = classify_asset_license(record)
        record["license_class"] = kind
        record["image_commercial"] = {"commercial_ok": True, "explicit_non_commercial": False}.get(kind)
        record["reason"] = reason
        out[name] = record
    return out


# Prompt-slot lint -------------------------------------------------------------------------------------------

def _hits(patterns, text: str) -> list[str]:
    return sorted({m.group(0) for p in patterns for m in re.finditer(rf"(?<![\w-]){p}", text, re.I)})


WEIGHT_HIGH_STACK_THRESHOLD = 1.20
WEIGHT_HIGH_STACK_LIMIT = 4
_INLINE_WEIGHT_RE = re.compile(r":\s*([+-]?\d+(?:\.\d+)?)\s*\)")


def _check_weight_saturation(joined: str, errors: list[str], warnings: list[str]) -> None:
    weights: list[float] = []
    for raw in _INLINE_WEIGHT_RE.findall(joined):
        try:
            w = float(raw)
        except ValueError:
            continue
        if not math.isfinite(w):
            errors.append(f"프롬프트 가중치 허용 범위(0 < w <= {WEIGHT_HARD_MAX}) 이탈: [{raw}]")
            continue
        weights.append(w)
    bad = [w for w in weights if w <= 0.0 or w > WEIGHT_HARD_MAX]
    if bad:
        errors.append(f"프롬프트 가중치 허용 범위(0 < w <= {WEIGHT_HARD_MAX}) 이탈: {bad}")
    high = [w for w in weights if WEIGHT_MAX_WARN < w <= WEIGHT_HARD_MAX]
    if high:
        warnings.append(
            f"Anima T5 권장 가중치 상한({WEIGHT_MAX_WARN}) 초과: {high} — "
            "화풍 트리거(@artist) 비중이 밀려 화풍이 흔들릴 수 있습니다."
        )
    stacked = [w for w in weights if w > WEIGHT_HIGH_STACK_THRESHOLD]
    if len(stacked) >= WEIGHT_HIGH_STACK_LIMIT:
        warnings.append(
            f"고강도 가중치(>{WEIGHT_HIGH_STACK_THRESHOLD})가 {len(stacked)}개 중첩되었습니다"
            f"(권장 {WEIGHT_HIGH_STACK_LIMIT - 1}개 이하): T5 포화로 화풍 일관성이 저하될 수 있습니다."
        )


def _check_identity_contract(joined_lower: str, identity_lock: dict | None, char_id: str,
                             errors: list[str], outfit: str = "") -> list[str]:
    if not identity_lock or not char_id:
        return []
    profile = identity_lock.get(char_id)
    if not isinstance(profile, dict):
        errors.append(f"identity-lock에 캐릭터 ID 없음: {char_id!r}")
        return []
    missing: list[str] = []
    outfits_map = profile.get("outfits")
    selected_costume_tokens = profile.get("costume_tokens", [])
    if outfit:
        if not isinstance(outfits_map, dict) or outfit not in outfits_map:
            errors.append(f"identity-lock({char_id})에 의상 키 없음: {outfit!r}")
            return []
        selected_costume_tokens = outfits_map[outfit]
    for bucket, tokens in (
        ("hair_tokens", profile.get("hair_tokens", [])),
        ("eye_tokens", profile.get("eye_tokens", [])),
        (f"costume_tokens({outfit})" if outfit else "costume_tokens", selected_costume_tokens),
        ("adult_proportion_tokens", profile.get("adult_proportion_tokens", [])),
    ):
        if isinstance(tokens, list):
            for tok in tokens:
                if isinstance(tok, str) and tok.strip() and tok.lower() not in joined_lower:
                    missing.append(f"{bucket}:{tok}")
    if missing:
        errors.append(f"캐릭터 DNA 필수 앵커 누락({char_id}): {', '.join(missing)}")
    forbidden = [tok for tok in profile.get("forbidden_drift_tokens", [])
                 if isinstance(tok, str) and tok.strip()
                 and re.search(rf"(?<![\w-]){re.escape(tok.lower())}(?![\w-])", joined_lower)]
    if forbidden:
        errors.append(f"캐릭터 DNA 이탈 금칙어({char_id}): {', '.join(forbidden)}")
    return missing


def finger_salience_error(text: str) -> str:
    """The canonicalizer's positive finger-count trap, applied to slots and prose under ``--spec``."""
    hit = FINGER_BAIT_RE.search(text or "")
    if not hit:
        return ""
    return (f"긍정 손가락 개수 미끼 금지(--spec): {hit.group(0)!r}는 손을 더 불러낸다. "
            "한 손의 한 동작만 쓰고 개수 방어는 네거티브로.")


def lint_prompt(*, safety: str, character: str, costume: str, bg: str, pose: str = "", extra: str = "",
                kind: str = "cut", state: str = "", strict_adult_gate: bool = False,
                identity_lock: dict | None = None, char_id: str = "", outfit: str = "",
                check_expression_anatomy: bool = False) -> dict:
    """Scan every prompt slot for minor/uniform traps, explicit leaks, Anima artifact tags and hand traps."""
    errors: list[str] = []
    warnings: list[str] = []
    key = (safety or "").split(" (")[0].strip().lower()
    if key not in SAFETY_KEYS:
        return {"ok": False, "safety_mode": key, "errors": [f"알 수 없는 --safety {safety!r}. 허용: {SAFETY_KEYS}"],
                "warnings": []}

    state_prompt = SAFE_STATE_PROMPT_MAP.get(state.strip(), "")
    slots = {"character": character, "costume": costume, "pose": pose, "bg": bg, "extra": extra,
             "state": state_prompt}
    joined = " , ".join(slots.values())

    if not character.strip():
        errors.append("character가 비어 있습니다.")
    elif not ADULT_HINT.search(character):
        warnings.append("character에 성인 단서(adult woman / 24 years old)를 직접 적는 것을 권장합니다(조립기가 기본값을 붙이긴 함).")

    minor = _hits(UNDERAGE, joined)
    if minor:
        errors.append(f"미성년·교복 오인 단어: {', '.join(minor)}")

    traps = [t for t in ANIMA_TRAPS if t in joined.lower()]
    if traps:
        errors.append(f"Anima 화풍 깨짐 태그: {', '.join(traps)}")

    if not bg.strip():
        errors.append("bg(배경·조명)가 비어 있습니다 — 흰 공백 배경이 나옵니다.")
    elif any(t in bg.lower() for t in BLANK_BG):
        errors.append("단색·흰 배경 태그 금지 — 장소·광원·보케를 구체적으로 쓰세요.")

    wear = (costume + " " + pose).lower()
    if not any(t in wear for t in LOWER_WEAR) and not any(t in wear for t in UPPER_FRAMING):
        warnings.append("하의 또는 상반신 프레이밍(upper body / waist-up)을 적으세요.")
    if re.search(r"\b(bare\s*legs|open\s*coat\s*only|no\s*(?:pants|skirt))\b", wear):
        warnings.append("하의 없이 맨다리·열린 코트만 있는 묘사는 노출로 읽힐 수 있습니다.")

    if "glowing" not in joined.lower() and "catchlight" not in joined.lower():
        warnings.append("눈 시선 포인트(glowing <색> eyes, sharp white catchlights) 추가 권장.")

    if key != "adult_private":
        leaked = _hits(EXPLICIT, joined)
        if leaked:
            errors.append(f"{key}: 노골·비침·유혈 단어: {', '.join(leaked)}")
    if kind == "cover" and key != "adult_private" and re.search(
        r"\b(?:cleavage|deep[ -]+v[ -]*neck|plung(?:e|ing)[ -]+neckline|push[ -]+up)\b", joined, re.I
    ):
        errors.append("공개 표지: 깊은 넥라인·가슴골·강조 윤곽 금지.")
    gated = key in {"safe_alluring", "adult_private"} and (strict_adult_gate or kind in {"cover", "ending"})
    if gated:
        if not ADULT_GATE.search(character):
            errors.append("성인 나이 또는 성인 체형 태그를 character에 명시하세요.")
        if re.search(r"\b(?:cute|petite|childlike)\b", joined, re.I):
            (errors if strict_adult_gate else warnings).append("동안·어린 체형으로 인식될 수 있는 태그가 있습니다.")
    lower_joined = joined.lower()
    if AIR_LEDGE_CONFLICT_RE.search(lower_joined):
        errors.append("모순 손 접촉 프롬프트: hip 포즈와 glass ledge 지지 지시가 충돌합니다(허공 짚기 환각 유발).")
    if RAIL_FLAT_BAN_RE.search(lower_joined) and RAIL_WRAP_BAN_RE.search(lower_joined):
        errors.append("모순 손 접촉 프롬프트: 둥근 난간 위 flat palm 지시와 손가락 감쌈 금지가 충돌합니다.")
    if FINGER_ORDER_LIST_RE.search(lower_joined):
        errors.append("손가락별 공간 배치 텍스트 나열 금지: 0.6B/2B 모델 구조 붕괴 유발 — 자연스러운 단일 파지/동작으로 적으세요.")
    if HAND_SHRINK_TRAP_RE.search(lower_joined):
        errors.append("손 크기 축소 유발 태그 금지(compact/small hands, eyebrow-to-chin): 비율 방어는 네거티브 프롬프트로만 처리하세요.")
    finger_bait = strict_adult_gate and finger_salience_error(lower_joined)
    if finger_bait:
        errors.append(finger_bait)
    elif POSITIVE_DIGIT_BAIT_RE.search(lower_joined):
        warnings.append("긍정 프롬프트 내 손가락/발가락 개수·등신비 나열(five fingers/five toes/7.5 head-tall) 지양: "
                        "행동 손의 방향·단순 소품 접촉만 짧게 적고 오류 방어는 네거티브 프롬프트로 보조하세요.")
    if DUAL_HAND_MULTI_ACTION_RE.search(lower_joined):
        warnings.append("양손 동시 복합 행동 감지(1손 1동작 원칙): 한 장면에서는 한 손에 주 행동 1개만 맡기고 반대 손은 "
                        "휴식/화면 밖으로 두어야 손목 역꺾임과 소품 융합을 막습니다.")
    if NO_HANDS_STUMP_TRAP_RE.search(lower_joined):
        warnings.append("긍정 프롬프트 내 'no hands/without hands' 지양: 팔 절단(stump)을 유발하므로 상반신 화각이나 "
                        "테이블/등 뒤 자연 배치로 유도하세요.")
    if re.search(r"\b(?:pool|poolside|swimming\s+pool)\b", lower_joined) and OPEN_OCEAN_POOL_RE.search(lower_joined):
        errors.append("배경 장소 모순: 수영장(pool) 컷에 open ocean/sea 태그가 섞였습니다(테라스·수영장 데크로 고정).")
    _check_identity_contract(lower_joined, identity_lock, char_id, errors, outfit=outfit)
    _check_weight_saturation(joined, errors, warnings)
    if check_expression_anatomy:
        tokens = [t.strip().lower() for t in re.split(r"[,;\n]+", joined) if t.strip()]
        bare = [t for t in tokens if t in BARE_EXPRESSIONS]
        if bare:
            warnings.append(f"단순 1단어 표정({', '.join(bare)}): 눈꺼풀·시선·입술 미세 묘사로 바꾸세요.")
        if any(t in lower_joined for t in JOINT_CROP_TRAPS):
            warnings.append("관절 정중앙 절단 표현 감지: 허벅지 중간·풀바디 프레이밍으로 조정하세요.")
    result: dict[str, Any] = {"ok": not errors, "safety_mode": key, "errors": errors, "warnings": warnings}
    if state:
        result["state_prompt"] = state_prompt
    if gated:
        result["required_negatives"] = REQUIRED_NEGATIVES
    return result


DEFAULT_VISUAL_POLICY: dict[str, Any] = {
    "zero_expression_clones": True,
    "block_ratios": {"A_state_change_dense": 0.65, "B_narrative_turns_2p": 0.20, "C_stage_prop_inserts": 0.15},
    "block_ratio_tolerance": 0.10,
    "first_batch_canary_cap": 25,
    "first_batch_min_cuts": 20,
    "first_batch_min_yield": 0.5,
}
BLOCK_KEYS = {"A": "A_state_change_dense", "B": "B_narrative_turns_2p", "C": "C_stage_prop_inserts"}
BLOCK_A_AXES = ("character", "outfit", "action", "camera", "emotion_archetype")
BLOCK_C_KINDS = {"stage_banner", "prop_insert", "impact_insert"}
EXPRESSION_FIELDS = ("emotion", "emotion_archetype", "expression", "face", "mood")
IDENTITY_FIELDS = ("character", "category", "outfit", "action", "pose", "camera", "composition", "location_id",
                   "location", "prop", "cast", "cast_count", "kind", "block")
_EMPTY_COMPOSITIONS = frozenset({"empty_location", "location", "prop", "empty"})


def block_policy(policy: dict | None) -> tuple[dict, float]:
    policy = policy if isinstance(policy, dict) else {}
    targets = dict(BLOCK_TARGETS)
    ratios = policy.get("block_ratios") if isinstance(policy.get("block_ratios"), dict) else {}
    for key, value in ratios.items():
        short = BLOCK_POLICY_KEYS.get(key, key)
        if short in targets:
            targets[short] = float(value)
    return targets, float(policy.get("block_ratio_tolerance", BLOCK_TOLERANCE))


def _slot_block(slot: dict) -> str | None:
    value = str(slot.get("block", "")).strip()
    if value in BLOCK_KEYS:
        return value
    upper = value.upper()
    if upper in BLOCK_KEYS:
        return upper
    return next((short for short, full in BLOCK_KEYS.items() if value == full), None)


def _norm_field(asset: dict, *keys: str) -> str:
    for key in keys:
        value = asset.get(key)
        if isinstance(value, str) and value.strip():
            return re.sub(r"\s+", " ", value.strip().lower())
    return ""


def _norm_slot_value(value: Any) -> str:
    if isinstance(value, str):
        return re.sub(r"\s+", " ", value.strip().lower())
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _identity_signature(slot: dict) -> tuple[str, ...]:
    char_key = _norm_field(slot, "char_id", "character", "base_prompt")
    outfit_key = _norm_field(slot, "outfit", "costume")
    action_key = _norm_field(slot, "action", "pose")
    camera_key = _norm_field(slot, "camera", "composition", "shot")
    location_key = _norm_field(slot, "location_id", "background", "bg")
    extra = tuple(
        _norm_slot_value(slot.get(field))
        for field in ("category", "location", "prop", "cast", "cast_count", "kind", "block")
    )
    return (char_key, outfit_key, action_key, camera_key, location_key, *extra)


def _detect_clones(slots: list[dict] | None, *, require_character: bool = False) -> list[dict]:
    groups: dict[tuple, list[dict]] = {}
    for slot in slots or []:
        if not isinstance(slot, dict):
            continue
        if slot.get("composition") in _EMPTY_COMPOSITIONS:
            continue
        char_key = _norm_field(slot, "char_id", "character", "base_prompt")
        if require_character and not char_key:
            continue
        if all(slot.get(field) in (None, "", [], 0) for field in IDENTITY_FIELDS if field != "block") and not char_key:
            continue
        groups.setdefault(_identity_signature(slot), []).append(slot)
    clones = []
    for members in groups.values():
        if len(members) > 1:
            first = members[0]
            clones.append({
                "identity": {f: first.get(f) for f in IDENTITY_FIELDS if first.get(f) not in (None, "", [])},
                "asset_ids": [str(m.get("asset_id", f"#{i}")) for i, m in enumerate(members)],
                "expressions": [next((m.get(f) for f in EXPRESSION_FIELDS if m.get(f)), None) for m in members],
            })
    return clones


def detect_expression_clones(slots: list[dict]) -> list[dict]:
    """Groups of slots that differ only by emotion or expression; every such clone is forbidden."""
    return _detect_clones(slots, require_character=False)


def lint_expression_clones(assets: list[dict]) -> dict:
    """A clone is two character cuts that share character, outfit, action, camera and location.

    Changing only the expression (or nothing) does not make a new cut; every cut must change state.
    """
    clones = [group["asset_ids"] for group in _detect_clones(assets, require_character=True)]
    count = sum(len(ids) - 1 for ids in clones)
    return {"ok": count == 0, "expression_clone_count": count, "clone_groups": clones}


def _block_share_drift(blocks: list[str | None], targets: dict[str, float], tolerance: float,
                       *, denominator: int | None = None) -> tuple[Counter, dict, dict, dict]:
    counts: Counter = Counter(b for b in blocks if b in targets)
    total = denominator if denominator is not None else sum(counts.values())
    share = {b: round(counts[b] / total, 4) if total else 0.0 for b in targets}
    drift = {b: round(share[b] - float(targets[b]), 4) for b in targets}
    off = {b: v for b, v in drift.items() if abs(v) > tolerance + 1e-9}
    return counts, share, drift, off


def audit_three_block_matrix(assets: list[dict], policy: dict | None = None) -> dict:
    """Three-block mix: A ~65% state-change dense, B ~20% narrative turns, C ~15% stage/prop inserts."""
    targets, tolerance = block_policy(policy)
    raw = [a for a in assets if isinstance(a, dict)]
    blocks = [_slot_block(a) for a in raw]
    warnings = []
    unknown = [b for b in blocks if b is None]
    if unknown:
        warnings.append(f"{len(unknown)} assets lack block A/B/C")
    _, share, _, off = _block_share_drift(blocks, targets, tolerance, denominator=len(raw) or 1)
    for block in off:
        warnings.append(f"block {block} share {share[block]:.0%} is outside {targets[block]:.0%}±{tolerance:.0%}")
    return {"share": share, "tolerance": tolerance, "warnings": warnings}


def audit_visual_matrix_3block(slots: list[dict], policy: dict | None = None,
                               first_batch_report: dict | None = None) -> dict:
    """Zero expression clones, the A/B/C state-change mix (within the policy tolerance) and the first-batch canary gate."""
    pol = rig.deep_merge(DEFAULT_VISUAL_POLICY, policy or {})
    errors: list[str] = []
    warnings: list[str] = []
    slots = [s for s in slots or [] if isinstance(s, dict)]
    blocks: list[str | None] = []
    for index, slot in enumerate(slots, 1):
        label = slot.get("asset_id", f"#{index}")
        block = _slot_block(slot)
        if block is None:
            errors.append(f"{label}: block은 A/B/C 중 하나여야 합니다.")
            continue
        blocks.append(block)
        if block == "A":
            missing = [axis for axis in BLOCK_A_AXES if not str(slot.get(axis, "")).strip()]
            if missing:
                errors.append(f"{label}: Block A 상태변화 밀집 축 누락 {missing}.")
        elif block == "B":
            if not (slot.get("narrative_turn") is True or int(slot.get("cast_count") or 0) >= 2 or slot.get("prop_handoff")):
                errors.append(f"{label}: Block B는 서사 전환·2P·소품 인계 중 하나가 필요합니다.")
        else:
            slot_kind = slot.get("slot_kind") or slot.get("kind")
            if slot_kind not in (BLOCK_C_KINDS | {"banner"}) or (int(slot.get("cast_count") or 0) > 0
                                                                 and slot.get("anatomy_risk") != "none"):
                errors.append(f"{label}: Block C는 무대 배너·소품/충격 인서트(해부 위험 0)만 허용합니다.")
    targets, tolerance = block_policy(pol)
    counts, share, _, _ = _block_share_drift(blocks, targets, tolerance)
    total = sum(counts.values())
    ratios = {BLOCK_KEYS[b]: share[b] for b in BLOCK_KEYS}
    drift = {BLOCK_KEYS[b]: round(share[b] - float(pol["block_ratios"][BLOCK_KEYS[b]]), 4) for b in BLOCK_KEYS}
    off = {key: value for key, value in drift.items() if abs(value) > tolerance + 1e-9}
    if off:
        (errors if total >= int(pol["first_batch_min_cuts"]) else warnings).append(f"3블록 비율 이탈 (허용 ±{tolerance}): {off}.")
    clones = detect_expression_clones(slots)
    clone_count = sum(len(group["asset_ids"]) - 1 for group in clones)
    if pol["zero_expression_clones"] and clone_count:
        errors.append(f"표정 클론 {clone_count}장: " + "; ".join(", ".join(g["asset_ids"]) for g in clones[:3]) + ".")
    first = [s for s in slots if s.get("batch") == 1 or s.get("first_batch") is True]
    later = [s for s in slots if isinstance(s.get("batch"), int) and s["batch"] >= 2]
    cap = int(pol["first_batch_canary_cap"])
    if len(first) > cap:
        errors.append(f"첫 배치 {len(first)}컷: 카나리 상한 {cap} 초과.")
    elif first and len(first) < int(pol["first_batch_min_cuts"]):
        warnings.append(f"첫 배치 {len(first)}컷: 수율 판정 하한 {pol['first_batch_min_cuts']}컷 미만.")
    report = first_batch_report or {}
    batch_yield = report.get("yield")
    if batch_yield is None and report.get("cuts"):
        batch_yield = report.get("passed", 0) / report["cuts"]
    gate_open = report.get("approved") is True and batch_yield is not None and batch_yield >= float(pol["first_batch_min_yield"])
    if later and not gate_open:
        errors.append("첫 배치 수율·GPU-sec 게이트 승인 전 확장 배치 금지.")
    return {
        "ok": not errors, "errors": errors, "warnings": warnings,
        "metrics": {"total": total, "blocks": {BLOCK_KEYS[b]: counts[b] for b in BLOCK_KEYS}, "ratios": ratios,
                    "ratio_drift": drift, "expression_clone_count": clone_count, "expression_clones": clones,
                    "first_batch_cuts": len(first), "expansion_cuts": len(later), "first_batch_yield": batch_yield,
                    "first_batch_gpu_sec_per_passed_cut": report.get("gpu_sec_per_passed_cut"),
                    "first_batch_gate_open": gate_open},
    }


def lint_scene(*, tags: str = "", prose: str = "", canonicalize: bool = False, shot_kind: str = "1p",
               template_profile=None, template_id: str | None = None, character_locked: bool = True,
               release_track: str | None = None, asset_manifest=None, plan_assets: list[dict] | None = None,
               forbid_expression_clones: bool = False, visual_policy: dict | None = None,
               rights_policy: dict | None = None) -> dict:
    """Checks layered on top of lint_prompt: Anima canonicalizer, expression-clone ban, release-track rights."""
    out: dict[str, Any] = {"ok": True, "errors": [], "warnings": []}
    profile = resolve_profile(template_profile) if template_profile else None
    if canonicalize:
        canon = canonicalize_anima_prompt(tags, prose, shot_kind=shot_kind, template_profile=profile,
                                          template_id=template_id or template_profile,
                                          character_locked=character_locked)
        out["canonical"] = canon
        out["errors"] += [f"canonicalize: {e}" for e in canon["errors"]]
        out["warnings"] += [f"canonicalize: {w}" for w in canon["warnings"]]
        if profile:
            out["negatives"] = build_family_negatives(profile, template_id=template_id or template_profile,
                                                      shot_kind=shot_kind)
    if release_track:
        policy = rights_policy if rights_policy is not None else rig.rights_policy()
        rules = policy["track_policies"].get(release_track, {})
        if profile is None and rules.get("explicit_nc_model_weights") == "block":
            out["errors"].append(f"rights: {release_track} needs --template-profile (explicit non-commercial "
                                 "LoRAs block this track, so the style stack must be audited)")
        rights = audit_release_track(release_track, profile=profile, template_id=template_id or template_profile,
                                     asset_manifest=asset_manifest, policy=policy)
        out["rights"] = rights
        out["errors"] += [f"rights: {e}" for e in rights["errors"]]
        out["warnings"] += [f"rights: {w}" for w in rights["warnings"]]
    if forbid_expression_clones:
        clones = lint_expression_clones(plan_assets or [])
        blocks = audit_three_block_matrix(plan_assets or [], visual_policy)
        out["expression_clones"] = clones
        out["three_block_matrix"] = blocks
        if not clones["ok"]:
            out["errors"].append(f"expression clones: {clones['expression_clone_count']} cuts {clones['clone_groups']}")
        out["warnings"] += [f"block mix: {w}" for w in blocks["warnings"]]
    out["ok"] = not out["errors"]
    return out


# Command line -----------------------------------------------------------------------------------------------

def _read_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _emit(result: Any, out: str | None) -> None:
    text = json.dumps(result, ensure_ascii=False, indent=2)
    print(text)
    if out:
        core_io.atomic_write_text(out, text + "\n")


def _input_error(message: str, out: str | None = None) -> int:
    _emit({"ok": False, "errors": [message]}, out)
    return 2


def _cmd_canon(args) -> int:
    try:
        result = canonicalize_anima_prompt(args.tags, args.prose, shot_kind=args.shot_kind,
                                           template_profile=args.template_profile, template_id=args.template_id,
                                           character_locked=not args.character_unlocked,
                                           allow_physical_camera_prop=args.allow_physical_camera_prop,
                                           weight_policy=args.weight_policy, character_tags=args.character_tag,
                                           copyright_tags=args.copyright_tag)
        if args.negatives:
            result["negatives"] = build_family_negatives(args.template_profile, template_id=args.template_id,
                                                         shot_kind=args.shot_kind)
    except (ProfileError, rig.RigError) as exc:
        return _input_error(str(exc), args.out)
    _emit(result, args.out)
    return 0 if result["ok"] else 1


def _cmd_prompt_lint(args) -> int:
    if args.forbid_expression_clones and not args.plan:
        print("misen scene prompt-lint: --forbid-expression-clones needs --plan (matrix_plan.json)", file=sys.stderr)
        return 2
    plan_only = bool(args.forbid_expression_clones and args.plan and not any((args.character, args.costume, args.bg)))
    missing = [flag for flag, value in (("--character", args.character), ("--costume", args.costume),
                                        ("--background", args.bg)) if value is None]
    if missing and not plan_only:
        print("misen scene prompt-lint: the following arguments are required: " + ", ".join(missing), file=sys.stderr)
        return 2
    try:
        identity_data = _read_json(args.identity_lock) if args.identity_lock else None
        res: dict[str, Any] = {"ok": True, "errors": [], "warnings": []}
        if not plan_only:
            res = lint_prompt(safety=args.safety, character=args.character, costume=args.costume, bg=args.bg,
                              pose=args.pose, extra=args.extra, kind=args.kind, state=args.state,
                              strict_adult_gate=args.spec, identity_lock=identity_data, char_id=args.char_id,
                              outfit=args.outfit, check_expression_anatomy=args.check_expression_anatomy)
        prose_bait = args.spec and not args.canonicalize and finger_salience_error(args.prose)
        if prose_bait:
            res["errors"].append("prose: " + prose_bait)
            res["ok"] = False
        if args.canonicalize or args.release_track or args.forbid_expression_clones:
            plan = _read_json(args.plan) if args.plan else {}
            manifest = _read_json(args.asset_manifest) if args.asset_manifest else None
            tags = ", ".join(s for s in (args.character, args.costume, args.pose, args.bg, args.extra) if s)
            extra = lint_scene(tags=tags, prose=args.prose, canonicalize=args.canonicalize, shot_kind=args.shot_kind,
                               template_profile=args.template_profile or None,
                               character_locked=not args.character_unlocked, release_track=args.release_track,
                               asset_manifest=manifest,
                               plan_assets=plan.get("assets", []) if isinstance(plan, dict) else plan,
                               forbid_expression_clones=args.forbid_expression_clones,
                               visual_policy=(plan.get("policy") or plan.get("visual_matrix_policy"))
                               if isinstance(plan, dict) else None)
            res["scene_checks"] = extra
            res["ok"] = res["ok"] and extra["ok"]
    except (ProfileError, rig.RigError, OSError, ValueError) as exc:
        return _input_error(str(exc), args.out)
    _emit(res, args.out)
    return 0 if res["ok"] else 1


def _cmd_template_show(args) -> int:
    try:
        registry = rig.load_templates()
        result: dict[str, Any] = {"ok": True, "summary": profile_summary(args.template, registry)}
        if args.full:
            result["profile"] = resolve_profile(args.template, registry)
    except (ProfileError, rig.RigError) as exc:
        return _input_error(str(exc), args.out)
    _emit(result, args.out)
    return 0


def template_validate(rig_obj: rig.Rig | None = None) -> dict:
    """Validate every Ring 0 and Ring 1 profile and the rig's required template ids."""
    rig_obj = rig_obj or rig.load_rig()
    try:
        registry = rig.load_templates(rig_obj)
    except rig.RigError as exc:
        return {"ok": False, "errors": {"registry": [str(exc)]}, "covered": [], "missing_local_template_ids": []}
    schema = rig.load_schema("template_profile")
    report = {pid: validate_profile(p, schema) for pid, p in registry.profiles.items()}
    covered = sorted({t for p in registry.profiles.values() for t in p.get("template_ids", [])})
    missing = sorted(set(rig_obj.get("required_template_ids") or []) - set(covered))
    return {"ok": not any(report.values()) and not missing, "errors": report, "covered": covered,
            "missing_local_template_ids": missing}


def _cmd_template_validate(args) -> int:
    result = template_validate()
    _emit(result, args.out)
    return 0 if result["ok"] else 1


def _cmd_template_rights(args) -> int:
    try:
        manifest = _read_json(args.asset_manifest) if args.asset_manifest else None
        result = audit_release_track(args.release_track, profile=resolve_profile(args.template),
                                     template_id=args.template, asset_manifest=manifest)
    except (ProfileError, rig.RigError, OSError, ValueError) as exc:
        return _input_error(str(exc), args.out)
    _emit(result, args.out)
    return 0 if result["ok"] else 1


def _cmd_template_audit_licenses(args) -> int:
    root = args.models_root or rig.load_rig().get("comfy.models_root")
    if not root:
        return _input_error("--models-root is required when the rig has no comfy.models_root", args.out)
    names = args.names or sorted({entry["name"] for p in load_profiles().values()
                                  for entry in p.get("style_loras", []) if entry.get("status") == "installed_registry"})
    _emit({"ok": True, "assets": rights_from_civitai_info(Path(root), names)}, args.out)
    return 0


def register(cli) -> None:
    group = cli.group("scene", "Scene art: prompts, template profiles, rights, compositing and visual QA")

    def command(name: str, handler, help_text: str) -> argparse.ArgumentParser:
        parser = group.add_parser(name, help=help_text, description=help_text)
        parser.add_argument("--out", help="also write the JSON report to this file")
        parser.set_defaults(func=handler)
        return parser

    canon = command("canon", _cmd_canon, "Anima dual-tokenizer prompt canonicalizer")
    canon.add_argument("--tags", required=True, help="comma-separated tags (a newline starts the prose block)")
    canon.add_argument("--prose", default="")
    canon.add_argument("--shot-kind", choices=tuple(SHOT_BUDGETS), default="1p")
    canon.add_argument("--template-profile", default=None, help="profile id, profile JSON path or template id")
    canon.add_argument("--template-id", default=None)
    canon.add_argument("--character-unlocked", action="store_true", help="reference adapter off: keep appearance prose")
    canon.add_argument("--allow-physical-camera-prop", action="store_true")
    canon.add_argument("--weight-policy", choices=("clamp", "error"), default="clamp")
    canon.add_argument("--character-tag", action="append", default=[])
    canon.add_argument("--copyright-tag", action="append", default=[])
    canon.add_argument("--negatives", action="store_true", help="also print the family negative split")

    lint = command("prompt-lint", _cmd_prompt_lint, "prompt-slot linter with optional canonicalizer and rights layer")
    lint.add_argument("--safety", default="safe_alluring", help=" | ".join(SAFETY_KEYS))
    lint.add_argument("--character")
    lint.add_argument("--costume")
    lint.add_argument("--background", "--bg", dest="bg")
    lint.add_argument("--pose-custom", "--pose", dest="pose", default="")
    lint.add_argument("--extra-pos", dest="extra", default="")
    lint.add_argument("--kind", choices=("cover", "card", "ending", "cut"), default="cut")
    lint.add_argument("--state", default="")
    lint.add_argument("--spec", dest="spec", action="store_true",
                      help="adult appearance gate on every cut and positive finger-count bait as an error")
    lint.add_argument("--identity-lock", default="", help="character identity lock JSON")
    lint.add_argument("--char-id", default="", help="character key inside --identity-lock")
    lint.add_argument("--outfit", default="", help="outfit key inside the character's outfits (dual-outfit check)")
    lint.add_argument("--check-expression-anatomy", action="store_true", help="micro-expression and joint-crop warnings")
    lint.add_argument("--canonicalize", action="store_true", help="run the Anima canonicalizer on slot tags and prose")
    lint.add_argument("--prose", default="", help="English spatial / hand-object / occlusion / light-position prose")
    lint.add_argument("--shot-kind", choices=tuple(SHOT_BUDGETS), default="1p")
    lint.add_argument("--template-profile", default="", help="profile id, profile JSON path or template id")
    lint.add_argument("--character-unlocked", action="store_true", help="reference adapter off: keep appearance prose")
    lint.add_argument("--forbid-expression-clones", action="store_true", help="zero expression-clone cuts in --plan")
    lint.add_argument("--plan", default="", help="matrix plan JSON (assets array)")
    lint.add_argument("--release-track", choices=RELEASE_TRACKS)
    lint.add_argument("--asset-manifest", default="", help="LoRA, font and 3D asset rights manifest JSON")

    show = command("template-show", _cmd_template_show, "one template's sampler, guards, QA and rights summary")
    show.add_argument("template")
    show.add_argument("--full", action="store_true", help="also print the whole profile JSON")

    command("template-validate", _cmd_template_validate, "validate every template profile and required template ids")

    rights = command("template-rights", _cmd_template_rights, "release-track rights audit for one template")
    rights.add_argument("--template", required=True)
    rights.add_argument("--release-track", required=True, choices=RELEASE_TRACKS)
    rights.add_argument("--asset-manifest", help="LoRA, font and 3D asset rights manifest JSON")

    licenses = command("template-audit-licenses", _cmd_template_audit_licenses,
                       "read local .civitai.info licence records for profile LoRAs")
    licenses.add_argument("--models-root", help="models folder; defaults to the rig's comfy.models_root")
    licenses.add_argument("names", nargs="*")
