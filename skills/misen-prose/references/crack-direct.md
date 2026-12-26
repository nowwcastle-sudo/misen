# Direct-to-Crack workflow (`crack_direct`)

Use `mode: "crack_direct"` for interactive story-chat works authored directly from a three-file source pack (`RULES.md`, `CHARACTERS.md`, `SETTING_DICT.md`) plus `crack_package.json`, without writing a novel manuscript first.

`misen crack compile-direct` parses those three Markdown files deterministically into a minimal `scene_cards/1`-compatible IR (`mode: "crack_direct"`), validates `SETTING_DICT.md` sections and interlocking beats, and delegates validation and `work_spec/1` export to `misen.targets.crack` (single compiler path).

## 1. Three-file lock

Keep all three files UTF-8 Markdown with headings (`#` to `####`), bullet `key: value` pairs, or pipe tables:

1. `RULES.md`: world rules, tone, safety preset, taboo lines, optional `narrative_structure` and `commercial_archetype`, and ledger tokens.
2. `CHARACTERS.md`: cast roster with speech levels, flaws, masks/leaks, external levers, and optional aliases.
3. `SETTING_DICT.md`: five required modern story-chat sections (English keys or Korean headings accepted):
   - `address_rules` (`호칭`, `호칭규칙`, `호칭존댓말`): exact call-names and speech-level boundaries.
   - `relationship_milestones` (`관계단계`, `관계마일스톤`, `호감도단계`): progression gates across long sessions.
   - `modern_landmarks` (`현대공간`, `현대랜드마크`, `랜드마크`, `공간`, `장소`): concrete everyday locations with props.
   - `asymmetric_secrets` (`비대칭비밀`, `비밀`): who knows what vs. who does not yet know.
   - `present_cast` (`등장제약`, `현장인물`, `재실인물`, `장면별인물`): per-scene cast presence preventing absent-speaker leaks.

## 2. Interlocking beats and 6-structure selector

Chain beats so each beat's resolution hands directly into the next beat's inciting trigger (`resolution_trigger` -> next beat `interlocking_trigger` / `inciting_event`). The validator flags disconnected resets where a new beat ignores the prior outcome.

Optional `narrative_structure` selector (validated against `scene_cards.schema.json`):
- `story_circle_8`
- `save_the_cat_15`
- `pixar_22`
- `heros_journey_12`
- `three_act`
- `freytag`

Optional scene properties in `scene_cards/1`: `present_cast` (string list), `climax` (boolean), `interlocking_trigger` (string).

In `project_manifest.schema.json`, `nlm_vault` and `stage_locations` are optional only when `mode == "crack_direct"`; `novel` and `dual` remain strict.

## 3. Commercial archetypes and platform limits

Configured in `misen/profiles/targets/crack_platform.json` under `ops_gates.commercial_archetypes`:

| Archetype | First payoff | Session floor | Extra rule |
|---|---:|---:|---|
| `target_desire` | <= 3 turns | >= 80 turns | sustained multi-beat progression |
| `dopamine_snack` | <= 1 turn | >= 15 turns | immediate hook and payoff |
| `snack_entry_target_core` | <= 3 turns | >= 80 turns | `zero_invented_proper_nouns: true` |

Platform prompt caps are measured in **UTF-16 code units** (`utf16_len()`):
- `prompt_max_utf16`: `5000` (HARD error in `preflight` and `spec_report`).
- `spec_house_limits.custom_template_chars`: `5000`, `template_warn_chars`: `4250` (`min_headroom_ratio: 0.15`).
- `front_door_title` caps read dynamically from `ops_gates.front_door_title` (`male_sim_max_chars: 15`, `female_min_chars: 6`, `female_max_chars: 20`, `allowed_punctuation: ":·-()?!,~'"`).

## 4. Hook tournament (`crack hook-audit`)

Pool at least `30` candidate titles (`ops_gates.hook_tournament.candidate_pool_min`) before choosing a cover title. `hook-audit` checks:
- Minimum pool size (`--min-candidates` overrides).
- Target UTF-16 length cap and allowed punctuation from `ops_gates.front_door_title`.
- Abstract cliché stems (`야간`, `심야`, `여명`, `잔향`, `기억의`, `비밀의`, `운명의`, `영원의`, `심연의`) plus optional `--ban-list`.
- Concrete hook signals (digits, `?`/`!`/`~`, everyday roles, concrete reversals/locations).

```
misen crack hook-audit --titles-file titles.txt --target 남성향 --ban-list extra.txt
misen crack hook-audit --spec work_spec.json --strict
```

## 5. Invariants and `SKIP_BY_MODE`

When `mode == "crack_direct"`, `compile-check`, `export-work-spec`, and `build_release` keep strict enforcement on:
- `I1` (UTF-16 limits, hard 5000 prompt cap)
- `I2` (keyword-book simultaneous activation cap)
- `I3` (1:1 trigger-to-asset mapping, zero expression clones)
- `I4` (zero user ghost-writing)
- `I7` (ledger token survival)

Novel-to-chat transplant checks are recorded explicitly as `{"status": "SKIP_BY_MODE", "ok": true}`:
- `I5_zero_novel_sequel`
- `I6_disaster_dilemma_levers`
- `I8_decision_fork_unscripted`

## 6. CLI

```
misen crack compile-direct --work-dir <dir> [--crack crack_package.json] --out work_spec.json [--report report.json] [--strict]
misen crack hook-audit [--titles-file titles.txt | --spec work_spec.json] [--target 남성향|여성향] [--ban-list ...] [--min-candidates N] [--strict]
```

Exit 0 pass, 1 defect, 2 input error. For `dual` / `crack_compile` projects backed by a novel manuscript, follow `dual-compile-and-crack.md`.
