#!/usr/bin/env python3
"""Vibe-code to production pipeline orchestrator.

Drives an LLM through the 7 phases defined in the instruction files,
using a tool-use loop so the model can read the repo on demand.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

from llms import get_client
from llms.base import LLMClient

# ---------- Phase definitions ----------

PHASES = [
    ("00-intake",          "00-orchestrator.md"),
    ("01-reconnaissance",  "01-reconnaissance.md"),
    ("02-characterization","02-characterization.md"),
    ("03-stabilization",   "03-stabilization.md"),
    ("04-refactoring",     "04-refactoring.md"),
    ("05-hardening",       "05-production-hardening.md"),
    ("06-release",         "release-readiness.md"),
]

SYSTEM_PROMPT = """You are driving one phase of a vibe-code-to-production pipeline.

You have tools to explore the target repository (read_file, list_dir, grep) and
to read prior phase outputs already on disk under docs/.

At the end of EVERY assistant turn you must emit a single fenced json block
with this schema:

```json
{
  "files": {"docs/relative/path.md": "full file content", ...},
  "questions": ["question for the human", ...],
  "commands": "bash script to run, or empty string",
  "done": false
}
```

Rules:
- `files`: markdown artifacts to write this turn. Paths relative to project root.
- `questions`: ask the human only when blocked on information you cannot get from the repo.
- `commands`: if you need tests/scanners/etc. run, put a bash script here. The human will
  execute it and you will receive stdout+stderr on the next turn. Leave empty otherwise.
- `done`: true only when the phase's exit criteria are fully met and all required
  Markdown outputs for this phase have been written.
