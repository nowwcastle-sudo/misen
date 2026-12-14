# Glossary

The shared language of misen. Terms describe the domain, not files or commands.

## Production

**Work**
One piece of fiction or interactive story being produced: a novel, a story-chat, or both from one source.

**Beat**
The smallest unit the gate decides on: one chapter, one scene or one image cut. Every beat is either prose or visual.

**Scene card**
A structured description of a scene: what the viewpoint character wants, what opposes it, what is lost, how the scene turns and which facts stay hidden. It is the single narrative source from which every target is compiled.

**Mode**
What a work is for: a standalone novel, a story-chat package, or both compiled from the same cards.

**Genre profile**
A named set of dramatic floors (how much conflict a scene needs, how many pressure vectors the cast applies, when a quiet scene is allowed). It is chosen per work and never weakens the absolute rules.

**Controlling idea**
The one-sentence claim a work proves: what value shifts, because of what, and through which final choice.

**Four corners**
The four pressures applied to a protagonist's single flaw: an exploiter, a tempter, an accuser disguised as an ally, and a mirror of the possible future self.

**Disaster**
The outcome that takes something from the protagonist at the end of a scene.

**Decision fork**
The point where an interactive compile stops so the user, not the author, chooses.

**Sequel**
The part of a story that follows a disaster: reaction, dilemma, decision.

**Submerged fact**
A fact that must shape a scene without being stated in dialogue.

**Ledger token**
A name, prop or number that must survive every revision unchanged.

**Target**
A concrete deliverable format a work compiles to: a linear novel manuscript or a platform story-chat package. Each target owns its own invariants.

**Release track**
The publishing situation of a work (public and growing, original and unreleased, or serialized elsewhere). It decides which rights and exposure rules apply.

## Craft tiers

**Hard rule**
A violation always stops the beat. Causality, a re-read turn, space consistency, hidden-fact leaks and compile invariants are hard.

**Genre floor**
A hard or warning threshold supplied by the genre profile.

**Style signal**
A prose pattern reported with its position but never blocking by itself: filter verbs, unanchored emotion, repeated endings, rhythm, clichés.

**Subtractive prose**
A drier mode for grief and shock that keeps events and physical action and removes emotion labels and similes.

## Canon and space

**Canon**
The facts of a work that every beat must agree with.

**Canon pack**
One of eight fixed bundles of canon: world, cast, plot, manuscript, system, style, visual, decisions.

**Vault**
The set of canon packs of one work, kept locally and optionally mirrored to a private external notebook.

**Revision**
A numbered, hash-pinned version of a canon pack. Only the active revision answers questions.

**Layout**
The room ledger: which objects exist in a location, where they stand, what blocks sight, what is within reach. Prose and pictures read the same layout.

**Stage**
A textured three-dimensional room built from a layout.

**Plate**
The background image rendered by a stage. A signed plate is bound by hashes to the passes it came from.

**Anchor**
One approved picture projected onto a stage so other camera views carry the same painting.

## Images

**Template profile**
A recorded style stack: base model, style adapters, sampler start values, guards, quality baseline and licence facts.

**Stage-0 baseline**
The quality distribution of a handful of approved cuts of one template, against which later cuts are judged relatively.

**Relative quality**
Quality judged against a template's own baseline instead of a fixed cutoff.

**Reference lock**
Fixing a character's appearance through a reference adapter so that prompts describe only space and action.

**Expression clone**
A cut that differs from another only in facial expression.

**Safe zone**
The part of a frame that platform interface elements may cover.

**Weights licence**
What the licence of a model's weights allows.

**Output licence**
Whether images generated with a model may be used commercially. It is recorded separately from the weights licence and is the axis that gates a commercial release.

## Gate

**Producer**
An agent that writes content for a beat. Producers never promote, judge or edit the ledger.

**Showrunner**
The agent that plans beats, dispatches producers and asks the gate for decisions.

**Critic and judge**
Read-only reviewers that see only frozen bytes, the sealed contract and the rubric.

**Beat contract**
What one beat must deliver, written before any submission.

**Seal**
Recording a contract together with a digest of the effective configuration, so later loosening is detectable.

**Submission**
A candidate whose exact bytes the gate has copied and hashed.

**Frozen object**
A submission stored under its own content hash; it cannot change.

**Plane 1**
The deterministic checks the gate runs itself on a frozen object.

**Verdict**
A judge's structured decision on a submission: pass or reject, with blockers.

**Blocker**
A defect a reader or owner would reject the beat for. One blocker means rejection.

**Provenance**
Who produced a verdict: a judge the gate spawned, or a host session that reported one. Only the first can release without an owner signature.

**Canary**
A known-defective probe a judge must reject before its verdicts are trusted.

**Quarantine**
The state of a beat whose attempts are used up.

**Ledger**
The append-only, hash-chained record of every gate event. Editing, deleting or reordering an entry is detectable.

**Approved view**
The set of approved files, rebuilt from the ledger on demand and never a source of truth.

**Release**
Compiling a target from approved objects after the ledger verifies and every required beat has a trusted pass.

**Release signature**
The owner's cryptographic signature over the ledger head, required when a pass is not gate-spawned.

## Configuration

**Ring 0**
The public engine: code, schemas, generic profiles and strict default policies.

**Ring 1**
A private operator rig: personal templates, rights decisions, protected pages, tool locations and private denylists.

**Tighten-only**
The rule that a project may make its limits stricter than the rig, never looser.

**Egress**
Any path by which work content leaves the local machine, such as a judge model, an external notebook or a rented GPU. Egress is opt-in.
