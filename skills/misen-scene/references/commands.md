# Command index and node terms

Look-up file: load it only to find an argument or a node term. Decisions, gates and failure handling live in the reference named in the last column.

## Contract

Every command is `python "<skill_dir>/scripts/misen.py" scene <command> ...` and prints JSON; `--out <file>` (`--report` for `colab`) also writes it. `--help` on any command prints the full flag list.
Exit 0 pass, 1 defect or blocked, 2 input error. Exit 3 exists only for `qa` (Gate 1A evidence pending) and `studio` (ComfyUI unreachable or its node contract differs).

| Command | Required, then common optional arguments | Details |
|---|---|---|
| `preflight` | `[--url] [--comfy-root] [--models-root] [--template-profile]` | `colab-and-batch.md` |
| `canon` | `--tags`; `[--prose] [--shot-kind 1p\|2p\|empty_3d] [--template-profile] [--character-tag] [--weight-policy clamp\|error]` | `anima-prompts.md` |
| `prompt-lint` | `--character --costume --background` (not needed with `--forbid-expression-clones --plan` alone); `[--canonicalize] [--identity-lock --char-id --outfit] [--release-track --asset-manifest]` | `anima-prompts.md`, `consistency.md` |
| `template-show` | `<template>`; `[--full] [--check-hash]` | `anima-prompts.md` |
| `template-validate` | none | `anima-prompts.md` |
| `template-rights` | `--template --release-track`; `[--asset-manifest]` | `rights-and-licensing.md` |
| `template-audit-licenses` | `[--models-root] [names ...]` | `rights-and-licensing.md` |
| `guard` | `--graph --template-profile`; `[--strict] [--allow-candidates] [--out fixed.json]` | `graph-guards.md` |
| `plan` | `--plan --phase gate_a\|gate_b` | `colab-and-batch.md` |
| `studio` | `--plan --phase`; `[--url] [--resume] [--qa-receipt]` | `colab-and-batch.md` |
| `colab` | `--task`; dry run by default; live needs `--live --billing-approved --max-compute-units --max-wall-minutes` | `colab-and-batch.md` |
| `composite` | `--plate --character --mask --out`; `[--stage-manifest --object-id --foreground-color --contact-ao]` | `compositing.md` |
| `inpaint-check` | `--original --result --mask`; `[--crop x0,y0,x1,y1] [--passes]` | `hands-inpaint.md` |
| `qa` | one of `--image`, `--batch-dir`, `--calibrate`; `[--kind] [--gate-1a --relative-baseline --anatomy-boxes --holistic-verdict]` | `qa.md` |
| `typeset` | `--image --title --out [--size WxH]`, or `--plan --phase` | `typesetting-and-delivery.md` |
| `encode-webp` | `--input --out`; `[--require-lossless] [--max-bytes]` | `typesetting-and-delivery.md` |
| `stage` | renders the 3D room plates | sibling skill misen-canon |

Outside `scene`: `contract seal`, `submit` and `judge run` (the judge chain, `qa.md`; `submit` exits 3 for a quarantined beat); `rig show` (Ring 1 settings and the visual python).

## Node and model terms

Each term is defined here only; the other references use the bare name.
- LoRA: a small trained add-on that teaches the model one character, outfit or style.
- Reference adapter v2: holds a character from a reference image. SnapRef: its stitch mode for two characters in one two-up frame.
- LLLite: a lightweight ControlNet-style adapter that steers by depth or line art; its inpaint patch steers a redrawn region.
- NAG, normalized attention guidance: a negative-guidance node that still works at CFG 1.
- mod_w_profile: the weight profile of modulation guidance; `off` disables it.
- Pixel decoder x2: a learned decode head that upscales 2x; the pixel head tap is the hook that feeds it.
- Spectrum: a sampler patch that predicts some model steps to save time. SMC alpha: its adaptive CFG-correction gain.
- Easy-cache: a step-caching node.
