---
name: misen-scene
description: Generate, QA, add title and speech-bubble lettering to, and deliver anime scene art (webtoon covers, thumbnails, panels) with a local ComfyUI workflow and the Anima anime model. MUST use for prompt tidy-up, inpaint hands, character consistency, ComfyUI graph guard or node conflict, Stage-0 baseline QA, typeset, VP8L WebP, LoRA licence, Colab training - e.g. "웹툰 표지", "말풍선", "썸네일", "손 고치기", "캐릭터 일관성". Not for story text (misen-prose) or room layout (misen-canon).
---

# misen-scene

Needs the misen plugin package (missing: launcher exits 2 with the fix) and ComfyUI; `scene preflight` checks the rest.
Run `python "<skill_dir>/scripts/misen.py" scene <command>` (`<skill_dir>`: this folder; JSON out; arguments and node terms: `references/commands.md`).

## Terms (defined here only)

- Ring 0: shipped defaults. Ring 1: a private rig over them.
- Track A: public growth. Track B: original unreleased. external_novel_webtoon: external serial.
- gate_a: cover plus first 16 cuts; gate_b: the rest, opens when all gate_a cuts pass.
- Stage-0: 6 owner-approved cuts of one template, the QA baseline.
- Signed plate: 3D background bound by hash to its stage manifest.
- Five spots, at 2.5x: fingers; wrists and elbows; feet at the lower edge; neck, shoulders, face; arms lost in same-colour cloth.

## Before touching anything

1. Style picked by the owner from samples? No: `style-audition.md` first.
2. Hand under 8% of frame height? Recompose; no seed or inpaint fixes it.
3. Stage-0 baseline for this template? None: first-run path, never a pass.
4. Does the cut read at 360 px wide with the right 17% covered by UI?
5. Track B or unreleased? Nothing leaves the machine; unrecorded or non-commercial assets block.
6. Master or delivery file? Lettering goes only on the delivery file.

## Route

| Task | Command | MANDATORY: read all of `references/<file>` |
|---|---|---|
| First render of a session | `preflight` | none (prints fixes) |
| No style picked yet | `template-show`, `studio` | `style-audition.md` |
| Prompt tidy-up, profile | `canon`, `prompt-lint`, `template-show` | `anima-prompts.md` |
| Character drift | `prompt-lint --identity-lock` | `consistency.md` |
| Graph conflicts, custom nodes | `guard` | `graph-guards.md` |
| May this LoRA, font or asset ship? | `template-rights` | `rights-and-licensing.md` |
| Character onto a signed plate | `composite` | `compositing.md` |
| Broken hand | `inpaint-check` | `hands-inpaint.md` |
| QA, baseline, judges | `qa` | `qa.md` |
| Title, bubbles, delivery file | `typeset`, `encode-webp` | `typesetting-and-delivery.md` |
| Render, batch, GPU, training | `plan`, `studio`, `colab` | `colab-and-batch.md` |

Load only the row's file (plus `commands.md` for lookups); do NOT load any other.

## Decision tree: a bad cut

- Hand under 8% of frame height: camera closer or hand out of frame (`hands-inpaint.md`).
- Same pose collapses on 3 seeds: change the pose, not the words (`hands-inpaint.md`).
- Only hands wrong, rest at least 4/5: one inpaint, then `inpaint-check` (`hands-inpaint.md`).
- Face or outfit drifts between cuts: identity lock (`consistency.md`).
- Background differs between cuts: composite on the signed plate (`compositing.md`).
- Sharpness fails on a soft template: relative baseline, never a fixed cutoff (`qa.md`).
- Same cause fixed twice and still failing: stop that method.

## Example

~~~
python "<skill_dir>/scripts/misen.py" scene qa --image out/cut_07.png --kind card --gate-1a --relative-baseline stage0/baseline.json
~~~

Exit 0 pass, 1 defect, 2 input error, 3 pending evidence or no ComfyUI.

## NEVER (cross-cutting; references point here)

- Send Track B or unreleased art to an external model or edit tool: it stops being unreleased.
- Inpaint a cut twice: the second pass redraws the first patch and `inpaint-check` fails.
- Restate appearance in prose beside a reference lock: text fights the reference and faces drift.
- Count a judge PASS, or your own look, as approval: the owner approves.
- Let a diffusion model draw lettering: Hangul collapses. Masters stay text-free.
- Skip the Colab dry run, billing approval or time cap: charges are irreversible.
