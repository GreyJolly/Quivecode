from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from llms import get_client
from llms.base import LLMClient
from .applicators import apply_docs, apply_doc_patches, apply_code_changes
from .bundle import BUNDLE_MODULES, detect_and_run_bundle
from .tools import TOOLS, run_tool

PHASES = [
    ("00-intake",          "00-orchestrator.md"),
    ("01-reconnaissance",  "01-reconnaissance.md"),
    ("02-characterization","02-characterization.md"),
    ("03-stabilization",   "03-stabilization.md"),
    ("04-refactoring",     "04-refactoring.md"),
    ("05-hardening",       "05-production-hardening.md"),
    ("06-release",         "06-release-readiness.md"),
]

SYSTEM_PROMPT = """\
You are driving one phase of a vibe-code-to-production pipeline.

You have tools to explore the target repository (read_file, list_dir, grep) and
to read prior phase outputs already on disk under docs/.

## Precomputed orientation files

The bundler may have generated the following files in condensed/.
Prefer reading them over calling list_dir / read_file when they answer your question.

| File | Answers |
|---|---|
| condensed/filemap.txt | "What files exist?" — replaces list_dir chains |
| condensed/signatures.txt | "What does this module export?" — replaces opening full files for API discovery |
| condensed/deps.txt | "Who imports what?" — blast-radius analysis before refactoring |
| condensed/routes.txt | "What routes/pages exist?" (Next.js) |
| condensed/all*.txt | Full source by category — open only when signatures are insufficient |

Strategy: read filemap.txt + signatures.txt first for orientation; open full
source files only when the body is required.

## Structured output

At the end of EVERY assistant turn you must emit a single fenced json block
with this schema:

```json
{
  "docs": {"docs/relative/path.md": "full file content", ...},
  "docs_patches": [{"path": "docs/existing.md", "patch": [
    {"type": "replace_section", "section_heading": "## Overview", "content": "..."},
    {"type": "append", "content": "\\n## New Section\\n..."}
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

Channels:
- `docs`: Markdown phase artifacts. Paths MUST be under `docs/`.
- `code_changes`: modifications to the target repository's source code.
  A rejected entry does not abort the turn — the orchestrator will tell you which
  entries were rejected and you should correct or drop them on the next turn.
- `questions`: ask the human only when blocked on something the repo cannot answer.
- `commands`: bash script the human will run; you receive stdout+stderr next turn.
- `done`: true only when the phase exit criteria are fully met.

Rules:
- When `done` is true, leave questions and commands empty.
- If questions OR commands are non-empty, `done` must be false.
- Write findings incrementally via `docs_patches`; only use `docs` for major rewrites.
- Do not rely on re-reading elided tool results from earlier in the phase.
"""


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
    output  = root / "docs" / ".pending_output.txt"
    pending.parent.mkdir(exist_ok=True)
    pending.write_text(commands)
    print(f"\n\033[1;36m[COMMANDS TO RUN]\033[0m written to {pending}")
    print(f"  bash {pending} > {output} 2>&1")
    input(f"Press ENTER once {output} contains the output...")
    if not output.exists():
        return "ERROR: output file not found"
    return output.read_text()[-50_000:]


def confirm_gate(phase: str) -> bool:
    while True:
        ans = input(f"\n\033[1;32m[GATE]\033[0m Approve phase '{phase}'? [y/n] ").strip().lower()
        if ans in ("y", "n"):
            return ans == "y"


# ---------- Response parsing ----------

def extract_structured(text: str) -> dict | None:
    blocks = re.findall(r"```json\s*(.*?)```", text, re.DOTALL)
    if not blocks:
        return None
    try:
        return json.loads(blocks[-1])
    except json.JSONDecodeError:
        return None


# ---------- Transcript compaction ----------

