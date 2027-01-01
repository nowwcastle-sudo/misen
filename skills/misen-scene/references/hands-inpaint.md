# Hands: triage and one-pass local inpaint (`scene inpaint-check`)

```text
python "<skill_dir>/scripts/misen.py" scene inpaint-check --original cut.png --result cut_fixed.png --mask hand_mask.png --crop x0,y0,x1,y1 [--passes 1]
```

## Triage Order & Pose Replacements

| Priority / Collapsing Pose | Failure Mechanism | Counter-Action / Safer Pose |
|---|---|---|
| 1. Hand `< 8%` frame height | Insufficient DiT patch tokens | Pull camera to `MCU`/`MS` (`8..18%`) or place hand out of frame |
| 2. Hand over hair / torso / same-value cloth | Edge fusion | Move onto contrasting background or support prop from behind/below |
| 3. Two-hand grip / folded arms / hair sweep | Crossed limb & finger boundaries | 1 hand acts (hip/chin/collarbone/under-prop), other hand rests/drops |
| 4. Pointing finger / 5-finger front wrap / lower-edge toes | Multi-joint collapse / border clip | Open palm or gathered gesture; back/under-prop support; crop above knee |
| 5. Same pose fails `>= 3` seeds | Pose instability (logged in `.misen/telemetry.jsonl`) | Swap pose immediately (`prompt-lint`/`plan` emits Laplace warning) |

## One-Pass Rescue Recipe (Only when face/head/outfit/light score `>= 4/5`)

1. Mask hand + wrist + contact prop margin (grow `8..12` px, blur `12..16` px).
2. Crop `2.2..2.5x` context at `1024x1024` with width and height **multiples of `16`** (else LLLite silently bypasses).
3. Run 1 pass (`--passes 1`, denoise `0.58..0.72`, LLLite `end_percent <= 0.45`, optional 21-keypoint guide) and stitch with `ImageUncropByMask` (`unmasked_max_pixel_diff == 0`).

## NEVER

- Reroll a collapsing pose past 3 seeds, inpaint a cut twice, or send Track B art to external inpaint APIs.
