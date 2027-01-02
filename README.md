[English](README.md) · [한국어](README.ko.md) · [Agent installation](AGENT_INSTALL.md) · [Glossary](GLOSSARY.md) · [Privacy](PRIVACY.md) · [Terms](TERMS.md)

# misen

**Write long-form Korean fiction, simulate interactive story-chat packages, and typeset scene art in one local-first studio.**

misen (mise-en-scene) is an AI-native creative studio for Korean prose, multi-turn story-chat packages, and illustrated scene plates. It runs inside coding-agent harnesses (Claude Code, Codex, Antigravity, and Hermes) as three focused skills plus one pure-Python command line, backed by atomic local project state (`.misen.json` and `state.json`).

Current version `v1.1.2` · MIT-NC license · Python 3.10+ · Local-first: nothing leaves your machine unless you explicitly opt in (see [PRIVACY.md](PRIVACY.md))

Source: <https://github.com/nowwcastle-sudo/misen>. The package is not published to PyPI (`Private :: Do Not Upload`); install it directly as an agent plugin (see [Install](#install) or [AGENT_INSTALL.md](AGENT_INSTALL.md)).

## Why misen

- **Korean prose craft without AI slop.** Deterministic prose checks catch translationese, repetition, dialogue-tag monotony, and premature canon leaks before revision, while recurring fixes accumulate in `.misen/prose-lessons.jsonl` for closed-loop self-improvement.
- **Multi-turn story-chat simulation before release.** `misen crack simulate` tests your interactive story-chat state machine, turn-by-turn token budgets, lore triggers, and prompt-injection boundaries offline before compiling the package.
- **Eight-pack Canon Vault that stays consistent.** Keep character voices, timeline rules, spatial layouts, and exact quotes anchored in local Markdown packs (with an optional private NotebookLM mirror and optional 3D room staging via `scene stage`).
- **Guarded scene art and Korean typesetting.** Canonicalize Anima prompts, audit model weights vs. output rights on two axes, run 7 custom-node conflict guards (`scene guard`), verify relative visual QA, and deliver Korean-typeset lossless WebP plates.
- **3-host lifecycle hooks with zero bureaucracy.** Lightweight `PreToolUse` / `PostToolUse` / `Stop` hooks across Claude Code, Codex (including Windows PowerShell), and Antigravity protect `.misen.json`, `state.json`, canon packs, and engine files while verifying modified drafts cleanly on turn completion.

## Three skills, one Showrunner

| Skill | Handles |
|---|---|
| `misen-prose` (front door) | Scene cards, Korean prose craft checks and AI-slop linting, dialogue voice, 4-pass revision, novel and story-chat compile (`misen crack simulate`), project state and release |
| `misen-canon` | Eight-pack canon vault (local Markdown by default, optional private NotebookLM mirror), continuity queries, exact-quote checks, optional 3D room layout (`scene stage`) |
| `misen-scene` | Anima prompt canonicalizer, template profiles and rights audit, 7 custom-node conflict guards (`scene guard`), optional signed 3D plate compositing, relative image QA, local lightbox (`--embed` opt-in), Korean typesetting, lossless WebP delivery, optional Colab dry-run/live GPU (`scene colab`) |

Ask for a whole work ("make me a story chat" or "plan a ten-chapter mystery") and `misen-prose` loads the Showrunner protocol (`misen protocol show showrunner`), routing to `misen-canon` and `misen-scene` only when needed.

## Install

Requires **Python 3.10 or newer** on `PATH` (release tag `v1.1.2`).

Pick **one** path per harness: the GitHub marketplace (Claude Code, Codex) **or** a local clone installed with `python -m misen install` (all four harnesses). Do not combine both for the same harness — `misen install` refuses a `misen` marketplace already registered from GitHub.

### 1. GitHub marketplace (Claude Code & Codex)

In Claude Code:

```text
/plugin marketplace add nowwcastle-sudo/misen#v1.1.2
/plugin install misen@misen
```

In Codex:

```text
codex plugin marketplace add nowwcastle-sudo/misen --ref v1.1.2
codex plugin add misen@misen
```

