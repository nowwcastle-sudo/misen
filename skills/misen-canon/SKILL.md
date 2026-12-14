---
name: misen-canon
description: "Use when a serialized story or webtoon needs one source of truth: continuity and timeline checks, character facts, foreshadowing payoffs, exact-quote checks, or a recurring room whose props prose and pictures must both obey. MUST use for 설정집, 세계관, 인물 설정, 연속성, 고증, 타임라인, 설정 충돌, 복선 회수, 인용 원문 대조, 방 구조 고정, 소품 위치, 배경이 컷마다 달라져, series bible, character sheet, timeline, continuity check, foreshadowing ledger, room layout, stage plate. Keeps eight local Markdown canon packs and a rendered 3D room layout. Not for drafting scenes (misen-prose) or character art (misen-scene)."
---

# misen-canon

The room layout lives here because `layout.json` is canon: `prose cards` checks props,
reach and sightlines against it, and scene art uses its plates.
Run `python "<skill_dir>/scripts/misen.py" <group> <command>` (`<skill_dir>` is this folder).
Output is JSON. Exit 0 ok, 1 failure, 2 input error or approval needed (the JSON names which);
`package not found` or `not a misen plugin folder`: set `MISEN_ROOT` to the plugin checkout.

## Before you start, ask

- Meaning, an exact value, or a room? Pick the row below.
- Is the fact canon yet? Only approved scenes and owner decisions are; drafts never are.
- Will the place appear in 3+ cuts? If not, use a stock background and stop.
- Which walls will cameras frame? A wall the anchor never faced needs a second anchor.

## Route

| Need | Do | Load |
|---|---|---|
| New vault | `canon provision --work-dir . --slug <slug>` | none |
| Add or change canon | edit the pack, then `canon sync` | vault |
| Continuity, foreshadowing, meaning | `canon query` on the packs below | vault |
| Quote about to enter canon | `canon verify-span` | vault |
| Ids, counts, stats, coordinates | the JSON named in vault: Where values live | vault |
| Recurring room, prop position | `scene stage` | stage |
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

- Write a notebook answer into canon: a summary drops exact values, so canon silently changes.
- Treat "no evidence" or zero matches as absence: search matches words, not meaning.
- Paste criteria into the question: over 3,000 characters is refused, and the model grades
  them instead of reading canon. Criteria go in a pack.
- Split canon into many notes or new pack ids: other ids are refused, and fragments lose
  the cross-references retrieval needs.
- Keep closed volumes in P4: past about 150,000 characters retrieval misses text.
- Write a YAML header into a pack file or edit the mirror: sync builds the header itself,
  a hand-written one becomes body text, and mirror edits never reach V1.
- Upload names, contacts or credentials: the mirror stores them with a third party.

## NEVER: stage

- Redraw a rendered background with diffusion: each cut invents new furniture.
- Resize, grade or edit pass 1 or the manifest: hashes are signed, so the plate is rejected.
- Use Hunyuan3D meshes: its licence excludes territories; the gate blocks any record naming it.
- Patch prose around a wrong room: cards and layout disagree; raise `layout_rev`, re-render.
