# Style audition: the owner picks from rendered samples

## Shortlist

1. Run `scene template-validate`, `scene template-show <id>`, `scene template-rights --template <id> --release-track <track>`, and `scene preflight --template-profile <id>`.
2. Drop any template blocked on the work's `release_track` or missing its base checkpoint.
3. Keep `3` (`2..4`) candidates visibly distinct at `360` px (line weight, colour key, flat vs painterly/semi-real) with one plain fit note each.

## Samples

- Render identical cuts across all candidates (`style_audition/work_spec.json` -> `crack preflight --compile` -> `scene plan` -> `scene studio`), varying **only** template style triggers:
  - Cut 1: representative character (`MCU`, hands `8..18%` frame height or out of frame, fixed `seed`).
  - Cut 2: main room (`empty_3d`) with the pivotal story prop (optional Cut 3: two-shot if relationship-driven).
- Inspect all 5 spots at 2.5x; if one cut has an anatomy defect, reroll that cut with a new seed across **all** candidates so defects never bias the vote.

## Before showing

- Shared muddy/dim lighting across all candidates: replace mood-only lighting words with an explicit key light on the face plus coloured secondary light and `"clear contrast"`.
- Black bars on landscape person cuts: positive tags cannot fix portrait-ref framing; add `negative_text` `"pillarboxed, letterboxed, black bars, black border, dark vignette, door frame, doorway, window frame"`.
- Scratchy hatching over skin/walls: crop at 100% vs unupscaled draft tier; native base grain means drop and replace the candidate, upscale-only grain means switch speed tier.
- Duplicate-looking candidates or missing lower garments/props: swap one family out and fix shared outfit/pose tags across all candidates (stop after 2 failed cause fixes and report).

## Showing the owner

- Present one contact sheet (columns `A, B, C`, rows = cuts, plus full-size files), plain visual notes + trade-offs (speed, rights, hand stability), your recommendation *after* the images, and agent-invented character traits the owner can change for free; then **stop**.
- On owner letter pick: record `style_template_id` in `project_manifest.json`, update canon pack, and proceed to 6-cut Stage-0 calibration (`qa.md`). On a mix: run at most 1 follow-up round (`<= 2` candidates).

## NEVER

- Ask the owner to describe a style in words before showing renders, vary pose/camera/seed across candidates, show track-blocked or `> 4` candidates, or treat your recommendation as the owner's pick.
