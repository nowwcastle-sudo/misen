---
name: misen-canon
description: "Use when a serialized story or webtoon needs one source of truth: continuity and timeline checks, character facts, foreshadowing payoffs, exact-quote checks, or an optional recurring 3D room whose props prose and pictures must both obey. MUST use for 설정집, 세계관, 인물 설정, 연속성, 고증, 타임라인, 설정 충돌, 복선 회수, 인용 원문 대조, 방 구조 고정, 소품 위치, 배경이 컷마다 달라져, series bible, character sheet, timeline, continuity check, foreshadowing ledger, room layout, stage plate. Keeps eight local Markdown canon packs (optional private NotebookLM mirror) and optional 3D room layouts. Not for drafting scenes (misen-prose) or art (misen-scene)."
---

# misen-canon

Manages the eight-pack canon vault (`canon_packs/<pack>.md` + `nlm_manifest.json`) and optional 3D
room layouts (`layout.json` checked by `prose cards`, plates optionally used by scene art).
Run `python "<skill_dir>/scripts/misen.py" <group> <command>` (`<skill_dir>` is this folder).
Output is JSON. Exit 0 ok, 1 failure, 2 input error or approval needed;
`package not found`: set `MISEN_ROOT` to the plugin checkout.

## Before you start, ask

- Meaning, an exact value, or an optional room stage? Pick the row below.
- Is the fact canon yet? Only approved scenes (`project approve`) and owner decisions are; drafts never are.
- Will the place appear in 3+ cuts and need a 3D stage? If not, keep `layout.json` lightweight or skip `scene stage`.
- Which walls will cameras frame? A wall an anchor never faced needs a second anchor.

## Route

| Need | Do | Load |
|---|---|---|
| New vault | `canon provision --work-dir . --slug <slug>` | none |
| Add or change canon | edit the pack, then `canon sync` | vault |
| Continuity, foreshadowing, meaning | `canon query` on the packs below | vault |
| Quote about to enter canon | `canon verify-span` | vault |
| Ids, counts, stats, coordinates | the JSON named in vault: Where values live | vault |
| Optional 3D room, prop position | `scene stage` | stage |
| Stage error or manifest | stage: Failures section | stage |

## Question to pack

| Question | `--packs` |
|---|---|
| setting rule or contradiction | `P1_world` |
| character facts, address, voice | `P2_cast` |
| open foreshadowing | `P3_plot` |
| timeline, long-range continuity | `P3_plot,P4_manuscript` |
| ending or trigger contradicts its meaning | `P5_system` |
| candidate style or subtext violation | `P6_style` |
| outfit, stage, palette | `P7_visual` |
| why a decision changed | `P8_decisions` |

## Load rules

- vault = `references/canon-vault.md`: MANDATORY, read in full, before any canon command except `provision`, and before a value lookup.
- stage = `references/stage.md`: MANDATORY, read in full, before writing `stage_spec.json` or reading a stage failure.
- Canon work: do NOT load stage. Stage work: do NOT load vault.

## Stop conditions

- `canon sync` fails twice on one pack: stop, report `vault: unavailable, local-only`, work locally.
- Cleanup or studio export without owner approval: stop at the printed list.
- Manifest verification fails: re-render.
- Same stage error after two fixes: stop and report.

## NEVER: vault

- Write a notebook answer into canon: summaries drop exact values, silently changing canon.
- Treat zero matches as absence: search matches words, not meaning.
- Paste criteria into the question: over 3,000 chars is refused. Put criteria in a pack.
- Split canon into new pack ids: other ids are refused and fragments break retrieval.
- Keep closed volumes in P4: past 150,000 chars retrieval misses text.
- Write a YAML header into a pack or edit the mirror: sync builds headers and mirror edits never reach V1.
- Upload names, contacts or credentials: the mirror stores them with a third party.

## NEVER: stage

- Redraw a rendered background with diffusion: each cut invents new furniture.
- Resize, grade or edit pass 1 or the manifest: hashes are signed, so the plate is rejected.
- Use Hunyuan3D meshes: its licence excludes territories; the asset check blocks any record naming it.
- Patch prose around a wrong room: cards and layout disagree; raise `layout_rev`, re-render.
