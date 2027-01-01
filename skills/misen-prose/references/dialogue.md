# Dialogue and subtext (M4)

```text
python "<skill_dir>/scripts/misen.py" prose dialogue drafts/S03.md --cards scene_cards.json [--speakers 하람,무진]
```

## Deterministic Gates & Voice Axes

| Field / Gate | Tier | Requirement & Failure Fix |
|---|---|---|
| `submerged_facts[].forbidden_surface_phrases` | `HARD` | `0` hits in quoted dialogue -> move fact into prop act or evasion |
| `dialogue.taboo_terms` | `HARD` | `0` hits outside `dialogue.release_line` -> cut or defer to release beat |
| `present_cast_dialogue_leak` | `HARD` | Absent cast speaks `0` lines -> remove speaker or update `present_cast` |
| `adverbial_speech_tags_per_1k` | `STYLE` | `<= 1.0/1k` (`"차갑게 말했다"`) -> replace with physical beat before quote |
| `M4.tactics_per_speaker` | `CAL` | `>= 2` tactics/speaker/scene (`회피`, `떠보기`, `침묵`, `조건 변경`, `말 자르기`, `미끼`) |
| `voice_attribution_accuracy` / `ending_js_distance` | `ADVISOR` | Blind centroid accuracy `>= 0.80`, ending JS `>= 0.25` across 4+ lines |

## Contrastive Voice Separation

- **5 voice axes**: speech level/ending particles (strongest weight `0.5`), clause length, evasion habit, lexicon/metaphor source, silence substitute (prop action vs `…` vs `—`).
- **Pre-quote beat**: Place 1-2 speaker-specific physical beats before an unlabelled quote; vary vocative openings.

## NEVER

- Paraphrase hidden subtext in narration (`"사실 그 말은..."`) or run narration humanizers over quoted dialogue.
