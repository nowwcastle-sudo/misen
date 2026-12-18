# Cards and stage (M1-M3)

Commands: `python "<skill_dir>/scripts/misen.py" prose <command>`; flags in `--help`. Numbers are illustrative; `prose explain-thresholds [--genre-profile <name>]` prints the live value, its source and its tier.
Working sample that passes the locked gate: `assets/example/` (`scene_cards.json` plus `stage/loc01_lamp_room/layout.json`).

## Source: the owner's topic or draft comes first

Ask before genre, length or any premise of your own: "Do you have a topic, notes or a manuscript draft for this?" The work is theirs. What they bring outranks what you would invent, and they bring more than they first say (a title, a character name, an ending they want).

| The owner brings | Do | Keep exactly |
|---|---|---|
| Nothing | Offer 3 one-line premises that differ in conflict, not in decoration; the owner picks or rewrites one | the pick, word for word |
| A topic, premise or notes | Build cards around it; add only what it lacks | its place, jobs, events, names and any stated ending |
| A draft manuscript | Read all of it, then ask which mode below; do not edit a sentence before the answer | per mode |

Draft modes (record the answer as `source_mode` in the blueprint's status section):
- `polish`: their scenes, order and sentences stay. Write one card per existing scene from what is on the page (`--stage outline` first), then run the four passes on their text. Change wording only where a pass names a fault, and show before and after.
- `restructure`: their story, characters and voice stay; cards may reorder, merge, cut or add scenes. List every cut and every added scene at checkpoint C1 before drafting.
- `seed`: the draft is material. Keep the keep list; everything else may be rewritten.
- Unanswered: `polish`, the smallest change.

For any draft:
- Reverse-outline before judging it: per scene the goal, the conflict, the turn and the props in reach. Gaps the cards expose (no turn, no stakes, an unpaid setup) go to the owner as questions with a proposed fix, not as silent rewrites.
- Keep list: names, speech levels, recurring phrases, and lines the owner marks. A keep-list line survives every pass; a contract may cite it.
- A short draft against a long target (Scale, below) is an opening or a pilot. Say which, and outline the rest for approval.
- Put their file under `source/` unchanged and never write into it. Drafts for the gate go in `drafts/`.
- Only text the owner wrote or holds rights to is source. Someone else's published work is not.

In the blueprint, mark every element as the owner's or added by you (`owner-review.md`).

## Scale: decide before any card

The owner picks the length. Never pick it for them, and never let a few sample scenes stand in for the work. Record the answer in `project_manifest.json` under `narrative_scale_profile` and plan the cards for all of it.

| `tier` | What the reader gets | Planning start (state yours in the blueprint) |
|---|---|---|
| `anchor_novella` | one sitting | 8 to 16 scenes, 3 or 4 acts |
| `short_novel_200_300p` | a book of 200 to 300 printed pages | 45 to 70 scenes, 4 acts; a page holds about 650 characters with spaces |
| `long_serial` | open-ended episodes | arcs of 20 to 30 episodes, each closing on a disaster or a decision fork |

- Unanswered: `short_novel_200_300p`, and the blueprint says so.
- `target_scenes` = target pages times characters per page, divided by the mean scene length inside `chars_per_scene`. Show the owner that arithmetic.
- Above a novella, work in this order: an act outline with one line per scene for the whole work, shown at checkpoint C1 (`owner-review.md`); cards locked act by act; then a pilot of 3 or 4 scenes that carry the voice and the ending's promise, drafted and gated first and shown to the owner before the rest. Call a pilot a pilot.
- Before each act, tell the owner the cost: its scene count, one judge call per scene, and attempts spent on rejects.
- `dual`: `crack_compile_window_scenes` is the stretch one chat package covers. Pick the stretch the user plays (one night, one confrontation), not the whole book.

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
