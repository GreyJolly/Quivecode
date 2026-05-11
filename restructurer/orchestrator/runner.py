from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from llms import get_client
from llms.base import LLMClient
from .bundle import BUNDLE_MODULES, detect_and_run_bundle
from .tools import TOOLS, run_tool, READ_TOOLS, DOCS_TOOLS, CODE_TOOLS, CONTROL_TOOLS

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

You have tools to explore the target repository (read_file, list_dir, grep),
edit documentation (write_docs, replace_docs_section, append_docs),
modify source code (write_code, delete_code, rename_code),
and control the phase flow (ask_question, run_command, complete_phase).

## Precomputed orientation files

The bundler may have generated the following files in condensed/.
If present, prefer reading them over calling list_dir / read_file when they answer your question.

| File | Answers |
|---|---|
| condensed/filemap.txt | "What files exist?" — replaces list_dir chains |
| condensed/signatures.txt | "What does this module export?" — replaces opening full files for API discovery |
| condensed/deps.txt | "Who imports what?" — blast-radius analysis before refactoring |
| condensed/routes.txt | "What routes/pages exist?" (Next.js) |
| condensed/all*.txt | Full source by category — open only when signatures are insufficient |

## How to work

1. **Explore first**: Use read tools to understand the codebase
2. **Document incrementally**: Use docs tools to record findings as you go
3. **Make changes carefully**: Use code tools only when you're confident
4. **Ask when stuck**: Use ask_question only when blocked on information the repo can't provide
5. **Run commands sparingly**: Use run_command when you need build/test output
6. **Complete when ready**: Use complete_phase only when ALL exit criteria are met

## Documentation strategy
- Start by reading existing docs to understand what's already documented
- Use replace_docs_section to update existing sections with new findings
- Use append_docs to add new sections at the end
- Use write_docs only for major rewrites of entire files
- Write incrementally - one section at a time is better than one massive write

## Rules
- When you call complete_phase, you must NOT call any other tools in the same turn
- If you call ask_question or run_command, you should typically wait for the response before making more changes
- Always verify your code changes compile/run by checking existing patterns in the codebase
- Prefer condensed/orientation files over direct tool calls where possible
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
    pending = root / ".qv-pipeline" / "pending_commands.sh"
    output  = root / ".qv-pipeline" / "pending_output.txt"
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


# ---------- Transcript compaction ----------