- You may take multiple turns. Use tools freely to inspect the repo before writing.
- When `done` is true, still include any final `files` and leave questions/commands empty.
- If questions OR commands are non-empty, `done` must be false.
"""

# ---------- Tools exposed to the LLM ----------

TOOLS = [
    {
        "name": "read_file",
        "description": "Read a UTF-8 text file from the project root.",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
    },
    {
        "name": "list_dir",
        "description": "List entries in a directory relative to project root (non-recursive).",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
    },
    {
        "name": "grep",
        "description": "Recursive fixed-string search. Returns matching lines with file:lineno.",
        "input_schema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string"},
                "path": {"type": "string", "default": "."},
            },
            "required": ["pattern"],
        },
    },
]

MAX_FILE_BYTES = 200_000
MAX_GREP_HITS = 200

def _safe_path(root: Path, rel: str) -> Path:
    p = (root / rel).resolve()
    root_resolved = root.resolve()
    if p != root_resolved and root_resolved not in p.parents:
        raise ValueError(f"path escapes project root: {rel}")
    return p

def run_tool(name: str, args: dict, root: Path) -> str:
    try:
        if name == "read_file":
            p = _safe_path(root, args["path"])
            if not p.is_file():
                return f"ERROR: not a file: {args['path']}"
            data = p.read_bytes()
            if len(data) > MAX_FILE_BYTES:
                return f"ERROR: file too large ({len(data)} bytes, max {MAX_FILE_BYTES}). Use grep."
            try:
                return data.decode("utf-8")
            except UnicodeDecodeError:
                return "ERROR: not UTF-8 text"
        if name == "list_dir":
            p = _safe_path(root, args["path"])
            if not p.is_dir():
                return f"ERROR: not a directory: {args['path']}"
            entries = []
            for e in sorted(p.iterdir()):
                if e.name.startswith(".git"):
                    continue
                entries.append(f"{'d' if e.is_dir() else 'f'} {e.name}")
            return "\n".join(entries) or "(empty)"
        if name == "grep":
            import subprocess
            pattern = args["pattern"]
            target = _safe_path(root, args.get("path", "."))
            try:
                out = subprocess.run(
                    ["grep", "-rnF", "--exclude-dir=.git", "--exclude-dir=node_modules",
                     "--exclude-dir=.venv", "--", pattern, str(target)],
                    capture_output=True, text=True, timeout=30,
                )
            except FileNotFoundError:
                return "ERROR: grep binary not available"
            lines = (out.stdout or "").splitlines()
            if len(lines) > MAX_GREP_HITS:
                lines = lines[:MAX_GREP_HITS] + [f"... truncated ({len(lines)} total)"]
            return "\n".join(lines) or "(no matches)"
        return f"ERROR: unknown tool {name}"
    except Exception as e:
        return f"ERROR: {e}"

# ---------- State ----------

@dataclass
class State:
    completed_phases: list[str] = field(default_factory=list)
    current_phase: str | None = None
    transcript: list[dict] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> "State":
        if path.exists():
            return cls(**json.loads(path.read_text()))
        return cls()

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(self.__dict__, indent=2))

# ---------- Human I/O ----------

def ask_human(prompt: str) -> str:
    print(f"\n\033[1;33m[HUMAN INPUT]\033[0m {prompt}")
    print("End input with a line containing only 'EOF':")
    lines = []
    while True:
        line = input()
        if line.strip() == "EOF":
            break
        lines.append(line)
    return "\n".join(lines)

def run_commands_via_human(commands: str, root: Path) -> str:
    pending = root / "docs" / ".pending_commands.sh"
    output = root / "docs" / ".pending_output.txt"
    pending.parent.mkdir(exist_ok=True)
    pending.write_text(commands)
    print(f"\n\033[1;36m[COMMANDS TO RUN]\033[0m written to {pending}")
    print(f"Run it and capture output, e.g.:")
    print(f"  bash {pending} > {output} 2>&1")
    input(f"Press ENTER once {output} contains the output...")
    if not output.exists():
        return "ERROR: output file not found"
    return output.read_text()[-50_000:]

def confirm_gate(phase: str) -> bool:
    while True:
        ans = input(f"\n\033[1;32m[GATE]\033[0m Approve phase '{phase}'? [y/n/r=review] ").strip().lower()
        if ans == "y":
            return True
        if ans == "n":
            return False
        if ans == "r":
            print("Review docs/ outputs for this phase, then re-answer.")

# ---------- Response parsing ----------

def extract_structured(text: str) -> dict | None:
    import re
    blocks = re.findall(r"```json\s*(.*?)```", text, re.DOTALL)
    if not blocks:
        return None
    try:
        return json.loads(blocks[-1])
    except json.JSONDecodeError:
        return None

# ---------- Phase loop ----------

def build_initial_user_message(phase_name: str, instruction_file: Path, root: Path,
                                completed: list[str]) -> str:
    instructions = instruction_file.read_text()
    docs_dir = root / "docs"
    if docs_dir.exists():
        docs_listing = "\n".join(sorted(
            str(p.relative_to(root)) for p in docs_dir.rglob("*.md")
        )) or "(no prior docs)"
    else:
        docs_listing = "(no docs/ dir yet)"

    return f"""# Phase: {phase_name}

## Completed phases
{', '.join(completed) if completed else '(none)'}

## Prior phase outputs available (use read_file)
{docs_listing}

## Phase instructions
{instructions}

## Repository root
The project root is the current directory. Use list_dir with path "." to explore.

