# Vibe-Code to Production — Orchestrator

## Purpose
Define the execution order, required inputs, output artifacts, and human review gates for the full transformation workflow.

## Scope
This workflow is for a codebase that is not yet deployed to production. Do not assume live traffic, gradual rollout, canary releases, strangler routing, or rollback of production users.

## Required Inputs
- Repository path or codebase snapshot.
- Runtime and language stack.
- Build and test commands.
- Any known user goals or constraints.
- Any existing docs, configs, or architecture notes.

## Execution Order
1. Reconnaissance.
2. Characterization testing.
3. Stabilization.
4. Refactoring.
5. Production hardening.
6. Release readiness.

## Output Contract
Each phase must produce Markdown artifacts that are read by later phases.

### Required Shared Artifact Folder
- `docs/`

### Phase Artifact Rules
- Each phase produces a small number of Markdown files. One file per genuinely distinct decision surface — not one per topic heading.
- Each file must have a clear title, brief metadata (date, phase, status), the substantive content, and an explicit "open questions" or "next step" closer.
- Prefer fewer, denser files over many shallow ones. If two files would share more than half their content, merge them.
- Later phases must read earlier phase outputs before making changes.
- Human review is required at each gate.

## Phase Gates
- Do not proceed from Reconnaissance until the recon summary and open questions are reviewed.
- Do not proceed from Characterization until baselines are approved AND the test suite has been proven to detect regressions (mutation check).
- Do not proceed from Stabilization until seams and dependency changes are reviewed and characterization still passes.
- Do not proceed from Refactoring until the domain model is reviewed and characterization still passes.
- Do not proceed from Production Hardening until security, config, and operational decisions are reviewed.
- Do not proceed from Release Readiness until the final checklist is approved.

## Required Outputs (Phase 0 Intake)
- `docs/00-project-brief.md` — what this codebase is, stack, constraints, known goals.
- `docs/00-phase-status.md` — running status of which phases have started, completed, or been re-opened.

## Handoff Rules
- Each phase summarizes what it consumed and what it produced in its main output file.
- Every output identifies open questions and unresolved risk.
- Preserve all approved Markdown outputs for later phases.

## Human Review Checklist
- Scope is pre-deployment only.
- Phase order is correct.
- Required artifacts are present and substantive (not template-filled).
- Next-step criteria are unambiguous.
