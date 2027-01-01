# Lettering, delivery files and showcase (`typeset`, `encode-webp`, `showcase`)

```text
python "<skill_dir>/scripts/misen.py" scene typeset --image master.png --title "제목" --out poster.webp [--preset default_cream|playful_pop|cool_editorial|noir_gold] [--badge "태그"] [--font-role title_bold]
python "<skill_dir>/scripts/misen.py" scene encode-webp --input final/cut_07.png --out final/cut_07.webp --require-lossless
python "<skill_dir>/scripts/misen.py" crack showcase --spec work_spec.json --asset-base-url https://assets.example.invalid/work --out showcase
```

## Delivery Specs & Safe Zones (Masters stay 100% text-free)

| Kind | Generation -> Master / Delivery | Face share | Safe-zone & Typography Rule |
|---|---|---|---|
| `cover` (`2:3`) | `1472x2208` -> `5888x8832` 8K PNG master + lossless VP8L `poster.webp` | `22..35%` | Face top third, 4 corners empty, title bottom center (`y 66..93%`), right-17% UI clear |
| `card` / `cut` (`3:2`) | `2208x1472` lossless `VP8L` WebP (`<= 4,850,000` B) | `40..48%` | Right-17% (`x >= 299` px at 360 px) clear of subjects/text |
| `banner` (`16:9` / `3:1`) | `2560x1440` (`7680x4320` master) or `1800x600` | Location | Subject inside central 50% horizontal band |
| `square` (`1:1`) | `1024x1024..1536x1536` | Icon | 12% margin all sides for circular crops |

## `typeset`, `encode-webp` & `showcase` Guards

- **Windows/Hangul hardening (`misen/typeset.py`)**: Loads OFL fonts in-memory via `io.BytesIO(Path(font).read_bytes())`, wraps long Korean titles into balanced 2-line clauses, enforces fill-vs-stroke WCAG contrast `>= 4.5:1`, sanitizes missing `·` -> `|`, blocks `--out == --image`, and rejects right-17% UI intrusion unless `--allow-ui-overlap`.
- **Lossless VP8L gate**: `.webp` outputs require `webp_codec: "VP8L"` under `4,850,000` B by default (`--allow-lossy` only for non-delivery previews; if VP8L overflows, lower cut detail LoRA and re-render at full resolution).
- **Custom HTML lettering / bubbles**: Headless Chromium 4x native layer with logged OFL font license (`2..3.5` px bubble stroke; zero system-sans ellipses, English subtitles, or fake Hanja watermarks).
- **Track A showcase & empty-bg signage**: `crack showcase` builds local HTML/banner for safe Track A works only (hard-refuses Track B, unsafe ratings, PII, non-HTTPS, or non-ASCII filenames). Empty-background sign replacement is Track A/released-only at `2560x1440` before upscaling, never on signed 3D plates.

## NEVER

- Ship `VP8_size_capped` lossy WebP, overwrite a text-free master, enlarge a 2K title onto an 8K master, or send Track B backgrounds to external signage editors.
