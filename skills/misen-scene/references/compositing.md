# Signed-plate compositing

Signed plate: SKILL.md Terms; here it is pass 1 of the stage render. Plates come from the sibling skill misen-canon (`scene stage`, which needs its Angelo/Blender setup). No plate: this file does not apply; drift between cuts is a consistency task (SKILL.md route). LLLite: `commands.md`, Node and model terms.

## Contract

```
python "<skill_dir>/scripts/misen.py" scene composite --plate render/cam_wide/pass1_color_plate.png --character char_rgb.png --mask char_mask.png --stage-manifest render/cam_wide/stage_plate_manifest.json --object-id render/cam_wide/pass4_object_id.png --foreground-color 61,114,242 --contact-ao render/cam_wide/pass5_contact_ao.png --feather 3 --ao-strength 0.35 --out final/cut_07.png
```

- Exit 0 pass, 1 preservation failure or plate signature mismatch, 2 input error.
- Gate: every pixel with zero effective character mask and zero contact band equals pass 1 bit for bit. The result is computed and compared, never overwritten to match; any difference raises.
- Receipt: `plate_sha256`, `background_preserved_ratio`, `unmasked_max_pixel_diff: 0`, character, occluded and contact pixel counts.

## Decisions

- Feather only inward from the silhouette; outward feathering bleeds the character render's background colour into the plate. RGBA input multiplies alpha into the mask.
- `--foreground-color` marks occluders nearer the camera than the character (desk, railing): their pass-4 pixels leave the character mask and the plate stays. Leave it empty and figures stand in front of desks.
- Contact AO multiplies only in a narrow band outside the silhouette and never on foreground-occluded pixels.
- Make character masks from render alpha or a local anime segmentation model on CPU.
- Pixel preservation is not picture correctness. One measured cut (2026-12, Anima preview with the pinned LLLite depth guide) kept zero difference outside the mask yet the generated desk grew and the figure stood in front of it: depth and line guides only roughly place figures and cannot lock scale. Check scale and occlusion with pass 4 and your eyes; pull the camera closer so the figure fills more of the frame. Re-check after a guide or adapter upgrade.
- Same-camera cuts must match outside the character mask. A low-strength unify pass (denoise 0.15 to 0.30) is allowed only if applied at the same strength to every cut at that location, a background tolerance is set from the 6-cut calibration, and the receipt records `unify_pass: true`; that cut is no longer a bit-preserved cut.
- Resolution order: stage and composite at camera resolution; one Lanczos conversion to delivery size at the very end, right before QA.
- Multi-figure cuts: place by 3D camera `shift_x` and LLLite depth or line guides, not by multiple conditioning areas. The character reference works only inside the character mask, or it recolours the background and fights the plate. A UI-safe lock uses properties and invert-mask nodes; a coupled-mask node ran out of memory at over 51 GiB on an 8 GB card (ComfyUI 0.47.x, 2026-12; retest on newer node versions).
- Panels (defaults, change for a stated reason): two-up at 2208x1472, four-up at 2560x1440; each panel is generated under the same location light and temperature and assembled with diagonal gutters. QA the slot crops as they appear after assembly (margins cropped away are not inspected). Redo only panels listed in `failed_panel_indices`.

## NEVER

- Upload an unreleased character to an external segmentation service: it stops being unreleased.
- Convert to delivery size before compositing: the plate signature can no longer be verified.
- Regenerate the background of a cut whose location has a plate: each regeneration invents new furniture.
