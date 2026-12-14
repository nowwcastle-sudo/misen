---
name: misen-prose
description: Plan, draft, revise and release Korean web novels and 크랙 story-chat bots through the misen gate (cards, four passes, sealed judges); needs the misen plugin package. Use for 웹소설 써줘, 퇴고, 대사가 다 똑같아, 캐릭터챗/봇 등록, 키워드북, 심사 반려, judge reject, ledger, or AI-sounding narration in a misen 웹소설 project. Always use when a project contains scene_cards.json or contracts/. Not for polishing outside misen, rooms (misen-canon), images (misen-scene).
---

# misen-prose

`M` = `python "<skill_dir>/scripts/misen.py"` (JSON out). Exit 2 about the package: set `MISEN_ROOT` to the plugin or `python -m misen install`.

Terms:
- Beat: one scene sealed, submitted, judged. Plane 1: lint on the frozen bytes at `submit`.
- HARD fails (exit 1); STYLE warns. CV: sentence-length variation. M1-M6: reference sections.
- `tempt`/`exploit`/`indict`/`mirror`: how a rival attacks the hero's flaw.
- `props_in_reach`: props the viewpoint character can touch. craft-allow: tag demoting one gate.

## 0 First run
1. `M rig doctor`; judges run on rig `judge.runner` (default `claude`).
2. Copy `assets/example/` in; `M prose cards scene_cards.json --layout-dir stage` exits 0; replace content.
3. Rooms: misen-canon writes `stage/<location_id>/layout.json`.
4. The first `contract seal` creates the project and ledger.

## Router: ask once
| Ask | Sets | Wrong guess |
|---|---|---|
| Ever public? | `release_track` | one public release ends Track B eligibility |
| Conflict external or relational? | `genre_profile` | thriller floors fail relationship scenes |
| Book, bot, both? | `mode` novel, crack_compile, dual | user lines written, or interiority lost |
Unanswered: genre from the premise (romance, literary, else thriller), `dual`, `track_b_original_unreleased`; show them before sealing.

## 1 Cards
MANDATORY: `references/cards-and-stage.md`. Do NOT load other references.
Add `--stage outline` while filling; drop it (locked) for HARD 0 before drafting.

## 2 Draft (high freedom, load nothing)
- Fix the last-line feeling first; cut beats that do not lead there.
- Commit to one `props_in_reach` item early; the climax acts on it.
- Split voices by speech level (반말, 존댓말, 하오체) from the first line.
- Story chat: end on an NPC act or world fact; the fork stays open, no menu.

## 3 Four passes
MANDATORY: `references/revision.md`; `references/dialogue.md` only when voices blur or leak.
`M prose prose <file> --cards scene_cards.json`, then `M prose revise-gate --before a.md --after b.md --pass 1..4`.

## 4 Gate loop
MANDATORY: `references/gate-loop.md`. Do NOT load craft references.
~~~
M contract seal --project . --beat S03 --contract contracts/S03.json
M submit --project . --beat S03 --candidate drafts/S03.md
M judge run --project . --submission <sha256-prefix>
M materialize --project .
M ledger status --project . --payload-out head.txt
~~~
Owner-only, print, do not run: `ssh-keygen -Y sign -n misen-release-v1 -f <key> head.txt`, then `M release --project . --target novel --ssh-sig head.txt.sig`.
Second REJECT on order, causality, turn or stage: the cards are wrong; step 1, re-seal.

## 5 Compile and launch
`dual`/`crack_compile`: MANDATORY `references/dual-compile-and-crack.md`. `novel`: skip it.
Register: MANDATORY `references/launch-ops.md`. Publish, `crack approve-gate-a`, bigger batches: owner-only, print, do not run.

## NEVER
- Prose before locked cards: lint cannot see causality; pass 1 redoes it.
- Thriller for a romance premise nobody confirmed: every scene fails conflict floors.
- Every love interest `tempt`: the gate passes, the cast reads as one.
- Teacups, necktie knots, window gazes: model defaults, not anchors.
- A gloss ("that meant...") after a climax: judges read told emotion.
- User lines in a chat package: the choice is pre-made; `crack compile-check` fails.
- Resubmit a quarantined beat (exit 3) or with a blocker unfixed: each submit spends an attempt.
- Host-reported PASS as release-ready: release needs the owner signature.
- Hand-edit `approved/` (materialize wipes it), ledger (`ledger verify` exits 2), `work_spec.json` (export overwrites).
- craft-allow without a sealed rule: Plane 1 fails, the attempt is spent.
