# Stage: one room ledger for prose and pictures

Every command: `python "<skill_dir>/scripts/misen.py" scene stage ...` (headless Angelo or Blender).
Stop conditions and NEVER rules are in SKILL.md only; the pass-1 and manifest rule is under Signed manifest.

## Decide first

- Anchor: an approved painted plate whose aspect equals one camera exists, so project it (`--anchor-2d-projection`) and every camera shows that painting. None exists: stay procedural with `room` materials.
- Engine lookup: `--engine`, `$ANGELO_EXE`, rig `angelo.exe`, `$BLENDER_EXE`, rig `angelo.blender_fallback_exe`, `blender` on PATH. The JSON reports `engine_source`.

## `stage_spec.json`

Coordinates are metres. Origin is the floor centre; x runs across `width`, +y toward the back wall, z up. Rotations are degrees.

```json
{
  "location_id": "loc01_study", "layout_rev": 3, "background_color": "#9fb8cf",
  "room": {"width": 4.0, "depth": 3.6, "height": 2.6,
           "wall": {"color": "#d9cdb8", "procedural": "plaster"},
           "floor": {"color": "#8a6a4a", "procedural": "wood"}},
  "props": [
    {"object_id": "loc01_desk_A", "semantic_class": "desk", "location": [0.3, 0.9, 0],
     "dimensions": [1.2, 0.6, 0.75], "color": "#6b4a2f", "procedural": "wood"},
    {"object_id": "loc01_lamp", "semantic_class": "hero_prop", "asset": "assets/lamp.obj",
     "location": [1.2, 0.5, 0.75], "license_info": {"license": "CC0", "sha256": "<64 hex>", "source_url": "<url>"}}
  ],
  "cameras": [{"camera_id": "cam_wide", "resolution": [2304, 1536], "lens_mm": 28,
               "location": [0.0, -1.6, 1.35], "rotation_euler": [82, 0, 0]}]
}
```

| Field | Required | Default when omitted |
|---|---|---|
| `location_id`, each `camera_id` | yes, `[A-Za-z0-9_-]+`, unique | - |
| camera `resolution`, `location`, `rotation_euler` | yes | `lens_mm` 35 |
| prop `object_id`, `semantic_class` | yes | - |
| prop `color`, `texture` or `asset` | one of them | none: a grey prop is rejected |
| prop `location` | treat as required | `[0, 0, 0]`, the floor centre; two props without it overlap there |
| box prop `dimensions` (w, d, h) | treat as required | `[1.0, 0.6, 0.75]` for every class, so a bed or door comes out desk-sized |
| asset prop `license_info.sha256` | yes for release | must equal the file hash |
| `room` | no | omitted: no floor or walls, props float over `background_color`. Given: floor plus back, left and right walls, 4.0 x 4.0 x 2.7 m unless sized; ceiling only with `"ceiling": true` |
| `layout_rev` | no | 1 |

- Built-in classes: desk/table, chair, window/window_frame, bookshelf, bed, lamp, rug, door, sofa; anything else is a box. Use `window` and `door` for exits so cards and layout agree.
- Materials are unlit emission, so lighting cannot shift colors. Imported PBR base colors are moved to emission.
- Standard resolutions: 1440x2160 (2:3), 1536x1024 and 2304x1536 (3:2). Others warn; `--strict-resolution` makes them errors.
- 3:2 cameras get `shift_x` +0.085 to keep subjects out of the right 17% UI zone. Set `"shift_x": 0` on one camera, or `--no-safe-right-17` for all, to opt out.

## Run order

Use `--out stage/<location_id>` so the layout lands at `stage/<location_id>/layout.json`.

```
python "<skill_dir>/scripts/misen.py" scene stage --stage-spec stage/loc01/stage_spec.json --out stage/loc01 --dry-run
python "<skill_dir>/scripts/misen.py" scene stage --stage-spec stage/loc01/stage_spec.json --out stage/loc01 --anchor-2d-projection anchor_wide.png --anchor-camera cam_wide
python "<skill_dir>/scripts/misen.py" scene stage --verify-manifest stage/loc01/cam_wide/stage_plate_manifest.json
python "<skill_dir>/scripts/misen.py" prose cards scene_cards.json --layout-dir stage
```

1. Dry run: validates the spec and runs the asset gate (SHA-256 of every mesh and texture against declared hashes; any string naming Hunyuan3D anywhere in props, room or asset records is blocked). Returns the engine command and job without rendering. Fix every error.
2. Render: drop `--dry-run`; anchor flags only when anchoring. The engine runs `-b --factory-startup --python-exit-code 1`; the run passes only when the child process is gone, the run id and file times are from this run, and no object-id pixel falls outside the legend.
3. Verify the manifest of each camera.
4. Check cards against the layout (`--layout <file>` passes one layout instead of a folder).
5. A prop moved: raise `layout_rev`, re-render, re-run cards.

## Five passes per camera

