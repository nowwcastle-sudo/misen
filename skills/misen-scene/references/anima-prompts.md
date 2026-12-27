# Anima prompts and template profiles

## Contract

`python "<skill_dir>/scripts/misen.py" scene canon|prompt-lint|template-show|template-validate ...`
- Exit 0 pass, 1 lint error, 2 input error.
- `scene template-show <template>` prints that profile's sampler, guards, QA mode, rights and `environment` (drift from the measured ComfyUI release and base checkpoint; `--check-hash` also hashes the base when the profile records `base_checkpoint_sha256`). `--full` prints the whole profile. Template numbers are never copied here: read them from `template-show`.
- `scene template-validate` (no arguments) checks every profile and required id after a profile is added; a template id must appear in both the profile and its rights record.
- Gate: tag overflow is an error; the total including prefixes is a warning.

## Decisions

### How the Anima text path behaves (not in the model card)

Observed on the Anima preview checkpoints in 2026-12. When `environment.status` is `drift`, re-test with a same-seed A/B of one weighted tag.

| Fact | Rule |
|---|---|
| The same string is tokenized twice; the Qwen3 branch resets every weight to 1.0 | weights cannot change Qwen context; strength control exists only on the T5 side |
| T5 ids pass the 6-layer adapter; `(tag:w)` multiplies once after the final RMSNorm | default 1.0; tune within 0.85 to 1.35; 1.5 or 2.0 only as a separate control |
| 512 is a zero-pad floor for adapter output, not a cap | do not pad to 512; cut by the shot budget below |
| the core parser does not clamp or finite-check weights (`-1`, `NaN`, `1e309` pass) | the canonicalizer rejects `w <= 0` and non-finite values and clips `w > 2.0` (`--weight-policy error` rejects instead) |
| `character_(series)` splits into `character_` plus an implicit 1.1 group | escape literal parentheses as `\(` `\)` and weight as `(name \(series\):1.2)` |

### Canonical order and budgets (`scene canon`, `scene prompt-lint --canonicalize`)

Order: `[quality, meta, score, year, safety] [count] [character] [copyright] [@artist] [general tags]`, then a newline, then English spatial prose. Within a group keep authoring order.
- General tags and artists are lower-case with spaces (`long_hair` becomes `long hair`); only `score_1` to `score_9` and `score_7_up` keep underscores. Profile `mandatory_style_triggers` keep their exact case.
- Characters come from a `character:` prefix or `--character-tag`, never guessed from names. A `\(series\)` qualifier goes to copyright.
- `looking at camera` becomes `looking at the viewer`; `camera left` becomes `image left`. Physical camera props need `--allow-physical-camera-prop`.
- Reference-locked character: the canonicalizer strips hair and eye colour, body type, style and quality words and outfit restatements from prose and reports `stripped_prose` (why: SKILL.md NEVER). Prose keeps image left/right, which hand holds what, front/back occlusion and light position only.

| `--shot-kind` | General tags | Prose | Qwen / T5 token target | Enforced |
|---|---:|---|---:|---|
| `1p` | at most 22 | at most 3 sentences, 48 words | 128 / 144 | gaze, left/right, action, hand target, contact |
| `2p` | at most 30 | at most 6 sentences, 88 words | 192 / 208 | A/B positions, subject and object, occlusion |
| `empty_3d` | at most 18 | at most 3 sentences, 44 words | 104 / 112 | `no humans` inserted; people or count tags are errors |

Budgets are starting points; find a template's real edge with a 6-cut Stage-0 A/B.

### Slots and hands

1. Eyes: `glowing <color> eyes, gradient iris, sharp white catchlights`. Express emotion with 2 to 3 of brow angle, eyelid, gaze, lip tension, cheek warmth; one-word emotion tags yield exaggerated default faces.
2. With hands, target 8 to 18% of frame height (118 px at 1472): pull to medium close-up or a 35 to 50 mm foreground perspective, because the DiT has too few patch tokens for small hands. Without hands, omit hand text and steer by composition. The failure floor and triage live in `references/hands-inpaint.md`.
3. One action per scene, one role per hand; the other hand rests or is out of frame. A hand phrase is which hand + palm or wrist direction + contact: `right hand supporting the dark mug from underneath, wrist relaxed`.
4. Props: large, opaque, simple, supported from behind or below. Thin cords, transparent tools and small handles dissolve finger edges. Hand and background should differ in value (dark glove on a light skirt).
5. Linter traps: missing lower garment in full or half body, `white/plain background`, known artifact phrases (dark upper eyelid shadow, white bangs shine, white armband), contradictory contact (hip on a glass ledge, flat palm on a round rail), finger-order lists, hand-shrinking tags, two-hand compound actions. Keep `thick opaque matte fabric, fully lined garment` for CFG 1.0 two-stage passes.
6. Negatives: core errors only (`extra fingers, missing fingers, fused fingers, twisted wrists, extra hands, merged prop`); dozens of negatives suppress the wanted action.

### Heroine POV staging and silhouette tension (Crack storychat)

Style-independent staging rules for male-oriented Crack storychat heroines (separate from style template choice):

