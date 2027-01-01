"""Platform-neutral Korean prose craft gates: scene cards, prose, dialogue, revision passes and calibration.

Three creative-freedom tiers (``THRESHOLD_TAGS``):
  Tier 1 HARD   engineering and stage invariants; always exit 1.
  Tier 2 GENRE  dramaturgy floors from ``profiles/genres.json`` (--genre-profile > scene_cards.genre_profile > default).
  Tier 3 STYLE  sentence signals; WARN with line spans for the 4-pass revision, HARD under --strict-style.

Input markers in prose files:
  <!-- scene: S03 -->                        scene boundary (applies that scene's cards)
  <!-- sequel -->...<!-- /sequel -->          protagonist Sequel block (novel only)
  <!-- novel_only -->...<!-- /novel_only -->  novel-only span
  <!-- craft-mode: subtractive -->            per-file mode for calibrate
  <!-- craft-allow: <gate_id> reason="..." --> demote one HARD gate to WARN (budget-limited)
"""
from __future__ import annotations

from collections import Counter
import json
import math
from pathlib import Path
import re
import statistics
from typing import Any

from misen import core_io, project_state
from misen.core_io import HTML_COMMENT_RE, QUOTE_RE, SCRIPT_LINE_RE, SPEAKER_LINE_RE, nfc, squash
from misen.prose_discourse import focal_subject_dispersion, paragraph_cadence_uniformity, present_cast_dialogue_leak
from misen.rig import read_resource_json

DEFAULT_THRESHOLDS: dict = {
    "filter_verbs_per_1k_max": 2.0, "unanchored_emotion_max": 0, "emotion_anchor_window_sentences": 1,
    "cliche_per_3k_max": 1, "ending_3streak_max": 0, "sentence_char_cv_min": 0.35, "cv_min_sentences": 6,
    "cv_dialogue_led_narration_share_max": 0.7, "submerged_fact_leaks_max": 0, "taboo_term_hits_max": 0,
    "adverbial_speech_tags_per_1k_max": 1.0, "subtractive_modifier_per_1k_max": 4.0, "subtractive_emotion_labels_max": 0,
    "false_parataxis_max_sentence_chars": 25, "false_parataxis_pairs_max": 0, "craft_allow_per_10k_max": 3,
    "humanize_f1_degree_adverbs_per_1k_max": 6.0, "humanize_f4_nominalization_per_1k_max": 4.0,
    "humanize_j3_dash_per_1k_max": 3.0, "humanize_c12_comma_per_1k_max": 25.0,
    "humanize_e4_short_sentence_ratio_max": 0.8, "humanize_translationese_per_2k_max": 1.0,
    "focal_subject_min_distinct": 4, "focal_subject_max_share_min": 0.34, "focal_subject_min_sentences": 6,
    "paragraph_cadence_min_run": 5, "paragraph_cadence_cv_min": 0.14, "voice_attribution_min": 0.80,
    "voice_min_lines_per_speaker": 4, "ending_js_distance_min": 0.25, "costless_qa_run_max": 2,
    "submerged_facts_min": 2, "conflicts_min": 3, "conflicts_warn_min": 3, "four_corner_min_vectors": 4,
    "four_corner_warn_min_vectors": 4, "forbid_everyday_surface_goal": True, "quiet_transition_conflicts_min": 1,
    "quiet_transition_every_n_scenes": 4, "corner_pressure_scenes_min": 2, "therefore_streak_max": 2,
    "reach_max_m": 1.2, "revise_pass1_min_cut_ratio": 0.10, "revise_pass3_cv_max_drop": 0.05,
    "revise_pass4_cv_min": 0.35, "revise_pass4_cv_max_drop": 0.08, "ledger_survival_min": 1.0,
    "novel_leak_min_chars": 12, "fork_options_min": 3, "golden_max_false_positive": 0,
    "structural_contrast_max": 1, "custom_slop_patterns": [],
}

THRESHOLD_TAGS: dict[str, str] = {
    "filter_verbs_per_1k_max": "STYLE", "unanchored_emotion_max": "STYLE", "emotion_anchor_window_sentences": "STYLE",
    "cliche_per_3k_max": "STYLE", "ending_3streak_max": "STYLE", "sentence_char_cv_min": "ADVISOR",
    "cv_min_sentences": "STYLE", "cv_dialogue_led_narration_share_max": "STYLE", "submerged_fact_leaks_max": "HARD",
    "taboo_term_hits_max": "HARD", "adverbial_speech_tags_per_1k_max": "STYLE", "subtractive_modifier_per_1k_max": "CAL",
    "subtractive_emotion_labels_max": "CAL", "false_parataxis_max_sentence_chars": "CAL", "false_parataxis_pairs_max": "CAL",
    "craft_allow_per_10k_max": "HARD", "humanize_f1_degree_adverbs_per_1k_max": "STYLE",
    "humanize_f4_nominalization_per_1k_max": "STYLE", "humanize_j3_dash_per_1k_max": "STYLE",
    "humanize_c12_comma_per_1k_max": "STYLE", "humanize_e4_short_sentence_ratio_max": "STYLE",
    "humanize_translationese_per_2k_max": "HARD", "focal_subject_min_distinct": "CAL",
    "focal_subject_max_share_min": "CAL", "focal_subject_min_sentences": "CAL",
    "paragraph_cadence_min_run": "CAL", "paragraph_cadence_cv_min": "CAL",
    "voice_attribution_min": "ADVISOR", "voice_min_lines_per_speaker": "ADVISOR",
    "ending_js_distance_min": "CAL", "costless_qa_run_max": "심사", "submerged_facts_min": "HARD",
    "conflicts_min": "GENRE", "conflicts_warn_min": "GENRE", "four_corner_min_vectors": "GENRE",
    "four_corner_warn_min_vectors": "GENRE", "forbid_everyday_surface_goal": "GENRE",
    "quiet_transition_conflicts_min": "HARD", "quiet_transition_every_n_scenes": "GENRE",
    "corner_pressure_scenes_min": "ADVISOR", "therefore_streak_max": "HARD", "reach_max_m": "HARD",
    "revise_pass1_min_cut_ratio": "HARD", "revise_pass3_cv_max_drop": "HARD", "revise_pass4_cv_min": "STYLE",
    "revise_pass4_cv_max_drop": "HARD", "ledger_survival_min": "HARD", "novel_leak_min_chars": "HARD",
    "fork_options_min": "CAL", "golden_max_false_positive": "HARD",
    "structural_contrast_max": "STYLE", "custom_slop_patterns": "STYLE",
}
TAG_TIER: dict[str, str] = {"HARD": "1 절대 잠금", "GENRE": "2 장르 선택", "STYLE": "3 문체 WARN", "CAL": "3 문체 WARN",
                            "ADVISOR": "3 문체 WARN", "심사": "심사"}
GENRE_RESOURCE = ("profiles", "genres.json")

FICTION_EXEMPTION_LIST: dict[str, str] = {
    "E-1": "exempt",
    "E-2": "density_warn", "E-3": "density_warn", "E-4": "density_warn", "E-5": "density_warn", "E-6": "density_warn",
    "F-1": "density_warn", "F-2": "density_warn", "F-3": "density_warn", "F-4": "density_warn",
    "C-12": "density_warn", "J-2": "density_warn", "J-3": "density_warn", "J-4": "density_warn",
    "D-13": "exempt_sensory_only", "D-14": "exempt_sensory_only", "G-1": "exempt", "G-2": "exempt", "D-11": "exempt",
    "C-8": "non_exempt", "C-11": "non_exempt", "A-8": "non_exempt", "A-9": "non_exempt",
    "D-1": "non_exempt", "D-2": "non_exempt", "D-3": "non_exempt", "W-slop": "non_exempt",
}
FICTION_EXEMPTION_NOTES: dict[str, str] = {
    "E-1": "100자+ 장문 처방 완전 면제. 리듬은 sentence_char_cv_min ADVISOR가 지킨다",
    "E-2": "동일 종결 반복은 밀도 WARN. 3연속은 ending_3streak STYLE",
    "E-3": "문단 공식", "E-4": "단문 일변도 비율 humanize_e4_short_sentence_ratio_max",
    "E-5": "쉼표 분절 길이", "E-6": "쉼표 전후 구문 다양성",
    "F-1": "정도부사 humanize_f1_degree_adverbs_per_1k_max", "F-2": "동의어 이중 수식", "F-3": "기능+역할 복합구",
    "F-4": "한자어 명사화 humanize_f4_nominalization_per_1k_max",
    "C-12": "쉼표 포함률 humanize_c12_comma_per_1k_max", "J-2": "따옴표 강조(대사 제외)",
    "J-3": "대시 humanize_j3_dash_per_1k_max", "J-4": "괄호 부연",
    "D-13": "감각 서술 자체는 면제, 성찰 부사 공식은 표시", "D-14": "감각 묘사 면제, 감각 술어 평가문은 표시",
    "G-1": "인물 내면·대사의 추측 종결은 인물의 목소리", "G-2": "인물 완곡 유지", "D-11": "연재 인계 문장",
    "C-8": "대구 공식 2회+", "C-11": "연결어미 뒤 쉼표 2회+, 윤문 후 증가 금지", "A-8": "이중 피동", "A-9": "~에 의해",
    "D-1": "결산 lexicon", "D-2": "의의 과장", "D-3": "열거 도입",
    "W-slop": "prose_lint.FICTION_SLOP_PATTERNS 웹소설 슬롭",
}

ACTS = ("기", "승", "전", "결")
BEAT_ALIASES = {"기": "기", "gi": "기", "승": "승", "seung": "승", "전": "전", "jeon": "전", "결": "결", "gyeol": "결"}
ATTACK_VECTORS = ("exploit", "tempt", "indict", "mirror")
DISASTERS_NONFINAL = {"no", "yes_but", "no_and_furthermore"}
CAUSAL_LINKS = {"therefore", "but"}
TURNING_POINTS = {"revelation", "action_twist"}
EXIT_CLASSES = {"door", "window", "gate", "stairs", "exit", "hatch", "corridor", "elevator", "curtain_door"}
GOAL_BLACKLIST_RE = re.compile(r"대화하|친해지|알아가|분위기|일상|휴식|수다|담소|쉬어")
BEAT_KINDS = ("quiet_transition",)
USER_TOKENS = ("{{user}}", "{user}", "당신", "유저", "플레이어")

FILTER_VERB_PATTERNS: tuple[tuple[str, str], ...] = (
    ("느꼈다", r"느[꼈껴]|느낀다|느낄\s*수\s*있"),
    ("것 같았다", r"것\s*같(?:았|다|은\s*(?:느낌|기분))"),
    ("생각했다", r"생각(?:했|하였|한다|이\s*(?:들었|스쳤|났))"),
    ("깨달았다", r"깨달(?:았|는다|을\s*수)"),
)
SEE_FILTER_RE = re.compile(r"(\S+)\s+보(?:였|인다|이더)")
SEE_PARTICLE_END = set("이가은는도만을를서로와과에의께랑")
SEE_SIMILE_TOKENS = ("듯", "듯이", "처럼", "같이", "것처럼")
_CONNECTIVE_VOWELS = {0, 1, 4, 6, 9, 10, 14}

EMOTION_NOUN_RE = re.compile(
    r"(?<![가-힣])(슬픔|분노|불안|절망|공포|기쁨|당혹|초조|두려움|외로움|긴장|혼란|죄책|안도|허탈|서러움|막막함|"
    r"무력|설렘|증오|질투|후회|그리움|불쾌|환희|비애|체념|수치심)(감|함|심)?"
    r"(?:이|가|을|를|은|는|에|의|도|으로|로|과|와|만|마저|조차)(?=\s|$|[.,!?…])"
)
SOMATIC_RE = re.compile(
    r"손|손가락|손끝|손등|손목|손바닥|손톱|주먹|어깨|목덜미|목울대|목구멍|목소리|턱|입술|입꼬리|입안|혀|어금니|눈꺼풀|눈썹|눈가|"
    r"눈동자|눈시울|이마|뺨|귓불|귀|콧등|코끝|숨|호흡|심장|가슴|명치|아랫배|무릎|다리|발끝|발가락|발목|발등|등줄기|허리|팔꿈치|팔|"
    r"핏줄|힘줄|맥박|땀|침을|소름|머리칼|머리카락|관자놀이|어깻죽지|손마디|입김"
)
ACTION_RE = re.compile(
    r"쥐었|쥔|쥐고|잡았|잡은|잡고|놓았|놓은|놓고|내려놓|집었|집어|밀었|밀어|당겼|닫았|닫혔|열었|열렸|던졌|깨물|삼켰|떨었|떨렸|떨리|"
    r"움켜|문질렀|긁었|털었|접었|펼쳤|걸었|멈췄|멈춘|섰다|앉았|일어섰|돌아섰|기댔|붙잡|끌어|찢었|쏟았|따랐|마셨|씹었|뱉었|닦았|"
    r"감았|떴다|훔쳤|두드렸|눌렀|비틀|꺾었|흔들|구겼|뒤집|챙겼|넣었|꺼냈|건넸|받았|내밀|움츠|웅크|그었|긋고|세웠|숙였|들었다|들어 올"
)
CLICHE_PATTERNS: tuple[tuple[str, str], ...] = (
    ("찻잔", r"찻잔"),
    ("손끝이 미세하게", r"손끝이\s*미세하게"),
    ("무거운 정적", r"무거운\s*(?:정적|침묵)"),
    ("깊은 한숨", r"깊은\s*한숨"),
    ("심장이 쿵", r"심장이\s*쿵"),
    ("정적이 흘렀다", r"정적이\s*(?:흘렀|감돌|내려앉)"),
    ("침묵이 내려앉았다", r"침묵이\s*(?:내려앉|흘렀|감돌)"),
    ("입술을 깨물었다", r"입술을\s*(?:꽉\s*)?깨물"),
)
ENDING_MONITORED = ("있었다", "했다", "였다")
SPEECH_VERBS = r"(?:말했|중얼거렸|외쳤|속삭였|대답했|답했|물었|덧붙였|내뱉었|소리쳤|되물었|읊조렸|쏘아붙였|투덜거렸|웅얼거렸|소리질렀)"
ADVERBIAL_TAG_RE = re.compile(
    r"(?:[가-힣]+(?:게|히|듯이?)|나직이|깊이|가벼이|[가-힣]+에\s*차|[가-힣]+(?:한|은|운)\s*(?:목소리로|투로|어조로))\s*" + SPEECH_VERBS
)
DEGREE_ADVERB_RE = re.compile(
    r"(?<![가-힣])(?:매우|아주|너무|정말|굉장히|몹시|상당히|꽤|무척|엄청|완전히|살짝|약간|문득|갑자기|어느새|서서히|천천히|조용히|"
    r"가만히|살며시|묵묵히|은근히|슬며시|멍하니|우두커니)(?![가-힣])"
)
NOMINALIZATION_RE = re.compile(
    r"[가-힣]{2,}(?:적(?:인|으로|이다|이었)|성(?:이|을|은|과|의|에|도)(?=\s|$|[.,!?])|화(?:되|하|시키|된|한))"
)
TRANSLATIONESE_PATTERNS: tuple[tuple[str, str], ...] = (
    ("의 3연쇄", r"[가-힣]+의\s+[가-힣]+의\s+[가-힣]+"),
    ("에 의해", r"에\s*의해"),
    ("에 대한", r"에\s*대한"),
    ("을 통해", r"[을를]\s*통해"),
    ("무생물 주어 타동사",
     r"(?:침묵|정적|어둠|고요|긴장|공포|분노|슬픔|불안|두려움|절망|피로|적막|공기|냉기|한기)(?:이|가)\s+(?:[가-힣]+(?:을|를)\s+)?"
     r"(?:덮쳤|집어삼켰|삼켰|가득\s*채웠|채웠|휘감|짓눌렀|사로잡았|엄습했|뒤덮었|감쌌|움켜쥐었)"),
)
NON_EXEMPT_PATTERNS: tuple[tuple[str, str], ...] = (
    ("A-8", r"되어진|되어졌|지게\s*된다|지게\s*됐다"),
    ("A-9", r"에\s*의해"),
    ("D-1", r"결론적으로|요약하면|정리하자면"),
    ("D-2", r"시사하는\s*바가\s*크|주목할\s*만하"),
    ("D-3", r"크게\s*(?:세|두|네)\s*가지로|다음과\s*같은"),
)
MODIFIER_RE = re.compile(
    r"마치\s+[^.!?\n]{1,30}?(?:처럼|듯)|[가-힣]+의\s*것\s*같은|[가-힣]+\s+것\s*같은|[가-힣]+(?:듯한|같은)(?=\s)"
)
DECORATIVE_ADJ_RE = re.compile(
    r"(?<![가-힣])(?:아름다운|눈부신|찬란한|애틋한|처연한|아련한|서글픈|쓸쓸한|고요한|적막한|창백한|가녀린|섬세한|부드러운|따스한|"
    r"싸늘한|희미한|어슴푸레한|은은한|아득한|공허한|서늘한|처절한|비통한|애처로운|눈물겨운|가슴\s*아픈)(?![가-힣])"
)
PARTICLE_SUFFIX_RE = re.compile(
    r"(?:에서부터|에게서|으로부터|로부터|에서|에게|한테|께서|으로|까지|부터|처럼|보다|마저|조차|이나|이랑|하고|"
    r"이|가|은|는|을|를|에|의|로|와|과|도|만|나|랑|께)$"
)
PARATAXIS_LINK_RE = re.compile(r"(?<![가-힣])(?:그래서|그러자|그러나|하지만|그런데|그리고|곧|다시|이번에는|그제야|그때|마저|이윽고|결국)(?![가-힣])")
EXPLICIT_SUBJECT_RE = re.compile(r"^\S*?[가-힣]+(?:은|는|이|가)\s")
STOP_TOKENS = {"그", "그녀", "그는", "그녀는", "그가", "이", "저", "것", "수", "때", "더", "다시", "또", "아직", "이미", "한", "두", "그리고", "하지만"}


