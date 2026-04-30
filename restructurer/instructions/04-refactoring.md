# Refactoring and Domain Encoding

## Purpose
Improve structure and express the domain clearly while preserving verified behavior.

## Inputs Required
- `docs/01-recon.md`
- `docs/01-risks.md`
- `docs/02-scenarios.md`
- `docs/02-mutation-report.md`
- `docs/03-stabilization-plan.md`
- `docs/03-change-log.md`
- `condensed/signatures.txt` — audit current naming and exports before proposing renames.
- `condensed/deps.txt` — assess blast radius before any structural move.

## Mindset
Name things, group things, simplify things. Each refactor is small and reviewable. Characterization runs after every change group. Any change that alters observable behavior is a separate, explicitly-approved decision — not a refactor.

Splitting a module into multiple files is a common refactor here: emit `write` entries for each new file AND a `delete` entry for the original, in the same turn. Moving a file is a `rename`.

## Investigation and Changes
1. Identify the core domain entities, value objects, invariants, and policies that the recon hinted at but the code does not name.
2. Group related logic into use cases / services with explicit inputs, outputs, and dependencies.
3. Replace implicit rules (magic numbers, scattered conditionals) with named types, constants, or policy objects.
4. Simplify complex branching and consolidate duplicated logic where it's safe.
5. Add unit tests for any newly extracted pure logic — the characterization suite covers behavior at the boundary, but extracted units deserve direct tests too.
6. Run characterization after each change group. Revert anything that breaks it.
7. If a refactor surfaces a behavior change you believe is correct, stop and document it as a decision — do not slip it in.

## Required Markdown Outputs
- `docs/04-domain.md` — the domain model: entities, value objects, invariants, policies, terminology, and the use cases that operate on them (with inputs, outputs, dependencies). This is the file someone reads to understand "what does this system actually model?".
- `docs/04-decisions.md` — refactoring decision log: each significant choice (why this extraction, why this name, what was rejected), any intentional behavior changes flagged for human approval, verification result for each change group, and the running list of remaining refactor work that was deferred. This file replaces what would otherwise be a separate backlog, decision log, and verification report.

## Exit Criteria
- Core domain is named and visible in code, not buried in conditionals.
- Characterization still passes.
- Any intentional behavior change is in `04-decisions.md` with an explicit human approval marker.
- Newly extracted pure logic has direct unit tests.

## Anti-patterns to avoid
- Refactoring areas the recon did not flag as risky or confusing — wasted churn.
- Renaming for taste rather than clarity.
- Extracting abstractions for hypothetical future needs.

## Next Step
Use the refactored structure as the basis for Production Hardening.
