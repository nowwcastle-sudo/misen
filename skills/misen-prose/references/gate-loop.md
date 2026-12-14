# Gate loop: contract, attempts, exit codes

Prefix every command with `python "<skill_dir>/scripts/misen.py"`. Gate commands print one JSON object.

Whole work or sub-agent dispatch: run `protocol show showrunner` first and follow it; it calls `misen-canon` and `misen-scene` when a beat needs them.

## Minimal beat contract (`contracts/S03.json`)

```json
{
  "schema": "misen_beat_contract/1",
  "beat_id": "S03",
  "kind": "prose",
  "title": "Lamp room, the empty log line",
  "brief": "Harram decides whose mistake goes into the log first.",
  "acceptance": [
    "The decision is an irreversible act on loc01_logbook, not an inner explanation.",
    "Mujin never says the hidden fact aloud."
  ],
  "genre_profile": "thriller",
  "craft_allow_rules": [{"gate": "ending_3streak", "reason": "list of the night's three bells, intended"}],
  "max_rerolls": 3,
  "max_judge_calls": 6
}
```

| Field | Rule |
|---|---|
| `kind` | required; `prose` or `visual` |
| `beat_id` | must match `--beat`; letters, digits, `._-` |
| `acceptance` | what judges check; one observable claim per item. Thresholds stay in the gates, not here |
| `genre_profile` | `thriller`, `romance`, `literary`; unknown names are input errors |
| `craft_allow_rules` | gate ids (as in `prose prose` output `gates[].id`) that an inline `<!-- craft-allow: <gate> reason="..." -->` may demote from FAIL to WARN. An inline tag without a registered rule fails Plane 1 (`craft_allow_registered`) |
| `max_rerolls`, `max_judge_calls` | optional; may only tighten the rig values (default 5 and 6) and earlier seals |
| `strict_style`, `required` | optional booleans; `required: false` lets release skip the beat |

Craft-allow budget: at most 3 inline tags per 10,000 characters (`craft_allow_budget`, HARD); each tag needs a non-empty reason.

## Attempt arithmetic

- Every `submit` freezes the bytes and spends one attempt, even when Plane 1 fails. Run `prose prose --cards` and `prose revise-gate` locally first; they are free and run the same checks.
- When attempts reach `max_rerolls` the beat is quarantined (exit 3). Re-sealing cannot lift it, because limits only tighten. Hand the beat id to the owner.
- `judge run` spends judge calls, not attempts: 1 per angle (`--angles 3` spends 3). Reaching `max_judge_calls` is also exit 3.
- `submit` prints `submission_sha256`; pass its first characters to `judge run --submission`.

## Exit codes

| Exit | Meaning | Do |
|---|---|---|
| 0 | pass | continue |
| 1 | HARD gate failed or judge REJECT | read `gates[]` or `blockers[]`; route by the REJECT table below |
| 2 | input refused; nothing was recorded | read the field in the next table |
| 3 | quarantined or judge-call cap reached (`attempts` or `judge_calls` in the JSON) | stop; never resubmit; report to the owner |

Exit 2 causes. Gate commands print `{"ok": false, "error": ..., <field>}`; `prose` commands print `{"ok": false, "errors": ["입력 처리 실패: ..."]}`.

| Field present | Cause | Response |
|---|---|---|
| `changed` | effective config (genre profile, rights policy, templates, operator key) drifted since sealing | re-seal with `contract seal`, then submit |
| `rejected` | contract tried to loosen `max_rerolls` or `max_judge_calls` | remove the loosened keys; loosening is an owner decision |
| `errors`, and `error` begins "contract does not match" | contract JSON invalid | fix the listed paths |
| `errors`, and `error` begins "ledger verification failed" | ledger edited, deleted or reordered | stop all gate work; report to the owner; never repair the ledger by hand |
| `pinned`, `current` | different `MISEN_HOME` or signer than the project was created with | stop; ask which rig the project belongs to |
| `beats` | release refused: listed beats lack a judge PASS | finish those beats; a host-reported PASS needs the owner's signature |
| `errors` (prose commands) | unreadable file or unknown enum value in cards | fix the input; nothing to report |
| only `error` | missing project, no sealed contract, unknown or ambiguous submission, no fresh canary | follow the message |

## REJECT routing

A judge REJECT lists `blockers[]`, each with an upper-case `category`, a `location` and a `detail`. Reopen the earliest pass that owns any blocker, fix only blockers, then submit (one attempt):

| Blocker category | Pass |
|---|---|
| order, causality, turn, stage | 1 |
| hidden-fact leak, taboo, voices | 2 |
| emotion labels, filter verbs, translationese | 3 |
| rhythm, repetition | 4 |

Judge failed (exit 1, `verdict: null`, `errors[]` per angle: timeout, unparseable output, missing nonce): rerun `judge run`; no attempt is spent, judge calls are. Runner CLI not found (exit 2, only `error`): pass `--runner claude|codex|cmd`. No CLI runner on this machine: review in the host session and record with `judge import-host --project . --submission <sha> --verdict verdict.json`; it is marked host-reported, materializes only under `materialize --dev`, and release requires the owner's Ed25519 signature.
`materialize` fails: fix the reported object, rerun; it rebuilds `approved/` from frozen objects and deletes manual copies.

## Structural restarts

A structural fix sends revision back to pass 1. After the second structural restart of one beat, the cards are wrong, not the prose: return to step 1, fix the card (`prose cards --stage locked` to HARD 0), re-seal, then draft again. If a third judge REJECT still names a structural category, stop and ask the owner before spending another attempt.