def compact_transcript(transcript: list[dict], keep_last_n: int) -> list[dict]:
    """
    Compacts old portions of the transcript to save context space.

    Strategy:
    - Keep the last N tool-using turns completely verbatim
    - For older turns:
      * KEEP read tool calls and their results (this is the LLM's memory of the codebase)
      * ELIDE action tool results (docs/code edits, commands) since effects are on disk
      * KEEP the text/thinking portions of assistant messages
    - Never elide control tool exchanges (ask_question, complete_phase)
    """
    # Find indices of assistant messages that contain tool_use blocks
    tool_turns = [
        i for i, m in enumerate(transcript)
        if m["role"] == "assistant"
        and isinstance(m["content"], list)
        and any(b.get("type") == "tool_use" for b in m["content"])
    ]

    if len(tool_turns) <= keep_last_n:
        return transcript

    # Protected: the last N tool turns and their results
    protected = set()
    for idx in tool_turns[-keep_last_n:]:
        protected.add(idx)
        # Also protect the following tool_result message
        if idx + 1 < len(transcript) and transcript[idx + 1]["role"] == "user":
            protected.add(idx + 1)

    out: list[dict] = []
    for i, m in enumerate(transcript):
        if i in protected:
            # Keep recent turns completely verbatim
            out.append(m)
            continue

        if m["role"] == "assistant" and isinstance(m["content"], list):
            # Check if this contains tool_use blocks
            tool_uses = [b for b in m["content"] if b.get("type") == "tool_use"]
            if not tool_uses:
                # Text-only assistant message - keep it
                out.append(m)
                continue

            # Separate tool_uses into reads and actions
            read_tools = []
            action_tools = []
            for tu in tool_uses:
                if tu.get("name") in READ_TOOLS:
                    read_tools.append(tu)
                else:
                    action_tools.append(tu)

            if not action_tools:
                # All reads - keep the full message with all tool_use blocks
                out.append(m)
            elif not read_tools:
                # All actions, no reads - keep the tool_use blocks but they'll
                # get elided results in the following user message
                out.append(m)
            else:
                # Mixed: keep read tool_use blocks, keep action tool_use blocks
                # (results handled in the following user message)
                out.append(m)

        elif m["role"] == "user" and isinstance(m["content"], list):
            # Tool results message - corresponds to previous assistant's tool_use
            # Check the previous assistant message to know which tools these results are for
            if i - 1 in protected:
                out.append(m)
                continue

            prev_assistant = transcript[i - 1] if i > 0 else None
            action_tool_ids = set()
            if prev_assistant and isinstance(prev_assistant.get("content"), list):
                for b in prev_assistant["content"]:
                    if b.get("type") == "tool_use" and b.get("name") not in READ_TOOLS:
                        action_tool_ids.add(b.get("id"))

            new_results = []
            for result in m["content"]:
                if result.get("tool_use_id") in action_tool_ids:
                    # Elide action tool results
                    action_name = "unknown"
                    if prev_assistant:
                        for b in prev_assistant["content"]:
                            if b.get("id") == result.get("tool_use_id"):
                                action_name = b.get("name", "unknown")
                                break
                    size = len(result.get("content", "")) if isinstance(result.get("content"), str) else len(str(result.get("content", "")))
                    new_results.append({
                        "type": "tool_result",
                        "tool_use_id": result["tool_use_id"],
                        "content": f"[elided: {size} bytes from {action_name} - already applied]"
                    })
                else:
                    # Keep read tool results verbatim - this is the LLM's memory!
                    new_results.append(result)

            if new_results:
                out.append({"role": "user", "content": new_results})
            # If all results were elided, skip this message entirely
        else:
            # Simple text messages - keep them
            out.append(m)

    return out


# ---------- Phase loop ----------

