# Character consistency

Reference adapter, SnapRef and LoRA are defined in `commands.md`, Node and model terms.

## Contract

`python "<skill_dir>/scripts/misen.py" scene prompt-lint --character "<tags>" --costume "<tags>" --background "<tags>" --identity-lock lock.json --char-id <id> --outfit <key>`
- Exit 0 pass, 1 omission or drift, 2 input error.
- Gate: an identity lock per character holds hair tokens, eye tokens, outfits, an adult-proportion token (`adult woman`, never a head-count ratio) and forbidden-drift tokens; the linter flags omissions and drift. Appearance goes in tag slots only (`references/anima-prompts.md`).
- `scene template-show <template>` tells whether the profile has the reference adapter in `verified_capabilities`.

## Decisions

- Three to five outfits per character, matched to story paths; fix one 2:3 full-body anchor per outfit. Even a default outfit without a visual anchor drifts (buckle counts, sword grips) once 3D guides overlap.
- Record four lines for every first-pass success: pose, camera distance and hand frame share, hand position and contact prop, reference or seed. Collect five proven poses per character and outfit and mass-produce from those before experimenting.

| Condition | Choice | Why |
|---|---|---|
| outfit describable by tags and fewer than about 30 planned cuts | reference adapter v2 (SnapRef for two-up stitching) plus one Stage-0 anchor | no training, billing or data prep |
| asymmetric tailored outfit, emblems tags cannot carry, or about 35 or more cuts | LoRA training on Colab (`references/colab-and-batch.md`) | prompt drift beats reference hold; emblems flip left-right |
| in between | start with the adapter and measure 6 cuts | switch to training if the same-part drift is a blocker on two or more cuts |

- Record the choice as `identity_method` in the character ledger. Base-only profiles without adapter wiring cannot carry reference consistency (guard 7 in `references/graph-guards.md`): move to an Anima profile or train.
- Do not mass-produce (`> 6` cuts) with `style_ref_mode="none"` when neither a reference adapter/SnapRef nor a trained character/style LoRA is active; text-only multi-LoRA stacks drift across lighting and locations.
- Reference strength: 1P default `ref_guidance` 1.0; above 1.0 forces `ref_end <= 0.60` (guard 2).
- Training: rank 32 starts at lr 2e-5, train on the base model, creative non-identifying data only. Extra LoRA sum on an already-merged style starts at or under 0.75. Template trigger tokens are inserted verbatim.

## NEVER

- Train the LLM adapter (`llm_adapter_lr` above 0): it shifts how every prompt is read, not just the character.
- Lower-case a template trigger token in a training caption or prompt: it stops triggering.
- Describe appearance in prose next to a reference lock: see SKILL.md NEVER.
