# Cards and stage (M1-M3)

Commands: `python "<skill_dir>/scripts/misen.py" prose <command>`; flags in `--help`. Numbers are illustrative; `prose explain-thresholds [--genre-profile <name>]` prints the live value, its source and its tier.
Working sample that passes the locked gate: `assets/example/` (`scene_cards.json` plus `stage/loc01_lamp_room/layout.json`).

## M1: tiers, fill order, four corners

| Tier | Gates | Changed by |
|---|---|---|
| 1 HARD (exit 1) | `and_then` causality, re-read turn, stage layout match, hidden-fact leaks in dialogue, compile invariants, ledger-token survival | nothing |
| 2 GENRE | conflict floors, four-corner vector floors, everyday-goal license, quiet-transition spacing; `*_min` HARD, `*_warn_min` WARN | `genre_profile`: `thriller` (default), `romance`, `literary` |
| 3 STYLE, CAL | filter verbs, unanchored emotion, ending streaks, rhythm, cliches, adverbial speech tags; WARN with line `spans` | revision decides; `--strict-style` is a regression switch, not a verdict |

Fill order: premise and four corners, then invariant and mutable values, then disaster and decision fork, then stage layout (cheapest to change, so last). `--stage outline` warns on gaps while filling; the default locked stage must reach HARD 0 before drafting, or pass 1 rewrites the draft.

- `weakness.psych`, `weakness.moral`, `need`, `desire` all present. Write weaknesses as predicates that create scenes: not "weak sense of duty" but "writes a subordinate's name on the document first when trouble starts". `desire` must be pursuable only by exercising the flaw.
- `controlling_idea.value_shift`, `because`, `final_choice` filled before the locked stage.
- An item may not sit in both `immutable_core_values` and `mutable_arc_axes`.
- Corners attack the same flaw by different vectors: main antagonist `exploit`, second `tempt`, false ally `indict`, mirror `mirror`. The genre sets how many vectors must be active. Each corner needs enough `pressure_scenes`, may not repeat its vector inside one half of the arc, and has a `plan` and `deadline` that advance without the protagonist.

## M2: structure fields

- Each scene fills four `beats`. The third re-contextualizes: `turning_point` is `revelation` or `action_twist`, and `reread_changed_scene_id` names the scene whose meaning changes. The gate checks the shape, a judge the meaning; scaling up the stakes is not a turn.
- `causal_link_from_prev` is `therefore` or `but`, never `and_then`; long `therefore` runs must turn into `but`. `value.open != value.close`; the same closing sign three times fails. Promises need progress and a `payoff_type`.
- Serials set `hook_reserve_chars` per chapter before drafting and close episodes on a disaster or decision fork. Three chapters with the same (act, kind, disaster) signature fail pacing variation.
- Enums (unknown values are input errors, exit 2): `mode` `dual`, `crack_compile`, `novel`; `kind` `scene`, `sequel`, `scene+sequel`; `disaster` `no`, `yes_but`, `no_and_furthermore` (plain `yes` only on the climax); `scope` `shared`, `novel_only`, `crack_only`; optional `beat_kind: quiet_transition`, `climax: true`. Every other field: copy its shape from the sample.

## M3: scene floors and stage

- Scenes need `conflicts` at the genre floor and a `disaster`; plain `no` twice in a row fails. Sequels need reaction, decision and at least two dilemma options.
- Everyday goals ("talk", "rest") are licensed per genre. `quiet_transition` lowers the conflict floor for a breather but keeps submerged facts and causal links, is limited per N scenes and may not repeat back to back. If the whole work is quiet, change the genre profile, not the valve count.
- Stage gate (`prose cards --layout-dir stage`): every `props_used`, `props_in_reach`, `exit_vectors`, `sightlines` end and `pov_anchor` must be an `object_id` in `stage/<location_id>/layout.json`. Reach is the box gap from `pov_anchor` (`reach_max_m`, 1.2 m by default). A sightline fails when a `blocks_sightline` box crosses it. Exits need an exit `semantic_class` (door, window, gate, stairs, exit, hatch, corridor, elevator, curtain_door). misen-canon renders the room; the gate reads only `location_id`, `layout_rev` and `objects[]` with `object_id`, `semantic_class`, `bbox_world_min`, `bbox_world_max`, `blocks_sightline` (see the sample layout).
- **First-paragraph stage law.** When the location changes, before any action and within the first few sentences, place two or three big landmarks from the layout (one exit, one large furniture piece, the viewpoint character) and one sightline. Name positions by landmarks ("window side"), not ordinals ("the second aisle"). Hang them on one action of the viewpoint character, never a stage-direction paragraph. A passing layout gate still lost spatial clarity to an unguided draft until this law was applied.
- **Climax action-encoding law.** In a chase, fire or breakup, write the dilemma as an irreversible prop act (what is dropped, what is held, whose name is written), never as inner explanation. One gloss line ("that meant...") makes a judge read the whole scene as told emotion.

Card failures:

| Gate | Usual cause | Action |
|---|---|---|
| four-corner coverage, scene goal, everyday-goal license | relationship drama measured with thriller floors | fix `genre_profile`; if the genre is right, add conflicts or corners |
| controlling idea, core vs mutable | empty cell, same value in both lists | fill three cells; move the overlap |
| `therefore_but`, re-read turn | `and_then` joins; the turn only scaled up | twist the next scene with `but`; hang a re-read fact on `reread_changed_scene_id` |
| stage continuity | unknown prop, blocked sightline, reach exceeded | fix cards and layout, not prose (bump `layout_rev`) |

## NEVER

- Fix a card failure in prose: the next locked run fails again and the draft is rewritten.
- Raise stakes and call it a turn: the re-read gate passes on shape, the judge rejects on meaning.
