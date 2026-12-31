# Style audition: the owner picks from rendered samples

A work with no picked template starts here, before Stage-0 and before any batch. Do not ask the owner to name or describe a style: people choose by looking, and a wrong guess costs the whole first batch. Pick candidates yourself, render the same picture in each, show them side by side, and let the owner choose.

## Shortlist

1. `scene template-validate` lists every profile id on this machine (shipped and private rig).
2. For each plausible id: `scene template-show <id>` (look, base checkpoint, speed) and `scene template-rights --template <id> --release-track <track>`.
3. Drop a template that is blocked for the work's release track or whose base checkpoint is not installed (`scene preflight --template-profile <id>`).
4. Keep 3 (at least 2, at most 4) that differ from each other in a way a reader sees at 360 px: line weight, colour key, rendering (flat, painterly, semi-real). Choose for the work's genre, time of day and target. Write one plain sentence per candidate on why it could fit.

Fewer than 2 survive: say which were dropped and why, then render the survivor and ask the owner whether to go on with it or install another base.

## Samples

Every candidate renders the same cuts, so the only thing that changes is the style.

- Cut 1, the representative character: the non-player character the reader meets first or the cover character, in one action from the cut list. Medium close-up, hands either at 8 to 18% of frame height or out of frame.
- Cut 2, the place: the main room without people (`empty_3d`), with the prop the story turns on.
- Optional cut 3, a two-shot, only when the work sells on a relationship.

Hold fixed across candidates: character tags, outfit, action, camera, aspect, prose, and an explicit `seed` per cut. Template style triggers are the only prompt difference (`anima-prompts.md` for order and budgets).

Rendering:
1. Copy the work's `work_spec.json` to `style_audition/work_spec.json` and replace `media_matrix.cuts` with one entry per candidate and cut: `asset_id` `<template id>_c1`, `template`, `seed`, and the shared prompt fields. Leave the work's own spec untouched.
2. `python "<skill_dir>/scripts/misen.py" crack preflight --spec style_audition/work_spec.json --compile style_audition/compiled` writes `matrix_plan.json`.
3. `python "<skill_dir>/scripts/misen.py" scene plan --plan style_audition/compiled/matrix_plan.json --phase gate_a`, then `scene studio` with the same arguments.
4. Look at every sample at 2.5x on the five spots. Reroll a sample with a broken hand or face once, with a new seed applied to all candidates; a defect must not decide the vote.

Cost: 2 cuts times 3 candidates is 6 local renders. Say the count and the measured seconds per cut before rendering more.

## Before showing

A fault every candidate shares comes from the shared prompt, not from a style and not from the seed. The owner would then judge your lighting instead of the styles. Check these on the first round, fix the cause on one candidate with one change at a time, then rerender every candidate with the fix.

- Muddy, dusty or faded look across the board: the scene is lit by mood words alone ("night", "dim", "dark"). Name a key light and what it falls on ("warm desk lamp lighting her face clearly"), keep the mood in a second, coloured light, and add "clear contrast". Night stays night.
- Black bands down both sides of a landscape person cut: templates that draw from portrait reference images do this. Wording in the positive prompt does not fix it. Add `negative_text` "pillarboxed, letterboxed, black bars, black border, dark vignette, door frame, doorway, window frame" to the cut. Portrait cuts and empty rooms are not affected.
- Scratchy hatching over skin, cloth and walls: crop one sample per candidate at 100% and compare it with the same cut on a draft tier without upscaling. Hatching that is already in the small picture is that template's own grain; more steps or cleaner wording will not remove it. Replace the candidate and tell the owner which one was dropped and why. Hatching that appears only after upscaling is the tier's: change the tier.
- Two candidates that come out as the same picture share a base and references: keep one and bring in a different family.
- A bare-legged look under a long top, a missing prop: the outfit or pose line is underspecified. Fix the line for all candidates.

Stop after two cause fixes that leave the fault in place, show what you have, and say what is wrong with it.

## Showing the owner

One message, in the owner's language:
- a contact sheet: candidates as columns labelled A, B, C, cuts as rows, the same size, plus the full-size files;
- under each label, plain words on what the eye sees (line, colour, mood) and anything that limits it: slower render, a licence note, weak hands. No template ids alone, no node terms;
- your own recommendation and the reason, stated after the pictures;
- what else the owner may change now for free: hair, age, build, outfit of the character shown. These were your inventions, so mark them as such.

Then stop. The owner answers with a letter, a mix ("B, but the colours of A") or none.

- A letter: record the template id as `style_template_id` in `project_manifest.json`, note the character changes in the canon pack, and go on to Stage-0 with that template.
- A mix: one more round with at most 2 candidates built toward the mix.
- None, twice: stop rendering and ask what is missing in the owner's own words or for a reference picture.

Audition samples are not Stage-0 cuts and are not deliverables. They enter the work only by passing QA like any other cut.

## NEVER

- Ask the owner for a style in words before showing pictures: the answer is a guess and the batch is the price.
- Change character, pose, camera or seed between candidates: the owner then compares pictures, not styles.
- Show a candidate the release track blocks: the pick cannot ship.
- Show more than 4 candidates or more than 3 cuts each: choice gets worse, not better.
- Count your own recommendation as the pick: the owner picks.
