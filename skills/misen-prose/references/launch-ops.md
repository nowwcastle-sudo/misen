# Launch operations: register and publish a story-chat

```text
python "<skill_dir>/scripts/misen.py" crack release-audit project_manifest.json
python "<skill_dir>/scripts/misen.py" crack visual-matrix matrix_plan.json --manifest project_manifest.json
python "<skill_dir>/scripts/misen.py" crack trigger-probes crack_package.json
python "<skill_dir>/scripts/misen.py" crack preflight --spec work_spec.json --strict-prose --assets-dir images
python "<skill_dir>/scripts/misen.py" crack simulate --spec work_spec.json --turns 8 --strict
python "<skill_dir>/scripts/misen.py" crack showcase --spec work_spec.json --asset-base-url https://host/dir/ --out showcase_dir
python "<skill_dir>/scripts/misen.py" crack notion-archive-plan --pages pages.json --manifest project_manifest.json
```

## Mandatory Gate Sequence

1. Pass `compile-check`, `export-work-spec` (or `compile-direct`), `preflight --strict-prose`, and `simulate --strict`.
2. Pass `release-audit`: `track_b_original_unreleased` blocks public visibility, `external_cdn`, `showcase`, external web/cloud MCP tools, and Ring 1 promotion (loopback ComfyUI `:8188` stays allowed).
3. Render canary `gate_a` batch first to measure yield and GPU seconds/cut before requesting batch expansion.
4. Print owner-only `crack approve-gate-a --receipt reroll_queue.json --age-review ok --asset-id <id>` (binds to `image_sha256`; agent never runs it).
5. Private-room live verification (fresh room per prompt edit): run `trigger-probes` (`2x2` category x situation grid) and check zero ghostwriting, mind-reading, main-story leaks, or forced A/B menus at 360 px mobile width.
6. Archive superseded review boards via `notion-archive-plan` (refuses without `protected_lorebook_page_ids` / `protected_titles`).
7. Publication is strictly owner-only: confirm locked safety rating and target gender, then print steps without executing.

## Release Tracks

| `release_track` | Policy |
|---|---|
| `track_a_public_growth` | Public release + local `showcase` HTML/banner after measured signal |
| `track_b_original_unreleased` | Strictly private/local; one public release permanently forfeits eligibility |
| `external_novel_webtoon` | External serial distribution; strict commercial output & non-weight asset license gate (`rights-and-licensing.md`) |
