# Plate compositing (`scene composite` on signed 3D plates)

```text
python "<skill_dir>/scripts/misen.py" scene composite --plate render/cam_wide/pass1_color_plate.png --character char_rgba.png --mask char_mask.png [--stage-manifest render/cam_wide/stage_plate_manifest.json] --object-id render/cam_wide/pass4_object_id.png --foreground-color 61,114,242 --contact-ao render/cam_wide/pass5_contact_ao.png --feather 3 --ao-strength 0.35 --out final/cut_07.png
```

## Bit-Exact Composite Rules

| Check / Parameter | Invariant & Counter-Action |
|---|---|
| `unmasked_max_pixel_diff == 0` | Every pixel outside character silhouette + narrow AO ring stays bit-identical to `pass1_color_plate.png` |
| `--stage-manifest` | Verifies `binding_sha256` before compositing (`PlateSignatureError` -> re-render stage, never edit pass 1) |
| `--feather` (inward only) | Softens inward from binary mask (`> 0.5`); outward feather bleeds render background into plate |
| `--foreground-color R,G,B` | Subtracts nearer pass-4 props (desk, rail) from character alpha so figures sit behind foreground furniture |
| `--contact-ao` (`0..1`) | Multiplies `pass5_contact_ao.png` only on dilated ring outside character (`~feather+2` px), skipping occluders |
| Resolution & 2-person placement | Composite at native camera resolution, Lanczos-scale once before QA; place 2P via 3D `shift_x` + LLLite (not multi-area masks on 8 GB VRAM) |
| Multi-panel cuts | 2-up `2208x1472`, 4-up `2560x1440` with shared lighting; QA visible slot crops and redo only `failed_panel_indices` |

## NEVER

- Send unreleased character art to cloud segmentation APIs, resize before compositing, or redraw a plated room with diffusion.
