# misen

misen (mise-en-scene) is a studio for long-form Korean fiction, interactive story-chat packages and the scene art that goes with them. It runs inside coding-agent harnesses (Claude Code, Codex, Antigravity, Hermes) as three skills plus one Python command line, backed by lightweight local project state (`.misen.json` and `state.json`).

Version 1.1.0. Local-first: nothing leaves your machine unless you opt in (see [PRIVACY.md](PRIVACY.md)).
Source: <https://github.com/nowwcastle-sudo/misen>. The package is not published to PyPI (`Private :: Do Not Upload`); install it as a plugin (see [Install](#install) or [AGENT_INSTALL.md](AGENT_INSTALL.md)).

## What it does

| Skill | Handles |
|---|---|
| `misen-prose` (front door) | scene cards, Korean prose craft checks and AI-slop linting, dialogue voice, 4-pass revision, novel and story-chat compile (`misen crack simulate`), project state and release |
| `misen-canon` | eight-pack canon vault (local Markdown by default, optional private NotebookLM mirror), continuity queries, exact-quote checks, optional 3D room layout (`scene stage`) |
| `misen-scene` | Anima prompt canonicalizer, template profiles and rights audit, 7 custom-node conflict guards (`scene guard`), optional signed 3D plate compositing, relative image QA, local lightbox (`--embed` opt-in), Korean typesetting, lossless WebP delivery, optional Colab dry-run/live GPU (`scene colab`) |

Ask for a whole work ("make me a story chat") and `misen-prose` loads the Showrunner protocol (`misen protocol show showrunner`), calling the other two when needed.

## Install

Source: <https://github.com/nowwcastle-sudo/misen> (release tag `v1.1.0`). Requires Python 3.10 or newer on `PATH`.

Pick **one** path per harness: the GitHub marketplace (Claude Code, Codex) **or** a local clone installed with `python -m misen install` (all four harnesses). Do not use both for the same harness: `misen install` refuses a `misen` marketplace that was registered from GitHub.

### A. GitHub marketplace (Claude Code, Codex)

In Claude Code:

```text
/plugin marketplace add nowwcastle-sudo/misen#v1.1.0
/plugin install misen@misen
```

In Codex:

```text
codex plugin marketplace add nowwcastle-sudo/misen --ref v1.1.0
codex plugin add misen@misen
```

### B. Local clone (Claude Code, Codex, Antigravity, Hermes)

```text
git clone --branch v1.1.0 https://github.com/nowwcastle-sudo/misen.git
cd misen
python -m misen install --agents claude,codex,antigravity,hermes --dry-run
python -m misen install --agents claude,codex,antigravity,hermes
python -m misen doctor --agents claude,codex,antigravity,hermes
```

Antigravity and Hermes are installed only this way (a managed folder copy). List only the harnesses you use in `--agents`.

### C. Ask your agent

```text
Install misen for me. Read https://raw.githubusercontent.com/nowwcastle-sudo/misen/v1.1.0/AGENT_INSTALL.md and follow it step by step. Ask me which harnesses to install into and which path to use, and show me the doctor output at the end.
```

Restart the harness session after installing, then start a work with the `misen-prose` skill.

## Project state and workflow

`misen project init` creates `.misen.json` and `state.json` using atomic writes and SHA-256 content hashes. Producers write drafts; deterministic checks (`prose`, `crack`, `scene qa`, `scene guard`) verify craft, graph safety and compile invariants; `misen project approve` records approved beats in `state.json`; and `misen release` compiles the final `novel` or `crack` target from approved objects. See [docs/adr/0001-tamper-evident-ledger-and-gate-spawned-judges.md](docs/adr/0001-tamper-evident-ledger-and-gate-spawned-judges.md).

## Quick start

Core prose, canon, project and crack commands use only the Python standard library. Pixel commands need Pillow and numpy (`pip install ".[visual]"` from a clone, or a configured visual interpreter).

Inside a harness, commands can run directly through each skill's portable launcher from any folder:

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

Command groups: `rig`, `protocol`, `project`, `release`, `canon`, `prose`, `novel`, `crack`, `scene`, `install`, `doctor`, `uninstall`. Run any group with `--help`. Reports are JSON; exit codes are 0 pass, 1 hard failure, 2 input error or approval needed, 3 pending evidence.

## Two rings

Ring 0 (this repository) holds code, schemas, generic profiles and strict default policies. Ring 1 is an optional private operator rig for personal style stacks, rights decisions, protected pages and tool locations, found through `MISEN_HOME` (or `~/.misen` when `rig.json` exists). Lookup order is command-line flag, environment variable, Ring 1, Ring 0. See [docs/adr/0003-ring0-public-engine-vs-ring1-operator-rig.md](docs/adr/0003-ring0-public-engine-vs-ring1-operator-rig.md).

## Documents

- [GLOSSARY.md](GLOSSARY.md): shared domain language
- [docs/adr](docs/adr): architecture decisions
- [PRIVACY.md](PRIVACY.md), [TERMS.md](TERMS.md), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)
- Issues and security reports: <https://github.com/nowwcastle-sudo/misen/issues>
- [README.ko.md](README.ko.md): Korean overview

## Not affiliated

The `crack` target adapter is unofficial. misen has no affiliation with Wrtn Technologies or the Crack service; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Licence

MIT. See [LICENSE](LICENSE).
