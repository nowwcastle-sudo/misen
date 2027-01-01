# Canon vault (`canon_packs/<pack>.md` + `nlm_manifest.json`)

```text
python "<skill_dir>/scripts/misen.py" canon provision --work-dir . --slug <slug> [--backend nlm]
python "<skill_dir>/scripts/misen.py" canon sync --work-dir . [--packs P3_plot,P4_manuscript]
python "<skill_dir>/scripts/misen.py" canon query --work-dir . --packs P3_plot --question "복선 F03"
python "<skill_dir>/scripts/misen.py" canon verify-span --work-dir . --span-file quote.txt [--packs P4_manuscript]
```

## Layers & Where values live

| Layer / Value | Source of truth | Rule |
|---|---|---|
| V1 local master | `canon_packs/P1..P8.md`, `nlm_manifest.json` | Sole write master; body only (no hand YAML header) |
| V2 optional mirror | private NotebookLM (`--backend nlm`) | Built by `sync`; Track B stays `local-markdown` |
| Scene ids, props, reach, sightlines | `scene_cards.json` | Packs cite path, never copy counts/coords |
| Stats, endings, keywordbooks | `crack_package.json` / `work_spec.json` | Never paraphrase thresholds from a query |
| Room coordinates & occluders | `stage/<location_id>/layout.json` | Packs name `location_id` only |
| Exact quotes | manuscript files (`<= 1,800` NFC chars) | Verify via `canon verify-span` before citing |

## Precedence & Promotion

- Only `misen project approve` (`state.json`) beats and owner decisions enter canon; drafts and query summaries are proposals.
- Approved manuscript (`P4_manuscript`) outranks `P1..P3` and `P5..P7`; log conflict resolution in `P8_decisions`.
- Retcons to `P4_manuscript` require owner approval + `P8_decisions` entry.

## Fixed 8-Pack Schema

| Pack | Holds | Never holds |
|---|---|---|
| `P1_world` | Rules + cost/limit, places, institutions | Stats, coordinates |
| `P2_cast` | Role, want, address per listener, voice markers, relations | Hex colors, long dialogue dumps |
| `P3_plot` | Chapter arcs, `>= 2`-scene foreshadowing ledger (`open`/`paid`), timeline | Full card prose |
| `P4_manuscript` | Active volume approved scenes (`< 150,000` chars; `pack_sources` globs) | Drafts, closed volumes |
| `P5_system` | Story meaning of stats/endings/triggers + gating scene id | Threshold numbers, keyword arrays |
| `P6_style` | Person, tense, register, subtext rule + 1 example | Lint numeric thresholds |
| `P7_visual` | Outfits per arc, `location_id` map, palette meaning | Hex codes, raw diffusion prompts |
| `P8_decisions` | Dated decision, rejected options + reason, touched files | Typos or minor wording tweaks |

## Failure & Anti-Default Matrix

| Signal / Trap | Counter-Action |
|---|---|
| `vault manifest missing` / `no local files` (exit 2) | Run `canon provision` or fix `pack_sources` glob under `--work-dir` |
| `content_fingerprint_mismatch` / `stale_citations` (exit 1) | Discard stale answer; re-run `canon sync` (shrink pack if >150k chars) |
| `approval_required` on `retire-cleanup` / `studio-export` | Stop and show printed batch to owner; `--confirm` is owner-gated |
| ❌ Sending prose template to `local-markdown` query | ✅ Pass bare domain keywords; open matched `file:line` directly |
