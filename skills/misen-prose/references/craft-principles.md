# Craft principles (3-Primitive Contrastive Craft)

## 1. Sentence Economy & Anti-Slop Micro-Transforms

| Slop / Filler Pattern | ❌ AI Default | ✅ Counter-Structure |
|---|---|---|
| Empty intensifiers + emotion label | `그는 정말 깊은 불안감을 느꼈다.` | `무진은 젖은 일지 모서리를 엄지로 두 번 접었다.` |
| Structural contrast (`STYLE` `WARN`) | `단순한 실수가 아니라 계획이었다.` | Cut the negated half; state the concrete act or prop evidence |
| Mechanical 3-part parallelism | `바람은 차가웠고, 불은 어두웠고, 침묵은 길었다.` | Keep one sensory anchor tied to action; vary clause breath |
| Trailing climax moral / gloss | `그것은 돌이킬 수 없다는 뜻이었다.` | Stop on the physical exit, dropped prop, or unanswered line |
| Portable filler paragraph | Generic weather/mood transferable to any book | Anchor to this room's `props_in_reach` and character mistake |
| Causal over-signposting (`그래서`) | Dropping `그래서` between unrelated short clauses | Join with connective ending only when physical cause is unmistakable |

## 2. Character, Staging & Knowledge Isolation

- **Conditional behavior > trait adjectives**: Replace `"냉정하다"` with `"위기 시 질문에 답하기 전 물건부터 내민다"`.
- **Dirty-frame entry**: Introduce a new room via a partial barrier (`문틈`, `기둥 너머`, `어깨 너머`) + 1 exit + 1 landmark on action.
- **Strict knowledge isolation**: Track `present_cast` per beat; absent characters never reference facts learned off-screen.
- **Interactive boundary**: Never write, assume, or confirm user speech, thought, or choice; end turns on NPC act or world fact.
- **Positive rules + small windows**: Pair prohibitions with concrete prop/body exits, isolate book-specific `custom_slop_patterns` in project `craft_thresholds.json`, and revise 1-3 scenes per pass.