FICTION_SLOP_PATTERNS: tuple[tuple[str, str], ...] = (
    ("감정이 스쳤/밀려왔 (감정 직접 서술)", r"(?:복잡한|알\s*수\s*없는|묘한|설명할\s*수\s*없는)\s*감정이\s*(?:스쳤|밀려왔|차올랐)"),
    ("긴장감/기류가 감돌·흘렀 (추상 분위기)", r"(?:미묘한|팽팽한|서늘한|차가운)\s*(?:긴장감이\s*감돌|기류가\s*흘렀)"),
    ("입꼬리를 비틀 (영미 RP 클리셰)", r"입꼬리를\s*(?:비틀어\s*올|치켜올)"),
    ("목젖이 울렁/신음을 삼켰", r"(?:목젖이\s*울렁|낮은\s*신음을\s*삼켰)"),
    ("공기가 얼어붙/공간을 갈랐다", r"(?:공기가\s*얼어붙|목소리가\s*공간을\s*갈랐)"),
    ("심장이 한 박자/숨결이 닿을 듯", r"(?:심장이\s*한\s*박자\s*멎|숨결이\s*닿을\s*듯\s*말\s*듯)"),
    ("눈동자가 미세하게 흔들렸", r"눈동자가\s*미세하게\s*흔들렸"),
    ("해설·양보 결말 클리셰 (~라는 뜻이었다/적어도 지금은/이제 시작일 뿐)", r"(?:라는\s*뜻이었다|적어도\s*지금은|이제\s*시작일\s*뿐)"),
    ("범위 상승 번역투 (단순한 X를 넘어)", r"단순한\s+.{1,12}[을를]\s*넘어"),
    ("더 이상 ~ 않다/아니다 (no longer 직역)", r"더\s*이상\s+[^\n.!?]{1,20}(?:않다|아니다|없다|않았다)"),
    ("이중 피동 (~되어진/~지게 되)", r"(?:되어진|되어졌|지게\s*된다|지게\s*됐다)"),
)
C11_COMMA_RE = re.compile(r"[가-힣]+(?:고|며|지만|면서|아서|어서|는데),\s+")
PRONOUN_OVERUSE_RE = re.compile(r"(?<![가-힣])(?:그가|그녀가|그의|그녀의|그를|그녀를|그녀는|그는)(?![가-힣])")
ANTITHESIS_RE = re.compile(
    r"(?:(?<![가-힣])단순(?:한|히)\s+[가-힣A-Za-z0-9\s]{1,24}?(?:[이가은는]\s+아니라|것이\s+아니라)"
    r"|[가-힣]+(?:이|가|은|는)(?<!뿐만이)(?<!뿐이)\s+아니라"
    r"|(?<!그게\s)(?<!이게\s)(?<!저게\s)(?:[가-힣]{1,12}(?:는|한|던|할)\s+)?(?:것이\s+아니라|것은\s+아니다))"
)
EXPLICIT_CONTRAST_SLOP_RE = re.compile(
    r"(?<![가-힣])단순(?:한|히)\s+[가-힣A-Za-z0-9\s]{1,24}?(?:[이가은는]\s+아니라|것이\s+아니라)"
    r"|(?<!그게\s)(?<!이게\s)(?<!저게\s)[가-힣]{1,12}(?:는|한|던|할)\s+(?:것이\s+아니라|것은\s+아니다)"
)
STRUCTURAL_TRIPLE_RE = re.compile(
    r"(?:첫째[^.\n]{2,60}둘째[^.\n]{2,60}셋째"
    r"|[^,.\n]{2,32}(?:은|는)\s+[^,.\n]{2,32}(?:고|며|했고|했으며|였고|였으며),\s+"
    r"[^,.\n]{2,32}(?:은|는)\s+[^,.\n]{2,32}(?:고|며|했고|했으며|였고|였으며),\s+"
    r"[^,.\n]{2,32}(?:은|는)\s+[^.!?\n]{2,36}[.!?]"
    r"|([가-힣]{2,10})\s+[^,.\n]{2,26}(?:고|며),\s+\1\s+[^,.\n]{2,26}(?:고|며),\s+\1\s+[^.!?\n]{2,30}[.!?])"
)


def lint_korean_fiction_prose(text: str, label: str = "prose") -> dict:
    """Audit Korean narrative prose for humanize-korean S1/S2 & fiction AI-slop tells (narration only)."""
    cleaned = HTML_COMMENT_RE.sub("", CODE_FENCE_RE.sub("\n", text or ""))
    narr_lines = []
    for raw in cleaned.splitlines():
        ln = raw.strip()
        if not ln or ln.startswith(("#", "|", "```", ">")) or SPEAKER_LINE_RE.match(ln):
            continue
        if not QUOTE_RE.match(ln) and SCRIPT_LINE_RE.match(ln):
            continue
        stripped = QUOTE_RE.sub(" ", ln).strip()
        if stripped:
            narr_lines.append(stripped)
    narration = "\n".join(narr_lines)
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", narration) if len(s.strip()) >= 4]
    c11_hits = C11_COMMA_RE.findall(narration)
    slop_hits: list[str] = []
    for name, pat in FICTION_SLOP_PATTERNS:
        if re.search(pat, narration):
            slop_hits.append(name)
    pronouns = PRONOUN_OVERUSE_RE.findall(narration)
    antithesis = ANTITHESIS_RE.findall(narration)

    max_run, cur_run, prev_end = 0, 0, ""
    for s in sentences:
        m = re.search(r"([가-힣]{1,3}[.!?])$", s)
        end = m.group(1) if m else ""
        if end and end == prev_end:
            cur_run += 1
        else:
            cur_run = 1 if end else 0
            prev_end = end
        max_run = max(max_run, cur_run)

    lengths = [len(s) for s in sentences]
    burstiness_std = round(statistics.pstdev(lengths), 2) if len(lengths) >= 2 else 0.0

    warnings: list[str] = []
    s1_issues: list[str] = []
    if c11_hits:
        msg = f"{label}: C-11 연결어미 뒤 쉼표 {len(c11_hits)}건 ({', '.join(c11_hits[:3])})."
        warnings.append(msg)
        if len(c11_hits) >= 2:
            s1_issues.append(msg)
    if slop_hits:
        msg = f"{label}: 웹소설 AI-Slop 클리셰 {len(slop_hits)}종 ({', '.join(slop_hits[:3])})."
        warnings.append(msg)
        s1_issues.append(msg)
    if len(pronouns) >= 3:
        warnings.append(f"{label}: A-16 3인칭 대명사(그/그녀) {len(pronouns)}회 — 이름·직함 또는 무주어로 전환 권장.")
    if len(antithesis) >= 2:
        warnings.append(f"{label}: C-8 'A가 아니라 B' 대구 {len(antithesis)}회 — 장면당 1회 이하 권장.")
    if max_run >= 4:
        warnings.append(f"{label}: 동일 종결어미 {max_run}문장 연속 — 단문·장문 변주 권장.")
    if len(sentences) >= 6 and burstiness_std < 5.5:
        warnings.append(f"{label}: 문장 길이 표준편차 낮음 ({burstiness_std} < 5.5) — 리듬 단조.")

    return {
        "label": label,
        "sentence_count": len(sentences),
        "c11_connective_commas": len(c11_hits),
        "fiction_slop_hits": slop_hits,
        "pronoun_count": len(pronouns),
        "antithesis_count": len(antithesis),
        "max_ending_run": max_run,
        "burstiness_std": burstiness_std,
        "s1_issues": s1_issues,
        "warnings": warnings,
    }


SCENE_MARK_RE = re.compile(r"<!--\s*scene\s*:\s*([A-Za-z0-9_.-]+)\s*-->")
BLOCK_RE = re.compile(r"<!--\s*(sequel|novel_only)(?:\s*:\s*[A-Za-z0-9_.-]+)?\s*-->(.*?)<!--\s*/\1\s*-->", re.S)
ALLOW_RE = re.compile(r'<!--\s*craft-allow:\s*([a-z_0-9]+)\s+reason="([^"]+)"\s*-->')
MODE_RE = re.compile(r"<!--\s*craft-mode:\s*(default|subtractive)\s*-->")
CODE_FENCE_RE = re.compile(r"```.*?```", re.S)
SENT_SPLIT_RE = re.compile(r"(?<=[.!?…])\s+")
QUOTE_CHARS = "\"'“”‘’「」『』"


def shingle_norm(value: str) -> str:
    return re.sub(r"[\s\"'“”‘’「」『』.,!?…·\-—~()\[\]*_|:;]", "", nfc(value))


def utf16_len(value: str) -> int:
    return len(value.encode("utf-16-le")) // 2


def merge_thresholds(overrides: dict | None) -> dict:
    merged = dict(DEFAULT_THRESHOLDS)
    for key, value in (overrides or {}).items():
        if key.startswith("_"):
            continue
        if key not in DEFAULT_THRESHOLDS:
            raise ValueError(f"알 수 없는 임계값 키: {key}")
        merged[key] = value
    return merged


