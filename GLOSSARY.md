# Glossary

The shared language of misen. Terms describe the domain, not files or commands.

## Production

**Work**
One piece of fiction or interactive story being produced: a novel, a story-chat, or both from one source.

**Beat**
The smallest tracked unit of a project: one chapter, one scene or one image cut. Every beat is either prose or visual.

**Scene card**
A structured description of a scene: what the viewpoint character wants, what opposes it, what is lost, how the scene turns and which facts stay hidden. It is the single narrative source from which every target is compiled.

**Mode**
What a work is for: a standalone novel, a story-chat package, or both compiled from the same cards (`novel`, `crack_compile`, `dual`, `crack_direct`).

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

**Simulator**
The multi-turn offline story-chat check (`misen crack simulate`) that exercises a compiled `work_spec.json` for ghostwriting, turn loops, trigger coverage and stat/ending reachability.

## Craft tiers

**Hard rule**
A violation always stops the beat. Causality, a re-read turn, space consistency, hidden-fact leaks, AI-slop markers and compile invariants are hard.

**Genre floor**
A hard or warning threshold supplied by the genre profile.

**Style signal**
A prose pattern reported with its position (`STYLE` or `ADVISOR`): filter verbs, unanchored emotion, repeated endings, rhythm, clichés.

**Subtractive prose**
A drier mode for grief and shock that keeps events and physical action and removes emotion labels and similes.

## Canon and space

**Canon**
The facts of a work that every beat must agree with.

**Canon pack**
One of eight fixed bundles of canon: world, cast, plot, manuscript, system, style, visual, decisions.

**Vault**
The set of canon packs of one work, kept locally (`canon_packs/<pack>.md`, `nlm_manifest.json`) and optionally mirrored to a private external notebook (`--backend nlm`).

**Revision**
A numbered, hash-pinned version of a canon pack. Only the active revision answers questions.

**Layout**
The room ledger: which objects exist in a location, where they stand, what blocks sight, what is within reach. Prose and scene art read the same layout.

**Stage**
An optional textured three-dimensional room built from a layout (`scene stage`).

**Plate**
The background image rendered by a stage. A signed plate is bound by hashes to the passes it came from (`--stage-manifest`).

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

## Project state

**Producer**
An agent that writes content for a beat.

**Showrunner**
The agent that plans beats, dispatches producers, runs deterministic checks and coordinates owner checkpoints.

**Critic and judge**
Read-only reviewers that read the candidate file and the rubric and return a structured JSON review.

**Project manifest (`.misen.json`)**
The lightweight local project metadata recording `work_slug`, `mode`, `release_track`, `genre_profile`, and `template_id`.

**Project state (`state.json`)**
The atomic local beat registry recording each approved beat's kind, relative path and SHA-256 content digest.

**Approved beat**
A beat recorded in `state.json` via `misen project approve` whose file SHA-256 matches on release.

**Release**
Compiling a target (`novel` or `crack`) from approved beats verified against `state.json`.

## Configuration

**Ring 0**
The public engine: code, schemas, generic profiles and strict default policies.

**Ring 1**
A private operator rig: personal templates, rights decisions, protected pages, tool locations and private denylists.

**Tighten-only**
The rule that a project may make its limits stricter than the rig, never looser.

**Egress**
Any path by which work content leaves the local machine, such as an external notebook mirror (`--backend nlm`), a rented GPU (`scene colab --live`), or a remote ComfyUI host. Egress is opt-in.
