# Agent install guide

For an agent installing misen on behalf of a user. The canonical source is <https://github.com/nowwcastle-sudo/misen> (release tag `v1.0.0`).

Pick one path per harness and do not combine them for the same harness:

- **GitHub marketplace** (Claude Code, Codex only): Claude Code `/plugin marketplace add nowwcastle-sudo/misen#v1.0.0` then `/plugin install misen@misen`; Codex `codex plugin marketplace add nowwcastle-sudo/misen --ref v1.0.0` then `codex plugin add misen@misen`. Stop there for those harnesses.
- **Local clone** (all four harnesses, required for Antigravity and Hermes): follow the steps below. `misen install` refuses a `misen` marketplace that was registered from GitHub; remove that registration first or keep the GitHub path for that harness.

Ask the user which harnesses and which path before installing anything.

## Prerequisites

- Python 3.10 or newer on `PATH` (`python --version`).
- The harness CLIs you want to install into, when they have one: `claude`, `codex`. Antigravity and Hermes are installed by copying a folder.
- Optional, for pixel commands: Pillow and numpy in the current interpreter (`pip install ".[visual]"` from the source folder), or a visual interpreter configured in the rig as `python.visual`.

## Steps

0. Get the source and enter it (the folder that contains `plugin.json` and `misen/`):
   ```
   git clone --branch v1.0.0 https://github.com/nowwcastle-sudo/misen.git
   cd misen
   ```
1. Check the source runs:
   ```
   python -m misen --version
   ```
   Expected: `misen 1.0.0`.
2. Preview the plan. Nothing is changed:
   ```
   python -m misen install --agents claude,codex,antigravity,hermes --dry-run
   ```
   Add `--json` for machine-readable output. Omit `--agents` to target all four. Use `--source <folder>` to install from a folder other than the current one.
3. Install:
   ```
   python -m misen install --agents claude,codex,antigravity,hermes
   ```
4. Verify:
   ```
   python -m misen doctor --agents claude,codex,antigravity,hermes
   ```
   Exit 0 means every selected harness has the same version as the source. Fix or report anything else; do not hide a failure.
5. Restart the harness session so it loads the new skills, then start a work with the `misen-prose` skill.

## What install does

| Harness | Method | Location (resolved in this order) |
|---|---|---|
| Claude Code | registers this folder as a local marketplace and installs the plugin through the `claude` CLI | `CLAUDE_CONFIG_DIR`, else `~/.claude` |
| Codex | same, through the `codex` CLI | `CODEX_HOME`, else `~/.codex` |
| Antigravity | managed copy of the plugin folder | `MISEN_ANTIGRAVITY_PLUGINS`, else `~/.gemini/config/plugins/misen` |
| Hermes | managed copy, then enable through the `hermes` CLI and re-read the setting | `HERMES_HOME`, else a `hermes` folder under `LOCALAPPDATA`, else `~/.hermes` |

- A copied folder carries a marker file. Install replaces only folders it manages and refuses to overwrite an unmanaged folder of the same name.
- Install never edits harness hook settings and ships no hooks.
- `python -m misen uninstall --agents <list> [--dry-run]` removes only what install created.

## After install

- Every skill command has one form: `python "<skill_dir>/scripts/misen.py" <group> <command>`. `<skill_dir>` is the folder of any installed misen skill. The launcher finds the package from `MISEN_ROOT`, from its own parent folders, or from an installed package. Never store a plugin path in a project file.
- Check the operator rig and tools: `python "<skill_dir>/scripts/misen.py" rig doctor`.
- For a whole work, or when dispatching sub-agents, read the role protocol first: `python "<skill_dir>/scripts/misen.py" protocol show showrunner`.
- Judging needs a headless judge runner (`claude`, `codex` or a custom command). Without one, a host session may review and record the result with `judge import-host`; that verdict is `host-reported` and cannot release without the owner's signature.
- Content leaves the machine only when you run a command that says so (see [PRIVACY.md](PRIVACY.md)). Ask the user before enabling any of them.

## Troubleshooting

| Symptom | Action |
|---|---|
| `is not a misen plugin source` | run from the source folder or pass `--source` |
| `unmanaged` folder refused | the target exists and was not created by misen; ask the user before moving it |
| `this command needs Pillow and numpy` | install the visual extras or set `python.visual` in the rig |
| harness does not list the skills | restart the session; run `doctor`; check the harness's own plugin list |
| `ledger verify` exits 2 | stop and report; never edit the ledger by hand |
| `marketplace 'misen' is already registered from ...` | the harness uses the GitHub path; keep it, or remove that marketplace before a local install |

Report bugs at <https://github.com/nowwcastle-sudo/misen/issues>.
