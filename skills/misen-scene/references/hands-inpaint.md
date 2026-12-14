# Hands: triage and one-pass local inpaint

LLLite: `commands.md`, Node and model terms. Height floor and five spots: SKILL.md.

## Contract

```
python "<skill_dir>/scripts/misen.py" scene inpaint-check --original cut.png --result cut_fixed.png --mask hand_mask.png --crop x0,y0,x1,y1
```

- Exit 0 pass; 1 crop sides not multiples of 16, pixels changed outside the mask, or more than one pass (`--passes`); 2 input error.
- Gate: an inpaint is allowed only when face, head, outfit and light all score at least 4/5 and the hand alone is wrong; one pass per cut. The stitch is verified by the command, never by eye.

## Decisions

Triage in order; stop at the first step that matches.

| Step | Check | Cause | Action |
|---:|---|---|---|
| 1 | hand height under 8% of frame height (the floor; the prompt target is 8 to 18%) | too few patch tokens | pull camera to waist-up or foreground perspective, or put the hand out of frame |
| 2 | hand touches torso, hair or same-colour cloth | boundary fusion | move onto an opposite-value ground, support from behind a prop |
| 3 | two or more arm or hand verbs | two-hand compound action | keep one action, rest the other hand |
| 4 | extreme angle absent from the reference anchor | outside reference or LoRA support | stay in front or three-quarter view |
| 5 | three seeds fail in the same part | pose is high risk | swap the pose now |

| Collapsing pose | Replace with | Reason |
|---|---|---|
| lifting a prop with both hands | one hand, other lowered | half the boundaries |
| folded arms | one hand on hip, other dropped | upper arm and fingers do not cross |
| sweeping hair back | hand under chin or in front of collarbone | hair lines and fingers do not mix |
| pointing with one finger | open palm or gathered gesture | fewer bends in a long single joint |
| wrapping a prop with five fingers from the front | support from behind or below | fewer exposed knuckle boundaries |
| full body with toes on the lower edge | cut above the knee, or a 62/38 upper/barefoot split | feet vanish at the border |

The inpaint recipe, when the gate allows it:
1. Mask hand plus wrist plus part of the contact prop (grow 8 to 12, blur 12 to 16); a fingertip-only mask misaligns the arm.
2. Crop 2.2 to 2.5x of context at 1024x1024; crop sides must be multiples of 16 or the LLLite quietly bypasses.
3. Same template plus the inpaint LLLite patch and differential diffusion: denoise 0.58 to 0.72, crop seeds 2 to 3, optional line restoration. For finger topology add the 21-keypoint hand-pose guide. These numbers come from the measured setup; when `scene template-show` reports `environment.status: drift`, test them on one cut first.
4. Stitch with `mask == 0` pixels preserved, run `inpaint-check`, then review the whole frame: upper-arm to forearm length, wrist angle, a straight line to the held prop.

LLLite `end_percent` is clipped to 0.45 by guard 5; its effect in inpainting is unmeasured.

## NEVER

- Reroll the same condition forever: the same pose and framing collapse in the same place.
- Inpaint twice, or patch with an external model: see SKILL.md NEVER.
