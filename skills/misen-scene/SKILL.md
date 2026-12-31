---
name: misen-scene
description: Generate, QA, add title and speech-bubble lettering to, and deliver anime scene art (webtoon covers, thumbnails, panels) with local ComfyUI and Anima. MUST use for prompt tidy-up, inpaint hands, character consistency, graph guard or node conflict, Stage-0 baseline QA, typeset, VP8L WebP, LoRA licence, Colab training - e.g. "웹툰 표지", "말풍선", "썸네일", "손 고치기", "캐릭터 일관성". Not for story text (misen-prose) or room layout (misen-canon).
---

# misen-scene

Needs the misen plugin package (exit 2 prints fix) and ComfyUI; `scene preflight` checks `safe_flags` (bans `fp16_accumulation`) and loopback (`http`/`https` only).
Run `python "<skill_dir>/scripts/misen.py" scene <command>` (JSON; flags: `references/commands.md`).

## Terms (defined here only)

- Ring 0: shipped defaults. Ring 1: private rig over them.
- Track A: public growth. Track B: original unreleased. external_novel_webtoon: external serial.
- gate_a: cover + first 16 cuts; gate_b: rest, opens after gate_a passes.
- Stage-0: 6 owner-approved cuts of one template, the QA baseline.
- Signed plate: optional 3D background hash-bound to its stage manifest.
- Five spots, 2.5x: fingers; wrists/elbows; feet at lower edge; neck/shoulders/face; arms in same-colour cloth.

## Before touching anything

1. Style picked from samples? No: `style-audition.md` first.
2. Hand < 8% of frame height? Recompose; no seed or inpaint fixes it.
3. Stage-0 baseline present? None: first-run path, never a pass.
4. Reads at 360 px wide with right 17% covered by UI?
5. Track B or unreleased? Nothing leaves the machine; unrecorded/non-commercial assets block.
6. Master or delivery file? Lettering goes only on the delivery file.

## Route

| Task | Command | MANDATORY: `references/<file>` |
|---|---|---|
| First render of session | `preflight` | none (`safe_flags`, fixes) |
| No style picked yet | `template-show`, `studio` | `style-audition.md` |
| Prompt, 2-pass `set_area`, no-ref | `canon`, `prompt-lint`, `template-show` | `anima-prompts.md` |
| Character drift | `prompt-lint --identity-lock` | `consistency.md` |
| Graph conflicts, custom nodes | `guard` | `graph-guards.md` |
| LoRA, font or asset rights | `template-rights` | `rights-and-licensing.md` |
| Character onto plate | `composite` | `compositing.md` |
| Broken hand | `inpaint-check` | `hands-inpaint.md` |
| QA, baseline, lightbox (`--embed` opt-in) | `qa` | `qa.md` |
| Title (`--preset`/`--badge`/`--font-role`), WebP | `typeset`, `encode-webp` | `typesetting-and-delivery.md` |
| Render, batch, optional GPU/training | `plan`, `studio`, `colab` | `colab-and-batch.md` |

Load only the row's file (plus `commands.md` for lookups); do NOT load others.

## Decision tree: a bad cut

- Hand < 8% of height: closer or out of frame (`hands-inpaint.md`).
- Same pose fails 3 seeds: change pose (`hands-inpaint.md`).
- Only hands wrong, rest >= 4/5: one inpaint, then `inpaint-check` (`hands-inpaint.md`).
- Face/outfit drifts: identity lock (`consistency.md`).
- Background drifts: composite onto signed plate (`compositing.md`).
- Soft template fails sharpness: relative baseline (`qa.md`).
- Same cause fixed twice, still failing: stop that method.

## Example

~~~text
python "<skill_dir>/scripts/misen.py" scene qa --image out/cut_07.png --kind card --gate-1a --relative-baseline stage0/baseline.json --lightbox-out out/qa/box.html
~~~

Exit 0 pass, 1 defect, 2 input error, 3 pending evidence or no ComfyUI.

## NEVER (cross-cutting; references point here)

- Send Track B or unreleased art to external models or edit tools.
- Inpaint a cut twice: second pass redraws first patch and fails `inpaint-check`.
- Restate appearance beside a reference lock: text fights the reference.
- Count your own look as approval: owner approves (`author: "owner"`).
- Let a diffusion model draw lettering or overwrite a master with `typeset`.
- Skip Colab dry run, billing approval or time cap: charges are irreversible.
