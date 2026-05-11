"""Claude implementation of LLMClient."""
from __future__ import annotations
from .base import LLMClient


class ClaudeClient(LLMClient):
    def __init__(self, model: str):
        import anthropic
        self.client = anthropic.Anthropic()
        self.model = model

    def chat(self, system, messages, tools):
        return self.client.messages.create(
            model=self.model,
            max_tokens=16384,
            system=system,
            tools=tools,
            messages=messages,
        )
