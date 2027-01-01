# Anima prompts and template profiles

```text
python "<skill_dir>/scripts/misen.py" scene canon --tags "<tags>" [--prose "<spatial_prose>"] --shot-kind 1p|2p|empty_3d [--template-profile <id>]
python "<skill_dir>/scripts/misen.py" scene prompt-lint --character "<tags>" --costume "<tags>" --background "<tags>" [--canonicalize]
python "<skill_dir>/scripts/misen.py" scene template-show <template> [--full]
python "<skill_dir>/scripts/misen.py" scene template-validate
```

## Anima Dual-Encoder Mechanics & Canonical Order

| Axis | Rule & Quantitative Invariant |
|---|---|
| Dual encoder | Qwen3 resets weights to `1.0`; `(tag:w)` scales post-RMSNorm 6-layer T5 (`0.85..1.35`, `<= 3` tags `> 1.20`; clip `> 2.0`, reject `<= 0`/NaN, escape `\(` `\)`) |
| Slot order | `[quality, meta, score, year, safety] [count] [character] [copyright] [@artist] [general tags]` + `\n` + `[English spatial prose]` |
| Case & stripping | Lower-case spaced tags (keep `score_*` and `mandatory_style_triggers` exact); ref-locked cuts strip appearance/outfit from prose |
| `1p` budget | `<= 22` general tags, `<= 3` sentences / `48` words (`128/144` Qwen/T5 tokens); gaze + action + hand contact |
| `2p` budget | `<= 30` general tags, `<= 6` sentences / `88` words (`192/208` tokens); explicit left/right `regions` + occlusion |
| `empty_3d` budget | `<= 18` general tags, `<= 3` sentences / `44` words (`104/112` tokens); inserts `no humans`, rejects person tags |

## Staging, Hands, Pipelines & Safety Presets

| Rule | ❌ Failure Default | ✅ Counter-Structure |
|---|---|---|
| Hand scale & role | `< 8%` frame height or two-hand compound grip | `8..18%` frame height (`MCU`/`MS` 50-80 cm 3/4 POV); 1 hand acts on opaque prop, other rests/out |
| Heroine silhouette & light | High-collar black tunic + yellow lamp tint on face | Open collar/collarbone margin + contrasting layers; neutral/cool key light + intrinsic rose-coral blush |
| Negatives (`build_family_negatives`) | Stacking 40+ suppressors or copying sibling brakes | Compact `negative_scene` (`extra fingers, missing fingers, fused fingers, twisted wrists`) + non-empty `quality_neg` |
| Safety (`--safety`) | `safe_alluring`/`adult_private` on CFG `1.0` pass | `safe_clothed`; `safe_alluring` (`stage1.cfg >= 3.8`, `stage2.cfg >= 1.5` or `denoise <= 0.42`); `adult_private` forbids CFG `<= 1.0` |
| Pipeline & 8 GB VRAM | `fp16_accumulation` or dropping SnapRef on 8 GB | `fp8_e4m3fn` + fp8 SnapRef (`style_ref_mode="none"` for Ring 0 `ANIMA_BASE`; `region_mode="set_area"` `0.82` for 2-pass duo) |
| Defect memory | Re-rendering poses that failed `>= 3` times | `prompt-lint`/`plan` warns when Laplace `(rejects+1)/(trials+4) > 0.35` (`rejects >= 3`) |

## NEVER

- Write `"no hands"`, `"five fingers"`, `"perfect hands"`, or lower-case a profile's `mandatory_style_triggers`.
