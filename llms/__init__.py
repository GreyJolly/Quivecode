"""LLM client registry."""
from .base import LLMClient


def get_client(name: str, model: str | None = None) -> LLMClient:
    name = name.lower()
    if name == "claude":
        from .claude import ClaudeClient
        return ClaudeClient(model=model or "claude-opus-4-5")
    if name == "dummy":
        from .dummy import DummyClient
        return DummyClient()
    raise ValueError(f"unknown LLM client: {name}")
