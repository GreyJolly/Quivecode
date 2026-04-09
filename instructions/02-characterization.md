# Characterization Testing

## Purpose
Lock in current behavior as a regression baseline before any structural change. The output of this phase is the safety net that every later phase depends on. If the net has holes, every later phase is building on sand.

## Inputs Required
- `docs/01-recon.md`
- `docs/01-risks.md`

## The core danger
Tests written to characterize existing code tend to assert *what the code does* rather than *what would change if the code broke*. A characterization suite that always passes against the current code is worthless — it must fail when behavior changes. This phase is not done until that property has been proven, not assumed.

## Investigation and Construction
1. From `01-risks.md`, identify the highest-risk behaviors. These get tests first.
2. For each main user-facing flow and system interaction: write tests for happy path, edge cases, error cases, and state-dependent cases. Add concurrency or replay tests where the recon flagged ordering or idempotency concerns.
3. Capture outputs and side effects. Use golden-master / approval snapshots where output is large or structured.
4. Mock external dependencies at the boundary identified in recon. Keep tests deterministic.
5. Some current behaviors are wrong but must not change yet. Document them as known defects with the test pinning the wrong behavior, so future refactors do not silently "fix" them without approval.
6. Separate test fixtures and snapshots from implementation code.

## Mutation check (mandatory)
Before declaring the phase done, prove the suite actually catches regressions:

1. Pick at least 5 representative behaviors covered by the suite, weighted toward the highest-risk ones from `01-risks.md`.
2. For each, propose a small mutation to the production code that *should* break that behavior (flip a boolean, change an operator, drop an early return, swap two arguments, return a constant). Output these as a shell script the human will run.
3. The human applies each mutation, runs the suite, reverts, and reports results.
4. **Every mutation must cause at least one test to fail.** A mutation that passes the suite means the behavior is not actually pinned — add or strengthen tests until it fails, then re-run the mutation check.
5. Record which mutations were tried, which tests caught them, and any mutations that required new tests before being caught.

If you cannot run the suite yourself, output the mutation script via the `commands` channel and wait for results.

## Required Markdown Outputs
- `docs/02-test-strategy.md` — test levels, harness, what is mocked and where, determinism strategy, coverage goals, fixture layout. Brief.
- `docs/02-scenarios.md` — scenario catalog: name, input, expected output, expected side effects, why it matters, which risk from `01-risks.md` it covers. This file also lists known defects (defect, why preserved, the test that pins the current wrong behavior, whether it must be fixed later).
- `docs/02-mutation-report.md` — mutations attempted, tests that caught them, any tests added during this phase to catch a missed mutation, final pass/fail summary. The phase cannot be approved until every mutation in this report is caught.

## Exit Criteria
- Core behavior is covered by repeatable tests.
- Mutation report shows every attempted mutation was caught.
- Known defects are documented and pinned by tests.
- Human has approved the baselines and the mutation report.

## Anti-patterns to avoid
- Asserting on implementation details (which functions were called) instead of observable behavior.
- Snapshot tests that are accepted without anyone reading the snapshot.
- "Tests pass" as the only evidence — without the mutation check, this means nothing.

## Next Step
Feed approved baselines and the mutation report into Stabilization.
