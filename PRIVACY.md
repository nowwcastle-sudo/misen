# Privacy

Effective 2026-12-31. Last updated 2026-12-31.

## Default: local only

misen runs locally on your machine. It has no telemetry, no analytics and no background network access. Importing the package performs no network calls.

Written locally, in your project folder or under `MISEN_HOME`: drafts, `.misen.json`, `state.json`, reports, local Markdown canon packs (`canon_packs/`), compiled packages (`work_spec.json`, `release/`) and rendered images.

Content leaves the machine only through the explicit opt-in paths below. Each runs only when you invoke the command named, and each uses your own account with the third party.

## Egress matrix

| Path | You trigger it with | What leaves | Where it goes | Not sent | How to avoid |
|---|---|---|---|---|---|
| NotebookLM mirror (optional) | `canon provision --backend nlm`, `canon sync`, `canon query`, `canon studio-export` | canon pack text, questions | a notebook in your Google account through the `nlm` CLI; notebooks are created private and public sharing is blocked in code | exact quotes are checked locally; cited text is dropped from answers by default | use the default `local-markdown` backend |
| Colab (optional) | `scene colab --live` | the job script and payload you name | Google Colab through its CLI, billed to your account | a payload scanner (`core_io`) refuses configured sensitive keywords, private paths, national ids, emails and credentials | the command is a dry run unless `--live`; do not use it |
| Local image server | `scene studio`, `scene preflight` | prompts and graphs (over `http`/`https` only; `file://` is blocked) | the ComfyUI address in your rig (loopback `127.0.0.1:8188` by default) | nothing leaves unless you point `--url` or `comfy.api_url` at a remote host | keep the address on loopback |
| Local tools | `scene stage`, `scene composite`, `crack simulate` | nothing | local executables only | everything stays on disk | default |

## What not to send

Keep creative material non-identifying. Do not put credentials, personal data about real people, or confidential third-party documents into packs, prompts, payloads or showcase artifacts. Do not upload an unreleased character to an external segmentation or editing service; masks are made locally.

Credentials are never read from project files. Tools use their own login stores. Reports and `state.json` do not contain account names or tokens. `scripts/leak_gate.py` scans the working tree and Git history for PII and secrets.

## Checking before you opt in

- `python -m misen rig doctor` shows which tools and addresses are configured.
- Colab runs print their exact command first; read it.
- `canon provision --backend nlm` verifies a notebook is private and stops if it is not.
- `python -m misen crack showcase` refuses Track B / unreleased works, non-HTTPS asset URLs, and sensitive patterns.
- Third-party services have their own terms and retention. Read them before you enable an opt-in path.

## Your responsibility

misen cannot see what a provider or remote host does with data after it leaves your machine. Opt in per path and per project, and keep the default local paths for anything sensitive or unreleased.

## Contact

Privacy questions and security reports: <https://github.com/nowwcastle-sudo/misen/issues>