def compact_transcript(transcript: list[dict], keep_last_n: int) -> list[dict]:
    tool_idxs = [
        i for i, m in enumerate(transcript)
        if m["role"] == "assistant"
        and isinstance(m["content"], list)
        and any(b.get("type") == "tool_use" for b in m["content"])
    ]
    if len(tool_idxs) <= keep_last_n:
        return transcript

    protected = set(tool_idxs[-keep_last_n:])
    protected |= {i + 1 for i in protected}

    out: list[dict] = []
    for i, m in enumerate(transcript):
        if i in protected or not isinstance(m["content"], list):
            out.append(m)
            continue
        new_content, touched = [], False
        for b in m["content"]:
            if b.get("type") == "tool_result":
                size = len(b.get("content", "")) if isinstance(b.get("content"), str) else len(str(b.get("content", "")))
                new_content.append({"type": "tool_result", "tool_use_id": b["tool_use_id"], "content": f"[elided: {size} bytes]"})
                touched = True
            else:
                new_content.append(b)
        out.append({"role": m["role"], "content": new_content} if touched else m)
    return out


# ---------- Phase loop ----------

def _build_initial_message(
    phase_name: str, instruction_file: Path, root: Path,
    completed: list[str], condensed_dir: Path,
) -> str:
    docs_dir = root / "docs"
    docs_listing = (
        "\n".join(sorted(str(p.relative_to(root)) for p in docs_dir.rglob("*.md")))
        if docs_dir.exists() else "(no docs/ dir yet)"
    ) or "(no prior docs)"

    condensed_listing = (
        "\n".join(sorted(f.name for f in condensed_dir.iterdir() if f.is_file()))
        if condensed_dir.exists() else "(not generated — run without --skip-bundle)"
    ) or "(empty)"

    return (
        f"# Phase: {phase_name}\n\n"
        f"## Completed phases\n{', '.join(completed) if completed else '(none)'}\n\n"
        f"## Precomputed orientation files (condensed/)\n{condensed_listing}\n\n"
        f"## Prior phase outputs available (use read_file)\n{docs_listing}\n\n"
        f"## Phase instructions\n{instruction_file.read_text()}\n\n"
        f"## Repository root\n"
        f"The project root is the current directory. Use list_dir with path \".\" to explore.\n"
        f"Prefer condensed/ orientation files over direct tool calls where possible.\n\n"
        f"Begin. Inspect what you need, then produce the phase artifacts per the structured output schema.\n"
    )


def run_phase(
    phase_name: str, instr_file: Path, root: Path,
    llm: LLMClient, state: State, state_path: Path,
    keep_tool_turns: int, condensed_dir: Path,
) -> None:
    print(f"\n\033[1;35m=== PHASE: {phase_name} ===\033[0m")

    if state.current_phase != phase_name or not state.transcript:
        state.current_phase = phase_name
        state.transcript = [{"role": "user", "content": _build_initial_message(
            phase_name, instr_file, root, state.completed_phases, condensed_dir
        )}]
        state.save(state_path)

    while True:
        resp = llm.chat(SYSTEM_PROMPT, compact_transcript(state.transcript, keep_tool_turns), TOOLS)

        assistant_blocks, text_parts, tool_uses = [], [], []
        for block in resp.content:
            if block.type == "text":
                assistant_blocks.append({"type": "text", "text": block.text})
                text_parts.append(block.text)
            elif block.type == "tool_use":
                assistant_blocks.append({"type": "tool_use", "id": block.id, "name": block.name, "input": block.input})
                tool_uses.append(block)
        state.transcript.append({"role": "assistant", "content": assistant_blocks})

        full_text = "\n".join(text_parts)
        if full_text.strip():
            print(f"\n\033[0;37m{full_text}\033[0m")

        if tool_uses:
            tool_results = []
            for tu in tool_uses:
                print(f"  \033[0;34m[tool]\033[0m {tu.name}({json.dumps(tu.input)})")
                tool_results.append({"type": "tool_result", "tool_use_id": tu.id, "content": run_tool(tu.name, tu.input, root)})
            state.transcript.append({"role": "user", "content": tool_results})
            state.save(state_path)
            continue

        structured = extract_structured(full_text)
        if structured is None:
            state.transcript.append({"role": "user", "content": "No valid ```json block found. Emit the structured output block."})
            state.save(state_path)
            continue

        for rel in apply_docs(root, structured.get("docs") or {}):
            print(f"  \033[0;32m[docs]\033[0m {rel}")

        patched, patch_rej = apply_doc_patches(root, structured.get("docs_patches") or [])
        for desc in patched:
            print(f"  \033[0;32m[docs patch]\033[0m {desc}")

        applied, code_rej = apply_code_changes(root, structured.get("code_changes") or [], phase_name)
        for desc in applied:
            print(f"  \033[0;33m[code]\033[0m {desc}")

        all_rej = code_rej + patch_rej
        for rej in all_rej:
            print(f"  \033[0;31m[reject]\033[0m {rej}")

        if all_rej:
            state.transcript.append({"role": "user", "content":
                "Some entries were rejected and NOT applied:\n" + "\n".join(all_rej)
                + "\nCorrect or drop them on the next turn. Other outputs were accepted."})
            state.save(state_path)
            continue

        questions = structured.get("questions") or []
        commands  = (structured.get("commands") or "").strip()
        done      = bool(structured.get("done"))

        if commands:
            output = run_commands_via_human(commands, root)
            state.transcript.append({"role": "user", "content": f"Command output:\n```\n{output}\n```"})
            state.save(state_path)
            continue

        if questions:
            answers = [f"Q: {q}\nA: {ask_human(q)}" for q in questions]
            state.transcript.append({"role": "user", "content": "\n\n".join(answers)})
            state.save(state_path)
            continue

        if done:
            state.save(state_path)
            log_path = root / "docs" / ".code_changes.log"
            if log_path.exists():
                phase_changes = [
                    ln.split("\t", 1).rstrip()[1]
                    for ln in log_path.read_text().splitlines()
                    if ln.startswith(phase_name + "\t")
                ]
                if phase_changes:
                    print(f"\n\033[1;33m[code changes this phase: {len(phase_changes)}]\033[0m")
                    for c in phase_changes:
                        print(f"  {c}")
                    print("Review with: git status / git diff before approving.")
            if confirm_gate(phase_name):
                state.completed_phases.append(phase_name)
                state.current_phase = None
                state.transcript = []
                state.save(state_path)
                return
            feedback = ask_human("Gate rejected. What needs to change?")
            state.transcript.append({"role": "user", "content": f"Human rejected the gate. Feedback:\n{feedback}\nRevise and continue."})
            state.save(state_path)
            continue

        state.transcript.append({"role": "user", "content": "Continue working on this phase."})
        state.save(state_path)


