# Image QA: Gate 1A, `10x10` coordinate grid, Stage-0 baseline & owner HMAC

```text
python "<skill_dir>/scripts/misen.py" scene qa --calibrate stage0/c1.png stage0/c2.png stage0/c3.png stage0/c4.png stage0/c5.png stage0/c6.png --out stage0/baseline.json
python "<skill_dir>/scripts/misen.py" scene qa --image out/cut_07.png --kind card --gate-1a --relative-baseline stage0/baseline.json --anatomy-boxes out/cut_07.boxes.json --holistic-verdict out/qa/cut_07.holistic.json
python "<skill_dir>/scripts/misen.py" scene record-owner-verdict --image out/cut_07.png --verdict PASS --summary "five spots checked at 2.5x"
```

## Gate 1A Deterministic Sieve (Exit `0` pass, `1` defect, `2` input, `3` pending)

| Check | Invariant & Verdict |
|---|---|
| `lightbox_grid.jpg` (`10x10` grid) | Emitted automatically on `--gate-1a`, `--calibrate`, or `--grid-out` with original-pixel `x=`/`y=` ticks so a VLM reads `[x0, y0, x1, y1]` in 1 turn |
| `--anatomy-boxes` (`[x0,y0,x1,y1]`) | Fails mini hand (`box_max/H_face < 0.31`) or border clip (`edge_dist < 18` px); passes 3D perspective (`0.80..1.12`, `sh_w/face_w >= 1.15`, LR diff `<= 0.56`) |
| Relative Stage-0 Z-scores | `Tenengrad z < -2.5` blur; `dark_ratio z > +2.5` unintended crush; `flat_noise > mean + 3*sigma` decoder grain/ringing; `|chroma z| > 3.0` warns |
| Batch style drift (`--batch-dir`) | `edge_spread_ratio > 2.40` warns; pass `--style-ref <anchor>` for CIELAB + edge-density lock |
| 360 px Lightbox (`--lightbox-out`) | Relative file links by default (`--embed` opt-in base64), right-17% (`x >= 299` px) UI mask toggle, 1:1 native loupe |
| Owner HMAC (`record-owner-verdict`) | Stamps `owner_stamp` (`hmac-sha256:...`) bound to `submission_sha256`; agent-written `"author": "owner"` without valid stamp halts at `owner_review` (exit `3`) |

## First-Run Stage-0 Bootstrap (Before Any Baseline Exists)

1. Render 6 varied cuts of one template/aspect/decoder (`colab-and-batch.md`) and run absolute `scene qa --image <cut> --kind card` + five-spot 2.5x inspection (fingers, wrists/elbows, lower-edge feet, neck/face, arms on same-value cloth).
2. Present `--lightbox-out` to the owner; once owner approves 6 cuts in chat, run `scene qa --calibrate <6 cuts> --out stage0/baseline.json` (`gate_b` stays closed until `gate_a` is `final_ok`).
3. Record approved visual beats in `state.json` via `misen project approve --project . --beat cut_07 --kind visual --file out/cut_07.png`.

## NEVER

- Forge `"author": "owner"` or run `record-owner-verdict` from an agent session, or compare a cut against another template/size/decoder baseline.
