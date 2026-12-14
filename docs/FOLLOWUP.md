# v1.0.x follow-up backlog

Minor-patch items planned after v1.0.0. Each item ships as a small, self-contained patch with its own tests.

| ID | Area | Item | Done when |
|---|---|---|---|
| F-01 | `misen-scene` | Disambiguate the default `CrackStudio` node option in the Ring 0 sample template `misen/profiles/templates/anima_base_clean.json`. | `misen scene plan` succeeds with the Ring 0 `ANIMA_BASE` template alone, without a custom template override. |
| F-02 | `misen-canon` 3D stage | Add an opt-in Angelo/Blender integration test that renders a secondary painted wall anchor into an isolated `--out` directory, alongside `misen prose cards --layout-dir`. | The test passes when the Blender integration is enabled and skips with a stated reason otherwise. |
| F-03 | Contributor and release polish | Add `CONTRIBUTING.md` covering the cleanroom `scripts/leak_gate.py` pre-commit rules and the two-axis model licence schema guidelines. | `CONTRIBUTING.md` is in the repository and the leak gate stays clean. |

Report problems or proposals at <https://github.com/nowwcastle-sudo/misen/issues>.
