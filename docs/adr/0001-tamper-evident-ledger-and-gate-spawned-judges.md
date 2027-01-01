# ADR-0001: Lightweight local project state (`.misen.json` and `state.json`)

Status: Accepted (1.1.0 clean-core architecture)

## Context

misen coordinates producer agents that write chapters and images, read-only reviewers, deterministic craft/graph/compile checks, and an owner who approves what ships. Running heavy cryptographic ledgers, multi-process judge spawning, and SSH signature ceremonies in the same local user shell adds high operational friction without preventing a same-user process from modifying local files.

## Decision

Keep local production tracking simple, fast, atomic, and deterministic, while keeping optional power workflows (`scene stage`, `scene colab`, `--backend nlm`, `scene guard`) available on demand:

1. **Lightweight project manifest and beat state (`misen/project_state.py`).**
   - `<project>/.misen.json` (`schema: misen_project/1`) holds work metadata (`work_slug`, `mode`, `release_track`, `genre_profile`, `template_id`, `created_utc`).
   - `<project>/state.json` (`schema: misen_state/1`) records beat status (`kind`, `status`, `path`, `sha256`, `updated_utc`).
2. **Atomic I/O and junction-safe path confinement (`misen/core_io.py`).** Every state update writes atomically via temp-file + `os.replace`, validates identifiers against `[A-Za-z0-9_-]+`, and confines beat paths inside `<project>` via `safe_resolve_under`.
3. **Deterministic verification before promotion and release.**
   - Producers draft into `drafts/` and run `misen prose`, `misen crack` (including `crack simulate`), `misen scene guard`, and `misen scene qa` checks.
   - `misen project approve --project <dir> --beat <id> --kind prose|visual --file <path>` records the beat's relative path and 1 MiB chunk-streamed SHA-256 digest in `state.json`.
   - `misen release --project <dir> --target novel|crack` reads approved beats from `state.json`, re-verifies every file's path confinement and SHA-256 digest, and compiles the target locally without publishing.
4. **Read-only host review.** `agents/prose-critic.md` and `agents/visual-judge.md` (synced from `misen/roles/*.md`) stay read-only advisory reviewers; owner checkpoints remain explicit before costly stages.

## Consequences

- Zero external judge-runner dependencies or key-signing setup are required to run a full production.
- Every state write is atomic and every approved beat is verified by SHA-256 at release time.
- Default workflows require zero Blender/Colab/NLM setup, while optional power tools remain available when opted in.