Begin. Inspect what you need, then produce the phase artifacts per the structured output schema.
"""

def run_phase(phase_name: str, instr_file: Path, root: Path,
              llm: LLMClient, state: State, state_path: Path) -> None:
    print(f"\n\033[1;35m=== PHASE: {phase_name} ===\033[0m")

    if state.current_phase != phase_name or not state.transcript:
        state.current_phase = phase_name
        state.transcript = [{
            "role": "user",
            "content": build_initial_user_message(
                phase_name, instr_file, root, state.completed_phases),
        }]
        state.save(state_path)

    while True:
        resp = llm.chat(SYSTEM_PROMPT, state.transcript, TOOLS)

        assistant_blocks = []
        text_parts = []
        tool_uses = []
        for block in resp.content:
            if block.type == "text":
                assistant_blocks.append({"type": "text", "text": block.text})
                text_parts.append(block.text)
            elif block.type == "tool_use":
                assistant_blocks.append({
                    "type": "tool_use", "id": block.id,
                    "name": block.name, "input": block.input,
                })
                tool_uses.append(block)
        state.transcript.append({"role": "assistant", "content": assistant_blocks})

        full_text = "\n".join(text_parts)
        if full_text.strip():
            print(f"\n\033[0;37m{full_text}\033[0m")

        if tool_uses:
            tool_results = []
            for tu in tool_uses:
                print(f"  \033[0;34m[tool]\033[0m {tu.name}({json.dumps(tu.input)})")
                result = run_tool(tu.name, tu.input, root)
                tool_results.append({
                    "type": "tool_result", "tool_use_id": tu.id, "content": result,
                })
            state.transcript.append({"role": "user", "content": tool_results})
            state.save(state_path)
            continue

        structured = extract_structured(full_text)
        if structured is None:
            state.transcript.append({"role": "user", "content":
                "No valid ```json block found. Emit the structured output block."})
            state.save(state_path)
            continue

        for rel, content in (structured.get("files") or {}).items():
            out = _safe_path(root, rel)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(content)
            print(f"  \033[0;32m[wrote]\033[0m {rel}")

        questions = structured.get("questions") or []
        commands = (structured.get("commands") or "").strip()
        done = bool(structured.get("done"))

        if commands:
            output = run_commands_via_human(commands, root)
            state.transcript.append({"role": "user", "content":
                f"Command output:\n```\n{output}\n```"})
            state.save(state_path)
            continue

        if questions:
            answers = []
            for q in questions:
                a = ask_human(q)
                answers.append(f"Q: {q}\nA: {a}")
            state.transcript.append({"role": "user", "content": "\n\n".join(answers)})
            state.save(state_path)
            continue

        if done:
            state.save(state_path)
            if confirm_gate(phase_name):
                state.completed_phases.append(phase_name)
                state.current_phase = None
                state.transcript = []
                state.save(state_path)
                return
            feedback = ask_human("Gate rejected. What needs to change?")
            state.transcript.append({"role": "user", "content":
                f"Human rejected the gate. Feedback:\n{feedback}\nRevise and continue."})
            state.save(state_path)
            continue

        state.transcript.append({"role": "user", "content":
            "Continue working on this phase."})
        state.save(state_path)

# ---------- Main ----------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True, help="Project root")
    ap.add_argument("--instructions", required=True, help="Dir containing phase instruction .md files")
    ap.add_argument("--llm", default="claude", help="LLM client: claude | dummy")
    ap.add_argument("--model", default=None, help="Model name (client-specific)")
    ap.add_argument("--resume", action="store_true")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    instr_dir = Path(args.instructions).resolve()
    state_path = root / "docs" / ".pipeline_state.json"
    state_path.parent.mkdir(exist_ok=True)

    state = State.load(state_path) if args.resume else State()
    if not args.resume and state_path.exists():
        if input(f"Existing state at {state_path}. Overwrite? [y/N] ").lower() != "y":
            print("Use --resume to continue.")


            sys.exit(1)
        state = State()
        state.save(state_path)

    llm = get_client(args.llm, model=args.model)

    for phase_name, instr_filename in PHASES:
        if phase_name in state.completed_phases:
            print(f"\033[0;90m[skip] {phase_name} already complete\033[0m")
            continue
        instr_file = instr_dir / instr_filename
        if not instr_file.exists():
            print(f"ERROR: missing instruction file {instr_file}")
            sys.exit(1)
        run_phase(phase_name, instr_file, root, llm, state, state_path)

    print("\n\033[1;32mPipeline complete.\033[0m")

if __name__ == "__main__":
    main()
