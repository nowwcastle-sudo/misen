# Launch operations: register and publish a story-chat

Prefix: `python "<skill_dir>/scripts/misen.py"`. Steps run in order; stop at the first failure. Lines marked owner-only are printed for the owner with exact values, never run by the agent.

## Commands

Flags: `crack <command> --help`.

```
crack release-audit project_manifest.json
crack visual-matrix matrix_plan.json --manifest project_manifest.json
crack trigger-probes crack_package.json
crack preflight --spec work_spec.json --strict-prose --assets-dir images
crack approve-gate-a --receipt reroll_queue.json --age-review ok --asset-id <id>   (owner-only: print, do not run)
crack showcase --spec work_spec.json --asset-base-url https://host/dir/ --out showcase_dir
crack notion-archive-plan --pages pages.json --manifest project_manifest.json
```

- `approve-gate-a` is owner-only: it records `age_review: ok`, which only a person who looked at every cut may claim. The agent never runs it; it prints the command with the reviewed `--asset-id` values (without ids it approves every pending cut). The approval binds to `image_sha256`, so a re-render needs a new review.
- `showcase` writes local files only; it publishes nothing. Track A only.
- `notion-archive-plan` refuses to run without a protection list.

## Order

1. Contract and invariants clean (`compile-check`, `export-work-spec`) before registering anything.
2. `release-audit`: the track decides everything after this. Track B never gets a showcase, external CDN or public flag.
3. First batch is small (a canary cap) to measure yield and GPU seconds per passing cut; expansion needs owner approval and the total volume is decided after yield is known.
4. Register privately. Check the cut on a phone-width view, with the platform's side UI overlap clear, one-tap recommended replies and a first event understood within seconds.
5. Prove triggers in a private room with `trigger-probes` before scaling: two categories by two situations, expect only the matching asset. I3 proves document consistency, not server behavior.
6. Canary the stock model and one other family for: user ghost-writing, retroactive changes, unannounced intrusions, meta questions, mind-reading, main-story leaks, and forced A/B ultimatums (compare their share against a same-day control).
7. Review board: only fully passed, eye-checked cuts go on the single current board; a new board archives older boards of that work. Reader-facing lorebook pages are protected by `protected_lorebook_page_ids` and `protected_titles` in the project manifest and are never touched.
8. Publish: owner-only, print the steps, do not run them. Rating and target gender cannot change after publication; confirm both first.
9. After publishing (track A): save a baseline immediately, then judge net new users and estimated turns per new user excluding self-testing; thresholds and day offsets are in `ops_gates` (illustrative, not fixed).

A fix to a registered bot reaches new rooms only; existing rooms keep the prompt they started with, so re-test in a fresh room.

## Release track

| `release_track` | Scope |
|---|---|
| `track_a_public_growth` | public and growth loop; expansion only after a measured signal |
| `track_b_original_unreleased` | private or link-only; no public showcase, no external CDN, no public flag, no public history (one public release ends eligibility) |
| `external_novel_webtoon` | serial publishing elsewhere; stricter weight-licence rules |

Hunyuan3D is blocked on every track by code. Unrecorded and explicitly non-commercial assets follow the merged rights policy per track (default: block; a private rig may relax it). Track B guards leakage, not rights.
Open misen-scene `references/rights-and-licensing.md` only when `release-audit` reports a rights block or an asset has no licence record; otherwise do not load it.
