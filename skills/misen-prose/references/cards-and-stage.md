# Cards and stage (M1-M3)

```text
python "<skill_dir>/scripts/misen.py" prose cards scene_cards.json [--stage outline|locked] [--layout-dir stage] [--genre-profile thriller|romance|literary]
python "<skill_dir>/scripts/misen.py" prose explain-thresholds [--genre-profile romance]
```

## Source

- Ask for the owner's topic, notes, or draft before proposing any premise; keep original files untouched under `source/` and write drafts in `drafts/`.
- Draft modes (`source_mode` in `BLUEPRINT.md`, `owner-review.md`):
  - `polish` (default if unanswered): preserve scene order and sentences; edit only spans flagged by the 4 passes.
  - `restructure`: preserve cast and voice; list every cut/added/reordered scene at C1 before drafting.
  - `seed`: treat draft as raw material; preserve the owner's keep-list (names, speech levels, marked lines).

## Scale

| `tier` | Target scope | Scene planning baseline |
|---|---|---|
| `anchor_novella` | Single-sitting novella | 8-16 scenes across 3-4 acts |
| `short_novel_200_300p` | 200-300p book (~650 chars/page; default if unanswered) | 45-70 scenes, 4 acts; lock act-by-act + 3-4 scene pilot |
| `long_serial` | Open-ended episode serial | 20-30 episode arcs; each episode ends on disaster or fork |

- Show `target_scenes = pages * chars_per_page / mean_chars_per_scene` and per-act pass cost at C1 (`owner-review.md`).
- In `dual` mode, set `crack_compile_window_scenes` to one playable confrontation window, not an entire novel.

## M1-M3 Deterministic Gates & Contrastive Craft

| Tier / Gate | Rule & Invariant | NEVER Default -> Counter-Structure |
|---|---|---|
| Tier 1 `HARD` (exit 1) | `therefore\|but` links (`and_then=0`), `전` reread turn, stage continuity, `submerged_facts>=2`, `0` dialogue leaks | ❌ Patching card errors in prose -> ✅ Fix `scene_cards.json` (`HARD 0`) first |
| Tier 2 `GENRE` | `conflicts_min`, everyday-goal license, `quiet_transition` (`<= 1/N`, non-adjacent) | ❌ Thriller floors on romance -> ✅ Set `genre_profile: romance\|literary` |
| Tier 3 `STYLE`/`ADVISOR` | Filter verbs, unanchored emotion, streaks, CV (`ADVISOR` never blocks `--strict-style`) | ❌ Abstract flaw `"약한 책임감"` -> ✅ Scene-generating habit `"사고 시 부하 이름부터 적는다"` |
| Four corners (`M1`) | `exploit`, `tempt`, `indict`, `mirror` attacking one flaw (`Weakness x Need x Desire`) | ❌ Scaling stakes as a turn -> ✅ `turning_point` rewrites meaning of `reread_changed_scene_id` |
| Stage & Climax (`M3`) | `props_used`/`props_in_reach` (`<= 1.2m`)/`sightlines`/`exit_vectors` match `layout.json` | ❌ Inner gloss `"그것은 ~라는 뜻이었다"` -> ✅ Irreversible prop act + 3 landmarks on entry |

## NEVER

- Draft prose while `prose cards` (locked) has `HARD > 0`: Pass 1 forces a structural rewrite.
- Put the same value in both `immutable_core_values` and `mutable_arc_axes`, or repeat plain `no` disaster twice in a row.
