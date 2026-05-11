"""Dummy LLM client for testing the orchestrator without API access.

Covers every orchestrator path:
  - Tool loop (turn 1)
  - Writing docs & doc patches
  - Code changes: write / delete / rename
  - set_test_command and auto-test feedback
  - Questions & commands
  - Handling of rejected entries (code_changes)
  - Handling of gate rejection
"""

from __future__ import annotations
import json
import re
import uuid
from .base import LLMClient, Response, TextBlock, ToolUseBlock

PHASE_OUTPUTS = {
    "00-intake":           [".qv-pipeline/docs/00-project-brief.md", ".qv-pipeline/docs/00-phase-status.md"],
    "01-reconnaissance":   [".qv-pipeline/docs/01-recon.md", ".qv-pipeline/docs/01-risks.md"],
    "02-characterization": [
        ".qv-pipeline/docs/02-test-strategy.md", ".qv-pipeline/docs/02-scenarios.md", ".qv-pipeline/docs/02-mutation-report.md",
    ],
    "03-stabilization":    [".qv-pipeline/docs/03-stabilization-plan.md", ".qv-pipeline/docs/03-change-log.md"],
    "04-refactoring":      [".qv-pipeline/docs/04-domain.md", ".qv-pipeline/docs/04-decisions.md"],
    "05-hardening":        [".qv-pipeline/docs/05-security.md", ".qv-pipeline/docs/05-config.md", ".qv-pipeline/docs/05-operations.md"],
    "06-release":          [
        ".qv-pipeline/docs/06-release-checklist.md", ".qv-pipeline/docs/06-runbook.md", ".qv-pipeline/docs/06-architecture.md",
    ],
}


