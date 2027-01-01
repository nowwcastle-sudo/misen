# Revision: 4 passes, Plane 2 veto & diff learning (M5-M6)

```text
python "<skill_dir>/scripts/misen.py" prose prose drafts/S03.md --cards scene_cards.json
python "<skill_dir>/scripts/misen.py" prose revise-gate --before drafts/S03.v1.md --after drafts/S03.v2.md --pass 1 --cards scene_cards.json [--min-cut-ratio 0.06]
python "<skill_dir>/scripts/misen.py" prose prose --diff-edits .misen/snapshots drafts [--cards scene_cards.json] [--golden-dir golden]
```

## M6 Four-Pass Ownership (`ledger_tokens` survival = 100% every pass)

| Pass | Owns (never cross-edit) | Deterministic Gates |
|---|---|---|
| 1 Cut & causality | Beat order, `therefore\|but`, `전` turn, promises | `pass1_cut_ratio >= 0.10` (`HARD`) + `cards` `HARD 0` |
| 2 Voice & subtext | Tactics, hidden facts, taboos, prop beats | `submerged_fact_leaks=0`, `taboo_term_hits=0` (`HARD`); blind voice (`ADVISOR`, `dialogue.md`) |
| 3 Anchors & slop | Emotion anchors, filter verbs, translationese, contrasts | `humanize_nonexempt_markers=0`, `translationese_per_2k` (`HARD`); `structural_contrast_slop` (`STYLE` `WARN`); CV drop `<= 0.05` (`HARD`) |
| 4 Read-aloud breath | Sentence boundaries, lexical echo, canon fact check | `pass4_cv_collapse <= 0.08` (`HARD`), `pass4_cv_floor >= 0.35` (`STYLE`); `E-1` 100+ char sentences exempt |

## Plane 2 -> Plane 1 Veto & Closed-Loop Diff Mining

- **Strict order**: (1) Local Plane 2 advisory diagnosis -> (2) Rewrite `non_exempt` narration spans only (never touch dialogue or split `E-1` long sentences) -> (3) Plane 1 `prose` + `revise-gate` veto + `canon query` fact check. Track B stays 100% local.
- **Snapshots & `--diff-edits`**: Passing `prose`/`revise-gate` inside a `.misen.json` project saves `.misen/snapshots/<beat>.checked.md` and non-PII telemetry. `--diff-edits <checked> <final>` mines human-deleted phrases (`>= 3` beats across `>= 2` chapters, stripping `<!-- craft-allow -->`) into `custom_slop_patterns` only when `0` FP on golden $\mathcal{G}^+$ and `100%` catch on slop witnesses $\mathcal{W}^-$.
- **Grief/shock climaxes**: `<!-- craft-mode: subtractive -->` (`--mode subtractive`) flags similes, decorative adjectives, emotion labels, and `false_parataxis`.

## NEVER

- Reorder structure in Pass 3/4 (reopens Pass 1), split exempt `E-1` long sentences (collapses CV into `-했다` streaks), or bulk-replace `STYLE`/`ADVISOR` warnings.
