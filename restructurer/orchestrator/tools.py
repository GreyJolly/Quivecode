from __future__ import annotations
import subprocess
from pathlib import Path
from .paths import safe_path

MAX_FILE_BYTES = 200_000
MAX_GREP_HITS = 200

TOOLS = [
    # === Read/Explore Tools (results used as short-term memory) ===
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
    # === Documentation Editing Tools (results contain success/error) ===
    {
        "name": "write_docs",
        "description": "Write or overwrite a complete Markdown file under docs/. This replaces the entire file content.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Relative path under docs/, e.g. 'docs/architecture.md'"
                },
                "content": {
                    "type": "string",
                    "description": "Complete new file content in Markdown format"
                }
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "replace_docs_section",
        "description": "Replace a specific section in an existing Markdown file under docs/. Finds a section by its heading and replaces from that heading to the next heading of equal or higher level. If the section doesn't exist, it's appended to the end.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to existing docs file, e.g. 'docs/architecture.md'"
                },
                "section_heading": {
                    "type": "string",
                    "description": "The exact heading to replace, including # prefix, e.g. '## Overview' or '### Database Schema'"
                },
                "new_content": {
                    "type": "string",
                    "description": "New content to insert (without the heading line itself) in Markdown"
                }
            },
            "required": ["path", "section_heading", "new_content"],
        },
    },
    {
        "name": "append_docs",
        "description": "Append Markdown content to the end of an existing file under docs/.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to existing docs file, e.g. 'docs/architecture.md'"
                },
                "content": {
                    "type": "string",
                    "description": "Markdown content to append"
                }
            },
            "required": ["path", "content"],
        },
    },
    # === Code Change Tools (results contain success/error) ===
    {
        "name": "write_code",
        "description": "Write a new source code file or overwrite an existing one. Cannot write under docs/.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Relative path for the new file, e.g. 'src/utils.py'"
                },
                "content": {
                    "type": "string",
                    "description": "Complete file content"
                }
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "delete_code",
        "description": "Delete a source code file. Cannot delete under docs/ or directories.",
        "input_schema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Relative path to the file to delete"
                }
            },
            "required": ["path"],
        },
    },
    {
        "name": "rename_code",
        "description": "Rename/move a source code file. Neither path can be under docs/.",
        "input_schema": {
            "type": "object",
            "properties": {
                "from": {
                    "type": "string",
                    "description": "Current path of the file"
                },
                "to": {
                    "type": "string",
                    "description": "New path for the file"
                }
            },
            "required": ["from", "to"],
        },
    },
    # === Phase Control Tools ===
    {
        "name": "complete_phase",
        "description": "Mark the current phase as complete. Only call this when all phase exit criteria are fully met.",
        "input_schema": {
            "type": "object",
            "properties": {
                "summary": {
                    "type": "string",
                    "description": "Brief summary of what was accomplished in this phase"
                }
            },
            "required": ["summary"],
        },
    },
    {
        "name": "ask_question",
        "description": "Ask the human a question when blocked on something the repository cannot answer.",
        "input_schema": {
            "type": "object",
            "properties": {
                "question": {
                    "type": "string",
                    "description": "The question to ask"
                }
            },
            "required": ["question"],
        },
    },
    {
        "name": "run_command",
        "description": "Request that the human run a bash command from the root of the project folder. You'll receive the output in the next turn.",
        "input_schema": {
            "type": "object",
            "properties": {
                "commands": {
                    "type": "string",
                    "description": "Bash script to run"
                },
                "reason": {
                    "type": "string",
                    "description": "Why this command is needed"
                }
            },
            "required": ["commands", "reason"],
        },
    },
    {
        "name": "set_test_command",
        "description": "Save the shell command to run tests from the root of the project folder. After every subsequent code change, this command runs automatically and you'll see whether tests passed or failed.",
        "input_schema": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "The shell command that runs the project's tests, e.g. 'pytest' or 'npm test'"}
            },
            "required": ["command"],
        },
    },
]

# Tool categories for the runner to know how to handle results
READ_TOOLS = {"read_file", "list_dir", "grep"}
DOCS_TOOLS = {"write_docs", "replace_docs_section", "append_docs"}
CODE_TOOLS = {"write_code", "delete_code", "rename_code"}
CONTROL_TOOLS = {"complete_phase", "ask_question", "run_command", "set_test_command"}


