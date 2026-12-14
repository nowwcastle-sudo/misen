# Custom-node graph guards

Node names below (NAG, LLLite, mod_w_profile, pixel head tap, spectrum, SMC, easy-cache) are defined in `commands.md`, Node and model terms.

## Contract

`python "<skill_dir>/scripts/misen.py" scene guard --graph g.json --template-profile <id> [--strict] [--out fixed.json]`
- Exit 0 pass (fixes listed), 1 unfixable or first violation under `--strict`, 2 input error.
- `--allow-candidates` lifts the decoder lock for Stage-0 calibration runs only.
- The JSON carries `environment` (`match`, `drift` or `unknown`): the constants below were measured on ComfyUI 0.47.x with the Anima preview base on an 8 GB card. On `drift`, re-measure before trusting them.

| # | Rule | Automatic handling |
|---|---|---|
| 1 | NAG and reference adapter v2 never share a graph | remove NAG, rewire MODEL |
| 2 | `ref_guidance > 1.0` requires `ref_end <= 0.60`, and the pixel decoder needs at least 2 unskipped final steps; 1P default `ref_guidance` is 1.0 | clamp `ref_end`, read tail steps |
| 3 | `mod_w_profile = off` with a reference adapter or aesthetic-family templates; pure LoRA uses the skip variant | replace every such node |
| 4 | pixel decoder x2 forbids two or more conditioning area or mask regions; place subjects with 3D camera `shift_x` and LLLite | fall back to VAE decode plus Lanczos |
| 5 | chain order: model, template LoRA, reference adapter, LLLite, pixel head tap, spectrum, pixel decode; LLLite `end_percent <= 0.45`; easy-cache off; SMC alpha 0.2 | rewire chain, clamp, remove easy-cache |
| 6 | no concurrent engine, non-python CUDA or second python CUDA process on an 8 GB card | block, do not fix |
| 7 | only nodes in the profile's `verified_capabilities`; decoder candidates only under `--allow-candidates` | strip nodes |

## Decisions

- A static check cannot prove a whole stack is conflict-free. For a new profile or node set, add one component at a time to a plain-CFG baseline (NAG, modulation, SMC, reference, LLLite, pixel decoder) so a blotch can be attributed to one component.
- Decoder verdict, measured 2026-12 (Anima preview base, ComfyUI 0.47.x, pixel decoder x2, four style families at 6 cuts each): the decoder raised flat-region noise 1.9 to 2.5x with patch blotches, double hair lines and knit collapse. VAE decode plus Lanczos 2K passed relative QA 24/24 against 16/24. Production decode is therefore VAE plus Lanczos. The verdict applies only to that decoder build and base; it does not transfer to a turbo or different base.
- Re-measure when the decoder node, base checkpoint or ComfyUI major version changes (`environment.status: drift`): render the same 6 seeds per family under both decodes (guard with `--allow-candidates` for the decoder arm), run `scene qa --calibrate` on the VAE arm, then `scene qa --relative-baseline` on both arms and compare flat noise and pass counts. Keep both reports as the receipt for the new verdict.

## NEVER

- Use the x2 pixel decoder for production: it failed a third of relative QA on every family measured.
- Edit a graph to get past a guard: receipts would describe a graph that never ran.
- Run a second CUDA process beside a render on an 8 GB card: the render runs out of memory midway.
