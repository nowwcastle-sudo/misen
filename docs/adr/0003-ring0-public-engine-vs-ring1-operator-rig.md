# ADR-0003: Ring 0 public engine and Ring 1 operator rig

Status: Accepted

## Context

The engine is meant to be shared. An operator's setup is not shareable: personal style stacks, rights decisions, protected pages, local tool locations and lists of private project terms. Tests that depend on one operator's setup give different results on another machine or in CI. A leak detector that carries private terms is itself a leak.

## Decision

1. **Two rings.** Ring 0 is the public repository: code, schemas, generic profiles, strict default policies and generic detectors. Ring 1 is a separate private rig, located through the `MISEN_HOME` environment variable (or `~/.misen` when `rig.json` exists), and versioned in its own private repository.
2. **Deterministic merge.** Lookup order is command-line flag, environment variable, Ring 1, Ring 0. Existing tool environment variables keep their names.
3. **Merge rules.**
   - Template profiles may be added by Ring 1 under new profile ids. A colliding id is an error.
   - Rights policy: Ring 1 may replace only allowlisted keys; arrays are replaced whole.
   - A project manifest may only tighten limits.
   - The block on Hunyuan3D is code in Ring 0 and cannot be overridden by any layer.
   - Required template ids are a rig setting, not a hard-coded list.
4. **Fail closed.** Cleanup of protected review pages refuses to run when the protection list is missing or empty.
5. **No private terms in Ring 0.** The leak gate in Ring 0 uses generic patterns (paths, ids, addresses, image text chunks, every committed revision) via `misen/core_io.py`. Project names, character names and private ids come from the Ring 1 denylist at runtime. Examples and fixtures in Ring 0 are synthetic.
6. **Hermetic tests.** The test base class points `MISEN_HOME` to an empty temporary folder. Behavior that depends on a rig is tested against a synthetic sample rig inside the repository. The operator's personal regression suite runs from the rig itself.
7. **Receipts record layers.** A report that depends on policy names the layers applied and their hashes.
8. **Licences have two axes.** Template profiles record the weights licence and whether outputs may be used commercially. A strict default must not block the bundled sample model merely because its weights licence is non-commercial.

## Consequences

- The public repository can be scanned without knowing anything private, and the scan can be extended privately.
- CI results do not depend on any person's machine.
- An operator gets personal behavior without forking the engine, but cannot weaken fixed protections.
- Behavior that only exists in a rig needs a rig-side test; Ring 0 tests prove the merge mechanics, not the operator's data.
