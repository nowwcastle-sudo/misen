# misen

misen (mise-en-scene) is a studio for long-form Korean fiction, interactive story-chat packages and the scene art that goes with them. It runs inside coding-agent harnesses (Claude Code, Codex, Antigravity, Hermes) as three skills plus one Python command line, and puts every approval behind a tamper-evident gate.

Version 1.0.0. Local-first: nothing leaves your machine unless you opt in (see [PRIVACY.md](PRIVACY.md)).
Source: <https://github.com/nowwcastle-sudo/misen>. The package is not published to PyPI (`Private :: Do Not Upload`); install it as a plugin (see [Install](#install) or [AGENT_INSTALL.md](AGENT_INSTALL.md)).

## What it does

| Skill | Handles |
|---|---|
| `misen-prose` (front door) | scene cards, Korean prose gates, dialogue voice, 4-pass revision, novel and story-chat compile, ledger and release |
| `misen-canon` | eight-pack canon vault (local Markdown, optional private NotebookLM mirror), continuity queries, exact-quote checks, textured 3D room layout |
| `misen-scene` | Anima prompt canonicalizer, template profiles and rights audit, custom-node guards, signed 3D plate compositing, relative image QA, Korean typesetting, lossless delivery, paid-GPU gates |

Ask for a whole work ("make me a story chat") and `misen-prose` loads the Showrunner protocol (`misen protocol show showrunner`, pointed to from its `references/gate-loop.md`), calling the other two when needed.

## Install

Source: <https://github.com/nowwcastle-sudo/misen> (release tag `v1.0.0`). Requires Python 3.10 or newer on `PATH`.

Pick **one** path per harness: the GitHub marketplace (Claude Code, Codex) **or** a local clone installed with `python -m misen install` (all four harnesses). Do not use both for the same harness: `misen install` refuses a `misen` marketplace that was registered from GitHub.

### A. GitHub marketplace (Claude Code, Codex)

In Claude Code:

```text
/plugin marketplace add nowwcastle-sudo/misen#v1.0.0
/plugin install misen@misen
```

In Codex:

```text
codex plugin marketplace add nowwcastle-sudo/misen --ref v1.0.0
codex plugin add misen@misen
```

### B. Local clone (Claude Code, Codex, Antigravity, Hermes)

```text
git clone --branch v1.0.0 https://github.com/nowwcastle-sudo/misen.git
cd misen
python -m misen install --agents claude,codex,antigravity,hermes --dry-run
python -m misen install --agents claude,codex,antigravity,hermes
python -m misen doctor --agents claude,codex,antigravity,hermes
```

Antigravity and Hermes are installed only this way (a managed folder copy). List only the harnesses you use in `--agents`.

### C. Ask your agent

```text
Install misen for me. Read https://raw.githubusercontent.com/nowwcastle-sudo/misen/v1.0.0/AGENT_INSTALL.md and follow it step by step. Ask me which harnesses to install into and which path to use, and show me the doctor output at the end.
```

Restart the harness session after installing, then start a work with the `misen-prose` skill.

## The gate

Producer agents write drafts; they never approve them. The gate freezes each submission by content hash, reruns the deterministic checks itself, spawns a blind stateless judge, and records everything in a hash-chained ledger. The approved folder is rebuilt from the ledger. A release needs gate-spawned passes, or the owner's signature over the ledger head.

Goal, stated plainly: mistakes and drift cannot cross the gate; deliberate bypass shows up at release signing. See [docs/adr/0001-tamper-evident-ledger-and-gate-spawned-judges.md](docs/adr/0001-tamper-evident-ledger-and-gate-spawned-judges.md).

## Quick start

The gate and prose paths use only the standard library. Pixel commands need Pillow and numpy (`pip install ".[visual]"` from a clone, or a configured visual interpreter).

Inside a harness, every command is run through the skill launcher, which works from any folder:

```
python "<skill_dir>/scripts/misen.py" protocol show showrunner
python "<skill_dir>/scripts/misen.py" prose explain-thresholds --genre-profile literary
python "<skill_dir>/scripts/misen.py" prose cards scene_cards.json --stage outline
python "<skill_dir>/scripts/misen.py" contract seal --project . --beat S01 --contract beat.json
python "<skill_dir>/scripts/misen.py" submit --project . --beat S01 --candidate drafts/S01.md
python "<skill_dir>/scripts/misen.py" judge run --project . --submission <sha256>
python "<skill_dir>/scripts/misen.py" materialize --project .
python "<skill_dir>/scripts/misen.py" release --project . --target novel
```

Command groups: `rig`, `protocol`, `ledger`, `contract`, `submit`, `judge`, `canary`, `materialize`, `release`, `canon`, `prose`, `novel`, `crack`, `scene`, `mcp`, `install`, `doctor`, `uninstall`. Run any group with `--help`. Reports are JSON; exit codes are 0 pass, 1 hard failure, 2 input error or approval needed, 3 quarantined or pending.

## Two rings

Ring 0 (this repository) holds code, schemas, generic profiles and strict default policies. Ring 1 is an optional private operator rig for personal style stacks, rights decisions, protected pages and tool locations, found through `MISEN_HOME`. Lookup order is command-line flag, environment variable, Ring 1, Ring 0. See [docs/adr/0003-ring0-public-engine-vs-ring1-operator-rig.md](docs/adr/0003-ring0-public-engine-vs-ring1-operator-rig.md).

## Documents

- [GLOSSARY.md](GLOSSARY.md): shared domain language
- [docs/adr](docs/adr): architecture decisions
- [docs/FOLLOWUP.md](docs/FOLLOWUP.md): v1.0.x follow-up backlog
- [PRIVACY.md](PRIVACY.md), [TERMS.md](TERMS.md), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)
- Issues and security reports: <https://github.com/nowwcastle-sudo/misen/issues>
- [README.ko.md](README.ko.md): Korean overview

## Not affiliated

The `crack` target adapter is unofficial. misen has no affiliation with Wrtn Technologies or the Crack service; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Licence

MIT. See [LICENSE](LICENSE).
