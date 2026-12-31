---
name: misen-prose
description: Plan, draft, revise, simulate and release Korean web novels and 크랙 story-chat bots with misen (cards, four passes, AI-slop lint, crack simulate, local project state). Use for 웹소설 써줘, 퇴고, 대사가 다 똑같아, 캐릭터챗/봇 등록, 키워드북, 시뮬레이션, or AI-sounding narration in a misen project. Always use when a project contains scene_cards.json, RULES.md+SETTING_DICT.md, or .misen.json. Not for polishing outside misen, canon packs (misen-canon), images (misen-scene).
---

# misen-prose

`M` = `python "<skill_dir>/scripts/misen.py"` (JSON). Exit 2: set `MISEN_ROOT` or `python -m misen install`.

Terms:
- Beat: one tracked scene or cut in `.misen.json` / `state.json`.
- Plane 1: deterministic lint (`prose`, `crack`). Plane 2: advisory `sepia` review.
- HARD fails (exit 1); STYLE/ADVISOR/CAL warn (`ADVISOR` never blocks).
- CV: char-count sentence-length variation. M1-M6: reference sections.
- `tempt`/`exploit`/`indict`/`mirror`: rival flaw attacks. `props_in_reach`: reachable props. craft-allow: demotes one HARD gate.

## 0 First run
1. `M rig doctor`; `M project init --project . --slug <slug> --mode <mode>` creates `.misen.json` and `state.json`.
2. Copy `assets/example/` in; `M prose cards scene_cards.json --layout-dir stage` exits 0; replace content.
3. Canon & rooms: `misen-canon` manages `canon_packs/` and optional `stage/<location_id>/layout.json`.

## Router: ask once
| Ask | Sets | Wrong guess |
|---|---|---|
| Own topic or draft? | card source | story replaced |
| Ever public? | `release_track` | public release ends Track B |
| External or relational? | `genre_profile` | thriller floors fail romance |
| Book, bot, direct, both? | `mode` novel, crack_compile, crack_direct, dual | wrong user lines |
| How long? | manifest scale `tier` | four scenes for a book |
Unanswered: genre from premise (romance, literary, else thriller), `dual`, `track_b_original_unreleased`, `short_novel_200_300p`; confirm before drafting.

## 1 Cards
MANDATORY: `references/cards-and-stage.md`. Do NOT load other references.
Use `--stage outline` while filling; drop it for HARD 0 before drafting.
`crack_direct`: MANDATORY `references/crack-direct.md` (3-file lock, interlocking beats, `hook-audit`).
Locked: owner blueprint, then wait. MANDATORY `references/owner-review.md`.

## 2 Draft (high freedom, load nothing)
- Fix the last-line feeling first; cut beats that do not lead there.
- Commit to one `props_in_reach` item early; the climax acts on it.
- Split voices by speech level (반말, 존댓말, 하오체) from the first line.
- Story chat: end on an NPC act or world fact; fork stays open, no menu.

## 3 Four passes + Plane 2 review
MANDATORY: `references/revision.md`; `references/dialogue.md` (voices/leaks); `references/craft-principles.md`.
`M prose prose drafts/S03.md --cards scene_cards.json`, then `M prose revise-gate --before a.md --after b.md --pass 1..4`.
Plane 2 advisory `sepia` review -> humanize non-exempt flagged spans only -> Plane 1 vetoes (Track B stays local).

## 4 Approve & release
~~~text
M project approve --project . --beat S03 --kind prose --file drafts/S03.md
M project status --project .
M release --project . --target novel|crack
~~~
Owner review before release: `references/owner-review.md`.

## 5 Compile, simulate & launch
`dual`/`crack_compile`: `references/dual-compile-and-crack.md`. `crack_direct`: `references/crack-direct.md`. `novel`: skip.
Run `M crack simulate --spec work_spec.json --turns 8` before registration.
Register: `references/launch-ops.md`. Publish, `crack approve-gate-a`, bigger batches: owner-only, print, do not run.

## NEVER
- Prose before locked cards: lint misses causality; pass 1 redoes it.
- Every love interest `tempt`: cast reads as one.
- Teacups, necktie knots, window gazes: model defaults, not anchors.
- A gloss ("that meant...") after a climax: told emotion.
- User lines in a chat package: `crack compile-check` and `crack simulate` fail.
- Pass unanswered owner checkpoint: passing lint is not owner approval.
- Hand-edit `state.json` or `work_spec.json`.
- Put unapproved craft-allow tags in drafts.
