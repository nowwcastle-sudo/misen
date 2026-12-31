# Canon vault: commands, authoring, failures

Every command: `python "<skill_dir>/scripts/misen.py" canon <command> --work-dir .` (add `--report out.json` to keep the JSON).
Routing, load rules, stop conditions and NEVER rules are in SKILL.md only.

## Three layers

| Layer | Holds | Rule |
|---|---|---|
| V1 local files | `canon_packs/<pack>.md`, `nlm_manifest.json`, manuscript, cards, layouts | The only write master. Commit every change. |
| V2 mirror | one private notebook per work, one source per pack (optional `--backend nlm`) | Built from V1 by `sync`. Never edited by hand. |
| V3 query | `canon query`, `canon verify-span` | Reads the active revision of the named packs only. |

The default backend is `local-markdown`: pinned revisions and offline term search over the pack files confined strictly under `--work-dir`.
Choose optional `nlm` only for a long serial where server-side retrieval is worth sending the text to a third party.

## Where values live

Meaning (arcs, relations, rules, reasons) is pack text. Values stay in the project's structured files, and the pack line names the file instead of copying the value:

| Value | File (project folder) |
|---|---|
| scene ids, props used, reach, sightlines | `scene_cards.json` |
| stats, endings, keyword books, start settings | `crack_package.json` (compiled to `work_spec.json`) |
| prop coordinates, blocking objects | `stage/<location_id>/layout.json` |
| optional room size and prop colors | `stage/<location_id>/stage_spec.json` |
| exact quotes | the manuscript files |

