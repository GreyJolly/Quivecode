"""Web-chat passthrough implementation of LLMClient.

Instead of calling an API, this client:
  1. Renders the full prompt (system + messages + tool schema) as a
     copy-pasteable block for the user to paste into any web chat UI.
  2. Waits for the user to paste the assistant reply back into the terminal.
  3. Parses the reply into the standard Response / TextBlock / ToolUseBlock
     types so the orchestrator can process it identically to any other client.

Tool-use is handled via a text convention: the assistant is instructed to
emit tool calls inside a fenced block with a specific JSON schema, which
this client parses back into ToolUseBlock objects.
"""
from __future__ import annotations

import json
import sys
import textwrap
import uuid
from typing import Any

from .base import LLMClient, Response, TextBlock, ToolUseBlock


# ── Formatting helpers ────────────────────────────────────────────────────────

_DIVIDER = "=" * 72


def _fmt_tool_schema(tools: list[dict]) -> str:
    if not tools:
        return "(no tools available)"
    lines = []
    for t in tools:
        name = t.get("name", "?")
        desc = t.get("description", "")
        props = t.get("input_schema", {}).get("properties", {})
        required = t.get("input_schema", {}).get("required", [])
        param_lines = []
        for k, v in props.items():
            req = " (required)" if k in required else ""
            param_lines.append(f"    - {k}: {v.get('type','any')}{req} — {v.get('description','')}")
        lines.append(f"  • {name}: {desc}")
        lines.extend(param_lines)
    return "\n".join(lines)


def _fmt_messages(messages: list[dict]) -> str:
    parts = []
    for msg in messages:
        role = msg.get("role", "?").upper()
        content = msg.get("content", "")
        if isinstance(content, list):
            block_parts = []
            for blk in content:
                if isinstance(blk, dict):
                    btype = blk.get("type", "")
                    if btype == "text":
                        block_parts.append(blk.get("text", ""))
                    elif btype == "tool_use":
                        block_parts.append(
                            f"[TOOL CALL: {blk['name']}]\n"
                            + json.dumps(blk.get("input", {}), indent=2)
                        )
                    elif btype == "tool_result":
                        content_val = blk.get("content", "")
                        if isinstance(content_val, list):
                            content_val = "\n".join(
                                b.get("text", "") for b in content_val if isinstance(b, dict)
                            )
                        block_parts.append(f"[TOOL RESULT for {blk.get('tool_use_id','?')}]\n{content_val}")
                    else:
                        block_parts.append(str(blk))
                else:
                    block_parts.append(str(blk))
            content = "\n".join(block_parts)
        parts.append(f"--- {role} ---\n{content}")
    return "\n\n".join(parts)


# ── Parsing helpers ───────────────────────────────────────────────────────────

_TOOL_FENCE_START = "```tool_calls"
_TOOL_FENCE_END   = "```"


def _parse_response(raw: str) -> Response:
    """
    Parse raw assistant text into a Response.

    Tool calls are expected in one or more fenced blocks like:

        ```tool_calls
        [
          {"name": "read_file", "input": {"path": "src/main.py"}}
        ]
        ```

    Everything outside those blocks becomes TextBlock(s).
    """
    blocks: list[Any] = []
    remainder = raw

    while _TOOL_FENCE_START in remainder:
        pre, _, rest = remainder.partition(_TOOL_FENCE_START)
        fence_content, _, remainder = rest.partition(_TOOL_FENCE_END)

        if pre.strip():
            blocks.append(TextBlock(text=pre.strip()))

        try:
            calls = json.loads(fence_content.strip())
            if not isinstance(calls, list):
                calls = [calls]
            for call in calls:
                blocks.append(
                    ToolUseBlock(
                        id=f"wc_{uuid.uuid4().hex[:8]}",
                        name=call["name"],
                        input=call.get("input", {}),
                    )
                )
        except (json.JSONDecodeError, KeyError) as exc:
            blocks.append(TextBlock(text=f"[webchat: failed to parse tool block: {exc}]\n{fence_content}"))

    if remainder.strip():
        blocks.append(TextBlock(text=remainder.strip()))

    if not blocks:
        blocks.append(TextBlock(text=""))

    return Response(content=blocks)


# ── WebChatClient ─────────────────────────────────────────────────────────────

_INSTRUCTIONS = textwrap.dedent("""\
    ┌─────────────────────────────────────────────────────────────────────────┐
    │  WEB CHAT PASSTHROUGH — instructions for the assistant                  │
    └─────────────────────────────────────────────────────────────────────────┘

    You are operating as part of an automated pipeline.  The orchestrator
    cannot call you directly, so a human is relaying messages.

    TOOL CALLS
    ──────────
    When you need to call a tool, emit a fenced block using the marker
    ```tool_calls  (exactly, no trailing spaces) and close it with ```.
    Put a JSON array inside — one object per call:

        ```tool_calls
        [
          {"name": "list_dir", "input": {"path": "src"}},
          {"name": "read_file", "input": {"path": "src/main.py"}}
        ]
        ```

    You may mix text and tool-call blocks freely in one reply.
    The human will run the tools and paste the results back as your next message.

    STRUCTURED JSON OUTPUT
    ──────────────────────
    At the end of every assistant turn that is NOT only tool calls, emit the
    fenced ```json ... ``` block required by the pipeline (see system prompt).
    Do NOT omit it — the orchestrator depends on it.

    COPY-PASTE FIDELITY
    ───────────────────
    The human will copy your ENTIRE reply verbatim.  Do not add pleasantries,
    summaries, or markdown outside of what the pipeline expects.
""")


class WebChatClient(LLMClient):
    """Relay LLM calls through a human-operated web chat interface."""

    def __init__(self, model: str = "webchat"):
        self.model = model
        self._turn = 0

    def chat(self, system: str, messages: list[dict], tools: list[dict]) -> Response:
        self._turn += 1
        self._print_prompt(system, messages, tools)
        raw = self._read_response()
        return _parse_response(raw)

    def _print_prompt(self, system: str, messages: list[dict], tools: list[dict]) -> None:
        out = sys.stdout

        out.write("\n")
        out.write(_DIVIDER + "\n")
        out.write(f"  WEB CHAT TURN {self._turn}  —  paste the block below into your LLM chat\n")
        out.write(_DIVIDER + "\n\n")

        if self._turn == 1:
            out.write(_INSTRUCTIONS + "\n")
            out.write(_DIVIDER + "\n\n")

        out.write("【SYSTEM PROMPT — paste this first if your chat supports a system field,\n")
        out.write(" otherwise include it as the first USER message】\n\n")
        out.write(system + "\n\n")
        out.write(_DIVIDER + "\n\n")

        if tools:
            out.write("【AVAILABLE TOOLS】\n\n")
            out.write(_fmt_tool_schema(tools) + "\n\n")
            out.write(_DIVIDER + "\n\n")

        if messages:
            out.write("【CONVERSATION SO FAR】\n\n")
            out.write(_fmt_messages(messages) + "\n\n")
            out.write(_DIVIDER + "\n\n")

        out.write("↑ Paste the above into the web chat interface.\n")
        out.write("  The assistant should reply. Paste its FULL reply below.\n\n")
        out.flush()

    @staticmethod
    def _read_response() -> str:
        print("Paste the assistant reply, then type END on a line by itself and press Enter:")
        lines: list[str] = []
        while True:
            try:
                line = input()
            except EOFError:
                break
            if line.strip() == "END":
                break
            lines.append(line)
        return "\n".join(lines)