def run_tool(name: str, args: dict, root: Path) -> str:
    try:
        if name in ("write_code", "write_docs"):
            content = args.get("content")
            if content is None:
                return "ERROR: required parameter 'content' is missing. You must provide the 'content' field with the full file contents as a string."
            if not isinstance(content, str):
                return f"ERROR: 'content' must be a string, got {type(content).__name__}"

        if name == "read_file":
            p = safe_path(root, args["path"])
            if not p.is_file():
                return f"ERROR: not a file: {args['path']}"
            if p == (root / ".qv-pipeline" / "state.json"):
                return "ERROR: Cannot read pipeline state file"
            data = p.read_bytes()
            if len(data) > MAX_FILE_BYTES:
                return f"ERROR: file too large ({len(data)} bytes, max {MAX_FILE_BYTES}). Use grep."
            try:
                return data.decode("utf-8")
            except UnicodeDecodeError:
                return "ERROR: not UTF-8 text"

        if name == "list_dir":
            p = safe_path(root, args["path"])
            if not p.is_dir():
                return f"ERROR: not a directory: {args['path']}"
            entries = [
                f"{'d' if e.is_dir() else 'f'} {e.name}"
                for e in sorted(p.iterdir())
                if not e.name.startswith(".git")
            ]
            return "\n".join(entries) or "(empty)"

        if name == "grep":
            pattern = args["pattern"]
            target = safe_path(root, args.get("path", "."))
            try:
                out = subprocess.run(
                    ["grep", "-rnF",
                     "--exclude-dir=.git", "--exclude-dir=node_modules", "--exclude-dir=.venv",
                     "--", pattern, str(target)],
                    capture_output=True, text=True, timeout=30,
                )
            except FileNotFoundError:
                return "ERROR: grep binary not available"
            lines = (out.stdout or "").splitlines()
            if len(lines) > MAX_GREP_HITS:
                lines = lines[:MAX_GREP_HITS] + [f"... truncated ({len(lines)} total)"]
            return "\n".join(lines) or "(no matches)"

        # === Documentation Tools ===
        if name == "write_docs":
            from .paths import is_under_docs
            path = args["path"]
            if not is_under_docs(root, path):
                return f"ERROR: Path must be under docs/: {path}"
            p = safe_path(root, path)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(args["content"])
            return f"SUCCESS: Written {len(args['content'])} bytes to {path}"

        if name == "replace_docs_section":
            from .paths import is_under_docs
            path = args["path"]
            if not is_under_docs(root, path):
                return f"ERROR: Path must be under docs/: {path}"

            p = safe_path(root, path)
            if not p.exists():
                return f"ERROR: File does not exist: {path}"

            content = p.read_text()
            heading = args["section_heading"]

            # Parse heading level
            level = len(heading) - len(heading.lstrip("#"))
            if level == 0:
                return f"ERROR: Invalid heading format: {heading}"

            heading_text = heading.lstrip("#").strip()
            lines = content.splitlines()

            # Find the section
            start = None
            for i, ln in enumerate(lines):
                stripped = ln.strip()
                if not stripped.startswith("#"):
                    continue
                h_level = len(stripped) - len(stripped.lstrip("#"))
                h_text = stripped.lstrip("#").strip()
                if h_text == heading_text and h_level == level:
                    start = i
                    break

            if start is None:
                # Section not found - append at end
                new_content = content.rstrip() + f"\n\n{heading}\n{args['new_content']}\n"
                p.write_text(new_content)
                return f"SUCCESS: Section '{heading}' not found, appended to end of {path}"

            # Find end of section (next heading of same or higher level)
            end = len(lines)
            for i in range(start + 1, len(lines)):
                stripped = lines[i].strip()
                if stripped.startswith("#"):
                    h_level = len(stripped) - len(stripped.lstrip("#"))
                    if h_level <= level:
                        end = i
                        break

            # Replace the section
            new_lines = (
                lines[:start] +
                [heading] +
                args["new_content"].splitlines() +
                lines[end:]
            )

            result = "\n".join(new_lines)
            if not result.strip():
                return "ERROR: Replace would result in empty file"

            p.write_text(result)
            return f"SUCCESS: Replaced section '{heading}' in {path}"

        if name == "append_docs":
            from .paths import is_under_docs
            path = args["path"]
            if not is_under_docs(root, path):
                return f"ERROR: Path must be under docs/: {path}"

            p = safe_path(root, path)
            if not p.exists():
                return f"ERROR: File does not exist: {path}"

            current = p.read_text()
            new_content = current.rstrip() + "\n\n" + args["content"] + "\n"
            p.write_text(new_content)
            return f"SUCCESS: Appended {len(args['content'])} bytes to {path}"

        # === Code Change Tools ===
        if name == "write_code":
            from .paths import is_under_docs
            path = args["path"]
            if is_under_docs(root, path):
                return f"ERROR: write_code path is under docs/: {path}"
            p = safe_path(root, path)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(args["content"])
            return f"SUCCESS: Written {len(args['content'])} bytes to {path}"

        if name == "delete_code":
            from .paths import is_under_docs
            path = args["path"]
            if is_under_docs(root, path):
                return f"ERROR: delete_code path is under docs/: {path}"
            p = safe_path(root, path)
            if not p.exists():
                return f"ERROR: File does not exist: {path}"
            if p.is_dir():
                return f"ERROR: Refusing to delete directory: {path}"
            p.unlink()
            return f"SUCCESS: Deleted {path}"

        if name == "rename_code":
            from .paths import is_under_docs
            src_rel = args["from"]
            dst_rel = args["to"]
            if is_under_docs(root, src_rel) or is_under_docs(root, dst_rel):
                return f"ERROR: rename_code involves docs/ path"
            src = safe_path(root, src_rel)
            dst = safe_path(root, dst_rel)
            if not src.exists():
                return f"ERROR: Source does not exist: {src_rel}"
            dst.parent.mkdir(parents=True, exist_ok=True)
            src.rename(dst)
            return f"SUCCESS: Renamed {src_rel} -> {dst_rel}"

        # Command tools
        if name == "set_test_command":
            test_path = root / ".qv-pipeline" / "test_command.txt"
            test_path.parent.mkdir(parents=True, exist_ok=True)
            test_path.write_text(args["command"])
            return f"SUCCESS: Test command saved. It will run automatically after every code change."

        return f"ERROR: unknown tool {name}"
    except Exception as e:
        return f"ERROR: {e}"
