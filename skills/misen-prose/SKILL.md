---
name: misen-prose
description: Plan, draft, revise and release Korean web novels and 크랙 story-chat bots through the misen gate (cards, four passes, sealed judges); needs the misen plugin package. Use for 웹소설 써줘, 퇴고, 대사가 다 똑같아, 캐릭터챗/봇 등록, 키워드북, 심사 반려, judge reject, ledger, or AI-sounding narration in a misen project. Always use when a project contains scene_cards.json, RULES.md+SETTING_DICT.md, or contracts/. Not for polishing outside misen, rooms (misen-canon), images (misen-scene).
---

# misen-prose

`M` = `python "<skill_dir>/scripts/misen.py"` (JSON). Exit 2: set `MISEN_ROOT` or `python -m misen install`.

Terms:
- Beat: one sealed scene. Plane 1: deterministic lint at `submit`. Plane 2: advisory `sepia` review.
- HARD fails (exit 1); STYLE/CAL warn. CV: sentence-length variation. M1-M6: reference sections.
- `tempt`/`exploit`/`indict`/`mirror`: rival flaw attacks. `props_in_reach`: reachable props. craft-allow: demotes one gate.

## 0 First run
1. `M rig doctor`; judges run on rig `judge.runner` (default `claude`).
2. Copy `assets/example/` in; `M prose cards scene_cards.json --layout-dir stage` exits 0; replace content.
3. Rooms: misen-canon writes `stage/<location_id>/layout.json`.
4. First `contract seal` creates the project and ledger.

## Router: ask once
| Ask | Sets | Wrong guess |
|---|---|---|
| Own topic or draft? | card source | story replaced |
| Ever public? | `release_track` | public release ends Track B |
| External or relational? | `genre_profile` | thriller floors fail romance |
| Book, bot, direct, both? | `mode` novel, crack_compile, crack_direct, dual | wrong gates/user lines |
| How long? | manifest scale `tier` | four scenes for a book |
Unanswered: genre from premise (romance, literary, else thriller), `dual`, `track_b_original_unreleased`, `short_novel_200_300p`; confirm before sealing.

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
`M prose prose <file> --cards scene_cards.json`, then `M prose revise-gate --before a.md --after b.md --pass 1..4`.
Plane 2 advisory `sepia` review -> humanize non-exempt flagged spans only -> Plane 1 vetoes (Track B stays local).

## 4 Gate loop
MANDATORY: `references/gate-loop.md`. Do NOT load craft references.
~~~
M contract seal --project . --beat S03 --contract contracts/S03.json
M submit --project . --beat S03 --candidate drafts/S03.md
M judge run --project . --submission <sha256-prefix>
M materialize --project .
M ledger status --project . --payload-out head.txt
~~~
Host-reported PASS: owner signs; `M release` builds locally (`references/owner-review.md`).

## 5 Compile and launch
`dual`/`crack_compile`: `references/dual-compile-and-crack.md`. `crack_direct`: `references/crack-direct.md`. `novel`: skip.
Register: `references/launch-ops.md`. Publish, `crack approve-gate-a`, bigger batches: owner-only, print, do not run.

## NEVER
- Prose before locked cards: lint misses causality; pass 1 redoes it.
- Every love interest `tempt`: cast reads as one.
- Teacups, necktie knots, window gazes: model defaults, not anchors.
- A gloss ("that meant...") after a climax: told emotion.
- User lines in a chat package: `crack compile-check` fails.
- Resubmit quarantined beat (exit 3) or unfixed blocker: spends an attempt.
- Pass unanswered owner checkpoint: gate PASS is not approval.
- Hand-edit `approved/`, ledger, or `work_spec.json`.
- craft-allow without sealed rule: Plane 1 fails, attempt spent.
