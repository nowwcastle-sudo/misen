# 3D Room Stage (`scene stage` -> `layout.json` + Signed 5-Pass Plates)

```text
python "<skill_dir>/scripts/misen.py" scene stage --stage-spec stage/loc01/stage_spec.json --out stage/loc01 --dry-run
python "<skill_dir>/scripts/misen.py" scene stage --stage-spec stage/loc01/stage_spec.json --out stage/loc01 [--anchor-2d-projection anchor.png --anchor-camera cam_wide]
python "<skill_dir>/scripts/misen.py" scene stage --verify-manifest stage/loc01/cam_wide/stage_plate_manifest.json
python "<skill_dir>/scripts/misen.py" prose cards scene_cards.json --layout-dir stage
```

## `stage_spec.json` Invariants (Metres, Floor-Centre Origin, +Y Back, +Z Up)

| Field | Contract | Failure if omitted / violated |
|---|---|---|
| `location_id`, `cameras[].camera_id` | Unique `[A-Za-z0-9_-]+` | Exit 2 validation error |
| `cameras[].{resolution,location,rotation_euler}` | `1440x2160` (2:3) or `2304x1536` / `1536x1024` (3:2); 3:2 gets `shift_x: +0.085` | Right-17% UI overlap unless `--no-safe-right-17` |
| `props[].{object_id,semantic_class,location,dimensions}` | Explicit coords + `(w,d,h)`; exit classes `door`/`window`/`stairs` | Default `[0,0,0]` stacks props; desk-sized doors |
| `props[].{color\|texture\|asset}` | Unlit emission material; `asset` requires `license_info.sha256` | Grey prop rejected; Hunyuan3D hard-blocked |
| `layout_rev` | Increment whenever any prop moves; re-render + re-run `prose cards` | Stale `layout.json` vs signed manifest |

## Five Passes & Signed Manifest (`binding_sha256`)

| Pass | Format | Role & Anti-Default Rule |
|---|---|---|
| `pass1_color_plate.png` | 8-bit sRGB | Bit-locked background; NEVER resize, grade, or touch with diffusion |
| `pass2_zdepth.png` | 16-bit grey | Rough depth guide only; lock occlusion with `pass4_object_id.png` |
| `pass3_lineart.png` | 8-bit grey | Contact edges; verify thin lines at 1:1 |
| `pass4_object_id.png` | Flat RGB + legend | Pass `--foreground-color R,G,B` in `composite` so desks occlude figures |
| `pass5_contact_ao.png` | 8-bit grey | Multiply in narrow band outside character silhouette (~75 s/cam) |

## Anchor Projection & Failure Triage

- `--anchor-2d-projection` requires exact aspect match to `--anchor-camera`; set `"project_anchor": false` on low-poly imported meshes or emblems.
- Unseen side walls: run `scene qa --image pass1_color_plate.png --kind any --style-ref anchor.png`; require `lab_hist_cosine >= 0.72`, `lab_mean_delta_e <= 28`, `edge_density_ratio` in `0.55..1.85`.
- `PlateSignatureError` / `sha256 mismatch`: re-render into clean `--out`; never edit passes or manifests by hand.
- Engine lookup order: `--engine` -> `$ANGELO_EXE` -> rig `angelo.exe` -> `$BLENDER_EXE` -> rig fallback -> `blender` (`-b --factory-startup --python-exit-code 1`).