1. **Close 1:1 POV framing**: Prefer 50–80 cm conversational 3/4 bust-up to waist-up (`MCU`–`MS`) with subtle head tilt, direct viewer eye contact, and micro-expressions (`slightly parted lips`, responsive gaze) over distant third-person side profiles. Preserve existing face-height ratios (`22–35%` for 2:3 upper-body, `40–48%` for 3:2 cards) and the right-edge 17% UI safe zone.
2. **Silhouette tension with safe neckline breathing room (`15세 safe_alluring`)**: Avoid defaulting to fully buttoned all-black high-collar tunics that conceal shape. Keep garments fully opaque while using an open collar or collarbone margin, high-contrast layering (light inner blouse under a dark tailored waistcoat/jacket), and natural fitted tension folds.
3. **Intrinsic porcelain skin and makeup separation under neutral light**: Do not rely on yellow/orange lamp tinting to fake skin warmth. Keep neutral or cool-white key light on the face across both bright daylight and midnight scenes so intrinsic snow-white/porcelain skin stays clean, while vitality comes from intrinsic rose-pink/coral under-eye and outer-corner eyeshadow, distinct lower eyelashes, and soft cheek/earlobe blush.
4. **No negative overloading**: Keep negatives compact (core anatomy/safety errors + the active template's own style brakes) rather than stacking dozens of suppressors that kill skin warmth, expression, or hair highlights.

Safety presets (`--safety`): `safe_clothed` (no exposure), `safe_alluring` (bold silhouette with fully opaque lining; requires `stage1.cfg >= 3.8` and `(stage2.cfg >= 1.5 or stage2.denoise <= 0.42)`, refused otherwise; public 2:3 covers avoid deep cleavage and emphasized contours), `suggestive_opaque` (after a measured signal, privately tested), `adult_private` (adult-only twin after a signal gate; refused on any pipeline with a CFG 1.0 pass). Minors, school uniforms, censorship marks and watermarks are blocked in every preset.

### Pipeline modes and safe ComfyUI flags

Template `pipelines` recipes in `template_profile.schema.json` support:
- **`style_ref_mode="none"`**: omits SnapRef and does not require `style["refs"]`. Builds the model chain from either `unet_merged` or an unmerged `base_checkpoint` UNET plus `lora_stack`/`style_loras` (e.g. 5-LoRA stacks), and respects `stage2.unet` and `stage2.seed_offset`.
- **`region_mode="set_area"` (2-Pass duo)**: replaces band masks with scaled `ConditioningSetArea` left/right positive conditioning (default `region_strength: 0.82`) for both Stage 1 (`compose`) and Stage 2 (`refine`). Guard 4 still blocks PixelDecoder x2 paired with multi-area conditioning.
- **Safe ComfyUI launch flags**: `scene preflight` checks `/system_stats` `system.argv` and loopback hosts bypass proxies. `FORBIDDEN_COMFY_FLAGS` bans `fp16_accumulation` (`checks["safe_flags"]` fails when present); prefer safe flags (`--disable-dynamic-vram --use-ck-attention`).
- **8 GB VRAM style-lock discipline**: On 8 GB GPUs prefer `weight_dtype="fp8_e4m3fn"` and the fp8 SnapRef adapter (`snapref_v2s_pre1_fp8.safetensors`) instead of dropping SnapRef entirely. Keep `STYLE_HEADER` byte-identical across solo and duo regional prompts, keep the `[tags]\n[English spatial prose]` 2-part format on every cut, and keep T5 inline weights `<= 1.35` (at most 3 tags `> 1.20`) so `@artist` style triggers are not drowned out.

### Template profiles

- Pick one main template per work; mix only cover and event cuts within the same family, or line weight and skin sheen differ and the character stops reading as one person.
- A profile is `calibrated` only after a same-template 6-cut Stage-0 baseline exists (first-run path: `references/qa.md`); `pending_live_ab` profiles stop relative QA at `pending_calibration`. Sibling-derived values are reference only.
- Soft watercolor styles fail any fixed sharpness cutoff, so only relative QA applies. Styles with many baked-in LoRAs need a same-seed before/after for every extra LoRA. Already-merged styles go over-saturated when work LoRAs sum past about 0.75. Noir styles need a baseline that contains their shadows. A base without reference-adapter wiring cannot carry reference-based consistency.
- Optional `measured_environment` in a profile (`comfyui_version`, `measured_at`, `base_checkpoint_bytes`, `base_checkpoint_sha256`) records what its numbers were measured on; `template-show` and `guard` compare it with this install.

### Four-family negative split (`build_family_negatives`)

`negative_scene` carries headcount, hands, text and family style brakes; `quality_neg` is the pure quality axis passed to modulation guidance separately and must not be empty (an empty one falls back to wide CFG negatives). A CFG=1 pass skips unconditional guidance, so negatives do nothing there; compute effective CFG per pass.

## NEVER

- Write a hand quota or "no hands": they summon extra hands or cut-off wrists.
- Write positive `five fingers`, `perfect hands` or `detailed fingers`: they summon more hands, and `prompt-lint` errors on them.
- Lower-case a profile's mandatory style trigger: it stops triggering the style.
- Copy one family's style brakes (heavy outlines, flat cel, red cheeks) into another family's negatives: they fight the other style.
