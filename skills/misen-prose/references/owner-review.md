# Owner review: blueprint and checkpoints

A gate PASS says the text meets its contract. It does not say the owner wants this story. The owner reads a blueprint and answers at each checkpoint below; work the owner has not seen is not finished.

## Checkpoints

| Id | When | Show the owner | Then |
|---|---|---|---|
| C1 | cards locked, before any draft | `BLUEPRINT.md` | stop until the owner answers |
| C2 | every beat judged, before compile | reading copy, verdict table, open minors | stop unless the owner already said to run to the end |
| C3 | package exported, before the image batch | title, intro, tags, target, rating, openings, cut list, style samples | stop: the owner picks the style from the samples |
| C4 | before private registration | the exact text and settings that go in | stop |
| C5 | before publication | owner-only commands (below) | the owner acts |

Rules:
- One message per checkpoint: what was made, where to read it, then at most four questions. Give each question a recommended answer and what a change costs.
- Everything not asked is a default. List the defaults under "Open decisions" so the owner can overrule them later.
- Style at C3: never ask for it in words. Render the same sample in a few fitting templates and let the owner pick from the pictures (misen-scene, `style-audition.md`).
- "Run to the end" skips C2 only. C1, C3 and C4 always stop: redoing a draft, an image batch or a registration costs far more than one answer.
- Collect feedback first, then fix and submit once. Every `submit` spends an attempt (`gate-loop.md`).
- Feedback on cast, order, turn or ending: back to step 1, re-lock, rewrite the blueprint, re-seal. Feedback on wording: pass 3 or 4.
- A REJECT that arrives while a checkpoint is open: report it there and fix it with the owner's answers, in one submission.

## Blueprint

`BLUEPRINT.md` in the project folder, in the owner's language. It is a rendering of `scene_cards.json` (and `crack_package.json` once it exists), never a second source: change the cards, then rewrite it.

Sections, in this order:
1. At a glance: one-line premise, genre, form and length, release track, place and time span.
2. What the reader gets: the experience promised and the question the story asks.
3. Cast: name, position, want, how each one presses on the hero, speech level.
4. Scenes: per scene the time, what happens, and the fork at its end.
5. Hidden facts and the ending, marked as spoilers.
6. Story-chat shape (`dual`, `crack_compile`): where the user sits, what only the user may do, clock, starts, which endings stay open.
7. Image plan: cover and cut list; mark every value the agent invented (outfits, looks).
8. Status: each check that ran, with its result; what is not made yet.
9. Open decisions: question, current value, cost of changing it.

When the work started from the owner's material (a topic, notes or a draft; `cards-and-stage.md`, Source), mark in sections 1 to 5 what is theirs and what you added, and put the draft mode and every cut or added scene in section 8.

Write sections 1 to 7 in plain words: no gate ids, card field names, exit codes or file hashes. Explain a trade term the first time it appears. Update the blueprint whenever cards or package change, and say what changed.

Reading copy for C2: `novel compile --cards scene_cards.json --scenes-dir approved --out book_preview.md` after `materialize`.

## Owner-only commands

Print each one with when it is due and what it does. Never hand over a bare command line with a placeholder in it: say which part the owner replaces. In PowerShell an unreplaced `<...>` is a parse error.

- Signature. Due only when a required beat has a host-reported PASS and no gate-spawned PASS; try `judge run` first, because a gate-spawned PASS needs no signature. `release` writes `release/<target>/` on this machine and publishes nothing.
  ```
  ssh-keygen -Y sign -n misen-release-v1 -f <path to the owner's private signing key> head.txt
  M release --project . --target novel --ssh-sig head.txt.sig
  ```
- `crack approve-gate-a` and publication. Due at the end of `launch-ops.md`, after images pass and the private room is checked. Say so when printing them, so the owner does not read them as the next step.
