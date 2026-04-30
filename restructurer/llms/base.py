"""LLM client abstraction.

A response object must expose:
- .content: list of blocks. Each block has .type ("text" or "tool_use").
  text blocks have .text. tool_use blocks have .id, .name, .input.
- .stop_reason: optional, unused by orchestrator.
"""
from __future__ import annotations
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass
class TextBlock:
    text: str
    type: str = "text"


@dataclass
class ToolUseBlock:
    id: str
    name: str
    input: dict
    type: str = "tool_use"


@dataclass
class Response:
    content: list
    stop_reason: str = "end_turn"


class LLMClient(ABC):
    @abstractmethod
    def chat(self, system: str, messages: list[dict], tools: list[dict]) -> Any:
        ...