| File | Format | Use | Easy mistake |
|---|---|---|---|
| `pass1_color_plate.png` | 8-bit sRGB | final background pixels | see Signed manifest |
| `pass2_zdepth.png` | 16-bit grey | depth guide, occlusion | guides place figures roughly; they do not lock scale |
| `pass3_lineart.png` | 8-bit grey | contact-edge alignment | thin lines at 2K are unverified; inspect 1:1 |
| `pass4_object_id.png` + legend | flat RGB | foreground occlusion, contact masks | no foreground occluder colors puts figures in front of desks |
| `pass5_contact_ao.png` | 8-bit grey | multiply under feet and hands | apply in a narrow band outside the silhouette only |

Contact AO dominates render time (about 75 s of 80 to 105 s per camera in a measured run; an anchor-projected run took about 15 s per camera). Budget time by AO when many cameras exist.

## Anchor projection

`--anchor-2d-projection <png> --anchor-camera <id>` bakes one approved picture onto the room by UV so other cameras see the same painting in perspective.
- Fidelity drops away from the anchor view: 41 dB PSNR at its own view, 28.6 dB at a new one in a measured run.
- Faces the anchor camera never saw (often a side wall) keep the room's default material, so a cut that frames them splits in style.
- Anchor aspect must equal the anchor camera resolution; cropping shifts the projection, so re-render the anchor instead.
- Imported meshes are not subdivided, so large low-poly faces bend the projection. Subdivide first or set `"project_anchor": false`.
- Props whose own texture is their identity (signs, emblems) set `"project_anchor": false`.
- A relative anchor path is looked up in the current folder first, then next to the spec.

Side-wall acceptance, per camera that frames a wall the anchor did not face:
```
python "<skill_dir>/scripts/misen.py" scene qa --image stage/loc01/cam_side/pass1_color_plate.png --kind any --style-ref anchor_wide.png
```
Pass only if `metrics.style_consistency` has `lab_hist_cosine` >= 0.72, `lab_mean_delta_e` <= 28 and `edge_density_ratio` within 0.55 to 1.85, and a 1:1 look at the wall shows painted texture, not a flat default band.
Fail: give the wall a stock `texture` and re-render (first choice). One run projects one anchor, so a second painted anchor is a separate run with its own `--out` and `--anchor-camera`, taking only that camera's plate; never re-run the primary `--out` with another anchor, because every camera would be re-rendered and re-signed.

## `layout.json` and scene cards

Written at `<out>/layout.json` with `location_id`, `layout_rev`, per-object boxes and `blocks_sightline`.
Cards (owned by misen-prose) carry `location_id`, `pov_anchor`, `props_used`, `props_in_reach`, `sightlines` and `exit_vectors`; `prose cards` fails a prop missing from the layout (teleportation), reach measured from the anchor box beyond limit, a sightline crossing a blocking object, and an exit that is not a door, window or stair class.

## Signed manifest

`stage_plate_manifest.json` binds hashes of passes 1 to 5, the legend, layout, scene file, camera id, resolution, `layout_rev` and `blender_exit_verified` (true only after the process is gone) into `binding_sha256`. One changed bit in any pass (resizing, grading, a diffusion touch-up) or in the manifest fails verification, and the only fix is a re-render. Diffusion later touches only the character and a narrow contact band, never the plate. Plates with different signatures never mix in one scene.

## Failures

| Symptom | Cause | Action |
|---|---|---|
| `no Angelo or Blender found` (exit 2) | nothing in the lookup order | set `ANGELO_EXE` or `BLENDER_EXE`, or pass `--engine`; a dry run still works and names a bare `blender` |
| `permission_denied` (exit 1), Hunyuan3D | its licence excludes some territories, so any such mesh taints distribution | replace with an MIT TRELLIS.2 or CC0 asset; renaming does not evade the scan |
| `sha256 mismatch` (exit 1) | file differs from the declared hash | re-download, or re-declare after checking provenance |
| `asset file missing` (exit 1) | path relative to the wrong folder | asset paths resolve next to the spec |
| `needs a color, texture or textured asset` (exit 2) | grey prop | set `color`, `texture` or `asset` |
| `anchor plate ... not found` (exit 2) | not in the current or spec folder | read both tried paths, fix the run location |
| `anchor plate aspect ... differs` (exit 2) | anchor ratio differs from the camera | re-render the anchor at the camera ratio |
| `run_id mismatch`, `missing or stale` | stale output or abnormal exit | use a fresh `--out`; never move result files by hand |
| object-id pixels match no legend color | filtering or color management | check engine version and `--factory-startup`; do not patch the worker |
| `--verify-manifest` lists `sha256 does not match` or `manifest edited`; `scene composite` raises `PlateSignatureError` | a pass or the manifest was edited | re-render for a new signature |
| composite passes but the desk grew | guides do not lock scale | add foreground occluder colors, move the camera closer |
| `invalid choice` (exit 2) on `prose cards` or `scene qa` | partial or older plugin copy; both ship in the same package | reinstall the whole plugin: `python -m misen install --agents claude` |

OBJ import is tested; `.glb`, `.gltf` and `.fbx` are accepted but untested. Fallback: open the file in Blender, export it as OBJ with its textures, point `asset` at the OBJ with its SHA-256 in `license_info`, and list each texture as a top-level `assets` record (`path`, `sha256`, `license`) so the asset check hashes it too. Cloud Blender and generated-mesh textures are untested; try one camera first.
