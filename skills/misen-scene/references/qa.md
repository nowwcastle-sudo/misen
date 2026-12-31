# Image QA: Gate 1A, Stage-0 baseline, first run and owner review

## Contract

```text
python "<skill_dir>/scripts/misen.py" scene qa --calibrate stage0/cut01.png stage0/cut02.png stage0/cut03.png stage0/cut04.png stage0/cut05.png stage0/cut06.png --out stage0/baseline.json
python "<skill_dir>/scripts/misen.py" scene qa --image out/cut_07.png --kind card --gate-1a --relative-baseline stage0/baseline.json --anatomy-boxes out/cut_07.boxes.json --holistic-verdict out/qa/cut_07.holistic.json
```

- Exit 0 pass, 1 defect (or any warning under `--strict`), 2 input error, 3 pending. A missing baseline, boxes or holistic verdict gives 3 with `gate_1a.status: "pending"`, never a pass; `gate_1a.pending` and `holistic.next_command` say what is next.
- Gate 1A in one call: size and ratio, relative z (blur, dark), flat noise, dark ratio, right-17% and four-corner safe zones, hand-box perspective ratio, the 360 px lightbox and the holistic verdict.
- Real defects only: a merged mini hand (`box_max/H_face < 0.31`) and a hand cut by the frame (`edge_dist < 18 px`; per visible slot crop in panels) are errors. Boxes cannot see depth, so oversize hands, narrow shoulders, strong foreshortening and hands under 8% become `needs_visual` for your eyes. Foreground hands at 0.80 to 1.12 of face height, three-quarter shoulders (`shoulder/face >= 1.15`) and foreshortening differences up to 0.56 pass as normal perspective.

### Inputs you supply

Boxes: no tool detects them; you measure them in original-resolution pixels. `out/cut_07.boxes.json`:
`{"face_bbox": [820, 310, 1160, 700], "hand_bboxes": [[640, 980, 790, 1130]], "shoulder_width_px": 560, "limb_lengths_px": [410, 395]}`
Boxes are `[x0,y0,x1,y1]` with `x0<x1`, `y0<y1`, otherwise exit 2; `hand_bboxes: []` when no hand is visible; the last two keys are optional.

Measuring a box (crop and look until it fits):
1. Estimate from the whole image: x = horizontal position fraction times width, y likewise (a hand at 30% across and 70% down a 2208x1472 card sits near x 660, y 1030).
2. Crop the guess and view the crop:
   `python -c "import sys; from PIL import Image; Image.open(sys.argv[1]).crop(tuple(int(v) for v in sys.argv[2].split(','))).save(sys.argv[3])" out/cut_07.png 640,980,790,1130 out/qa/hand0.png`
3. Adjust until the crop holds every fingertip and the wrist with at most about 10% empty margin on any side; the face box runs hairline to chin, ear to ear. Two or three crops per box are normal.

Holistic verdict:
- An owner's own verdict JSON: `{"cut_id": "cut_07", "verdict": "PASS", "summary": "five spots checked at 2.5x, no defect", "blockers": [], "minors": [], "author": "owner"}` with `cut_id` equal to the file stem.
- A read-only host review (`misen protocol show visual-judge`) can inspect the image and crops for blockers before presenting to the owner, but only `author: "owner"` clears `holistic.status` from `owner_review` to PASS.
- A REJECT lists blockers `{category, location, detail}` with a category from POSTURE_ANATOMY, HAND_ANATOMY, CONTACT_PHYSICS, OBJECT_STRUCTURE, OUTFIT_DRIFT, CHARACTER_IDENTITY, SETTING_MISMATCH, STYLE_DEGRADATION, TYPOGRAPHY_OR_SAFEZONE, PLACEHOLDER_IMAGE.

Once passed and owner-approved, record the cut in `state.json` via `python "<skill_dir>/scripts/misen.py" project approve --project . --beat cut_07 --kind visual --file out/cut_07.png`.

## Decisions

### First run: no Stage-0 baseline yet

