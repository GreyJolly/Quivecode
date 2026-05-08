"""Dummy LLM client for testing the orchestrator without API access.

Covers every orchestrator path:
  - Tool loop (turn 1)
  - Writing docs & doc patches
  - Code changes: write / delete / rename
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
    "00-intake":           ["docs/00-project-brief.md", "docs/00-phase-status.md"],
    "01-reconnaissance":   ["docs/01-recon.md", "docs/01-risks.md"],
    "02-characterization": [
        "docs/02-test-strategy.md", "docs/02-scenarios.md", "docs/02-mutation-report.md",
    ],
    "03-stabilization":    ["docs/03-stabilization-plan.md", "docs/03-change-log.md"],
    "04-refactoring":      ["docs/04-domain.md", "docs/04-decisions.md"],
    "05-hardening":        ["docs/05-security.md", "docs/05-config.md", "docs/05-operations.md"],
    "06-release":          [
        "docs/06-release-checklist.md", "docs/06-runbook.md", "docs/06-architecture.md",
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

    def chat(self, system, messages, tools):
        phase = self._detect_phase(messages)
        turn = self._turns.get(phase, 0) + 1
        self._turns[phase] = turn

        last = self._last_user_text(messages)

        # Turn 1: tool call
        if turn == 1:
            return Response(content=[
                TextBlock(text=f"[dummy] starting phase {phase}, listing root."),
                ToolUseBlock(
                    id=f"tu_{uuid.uuid4().hex[:8]}",
                    name="list_dir",
                    input={"path": "."},
                ),
            ])

        empty_done = {
            "docs": {},
            "docs_patches": [],
            "code_changes": [],
            "questions": [],
            "commands": "",
            "done": True,
        }

        # Follow‑ups: command output or question answer → done
        if "Command output:" in last or last.startswith("Q:"):
            return Response(content=[TextBlock(
                text=f"[dummy] follow‑up for {phase}, marking done.\n\n"
                     f"```json\n{json.dumps(empty_done, indent=2)}\n```"
            )])

        # Gate rejection → re‑emit done
        if "Human rejected the gate" in last:
            return Response(content=[TextBlock(
                text=f"[dummy] revised {phase}.\n\n"
                     f"```json\n{json.dumps(empty_done, indent=2)}\n```"
            )])

        # Code rejection → retry without code_changes
        if "rejected and NOT applied" in last:
            return Response(content=[TextBlock(
                text=f"[dummy] dropping rejected changes for {phase}.\n\n"
                     f"```json\n{json.dumps(empty_done, indent=2)}\n```"
            )])

        # --- Main turn (turn 2) ---
        docs = {
            path: f"# {path}\n\nPlaceholder for phase `{phase}`.\n"
            for path in PHASE_OUTPUTS.get(phase, [f"docs/{phase}-output.md"])
        }
        docs_patches = []
        code_changes = []
        questions = []
        commands = ""
        done = True

        if phase == "01-reconnaissance":
            questions = ["[dummy] What is the primary deployment target?"]
            done = False
        elif phase == "02-characterization":
            commands = "echo '[dummy] pretend test suite'\necho 'ALL TESTS PASSED'"
            done = False
        elif phase == "03-stabilization":
            # Exercise doc patches: add a section to the phase plan
            docs_patches = [
                {
                    "path": "docs/03-stabilization-plan.md",
                    "patch": [
                        {"type": "append", "content": "\n\n## Dummy Patch\n\nThis was appended by DummyClient."}
                    ],
                }
            ]
        elif phase == "04-refactoring":
            # Write a new file → will be rejected because it's under docs/ ?
            # Actually, reject happens if path is under docs/. Let's write a normal file that gets accepted.
            code_changes = [
                {"action": "write", "path": "src/dummy_refactor_note.py",
                 "content": "# created by DummyClient\n"},
            ]
        elif phase == "05-hardening":
            code_changes = [
                {"action": "write", "path": "dummy_temp.txt", "content": "temp"},
                {"action": "rename", "from": "dummy_temp.txt", "to": "dummy_renamed.txt"},
                {"action": "delete", "path": "dummy_renamed.txt"},
            ]
        elif phase == "06-release":
            # All done quickly
            pass

        payload = {
            "docs": docs,
            "docs_patches": docs_patches,
            "code_changes": code_changes,
            "questions": questions,
            "commands": commands,
            "done": done,
        }
        return Response(content=[TextBlock(
            text=f"[dummy] phase {phase} turn {turn}.\n\n"
                 f"```json\n{json.dumps(payload, indent=2)}\n```"
        )])
