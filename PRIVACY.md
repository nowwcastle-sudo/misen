# Privacy

Effective 2026-12-14. Last updated 2026-12-14.

## Default: local only

misen runs on your machine. It has no telemetry, no analytics and no background network access. Importing the package performs no network calls. The optional MCP server speaks only over standard input and output and exposes read-only tools.

Written locally, in your project or in the vault folder under `MISEN_HOME`: drafts, frozen objects, the ledger, reports, canon packs and rendered images. The release check stores a public-key fingerprint, never a private key.

Content leaves the machine only through the opt-in paths below. Each runs only when you invoke the command named, and each uses your own account with the third party.

## Egress matrix

| Path | You trigger it with | What leaves | Where it goes | Not sent | How to avoid |
|---|---|---|---|---|---|
| Judge model CLI | `judge run`, `canary run` with runner `claude`, `codex` or a custom command | the frozen submission (text or crop images), the sealed contract, the public rubric | the provider of the CLI you configured; a custom command goes wherever you point it | producer notes, other beats, canon packs, the ledger | do not run `judge run`; use a local custom runner; or review in your own session and use `judge import-host` (its verdict cannot release without your signature) |
| NotebookLM mirror | `canon provision --backend nlm`, `canon sync`, `canon query`, `canon studio-export` with that backend | canon pack text, questions | a notebook in your Google account through the `nlm` CLI; notebooks are created private and public sharing is blocked in code | exact quotes are checked locally; cited text is dropped from answers by default | use the default `local-markdown` backend |
| Colab | `scene colab --live` | the job script and payload you name | Google Colab through its CLI, billed to your account | a payload scanner refuses configured sensitive keywords, private paths, national ids, emails and credentials | the command is a dry run unless `--live`; do not use it |
| Local image server | `scene studio` | prompts and graphs | the ComfyUI address in your rig (loopback by default) | nothing leaves unless you point it at a remote host | keep the address on loopback |
| Engine and tools | `scene stage`, `scene composite` and similar | nothing | local executables only | | |

## What not to send

Send only creative material that is not identifying. Do not put credentials, personal data about real people, or confidential third-party documents into packs, prompts, payloads or judge inputs. Do not upload an unreleased character to an external segmentation or editing service; masks are made locally.

Credentials are never read from project files. Tools use their own login stores. Reports and ledgers do not contain account names or tokens.

## Checking before you opt in

- `python -m misen rig doctor` shows which tools and addresses are configured.
- Colab runs print their exact command first; read it.
- `canon provision` verifies a notebook is private and stops if it is not.
- Third-party services have their own terms and retention. Read them before you enable a path.

## Your responsibility

misen cannot see what your provider does with data after it leaves your machine. Opt in per path and per project, and keep the default for anything sensitive.

## Contact

Privacy questions and security reports: <https://github.com/nowwcastle-sudo/misen/issues>
