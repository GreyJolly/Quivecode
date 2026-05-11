# Characterization Testing

## Purpose
Lock in current behavior as a regression baseline. This is the safety net every later phase depends on.

## Inputs
- `docs/01-recon.md` (must contain a Test Stack section — framework, runner command, file patterns)
- `docs/01-risks.md`
- `condensed/signatures.txt` — locate relevant exports before opening full source files.
- `condensed/deps.txt` — identify mock boundaries from the import graph.

## Prerequisite
Read the Test Stack section of `docs/01-recon.md` first. If framework, runner command, or file patterns are missing or unclear, emit a single `questions` entry asking the human for them before writing any tests. Do not guess.

## Test Command
Once the test runner command is confirmed, call `set_test_command` with the exact shell command. After this, every code change will automatically run tests and report pass/fail. This applies to the current phase and all later phases.

## Core danger
A characterization suite that always passes against the current code is worthless. It must fail when behavior changes. The phase is not done until that's proven.

## Loop
1. From `01-risks.md`, pick highest-risk behaviors first.
2. Write test files via `code_changes` (write action), using the framework and path patterns from recon.
3. The suite runs automatically after each code change. Review the pass/fail feedback. Iterate: fix tests until they pass against current code (not against desired behavior). If you need to run tests manually for any reason, use `run_command`.
4. Cover happy path, edge cases, errors, state-dependent cases. Add concurrency/replay tests where recon flagged ordering or idempotency concerns.
5. Use golden-master / approval snapshots for large or structured outputs.
6. Mock external dependencies at the boundaries recon identified. Keep tests deterministic.
7. If current behavior is wrong but must not change yet, pin it as a known defect with a test that asserts the wrong behavior. Document in `02-scenarios.md`.

## Mutation check (mandatory)
After the suite is green:
1. Pick ≥5 behaviors, weighted toward highest-risk.
2. For each, propose one small mutation that should break it (flip a boolean, swap operator, drop early return, swap args, return constant).
3. Emit the mutations as a shell script via `commands`. The human applies each, runs the suite, reverts, reports results.
4. Every mutation must cause ≥1 test to fail. If one doesn't, add/strengthen tests and re-run that mutation.
5. Record all mutations, catching tests, and any tests added to catch missed mutations.

## Outputs
- `docs/02-test-strategy.md`: levels, harness, what's mocked where, determinism strategy, fixture layout. Brief.
- `docs/02-scenarios.md`: scenario catalog — name, input, expected output/side effects, why, which risk it covers. Also lists known defects (defect, why preserved, pinning test, must-fix-later flag).
- `docs/02-mutation-report.md`: mutations tried, tests that caught them, tests added, final pass/fail. Phase cannot be approved until every mutation is caught.

## Exit Criteria
- Suite passes against current code.
- Every mutation in `02-mutation-report.md` is caught.
- Known defects documented and pinned.
- Human approved baselines and mutation report.

## Anti-patterns
- Asserting implementation details (which functions were called) vs observable behavior.
- Snapshot tests accepted without reading the snapshot.
- "Tests pass" without the mutation check.

## Next
Feed approved baselines and mutation report into Stabilization.
