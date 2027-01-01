# ADR-0002: Three-skill studio and target adapters

Status: Accepted

## Context

A full production touches three kinds of work: keeping facts and space consistent, writing and revising text, and making and checking pictures. One large skill loads far more instructions than any single task needs. Many small unrelated skills have no front door, so a request such as "make me a story chat" has no obvious owner. Skill folders may also be installed without a namespace, so generic names collide.

Platform-specific rules (limits, invariants, exposure rules) change often and must not leak into the generic writing and image logic.

## Decision

1. **Three skills with namespaced names:** `misen-canon` (canon vault and optional 3D spatial stage), `misen-prose` (scene cards, prose, revision, compile, project state, release) and `misen-scene` (prompts, graph guards, optional signed plates, image QA, typesetting, delivery, optional Colab).
2. **`misen-prose` is the front door.** Full-work requests start there. Its instructions route canon work to `misen-canon` and picture work to `misen-scene`, and tell the agent to read the Showrunner protocol from the package (`misen protocol show showrunner`).
3. **One engine, one launcher.** All logic lives in the single Python package `misen`. Each skill carries the same small portable launcher (`skills/*/scripts/misen.py`), so every command works from any working directory in any harness without installing globally first.
4. **Progressive disclosure.** Each skill file holds routing, decision rules and prohibitions only. Detailed knowledge lives in reference files with explicit load triggers. Numbers that change are never copied into text; commands print current values.
5. **Roles have one source.** Role texts (`showrunner`, `canon-architect`, `prose-author`, `visual-artisan`, `prose-critic`, `visual-judge`) are package data under `misen/roles/*.md`. `misen protocol show <role>` prints a role for any harness, and `misen protocol agents --write` syncs `agents/*.md` for Claude Code (read-only tools for reviewers).
6. **Targets are adapters.** The linear novel (`misen/targets/novel.py`) and the story-chat platform (`misen/targets/crack.py`, `crack_direct.py`) are separate adapters that read approved beats through `misen/project_state.py` (`state.json`). Each target owns its own invariants and simulation (`misen crack simulate`).

## Consequences

- A new platform is a new adapter plus a platform profile; prose and image core modules do not change.
- Skills stay small enough to be read in full; a task loads at most one or two references.
- The package is importable without side effects and without third-party libraries on the project, canon, prose and crack paths. Pixel commands import Pillow and numpy lazily and re-run once under a configured interpreter if they are missing.
- Distribution is by plugin or wheel package, keeping all logic and role definitions in one place.
