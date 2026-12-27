# Image QA: Gate 1A, Stage-0 baseline, first run and judges

## Contract

```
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

Holistic verdict, one of two sources:
1. A judge report, from this chain (commands run through the same launcher, without `scene`):
   1. `python "<skill_dir>/scripts/misen.py" contract seal --project proj --beat cut_07 --contract contracts/cut_07.json` (once per beat; the `proj` folder must exist). Minimal contract, `template_id` being a profile id from `scene template-validate`: `{"schema": "misen_beat_contract/1", "beat_id": "cut_07", "kind": "visual", "image_kind": "card", "template_id": "anima_base_clean", "acceptance": ["hands visible, five spots clean", "matches the outfit anchor"]}`.
   2. `python "<skill_dir>/scripts/misen.py" submit --project proj --beat cut_07 --candidate out/cut_07.png --kind visual` prints `submission_sha256`. Each submit spends one attempt, even when it exits 1 (`plane1_passed: false`, the automatic checks failed); exit 3 means the beat is quarantined (attempt cap spent): stop and ask the owner.
   3. `python "<skill_dir>/scripts/misen.py" judge run --project proj --beat cut_07 --submission <that sha256> --out out/qa/cut_07.holistic.json` (runner and model default to the rig's `judge.runner` and `judge.model`).
   Gate 1A accepts the report only when its `submission_sha256` equals the image's SHA-256; a different byte string fails.
2. An owner's own verdict: `{"cut_id": "cut_07", "verdict": "PASS", "summary": "five spots checked at 2.5x, no defect", "blockers": [], "minors": [], "author": "owner"}` with `cut_id` equal to the file stem.

Any other author, or none, gives `holistic.status: owner_review` and exit 3: the PASS waits for the owner or a judge report. A REJECT counts whoever wrote it; it lists blockers `{category, location, detail}` with a category from POSTURE_ANATOMY, HAND_ANATOMY, CONTACT_PHYSICS, OBJECT_STRUCTURE, OUTFIT_DRIFT, CHARACTER_IDENTITY, SETTING_MISMATCH, STYLE_DEGRADATION, TYPOGRAPHY_OR_SAFEZONE, PLACEHOLDER_IMAGE.

## Decisions

### First run: no Stage-0 baseline yet

Relative QA needs 6 approved cuts of the template, and those cuts cannot be judged against a baseline that does not exist yet. Bootstrap:
1. Render 6 candidates of one template: a `matrix_plan.json` of 6 assets with varied pose, camera distance and light, all one `template`, aspect and `kind: card` (`references/colab-and-batch.md`). Include hard shots (a hand, a dark area); render 8 to 10 if fewer than 6 survive.
2. Absolute checks, no baseline needed: `scene qa --image <cut> --kind card` (without `--gate-1a`) runs ratio, `--require-2k`, a sharpness floor, dark-clip and white-glare percentages, right-17% edge density (corner density for covers) and, with `--style-ref <anchor>`, colour and line-density similarity. `--gate-1a` with `--anatomy-boxes` still checks hands without a baseline.
3. Eye check replaces the missing z-scores: the five spots at 2.5x and the 360 px lightbox (`--lightbox-out`). Write down what you saw for the owner.
4. The owner approves the 6 cuts in the current chat: the baseline defines what every later cut is judged against.
5. `scene qa --calibrate <the 6 approved cuts> --out stage0/baseline.json` (2 cuts minimum, 6 recommended, at the size later cuts are QA'd at). From then on run `--gate-1a --relative-baseline stage0/baseline.json`.

Until step 5, Gate 1A reports `pending` and gate_b stays closed. `--fixed-gate` applies absolute sharpness floors for one calibrated family only; never on a new template.

### Relative QA

`inspect_batch` automatically computes `batch_style_drift` (`edge_spread_ratio`, `min_centroid_cosine`) across 2+ images and warns when `edge_spread_ratio > 2.40`; always pass `--style-ref <anchor>` on batch QA runs to check per-cut Lab color and edge-density drift against the locked anchor.

Fixed sharpness cutoffs punish soft templates and pass flat noise, so cuts are judged against a Stage-0 distribution of the same template, decoder and pixel count.
1. Calibrate: 6 cuts give mean and sigma of Tenengrad (gradient-energy sharpness), dark ratio (under 5/255), Lab chroma and flat-region noise, with sigma floors (5% of Tenengrad mean, 2 points dark, 1.0 chroma, 0.05 flat noise). A baseline at one size does not apply to another; re-calibrate or compare at the same size.
2. Verdicts: Tenengrad z below -2.5 is blur; dark z above +2.5 is unintended crush; flat noise above the ceiling (mean + 3 sigma) is grain, ringing or oversharpening; chroma |z| over 3 warns. Noir templates whose baseline holds deep shadow pass intended darkness.
3. Why flat noise: global Tenengrad counts fine grain as sharpness. In a synthetic checker-ringing test (2026-12, current metric constants) Tenengrad z stayed flat while flat noise went from 2.6 to 71.6. It is the median Laplacian standard deviation of the lowest 20% gradient patches (sky, wall, cheek) of a 5x5-blurred copy; repeat the test after any change to patch size or percentile.

### What each of the five spots fails with

Inspect them (SKILL.md Terms) as 460 to 700 px tiles before anything else. Fingers: count, truncation, order, fusion with hair or props. Wrists and elbows: reversed joints. Lower edge: feet and extra toes buried at the border. Neck and face: stretched neck, double chin, slit pupils. Same-colour cloth: an arm or thumb swallowed by a belt or corset.

### Lightbox and judges

- The 360 px lightbox is one HTML showing every cut at exactly 360 px wide, with a toggle for the right-17% UI mask and a 1:1 loupe on click. It embeds base64 by default; use linked files for dozens of 2K cuts.
- `misen judge run` spawns stateless blind judges on frozen bytes. A judge needs the character canon PNG; pass the expected setting when location matters; a hand-visible cut must say hands are visible, or the judge treats missing hands as normal. Give a judge no hint that rationalizes an exception.
- A REJECT lists blockers in the order of the five spots: fix, then judge a new cut.

## NEVER

- Re-judge the same cut until one PASS appears: a PASS from repeated draws is noise, not a verdict.
- Write `"author": "owner"` into a verdict yourself: only the owner's own look may carry it, and a forged one certifies a cut nobody inspected.
- Judge a cut against a baseline of another template, decoder or size: the z-scores are meaningless.
