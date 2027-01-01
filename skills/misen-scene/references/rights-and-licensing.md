# Rights and licensing (`template-rights` & `template-audit-licenses`)

```text
python "<skill_dir>/scripts/misen.py" scene template-rights --template <id> --release-track <track> [--asset-manifest assets.json]
python "<skill_dir>/scripts/misen.py" scene template-audit-licenses --models-root <dir> [names ...]
```

## Ring 0 Policy & Two-Axis Model Licensing

| Policy key / Axis | Ring 0 default | Rule |
|---|---|---|
| `unrecorded_license_policy` | `block` | Blocks any model, font, mesh, or texture lacking a license record |
| `explicit_nc_model_weights` | `block` | Checks `output_commercial_allowed` (output sale right, distinct from `weights_license`) |
| `explicit_nc_other_assets` | `block` | Fonts (OFL-1.1), meshes (MIT/CC0 + `sha256`), textures, audio have no weights exception |
| `track_a_public_growth` | Commercial output ok | Eligible for local `crack showcase` after measured signal |
| `track_b_original_unreleased` | Local-only | Zero public showcase, zero external CDN/cloud egress, zero Ring 1 promotion |
| `external_novel_webtoon` | Strictest | Requires `--template-profile`; checks every template and non-weight asset |

- Explicitly non-commercial signals: `commercial_use: false`, `output_commercial_allowed: false`, `.civitai.info` `allowCommercialUse` missing `Image`, or `NC`/`personal-use` license strings.

## NEVER

- Use or rename Hunyuan3D meshes (hard-blocked across all tracks by territory-exclusion code) or edit Ring 0 policies instead of a private Ring 1 rig overlay.
