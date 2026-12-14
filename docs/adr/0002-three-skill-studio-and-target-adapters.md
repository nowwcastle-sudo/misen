# ADR-0002: Three-skill studio and target adapters

Status: Accepted

## Context

A full production touches three kinds of work: keeping facts and space consistent, writing and revising text, and making and checking pictures. One large skill loads far more instructions than any single task needs. Many small unrelated skills have no front door, so a request such as "make me a story chat" has no obvious owner. Skill folders may also be installed without a namespace, so generic names collide.

Platform-specific rules (limits, invariants, exposure rules) change often and must not leak into the generic writing and image logic.

## Decision

1. **Three skills with namespaced names:** `misen-canon` (canon vault and spatial stage), `misen-prose` (scene cards, prose, revision, compile, release) and `misen-scene` (prompts, plates, image QA, typesetting, delivery).
2. **`misen-prose` is the front door.** Full-work requests start there. Its instructions route canon work to `misen-canon` and picture work to `misen-scene`, and tell the agent to read the Showrunner protocol from the package instead of copying it.
3. **One engine, one launcher.** All logic is in a single Python package. Each skill carries the same small launcher, so every command in every document has one form that works from any working folder in any harness.
4. **Progressive disclosure.** Each skill file holds routing, decision rules and prohibitions only. Detailed knowledge lives in reference files with explicit load triggers. Numbers that change are never copied into text; commands print current values.
5. **Roles have one source.** Role texts (showrunner, canon architect, prose author, visual artisan, prose critic, visual judge) are package data. A command prints a role for any harness. Harness-specific agent files are generated from the same text and checked for parity. Reviewers are given read-only tools where the harness supports it.
6. **Targets are adapters.** The linear novel and the story-chat platform are separate adapters that read approved content only through the ledger. A target owns its invariants: the story-chat adapter owns the compile invariants, platform limits and release tracks. The generic prose checks do not know any platform.

## Consequences

- A new platform is a new adapter plus a platform profile; prose, image and gate code do not change.
- Skills stay small enough to be read in full; a task loads at most one or two references.
- The package must be importable without side effects and without third-party libraries on the gate and prose paths. Pixel commands import Pillow and numpy lazily and re-run once under a configured interpreter if they are missing.
- Distribution is by plugin or folder, not by a single skill archive, because a skill without the package cannot run.
