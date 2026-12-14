# Rights and licensing

## Contract

`python "<skill_dir>/scripts/misen.py" scene template-rights|template-audit-licenses|prompt-lint ...`
- Exit 0 allowed, 1 blocked by rights, 2 input error.
- `scene template-rights --template <id> --release-track <track>` and `scene prompt-lint --release-track <track> --asset-manifest assets.json` apply the merged rights policy; `misen rig show` prints the policy layers.
- `scene template-audit-licenses --models-root <dir>` re-reads local `.civitai.info` licence records for profile LoRAs.
- External serial work always needs `--template-profile`; a profile id checks every template under it.

Ring 0 policy keys (a private Ring 1 rig may replace these per track; nothing else is overridable):

| Policy key (per track) | Values | Ring 0 default |
|---|---|---|
| `unrecorded_license_policy` (asset with no licence record) | `allow_by_default`, `warn`, `block` | `block` |
| `explicit_non_commercial` model weights (LoRA, checkpoint, merge, adapter) | `allow`, `warn`, `block` | `block` |
| `explicit_non_commercial` other assets (font, 3D, texture, image, audio) | `allow`, `warn`, `block` | `block` |

Manifest sketch for `--asset-manifest`:

```json
{"assets": [
  {"name": "lamp.glb", "license": "CC0", "provenance": "TRELLIS.2", "sha256": "<64 hex>"},
  {"name": "title_font.otf", "license": "OFL-1.1", "commercial_ok": true},
  {"name": "local_merge.safetensors"},
  {"name": "style.safetensors", "allowCommercialUse": ["RentCivit"]}
]}
```

Under the Ring 0 default the third entry blocks as unrecorded and the fourth as non-commercial weights.

## Decisions

- Two axes per model: `weights_license` (what the weights licence allows) and `output_commercial_allowed` (whether generated images may be sold). Only the output axis gates a commercial release: a non-commercial weights licence can still permit selling outputs.
- Recorded 2026-12 for the Anima preview: non-commercial weights licence, while the model card permits commercial use of generated images. Cards change; re-read the card at each base-model update and before each release.
- "Explicitly non-commercial" means `commercial_use: false`, `explicit_non_commercial: true`, `output_commercial_allowed: false`, a `.civitai.info` whose `allowCommercialUse` lacks Image, or a licence string with NC, non-commercial or personal-use. Anything else without a record is `unrecorded`.
- Tracks (SKILL.md Terms) decide handling: Track A may build a showcase; Track B never does and nothing of it leaves the machine. Tracks group into families (story-chat versus external serial); a relaxation granted for one family never extends to another.
- Fonts used for lettering follow the same policy (`references/typesetting-and-delivery.md`).
- Need a mesh: TRELLIS.2 (MIT) or CC0 assets.

## NEVER

- Use Hunyuan3D output, or rename it to pass: every version and spelling is blocked on every track by code, not policy, because its 2.1 licence excludes a territory.
- Relax a block by editing Ring 0: relaxations belong in a private rig, per track, with the reason recorded.
