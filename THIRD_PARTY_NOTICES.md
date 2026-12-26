# Third-party notices

misen ships no third-party model weights, fonts, binaries or images. It calls tools you install yourself. Each tool and model below keeps its own licence; read it before use.

## Non-affiliation

misen is an independent open-source project. It is **not affiliated with, endorsed by, sponsored by or supported by Wrtn Technologies or the Crack service** (crack.wrtn.ai). "Crack" and "Wrtn" are names of their respective owners and are used here only to describe which platform the unofficial `crack` target adapter formats for. The adapter encodes publicly observable input limits and exposure rules as of its last verification; they can change without notice and may be out of date. Do not rely on the adapter as an authority on platform rules, and do not use it to circumvent any platform's terms or review.

## Models: two licence axes

misen records the licence of every model on two separate axes and gates a commercial release on the second:

1. **Weights licence**: what the licence of the model's weights allows (use, modification, redistribution, hosting).
2. **Output commercial use**: whether images generated with the model may be used commercially.

A weights licence can restrict commercial use of the weights while the model card still permits commercial use of generated outputs, and the reverse can also be true. misen therefore never treats one as the other. Records live in template profiles as `weights_license`, `output_commercial_allowed` and `redistribution_allowed`; an unrecorded licence is handled by the rights policy of the active release track.

| Component | Role | Notice |
|---|---|---|
| Anima (CircleStone Labs) | image model used by the sample template | As published on its model card at the time of writing: non-commercial weights licence, generated outputs may be used commercially. Verify the current card before relying on this. |
| Other checkpoints, merges, LoRAs | style stacks you add | Whatever their authors' licences say. A file marked non-commercial is flagged by the rights audit. |
| TRELLIS.2 | optional textured 3D mesh generation | MIT licence. Meshes it generates are acceptable assets under the strict default when their provenance and hash are recorded. |
| Hunyuan3D | 3D generation | **Hard-blocked.** Its published licence excludes certain territories, including South Korea. misen rejects any Hunyuan3D asset, spelling or version on every release track, in code, with no configuration to unblock it. Renaming an asset does not bypass the check. Use TRELLIS.2 or CC0 assets. |

## Tools invoked (not bundled)

| Tool | Use | Licence note |
|---|---|---|
| ComfyUI and custom nodes | local image generation server | ComfyUI is GPL-3.0; each custom node has its own licence. |
| Blender, Angelo | headless 3D stage rendering | Blender is GPL; Angelo is a separate product under its own terms. misen runs them as external programs. |
| `nlm` command line | optional NotebookLM mirror | its own licence and the NotebookLM service terms. |
| `colab` command line | optional rented GPU | its own licence and the Google Colab terms. |
| Claude Code, Codex, Antigravity, Hermes | agent harnesses; judge runners | their own licences and service terms. |
| Pillow, numpy | pixel commands (optional extras) | permissive open-source licences. |
| OpenSSH `ssh-keygen` | release signature verification | BSD-style licence. |

## Fonts

No font is bundled. Fonts are found on your system or through your rig. Typesetting a release with a font whose licence is personal-use or non-commercial is flagged or blocked by the rights policy, depending on the track. Open-licence fonts (for example SIL OFL) are the safe choice.

## Diagnostic design inspirations (cleanroom MIT references)

misen's prose diagnostics and card-structure checks are written independently in pure Python stdlib. The following MIT-licensed repositories informed high-level diagnostic design ideas only; no copyleft or unlicensed code or rule sets are bundled:

- `Nanako0129/sepia` (MIT)
- `epoko77-ai/im-not-ai` (MIT)
- `zenstory-ai/oh-story` (MIT)
- `danjdewhurst/story-skills` (MIT)
- `PenglongHuang/chinese-novelist-skill` (MIT)

## Content you generate

You are responsible for the rights in text and images you produce and for each model's output terms. See [TERMS.md](TERMS.md).
