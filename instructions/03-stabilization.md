# Stabilization

## Purpose
Make the code easier to test and change without altering behavior. Every change in this phase must be verified against the characterization suite from phase 02.

## Inputs Required
- `docs/01-recon.md`
- `docs/01-risks.md`
- `docs/02-test-strategy.md`
- `docs/02-scenarios.md`
- `docs/02-mutation-report.md`

## Mindset
Small, behavior-preserving changes only. After each meaningful change, the characterization suite must still pass. If it doesn't, revert and try a smaller step. The change log is the load-bearing artifact of this phase — it is what lets you and the human trust that nothing slipped.

Code changes in this phase go through the `code_changes` channel (`write`, `delete`, `rename`). Every accepted change is logged and shown to the human at the gate. Doc artifacts go through the `docs` channel as usual.

## Investigation and Changes
1. Identify hardcoded dependencies and side-effecting calls embedded in business logic.
2. Extract injectable interfaces or parameters at the boundaries identified in recon. Add adapters where needed.
3. Separate orchestration from pure logic where the seam is obvious. Do not over-extract.
4. Break circular dependencies if any were flagged in recon.
5. Add or standardize structured logging at entry points and at integration boundaries. Logging changes must not alter control flow.
6. Re-run the characterization suite after each change group. If it fails, revert that group.

## Required Markdown Outputs
- `docs/03-stabilization-plan.md` — what will be changed, what will explicitly *not* be changed, the order of edits, the verification strategy, the observability additions (log fields, metrics, sensitive-data rules). Brief — this is a plan, not a design doc.
- `docs/03-change-log.md` — append-only log of every change group: what was changed, why, files touched, characterization result, any behavior risk. This file grows over the phase and is the primary review artifact at the gate.

## Exit Criteria
- Hardcoded dependencies at the boundaries flagged in recon are now injectable.
- Pure logic is isolated where the seam was obvious.
- Characterization suite still passes (run it again immediately before declaring done).
- Change log accounts for every modification.

## Anti-patterns to avoid
- "Cleanup" changes that drift outside the stated plan.
- Adding logging that alters timing, ordering, or exception flow.
- Batching many changes between test runs — when something breaks, you won't know which change caused it.

## Next Step
Use the stabilized seams as the basis for Refactoring.
