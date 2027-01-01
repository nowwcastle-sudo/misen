# Batches and paid GPU (Colab)

```text
python "<skill_dir>/scripts/misen.py" scene preflight [--url http://127.0.0.1:8188] [--template-profile <id>]
python "<skill_dir>/scripts/misen.py" scene plan --plan matrix_plan.json --phase gate_a [--probe-server]
python "<skill_dir>/scripts/misen.py" scene studio --plan matrix_plan.json --phase gate_a [--resume]
python "<skill_dir>/scripts/misen.py" scene colab --task trellis2_glb|anima_lora_train|comfy_batch_farm --script <job.py>
```

## Local Batch Pipeline (`plan` -> `studio`)

- `crack preflight --spec work_spec.json --compile <dir>` emits `matrix_plan.json` (`gate_a` = cover + first 16 cuts; `gate_b` unlocks only when every `gate_a` cut reaches `final_ok`).
- `scene plan --probe-server` probes live ComfyUI `/system_stats` (`safe_flags`) and `/object_info` sockets, falling back cleanly to `templates_registry.json` / Ring 0 `ANIMA_BASE` when offline without `ConnectionRefusedError`, and attaches Laplace pose-defect warnings.
- Run `scene prompt-lint --forbid-expression-clones --plan matrix_plan.json` before rendering; `--resume` reuses only hash-verified checkpoints (`spec_hash`, `seed`, `anchor_hash`).
- `two_shot_masked` runs 2 masked SnapRef face passes; pipeline cuts (`pipeline: "<name>"`) forbid `anchors` and CFG `1.0` age-gated presets.
- Exit codes: `0` rendered, `1` defect/conflict/`gate_a` incomplete (or WebP cap overflow -> lower detail LoRA, never resolution), `2` input error, `3` ComfyUI unreachable or node schema mismatch.

## Paid GPU (`scene colab`, Dry-Run Default)

| Task | Default GPU | Mandatory Live Gate |
|---|---|---|
| `trellis2_glb` | `L4` | 1-mesh canary first; stop after 2 same-cause failures |
| `anima_lora_train` | `L4` / `A100` | Explicit cost estimate + owner approval; creative non-PII data only |
| `comfy_batch_farm` (`>= 150` cuts) | `L4` | Calibrated Stage-0 + 10-cut sample + `--canary-receipt` (`< 14` days) |

- Live execution requires `--live --billing-approved --max-compute-units <N> --max-wall-minutes <=180` and exact `--gpu` (`T4|L4|G4|H100|A100`).

## NEVER

- Hand-edit `matrix_plan.json`, ship expression clones, add `--live` without billing approval, or leave orphan Colab sessions (`--verify-sessions` required).
