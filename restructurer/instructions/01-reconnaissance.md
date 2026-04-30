# Reconnaissance

## Purpose
Map the codebase as a black box. Answer: what does it do, what does it touch, what breaks in production.

## Inputs
- `docs/00-project-brief.md`
- `condensed/filemap.txt` — file tree; use before calling `list_dir`.
- `condensed/signatures.txt` — exported declarations; use before opening full files.
- `condensed/deps.txt` — import graph; use for integration boundary analysis.
- `condensed/routes.txt` — pages/routes manifest (Next.js projects).
- `condensed/all*.txt` — full source by category; open only when signatures are insufficient.
- Repo configs, env samples.

## Investigation
1. Entry points: routes, jobs, scripts, startup, handlers, schedules.
2. Data flow input → persistence → output for main paths.
3. External integrations: DBs, APIs, queues, files, auth, env vars. Direction and ownership (owned / shared / unknown).
4. I/O behavior and side effects for main flows. State-dependent behavior, edge cases.
5. Implicit business logic, magic numbers, conditionals that encode domain rules.
6. Failure modes (observed and likely), error handling, missing validation, silent failures, observability gaps.
7. Security and data integrity concerns.
8. **Test stack**: framework in use (or closest idiomatic choice if none), runner command, test file convention/patterns, any existing tests. If no framework is in use, pick the idiomatic one for the language/stack and justify in one line.

## Outputs
- `docs/01-recon.md`: system map — what it is, subsystems, entry points, data stores, integrations, main flows, domain terms and constants, observability gaps. Must include a **Test Stack** section with: framework, runner command, file patterns, existing test locations.
- `docs/01-risks.md`: risks — each with severity (P0/P1/P2), likelihood, why, target phase. Include observed and conjectured. End with open questions that block characterization.

## Exit Criteria
- A new engineer could find any behavior from these files.
- Every P0/P1 risk has a target phase.
- Test stack is explicit enough that phase 02 can write and run tests without guessing.
- Open questions blocking characterization are listed.

## Anti-patterns
- Calling `list_dir` or `read_file` for files already covered by `condensed/`.
- Listing every file. Inventory the system, not the tree.
- Restating the README.
- "No tests exist" as a risk — that's the point of this workflow.

## Next
Feed both files into Characterization.
