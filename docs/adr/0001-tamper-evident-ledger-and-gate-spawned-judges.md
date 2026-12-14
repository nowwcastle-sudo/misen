# ADR-0001: Tamper-evident ledger and gate-spawned judges

Status: Accepted

## Context

misen coordinates producer agents that write chapters and images, and reviewers that judge them. If the agent that wrote a draft can also record that the draft passed, the check proves nothing. A producer can edit a status file, copy a file into an approved folder, report its own deterministic checks, or ask for as many judgments as it takes to get one pass.

No secret kept on disk separates a producer from the gate when both run as the same operating-system user in the same shell. A design that claims otherwise hands out false assurance.

## Decision

The realistic goal is: **mistakes and drift cannot cross the gate; a deliberate bypass shows up at release signing.**

1. **Append-only hash-chained ledger.** Every gate event is one line holding its sequence number, event type, beat, payload, the hash of the preceding entry and its own hash. Verification recomputes the chain from the first entry and fails on any edit, deletion or reordering. The ledger is owned by the gate, guarded by a lock file, and lives outside the project's draft and approved folders.
2. **Promotion is a ledger record, not a file copy.** The approved folder is a view rebuilt from the ledger. Files placed there by hand are deleted on the next rebuild, and targets read approved content only through the ledger.
3. **Frozen submissions.** The gate copies the candidate's exact bytes to a content-addressed read-only object and runs the deterministic checks (Plane 1) on that copy. A producer's own report of those checks is never used.
4. **Sealed contracts.** Sealing records the contract with a digest of the effective configuration: rights policy, genre profile, template profile, pre-registered craft exceptions and the operator key fingerprint. If any of these change, submission and judging refuse until the contract is sealed again. Sealing again never resets attempt counts and never raises a limit.
5. **Attempts are counted from the ledger.** The count per beat is the number of frozen submissions recorded for it, so it survives re-sealing. Exhausting it quarantines the beat, and re-sealing does not lift that. Changing the limits for a quarantined beat is an owner decision, not a producer action.
6. **Judges are spawned by the gate.** There is no command by which a producer records a verdict. The gate builds a blind bundle from the frozen object, the sealed contract and the public rubric, starts a stateless judge process, validates its reply against the verdict schema, and records the runner's executable path and hash, exit code and reported model. Multiple review angles aggregate so that one blocker rejects.
7. **Canary before trust.** A judge configuration (runner hash, model, rubric hash) must first reject a known-defective probe. The result is cached by that key.
8. **Provenance on every verdict.** `gate-spawned` verdicts release normally. A verdict reported by a host session is recorded as `host-reported`; it allows preview but cannot release without the owner's signature.
9. **Two integrity levels.** Chapters and cuts are protected by the ledger chain, which detects tampering. A release additionally requires either gate-spawned passes for every required beat, or the owner's Ed25519 signature over the ledger head (an SSH signature in a dedicated namespace). The gate holds only the public key; its fingerprint is pinned in the project manifest so swapping the rig is detectable.

## Consequences

- Day-to-day work needs no confirmation. The owner signs once per release, and only when a pass was not gate-spawned.
- Forging a pass requires editing the ledger (detected), replacing a stored object (hash mismatch), or replacing the judge executable. The last one is not preventable by a same-user process; it appears in the release audit because the runner hash is in the ledger.
- Cost is bounded: judge calls per beat are capped from the ledger.
- Harnesses without a headless judge runner can still produce work, but their verdicts cannot release alone.
- The gate does not claim to stop a hostile process with the user's full privileges. That threat is accepted and surfaced, not hidden.
