# Release Readiness

## Purpose
Package the final codebase, documentation, checks, and operational notes needed for a first production release.

## Inputs Required
- All prior phase outputs.
- Current codebase.
- Build, test, and deploy commands.
- Any organizational release requirements.

## Mindset
This phase produces the artifacts an operator needs on day one and the checklist that lets a human say go or no-go. No new code changes — anything that needs changing kicks back to an earlier phase.

## Investigation
1. Re-read all approved phase outputs and confirm the final code matches them.
2. Verify the build, test, and quality pipeline runs end to end and is reproducible.
3. Define start, stop, health-check, and recovery procedures for the first deployment.
4. Identify any unresolved blockers and any known limitations the operator needs to know about.
5. Produce the final go/no-go checklist.

## Required Markdown Outputs
- `docs/06-release-checklist.md` — the single decision document: release scope, build artifact, deployment assumptions, every required approval (from each prior phase gate), every required test/lint/security/performance check with pass/fail criteria, remaining accepted risks, and the explicit go/no-go line for human signoff. This file replaces what would otherwise be a separate release plan and readiness checklist.
- `docs/06-runbook.md` — operator-facing: how to start, stop, check health, what the common failure modes look like, and how to recover from each. Concrete commands, not prose.
- `docs/06-architecture.md` — final architecture summary: components, key dependencies, operational assumptions, known limitations. One page if possible. This is what someone reads six months from now to remember how it fits together.

## Exit Criteria
- Release checklist is complete and every item is checked or explicitly waived.
- Runbook is written in concrete commands a human could execute.
- Architecture summary matches the actual code.
- Human has signed the go/no-go line.

## Anti-patterns to avoid
- A runbook full of "investigate the issue and resolve it" — write the actual commands.
- An architecture doc that describes the aspirational system rather than the shipped one.
- Approving the checklist with open P0 items.

## Next Step
Proceed only after human approval.
