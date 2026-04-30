# Quivecode

An LLM-driven pipeline that walks a prototype codebase through the steps needed to make it production-ready: reconnaissance, characterization testing, stabilization, refactoring, hardening, and release readiness.

The orchestrator feeds one phase instruction file at a time to an LLM, lets the model explore the target repo via tool use, collects its outputs as Markdown artifacts under `docs/`, and pauses at human gates between phases. State is persisted so runs can be stopped and resumed at any point.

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
python interactive_restructurer.py \
    --root /path/to/target/repo \
    --instructions /path/to/instructions \
    --llm claude
```

Resume a stopped run:

```bash
python interactive_restructurer.py \
    --root /path/to/target/repo \
    --instructions /path/to/instructions \
    --resume
```

State is stored in `<root>/docs/.pipeline_state.json`. Without `--resume`, the script asks before overwriting existing state.

### Flags

| Flag | Default | Meaning |
|---|---|---|
| `--root` | required | Target repository root |
| `--instructions` | required | Directory containing the phase instruction `.md` files |
| `--llm` | `claude` | LLM backend: `claude`, `gemini`, `llmgateway`, `webchat`, `dummy` |
| `--model` | client default | Model name passed to the client |
| `--resume` | off | Continue from saved state instead of starting fresh |
| `--keep-tool-turns` | `5` | Number of recent tool-using turns to keep verbatim; older `tool_result` payloads are elided to save context |
| `--skip-bundle` | off | Skip precomputed orientation file generation |
| `--bundle-module` | auto-detect | Force a specific bundle module: `nextjs`, `generic-jsts`, `python` |

### How a phase runs

1. The orchestrator builds an initial user message containing the phase name, completed phases, a listing of prior `docs/*.md` outputs, condensed orientation files, and the full text of the phase instruction file.
2. The LLM is given three tools — `read_file`, `list_dir`, `grep` — and uses them to explore the target repo on demand.
3. Each assistant turn must end with a fenced JSON block:

```json
{
  "docs": {"docs/path.md": "content"},
  "docs_patches": [{"path": "docs/existing.md", "patch": [
    {"type": "replace_section", "section_heading": "## Overview", "content": "..."},
    {"type": "append", "content": "\n## New Section\n..."}
  ]}],
  "code_changes": [
    {"action": "write",  "path": "src/foo.py", "content": "..."},
    {"action": "delete", "path": "src/old.py"},
    {"action": "rename", "from": "src/a.py", "to": "src/b.py"}
  ],
  "questions": ["question for the human"],
  "commands": "bash script or empty string",
  "done": false
}
```

4. The orchestrator writes docs, applies code changes, asks questions interactively, and runs commands via the human.
5. When `done: true`, the orchestrator summarizes code changes and presents the gate. Rejection loops the model back with feedback attached.
6. After approval, the phase is recorded as complete and the next phase starts with a fresh transcript.

## Web chat mode

`--llm webchat` lets you run the pipeline through any browser-based chat UI (ChatGPT, Gemini, Claude.ai, etc.) without an API key.

On each LLM turn the orchestrator prints the full prompt — system prompt, available tools, and conversation history — formatted for copy-paste. You paste it into the web UI, copy the assistant's reply, paste it back into the terminal, and type `END` on its own line. The orchestrator parses tool calls and structured JSON from the reply and continues the pipeline identically to any other client.

The assistant is instructed to emit tool calls in a fenced block:
```[
  {"name": "read_file", "input": {"path": "src/main.py"}}
]```


```bash
python interactive_restructurer.py \
    --root /path/to/target/repo \
    --instructions /path/to/instructions \
    --llm webchat
```

## Bundle modules

Before any phase runs, the bundler precomputes orientation files into `<root>/condensed/` so the LLM can orient itself without chaining many tool calls.

| Module | Detected by | Generates |
|---|---|---|
| `nextjs` | `package.json` with `next` dependency | `filemap.txt`, `signatures.txt`, `deps.txt`, `routes.txt`, `allroutes.txt`, `allcomponents.txt`, `allhooks.txt`, `alllibs.txt`, `allstyles.txt` |
| `generic-jsts` | `package.json` or `tsconfig.json` | `filemap.txt`, `signatures.txt`, `deps.txt` |
| `python` | `*.py` files or `pyproject.toml` | `filemap.txt`, `signatures.txt`, `deps.txt` |

Use `--skip-bundle` to skip this step, or `--bundle-module <name>` to force a specific module.

## Human intervention

Three things require human intervention:

- **Questions** the model can't answer from the repo. Asked inline; type the answer and end with `EOF` on its own line.
- **Commands** the model wants run (test suites, security scanners, mutation experiments). The orchestrator writes them to `docs/.pending_commands.sh`. Run them and capture output to `docs/.pending_output.txt`:
  ```bash
  bash docs/.pending_commands.sh > docs/.pending_output.txt 2>&1
  ```
  Then press Enter in the orchestrator. The output is fed back to the model on the next turn.
- **Gate approvals** between phases. `y` to approve, `n` to reject with feedback.

## Testing without an API key

Use the dummy client to walk the entire pipeline end-to-end:

```bash
python interactive_restructurer.py \
    --root /tmp/test-repo \
    --instructions ./instructions \
    --llm dummy
```

The dummy exercises the tool loop, writes placeholder artifacts, asks one question (phase 01), requests one shell command (phase 02), and reports `done` at each gate. This is the recommended way to validate the orchestrator after editing instruction files or adding a new LLM client.

## Adding a new LLM provider

1. Create `llms/<provider>.py` implementing `LLMClient.chat`. The return value must have a `.content` list of blocks with `.type` of `"text"` or `"tool_use"`. See `llms/base.py` for the dataclasses and `llms/dummy.py` for a reference implementation.
2. Add a branch in `llms/__init__.py:get_client`.
3. Test with `--llm <provider> --root /tmp/test-repo --instructions ./instructions`.

## Adding a new bundle module

1. Create `orchestrator/bundle/<name>.py` subclassing `BundleModule` and implementing `detect` and `run`.
2. Add an instance to `BUNDLE_MODULES` in `orchestrator/bundle/__init__.py`. More specific modules go first.

## Editing the pipeline

The phase instruction files are designed to be edited. Each one frames the *question* the model should answer rather than a rigid template, with explicit "anti-patterns to avoid" sections targeting common LLM failure modes.

If you change which files a phase produces, also update `PHASE_OUTPUTS` in `llms/dummy.py`.

If you add or remove a phase, update `PHASES` in `orchestrator/runner.py`.

## State file

`docs/.pipeline_state.json` contains:

```json
{
  "completed_phases": ["00-intake", "01-reconnaissance"],
  "current_phase": "02-characterization",
  "transcript": [ "..." ]
}
```

The transcript is reset each time a phase completes, keeping the file bounded in size. Deleting the file resets the run.
