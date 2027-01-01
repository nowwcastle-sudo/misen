# Command index and node terms

`python "<skill_dir>/scripts/misen.py" scene <command> ...` (JSON; exit `0` pass, `1` defect/blocked, `2` input error, `3` `qa` pending or `studio` ComfyUI unavailable).

## Command Matrix

| Command | Key arguments | Reference |
|---|---|---|
| `preflight` | `[--url] [--comfy-root] [--models-root] [--template-profile]` | `colab-and-batch.md` |
| `canon` | `--tags [--prose] [--shot-kind 1p\|2p\|empty_3d] [--template-profile]` | `anima-prompts.md` |
| `prompt-lint` | `--character --costume --background` or `--forbid-expression-clones --plan`; `[--identity-lock --char-id --outfit]` | `anima-prompts.md`, `consistency.md` |
| `template-show` / `template-validate` | `<template> [--full]` / `(none)` | `anima-prompts.md` |
| `template-rights` / `template-audit-licenses` | `--template --release-track [--asset-manifest]` / `[--models-root]` | `rights-and-licensing.md` |
| `guard` | `--graph --template-profile [--strict] [--allow-candidates] [--out]` | `graph-guards.md` |
| `plan` / `studio` | `--plan --phase gate_a\|gate_b [--probe-server]` / `[--url --resume --qa-receipt]` | `colab-and-batch.md` |
| `colab` | `--task --script <job.py> [--live --billing-approved --max-compute-units --max-wall-minutes]` | `colab-and-batch.md` |
| `composite` / `inpaint-check` | `--plate --character --mask --out` / `--original --result --mask [--crop]` | `compositing.md`, `hands-inpaint.md` |
| `qa` | `--image\|--batch-dir\|--calibrate [--gate-1a --relative-baseline --anatomy-boxes --holistic-verdict --grid-out]` | `qa.md` |
| `record-owner-verdict` | `--image --verdict PASS\|REJECT --summary ... [--out *.holistic.json]` (owner-only HMAC) | `qa.md` |
| `typeset` / `encode-webp` | `--image --title --out [--preset --badge --font-role --allow-ui-overlap]` / `--input --out --require-lossless` | `typesetting-and-delivery.md` |
| `stage` | `--stage-spec --out` / `--verify-manifest` | `misen-canon` |

## Node & Model Terms

- **LoRA**: character/outfit/style weight adapter. **RefAdapter v2 / SnapRef**: single-character / two-shot stitch reference conditioning.
- **LLLite**: depth/lineart/inpaint structural patch (`end_percent <= 0.45`, 16-px crop alignment).
- **NAG**: normalized attention negative guidance active at CFG 1. **`mod_w_profile`**: modulation guidance (`off` under RefAdapter).
- **PixelDecoder x2 / PixelHeadTap**: calibration-only 2x decode head (production locks to `VAEDecode + Lanczos 2K`).
- **Spectrum / SMC alpha / EasyCache**: step-forecasting sampler patch (`adaptive_smc_alpha: 0.2`; EasyCache disabled).