Relative QA needs 6 approved cuts of the template, and those cuts cannot be judged against a baseline that does not exist yet. Bootstrap:
1. Render 6 candidates of one template: a `matrix_plan.json` of 6 assets with varied pose, camera distance and light, all one `template`, aspect and `kind: card` (`references/colab-and-batch.md`). Include hard shots (a hand, a dark area); render 8 to 10 if fewer than 6 survive.
2. Absolute checks, no baseline needed: `python "<skill_dir>/scripts/misen.py" scene qa --image <cut> --kind card` (without `--gate-1a`) runs ratio, `--require-2k`, a sharpness floor, dark-clip and white-glare percentages, right-17% edge density (corner density for covers) and, with `--style-ref <anchor>`, colour and line-density similarity. `--gate-1a` with `--anatomy-boxes` still checks hands without a baseline.
3. Eye check replaces the missing z-scores: the five spots at 2.5x and the 360 px lightbox (`--lightbox-out`). Write down what you saw for the owner.
4. The owner approves the 6 cuts in the current chat: the baseline defines what every later cut is judged against.
5. `python "<skill_dir>/scripts/misen.py" scene qa --calibrate <the 6 approved cuts> --out stage0/baseline.json` (2 cuts minimum, 6 recommended, at the size later cuts are QA'd at). From then on run `--gate-1a --relative-baseline stage0/baseline.json`.

Until step 5, Gate 1A reports `pending` and `gate_b` stays closed. `--fixed-gate` applies absolute sharpness floors for one calibrated family only; never on a new template.

### Relative QA

`inspect_batch` automatically computes `batch_style_drift` (`edge_spread_ratio`, `min_centroid_cosine`) across 2+ images and warns when `edge_spread_ratio > 2.40`; always pass `--style-ref <anchor>` on batch QA runs to check per-cut Lab color and edge-density drift against the locked anchor.

Fixed sharpness cutoffs punish soft templates and pass flat noise, so cuts are judged against a Stage-0 distribution of the same template, decoder and pixel count.
1. Calibrate: 6 cuts give mean and sigma of Tenengrad (gradient-energy sharpness), dark ratio (under 5/255), Lab chroma and flat-region noise, with sigma floors (5% of Tenengrad mean, 2 points dark, 1.0 chroma, 0.05 flat noise). A baseline at one size does not apply to another; re-calibrate or compare at the same size.
2. Verdicts: Tenengrad z below -2.5 is blur; dark z above +2.5 is unintended crush; flat noise above the ceiling (mean + 3 sigma) is grain, ringing or oversharpening; chroma |z| over 3 warns. Noir templates whose baseline holds deep shadow pass intended darkness.
3. Why flat noise: global Tenengrad counts fine grain as sharpness. In a synthetic checker-ringing test (2026-12, current metric constants) Tenengrad z stayed flat while flat noise went from 2.6 to 71.6. It is the median Laplacian standard deviation of the lowest 20% gradient patches (sky, wall, cheek) of a 5x5-blurred copy; repeat the test after any change to patch size or percentile.

### What each of the five spots fails with

Inspect them (SKILL.md Terms) as 460 to 700 px tiles before anything else. Fingers: count, truncation, order, fusion with hair or props. Wrists and elbows: reversed joints. Lower edge: feet and extra toes buried at the border. Neck and face: stretched neck, double chin, slit pupils. Same-colour cloth: an arm or thumb swallowed by a belt or corset.

### Lightbox and review

- The 360 px lightbox (`--lightbox-out`) builds one HTML showing every cut at exactly 360 px wide, with a toggle for the right-17% UI mask and a 1:1 loupe on click. It uses lightweight relative image links by default (`embed=False`); pass `--embed` only when you explicitly want a self-contained single HTML with base64-embedded images.
- A read-only reviewer (`misen protocol show visual-judge`) needs the character canon PNG, expected setting, and whether hands are expected to be visible.
- A REJECT lists blockers in the order of the five spots: fix, then review a new cut.

## NEVER

- Write `"author": "owner"` into a verdict yourself: only the owner's own look may carry it, and a forged one certifies a cut nobody inspected.
- Judge a cut against a baseline of another template, decoder or size: the z-scores are meaningless.