# ---------- Entry point ----------

def main() -> None:
    ap = argparse.ArgumentParser(description="Vibe-code to production orchestrator.")
    ap.add_argument("--root",         required=True, help="Project root")
    ap.add_argument("--instructions", required=True, help="Dir containing phase instruction .md files")
    ap.add_argument("--llm",          default="claude",
                    choices=["claude", "gemini", "llmgateway", "dummy", "webchat"],
                    help="LLM backend. Use 'webchat' to relay via any browser chat UI.")
    ap.add_argument("--model",        default=None)
    ap.add_argument("--resume",       action="store_true")
    ap.add_argument("--keep-tool-turns", type=int, default=5,
                    help="Keep the last N tool-using turns verbatim; older results are elided.")
    ap.add_argument("--skip-bundle",  action="store_true", help="Skip orientation file generation.")
    ap.add_argument("--bundle-module", default=None,
                    help="Force a specific bundle module: " + ", ".join(m.name for m in BUNDLE_MODULES))
    args = ap.parse_args()

    root      = Path(args.root).resolve()
    instr_dir = Path(args.instructions).resolve()
    state_path    = root / "docs" / ".pipeline_state.json"
    condensed_dir = root / "condensed"
    state_path.parent.mkdir(exist_ok=True)

    if args.resume:
        state = State.load(state_path)
    else:
        if state_path.exists():
            if input(f"Existing state at {state_path}. Overwrite? [y/N] ").lower() != "y":
                print("Use --resume to continue.")
                sys.exit(1)
        state = State()
        state.save(state_path)  # write clean slate only after user confirms

    if not args.skip_bundle:
        detect_and_run_bundle(root, condensed_dir, force_module=args.bundle_module)

    llm = get_client(args.llm, model=args.model)

    for phase_name, instr_filename in PHASES:
        if phase_name in state.completed_phases:
            print(f"\033[0;90m[skip] {phase_name} already complete\033[0m")
            continue
        instr_file = instr_dir / instr_filename
        if not instr_file.exists():
            print(f"ERROR: missing instruction file {instr_file}")
            sys.exit(1)
        run_phase(phase_name, instr_file, root, llm, state, state_path,
                  args.keep_tool_turns, condensed_dir)

    print("\n\033[1;32mPipeline complete.\033[0m")
