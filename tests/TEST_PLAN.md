# Complete evaluation plan for Knowledge-Based Systems

This document distinguishes **executable tests** from **experiments needing independent ground truth or missing baseline implementations**. “Present in a folder” does not mean “scientifically evaluated.”

## Offline (implemented)

- Unit: Pydantic semantic-map schema, hierarchical serialization, edit operations, deterministic metric compiler, configuration.
- Integration: incremental graph/session, history and chunking, object placement, nested visualizer.
- Regression: Phase 2, 2.3 and 2.4 tests; atomic commit and rollback; original 9-turn case; region-scope protection; room/object constraints.
- Robustness: negative dimensions, off-grid geometry, duplicate entities, nonadjacent passages, rejected transaction preservation.
- Scenario audits: check 3/5/8/15/30/60/120 region synthetic grids and measure validator execution times.
- Trace diagnostics: completeness, sequential turn indices, rejected-state invariance, no-op accept flags, reproducibility checksums, timings.
- Annotation: CSV for adjudicated instruction fidelity, preservation, requested vs actual map modifications.
- Paired B0/B1 policy replay, only if captured post-layout candidates exist.

## Live experimental suites (runnable; results not provided)

- M1: 5 turns; M2: 8 turns; M3: 16 turns; M4: 11 turns.
- Two targeted pilots: M3/M4, 27 turns per repetition.
- Full: 40 turns; heavy: 120 turns with three repetitions.
- 9-turn, 8–9 room, 16–17 object stress script.
- Optional model changes via `--model`; actual active configuration must be checked in metadata.
- Repeated corrections after invalid room/object moves and failed passage insertion should be reviewed manually.

## Still required before defensible publication claims

1. Independent ground-truth edit intent/map for every scenario turn; ideally double-label and resolve disagreements.
2. True independent full conversational baselines: direct LLM, LLM+history, LLM+structured memory, plus full Mapper. These are **not implemented** by this consolidation; baseline runner fails until commands are registered.
3. Genuine ablations disabling memory, history, deterministic validation/atomicity at system level, with comparable model budget and matched inputs.
4. Quantified instruction fulfillment, scope preservation, rejection correctness, recovery success, deferred clarification rate, latency distribution (mean, median, P95), variability across models and seeds.
5. Robustness and generalization with novel paraphrases, unrelated distractors, long dialogues, ambiguous corrections, nested-region manipulations, multiple objects and conflict chains.
6. Scaling with actual LLM calls as map complexity grows (not just synthetic geometric validation).
7. Traceable hardware/software/model snapshots, model weights/version, context length, temperature, token/cost measurements and protocol registration.
8. Statistical uncertainty (per independent scenario and model), no pseudo-replication of identical deterministic outputs.
9. Negative-result reporting, including false accepts and regressions, without deleting unfavorable trials.

No automatically generated annotation is a verified ground truth. An `accept` decision is **not** a substitute for checking requested changes. Move/replace all results to versioned experiment folders with manifests and never overwrite them.
