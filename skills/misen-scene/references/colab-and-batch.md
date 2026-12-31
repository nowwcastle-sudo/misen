# Batches and paid GPU (Colab)

## Contract

### Before rendering: `scene preflight`

`python "<skill_dir>/scripts/misen.py" scene preflight [--url http://127.0.0.1:8188] [--template-profile <id>]`
- Exit 0 ready, 1 a check failed, 2 input error. Each check in `checks` (`python_modules`, `comfyui`, `studio_node`, `models_root`) carries `ok` and a `fix`. Only `http` and `https` URLs are allowed (`file://` is blocked).
- ComfyUI down: start it, or point `--url` / rig `comfy.api_url` at the running one. Studio node missing: install or update the custom node that provides it, restart ComfyUI. Models root missing: set `comfy.models_root` in the rig. Pillow, numpy or aiohttp missing: install them into the visual python or set `python.visual` (`misen rig show`).
- A template whose base checkpoint is not installed cannot be rendered; pick another profile with `scene template-show`, or install the base, rather than editing the plan.

### Batch (`scene plan`, `scene studio`)

1. A compiled `matrix_plan.json` (`spec_hash`, `source_dir`, `title`, `assets[{asset_id, kind, phase, seed, safety, template, aspect, anchors, base_prompt}]`) is written by `crack preflight --spec work_spec.json --compile <dir>` as `<dir>/matrix_plan.json` (`crack init-spec` scaffolds an empty spec; a single cover is a 1-asset plan). Without a `phase`, the cover and the first 16 cuts are `gate_a`.
2. `scene plan --plan matrix_plan.json --phase gate_a` returns the graphs without rendering. Ring 0 templates with a `"default"` pipeline (such as `ANIMA_BASE`) work standalone even without ComfyUI or Ring 1 overrides.
3. `scene studio --plan matrix_plan.json --phase gate_a` renders, cover first, and discovers `SaveImage` output nodes dynamically. Review with `references/qa.md` and the five spots; the QA receipt records `final_ok` per cut.
4. `gate_b` opens only when every `gate_a` cut is `final_ok`. After an interruption add `--resume` (reuses only reviewed outputs with the same `spec_hash`, seed and anchor hashes).
5. Two-shot face inpaint: `composition: "two_shot_masked"` with exactly two `face_inpaint` sets; masks match output size. Hand rescue happens outside the batch, once (`references/hands-inpaint.md`).
6. Two-pass recipe instead of the engine node: a cut with `pipeline: "<name>"` is drawn by that recipe of its template's profile (`scene template-show <template>` lists them under `pipelines`). The recipe adds the style triggers, quality tags, clothing guard and base negatives; write `character` in the template's own tag format. One person: the usual fields. `composition: "two_shot"`: the usual fields describe the whole frame, and `regions: [left, right]` holds one description per person. Tier 4 `empty_location` / `prop`: `bg` only. Exit 2 for an age-gated `safety`, a cover or ending that is not a one-person cut, `anchors`, or an aspect the recipe lacks: its refine pass runs at CFG 1.0 and ignores negatives.
7. `scene studio` exits 0 rendered; 1 failed render or graph conflict (also when `gate_b` is requested before every `gate_a` cut is reviewed: review or reroll `gate_a` first); 2 input error; 3 ComfyUI unreachable or a node contract differs (JSON `ok: false` with `error`, no `gate_1a` key): run `scene preflight` and follow its fixes.
8. A WebP byte-cap failure (exit 1) means too much high-frequency detail: lower that cut's detail LoRA instead of reducing resolution.

### Paid GPU (`scene colab`, optional)

| Job | Where | Default GPU | Limits |
|---|---|---|---|
| stage, 5 passes, 6-cut calibration, single QA | local | none | none |
| TRELLIS.2 textured mesh | Colab `--task trellis2_glb` | L4 | expand after the first success; two failures of one cause mean manual or stock assets |
| LoRA training | Colab `--task anima_lora_train` | L4 or A100 | cost estimate for one run, then approval |
| 150 or more cuts | Colab `--task comfy_batch_farm` | L4 | only after calibration and a 10-cut sample pass |

- Default is a dry run that prints the exact `colab run` argv. Exit 2 means an approval, cap or canary gate is missing and nothing ran; exit 1 is a failed run or a permission error.
- Live runs need `--live --billing-approved`, a finite `--max-compute-units` above 0 and an integer `--max-wall-minutes` of at most 180. `--batch-count` above 1 needs a `--canary-receipt` (`batch_count: 1`, `qa_passed: true`, `script_sha256`) younger than 14 days.
- `--gpu` must be exactly `T4`, `L4`, `G4`, `H100` or `A100`: the colab CLI silently maps unknown values (`A100-80GB`, `l4`) to A100 and bills it, so the runner raises instead.

## Decisions

- Ask before a batch: does this template have a Stage-0 baseline (without one relative QA stalls and `gate_b` never opens)? Is the first batch small enough to measure yield? Zero expression clones? If any answer is no, do not render.
- Detect expression clones before rendering: `scene prompt-lint --forbid-expression-clones --plan matrix_plan.json` (assets with `char_id`, `outfit`, `action`, `camera`, `location_id`, `block` are judged precisely).
- The colab CLI has no compute-unit cap of its own; the real cap is the time cap plus checking the balance first. `colab run --timeout` is a no-output wait (CLI default 30 s); pass the whole time cap so quiet stages are not cut.
- Payloads that contain private paths, configured sensitive keywords, national ids, emails or credentials raise a permission error: send creative, non-identifying material only (policy: `PRIVACY.md` at the misen repository root).

## NEVER

- Hand-edit `matrix_plan.json`: a `spec_hash` mismatch invalidates receipts and checkpoints.
- Edit graphs to get past a node contract: receipts would describe a graph that never ran.
- Ship expression-only clones (same pose and camera, only the face changed): they read as one picture in the first turns.
- Add `--live` to see what happens: the dry run prints the exact argv for free, and charges are irreversible.
- Leave a session running: after every run, success or not, stop it and confirm zero orphans with `--verify-sessions`; a failed session query counts as failure, never as zero. A changed `spec_digest` refuses to run.