def _build_initial_message(
    phase_name: str, instruction_file: Path, root: Path,
    completed: list[str], condensed_dir: Path,
) -> str:
    docs_dir = root / ".qv-pipeline" / "docs"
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
        f"Begin. Inspect what you need, then produce the phase artifacts incrementally using the available tools.\n"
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

        if not tool_uses:
            # No tools called - ask LLM to use tools
            state.transcript.append({"role": "user", "content": "Please use the available tools to make progress on this phase. Explore the repository, document findings, or mark the phase complete if ready."})
            state.save(state_path)
            continue

        # Process tool calls
        tool_results = []
        phase_complete = False

        for tu in tool_uses:
            tool_name = tu.name
            tool_input = tu.input

            if tool_name in READ_TOOLS:
                print(f"  \033[0;34m[read]\033[0m {tool_name}({json.dumps(tool_input)})")
                result = run_tool(tool_name, tool_input, root)
                # Auto-run tests if configured
                test_cmd_path = root / ".qv-pipeline" / "test_command.txt"
                if test_cmd_path.exists():
                    try:
                        test_cmd = test_cmd_path.read_text().strip()
                        proc = subprocess.run(
                            test_cmd, shell=True, capture_output=True, text=True,
                            timeout=120, cwd=str(root)
                        )
                        if proc.returncode == 0:
                            result += "\n\n Tests passed."
                        else:
                            stderr_tail = (proc.stderr or proc.stdout)[-2000:]
                            result += f"\n\n Tests failed (exit {proc.returncode}):\n{stderr_tail}"
                    except subprocess.TimeoutExpired:
                        result += "\n\n Tests timed out (>60s)."
                    except Exception as e:
                        result += f"\n\n Could not run tests: {e}"
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": tu.id,
                    "content": result
                })

            elif tool_name in DOCS_TOOLS:
                print(f"  \033[0;32m[docs]\033[0m {tool_name}({json.dumps(tool_input)})")
                result = run_tool(tool_name, tool_input, root)
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": tu.id,
                    "content": result
                })

            elif tool_name in CODE_TOOLS:
                print(f"  \033[0;33m[code]\033[0m {tool_name}({json.dumps(tool_input)})")
                result = run_tool(tool_name, tool_input, root)
                # Log code changes
                log_path = root / ".qv-pipeline" / "code_changes.log"
                log_path.parent.mkdir(exist_ok=True)
                desc = f"{tool_name} {tool_input.get('path', tool_input.get('from', '?'))}"
                with log_path.open("a") as f:
                    f.write(f"{phase_name}\t{desc}\n")
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": tu.id,
                    "content": result
                })

            elif tool_name == "complete_phase":
                print(f"  \033[0;35m[control]\033[0m complete_phase({json.dumps(tool_input)})")
                phase_complete = True
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": tu.id,
                    "content": f"Phase completion requested with summary: {tool_input.get('summary', 'No summary provided')}"
                })

            elif tool_name == "ask_question":
                print(f"  \033[1;33m[ask]\033[0m {tool_input.get('question', 'No question')}")
                answer = ask_human(tool_input["question"])
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": tu.id,
                    "content": f"Human response: {answer}"
                })

            elif tool_name == "run_command":
                commands = tool_input["commands"]
                reason = tool_input.get("reason", "No reason provided")
                print(f"  \033[1;36m[command]\033[0m {reason}")
                output = run_commands_via_human(commands, root)
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": tu.id,
                    "content": f"Command output:\n```\n{output}\n```"
                })

            else:
                result = run_tool(tool_name, tool_input, root)
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": tu.id,
                    "content": result
                })

        state.transcript.append({"role": "user", "content": tool_results})
        state.save(state_path)

        if phase_complete:
            # Gate check
            state.save(state_path)
            log_path = root / ".qv-pipeline" / "code_changes.log"
            if log_path.exists():
                phase_changes = [
                    ln.split("\t", 1)[1].strip()
                    for ln in log_path.read_text().splitlines()
                    if ln.startswith(phase_name + "\t")
                ]
                if phase_changes:
                    print(f"\n\033[1;33m[code changes this phase: {len(phase_changes)}]\033[0m")
                    for c in phase_changes:
                        print(f"  {c}")
                    print("Review with: git status / git diff before approving.")

            if confirm_gate(phase_name):
                if phase_name in ("03-stabilization", "04-refactoring", "05-production-hardening"):
                    if not args.skip_bundle:
                        print(f"[pipeline] rebundling orientation files after {phase_name}...")
                        detect_and_run_bundle(root, condensed_dir)
                state.completed_phases.append(phase_name)
                state.current_phase = None
                state.transcript = []
                state.save(state_path)
                return
            else:
                feedback = ask_human("Gate rejected. What needs to change?")
                state.transcript.append({
                    "role": "user",
                    "content": f"Gate rejected. Human feedback:\n{feedback}\n\nPlease continue working on this phase and address the feedback."
                })
                state.save(state_path)
                continue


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
                    help="Keep the last N tool-using turns verbatim; older action results are elided.")
    ap.add_argument("--skip-bundle",  action="store_true", help="Skip orientation file generation.")
    ap.add_argument("--bundle-module", default=None,
                    help="Force a specific bundle module: " + ", ".join(m.name for m in BUNDLE_MODULES))
    args = ap.parse_args()

    root      = Path(args.root).resolve()
    instr_dir = Path(args.instructions).resolve()
    state_path    = root / ".qv-pipeline" / "state.json"
    condensed_dir = root / ".qv-pipeline" / "condensed"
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
