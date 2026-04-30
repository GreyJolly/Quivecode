from __future__ import annotations
import subprocess
from pathlib import Path
from .paths import safe_path

MAX_FILE_BYTES = 200_000
MAX_GREP_HITS  = 200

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


def run_tool(name: str, args: dict, root: Path) -> str:
    try:
        if name == "read_file":
            p = safe_path(root, args["path"])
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

        return f"ERROR: unknown tool {name}"
    except Exception as e:
        return f"ERROR: {e}"
