# Reconnaissance

## Purpose
Map the codebase as a black box. Answer: what does this system do, what does it touch, and what would break if it ran in production tomorrow?

## Inputs Required
- `docs/00-project-brief.md`
- Repository source code, configs, environment samples, any existing notes.

## Mindset
You are not filling in a template. You are answering two questions a new on-call engineer would ask: "what is this thing?" and "what should I be afraid of?". If a section would be filler or restate the obvious, omit it.

## Investigation
1. Find every entry point: routes, jobs, scripts, startup paths, message handlers, scheduled tasks.
2. Trace data flow from input to persistence to output for the most important paths.
3. Catalog external integrations: databases, APIs, queues, files, auth, env vars. Note direction of data flow and ownership (owned vs shared vs unknown).
4. Capture representative input/output behavior and side effects for the main flows. Note state-dependent behavior and edge cases.
5. Identify implicit business logic, hidden assumptions, magic numbers, and conditional logic that encodes domain rules.
6. Catalog observed and likely failure modes, error handling patterns, missing validation, silent failures, and observability gaps.
7. Identify security and data integrity concerns.

## Required Markdown Outputs
- `docs/01-recon.md` — system map: what it is, subsystems, entry points, data stores, integrations (with direction and ownership), main data flows, important domain terms and constants, observability gaps. Prose and small tables. No need to invent structure if a flat narrative is clearer.
- `docs/01-risks.md` — what would break in production, and what is unknown. For each risk: severity (P0/P1/P2), likelihood, why it matters, and which later phase should address it. Include both observed failure modes and conjectured ones. End with an explicit "open questions" list — anything that blocks safe testing.

## Exit Criteria
- A new engineer could read these two files and know where to look for any given behavior.
- Every P0 and P1 risk has a follow-up phase assigned.
- Open questions that block characterization are explicit.

## Anti-patterns to avoid
- Listing every file in the repo. Inventory the *system*, not the directory tree.
- Restating what the README already says without adding interpretation.
- Risks like "no tests exist" — that is the entire reason for this workflow. Be specific: which behaviors are at risk, and from what.

## Next Step
Feed both files into Characterization.
