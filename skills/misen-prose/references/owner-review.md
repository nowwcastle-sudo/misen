# Owner review: blueprint and checkpoints

## Checkpoints

| Id | Trigger | Deliverable shown | Stop rule |
|---|---|---|---|
| C1 | Cards locked, pre-draft | `BLUEPRINT.md` (`<= 4` questions + recommended defaults & change cost) | Always stop |
| C2 | Drafts pass 4 passes + review | `novel compile --project . --cards <scene_cards.json> --out book_preview.md`, gate summary, minors | Skipped only if owner said "run to the end" |
| C3 | Package exported, pre-batch | Front door, openings, cut list, rendered style samples (`style-audition.md`) | Always stop; owner picks style from images |
| C4 | Pre-private registration | Exact `work_spec.json` text, triggers, `simulate` summary | Always stop |
| C5 | Pre-publication / age sign-off | Owner-only commands with concrete paths (no `<...>` placeholders) | Owner executes |

## Blueprint

- `BLUEPRINT.md` renders `scene_cards.json` (+ `crack_package.json`) in plain owner language (no gate IDs, exit codes, or hashes in sections 1-7).
- Fixed 9 sections: (1) At a glance, (2) Reader promise, (3) Cast & speech levels, (4) Scene timeline & forks, (5) Spoilers: hidden facts & ending, (6) Story-chat user seat/clock/endings, (7) Image plan (flag agent-invented looks), (8) Gate status & cuts/additions, (9) Open decisions + defaults.
- When built from the owner's material (`cards-and-stage.md`), mark owner-authored vs agent-added elements across sections 1-5 and record `source_mode` in section 8.
- Cast/order/turn feedback returns to `prose cards` + blueprint update before `misen project approve`.

## Owner-only commands

- Print exact copy-paste commands without unreplaced `<...>` brackets (PowerShell parses `<` as redirection):
  - Local package build: `python "skills/misen-prose/scripts/misen.py" release --project . --target novel`
  - Visual verdict & age review (due only after `launch-ops.md` image inspection): `scene record-owner-verdict` and `crack approve-gate-a`.
