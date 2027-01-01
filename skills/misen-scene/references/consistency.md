# Character consistency (`--identity-lock`)

```text
python "<skill_dir>/scripts/misen.py" scene prompt-lint --character "<tags>" --costume "<tags>" --background "<tags>" --identity-lock lock.json --char-id <id> --outfit <key>
```

## Method Selection & Lock Discipline

| Planned volume & outfit complexity | `identity_method` | Rule |
|---|---|---|
| Tag-describable outfit, `< 30` cuts | RefAdapter v2 / SnapRef + 1 `2:3` full-body Stage-0 anchor per outfit | `ref_guidance = 1.0` (`> 1.0` clamps `ref_end <= 0.60`, Guard 2) |
| Asymmetric tailoring, emblems, `>= 35` cuts | Base-model LoRA (`rank 32`, `lr 2e-5`, `colab-and-batch.md`) | Extra LoRA sum `<= 0.75` on merged styles; keep trigger case exact |
| `30..35` cuts or uncertain drift | Measure 6 adapter cuts first | Train LoRA if same-part drift blocks `>= 2` cuts |

- Cap at `3..5` path-bound outfits per character, each with one approved `2:3` anchor; reuse 5 proven `(pose, distance, hand_share, prop)` recipes before experimenting.
- Lock JSON enforces hair/eye tokens, outfit key, adult-proportion tag (`adult woman`), and forbidden-drift tokens in tag slots only (`anima-prompts.md`).
- Never mass-produce (`> 6` cuts) under `style_ref_mode="none"` without either RefAdapter/SnapRef or a character/style LoRA.

## NEVER

- Set `llm_adapter_lr > 0` during LoRA training, lower-case template triggers, or repeat appearance tags in spatial prose beside a reference lock.