### 2. Local clone (Claude Code, Codex, Antigravity, Hermes)

```text
git clone --branch v1.1.2 https://github.com/nowwcastle-sudo/misen.git
cd misen
python -m misen install --agents claude,codex,antigravity,hermes --dry-run
python -m misen install --agents claude,codex,antigravity,hermes
python -m misen doctor --agents claude,codex,antigravity,hermes
```

Antigravity and Hermes install exclusively via this managed folder copy. Pass only the harnesses you use in `--agents`.

### 3. Ask your AI agent

```text
Install misen for me. Read https://raw.githubusercontent.com/nowwcastle-sudo/misen/v1.1.2/AGENT_INSTALL.md and follow it step by step. Ask me which harnesses to install into and which path to use, and show me the doctor output at the end.
```

Restart the harness session after installing, then begin a project with the `misen-prose` skill.

## Project state and workflow

1. **Initialize.** `misen project init` creates `.misen.json` and `state.json` using atomic writes and SHA-256 content hashes.
2. **Draft & check.** Producers write scene cards, prose drafts, or scene plates; deterministic checks (`prose`, `crack simulate`, `scene qa`, `scene guard`) verify craft, node-graph safety, and compile invariants.
3. **Approve.** `misen project approve` records owner-approved beats in `state.json`.
4. **Release.** `misen release` compiles the final `novel` or `crack` target strictly from approved objects. See [docs/adr/0001-tamper-evident-ledger-and-gate-spawned-judges.md](docs/adr/0001-tamper-evident-ledger-and-gate-spawned-judges.md).

## Quick start

Core prose, canon, project, and story-chat commands use only the Python standard library. Pixel commands require Pillow and NumPy (`pip install ".[visual]"` from a clone, or a configured visual interpreter).

Inside any harness, invoke the CLI through a skill's portable launcher from any project folder:

```text
python "<skill_dir>/scripts/misen.py" protocol show showrunner
python "<skill_dir>/scripts/misen.py" project init --project . --slug my-story --mode dual
python "<skill_dir>/scripts/misen.py" prose explain-thresholds --genre-profile literary
python "<skill_dir>/scripts/misen.py" prose cards scene_cards.json --stage outline
python "<skill_dir>/scripts/misen.py" prose prose drafts/S01.md --cards scene_cards.json
python "<skill_dir>/scripts/misen.py" project approve --project . --beat S01 --kind prose --file drafts/S01.md
python "<skill_dir>/scripts/misen.py" crack simulate --spec work_spec.json --turns 8
python "<skill_dir>/scripts/misen.py" release --project . --target novel
```

Command groups: `rig`, `protocol`, `project`, `release`, `canon`, `prose`, `novel`, `crack`, `scene`, `install`, `doctor`, `uninstall`. Run any group with `--help`. Reports are JSON; exit codes are `0` pass, `1` hard failure, `2` input error or approval needed, `3` pending evidence.

## Two rings

Ring 0 (this repository) holds the engine, schemas, generic profiles, and strict default policies. Ring 1 is an optional private operator rig for personal style stacks, rights decisions, protected pages, and local tool paths, discovered via `MISEN_HOME` (or `~/.misen/rig.json`). Lookup order is command-line flag, environment variable, Ring 1, Ring 0. See [docs/adr/0003-ring0-public-engine-vs-ring1-operator-rig.md](docs/adr/0003-ring0-public-engine-vs-ring1-operator-rig.md).

## Documents

- [GLOSSARY.md](GLOSSARY.md): shared domain language
- [docs/adr](docs/adr): architecture decision records
- [PRIVACY.md](PRIVACY.md), [TERMS.md](TERMS.md), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)
- Issues and security reports: <https://github.com/nowwcastle-sudo/misen/issues>

## Not affiliated

The `crack` target adapter is unofficial. misen has no affiliation with Wrtn Technologies or the Crack service; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## License

MIT Non-Commercial License (`MIT-NC`). Free for personal, educational, research, and non-commercial use; commercial use, paid hosting, or commercial redistribution requires prior written permission. See [LICENSE](LICENSE).
