# Quivecode

An LLM-driven pipeline that walks a prototype codebase through the steps needed to make it production-ready: reconnaissance, characterization testing, stabilization, refactoring, hardening, and release readiness.

The orchestrator feeds one phase instruction file at a time to an LLM, lets the model explore the target repo via tool use, collects its outputs as Markdown artifacts under `docs/`, and pauses at human gates between phases. State is persisted so runs can be stopped and resumed at any point.

## Layout

```
Quivecode/
├── interactive_restructurer.py         # orchestrator
├── requirements.txt
└── llms/
    ├── __init__.py     # get_client(name) registry
    ├── base.py         # LLMClient ABC + Response/TextBlock/ToolUseBlock
    ├── claude.py       # ClaudeClient (anthropic SDK)
    └── dummy.py        # DummyClient — runs the full pipeline with no API access
instructions/
├── 00-orchestrator.md
├── 01-reconnaissance.md
├── 02-characterization.md
├── 03-stabilization.md
├── 04-refactoring.md
├── 05-production-hardening.md
└── release-readiness.md
```

The instruction files are the "program" the orchestrator executes. Editing them changes the pipeline's behavior without touching code.

## Phases
 
| # | Phase | Outputs | Code changes | Gate |
|---|---|---|---|---|
| 0 | Intake | `00-project-brief.md`, `00-phase-status.md` | no | Scope confirmed |
| 1 | Reconnaissance | `01-recon.md`, `01-risks.md` | no | System understood, P0/P1 risks triaged |
| 2 | Characterization | `02-test-strategy.md`, `02-scenarios.md`, `02-mutation-report.md` | no | Baselines approved + mutation check passes |
| 3 | Stabilization | `03-stabilization-plan.md`, `03-change-log.md` | yes | Seams added, characterization still passes |
| 4 | Refactoring | `04-domain.md`, `04-decisions.md` | yes | Domain model approved, characterization still passes |
| 5 | Hardening | `05-security.md`, `05-config.md`, `05-operations.md` | yes | P0 security resolved or explicitly accepted |
| 6 | Release | `06-release-checklist.md`, `06-runbook.md`, `06-architecture.md` | no | Human signs go/no-go |
 
17 files total across all phases. Each phase reads the prior phase outputs before doing its own work.

## Install

```bash
pip install -r requirements.txt
```

Python 3.10+.

## Usage

Run against a target repo:

```bash
export ANTHROPIC_API_KEY=sk-...
python interactive_restructurer.py  \
    --root /path/to/target/repo \
    --instructions /path/to/instructions \
    --llm claude
```

Resume a stopped run:

```bash
python interactive_restructurer.py  --root /path/to/target/repo --instructions /path/to/instructions --resume
```

State is stored in `<root>/docs/.pipeline_state.json`. Without `--resume`, the script asks before overwriting existing state.

### Flags

| Flag | Default | Meaning |
|---|---|---|
| `--root` | required | Target repository root |
| `--instructions` | required | Directory containing the seven phase instruction `.md` files |
| `--llm` | `dummy` | LLM client name (`claude` or `dummy`) |
| `--model` | client default | Model name passed to the client |
| `--resume` | off | Continue from saved state instead of starting fresh |

How a phase runs

The orchestrator builds an initial user message containing the phase name, the list of completed phases, a listing of prior docs/*.md outputs, and the full text of the phase instruction file.
The LLM is given three tools: read_file, list_dir, and grep. It uses them to explore the target repo on demand.
Each assistant turn must end with a fenced JSON block of the form:

json   {
     "docs": {"docs/path.md": "content", ...},
     "code_changes": [
       {"action": "write", "path": "src/foo.py", "content": "..."},
       {"action": "delete", "path": "src/old.py"},
       {"action": "rename", "from": "src/a.py", "to": "src/b.py"}
     ],
     "questions": ["question for the human", ...],
     "commands": "bash script the human should run, or empty",
     "done": false
   }
docs is restricted to paths under docs/. code_changes is restricted to
paths outside docs/, and is only accepted during phases 03–05 — any entry
in a phase that doesn't permit code changes is rejected and the model is told
on the next turn. All accepted code changes are appended to
docs/.code_changes.log and summarized at the phase gate.
4. The orchestrator writes any docs, applies any permitted code_changes, asks any questions interactively, and runs any commands via the human (see below).
5. When the model emits done: true, the orchestrator summarizes code changes made during the phase (if any) and presents the gate. The human approves (y), rejects with feedback (n), or asks to review first (r). Rejection loops the model back with the feedback attached.
6. After approval, the phase is recorded as complete and the next phase starts with a fresh transcript.

## Human intervention

Three things require human intervention:

- **Questions** the model can't answer from the repo. Asked inline; type the answer and end with `EOF` on its own line.
- **Commands** the model wants run (test suites, security scanners, mutation experiments). The orchestrator writes them to `docs/.pending_commands.sh`. Run them and capture output to `docs/.pending_output.txt`:
  ```bash
  bash docs/.pending_commands.sh > docs/.pending_output.txt 2>&1
  ```
  Then press Enter in the orchestrator. The output is fed back to the model on the next turn.
- **Gate approvals** between phases. Standard `y/n/r` prompt. Rejecting forwards your feedback to the model so it can revise.

## Testing without an API key

Use the dummy client to walk the entire pipeline end-to-end:

```bash
python interactive_restructurer.py  --root /tmp/test-repo --instructions ./instructions --llm dummy
```

The dummy:

- exercises the tool loop on every phase (calls `list_dir`),
- writes placeholder content for every required artifact,
- asks one question on phase 01 (to exercise the question path),
- requests one shell command on phase 02 (to exercise the command path),
- reports `done` so you can approve or reject each gate.

This is the recommended way to validate the orchestrator after editing instruction files or adding a new LLM client.

## Adding a new LLM provider

1. Create `llms/<provider>.py` implementing `LLMClient.chat`. The return value must have a `.content` list of blocks with `.type` of `"text"` or `"tool_use"`. See `llms/base.py` for the dataclasses, and `llms/dummy.py` for a no-API reference implementation.
2. Add a branch in `llms/__init__.py:get_client`.
3. Test with `--llm <provider> --root /tmp/test-repo --instructions ./instructions`.

The orchestrator only depends on the abstract `LLMClient`; nothing else needs to change.

## Editing the pipeline

The phase instruction files are designed to be edited. Each one frames the *question* the model should answer rather than a rigid template, with explicit "anti-patterns to avoid" sections targeting common LLM failure modes (template-filling, asserting on implementation details, refactoring for taste, fabricated security advice).

If you change which files a phase produces, also update `PHASE_OUTPUTS` in `llms/dummy.py` so the dummy run still validates the new shape.

If you add or remove a phase, update the `PHASES` list at the top of `interactive_restructurer.py `.

## State file

`docs/.pipeline_state.json` contains:

```json
{
  "completed_phases": ["00-intake", "01-reconnaissance"],
  "current_phase": "02-characterization",
  "transcript": [ ... full message history of the current phase ... ]
}
```

The transcript is reset each time a phase completes, so the file stays bounded in size. Deleting the file resets the run.
