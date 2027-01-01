# Dual compile & Crack simulation (`dual` / `crack_compile`)

```text
python "<skill_dir>/scripts/misen.py" crack compile-check --cards scene_cards.json --crack crack_package.json --novel manuscript.md
python "<skill_dir>/scripts/misen.py" crack export-work-spec --cards scene_cards.json --crack crack_package.json --novel manuscript.md --layout-dir stage --out work_spec.json
python "<skill_dir>/scripts/misen.py" crack preflight --spec work_spec.json --strict-prose
python "<skill_dir>/scripts/misen.py" crack simulate --spec work_spec.json --turns 8 [--mode standard|spec_house]
python "<skill_dir>/scripts/misen.py" novel compile --cards scene_cards.json --project . --out book.md
```

## Single `scene_cards.json` -> Two Projections

| Card element | Novel manuscript | Story-chat (`crack_package.json` -> `work_spec.json`) |
|---|---|---|
| Protagonist flaw & `sequel` | Full reaction, dilemma, decision prose | External levers only (debt, rank, contract); `0` user lines/thoughts |
| `disaster` | Fixed narrative outcome | `pressure_packet` (`if_engage`, `if_stall`, `if_leave`) + clock |
| `sequel.dilemma` & `decision_fork` | Protagonist chooses in prose | `starting_sets[].hooks`; stops open at fork (`>= 3` options) |
| `scope: novel_only` / `<!-- sequel -->` | Included in `book.md` | Forbidden (`I5` 12-char shingle leak check) |

## Invariants `I1..I8` & Keywordbook Modes (`standard` vs `spec_house`)

| Gate / Mode | Contract | Failure / Fix |
|---|---|---|
| `I1` UTF-16 caps | `prompt_max_utf16 <= 5000`; `spec_house` template `<= 4250` (15% headroom) | Move lore to `keywordbook`; quotes to `example_dialogs` |
| `I2` Keyword modes | `standard`: `100` notes / `4` active (`600` u16); `spec_house`: `20` notes / `3+1` active (`400` u16) | Inspect `simulate` `match_log` (`slot_cap_evictions`, `utf16_budget`) |
| Korean collisions | `crack simulate` flags compound false triggers (`'계약'` firing on `'계약금'`) vs valid particles (`'계약을'`) | Lengthen or disambiguate colliding 2-char stems in `keywordbook` |
| `I3` Visual matrix | 1:1 trigger bijection (`분류_상황`, `>= 2` NFC chars, no `_`/space), `0` expression clones, 3-block A/B/C state change | Vary action/prop/camera instead of facial-expression clones |
| `I4`, `I5`, `I8` | `0` user ghostwriting (`당신`, `{{user}}`, PC name), `0` sequel shingles, `0` `protagonist_choice_text` in openings | Delete user acts/thoughts and numbered menus; end on NPC act |
| `I6`, `I7` | 100% of window `S##.disaster`/`dilemma` in `npc_levers`/`hooks`; 100% non-novel `ledger_tokens` present | Add missing `source` refs and `ledger_tokens` |
