# Lettering, delivery files and showcase

## Contract

`python "<skill_dir>/scripts/misen.py" scene typeset|encode-webp ...` and `... crack showcase ...`. A missing Pillow or numpy exits 2 with an install hint (the launcher re-runs once under the rig's `python.visual`; `misen rig show` prints it).

### Delivery gate (`scene encode-webp`)

```text
python "<skill_dir>/scripts/misen.py" scene encode-webp --input final/cut_07.png --out final/cut_07.webp --require-lossless
```

- With `--require-lossless`: exit 0 only for lossless VP8L under the cap (default `--max-bytes 4850000`); exit 1 writes nothing; 2 input error. No `jq` or other tool is needed.
- Without the flag, exit 0 is not a pass: when lossless exceeds the cap the encoder tries lossy qualities 95, 92, 90, 88, writes the file and reports `webp_codec: VP8_size_capped`. Only `webp_codec: VP8L` is deliverable; exit 1 then means even quality 88 exceeds the cap.

### Cover title (`scene typeset`)

`misen scene typeset --image master.png --title "제목" --out poster.webp [--size WxH] [--preset default_cream|playful_pop|cool_editorial|noir_gold|<file.json>] [--badge "텍스트"] [--font-role title_bold|title_playful|title_round|title_heavy|body] [--allow-lossy]`, or `--plan matrix_plan.json --phase gate_a`, draws a declarative OFL-backed cover treatment (`misen/typeset.py`; lower gradient, title stroke, optional pill badge; single Korean line, 2:3 output). Exit 0 written, 1 no cover in the chosen gate, 2 input error.
- **Presets**: `default_cream` (cream fill, dark stroke), `playful_pop` (bright yellow/pink), `cool_editorial` (slate cool tone), `noir_gold` (gold on deep dark), or pass a custom JSON file path via `--preset`.
- **Badge glyph fallback**: `--badge` sanitizes unsupported middle-dot glyphs (`·` -> `|`) automatically when the selected font lacks `U+00B7`.
- **Font roles & OFL rights**: `--font-role` overrides the preset role using rig `typeset.font_paths` (Google OFL display fonts such as DoHyeon, BagelFatOne, Jua, GasoekOne) before generic discovery; list any font in the asset manifest and run `misen scene template-rights --template <id> --release-track <track> --asset-manifest assets.json` (exit 1 blocks it for that track).
- **Master overwrite guard**: refuses (`ValueError`) whenever `--out` resolves to the same path as `--image`.
- **VP8L lossless default**: `.webp` outputs enforce `require_lossless=True` (`webp_codec: VP8L`) by default and raise `ValueError` if oversized instead of silently emitting lossy `VP8_size_capped`. Pass `--allow-lossy` only for non-delivery draft previews.

### Showcase (`crack showcase`)

`misen crack showcase --spec work_spec.json --asset-base-url https://assets.example.invalid/work --out showcase` writes a local `index.html` and a one-line banner file for the description. It publishes nothing; publishing is an external release that needs owner approval.
- Exit 0 built; 1 refused for a Track B work (manifest `release_track`, spec `track`, `is_original_submission`), unsafe twins, personal data or credential patterns (including linked documents), `rights_verified: false`, a non-HTTPS URL or a non-ASCII file name; 2 input error (URL and file names are not echoed).
- Fix the cause: on Track B build none before release; on a personal-data hit remove it from the spec or linked document; for exit 2 check that the URL is an HTTPS directory and files are ASCII `name.webp`.
- Build one only for a safe-rated Track A work that passed a measured signal.

### Delivery files

| Format | Ratio, delivery | Face share | UI avoidance |
|---|---|---|---|
| cover | 2:3, generate 1472x2208, upscale to a 5888x8832 PNG master (no byte cap; `scene qa --kind cover --require-8k`), plus a WebP made by `scene typeset --size WxH` at a size whose lossless file fits the cap (start at 1472x2208) | 22 to 35% of height | face in the top third, corners empty, title bottom center |
| emotion card or event cut | 3:2, 2208x1472 lossless VP8L WebP | 40 to 48% of height | keep the right 17% clear of subjects |
| banner | 16:9 2560x1440 (master 7680x4320), or 3:1 1800x600 | location-centered | subject inside the central 50% horizontal band |
| square | 1:1 1024x1024 to 1536x1536 | icon | 12% margin all sides for circular crops |

`--kind` differs per tool: `scene prompt-lint` accepts cover, card, ending, cut; `scene qa` accepts cover, card, ending, banner, banner3, square, any (check event cuts as `card`).

## Decisions

Masters stay text-free (SKILL.md NEVER). Prompt `no text, no speech bubble, no watermark`; lettering goes on the final delivery file, never on the master used for QA. The numbers below are defaults: change one only for a stated reason (a busy top third, another platform crop) and record it in the receipt.

### Which typography path

| Case | Path | Receipt |
|---|---|---|
| default, every cover | `scene typeset` (one built-in treatment, open-licence font) | the command's JSON |
| the owner asks for a custom face or finish | HTML layer: a Korean-only title rendered at 4x native size in headless Chromium, composited on the delivery file | the owner's request, the font and its licence record, why `typeset` was not enough |
| bubbles and in-panel lettering | HTML layer as above | font and licence record |

Placement for both paths: bottom center, `y` 66 to 93%, 12% side margins; the top third (face and gaze) and the four corners (platform rank and age badges) stay empty.

### Bubbles and lettering

The four tells of machine lettering, each a reject: a default system sans in geometric ellipses; right-angle UI boxes; English subtitles on a Korean cover; faint fake Chinese-character watermarks behind the title. Measured stroke for dialogue bubbles: 2 to 3.5 px at delivery size.

The cover character must match the official costume reference sheet: a reused draft with a different crest or bare hands reads as another person.

### Environment signage (empty backgrounds only)

Allowed only for Track A works or locations already released; never for Track B or unreleased works (SKILL.md NEVER: nothing of them leaves the machine). Record the tool, the track and the release status in the receipt.
- Only backgrounds with no people, hands, faces or costume, and only with an image-edit tool whose output carries no watermark and keeps the input resolution. Check a sample first: scan the corners at 1:1 and compare pixel dimensions with the input; if either fails, discard the result and switch tool. The result serves a place banner alone.
- Replace everything, including small far signs, at 2560x1440 before enlarging to the master; enlarging first freezes broken pseudo-glyphs sharply.
- Give each sign a coordinate, a 2 to 6 character phrase and, per business type, face character, material and emission; "natural Korean sign" alone yields default gothic.
- Pass A replaces all at once. Pass B re-requests any sign under 25 px as a 512 px or larger tile with context and composites only that sign through a 16 to 24 px feathered polygon (`mask == 0` preserved). Inspect every sign tile and the lower right corner 1:1.

## NEVER

- Ship a `VP8_size_capped` file: 4:2:0 chroma subsampling smears fine lines, catchlights and hair-tip colour. Delete it, lower that cut's detail and render again at full resolution.
- Re-encode the 8K cover master to WebP or relax `--max-bytes` for a platform upload: the master never fits losslessly; keep the PNG master of record plus the smaller lossless WebP.
- Enlarge a 2K title: stroke edges blur.
- Mix an edited signage image into a 3D pass-1 plate or use it as a character composite background: it is not a signed plate.
