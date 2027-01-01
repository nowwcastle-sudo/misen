# Direct-to-Crack workflow (`crack_direct`)

```text
python "<skill_dir>/scripts/misen.py" crack compile-direct --work-dir . [--crack crack_package.json] --out work_spec.json [--strict]
python "<skill_dir>/scripts/misen.py" crack hook-audit --titles-file titles.txt --target 남성향 [--ban-list extra.txt]
python "<skill_dir>/scripts/misen.py" crack simulate --spec work_spec.json --turns 8 [--mode standard|spec_house] [--strict]
```

## 3-File Source Lock (UTF-8 Markdown)

| File | Required sections / keys | Gate enforced |
|---|---|---|
| `RULES.md` | World rules, tone, safety, taboos, `ledger_tokens`, optional `narrative_structure` (`story_circle_8`, `save_the_cat_15`, `pixar_22`, `heros_journey_12`, `three_act`, `freytag`) | `I1`, `I4`, `I7` |
| `CHARACTERS.md` | Cast speech levels, flaws, masks/leaks, external levers, aliases (`id: P` or `role: user` marks player slot) | `I4` user ghostwriting |
| `SETTING_DICT.md` | `address_rules` (`호칭`), `relationship_milestones` (`관계단계`), `modern_landmarks` (`현대공간`), `asymmetric_secrets` (`비대칭비밀`), `present_cast` (`현장인물`) | `M4.present_cast_types`, `present_cast_dialogue_leak` |

## Interlocking Beats, Caps & Mode Invariants

| Check | `crack_direct` behavior | Fix when failing |
|---|---|---|
| `M2.interlocking_order` | `scene[i].resolution_trigger` must chain into `scene[i+1].inciting_event` / `interlocking_trigger` | Remove episodic resets; hand prior consequence forward |
| `I1..I4`, `I7` (`HARD`) | UTF-16 caps (`prompt_max_utf16: 5000`, `spec_house` headroom `<= 4250`), active keyword cap, trigger bijection, 0 user lines, 100% ledger tokens | Move lore to `keywordbook`; strip user actions/thoughts |
| `I5`, `I6`, `I8` | Recorded as `SKIP_BY_MODE` (`ok: true`, no novel manuscript) | Use `dual-compile-and-crack.md` if backed by a novel |
| `hook-audit` | Pool size (`>= 30` default), target UTF-16 length (`남성향 <= 15`, `여성향 6..20`), bans abstract stems (`야간`, `심야`, `여명`, `잔향`, `기억의`, `비밀의`, `운명의`, `영원의`, `심연의`) | Replace abstract stems with role + concrete reversal/digit/?! |
