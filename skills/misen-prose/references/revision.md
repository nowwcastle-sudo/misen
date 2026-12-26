# Revision: sentence surgery and four passes (M5-M6)

Commands: `python "<skill_dir>/scripts/misen.py" prose <command>`; flags in `--help`. Numbers are illustrative; `prose explain-thresholds` prints the live values.

## M5: Korean sentence surgery

1. Emotion nouns in narration: decide what the viewpoint character wants to see now, choose one reachable prop from `props_in_reach`, delete if nothing is lost.
2. Filter verbs (느꼈다, 것 같았다, 생각했다, 깨달았다) are counted in narration only. Unanchored abstract emotion warns with the sentence span when no body, action or prop sits within the window; a deliberately named emotion may stay.
3. Translationese warns with spans and may not grow across passes. Return to a human or action subject; a symmetric paraphrase keeps the same structure.
4. Rhythm: CV is measured on narration plus dialogue for dialogue-led scenes (narration alone misfired). Three consecutive -했다/-였다/-있었다 endings warn with line numbers; a deliberate list stays.
5. `--mode subtractive` for grief or shock climaxes: keep dry events and physical action; flags simile density, decorative adjectives and emotion labels.
6. False parataxis: two short plain sentences sharing no character, prop or space token: insert "because" or "even so". If neither fits, it is a rhythm trick; rewrite. Watch fake-reasoning shapes (empty contrasts, mechanical triples) too.
7. Economy & portability (`craft-principles.md`): strip empty intensifiers, overlapping modifiers, duplicated micro-actions, and any paragraph portable verbatim into another work; drop causal connectors only when physical order stays unmistakable and CV does not collapse. After cutting, restore one concrete human or sensory detail so prose stays alive.

## M6: four passes

Draft with linting off. In revision each pass edits only what it owns; a structural change returns to pass 1 (escalation after two restarts: `gate-loop.md`, Structural restarts). `ledger_tokens` survive 100% in every pass.

| Pass | Owns | Gate |
|---|---|---|
| 1 cut and causality | order, causality, turn, promises | `pass1_cut_ratio` (default 0.10) and cards HARD 0 |
| 2 voice and subtext | tactics, hidden facts, taboo, prop beats | leaks and taboo 0, attribution floor (M4 in `dialogue.md`) |
| 3 anchors, filters, rhythm | emotion anchors, filter verbs, adverbs, translationese | CV drop within a cap (HARD); filter verbs not rising |
| 4 read-aloud breath | sentence boundaries, word repetition | CV collapse HARD, CV floor STYLE |

```
prose revise-gate --before drafts/S03.v1.md --after drafts/S03.v2.md --pass 1 --cards scene_cards.json --min-cut-ratio 0.06
```

`--min-cut-ratio` lowers the pass 1 floor only when every remaining sentence holds a ledger token or the turn.
After pass 4, check the changed scene's fact claims (who knows what, where props are, and which supporting character was present to learn each fact) against the canon vault; if unavailable, record `vault: unavailable, local-only`.
Humanizing applies to narration only, after a scan, to flagged spans only.

### Plane 2 -> Plane 1 revision veto order

Run advisory and deterministic checks in strict order so style smoothing never overrides structural or canon gates:
1. **Plane 2 advisory `sepia` review**: diagnose narrative texture, cliché phrasing, and AI-tone tells without modifying frozen bytes.
2. **Scoped humanize-korean rewrite**: touch only `non_exempt` flagged narration spans; keep exempt long sentences, dialogue voices, and `ledger_tokens` intact.
3. **Plane 1 deterministic veto**: run `misen prose prose <file> --cards scene_cards.json` and `misen prose revise-gate --before <prev> --after <next> --pass 4`. Plane 1 always vetoes Plane 2 suggestions (including `present_cast_dialogue_leak`, `focal_subject_dispersion`, `paragraph_cadence_uniformity`, CV collapse, and token survival).

Track B non-egress rule: for `track_b_original_unreleased` (or any unreleased work), Plane 2 review and humanizing must stay 100% local; never send unreleased prose to an external API or third-party cloud tool.

Long sentences are exempt: Korean literary prose builds tension with short action sentences and then one connective-ending long sentence. Splitting it collapses CV and adds -했다 endings that trigger the streak warning.
Exemption treatments: `exempt` (long sentences, speculation, hedging), `exempt_sensory_only` (keep sensory writing, catch the judgment formula on top), `density_warn` (once is style, clusters are AI), `non_exempt` (translationese and slop stay flagged and may not grow). `--strict-style` makes non-exempt markers fail.

Calibration: `prose calibrate <golden_dir>` measures HARD false positives on author-approved manuscripts; only Tier 1 is HARD there. `craft_thresholds_suggested` only loosens; tighten by human decision. Store statistics, never quotations of third-party works.
Per-file mode: `<!-- craft-mode: subtractive -->`. A justified exception: `<!-- craft-allow: <gate> reason="..." -->`, registered in the sealed contract (`gate-loop.md`).
Short prose (prologue, example dialogue) is counted in absolute numbers; long manuscripts per 1,000 narration characters.

When rules collide:

| Collision | Ruling |
|---|---|
| humanizer long-sentence splitting vs short-short-long breath | long sentences are exempt; pass 4 CV-collapse HARD guards rhythm |
| subtractive editing vs concrete detail | prop names, hidden-fact keywords, proper nouns, numbers are `ledger_tokens` and survive |
| no user lines in story chat vs protagonist interiority | two compilers; only the novel writes the protagonist's reaction, dilemma and decision |
| relationship scenes vs "something must be at stake" | everyday goals licensed in `romance` and `literary` with enough submerged facts; in `thriller` only via the quiet-transition valve |
| intended repetition vs style signal | stays WARN; keep it if intended |

Prose failures:

| Gate | Usual cause | Action |
|---|---|---|
| ending streak, rhythm CV | three same endings, short-only lists | read the spans; join one place with a connective-ending long sentence |
| `pass1_cut_ratio` | too little cut | cut more; lower `--min-cut-ratio` only under the rule above |
| ledger token survival | polish changed a proper noun or number | restore the original form |
| pass 4 CV collapse | long sentences were split | restore the long sentence |
| `craft_allow_registered` | inline tag not in the sealed contract | remove the tag, or re-seal with the rule before submitting |
| hidden-fact leak, voices | dialogue problem | `dialogue.md` |

## NEVER

- Edit outside the current pass's column: a pass 3 reorder silently reopens pass 1 and the cut ratio is measured on the wrong pair.
- Split exempt long sentences to satisfy a humanizer: CV collapses (HARD in pass 4).
- Bulk-replace STYLE warnings: intended repetition dies and CV collapses.
