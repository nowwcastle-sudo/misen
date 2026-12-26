# Dialogue and subtext (M4)

Command: `python "<skill_dir>/scripts/misen.py" prose dialogue <file> --speakers A,B`; flags in `--help`. Card fields come from `dialogue{surface_topic, under_topic, register, taboo_terms, release_line, tactics}` and `submerged_facts[]`.

## Gates

| Card field | Gate | Tier |
|---|---|---|
| `submerged_facts[].forbidden_surface_phrases` | a hit inside double-quoted dialogue is a leak (narration goes to the reviewer, not the counter) | HARD |
| `taboo_terms` | zero hits except in `release_line` | HARD |
| `surface_topic`, `under_topic` | different nouns | card gate |
| `register` | one per work: realistic, stylized, heightened or snap; adverbial speech tags ("said coldly") are counted | STYLE |
| `tactics` | two or more kinds per speaker per scene: deflect, probe, silence, change terms, interrupt, bait, concede-then-claim, shift topic, blame | card gate |
| voice print | names removed, each line attributed to the nearest speaker centroid; must meet the floor when two speakers have enough lines | HARD |

Voice print axes: speech level and ending distribution, phrase length and breath, evasion pattern, lexical class and metaphor source, silence substitutes (action, ellipsis, dash). Ending particles weigh most.

## Fixes that worked

- Attribution at 0.45 was fixed by placing two action beats of the speaker before the line and changing one speaker's speech level (반말 vs 존댓말 vs 하오체).
- Repeated vocative openings make attribution lean on names; vary them before touching wording.
- Replace trait adjectives ("cold", "kind") with conditional action rules when shaping voice and tactic choices (`craft-principles.md`).

| Failure | Action |
|---|---|
| hidden-fact leak, taboo hit | move the fact into a prop act or an evasion tactic; taboo only in the release line |
| voice attribution | action beat before the line; change one speech level |

## NEVER

- Explain subtext in narration ("it was in fact..."): the reviewer flags it as the same leak.
- Humanize or rewrite quoted dialogue during a narration polish: attribution and leak counts change under you.