def load_json(path: str | Path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: JSON 객체가 필요합니다.")
    return data


def _gate(gates: list, gid: str, status: str, value, threshold, tag: str, message: str | None = None) -> None:
    record = {"id": gid, "status": status, "value": value, "threshold": threshold, "tag": tag}
    if message:
        record["message"] = message
    gates.append(record)


def _hard(gates: list, gid: str, ok: bool, value, threshold, message: str | None = None) -> None:
    _gate(gates, gid, "PASS" if ok else "FAIL", value, threshold, "HARD", None if ok else message)


def _warn(gates: list, gid: str, ok: bool, value, threshold, message: str | None = None, tag: str = "CAL") -> None:
    _gate(gates, gid, "PASS" if ok else "WARN", value, threshold, tag, None if ok else message)


SPAN_LIMIT = 8


def _style(gates: list, gid: str, ok: bool, value, threshold, message: str | None = None, *,
           strict_style: bool = False, spans: list | None = None) -> None:
    """Tier-3 style signal: WARN with line spans by default, HARD FAIL under --strict-style."""
    status = "PASS" if ok else ("FAIL" if strict_style else "WARN")
    _gate(gates, gid, status, value, threshold, "STYLE", None if ok else message)
    if not ok:
        gates[-1]["severity"] = "HARD" if strict_style else "WARN"
        if spans:
            gates[-1]["spans"] = spans[:SPAN_LIMIT]


def load_genre_profiles(path: str | Path | None = None) -> dict:
    """The packaged ``profiles/genres.json`` or an explicit file; unknown threshold keys are input errors."""
    if path is None:
        data = read_resource_json(*GENRE_RESOURCE)
    else:
        data = load_json(path)
    profiles = data.get("profiles") if isinstance(data, dict) else None
    if not isinstance(profiles, dict) or data.get("default_profile") not in profiles:
        raise ValueError("genres.json: profiles와 default_profile이 필요합니다.")
    for profile in profiles.values():
        merge_thresholds(profile.get("thresholds"))
    return data


def load_genre_profile(name: str | None) -> dict:
    """One genre profile merged over DEFAULT_THRESHOLDS; None selects the default profile."""
    data = load_genre_profiles()
    chosen = name or data["default_profile"]
    if chosen not in data["profiles"]:
        raise ValueError(f"알 수 없는 genre_profile {chosen!r} (허용: {', '.join(data['profiles'])})")
    profile = data["profiles"][chosen]
    return {"name": chosen, "label": profile.get("label", ""), "overlay": dict(profile.get("thresholds") or {}),
            "thresholds": merge_thresholds(profile.get("thresholds"))}


def resolve_genre(cards: dict | None, cli_value: str | None = None) -> tuple[str, dict]:
    """Genre precedence: CLI --genre-profile > scene_cards.genre_profile > default_profile."""
    profile = load_genre_profile(cli_value or (cards or {}).get("genre_profile"))
    return profile["name"], profile["overlay"]


def finalize(report: dict, strict: bool = False) -> dict:
    gates = report["gates"]
    fails = [g for g in gates if g["status"] == "FAIL"]
    warns = [g for g in gates if g["status"] == "WARN"]
    report["s1_issues"] = [f"{g['id']}: {g.get('message') or g['value']}" for g in fails]
    report["warnings"] = [f"{g['id']}: {g.get('message') or g['value']}" for g in warns]
    report["hard_fail_count"] = len(fails)
    report["warn_count"] = len(warns)
    report["ok"] = not fails and not (strict and warns)
    return report


def _new_report(subcommand: str, label: str) -> dict:
    return {"ok": True, "subcommand": subcommand, "label": label, "gates": [], "metrics": {},
            "s1_issues": [], "warnings": [], "errors": []}


def prepare_text(text: str) -> dict:
    """Split Korean prose into narration sentences and dialogue utterances, keeping scene ids."""
    raw = nfc(text or "")
    allows = [(m.group(1), m.group(2)) for m in ALLOW_RE.finditer(raw)]
    mode_match = MODE_RE.search(raw)
    body = CODE_FENCE_RE.sub(lambda m: "\n" * m.group(0).count("\n"), raw)
    narration_lines: list[tuple[str | None, str]] = []
    narration_file_lines: list[int] = []
    dialogue: list[dict] = []
    paragraphs: list[tuple[str | None, list[str]]] = []
    paragraph_lines: list[int | None] = []
    scene: str | None = None
    current: list[str] = []
    current_start_line: int | None = None
    for file_line, raw_line in enumerate(body.splitlines(), 1):
        marks = SCENE_MARK_RE.findall(raw_line)
        if marks:
            if current:
                paragraphs.append((scene, current))
                paragraph_lines.append(current_start_line)
                current = []
                current_start_line = None
            scene = marks[-1]
        line = HTML_COMMENT_RE.sub("", raw_line).strip()
        if not line:
            if current:
                paragraphs.append((scene, current))
                paragraph_lines.append(current_start_line)
                current = []
                current_start_line = None
            continue
        if line.startswith(("#", "|", ">", "---", "***", "===")):
            continue
        if not current:
            current_start_line = file_line
        current.append(line)
        speaker_match = SPEAKER_LINE_RE.match(line)
        if speaker_match:
            utterance = speaker_match.group(2).strip().strip(QUOTE_CHARS).strip()
            dialogue.append({"scene": scene, "text": utterance, "speaker": speaker_match.group(1).strip()})
            continue
        if not QUOTE_RE.match(line):
            script_match = SCRIPT_LINE_RE.match(line)
            if script_match:
                utterance = script_match.group(2).strip().strip(QUOTE_CHARS).strip()
                dialogue.append({"scene": scene, "text": utterance, "speaker": script_match.group(1).strip()})
                continue
        for quote in QUOTE_RE.finditer(line):
            dialogue.append({"scene": scene, "text": quote.group(0)[1:-1].strip(), "speaker": None})
        stripped = QUOTE_RE.sub(" ", line).strip()
        if re.search(r"[가-힣A-Za-z0-9]", stripped):
            narration_lines.append((scene, stripped))
            narration_file_lines.append(file_line)
    if current:
        paragraphs.append((scene, current))
        paragraph_lines.append(current_start_line)
    sentences: list[dict] = []
    for line_no, (scene_id, line) in enumerate(narration_lines):
        for piece in SENT_SPLIT_RE.split(line):
            piece = piece.strip()
            if len(re.findall(r"[가-힣A-Za-z0-9]", piece)) >= 2:
                sentences.append({"scene": scene_id, "text": piece, "line": line_no,
                                  "file_line": narration_file_lines[line_no]})
    narration = "\n".join(line for _, line in narration_lines)
    blocks = [m.group(2) for m in BLOCK_RE.finditer(raw)]
    return {
        "narration": narration,
        "narr_chars": len(re.sub(r"\s", "", narration)),
        "sentences": sentences,
        "dialogue": dialogue,
        "paragraphs": paragraphs,
        "paragraph_lines": paragraph_lines,
        "allows": allows,
        "mode": mode_match.group(1) if mode_match else None,
        "novel_blocks": blocks,
        "total_chars": len(re.sub(r"\s", "", HTML_COMMENT_RE.sub("", body))),
    }


def _per_1k(count: int, chars: int) -> float:
    return round(count * 1000 / chars, 3) if chars else 0.0


def _hangul_vowel(ch: str) -> int | None:
    code = ord(ch) - 0xAC00
    if 0 <= code < 11172:
        return (code // 28) % 21 if code % 28 == 0 else -1
    return None


def find_filter_verbs(narration: str) -> list[str]:
    hits = [name for name, pat in FILTER_VERB_PATTERNS for _ in re.finditer(pat, narration)]
    for match in SEE_FILTER_RE.finditer(narration):
        token = match.group(1).strip(QUOTE_CHARS + ".,")
        if not token:
            continue
        if token.endswith(SEE_SIMILE_TOKENS):
            hits.append("~듯/처럼 보였다")
            continue
        last = token[-1]
        if last in SEE_PARTICLE_END:
            continue
        if _hangul_vowel(last) in _CONNECTIVE_VOWELS:
            hits.append("~해 보였다")
    return hits


def ending_key(sentence: str) -> str | None:
    core = re.sub(r"[.!?…\"'“”‘’」』\s]+$", "", sentence)
    if not core:
        return None
    last = core.split()[-1]
    for suffix in ENDING_MONITORED:
        if last.endswith(suffix):
            return suffix
    return None


def ending_streaks(sentences: list[str]) -> list[dict]:
    runs, start = [], 0
    keys = [ending_key(s) for s in sentences]
    for index in range(1, len(keys) + 1):
        if index == len(keys) or keys[index] is None or keys[index] != keys[start]:
            if keys[start] is not None and index - start >= 3:
                runs.append({"ending": keys[start], "length": index - start, "start": sentences[start][:30],
                             "index": start})
            start = index
    return runs


def sentence_cv(sentences: list[str]) -> float:
    lengths = [len(re.sub(r"\s", "", s)) for s in sentences]
    if len(lengths) < 2 or statistics.mean(lengths) == 0:
        return 0.0
    return round(statistics.pstdev(lengths) / statistics.mean(lengths), 4)


def content_tokens(sentence: str, drop_predicate: bool = True) -> set[str]:
    tokens = [t.strip(QUOTE_CHARS + ".,!?…·") for t in sentence.split()]
    tokens = [t for t in tokens if t]
    if drop_predicate and tokens:
        copula = re.match(r"^([가-힣]+?)(?:이었다|였다|이다|였고|이고)$", tokens[-1])
        tokens = tokens[:-1] + ([copula.group(1)] if copula else [])
    stems = set()
    for token in tokens:
        stem = PARTICLE_SUFFIX_RE.sub("", token) if len(token) > 1 else token
        if not stem or stem in STOP_TOKENS or not re.search(r"[가-힣A-Za-z0-9]", stem):
            continue
        stems.add(stem[:2] if len(stem) >= 2 else stem)
    return stems


def _as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _fact_text(fact) -> str:
    return nfc(fact.get("fact", "")) if isinstance(fact, dict) else nfc(str(fact))


def _fact_phrases(fact) -> list[str]:
    phrases = list(fact.get("forbidden_surface_phrases", [])) if isinstance(fact, dict) else []
    text = _fact_text(fact)
    if text and len(squash(text)) >= 4:
        phrases.append(text)
    return [nfc(p) for p in phrases if str(p).strip()]


def cards_scenes(cards: dict | None) -> list[dict]:
    if not cards:
        return []
    scenes = cards.get("scenes", [])
    if not isinstance(scenes, list) or any(not isinstance(s, dict) for s in scenes):
        raise ValueError("scene_cards.scenes: 객체 배열이 필요합니다.")
    return scenes


def cards_prop_surfaces(cards: dict | None) -> list[str]:
    surfaces = []
    for scene in cards_scenes(cards):
        for prop in _as_list(scene.get("props")):
            if isinstance(prop, dict) and prop.get("surface"):
                surfaces.append(nfc(prop["surface"]))
    return surfaces


def cards_ledger_tokens(cards: dict | None, *, exclude_novel_only: bool = False, scene_ids: set | None = None) -> list[str]:
    if not cards:
        return []
    tokens = [nfc(t) for t in _as_list(cards.get("ledger_tokens")) if str(t).strip()]
    for scene in cards_scenes(cards):
        if scene_ids is not None and scene.get("id") not in scene_ids:
            continue
        if exclude_novel_only and scene.get("scope") == "novel_only":
            continue
        tokens.extend(nfc(t) for t in _as_list(scene.get("ledger_tokens")) if str(t).strip())
    return list(dict.fromkeys(tokens))


def cards_speakers(cards: dict | None) -> dict[str, list[str]]:
    speakers: dict[str, list[str]] = {}
    if not cards:
        return speakers
    for person in _as_list(cards.get("cast")):
        if isinstance(person, dict) and person.get("name"):
            speakers[nfc(person["name"])] = [nfc(person["name"]), *(nfc(a) for a in _as_list(person.get("aliases")))]
    return speakers


def _span(sentence: dict, match: str | None = None) -> dict:
    span = {"line": sentence.get("file_line"), "excerpt": sentence["text"][:80]}
    if match:
        span["match"] = match
    return span


def analyze_prose(text: str, cards: dict | None = None, mode: str = "default", thresholds: dict | None = None,
                  label: str = "prose", strict: bool = False, strict_style: bool = False,
                  allowed_gates: set[str] | None = None) -> dict:
    """Tier-1 HARD: hidden-fact leaks, taboo terms, craft-allow budget. Tier-3 STYLE: WARN + spans (strict_style→HARD).

    ``allowed_gates`` limits which inline craft-allow tags may demote a gate (a sealed contract pre-registers
    them); None honours every inline tag.
    """
    th = merge_thresholds(thresholds)
    doc = prepare_text(text)
    mode = doc["mode"] or mode
    if mode not in ("default", "subtractive"):
        raise ValueError("mode는 default 또는 subtractive입니다.")
    report = _new_report("prose", label)
    gates = report["gates"]
    narration, chars = doc["narration"], doc["narr_chars"]
    sentences = [s["text"] for s in doc["sentences"]]
    scenes = cards_scenes(cards)

    def style(gid, ok, value, threshold, message, spans=None):
        _style(gates, gid, ok, value, threshold, message, strict_style=strict_style, spans=spans)

    def spans_where(find) -> list[dict]:
        out = []
        for sent in doc["sentences"]:
            found = find(sent["text"])
            if found:
                out.append(_span(sent, ", ".join(sorted(set(found)))))
        return out

    filter_hits = find_filter_verbs(narration)
    filter_density = _per_1k(len(filter_hits), chars)
    filter_ok = filter_density <= th["filter_verbs_per_1k_max"]
    style("filter_verbs_per_1k", filter_ok, filter_density, th["filter_verbs_per_1k_max"],
          f"필터 동사 {len(filter_hits)}건 ({', '.join(sorted(set(filter_hits)))})",
          None if filter_ok else spans_where(find_filter_verbs))

    prop_words = cards_prop_surfaces(cards)
    window = int(th["emotion_anchor_window_sentences"])
    unanchored, labels = [], []

    def can_anchor(sentence: str, own: bool) -> bool:
        if not own and (EMOTION_NOUN_RE.search(sentence) or find_filter_verbs(sentence)):
            return False
        if any(re.search(pat, sentence) for _, pat in CLICHE_PATTERNS):
            return False
        return bool(SOMATIC_RE.search(sentence) or ACTION_RE.search(sentence) or any(p and p in sentence for p in prop_words))

    def anchored(index: int) -> bool:
        return any(can_anchor(sentences[j], j == index)
                   for j in range(max(0, index - window), min(len(sentences), index + window + 1)))

    emotion_spans = []
    for index, sentence in enumerate(sentences):
        for match in EMOTION_NOUN_RE.finditer(sentence):
            labels.append(match.group(0))
            if not anchored(index):
                unanchored.append(match.group(0))
                emotion_spans.append(_span(doc["sentences"][index], match.group(0)))
    style("unanchored_emotion_nouns", len(unanchored) <= th["unanchored_emotion_max"], len(unanchored),
          th["unanchored_emotion_max"], f"앵커 없는 추상 감정명사: {', '.join(unanchored[:5])}", emotion_spans)

    cliche_hits = [name for name, pat in CLICHE_PATTERNS for _ in re.finditer(pat, narration)]
    budget = max(1.0, chars / 3000) * th["cliche_per_3k_max"]
    cliche_ok = len(cliche_hits) <= budget
    style("cliche_repeats", cliche_ok, len(cliche_hits), round(budget, 2),
          f"클리셰 {len(cliche_hits)}건 ({', '.join(sorted(set(cliche_hits)))})",
          None if cliche_ok else spans_where(lambda s: [n for n, pat in CLICHE_PATTERNS if re.search(pat, s)]))

    streaks = ending_streaks(sentences)
    streak_spans = [_span(doc["sentences"][i], run["ending"]) for run in streaks
                    for i in range(run["index"], run["index"] + run["length"])]
    style("ending_3streak", len(streaks) <= th["ending_3streak_max"], len(streaks), th["ending_3streak_max"],
          "동일 종결 3연속: " + "; ".join(f"{r['ending']}×{r['length']} '{r['start']}…'" for r in streaks[:3]),
          streak_spans)

    utterance_units = [p.strip() for d in doc["dialogue"] for p in SENT_SPLIT_RE.split(d["text"])
                       if re.search(r"[가-힣A-Za-z0-9]", p)]
    dialogue_chars = sum(len(re.sub(r"\s", "", d["text"])) for d in doc["dialogue"])
    narration_share = round(chars / max(chars + dialogue_chars, 1), 3)
    narration_cv = sentence_cv(sentences)
    dialogue_led = narration_share < th["cv_dialogue_led_narration_share_max"]
    units = sentences + utterance_units if dialogue_led else sentences
    cv = sentence_cv(units)
    cv_basis = "reading_sequence" if dialogue_led else "narration"
    if len(units) >= th["cv_min_sentences"]:
        _warn(gates, "sentence_char_cv", cv >= th["sentence_char_cv_min"], cv, th["sentence_char_cv_min"],
              f"문장 길이 변동계수 {cv}({cv_basis}, 문장 {len(units)}개) — 리듬 평탄", tag="ADVISOR")
    else:
        _gate(gates, "sentence_char_cv", "SKIP", cv, th["sentence_char_cv_min"], "ADVISOR", f"문장 {len(units)}개")

    leaks, taboo_hits = [], []
    facts_by_scene = {s.get("id"): s for s in scenes}
    for utterance in doc["dialogue"]:
        relevant = [facts_by_scene[utterance["scene"]]] if utterance["scene"] in facts_by_scene else scenes
        said = squash(utterance["text"])
        for scene in relevant:
            for fact in _as_list(scene.get("submerged_facts")):
                for phrase in _fact_phrases(fact):
                    if squash(phrase) and squash(phrase) in said:
                        leaks.append(phrase)
            dialogue_spec = scene.get("dialogue") if isinstance(scene.get("dialogue"), dict) else {}
            release = squash(dialogue_spec.get("release_line") or "")
            if release and release in said:
                continue
            for term in _as_list(dialogue_spec.get("taboo_terms")):
                if squash(term) and squash(term) in said:
                    taboo_hits.append(term)
    if scenes:
        _hard(gates, "submerged_fact_leaks", len(leaks) <= th["submerged_fact_leaks_max"], len(leaks),
              th["submerged_fact_leaks_max"], f"숨은 사실이 대사에 노출: {', '.join(sorted(set(leaks)))}")
        _hard(gates, "taboo_term_hits", len(taboo_hits) <= th["taboo_term_hits_max"], len(taboo_hits),
              th["taboo_term_hits_max"], f"금기어 대사 출현: {', '.join(sorted(set(taboo_hits)))}")
    else:
        _gate(gates, "submerged_fact_leaks", "SKIP", 0, th["submerged_fact_leaks_max"], "HARD", "--cards 없음")

    adverbial = ADVERBIAL_TAG_RE.findall(narration)
    density = _per_1k(len(adverbial), chars)
    adverbial_ok = density <= th["adverbial_speech_tags_per_1k_max"]
    style("adverbial_speech_tags_per_1k", adverbial_ok, density, th["adverbial_speech_tags_per_1k_max"],
          f"감정 부사 화법 태그 {len(adverbial)}건", None if adverbial_ok else spans_where(ADVERBIAL_TAG_RE.findall))

    overlay = humanize_fiction_overlay(narration, sentences, chars)
    report["metrics"]["humanize_fiction_overlay"] = overlay
    markers = overlay["non_exempt_markers"]
    marker_total = sum(v for k, v in markers.items() if k != "C-8" and isinstance(v, int)) + len(markers.get("W-slop", []))

    def nonexempt_hits(sentence: str) -> list[str]:
        hits = [code for code, pat in NON_EXEMPT_PATTERNS if re.search(pat, sentence)]
        if markers.get("C-11") and C11_COMMA_RE.search(sentence):
            hits.append("C-11")
        return hits + [f"W-slop:{name}" for name, pat in FICTION_SLOP_PATTERNS if re.search(pat, sentence)]

    markers_ok = marker_total == 0
    _hard(gates, "humanize_nonexempt_markers", markers_ok, marker_total, 0,
          "humanize 비면제 표지 잔존: " + ", ".join(f"{k}×{v if isinstance(v, int) else len(v)}"
                                             for k, v in markers.items() if k != "C-8" and v))
    if not markers_ok:
        marker_spans = spans_where(nonexempt_hits)
        if marker_spans:
            gates[-1]["spans"] = marker_spans[:SPAN_LIMIT]

    antithesis_hits, explicit_contrast_hits = ANTITHESIS_RE.findall(narration), EXPLICIT_CONTRAST_SLOP_RE.findall(narration)
    triple_hits = [m.group(0) for m in STRUCTURAL_TRIPLE_RE.finditer(narration)]
    contrast_count = len(antithesis_hits) + len(triple_hits)
    contrast_ok = len(antithesis_hits) <= int(th["structural_contrast_max"]) and not explicit_contrast_hits and not triple_hits
    style("structural_contrast_slop", contrast_ok, contrast_count, int(th["structural_contrast_max"]),
          f"대조·3단 병렬 구조 슬롭 {contrast_count}건 (대구 {len(antithesis_hits)}, 3단 병렬 {len(triple_hits)})",
          None if contrast_ok else spans_where(lambda s: [m.group(0)[:24] for rx in (ANTITHESIS_RE, STRUCTURAL_TRIPLE_RE) for m in rx.finditer(s)]))
    custom_patterns = [(str(it.get("name") or it.get("pattern")), str(it["pattern"])) if isinstance(it, dict) else (str(it), str(it))
                       for it in _as_list(th.get("custom_slop_patterns")) if (isinstance(it, dict) and it.get("pattern")) or (isinstance(it, str) and it.strip())]
    if custom_patterns:
        custom_hits = [name for name, pat in custom_patterns for _ in re.finditer(pat, narration)]
        style("custom_slop_hits", not custom_hits, len(custom_hits), 0, f"작품 학습 슬롭 패턴 {len(custom_hits)}건 ({', '.join(dict.fromkeys(custom_hits))})",
              None if not custom_hits else spans_where(lambda s: [n for n, pat in custom_patterns if re.search(pat, s)]))
    for key, th_key in (("F-1", "humanize_f1_degree_adverbs_per_1k_max"), ("F-4", "humanize_f4_nominalization_per_1k_max"),
                        ("J-3", "humanize_j3_dash_per_1k_max"), ("C-12", "humanize_c12_comma_per_1k_max"),
                        ("E-4", "humanize_e4_short_sentence_ratio_max")):
        value = overlay["density_warn"][key]
        style(f"humanize_density_{key}", value <= th[th_key], value, th[th_key], f"{key} 밀도 {value} > {th[th_key]}")
    trans_ok = overlay["translationese_per_2k"] <= th["humanize_translationese_per_2k_max"]
    _hard(gates, "humanize_translationese_per_2k", trans_ok, overlay["translationese_per_2k"],
          th["humanize_translationese_per_2k_max"], "번역투 세트 밀도 초과")
    if not trans_ok:
        trans_spans = spans_where(lambda s: [n for n, pat in TRANSLATIONESE_PATTERNS if re.search(pat, s)])
        if trans_spans:
            gates[-1]["spans"] = trans_spans[:SPAN_LIMIT]

    fsd = focal_subject_dispersion(
        doc["sentences"],
        cards=cards,
        min_distinct=int(th["focal_subject_min_distinct"]),
        max_share_ceiling=float(th["focal_subject_max_share_min"]),
        min_explicit_sentences=int(th["focal_subject_min_sentences"]),
    )
    report["metrics"]["focal_subject_dispersion"] = fsd
    if fsd["explicit_subject_count"] >= th["focal_subject_min_sentences"] or fsd["dispersed"]:
        _warn(
            gates, "focal_subject_dispersion", fsd["ok"], fsd["max_share"],
            th["focal_subject_max_share_min"],
            f"초점 주어 분산: 고유 주어 {fsd['distinct_subjects']}개, 최대 비중 {fsd['max_share']} "
            f"({', '.join(list(fsd['subject_counts'])[:5])})",
            tag="CAL",
        )
        if not fsd["ok"] and fsd["spans"]:
            gates[-1]["spans"] = fsd["spans"]
    else:
        _gate(gates, "focal_subject_dispersion", "SKIP", fsd["max_share"],
              th["focal_subject_max_share_min"], "CAL",
              f"명시 비신체 주어 문장 {fsd['explicit_subject_count']}개")

    pcu = paragraph_cadence_uniformity(
        doc["paragraphs"],
        min_run=int(th["paragraph_cadence_min_run"]),
        cv_max=float(th["paragraph_cadence_cv_min"]),
        paragraph_lines=doc.get("paragraph_lines"),
    )
    report["metrics"]["paragraph_cadence_uniformity"] = pcu
    if pcu["paragraph_count"] >= th["paragraph_cadence_min_run"]:
        _warn(
            gates, "paragraph_cadence_uniformity", pcu["ok"], pcu["min_run_cv"],
            th["paragraph_cadence_cv_min"],
            f"문단 길이 균일 구간 {len(pcu['uniform_runs'])}개 (최소 CV={pcu['min_run_cv']})",
            tag="CAL",
        )
        if not pcu["ok"] and pcu["spans"]:
            gates[-1]["spans"] = pcu["spans"]
    else:
        _gate(gates, "paragraph_cadence_uniformity", "SKIP", pcu["min_run_cv"],
              th["paragraph_cadence_cv_min"], "CAL",
              f"서술 문단 {pcu['paragraph_count']}개")

    pcd = present_cast_dialogue_leak(text, cards, extract_utterances_fn=extract_attributed_utterances)
    report["metrics"]["present_cast_dialogue_leak"] = pcd
    if pcd["status"] == "SKIP":
        _gate(gates, "present_cast_dialogue_leak", "SKIP", 0, 0, "HARD", "present_cast 미선언")
    elif pcd["locked"]:
        _hard(
            gates, "present_cast_dialogue_leak", pcd["ok"], len(pcd["leaks"]), 0,
            "부재 인물 대사 출현: " + ", ".join(sorted({item["speaker"] for item in pcd["leaks"]})),
        )
        if not pcd["ok"] and pcd["spans"]:
            gates[-1]["spans"] = pcd["spans"]
    else:
        _warn(
            gates, "present_cast_dialogue_leak", pcd["ok"], len(pcd["leaks"]), 0,
            "부재 인물 대사 출현(미잠금): " + ", ".join(sorted({item["speaker"] for item in pcd["leaks"]})),
            tag="CAL",
        )
        if not pcd["ok"] and pcd["spans"]:
            gates[-1]["spans"] = pcd["spans"]

    parataxis = []
    if mode == "subtractive":
        modifiers = len(MODIFIER_RE.findall(narration)) + len(DECORATIVE_ADJ_RE.findall(narration))
        mod_density = _per_1k(modifiers, chars)
        _warn(gates, "subtractive_modifier_per_1k", mod_density <= th["subtractive_modifier_per_1k_max"], mod_density,
              th["subtractive_modifier_per_1k_max"], f"차감 모드 수식·비유 {modifiers}건")
        _warn(gates, "subtractive_emotion_labels", len(labels) <= th["subtractive_emotion_labels_max"], len(labels),
              th["subtractive_emotion_labels_max"], f"차감 모드 감정 라벨 {', '.join(labels[:5])}")
        limit = th["false_parataxis_max_sentence_chars"]
        lines_of = [s["line"] for s in doc["sentences"]]
        for i in range(1, len(sentences)):
            left, right = sentences[i - 1], sentences[i]
            if lines_of[i] != lines_of[i - 1]:
                continue
            if len(squash(left)) > limit or len(squash(right)) > limit:
                continue
            if not (re.search(r"다[.!…]?$", left.strip()) and re.search(r"다[.!…]?$", right.strip())):
                continue
            if PARATAXIS_LINK_RE.search(left + " " + right) or not EXPLICIT_SUBJECT_RE.search(right):
                continue
            context = content_tokens(left) | (content_tokens(sentences[i - 2]) if i >= 2 else set())
            b = content_tokens(right)
            shared = any(x.startswith(y) or y.startswith(x) for x in context for y in b)
            if context and b and not shared:
                parataxis.append({"pair": [left, right], "test": "'왜냐하면 / 그런데도' 연결 시험 필요"})
        _warn(gates, "false_parataxis", len(parataxis) <= th["false_parataxis_pairs_max"], len(parataxis),
              th["false_parataxis_pairs_max"], "'왜냐하면 / 그런데도' 연결 시험 필요", tag="CAL")

    allowed = {gid: reason for gid, reason in doc["allows"]
               if reason.strip() and (allowed_gates is None or gid in allowed_gates)}
    for gate in gates:
        if gate["status"] == "FAIL" and gate["id"] in allowed:
            gate.update(status="WARN", allowed_by=allowed[gate["id"]])
    allow_density = len(doc["allows"]) * 10000 / max(chars, 1)
    _hard(gates, "craft_allow_budget", allow_density <= th["craft_allow_per_10k_max"] or not doc["allows"],
          round(allow_density, 2), th["craft_allow_per_10k_max"], "craft-allow 선언 과다")

    report["metrics"].update({
        "mode": mode, "narration_nonspace_chars": chars, "sentence_count": len(sentences),
        "dialogue_lines": len(doc["dialogue"]), "filter_verbs": len(filter_hits), "filter_verbs_per_1k": filter_density,
        "filter_verb_hits": filter_hits, "emotion_labels": labels, "unanchored_emotion_nouns": unanchored,
        "cliche_repeats": len(cliche_hits), "cliche_hits": cliche_hits, "ending_3streak": len(streaks),
        "ending_streaks": streaks, "sentence_char_cv": cv, "cv_basis": cv_basis, "narration_sentence_cv": narration_cv,
        "narration_share": narration_share, "submerged_fact_leaks": len(leaks),
        "taboo_term_hits": len(taboo_hits), "adverbial_speech_tags_per_1k": density,
        "e1_exempt_long_sentences": sum(1 for s in sentences if len(s) > 100),
        "false_parataxis_pairs": parataxis, "craft_allow": [{"gate": g, "reason": r} for g, r in doc["allows"]],
        "strict_style": strict_style,
        "style_signals": sum(1 for g in gates if g["tag"] == "STYLE" and g["status"] in ("WARN", "FAIL")),
    })
    return finalize(report, strict)


def humanize_fiction_overlay(narration: str, sentences: list[str], chars: int) -> dict:
    """Fiction Exemption List v0 applied to narration only (dialogue stays humanize Do-NOT)."""
    w_slop = [name for name, pat in FICTION_SLOP_PATTERNS if re.search(pat, narration)]
    markers = {code: len(re.findall(pat, narration)) for code, pat in NON_EXEMPT_PATTERNS}
    c11 = len(C11_COMMA_RE.findall(narration))
    antithesis = len(ANTITHESIS_RE.findall(narration))
    markers.update({"C-11": c11 if c11 >= 2 else 0, "C-8": antithesis if antithesis >= 2 else 0, "W-slop": w_slop})
    short = [s for s in sentences if len(squash(s)) <= 15]
    max_run, run, prev = 0, 0, None
    for sentence in sentences:
        match = re.search(r"([가-힣]{1,3})[.!?…]?$", sentence.strip())
        end = match.group(1)[-2:] if match else None
        run = run + 1 if end and end == prev else (1 if end else 0)
        prev = end
        max_run = max(max_run, run)
    translationese = sum(len(re.findall(pat, narration)) for _, pat in TRANSLATIONESE_PATTERNS)
    return {
        "exempt": {"E-1": "skipped — fiction long-sentence rhythm is advised by sentence_char_cv",
                   "G-1/G-2/D-11": "skipped in narration", "D-13/D-14": "sensory narration exempt; evaluative sentences still flagged"},
        "non_exempt_markers": markers,
        "density_warn": {
            "E-2_max_same_ending_run": max_run,
            "E-4": round(len(short) / len(sentences), 3) if sentences else 0.0,
            "F-1": _per_1k(len(DEGREE_ADVERB_RE.findall(narration)), chars),
            "F-4": _per_1k(len(NOMINALIZATION_RE.findall(narration)), chars),
            "J-3": _per_1k(narration.count("—") + narration.count("--"), chars),
            "C-12": _per_1k(narration.count(","), chars),
        },
        "translationese_per_2k": round(translationese * 2000 / chars, 3) if chars else 0.0,
    }


OTHER_SPEAKER = "_unlisted"
POLITE_END_RE = re.compile(r"(?:요|니다|니까|세요|십시오|죠|지요|습니까)$")
PLAIN_END_RE = re.compile(r"(?:다|어|아|야|지|냐|니|라|자|네|군|걸|게|래|거든|잖아|마|해|봐|줘|나|고)$")
IMPERATIVE_END_RE = re.compile(r"(?:라|해라|거라|줘|세요|십시오|하게|마|자|가|와|둬)$")


def _utter_core(text: str) -> str:
    return re.sub(r"[\s.!?…~\-—\"'“”‘’]+$", "", nfc(text))


def utterance_features(text: str) -> list[float]:
    core = _utter_core(text)
    words = [w for w in nfc(text).split() if w]
    syllables = len(re.findall(r"[가-힣]", text))
    polite = 1.0 if POLITE_END_RE.search(core) else 0.0
    plain = 0.0 if polite else (1.0 if PLAIN_END_RE.search(core) else 0.0)
    question = 1.0 if ("?" in text[-3:] or re.search(r"(?:냐|까|니)$", core)) else 0.0
    imperative = 0.0 if question else (1.0 if IMPERATIVE_END_RE.search(core) else 0.0)
    ellipsis = float(len(re.findall(r"…|\.\.\.|—|--|~", text)))
    word_len = statistics.mean(len(w) for w in words) if words else 0.0
    return [float(syllables), round(word_len, 3), polite, plain, question, imperative, ellipsis]


FEATURE_NAMES = ("mean_syllables", "mean_word_len", "polite_ratio", "plain_ratio", "question_ratio",
                 "imperative_ratio", "ellipsis_dash_ratio")


def _bigrams(text: str) -> Counter:
    core = "^" + squash(text) + "$"
    return Counter(core[i:i + 2] for i in range(len(core) - 1))


VOICE_WEIGHTS = {"ending": 0.5, "style": 0.3, "lexical": 0.2}


def _endings(text: str) -> Counter:
    """Sentence-final ending profile (last one/two syllables + mark) — the strongest Korean voice signal."""
    grams = Counter()
    for piece in re.split(r"(?<=[.!?…])\s+", nfc(text).strip()):
        core = _utter_core(piece)
        mark = "?" if "?" in piece[-3:] else ("…" if re.search(r"…|\.\.\.", piece[-4:]) else ".")
        if core:
            grams[core[-1:] + mark] += 1
            grams[core[-2:]] += 1
    return grams


def _cosine(a: Counter, b: Counter) -> float:
    dot = sum(v * b.get(k, 0) for k, v in a.items())
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if na and nb else 0.0


def _js_distance(p: Counter, q: Counter) -> float:
    keys = set(p) | set(q)
    sp, sq = sum(p.values()) or 1, sum(q.values()) or 1
    js = 0.0
    for key in keys:
        a, b = p.get(key, 0) / sp, q.get(key, 0) / sq
        m = (a + b) / 2
        if a:
            js += 0.5 * a * math.log2(a / m)
        if b:
            js += 0.5 * b * math.log2(b / m)
    return round(math.sqrt(max(js, 0.0)), 4)


def extract_attributed_utterances(text: str, speakers: dict[str, list[str]] | None = None) -> list[dict]:
    """Attribute quoted utterances with Korean dialogue conventions.

    Order: explicit speaker line (`**이름** |`, `이름:`) → speech tag on the same or next narration line
    (`이름이 …말했다`) → consecutive quote lines alternate between the two latest speakers →
    first subject (`이름은/이/가`) of the narration line just before the quote.
    """
    speakers = speakers or {}
    alias_to_name = {alias: name for name, aliases in speakers.items() for alias in aliases}
    aliases = sorted(alias_to_name, key=len, reverse=True)
    body = HTML_COMMENT_RE.sub("", CODE_FENCE_RE.sub("\n", nfc(text)))
    lines = [line.strip() for line in body.splitlines()]

    def first_subject(narration: str) -> str | None:
        hits = []
        for alias in aliases:
            found = re.search(re.escape(alias) + r"(?:은|는|이|가|께서)(?![가-힣])", narration)
            if found:
                hits.append((found.start(), alias_to_name[alias]))
        if not aliases:
            found = re.search(r"(?<![가-힣])([가-힣]{2,3})(?:은|는|이|가)\s", narration)
            if found:
                hits.append((found.start(), found.group(1)))
        return min(hits)[1] if hits else None

    def speech_tag(narration: str) -> str | None:
        for alias in aliases:
            if re.search(re.escape(alias) + r"(?:은|는|이|가|께서)[^.!?\"“]{0,24}" + SPEECH_VERBS, narration):
                return alias_to_name[alias]
        found = re.search(r"(?<![가-힣])([가-힣]{1,4})(?:은|는|이|가)[^.!?\"“]{0,24}" + SPEECH_VERBS, narration)
        if found:
            return found.group(1) if not aliases else OTHER_SPEAKER
        return None

    def last_subject_in(narration: str) -> str | None:
        for sentence in reversed(SENT_SPLIT_RE.split(narration)):
            found = first_subject(sentence)
            if found:
                return found
        return None

    results: list[dict] = []
    recent: list[str] = []
    seen_subjects: list[str] = []
    last_subject: str | None = None
    prev_was_quote = False

    def note_subject(name: str | None) -> None:
        if name:
            seen_subjects[:] = [s for s in seen_subjects if s != name] + [name]

    for index, line in enumerate(lines):
        if not line or line.startswith(("#", "|", ">")):
            continue
        explicit = SPEAKER_LINE_RE.match(line) or (SCRIPT_LINE_RE.match(line) if not QUOTE_RE.match(line) else None)
        if explicit:
            name = alias_to_name.get(explicit.group(1).strip(), explicit.group(1).strip())
            utterance = explicit.group(2).strip().strip(QUOTE_CHARS).strip()
            if utterance:
                results.append({"speaker": name, "text": utterance})
                recent = [r for r in recent if r != name] + [name]
            prev_was_quote = True
            continue
        quotes = list(QUOTE_RE.finditer(line))
        narration = QUOTE_RE.sub(" ", line)
        if not quotes:
            for sentence in SENT_SPLIT_RE.split(line):
                note_subject(first_subject(sentence))
            last_subject = last_subject_in(line) or last_subject
            prev_was_quote = False
            continue
        following = next((l for l in lines[index + 1:] if l), "")
        next_tag = speech_tag(following) if following and not QUOTE_RE.match(following) else None
        speaker = speech_tag(narration) or (next_tag if QUOTE_RE.match(line) else None)
        if speaker is None and prev_was_quote and recent:
            other = recent[-2] if len(recent) >= 2 else next((s for s in reversed(seen_subjects) if s != recent[-1]), None)
            if other is None and len(speakers) == 2:
                other = next(name for name in speakers if name != recent[-1])
            speaker = other
        if speaker is None:
            speaker = last_subject_in(narration) or last_subject
        if speaker is None:
            prev_was_quote = True
            continue
        for quote in quotes:
            utterance = quote.group(0)[1:-1].strip()
            if utterance and speaker != OTHER_SPEAKER:
                results.append({"speaker": speaker, "text": utterance})
        if speaker == OTHER_SPEAKER:
            prev_was_quote = False
            continue
        recent = [r for r in recent if r != speaker] + [speaker]
        note_subject(speaker)
        last_subject = last_subject_in(narration) or last_subject
        prev_was_quote = True
    return results


def analyze_dialogue(text: str, speakers: dict[str, list[str]] | None = None, thresholds: dict | None = None,
                     label: str = "dialogue", strict: bool = False, utterances: list[dict] | None = None) -> dict:
    th = merge_thresholds(thresholds)
    report = _new_report("dialogue", label)
    gates = report["gates"]
    items = utterances if utterances is not None else extract_attributed_utterances(text, speakers)
    by_speaker: dict[str, list[str]] = {}
    for item in items:
        by_speaker.setdefault(item["speaker"], []).append(item["text"])
    features = {sp: [utterance_features(u) for u in lines] for sp, lines in by_speaker.items()}
    all_vectors = [v for vs in features.values() for v in vs]
    dims = len(FEATURE_NAMES)
    means = [statistics.mean(v[d] for v in all_vectors) if all_vectors else 0.0 for d in range(dims)]
    stds = [statistics.pstdev([v[d] for v in all_vectors]) if len(all_vectors) > 1 else 0.0 for d in range(dims)]

    def z(vec: list[float]) -> list[float]:
        return [(vec[d] - means[d]) / stds[d] if stds[d] else 0.0 for d in range(dims)]

    profiles = {}
    tokens_by_speaker = {sp: Counter(w for u in lines for w in re.findall(r"[가-힣A-Za-z0-9]{2,}", u))
                         for sp, lines in by_speaker.items()}
    for sp, vectors in features.items():
        others = Counter()
        for other, counts in tokens_by_speaker.items():
            if other != sp:
                others.update(counts)
        own = tokens_by_speaker[sp]
        unique = sum(c for w, c in own.items() if w not in others)
        profiles[sp] = {
            "lines": len(vectors),
            **{name: round(statistics.mean(v[i] for v in vectors), 3) for i, name in enumerate(FEATURE_NAMES)},
            "lexical_uniqueness": round(unique / max(sum(own.values()), 1), 3),
        }
    eligible = [sp for sp, lines in by_speaker.items() if len(lines) >= th["voice_min_lines_per_speaker"]]
    pairwise = []
    endings = {sp: Counter(_utter_core(u)[-2:] for u in lines) for sp, lines in by_speaker.items()}
    for i, a in enumerate(eligible):
        for b in eligible[i + 1:]:
            za = [statistics.mean(col) for col in zip(*(z(v) for v in features[a]))]
            zb = [statistics.mean(col) for col in zip(*(z(v) for v in features[b]))]
            ba = sum((_bigrams(u) for u in by_speaker[a]), Counter())
            bb = sum((_bigrams(u) for u in by_speaker[b]), Counter())
            pairwise.append({"pair": [a, b], "euclidean_style": round(math.dist(za, zb), 3),
                             "cosine_distance_bigram": round(1 - _cosine(ba, bb), 3),
                             "ending_js_distance": _js_distance(endings[a], endings[b])})
    correct = total = 0
    confusion = []
    if len(eligible) >= 2:
        bigram_cache = {sp: [_bigrams(u) for u in by_speaker[sp]] for sp in eligible}
        ending_cache = {sp: [_endings(u) for u in by_speaker[sp]] for sp in eligible}
        for sp in eligible:
            for idx, utterance in enumerate(by_speaker[sp]):
                u_vec, u_bi, u_end = z(features[sp][idx]), bigram_cache[sp][idx], ending_cache[sp][idx]
                best, best_score = None, -math.inf
                for cand in eligible:
                    pool = [k for k in range(len(by_speaker[cand])) if not (cand == sp and k == idx)]
                    if not pool:
                        continue
                    centroid_bi = sum((bigram_cache[cand][k] for k in pool), Counter())
                    centroid_end = sum((ending_cache[cand][k] for k in pool), Counter())
                    centroid_style = [statistics.mean(z(features[cand][k])[d] for k in pool) for d in range(dims)]
                    style_sim = 1 / (1 + math.dist(u_vec, centroid_style) / math.sqrt(dims))
                    score = (VOICE_WEIGHTS["ending"] * _cosine(u_end, centroid_end) + VOICE_WEIGHTS["style"] * style_sim
                             + VOICE_WEIGHTS["lexical"] * _cosine(u_bi, centroid_bi))
                    if score > best_score:
                        best, best_score = cand, score
                total += 1
                correct += best == sp
                if best != sp:
                    confusion.append({"speaker": sp, "predicted": best, "text": utterance[:40]})
        accuracy = round(correct / total, 4) if total else 0.0
        _warn(gates, "voice_attribution_accuracy", accuracy >= th["voice_attribution_min"], accuracy,
              th["voice_attribution_min"], f"블라인드 귀속 {correct}/{total}", tag="ADVISOR")
        js_low = [p for p in pairwise if p["ending_js_distance"] < th["ending_js_distance_min"]]
        _warn(gates, "ending_js_distance", not js_low, min((p["ending_js_distance"] for p in pairwise), default=None),
              th["ending_js_distance_min"], "종결어미 분포가 가까운 화자 쌍: " + ", ".join("/".join(p["pair"]) for p in js_low))
    else:
        accuracy = None
        _gate(gates, "voice_attribution_accuracy", "SKIP", None, th["voice_attribution_min"], "ADVISOR",
              f"{th['voice_min_lines_per_speaker']}줄 이상 화자 {len(eligible)}명")
    report["metrics"].update({
        "speakers": profiles, "eligible_speakers": eligible, "pairwise": pairwise,
        "attribution_accuracy": accuracy, "attribution_correct": correct, "attribution_total": total,
        "misattributed": confusion[:20], "utterances": len(items),
    })
    return finalize(report, strict)


def _center(obj: dict) -> list[float]:
    lo, hi = obj["bbox_world_min"], obj["bbox_world_max"]
    return [(a + b) / 2 for a, b in zip(lo, hi)]


def _aabb_distance(a: dict, b: dict) -> float:
    gaps = [max(0.0, a["bbox_world_min"][i] - b["bbox_world_max"][i], b["bbox_world_min"][i] - a["bbox_world_max"][i])
            for i in range(3)]
    return math.sqrt(sum(g * g for g in gaps))


def _segment_hits_box(p0: list[float], p1: list[float], box: dict) -> bool:
    t0, t1 = 0.0, 1.0
    for i in range(3):
        d = p1[i] - p0[i]
        lo, hi = box["bbox_world_min"][i], box["bbox_world_max"][i]
        if abs(d) < 1e-12:
            if p0[i] < lo or p0[i] > hi:
                return False
            continue
        ta, tb = (lo - p0[i]) / d, (hi - p0[i]) / d
        t0, t1 = max(t0, min(ta, tb)), min(t1, max(ta, tb))
        if t0 > t1:
            return False
    return True


def load_layouts(layout_dir: str | None, layout_files: list[str] | None, location_ids: set[str]) -> dict[str, dict]:
    layouts: dict[str, dict] = {}
    for path in layout_files or []:
        data = load_json(path)
        layouts[str(data.get("location_id"))] = data
    if layout_dir:
        base = Path(layout_dir)
        for loc in location_ids:
            for candidate in (base / loc / "layout.json", base / f"{loc}.json"):
                if loc not in layouts and candidate.is_file():
                    layouts[loc] = load_json(candidate)
    return layouts


def check_stage(scene: dict, layout: dict | None, th: dict) -> list[str]:
    sid = scene.get("id")
    loc = scene.get("location_id")
    if layout is None:
        return [f"{sid}: stage/{loc}/layout.json 없음"]
    problems = []
    if layout.get("location_id") != loc:
        problems.append(f"{sid}: layout.location_id {layout.get('location_id')!r} ≠ {loc!r}")
    objects = {o.get("object_id"): o for o in _as_list(layout.get("objects")) if isinstance(o, dict)}
    referenced = [*_as_list(scene.get("props_used")), *_as_list(scene.get("props_in_reach")),
                  *_as_list(scene.get("exit_vectors"))]
    referenced += [end for line in _as_list(scene.get("sightlines")) for end in _as_list(line)]
    if scene.get("pov_anchor"):
        referenced.append(scene["pov_anchor"])
    for object_id in dict.fromkeys(referenced):
        if object_id not in objects:
            problems.append(f"{sid}: 무대에 없는 소품/앵커 {object_id!r} (순간이동)")
    for object_id in _as_list(scene.get("exit_vectors")):
        if object_id in objects and objects[object_id].get("semantic_class") not in EXIT_CLASSES:
            problems.append(f"{sid}: 출구 벡터 {object_id!r}의 semantic_class가 출구가 아님")
    anchor = objects.get(scene.get("pov_anchor"))
    if anchor:
        for object_id in _as_list(scene.get("props_in_reach")):
            if object_id in objects:
                distance = _aabb_distance(anchor, objects[object_id])
                if distance > th["reach_max_m"]:
                    problems.append(f"{sid}: {object_id!r}가 손 닿는 거리 밖 ({distance:.2f}m > {th['reach_max_m']}m)")
    for line in _as_list(scene.get("sightlines")):
        ends = _as_list(line)
        if len(ends) != 2 or any(e not in objects for e in ends):
            continue
        p0, p1 = _center(objects[ends[0]]), _center(objects[ends[1]])
        for object_id, obj in objects.items():
            if object_id in ends or not obj.get("blocks_sightline"):
                continue
            if _segment_hits_box(p0, p1, obj):
                problems.append(f"{sid}: 시선 {ends[0]}→{ends[1]}이 {object_id}에 막힘")
    return problems


def _beats(scene: dict) -> dict:
    beats = scene.get("beats") if isinstance(scene.get("beats"), dict) else {}
    return {BEAT_ALIASES[k]: v for k, v in beats.items() if k in BEAT_ALIASES and str(v).strip()}


def _quiet_transition_scenes(scenes: list[dict], th: dict) -> tuple[set[int], list[str]]:
    """Indexes of scenes that earn the quiet_transition valve, plus valve misuse messages.

    A scene earns it only when it declares beat_kind=quiet_transition, links from the previous scene with
    therefore|but and keeps submerged_facts_min. The work-level budget (one per quiet_transition_every_n_scenes)
    and non-adjacency are reported separately and keep the valve gate HARD.
    """
    declared, earned, problems = [], set(), []
    for i, scene in enumerate(scenes):
        if "beat_kind" not in scene:
            continue
        sid, kind = scene.get("id"), scene.get("beat_kind")
        if kind not in BEAT_KINDS:
            problems.append(f"{sid}: 알 수 없는 beat_kind {kind!r} (허용: {', '.join(BEAT_KINDS)})")
            continue
        declared.append(i)
        link = scene.get("causal_link_from_prev", scene.get("connector_from_prev"))
        facts = len(_as_list(scene.get("submerged_facts")))
        if link not in CAUSAL_LINKS:
            problems.append(f"{sid}: quiet_transition은 causal_link_from_prev therefore|but 필요 ({link!r})")
        elif facts < th["submerged_facts_min"]:
            problems.append(f"{sid}: quiet_transition은 submerged_facts {facts} < {th['submerged_facts_min']}")
        else:
            earned.add(i)
    allowed = len(scenes) // max(1, int(th["quiet_transition_every_n_scenes"]))
    if len(declared) > allowed:
        problems.append(f"quiet_transition {len(declared)}개: 장면 {len(scenes)}개에 허용 {allowed}개")
    adjacent = [f"{scenes[a].get('id')}·{scenes[b].get('id')}" for a, b in zip(declared, declared[1:]) if b - a == 1]
    if adjacent:
        problems.append("quiet_transition 인접: " + ", ".join(adjacent))
    return earned, problems


CARD_STAGES = ("outline", "locked")
VALID_CARD_MODES = ("novel", "crack_compile", "dual", "crack_direct")
OUTLINE_NOTE = " (outline 단계 WARN — 초고 전 --stage locked에서 HARD)"


def _check_present_cast_types(scenes: list[dict]) -> list[str]:
    problems: list[str] = []
    for scene in scenes:
        if "present_cast" not in scene:
            continue
        pc = scene["present_cast"]
        if not isinstance(pc, list) or any(not isinstance(item, str) or not item.strip() for item in pc):
            problems.append(f"{scene.get('id')}: present_cast는 비어 있지 않은 문자열 배열이어야 함")
    return problems


def _check_interlocking_order(scenes: list[dict]) -> tuple[bool, list[str]]:
    has_interlocking = any(
        any(key in s for key in ("interlocking_trigger", "resolution_trigger", "inciting_event"))
        for s in scenes
    )
    if not has_interlocking:
        return False, []
    problems: list[str] = []
    for scene in scenes:
        sid = scene.get("id")
        for key in ("interlocking_trigger", "resolution_trigger", "inciting_event"):
            if key in scene and scene[key] is not None:
                if not isinstance(scene[key], str) or not scene[key].strip():
                    problems.append(f"{sid}: {key}는 비어 있지 않은 문자열이어야 함")
    for idx in range(len(scenes) - 1):
        cur, nxt = scenes[idx], scenes[idx + 1]
        res = cur.get("resolution_trigger")
        trg = nxt.get("inciting_event") if nxt.get("inciting_event") is not None else nxt.get("interlocking_trigger")
        if isinstance(res, str) and res.strip() and isinstance(trg, str) and trg.strip():
            rq, tq = squash(res), squash(trg)
            connected = rq == tq or (len(rq) >= 2 and rq in tq) or (len(tq) >= 2 and tq in rq)
            if not connected:
                problems.append(f"{cur.get('id')}→{nxt.get('id')}: resolution_trigger {res!r}와 다음 트리거 {trg!r} 단절")
    return True, problems


def lint_cards(cards: dict, layouts: dict[str, dict] | None = None, thresholds: dict | None = None,
               label: str = "scene_cards", strict: bool = False, layout_checked: bool = False,
               stage_locations: set | None = None, stage: str = "locked", genre_profile: str | None = None) -> dict:
    """stage_locations limits the stage gate to those locations (explicit --layout files); None checks all.

    stage="outline" (brainstorming before the first draft) demotes the two exploration gates — an unfinished
    controlling_idea and scenes with fewer than conflicts_min conflicts — to WARN. Every other gate stays HARD.
    genre_profile (Tier 2) sets conflicts / four-corner floors, the everyday-goal license and the quiet-transition
    budget: genre_profile argument > cards["genre_profile"] > default_profile. Work thresholds override the genre.
    """
    if stage not in CARD_STAGES:
        raise ValueError(f"stage는 {'/'.join(CARD_STAGES)} 중 하나입니다.")
    genre, overlay = resolve_genre(cards, genre_profile)
    th = merge_thresholds({**overlay, **(thresholds or {})})
    report = _new_report("cards", label)
    gates = report["gates"]
    scenes = cards_scenes(cards)
    ids = [s.get("id") for s in scenes]
    if not scenes or len(set(ids)) != len(ids) or any(not i for i in ids):
        raise ValueError("scene_cards.scenes: 비어 있거나 id 누락·중복.")
    index = {sid: i for i, sid in enumerate(ids)}
    mode = cards.get("mode", "dual")
    if mode not in VALID_CARD_MODES:
        raise ValueError(f"알 수 없는 mode {mode!r} (허용: {', '.join(VALID_CARD_MODES)})")
    outline = stage == "outline"

    if mode == "crack_direct":
        cast_problems = _check_present_cast_types(scenes)
        if any("present_cast" in s for s in scenes):
            _hard(gates, "M4.present_cast_types", not cast_problems, len(cast_problems),
                  "present_cast: list[str]", "; ".join(cast_problems))
        has_interlock, interlock_problems = _check_interlocking_order(scenes)
        if has_interlock:
            _hard(gates, "M2.interlocking_order", not interlock_problems, len(interlock_problems),
                  "resolution_trigger → next inciting_event", "; ".join(interlock_problems[:6]))

        located = [s for s in scenes if s.get("location_id")]
        if stage_locations is not None:
            report["metrics"]["stage_unchecked_scenes"] = [s.get("id") for s in located if s.get("location_id") not in stage_locations]
            located = [s for s in located if s.get("location_id") in stage_locations]
        if layout_checked and located:
            stage_problems = [p for s in located for p in check_stage(s, (layouts or {}).get(s.get("location_id")), th)]
            _hard(gates, "M3.stage_continuity", not stage_problems, len(stage_problems), "layout.json 소품·거리·시선 일치",
                  "; ".join(stage_problems[:6]))

        report["metrics"].update({"scenes": len(scenes), "mode": mode, "stage": stage, "genre_profile": genre,
                                  "corners": 0, "attack_vectors": [], "reread_targets": [],
                                  "located_scenes": len(located)})
        return finalize(report, strict)

    idea = cards.get("controlling_idea")
    idea_ok = (isinstance(idea, dict) and all(str(idea.get(k, "")).strip() for k in ("value_shift", "because", "final_choice"))) \
        or (isinstance(idea, str) and "왜냐하면" in idea)
    if outline:
        _warn(gates, "M1.controlling_idea", bool(idea_ok), bool(idea_ok), "[가치 변동] ← 왜냐하면 ← [최종 선택]",
              "통제 관념 미완" + OUTLINE_NOTE, tag="OUTLINE")
    else:
        _hard(gates, "M1.controlling_idea", bool(idea_ok), bool(idea_ok), "[가치 변동] ← 왜냐하면 ← [최종 선택]", "통제 관념 누락")
    core, mutable = _as_list(cards.get("immutable_core_values")), _as_list(cards.get("mutable_arc_axes"))
    core_ok = bool(core) and bool(mutable) and not (set(core) & set(mutable))
    _hard(gates, "M1.core_vs_mutable", core_ok, {"immutable": len(core), "mutable": len(mutable)}, ">=1 each, disjoint",
          "불변 핵심 가치/가변 축 누락 또는 중복")
    hero = cards.get("protagonist") if isinstance(cards.get("protagonist"), dict) else {}
    weakness = hero.get("weakness") if isinstance(hero.get("weakness"), dict) else {}
    hero_missing = [k for k in ("psych", "moral") if not str(weakness.get(k, "")).strip()]
    hero_missing += [k for k in ("need", "desire") if not str(hero.get(k, "")).strip()]
    _hard(gates, "M1.deficiency_web", not hero_missing, hero_missing, "weakness.psych/moral + need + desire",
          f"주인공 결함망 누락: {', '.join(hero_missing)}")
    corners = [c for c in _as_list(cards.get("corners")) if isinstance(c, dict)]
    vectors = [c.get("attack_vector") for c in corners]
    active = sorted({v for v in vectors if v in ATTACK_VECTORS})
    missing_vectors = [v for v in ATTACK_VECTORS if v not in vectors]
    vector_floor, vector_target = int(th["four_corner_min_vectors"]), int(th["four_corner_warn_min_vectors"])
    _warn(gates, "M1.four_corner_coverage", len(active) >= vector_floor, active, f">={vector_floor} of {'/'.join(ATTACK_VECTORS)}",
          f"공격 벡터 {len(active)}종 < {vector_floor} ({genre}), 누락: {', '.join(missing_vectors)}", tag="ADVISOR")
    if vector_target > vector_floor:
        _warn(gates, "M1.four_corner_target", len(active) >= vector_target, len(active), f">={vector_target} ({genre})",
              f"공격 벡터 {len(active)}종 — {genre} 목표 {vector_target}종, 비어 있는 벡터: {', '.join(missing_vectors)}",
              tag="GENRE")
    corner_problems = []
    for corner in corners:
        refs = _as_list(corner.get("pressure_scenes"))
        if len(refs) < th["corner_pressure_scenes_min"] or any(r not in index for r in refs):
            corner_problems.append(f"{corner.get('id')}: pressure_scenes {refs}")
        if not str(corner.get("value", "")).strip():
            corner_problems.append(f"{corner.get('id')}: value(정합 가치) 없음")
    for half, acts in (("기·승", {"기", "승"}), ("전·결", {"전", "결"})):
        used = [c.get("attack_vector") for c in corners
                if any(scenes[index[r]].get("act") in acts for r in _as_list(c.get("pressure_scenes")) if r in index)]
        dupes = [v for v, n in Counter(used).items() if n > 1]
        if dupes:
            corner_problems.append(f"{half}: 동일 공격 벡터 중복 {dupes}")
    _warn(gates, "M1.corner_pressure", not corner_problems, len(corner_problems), "pressure>=2, disjoint vectors per half",
          "; ".join(corner_problems), tag="ADVISOR")

    acts = [s.get("act") for s in scenes]
    act_problems = [f"{s.get('id')}: act {s.get('act')!r}" for s in scenes if s.get("act") not in ACTS]
    if len(scenes) >= 4:
        act_problems += [f"작품 단위 {a} 누락" for a in ACTS if a not in acts]
        order = [ACTS.index(a) for a in acts if a in ACTS]
        if order != sorted(order):
            act_problems.append("기·승·전·결 순서 역행")
    for scene in scenes:
        if "scene" in str(scene.get("kind", "scene")):
            missing = [a for a in ACTS if a not in _beats(scene)]
            if missing:
                act_problems.append(f"{scene.get('id')}: 장면 단위 beats 누락 {missing}")
    _warn(gates, "M2.fractal_gisungjeongyeol", not act_problems, len(act_problems), "work+scene 4상", "; ".join(act_problems[:6]),
          tag="ADVISOR")

    turn_problems, reread_targets = [], set()
    for scene in scenes:
        if scene.get("act") != "전" and not scene.get("turning_point"):
            continue
        target = scene.get("reread_changed_scene_id")
        tp = scene.get("turning_point")
        target_scene, _, beat = str(target or "").partition(".")
        valid_target = (target_scene in index and index[target_scene] < index[scene["id"]]) or \
            (target_scene == scene["id"] and beat in ("기", "승"))
        if tp not in TURNING_POINTS or not valid_target:
            turn_problems.append(f"{scene.get('id')}: turning_point={tp!r}, reread={target!r}")
        else:
            reread_targets.add(target)
    has_turn = any(s.get("turning_point") in TURNING_POINTS for s in scenes)
    _hard(gates, "M2.jeon_reread_and_leverage", has_turn and not turn_problems, sorted(reread_targets),
          "전: revelation|action_twist + 앞선 장면/비트 재독", "; ".join(turn_problems) or "전환점 장면 없음")
    if len(scenes) >= 8:
        _warn(gates, "M2.reread_items_per_arc", len(reread_targets) >= 2, len(reread_targets), 2, "호 단위 재독 항목 부족")

    causal_problems, streak = [], 0
    for i, scene in enumerate(scenes):
        link = scene.get("causal_link_from_prev", scene.get("connector_from_prev"))
        if i == 0 and link is None:
            continue
        if link not in CAUSAL_LINKS:
            causal_problems.append(f"{scene.get('id')}: {link!r}")
        streak = streak + 1 if link == "therefore" else 0
        if streak > th["therefore_streak_max"]:
            causal_problems.append(f"{scene.get('id')}: therefore {streak}연속 (마찰 없는 계획)")
    _hard(gates, "M2.therefore_but", not causal_problems, len(causal_problems), "therefore|but, and_then=0",
          "; ".join(causal_problems))

    chapters = [c for c in _as_list(cards.get("chapters")) if isinstance(c, dict)]
    if len(chapters) >= 3:
        signatures = []
        for chapter in chapters:
            members = [scenes[index[s]] for s in _as_list(chapter.get("scene_ids")) if s in index]
            signatures.append(tuple((m.get("act"), m.get("kind"), m.get("disaster")) for m in members))
        same = len(set(signatures)) == 1
        _hard(gates, "M2.chapter_pacing_variation", not same, len(set(signatures)), ">1 distinct chapter formula",
              "모든 챕터가 동일 페이싱 공식")
        no_hook = [c.get("id") for c in chapters if c.get("char_budget") and not c.get("hook_reserve_chars")]
        _warn(gates, "M2.episode_hook_budget", not no_hook, no_hook, "hook_reserve_chars 선배정", "화말 훅 예산 미배정")

    quiet, quiet_problems = _quiet_transition_scenes(scenes, th)
    scene_problems, sequel_problems, blacklist, plain_no, thin_conflicts, below_target = [], [], [], 0, [], []
    final_id = next((s.get("id") for s in scenes if s.get("climax")), ids[-1])
    for i, scene in enumerate(scenes):
        sid, kind = scene.get("id"), str(scene.get("kind", "scene"))
        if "scene" in kind:
            conflicts = [c for c in _as_list(scene.get("conflicts", scene.get("opposition"))) if str(c).strip()]
            floor = min(th["quiet_transition_conflicts_min"], th["conflicts_min"]) if i in quiet else th["conflicts_min"]
            if len(conflicts) < floor:
                (thin_conflicts if outline else scene_problems).append(f"{sid}: conflicts {len(conflicts)} < {floor}")
            elif i not in quiet and len(conflicts) < th["conflicts_warn_min"]:
                below_target.append(f"{sid}: conflicts {len(conflicts)} < {th['conflicts_warn_min']}")
            disaster = scene.get("disaster")
            allowed = DISASTERS_NONFINAL | ({"yes"} if sid == final_id else set())
            if disaster not in allowed:
                scene_problems.append(f"{sid}: disaster {disaster!r} (비최종 plain yes 금지)")
            plain_no = plain_no + 1 if disaster == "no" else 0
            if plain_no >= 2:
                scene_problems.append(f"{sid}: plain no 2연속(평탄)")
            if not str(scene.get("goal", "")).strip():
                scene_problems.append(f"{sid}: goal 없음")
            elif GOAL_BLACKLIST_RE.search(str(scene.get("goal"))):
                deep = len(_as_list(scene.get("submerged_facts"))) >= th["submerged_facts_min"]
                licensed = i in quiet or (deep and not th["forbid_everyday_surface_goal"])
                if not licensed:
                    blacklist.append(sid)
        if "sequel" in kind:
            sequel = scene.get("sequel") if isinstance(scene.get("sequel"), dict) else {}
            dilemma = [d for d in _as_list(sequel.get("dilemma")) if str(d).strip()]
            if not str(sequel.get("reaction", sequel.get("reaction_somatic", ""))).strip() or len(dilemma) < 2 \
                    or not str(sequel.get("decision", "")).strip():
                sequel_problems.append(f"{sid}: reaction/dilemma>=2/decision")
    _hard(gates, "M3.scene_goal_conflict_disaster", not scene_problems, len(scene_problems),
          f"conflicts>={th['conflicts_min']} ({genre}; quiet_transition {th['quiet_transition_conflicts_min']}), no clean yes",
          "; ".join(scene_problems[:6]))
    if outline:
        _warn(gates, "M3.conflicts_min", not thin_conflicts, len(thin_conflicts), f">={th['conflicts_min']}/scene",
              "; ".join(thin_conflicts[:6]) + OUTLINE_NOTE, tag="OUTLINE")
    if th["conflicts_warn_min"] > th["conflicts_min"]:
        _warn(gates, "M3.conflicts_target", not below_target, len(below_target), f">={th['conflicts_warn_min']} ({genre})",
              "; ".join(below_target[:6]), tag="GENRE")
    _hard(gates, "M3.sequel_reaction_dilemma_decision", not sequel_problems, len(sequel_problems), "R→D→D",
          "; ".join(sequel_problems))
    license_rule = ("quiet_transition일 때만" if th["forbid_everyday_surface_goal"]
                    else f"submerged_facts>={th['submerged_facts_min']} 또는 quiet_transition일 때")
    _hard(gates, "M3.smalltalk_goal_license", not blacklist, blacklist, f"일상 goal은 {license_rule} ({genre})",
          f"일상 goal 허가 없음({genre}): " + ", ".join(blacklist))
    if any("beat_kind" in s for s in scenes):
        _hard(gates, "M3.quiet_transition_valve", not quiet_problems, [scenes[i].get("id") for i in sorted(quiet)],
              f"<=1/{th['quiet_transition_every_n_scenes']} scenes, 비인접, therefore|but, "
              f"submerged_facts>={th['submerged_facts_min']}", "; ".join(quiet_problems))

    located = [s for s in scenes if s.get("location_id")]
    if stage_locations is not None:
        report["metrics"]["stage_unchecked_scenes"] = [s.get("id") for s in located if s.get("location_id") not in stage_locations]
        located = [s for s in located if s.get("location_id") in stage_locations]
    if layout_checked:
        stage_problems = [p for s in located for p in check_stage(s, (layouts or {}).get(s.get("location_id")), th)]
        _hard(gates, "M3.stage_continuity", not stage_problems, len(stage_problems), "layout.json 소품·거리·시선 일치",
              "; ".join(stage_problems[:6]))
    else:
        _gate(gates, "M3.stage_continuity", "SKIP", len(located), "--layout-dir/--layout", "HARD", "무대 레이아웃 미지정")

    submerged = [f"{s.get('id')}: {len(_as_list(s.get('submerged_facts')))}" for s in scenes
                 if "scene" in str(s.get("kind", "scene")) and len(_as_list(s.get("submerged_facts"))) < th["submerged_facts_min"]]
    _hard(gates, "M4.submerged_facts", not submerged, len(submerged), f">={th['submerged_facts_min']}/scene",
          "; ".join(submerged))
    tactic_short = []
    for scene in scenes:
        tactics = (scene.get("dialogue") or {}).get("tactics") if isinstance(scene.get("dialogue"), dict) else None
        if isinstance(tactics, dict):
            tactic_short += [f"{scene.get('id')}:{sp}" for sp, ts in tactics.items() if len(set(_as_list(ts))) < 2]
    _warn(gates, "M4.tactics_per_speaker", not tactic_short, tactic_short, ">=2 tactics/speaker/scene", "전술 다양성 부족")

    polarity, closes = [], []
    for scene in scenes:
        value = scene.get("value")
        if isinstance(value, dict) and value.get("open") and value.get("close"):
            if value["open"] == value["close"] and value["close"] not in ("+/-", "-/+"):
                polarity.append(f"{scene.get('id')}: 극성 전환 없음")
            closes.append(value["close"])
    for i in range(2, len(closes)):
        if closes[i] == closes[i - 1] == closes[i - 2]:
            polarity.append(f"같은 close 부호 3연속({closes[i]})")
            break
    if any(isinstance(s.get("value"), dict) for s in scenes):
        _hard(gates, "M2.value_polarity_shift", not polarity, len(polarity), "open≠close, 3연속 금지", "; ".join(polarity))
    promise_problems = []
    for promise in _as_list(cards.get("promises")):
        if isinstance(promise, dict) and (not promise.get("payoff_type") or not _as_list(promise.get("progress"))):
            promise_problems.append(str(promise.get("id")))
    if cards.get("promises"):
        _hard(gates, "M2.promise_ledger", not promise_problems, promise_problems, "payoff|carry + progress>=1",
              "약속 미보상·무진전: " + ", ".join(promise_problems))
    if any("present_cast" in s for s in scenes):
        cast_problems = _check_present_cast_types(scenes)
        _hard(gates, "M4.present_cast_types", not cast_problems, len(cast_problems),
              "present_cast: list[str]", "; ".join(cast_problems))
    if mode in ("crack_compile", "dual"):
        packets = [s.get("id") for s in scenes if "scene" in str(s.get("kind", "scene"))
                   and not all(str((s.get("pressure_packet") or {}).get(k, "")).strip() for k in ("if_stall", "if_leave"))]
        _warn(gates, "M7.pressure_packet_stall_leave", not packets, packets, "if_stall + if_leave", "이탈·관망 압력 패킷 누락",
              tag="HARD-candidate")
    report["metrics"].update({"scenes": len(scenes), "mode": mode, "stage": stage, "genre_profile": genre,
                              "corners": len(corners), "attack_vectors": active,
                              "reread_targets": sorted(reread_targets), "located_scenes": len(located)})
    return finalize(report, strict)


def ledger_survival(tokens: list[str], before: str, after: str) -> dict:
    b, a = squash(before), squash(after)
    present = [t for t in tokens if squash(t) and squash(t) in b]
    survived = [t for t in present if squash(t) in a]
    missing = [t for t in present if t not in survived]
    return {"tokens": len(tokens), "present_before": len(present), "survived": len(survived), "missing": missing,
            "absent_before": [t for t in tokens if t not in present],
            "ratio": round(len(survived) / len(present), 4) if present else 1.0}


def revise_gate(before: str, after: str, pass_no: int, cards: dict | None = None, thresholds: dict | None = None,
                min_cut_ratio: float | None = None, label: str = "revise", strict: bool = False,
                strict_style: bool = False, genre_profile: str | None = None) -> dict:
    """Regressions the revision itself causes (ledger loss, CV drop) stay HARD; absolute style floors are Tier 3."""
    th = merge_thresholds(thresholds)
    if pass_no not in (1, 2, 3, 4):
        raise ValueError("--pass는 1~4입니다.")
    report = _new_report("revise-gate", label)
    gates = report["gates"]
    pre, post = analyze_prose(before, cards, thresholds=thresholds), analyze_prose(after, cards, thresholds=thresholds)
    b_chars, a_chars = len(re.sub(r"\s", "", before)), len(re.sub(r"\s", "", after))
    b_bytes, a_bytes = len(before.encode("utf-8")), len(after.encode("utf-8"))
    cut_chars = round(1 - a_chars / b_chars, 4) if b_chars else 0.0
    cut_bytes = round(1 - a_bytes / b_bytes, 4) if b_bytes else 0.0
    cv_before, cv_after = pre["metrics"]["sentence_char_cv"], post["metrics"]["sentence_char_cv"]
    ledger = ledger_survival(cards_ledger_tokens(cards) + cards_prop_surfaces(cards), before, after)
    _hard(gates, "ledger_tokens_survival", ledger["ratio"] >= th["ledger_survival_min"], ledger["ratio"],
          th["ledger_survival_min"], "원장 토큰 소실: " + ", ".join(ledger["missing"]))
    if ledger["absent_before"]:
        _warn(gates, "ledger_tokens_absent_before", False, ledger["absent_before"], "present", "퇴고 전 원고에 없는 원장 토큰", tag="INFO")
    if pass_no == 1:
        need = th["revise_pass1_min_cut_ratio"] if min_cut_ratio is None else min_cut_ratio
        _hard(gates, "pass1_cut_ratio", cut_chars >= need, cut_chars, need, f"감량 {cut_chars:.1%} < {need:.0%}")
        if cards:
            structural = lint_cards(cards, thresholds=thresholds, genre_profile=genre_profile)
            fails = [g["id"] for g in structural["gates"] if g["status"] == "FAIL"]
            _hard(gates, "pass1_causal_jeon_audit", not fails, fails, "cards HARD 0", "구조 감사 실패: " + ", ".join(fails))
    elif pass_no == 2:
        for gate_id in ("submerged_fact_leaks", "taboo_term_hits"):
            after_gate = next((g for g in post["gates"] if g["id"] == gate_id), None)
            if after_gate and after_gate["status"] != "SKIP":
                _hard(gates, f"pass2_{gate_id}", after_gate["status"] != "FAIL", after_gate["value"],
                      after_gate["threshold"], after_gate.get("message"))
        voice = analyze_dialogue(after, cards_speakers(cards), thresholds)
        vgate = next(g for g in voice["gates"] if g["id"] == "voice_attribution_accuracy")
        _gate(gates, "pass2_voice_blind_test", vgate["status"], vgate["value"], vgate["threshold"], "ADVISOR", vgate.get("message"))
    elif pass_no == 3:
        fb, fa = pre["metrics"]["filter_verbs_per_1k"], post["metrics"]["filter_verbs_per_1k"]
        _style(gates, "pass3_filter_verbs", fa <= max(fb, 0) and fa <= th["filter_verbs_per_1k_max"], fa,
               f"<=min(before,{th['filter_verbs_per_1k_max']})", "필터 동사 비감소", strict_style=strict_style)
        _style(gates, "pass3_unanchored_emotion", len(post["metrics"]["unanchored_emotion_nouns"]) == 0,
               len(post["metrics"]["unanchored_emotion_nouns"]), 0, "앵커 없는 감정명사 잔존", strict_style=strict_style)
        _hard(gates, "pass3_cv_regression", cv_after >= cv_before - th["revise_pass3_cv_max_drop"], cv_after,
              round(cv_before - th["revise_pass3_cv_max_drop"], 4), "리듬 회귀")
    else:
        _style(gates, "pass4_cv_floor", cv_after >= th["revise_pass4_cv_min"], cv_after, th["revise_pass4_cv_min"],
               "퇴고 후 리듬 하한 미달", strict_style=strict_style)
        _hard(gates, "pass4_cv_collapse", cv_before - cv_after <= th["revise_pass4_cv_max_drop"],
              round(cv_before - cv_after, 4), th["revise_pass4_cv_max_drop"], "humanize 윤문 후 CV 붕괴")
        _gate(gates, "pass4_e1_long_sentence_exempt", "PASS", post["metrics"]["e1_exempt_long_sentences"], "exempt", "INFO")
    report["metrics"].update({
        "pass": pass_no, "chars_before": b_chars, "chars_after": a_chars, "cut_ratio_chars": cut_chars,
        "cut_ratio_utf8": cut_bytes, "cv_before": cv_before, "cv_after": cv_after, "ledger": ledger,
        "hard_before": pre["hard_fail_count"], "hard_after": post["hard_fail_count"],
    })
    return finalize(report, strict)


def _quantile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    pos = (len(ordered) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return round(ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo), 4)


def calibrate(golden_dir: str | Path, mode: str = "default", thresholds: dict | None = None,
              strict_style: bool = False) -> dict:
    """A golden false positive is a HARD failure on author-approved prose. Tier-3 style signals stay WARN unless
    strict_style, so the default run measures Tier-1 only; --strict-style measures the regression-test profile."""
    base = Path(golden_dir)
    files = sorted(p for p in base.iterdir() if p.is_file() and p.suffix.lower() in (".md", ".txt"))
    if not files:
        raise ValueError(f"골든 코퍼스 없음: {base}")
    th = merge_thresholds(thresholds)
    per_file, fp_files, gate_fp, style_warns = [], [], Counter(), Counter()
    for path in files:
        raw_file = path.read_text(encoding="utf-8-sig")
        clean_for_thresholds = ALLOW_RE.sub("", raw_file)
        result = analyze_prose(clean_for_thresholds, mode=mode, thresholds=thresholds, label=path.name,
                               strict_style=strict_style)
        fails = [g["id"] for g in result["gates"] if g["status"] == "FAIL"]
        if fails:
            fp_files.append(path.name)
            gate_fp.update(fails)
        style_warns.update(g["id"] for g in result["gates"] if g["tag"] == "STYLE" and g["status"] == "WARN")
        m = result["metrics"]
        per_file.append({"file": path.name, "mode": m["mode"], "chars": m["narration_nonspace_chars"],
                         "sentences": m["sentence_count"], "hard_fails": fails,
                         "warns": [g["id"] for g in result["gates"] if g["status"] == "WARN"],
                         "style_spans": {g["id"]: g.get("spans", []) for g in result["gates"]
                                         if g["tag"] == "STYLE" and g["status"] in ("WARN", "FAIL")},
                         "metrics": {k: m[k] for k in ("filter_verbs_per_1k", "sentence_char_cv", "cv_basis",
                                                       "narration_sentence_cv", "narration_share", "cliche_repeats",
                                                       "ending_3streak", "adverbial_speech_tags_per_1k",
                                                       "e1_exempt_long_sentences")}
                         | {"unanchored_emotion_nouns": len(m["unanchored_emotion_nouns"]),
                            "humanize_density": m["humanize_fiction_overlay"]["density_warn"]}})
    series = {
        "filter_verbs_per_1k": [f["metrics"]["filter_verbs_per_1k"] for f in per_file],
        "sentence_char_cv": [f["metrics"]["sentence_char_cv"] for f in per_file],
        "adverbial_speech_tags_per_1k": [f["metrics"]["adverbial_speech_tags_per_1k"] for f in per_file],
        "F-1": [f["metrics"]["humanize_density"]["F-1"] for f in per_file],
        "F-4": [f["metrics"]["humanize_density"]["F-4"] for f in per_file],
        "J-3": [f["metrics"]["humanize_density"]["J-3"] for f in per_file],
        "C-12": [f["metrics"]["humanize_density"]["C-12"] for f in per_file],
    }
    observed = {k: {"min": min(v), "median": _quantile(v, 0.5), "p90": _quantile(v, 0.9), "max": max(v)}
                for k, v in series.items()}
    suggested = {
        "filter_verbs_per_1k_max": max(th["filter_verbs_per_1k_max"], observed["filter_verbs_per_1k"]["p90"] or 0),
        "sentence_char_cv_min": min(th["sentence_char_cv_min"], observed["sentence_char_cv"]["min"] or 0),
        "humanize_f1_degree_adverbs_per_1k_max": max(th["humanize_f1_degree_adverbs_per_1k_max"], observed["F-1"]["p90"] or 0),
        "humanize_f4_nominalization_per_1k_max": max(th["humanize_f4_nominalization_per_1k_max"], observed["F-4"]["p90"] or 0),
        "humanize_j3_dash_per_1k_max": max(th["humanize_j3_dash_per_1k_max"], observed["J-3"]["p90"] or 0),
        "humanize_c12_comma_per_1k_max": max(th["humanize_c12_comma_per_1k_max"], observed["C-12"]["p90"] or 0),
    }
    passed = len(fp_files) <= th["golden_max_false_positive"]
    return {"ok": passed, "subcommand": "calibrate", "golden_dir": str(base), "files": len(files),
            "strict_style": strict_style, "false_positive_count": len(fp_files), "false_positive_files": fp_files,
            "false_positive_by_gate": dict(gate_fp), "max_false_positive": th["golden_max_false_positive"],
            "style_warn_by_gate": dict(style_warns),
            "per_file": per_file, "observed": observed, "craft_thresholds_suggested": suggested,
            "promotion_note": "STYLE·CAL 신호는 기본 WARN이다. 4-Pass 퇴고에서 spans를 문맥으로 읽고, 작품 기준을 "
                              "고정하려면 craft_thresholds_suggested를 craft_thresholds.json에 적는다."}


def explain_thresholds(thresholds: dict | None = None, genre_profile: str | None = None,
                       platform: dict | None = None) -> dict:
    """Active thresholds, tiers, genre profiles and the fiction exemption map.

    Without genre_profile the rows show DEFAULT_THRESHOLDS (the default genre); with it, the genre overlay applies.
    A release target passes its ``platform`` section so one report shows craft and platform limits together.
    """
    genres = load_genre_profiles()
    overlay = resolve_genre(None, genre_profile)[1] if genre_profile else {}
    merged = merge_thresholds({**overlay, **(thresholds or {})})

    def source(key: str) -> str:
        if thresholds and key in thresholds:
            return "override"
        return f"genre:{genre_profile}" if key in overlay else "default"

    data = {
        "ok": True, "subcommand": "explain-thresholds",
        "craft_thresholds": {key: {"value": merged[key], "default": DEFAULT_THRESHOLDS[key], "tag": THRESHOLD_TAGS[key],
                                   "tier": TAG_TIER[THRESHOLD_TAGS[key]], "source": source(key)}
                             for key in DEFAULT_THRESHOLDS},
        "tiers": {"1 절대 잠금": "HARD — 항상 종료 1(숨은 사실 누출·컴파일 불변식 I1~I8·원장 토큰·인과·전·무대)",
                  "2 장르 선택": "GENRE — genres.json이 하한을 정한다(--genre-profile > scene_cards.genre_profile"
                               f" > {genres['default_profile']})",
                  "3 문체 WARN": "STYLE·CAL — WARN + spans, 4-Pass 퇴고에서 문맥 판단. --strict-style이면 STYLE은 HARD"},
        "genre_profiles": {"active": genre_profile or genres["default_profile"], "default": genres["default_profile"],
                           "profiles": {name: {"label": p.get("label", ""), "thresholds": p.get("thresholds", {})}
                                        for name, p in genres["profiles"].items()}},
    }
    if platform is not None:
        data["platform_profile"] = platform
    data["fiction_exemption"] = {key: {"treatment": value, "note": FICTION_EXEMPTION_NOTES[key]}
                                 for key, value in FICTION_EXEMPTION_LIST.items()}
    data["outline_stage_warn_only"] = ["M1.controlling_idea", "M3.conflicts_min"]
    return data


def render_explain_text(data: dict) -> str:
    lines = ["[3-tier] " + " · ".join(f"{k}: {v}" for k, v in data["tiers"].items())]
    lines.append(f"[craft thresholds] DEFAULT_THRESHOLDS (+ genre {data['genre_profiles']['active']} + --thresholds-json)")
    for key, row in data["craft_thresholds"].items():
        lines.append(f"  {key:<42} {row['value']!s:>6}  {row['tag']:<6} {row['tier']:<10} {row['source']}")
    lines.append("[genre_profiles] " + ", ".join(f"{n}={p['label']}" for n, p in data["genre_profiles"]["profiles"].items()))
    for name, prof in data["genre_profiles"]["profiles"].items():
        lines.append(f"  {name:<10} {json.dumps(prof['thresholds'], ensure_ascii=False)}")
    platform = data.get("platform_profile")
    if platform:
        verified = platform.get("verified_date")
        header = f"[platform_profile] {platform['source']}"
        if verified:
            header += f" · verified {verified}"
        lines.append(header)
        for key, value in platform["limits"].items():
            lines.append(f"  {key:<42} {json.dumps(value, ensure_ascii=False)}")
        if platform.get("ops_gates"):
            lines.append("[platform_profile.ops_gates] 운영 게이트")
            for key, value in platform["ops_gates"].items():
                lines.append(f"  {key:<42} {json.dumps(value, ensure_ascii=False)}")
    lines.append("[humanize-korean Fiction Exemption] 서술부에만 적용, 대사는 M4 소유")
    for key, row in data["fiction_exemption"].items():
        lines.append(f"  {key:<7} {row['treatment']:<20} {row['note']}")
    lines.append("[cards --stage outline] WARN 전용: " + ", ".join(data["outline_stage_warn_only"]))
    return "\n".join(lines)


def plane1(path: Path, contract: dict) -> dict:
    """Deterministic prose sieve the gate runs on a frozen submission.

    Contract fields: ``genre_profile`` (validated), ``craft_allow_rules`` (``[{"gate": id}]``; only these inline
    craft-allow tags may demote a gate), ``strict_style``; optional ``mode``, ``craft_thresholds`` and ``cards``.
    An inline craft-allow tag that the contract did not register is a HARD failure.
    """
    contract = contract or {}
    genre = load_genre_profile(contract.get("genre_profile"))
    registered = {str(rule["gate"]) for rule in contract.get("craft_allow_rules") or []
                  if isinstance(rule, dict) and rule.get("gate")}
    text = Path(path).read_text(encoding="utf-8-sig")
    inline = [gid for gid, _ in prepare_text(text)["allows"]]
    report = analyze_prose(text, contract.get("cards"), contract.get("mode", "default"), contract.get("craft_thresholds"),
                           Path(path).name, strict_style=bool(contract.get("strict_style")), allowed_gates=registered)
    unregistered = sorted(set(inline) - registered)
    _hard(report["gates"], "craft_allow_registered", not unregistered, unregistered, "sealed craft_allow_rules",
          "봉인 계약에 없는 craft-allow: " + ", ".join(unregistered))
    report["metrics"]["genre_profile"] = genre["name"]
    finalize(report)
    return {"ok": report["ok"], "kind": "prose", "report": report, "inline_allow_tags": inline}


INPUT_ERRORS = (ValueError, OSError, KeyError, json.JSONDecodeError)


def read_text(path: str | None) -> str:
    if not path:
        return ""
    target = Path(path)
    if not target.is_file():
        raise ValueError(f"파일 없음: {target}")
    return target.read_text(encoding="utf-8-sig")


def input_error(exc: Exception) -> int:
    rem = f"Fix CLI/JSON input error ({exc}).\nRe-run the `misen prose` gate with valid UTF-8 paths and schema-compliant JSON."
    print(json.dumps({"ok": False, "errors": [f"입력 처리 실패: {exc}"], "craft_remediation": rem}, ensure_ascii=False))
    return 2

def emit_report(report: dict, out: str | None = None) -> int:
    if not report.get("ok") and "craft_remediation" not in report:
        failed_ids = [str(g.get("id")) for g in (report.get("gates") or []) if isinstance(g, dict) and g.get("status") == "FAIL"]
        lead = ", ".join(failed_ids[:4]) or "; ".join(str(e) for e in (report.get("errors") or ["gate failed"])[:2])
        report["craft_remediation"] = (f"Failed prose gates: {lead}.\n"
                                       "Rewrite only the flagged spans using concrete sensory action or causal beats, then re-run `misen prose` until `ok: true`.")
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if out:
        core_io.atomic_write_text(out, text + "\n")
    print(text)
    return 0 if report["ok"] else 1


def load_thresholds_arg(path: str | None) -> dict | None:
    if not path:
        return None
    thresholds = load_json(path)
    merge_thresholds(thresholds)
    return thresholds


def speakers_arg(value: str | None, cards: dict | None) -> dict[str, list[str]]:
    speakers = cards_speakers(cards)
    for name in (value or "").split(","):
        if name.strip():
            speakers.setdefault(name.strip(), [name.strip()])
    return speakers


def cards_layouts(cards: dict, layout_dir: str | None, layout_files: list[str] | None) -> tuple[dict, bool, set | None]:
    """Layouts for a scene-card set, whether the stage gate runs, and the location filter for explicit files."""
    checked = bool(layout_dir or layout_files)
    locations = {s.get("location_id") for s in cards_scenes(cards) if s.get("location_id")}
    layouts = load_layouts(layout_dir, layout_files, locations) if checked else {}
    only = set(layouts) if layout_files and not layout_dir else None
    return layouts, checked, only


BUILTIN_GOLDEN_WITNESSES: tuple[str, ...] = (
    "등명실 창틀에 고인 빗물이 회전 렌즈 불빛을 받아 짧게 번쩍였다. 무진은 젖은 밧줄 매듭을 탁자 모서리에 내려놓았다.",
    "복도 끝 철문이 닫히자 계단 아래에서 구두 굽 소리가 두 번 울렸다. 세영은 출항 명단 마지막 줄에 연필 끝을 대고 멈췄다.",
    "식어 버린 주전자 옆에 어젯밤 당직 일지가 펼쳐져 있었다. 빈칸 하나가 잉크 자국도 없이 하얗게 비어 있었다.",
)
BUILTIN_SLOP_WITNESSES: tuple[str, ...] = (
    "복잡한 감정이 밀려왔다. 공기가 얼어붙었다.",
    "그것은 단순한 실수가 아니라 치밀한 계획이었다. 도망치는 것이 아니라 시간을 버는 선택이었다.",
    "눈동자가 미세하게 흔들렸다. 이제 시작일 뿐이었다.",
)
CHAPTER_MARK_RE = re.compile(r"<!--\s*(?:chapter|episode)\s*:\s*([A-Za-z0-9_.-]+)\s*-->", re.I)

def _infer_chapter_id(beat_id: str, parent_name: str = "", card_chapters: dict[str, str] | None = None) -> str:
    if card_chapters and beat_id in card_chapters:
        return card_chapters[beat_id]
    if m := re.match(r"^((?:ep|ch|chap|episode|chapter|arc|part|vol)\d+|[A-Za-z]+\d+)[_.-].+", beat_id, re.I):
        return m.group(1).lower()
    return parent_name.lower() if parent_name and parent_name not in (".", "snapshots", "drafts", "scenes", "beats") else beat_id.lower()

def _split_edit_beats(text: str, default_beat: str, default_chapter: str, card_chapters: dict[str, str]) -> list[tuple[str, str, str]]:
    chapter, beats, cur_beat, cur_lines, saw_mark = default_chapter, [], default_beat, [], False
    for line in ALLOW_RE.sub("", nfc(text or "")).splitlines():
        if ch_marks := CHAPTER_MARK_RE.findall(line):
            chapter = ch_marks[-1].lower()
        if sc_marks := SCENE_MARK_RE.findall(line):
            if saw_mark and cur_lines:
                beats.append((cur_beat, _infer_chapter_id(cur_beat, chapter, card_chapters), cur_lines))
                cur_lines = []
            cur_beat, saw_mark = sc_marks[-1], True
            continue
        cur_lines.append(line)
    if cur_lines:
        beats.append((cur_beat, _infer_chapter_id(cur_beat, chapter, card_chapters), cur_lines))
    return [(bid, cid, prepare_text("\n".join(lines))["narration"]) for bid, cid, lines in beats]

def _deleted_phrases_in_beat(checked_narr: str, final_narr: str) -> set[str]:
    final_norm, candidates = squash(final_narr), set()
    for sent in SENT_SPLIT_RE.split(checked_narr):
        for clause in re.split(r"[,;·—]+|\n+", sent):
            words = [w for raw in clause.split() if re.search(r"[가-힣]", w := raw.strip(QUOTE_CHARS + ".,!?…()[]"))]
            for n in range(min(5, len(words)), 1, -1):
                for idx in range(len(words) - n + 1):
                    phrase = " ".join(words[idx:idx + n]).strip()
                    if 6 <= len(sq := squash(phrase)) <= 36 and sq not in final_norm:
                        candidates.add(phrase)
    return candidates

def mine_edit_diffs(pairs: list[tuple[str | Path, str | Path]], *, cards: dict | None = None,
                    golden_dir: str | Path | None = None, min_beats: int = 3, min_chapters: int = 2) -> dict:
    card_chapters = {str(sid): str(ch["id"]) for ch in _as_list((cards or {}).get("chapters"))
                     if isinstance(ch, dict) and ch.get("id") for sid in _as_list(ch.get("scene_ids"))}
    resolved_pairs: list[tuple[Path, Path]] = []
    for raw_c, raw_f in pairs:
        cp, fp = Path(raw_c), Path(raw_f)
        if cp.is_dir() and fp.is_dir():
            for cfile in sorted(cp.rglob("*.md")):
                stem = cfile.name[:-len(".checked.md")] if cfile.name.endswith(".checked.md") else cfile.stem
                if hit := next((c for c in (fp / f"{stem}.md", fp / cfile.relative_to(cp).as_posix().replace(".checked.md", ".md")) if c.is_file()), None):
                    resolved_pairs.append((cfile, hit))
        elif cp.is_file() and fp.is_file():
            resolved_pairs.append((cp, fp))
        else:
            raise ValueError(f"--diff-edits 경로 쌍 오류: {cp} / {fp}")
    if not resolved_pairs:
        raise ValueError("--diff-edits: 비교할 (checked, final) 원고 쌍이 없습니다.")
    beat_records = []
    for cp, fp in resolved_pairs:
        stem = cp.name[:-len(".checked.md")] if cp.name.endswith(".checked.md") else cp.stem
        f_beats = {bid: narr for bid, _, narr in _split_edit_beats(fp.read_text(encoding="utf-8-sig"), stem, fp.parent.name, card_chapters)}
        for bid, cid, c_narr in _split_edit_beats(cp.read_text(encoding="utf-8-sig"), stem, cp.parent.name, card_chapters):
            if bid in f_beats:
                beat_records.append((bid, cid, c_narr, f_beats[bid]))
    phrase_hits: dict[str, dict[str, set[str]]] = {}
    for bid, cid, c_narr, f_narr in beat_records:
        for phrase in _deleted_phrases_in_beat(c_narr, f_narr):
            entry = phrase_hits.setdefault(phrase, {"beats": set(), "chapters": set()})
            entry["beats"].add(bid)
            entry["chapters"].add(cid)
    qualified = sorted(((p, sorted(m["beats"]), sorted(m["chapters"])) for p, m in phrase_hits.items()
                        if len(m["beats"]) >= min_beats and len(m["chapters"]) >= min_chapters),
                       key=lambda r: (-len(r[1]), -len(squash(r[0])), r[0]))
    maximal: list[tuple[str, list[str], list[str]]] = []
    for phrase, beats_list, ch_list in qualified:
        if not any(squash(phrase) in squash(kept) and set(beats_list) <= set(k_beats) for kept, k_beats, _ in maximal):
            maximal.append((phrase, beats_list, ch_list))
    golden_texts = list(BUILTIN_GOLDEN_WITNESSES) + [f_narr for _, _, _, f_narr in beat_records if f_narr.strip()]
    if golden_dir and (gbase := Path(golden_dir)).is_dir():
        golden_texts.extend(ALLOW_RE.sub("", p.read_text(encoding="utf-8-sig")) for p in sorted(gbase.iterdir())
                            if p.is_file() and p.suffix.lower() in (".md", ".txt"))
    accepted, rejected = [], []
    for phrase, beats_list, ch_list in maximal[:24]:
        regex_str = r"\s+".join(re.escape(tok) for tok in phrase.split() if tok)
        rx = re.compile(regex_str)
        fp_count = sum(1 for gtext in golden_texts if rx.search(gtext))
        cand = {"name": f"learned:{phrase[:24]}", "pattern": regex_str, "beats": beats_list, "chapters": ch_list}
        slop_w = [*BUILTIN_SLOP_WITNESSES, f"{phrase}."]
        caught = sum(1 for sw in slop_w if not (r := analyze_prose(sw, thresholds={"custom_slop_patterns": [cand]}))["ok"] or r["warn_count"] > 0)
        rate = round(caught / len(slop_w), 4) if slop_w else 1.0
        (accepted if fp_count == 0 and rate == 1.0 else rejected).append(cand if fp_count == 0 and rate == 1.0 else {**cand, "golden_fp": fp_count, "slop_catch_rate": rate})
    ev = len(maximal[:24])
    wc = ({"evaluated": ev, "accepted": len(accepted), "golden_witness_count": len(golden_texts), "golden_false_positives": 0, "slop_catch_rate": 1.0}
          if accepted else {"evaluated": ev, "accepted": 0, "golden_witness_count": len(golden_texts),
                            "golden_false_positives": min((c["golden_fp"] for c in rejected), default=0) if ev else 0,
                            "slop_catch_rate": max((c["slop_catch_rate"] for c in rejected), default=None),
                            "status": "all_rejected" if ev else "no_candidates"})
    return {"ok": True, "subcommand": "diff-edits", "beats_analyzed": len(beat_records),
            "chapters_analyzed": len({cid for _, cid, _, _ in beat_records}), "custom_slop_patterns": accepted,
            "rejected_candidates": rejected, "witness_check": wc}

def _record_prose_gate_outcome(target_path: str | None, text: str, report: dict, event: str, *, pass_no: int | None = None) -> None:
    if not target_path:
        return
    p = Path(target_path)
    project_state.record_telemetry(
        p.parent, event, readonly=True, rel_path=p, sha256_12=core_io.sha256_bytes(text.encode("utf-8"))[:12], ok=bool(report.get("ok")),
        pass_no=pass_no, hard_fail_count=int(report.get("hard_fail_count", 0)), warn_count=int(report.get("warn_count", 0)),
        hard_fails=[g["id"] for g in report.get("gates", []) if g.get("status") == "FAIL"],
        warns=[g["id"] for g in report.get("gates", []) if g.get("status") == "WARN"])
    if report.get("ok"):
        project_state.save_checked_snapshot(p, text, readonly=True)

def _cmd_cards(args) -> int:
    try:
        data = load_json(args.cards_path)
        layouts, checked, only = cards_layouts(data, args.layout_dir, args.layout)
        report = lint_cards(data, layouts, load_thresholds_arg(args.thresholds_json), Path(args.cards_path).name,
                            args.strict, checked, only, args.stage, args.genre_profile)
    except INPUT_ERRORS as exc:
        return input_error(exc)
    return emit_report(report, args.out)


def _cmd_prose(args) -> int:
    try:
        cards = load_json(args.cards) if args.cards else None
        if getattr(args, "diff_edits", None):
            report = mine_edit_diffs(args.diff_edits, cards=cards, golden_dir=getattr(args, "golden_dir", None))
            return emit_report(report, args.out)
        if not args.prose_path:
            raise ValueError("prose_path 또는 --diff-edits <checked.md> <final.md>가 필요합니다.")
        raw_text = read_text(args.prose_path)
        report = analyze_prose(raw_text, cards, args.mode, load_thresholds_arg(args.thresholds_json),
                               Path(args.prose_path).name, args.strict, args.strict_style)
        _record_prose_gate_outcome(args.prose_path, raw_text, report, "prose_check")
    except INPUT_ERRORS as exc:
        return input_error(exc)
    return emit_report(report, args.out)


def _cmd_dialogue(args) -> int:
    try:
        cards = load_json(args.cards) if args.cards else None
        report = analyze_dialogue(read_text(args.prose_path), speakers_arg(args.speakers, cards),
                                  load_thresholds_arg(args.thresholds_json), Path(args.prose_path).name, args.strict)
    except INPUT_ERRORS as exc:
        return input_error(exc)
    return emit_report(report, args.out)


def _cmd_revise(args) -> int:
    try:
        cards = load_json(args.cards) if args.cards else None
        after_text = read_text(args.after)
        report = revise_gate(read_text(args.before), after_text, args.pass_no, cards,
                             load_thresholds_arg(args.thresholds_json), args.min_cut_ratio, f"pass{args.pass_no}",
                             args.strict, args.strict_style, args.genre_profile)
        _record_prose_gate_outcome(args.after, after_text, report, "revise_gate", pass_no=args.pass_no)
    except INPUT_ERRORS as exc:
        return input_error(exc)
    return emit_report(report, args.out)


def _cmd_calibrate(args) -> int:
    try:
        if getattr(args, "diff_edits", None):
            cards = load_json(args.cards) if getattr(args, "cards", None) else None
            report = mine_edit_diffs(args.diff_edits, cards=cards, golden_dir=args.golden_dir)
            return emit_report(report, args.out)
        if not args.golden_dir:
            raise ValueError("golden_dir 또는 --diff-edits <checked.md> <final.md>가 필요합니다.")
        report = calibrate(args.golden_dir, args.mode, load_thresholds_arg(args.thresholds_json), args.strict_style)
    except INPUT_ERRORS as exc:
        return input_error(exc)
    return emit_report(report, args.out)


def explain_command(args, platform: dict | None = None) -> int:
    try:
        data = explain_thresholds(load_thresholds_arg(args.thresholds_json), args.genre_profile, platform)
    except INPUT_ERRORS as exc:
        return input_error(exc)
    print(json.dumps(data, ensure_ascii=False, indent=2) if args.json else render_explain_text(data))
    return 0


def add_common(parser, *, out: bool = True) -> None:
    parser.add_argument("--thresholds-json", help="작품 craft_thresholds.json (골든 캘리브레이션 임계값)")
    parser.add_argument("--strict", action="store_true", help="모든 WARN을 실패로 승격")
    if out:
        parser.add_argument("--out", help="JSON 보고서 파일 경로")


def add_genre(parser) -> None:
    parser.add_argument("--genre-profile", help="thriller|romance|literary (기본: scene_cards.genre_profile, 없으면 기본 장르)")


def add_strict_style(parser) -> None:
    parser.add_argument("--strict-style", action="store_true",
                        help="Tier-3 문체 신호(STYLE)를 HARD로 승격 — 회귀 시험용, 문학 원고 판정용 아님")


def add_explain_args(parser) -> None:
    parser.add_argument("--json", action="store_true", help="JSON으로 출력")
    parser.add_argument("--thresholds-json", help="작품 craft_thresholds.json(적용값과 기본값을 함께 보인다)")
    add_genre(parser)


def register(cli) -> None:
    group = cli.group("prose", "Korean prose craft gates: scene cards, prose, dialogue, revision, calibration")
    p = group.add_parser("cards", help="scene_cards.json 구조·무대 연속성 게이트")
    p.add_argument("cards_path")
    p.add_argument("--layout-dir", help="stage/<loc>/layout.json 루트")
    p.add_argument("--layout", action="append", help="단일 layout.json (반복 가능)")
    p.add_argument("--stage", choices=CARD_STAGES, default="locked",
                   help="outline: 초고 전 탐색(통제 관념·갈등 수 WARN) · locked(기본): 초고·컴파일 전 HARD")
    add_genre(p)
    add_common(p)
    p.set_defaults(func=_cmd_cards)
    p = group.add_parser("prose", help="한국어 산문 게이트(숨은 사실 누출 HARD, 문체는 WARN + spans)")
    p.add_argument("prose_path", nargs="?")
    p.add_argument("--cards")
    p.add_argument("--mode", choices=("default", "subtractive"), default="default")
    p.add_argument("--diff-edits", nargs=2, action="append", metavar=("CHECKED", "FINAL"),
                   help="검수 통과 스냅샷과 작가 최종본 비교로 반복 삭제 슬롭 후보 추출(반복 가능)")
    p.add_argument("--golden-dir", help="--diff-edits 양면 증인 검사용 골든 산문 폴더")
    add_strict_style(p)
    add_common(p)
    p.set_defaults(func=_cmd_prose)
    p = group.add_parser("dialogue", help="5축 화법 지문·블라인드 귀속")
    p.add_argument("prose_path")
    p.add_argument("--cards")
    p.add_argument("--speakers", help="쉼표로 구분한 화자 이름")
    add_common(p)
    p.set_defaults(func=_cmd_dialogue)
    p = group.add_parser("revise-gate", help="4-Pass 퇴고 전후 비교")
    p.add_argument("--before", required=True)
    p.add_argument("--after", required=True)
    p.add_argument("--pass", dest="pass_no", type=int, required=True, choices=(1, 2, 3, 4))
    p.add_argument("--cards")
    p.add_argument("--min-cut-ratio", type=float)
    add_genre(p)
    add_strict_style(p)
    add_common(p)
    p.set_defaults(func=_cmd_revise)
    p = group.add_parser("calibrate", help="골든 코퍼스 HARD 오탐 측정 및 수정 차분 학습")
    p.add_argument("golden_dir", nargs="?")
    p.add_argument("--mode", choices=("default", "subtractive"), default="default")
    p.add_argument("--cards", help="--diff-edits 챕터 매핑용 scene_cards.json")
    p.add_argument("--diff-edits", nargs=2, action="append", metavar=("CHECKED", "FINAL"),
                   help="검수 통과 스냅샷과 작가 최종본 비교로 반복 삭제 슬롭 후보 추출(반복 가능)")
    add_strict_style(p)
    add_common(p)
    p.set_defaults(func=_cmd_calibrate)
    p = group.add_parser("explain-thresholds", help="적용 임계값·게이트 유형·장르·Fiction Exemption 대응 출력")
    add_explain_args(p)
    p.set_defaults(func=explain_command)