class DummyClient(LLMClient):
    def __init__(self, **_):
        self._turns: dict[str, int] = {}

    @staticmethod
    def _detect_phase(messages: list[dict]) -> str:
        for m in messages:
            content = m.get("content")
            if isinstance(content, str):
                match = re.search(r"^# Phase:\s*(\S+)", content, re.MULTILINE)
                if match:
                    return match.group(1)
        return "unknown"

    @staticmethod
    def _last_user_text(messages: list[dict]) -> str:
        for m in reversed(messages):
            if m["role"] == "user" and isinstance(m["content"], str):
                return m["content"]
        return ""

    @staticmethod
    def _has_tool_result(messages: list[dict], tool_name: str) -> bool:
        """Check if a tool result for the given tool name appears in recent messages."""
        for m in reversed(messages):
            if m["role"] == "user" and isinstance(m["content"], list):
                for block in m["content"]:
                    content = block.get("content", "")
                    if isinstance(content, str) and tool_name in content:
                        return True
        return False

    def chat(self, system, messages, tools):
        phase = self._detect_phase(messages)
        turn = self._turns.get(phase, 0) + 1
        self._turns[phase] = turn

        last = self._last_user_text(messages)

        # Turn 1: always explore
        if turn == 1:
            return Response(content=[
                TextBlock(text=f"[dummy] starting phase {phase}, listing root."),
                ToolUseBlock(
                    id=f"tu_{uuid.uuid4().hex[:8]}",
                    name="list_dir",
                    input={"path": "."},
                ),
            ])

        # Phase-specific multi-turn sequences
        if phase == "01-reconnaissance":
            if turn == 2:
                return Response(content=[
                    TextBlock(text="[dummy] asking about deployment target."),
                    ToolUseBlock(
                        id=f"tu_{uuid.uuid4().hex[:8]}",
                        name="ask_question",
                        input={"question": "[dummy] What is the primary deployment target?"},
                    ),
                ])
            # turn 3: ask_question result received, now write docs and complete
            if turn == 3:
                docs = {p: f"# {p}\n\nPlaceholder for phase `{phase}`.\n" for p in PHASE_OUTPUTS.get(phase, [])}
                return Response(content=[
                    TextBlock(text=f"[dummy] writing recon docs."),
                    *[
                        ToolUseBlock(
                            id=f"tu_{uuid.uuid4().hex[:8]}",
                            name="write_docs",
                            input={"path": p, "content": c},
                        )
                        for p, c in docs.items()
                    ],
                ])
            # turn 4: docs written, complete phase
            if turn == 4:
                return Response(content=[
                    TextBlock(text="[dummy] recon complete."),
                    ToolUseBlock(
                        id=f"tu_{uuid.uuid4().hex[:8]}",
                        name="complete_phase",
                        input={"summary": "[dummy] Reconnaissance completed."},
                    ),
                ])

        elif phase == "02-characterization":
            if turn == 2:
                return Response(content=[
                    TextBlock(text="[dummy] saving test command for auto-run."),
                    ToolUseBlock(
                        id=f"tu_{uuid.uuid4().hex[:8]}",
                        name="set_test_command",
                        input={"command": "echo 'ALL TESTS PASSED'"},
                    ),
                ])
            if turn == 3:
                # Write a test file — this triggers auto-test via the test command
                return Response(content=[
                    TextBlock(text="[dummy] writing characterization test file."),
                    ToolUseBlock(
                        id=f"tu_{uuid.uuid4().hex[:8]}",
                        name="write_code",
                        input={
                            "path": "tests/test_dummy_char.py",
                            "content": "def test_dummy(): assert True\n",
                        },
                    ),
                ])
            if turn == 4:
                # Run mutation check manually
                return Response(content=[
                    TextBlock(text="[dummy] running mutation check."),
                    ToolUseBlock(
                        id=f"tu_{uuid.uuid4().hex[:8]}",
                        name="run_command",
                        input={
                            "commands": "echo '[dummy] mutation check'\necho 'ALL TESTS PASSED'",
                            "reason": "Verify mutation detection",
                        },
                    ),
                ])
            if turn == 5:
                # Write characterization docs
                docs = {p: f"# {p}\n\nPlaceholder for phase `{phase}`.\n" for p in PHASE_OUTPUTS.get(phase, [])}
                return Response(content=[
                    TextBlock(text=f"[dummy] writing characterization docs."),
                    *[
                        ToolUseBlock(
                            id=f"tu_{uuid.uuid4().hex[:8]}",
                            name="write_docs",
                            input={"path": p, "content": c},
                        )
                        for p, c in docs.items()
                    ],
                ])

        elif phase == "03-stabilization":
            if turn == 2:
                # Write plan doc
                return Response(content=[
                    TextBlock(text="[dummy] writing stabilization plan."),
                    ToolUseBlock(
                        id=f"tu_{uuid.uuid4().hex[:8]}",
                        name="write_docs",
                        input={
                            "path": ".qv-pipeline/docs/03-stabilization-plan.md",
                            "content": "# Stabilization Plan\n\nDummy plan.\n",
                        },
                    ),
                ])
            if turn == 3:
                # Append to change log and make a code change (triggers auto-test)
                return Response(content=[
                    TextBlock(text="[dummy] appending to change log and extracting seam."),
                    ToolUseBlock(
                        id=f"tu_{uuid.uuid4().hex[:8]}",
                        name="append_docs",
                        input={
                            "path": ".qv-pipeline/docs/03-change-log.md",
                            "content": "\n\n## Change Group 1\n\nExtracted dummy seam.\n",
                        },
                    ),
                    ToolUseBlock(
                        id=f"tu_{uuid.uuid4().hex[:8]}",
                        name="write_code",
                        input={
                            "path": "src/dummy_stabilize.py",
                            "content": "# stabilization seam extracted by DummyClient\n",
                        },
                    ),
                ])
            if turn == 4:
                # Patch the plan doc
                return Response(content=[
                    TextBlock(text="[dummy] patching stabilization plan with results."),
                    ToolUseBlock(
                        id=f"tu_{uuid.uuid4().hex[:8]}",
                        name="replace_docs_section",
                        input={
                            "path": ".qv-pipeline/docs/03-stabilization-plan.md",
                            "section_heading": "# Stabilization Plan",
                            "new_content": "Plan executed. Dummy seam extracted and verified.\n",
                        },
                    ),
                ])

        elif phase == "04-refactoring":
            if turn == 2:
                # Write and rename code
                return Response(content=[
                    TextBlock(text="[dummy] refactoring: write, rename, delete cycle."),
                    ToolUseBlock(
                        id=f"tu_{uuid.uuid4().hex[:8]}",
                        name="write_code",
                        input={
                            "path": "src/dummy_refactor.py",
                            "content": "# created by DummyClient\n",
                        },
                    ),
                ])
            if turn == 3:
                return Response(content=[
                    TextBlock(text="[dummy] renaming refactored module."),
                    ToolUseBlock(
                        id=f"tu_{uuid.uuid4().hex[:8]}",
                        name="rename_code",
                        input={
                            "from": "src/dummy_refactor.py",
                            "to": "src/dummy_refactored.py",
                        },
                    ),
                ])
            if turn == 4:
                return Response(content=[
                    TextBlock(text="[dummy] writing refactoring docs."),
                    ToolUseBlock(
                        id=f"tu_{uuid.uuid4().hex[:8]}",
                        name="write_docs",
                        input={
                            "path": ".qv-pipeline/docs/04-domain.md",
                            "content": "# Domain Model\n\nDummy domain.\n",
                        },
                    ),
                    ToolUseBlock(
                        id=f"tu_{uuid.uuid4().hex[:8]}",
                        name="write_docs",
                        input={
                            "path": ".qv-pipeline/docs/04-decisions.md",
                            "content": "# Decisions\n\nDummy decisions.\n",
                        },
                    ),
                ])

        elif phase == "05-hardening":
            if turn == 2:
                # Write temp, rename, delete — all three code actions
                return Response(content=[
                    TextBlock(text="[dummy] hardening: write/rename/delete code cycle."),
                    ToolUseBlock(
                        id=f"tu_{uuid.uuid4().hex[:8]}",
                        name="write_code",
                        input={
                            "path": "dummy_temp.txt",
                            "content": "temp",
                        },
                    ),
                ])
            if turn == 3:
                return Response(content=[
                    TextBlock(text="[dummy] renaming temp file."),
                    ToolUseBlock(
                        id=f"tu_{uuid.uuid4().hex[:8]}",
                        name="rename_code",
                        input={
                            "from": "dummy_temp.txt",
                            "to": "dummy_renamed.txt",
                        },
                    ),
                ])
            if turn == 4:
                return Response(content=[
                    TextBlock(text="[dummy] deleting renamed file and writing hardening docs."),
                    ToolUseBlock(
                        id=f"tu_{uuid.uuid4().hex[:8]}",
                        name="delete_code",
                        input={"path": "dummy_renamed.txt"},
                    ),
                    ToolUseBlock(
                        id=f"tu_{uuid.uuid4().hex[:8]}",
                        name="write_docs",
                        input={
                            "path": ".qv-pipeline/docs/05-security.md",
                            "content": "# Security Review\n\nDummy review.\n",
                        },
                    ),
                ])
            if turn == 5:
                return Response(content=[
                    TextBlock(text="[dummy] writing remaining hardening docs."),
                    ToolUseBlock(
                        id=f"tu_{uuid.uuid4().hex[:8]}",
                        name="write_docs",
                        input={
                            "path": ".qv-pipeline/docs/05-config.md",
                            "content": "# Config & Secrets\n\nDummy config.\n",
                        },
                    ),
                    ToolUseBlock(
                        id=f"tu_{uuid.uuid4().hex[:8]}",
                        name="write_docs",
                        input={
                            "path": ".qv-pipeline/docs/05-operations.md",
                            "content": "# Operations\n\nDummy operations.\n",
                        },
                    ),
                ])

        elif phase == "06-release":
            if turn == 2:
                docs = {p: f"# {p}\n\nPlaceholder for phase `{phase}`.\n" for p in PHASE_OUTPUTS.get(phase, [])}
                return Response(content=[
                    TextBlock(text=f"[dummy] writing release docs."),
                    *[
                        ToolUseBlock(
                            id=f"tu_{uuid.uuid4().hex[:8]}",
                            name="write_docs",
                            input={"path": p, "content": c},
                        )
                        for p, c in docs.items()
                    ],
                ])

        # Gate rejection — go back and re-complete
        if "Human rejected the gate" in last or "Gate rejected" in last:
            return Response(content=[
                TextBlock(text="[dummy] gate rejected, addressing feedback."),
                ToolUseBlock(
                    id=f"tu_{uuid.uuid4().hex[:8]}",
                    name="write_docs",
                    input={
                        "path": f".qv-pipeline/docs/{phase}-fix.txt",
                        "content": f"Addressed gate feedback for {phase}.\n",
                    },
                ),
            ])

        # Code rejection — retry without rejected changes
        if "rejected and NOT applied" in last or "REJECTED" in last:
            return Response(content=[
                TextBlock(text="[dummy] dropping rejected changes, completing phase."),
                ToolUseBlock(
                    id=f"tu_{uuid.uuid4().hex[:8]}",
                    name="complete_phase",
                    input={"summary": f"[dummy] Phase {phase} completed without rejected changes."},
                ),
            ])

        # Command output received — complete if in a phase that uses commands
        if "Command output:" in last:
            return Response(content=[
                TextBlock(text=f"[dummy] command output received for {phase}, completing."),
                ToolUseBlock(
                    id=f"tu_{uuid.uuid4().hex[:8]}",
                    name="complete_phase",
                    input={"summary": f"[dummy] Phase {phase} completed."},
                ),
            ])

        # Human answer received (ask_question response)
        if "Human response:" in last:
            return Response(content=[
                TextBlock(text=f"[dummy] human response received for {phase}, continuing."),
                ToolUseBlock(
                    id=f"tu_{uuid.uuid4().hex[:8]}",
                    name="complete_phase",
                    input={"summary": f"[dummy] Phase {phase} completed after human input."},
                ),
            ])

        # Fallthrough: complete the phase
        return Response(content=[
            TextBlock(text=f"[dummy] phase {phase} turn {turn} fallthrough, completing."),
            ToolUseBlock(
                id=f"tu_{uuid.uuid4().hex[:8]}",
                name="complete_phase",
                input={"summary": f"[dummy] Phase {phase} completed."},
            ),
        ])