Any other value (a character's hex palette, an id list) goes in a JSON file the project names; the pack cites that path.
A pack may be built from several files: `nlm_manifest.json` key `pack_sources`, e.g. `{"P4_manuscript": ["manuscript/vol2/*.md"]}` (globs relative to `--work-dir`; `..` and escaping symlinks are rejected).

## What becomes canon, and which source wins

- Promotion: a fact enters a pack from an approved beat (`misen project approve`, recorded in `state.json`) or from an owner decision. Draft text, notebook answers and agent inferences are proposals: show them to the owner, and on approval log the decision in P8 before writing it into its pack.
- Precedence: approved manuscript text (P4) wins over P1-P3 and P5-P7, because readers have seen it. Amend the losing pack and add a P8 entry: what conflicted, which won, the scene id.
- A retcon (changing the manuscript instead) is owner-only: revise through misen-prose, then log it in P8.
- Two non-manuscript packs disagree: the later P8 decision wins; with no decision, ask the owner. P8 explains changes; it never overrides text.

## Commands in order

1. `canon provision --slug <slug> [--title T] [--backend nlm]`: validates `slug` (`[A-Za-z0-9_-]+`), writes `nlm_manifest.json` and eight stub packs (`# <pack>` only). Running it again changes nothing; an existing manifest alias is always kept. With `nlm` it also creates a notebook and checks that sharing is private (public: exit 2, make it private, rerun).
2. Edit `canon_packs/<pack>.md`, then `canon sync [--packs P3_plot,P4_manuscript]`. Only packs whose body hash changed get a new revision. Local files hold the body only; sync prepends the YAML header (`pack_id`, `rev`, `git_sha`, `supersedes`, `sha256`, ...) to the revision it pins.
3. `canon query --packs <ids> --question "..."` (or `--question-file q.txt`). `--limit N` caps local matches (default 8); `--keep-cited-text` only when the quote itself is needed.
4. `canon verify-span --span-file quote.txt [--packs <ids>] [--remote]` before a quote enters canon.
5. `canon studio-export --artifact data_table|mind_map|audio_critique|reader_briefing --confirm` (optional `nlm` only). `reader_briefing` also needs `--spoiler-safe`, which keeps only world and cast packs.
6. `canon retire-cleanup` (optional `nlm` only) prints the delete list and exits 2; add `--confirm` only after the owner approves that batch. Deletion is permanent.

## Reading the active revision

nlm backend only: the question template needs each pack's active `rev`. Two sources, same value:
- `canon sync` (safe to rerun): every pack prints `{"pack", "status", "rev"}`; `unchanged` means that `rev` is active.
- `nlm_manifest.json`: `packs.<pack>.active.rev` (null means never synced; sync first).

```text
[Scope] Answer only from P3_plot r0007 and P4_manuscript r0012.
[Question] One concrete question.
[Format] Cite per claim; say "no evidence" when unsupported.
```

## Pack skeletons

Headings are fixed; prose inside them is free.

| Pack | Sections | Never in it |
|---|---|---|
| `P1_world` | Rules (each with its cost or limit), Places, Institutions, Open questions | stats, coordinates |
| `P2_cast` | one block per character: role, want, address terms per listener, voice markers, relations | hex colors, long dialogue samples |
| `P3_plot` | Arc per chapter, Foreshadowing ledger, Timeline (scene id to in-world date) | card prose |
| `P4_manuscript` | the active volume's approved text, by scene id | drafts, closed volumes |
| `P5_system` | per stat, ending or trigger: what it means in story, which scene gates it | thresholds, keyword lists |
| `P6_style` | narration person and tense, register, subtext rules with one example each | lint thresholds |
| `P7_visual` | outfits per arc, location names to `location_id`, what each palette means | hex values, prompts |
| `P8_decisions` | dated entries: decision, rejected options with reasons, files or packs touched | wording or typo edits |

Minimal populated pack (`canon_packs/P2_cast.md`):

```markdown
# P2_cast

## 세영
- Role: narrator's rival; wants the archive key back.
- Address: to 무진 반말 since S07 (before: 존댓말); to elders 하십시오체.
- Voice: short clauses, never swears, deflects with questions.
- Relations: owes 무진 a debt (P3_plot F03).
- Palette: see `art/palette.json`, key `seyeong`.
```

## Authoring rules

- Pack ids are fixed: `P1_world` `P2_cast` `P3_plot` `P4_manuscript` `P5_system` `P6_style` `P7_visual` `P8_decisions`.
- P3 foreshadowing ledger vs scene cards: a setup paid off inside the same scene or the next one stays in the card. It enters the P3 ledger when its payoff is two or more scenes away or crosses a chapter: one line with id, planting scene id, promised payoff, status `open` or `paid` with the paying scene id. The ledger names card ids; it never copies card prose.
- P8 granularity: one entry per decision a later session could re-argue. Test: if a fresh agent might propose the rejected option again, log it.
- P5 and P6 are queried for meaning only ("does ending B contradict the stat it gates on?", "is this line a candidate subtext violation?"). Thresholds, trigger keywords and stat values are read from the files in Where values live; mechanical style checks run as `prose` lints. A notebook paraphrase of a number is never evidence.

## Sync integrity (nlm backend)

After each upload sync reads the source back and compares render fingerprints (or `char_count` when the client returns only a count).
Match: the new revision becomes active and the superseded source is renamed `[RETIRED rXXXX] <title>`.
Mismatch: the source is recorded `rejected`, the active revision stays, exit 1. The two reasons are in Failures.

## Queries

- `--packs` is required. One question per call, at most 3,000 characters. Each call starts a new conversation.
- nlm backend: cited text is stripped by default; each citation returns `{source_id, pack_id, rev}`. A citation of a retired revision sets `stale_citations` and `ok: false`.
- local backend: `answer` is null; `matches` are pack lines ranked by how many question words they share, each with `pack_id`, `rev`, `file`, `line`. Rephrase with the words the pack would use before concluding anything from few matches. Every word of `--question` is tokenized as a search term: send bare keywords the pack would contain, never the nlm template. `answer` is null by design; open the matched `file` at `line` and read it.

## Exact quotes

`verify-span` compares the exact NFC text (up to 1,800 characters) against the files that make up the named packs (all eight when `--packs` is omitted), and returns `exact_match` with file and offset, or `not_found`. It does not read arbitrary paths outside `--work-dir`.
A quote from a closed volume kept outside the packs is checked by exact text search in that file (for example `grep -F`).
`--remote` (nlm only) also requires the quote's render fingerprint in the active notebook source.

## Egress

`--backend nlm` stores pack text in a third-party service under the owner's account. Upload creative, non-identifying text only.
Public sharing is refused in code, and a manifest that allows it fails the release check; the owner shares manually if ever.

## Failures

| Output | Cause | Action |
|---|---|---|
| `vault manifest missing` (exit 2) | no `provision` in this `--work-dir` | provision, or fix `--work-dir` |
| `nlm not found` (exit 2) | no `NLM_EXE`, no rig `nlm.exe`, no `nlm` on PATH | install `nlm`, or stay on `local-markdown` |
| `nlm >= 0.19.3 required` (exit 1) | client is below 0.19.3 | upgrade, then sync one small pack first |
| `nlm ... failed` (exit 1) | login expired or network down | `nlm login`, rerun once |
| `content_fingerprint_mismatch` (exit 1) | upload truncated or converted badly | sync again; if it repeats, shrink the pack |
| `char_count_mismatch` (exit 1) | the client returned only a count, which Markdown rendering can change | check that `nlm` returns content, then sync again |
| `stale_citations` | answer cites a retired revision | discard the answer, sync, ask again |
| `no active source_id` (exit 2) | pack never synced to the notebook | sync, then query |
| `no local files for packs` (exit 2) | pack file deleted, renamed, or a `pack_sources` glob matches nothing | restore the file or fix the glob |
| `missing_source` in sync output | same, for one pack | same |
| question over 3,000 chars (exit 2) | criteria pasted into the question | move criteria into a pack |
| `approval_required` / `would_delete` (exit 2) | cleanup without `--confirm` | show the list to the owner |
| `needs the --confirm approval gate` (exit 2) | studio export without approval | ask the owner, then add `--confirm` |
| `invalid choice` (exit 2) on a canon command | partial or older plugin copy | reinstall the whole plugin: `python -m misen install --agents claude` |
