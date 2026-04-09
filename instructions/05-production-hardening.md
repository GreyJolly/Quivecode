# Production Hardening

## Purpose
Prepare the codebase for first deployment by addressing security, reliability, configuration, data, and operational gaps.

## Inputs Required
- `docs/01-risks.md`
- `docs/02-scenarios.md`
- `docs/03-stabilization-plan.md`
- `docs/04-domain.md`
- `docs/04-decisions.md`

## Mindset
This phase fixes the things that would actually hurt in production. Use the recon risk register as the agenda — do not invent new concerns. Every fix runs against characterization.

Code changes in this phase go through the `code_changes` channel. Doc artifacts go through the `docs` channel.

## Investigation and Changes
1. **Security and correctness**: review input handling, validation, auth/authz, secrets exposure, sensitive data paths, injection surfaces. Standardize error handling, retry, and timeout behavior. Fix every P0 from `01-risks.md`.
2. **Config and secrets**: enumerate every required config value and secret, define how each is supplied per environment, flag anything currently hardcoded or unsafe.
3. **Data and migrations**: persistence concerns, schema or file format changes needed, migration steps, recovery approach, consistency concerns.
4. **Operations**: minimum health checks, log fields, metrics, alerts, and runbook gaps needed for first deployment. Define resource limits and known performance bottlenecks.

## Required Markdown Outputs
- `docs/05-security.md` — security review: risks found (severity, mitigation, residual risk), input validation policy, error-handling and retry policy, required approvals. The three things that are genuinely distinct security concerns get sections here, not separate files.
- `docs/05-config.md` — config and secrets: required values, where each comes from per environment, secret handling rules, anything currently unsafe. Brief and concrete — this becomes part of the runbook.
- `docs/05-operations.md` — data/migrations, performance assumptions and resource limits, minimum health checks, log fields, metrics, alerts, and any remaining blockers to launch. One file because these are all "what does the system need from its environment".

## Exit Criteria
- Every P0 risk from `01-risks.md` is resolved or has an explicit accepted-risk note signed off by the human.
- Config and secrets are not hardcoded.
- Data migration path is defined if needed.
- Minimum operational signals exist.
- Characterization still passes.

## Anti-patterns to avoid
- Generic security advice not tied to a specific risk in this codebase.
- Adding observability that duplicates what stabilization already added.
- Deferring P0 items with vague "to be addressed later" notes.

## Next Step
Use the hardened system and remaining accepted risks to prepare Release Readiness.
