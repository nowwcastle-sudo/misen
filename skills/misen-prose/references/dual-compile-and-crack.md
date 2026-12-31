# Dual compile: novel and story-chat target

Prefix: `python "<skill_dir>/scripts/misen.py"`. The `crack` target adapter is unofficial and not affiliated with the platform; platform limits live in its platform profile and are shown by `crack explain-thresholds`.

## One source, two compilers

`scene_cards.json` is the only narrative source. The novel compiler writes the protagonist's reaction, dilemma and decision. The story-chat compiler writes NPC pressure and the disaster, then stops at the decision fork: the choice belongs to the user.

| Card element | Novel | Story-chat package |
|---|---|---|
| NPC goal and conflicts | scene prose | `story_prompt` character conditions and `npc_levers` |
| protagonist weakness | interiority and action | external levers only (rank, debt, contract, secret, reputation), zero lines of user personality |
| disaster | one fixed outcome | `pressure_packet` (`if_engage`, `if_stall`, `if_leave`) plus a clock |
| `sequel.reaction` | author writes | forbidden |
| `sequel.dilemma` | inner narration | world facts plus cost, as `starting_sets[].hooks` |
| decision | author writes | stops at `decision_fork`; the user chooses |
| speech print | all characters | NPCs only |
| `scope: novel_only`, `<!-- sequel -->` blocks | included | never ported |

Reverse direction (play log to novel): keep NPC lines that pass the dialogue gates on the chosen path; the author rewrites the protagonist's reaction, dilemma and decision. Record the chosen path in `P8_decisions`.

## Package and commands

`crack_package.json` (schema `crack_package/1`): copy the shape from the `crack_package` block of `misen/profiles/examples/two_scene_dual_example.json` beside `plugin.json`. `front_door` is needed only when a work spec will be exported. Flags: `crack <command> --help`.

```text
crack compile-check --cards scene_cards.json --crack crack_package.json --novel manuscript.md
crack export-work-spec --cards scene_cards.json --crack crack_package.json --novel manuscript.md --layout-dir stage --out work_spec.json
crack preflight --spec work_spec.json --strict-prose
crack simulate --spec work_spec.json --turns 8
novel compile --cards scene_cards.json --project . --out book.md
```

- Without `--novel`, `compile-check` marks I5 `SKIP_NO_MANUSCRIPT` instead of passing it.
- `--layout-dir` makes stage continuity HARD in the export.
- `export-work-spec` re-runs the locked card gate and I1 to I8 and writes only when both pass (`export.cards_locked`, `export.compile_check` failures write nothing); `export.preflight_strict_prose` or `export.front_door_fields` failures write the file and exit 1. To change `work_spec.json`, change `crack_package.json` and export again.
- The package check and the spec check each see things the other cannot: a keyword-book key that is a substring of an image category passes `compile-check` and fails the spec check.
- `crack simulate` runs a 5-10 turn offline multi-turn simulation over `work_spec.json` (supports `--driver deterministic` or a custom JSON script) to diagnose ghostwriting, turn loops, keyword-book/cut trigger firing, and stat/ending reachability.
- `novel compile --project` reads only approved prose objects from `state.json`; `--scenes-dir` or `--manuscript` reads drafts (preview only).

## Invariants I1 to I8

| Id | Rule | What fails it |
|---|---|---|
| I1 | UTF-16 limits: prompt, starting sets, keyword book, trigger vocabulary, summary, detail, recommended question, creator comment | counts are UTF-16 code units, so Korean plus emoji overflow earlier than expected |
| I2 | keyword-book simultaneous activation, always-on notes included, at or under the cap | one utterance matching several notes |
| I3 | triggers map one to one to assets, slots match, zero expression clones | two triggers for one asset, cuts differing only in expression |
| I4 | zero user ghost-writing: no line, thought or action with a user token as subject (`당신`, `{{user}}`, `유저`, `플레이어`, protagonist name) in opening or prompt narration | NPC quotes that mention the user are allowed as claims |
| I5 | zero novel sequel transplant: no shingle of the sequel or novel-only block in prompt or opening | pasting a sequel paragraph |
| I6 | every `S##.disaster` and `S##.dilemma` in the window appears as a `source` in `npc_levers` or `hooks` | disaster never converted to pressure |
| I7 | every ledger token in the window (except novel-only) appears in prompt, keyword book or starting sets | a proper noun that exists only in the novel |
| I8 | `decision_fork.protagonist_choice_text` appears in no opening, whole or shingled | scripted protagonist choice |

Extra warning `F1_fork_options`: at least the floor of fork options, including engage, wait and leave. Recommended replies are distinct action sentences derived from the options. The final sentence of a compiled turn is an NPC action or world fact, never a question.

Fix map: I4 and I8, delete user actions and choice sentences from the opening. I5, remove sequel shingles. I6, add `source` to levers or hooks. I7, put the missing token in the keyword book. Spec checks: move backstory out of the template into the keyword book; quoted lines in the template go to `example_dialogs`; a prologue must stop on an open crisis, not a numbered menu; rename a category, situation or keyword that is a substring of another; reduce triggers by merging situations along state-change axes; make one opening hold fewer simultaneous keywords.

## Visual matrix: three blocks, zero expression clones

Slots are planned in three blocks, ratios come from the manifest `visual_matrix_policy` (illustrative split: A most, B about a fifth, C the rest):
- A dense state change: character, outfit, action, camera and emotion archetype all filled.
- B narrative turns and two-shot confrontations, prop hand-offs.
- C stage banners and prop or impact inserts without anatomy risk.

Volume comes from state change (action, prop, distance, camera), never from emotion variants of one picture: near-identical images read as one picture within ten turns and users leave.
Each slot ties to a card `location_id`, `props_used` and `disaster`; backgrounds come from the same stage layout. Do not add outfits or situations the story has no room for.
Trigger vocabulary has category, situation and combined limits; categories and situations are at least two characters without spaces or underscores. Substring overlap between keyword-book keys and image names makes one keyword pull an unrelated image.
I3 proves document consistency, and `crack simulate` + `trigger-probes` catch activation/trigger issues before registering.
