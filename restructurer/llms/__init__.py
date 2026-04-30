"""LLM client registry."""
from .base import LLMClient

def get_client(name: str, model: str | None = None) -> LLMClient:
    name = name.lower()
    if name == "claude":
        from .claude import ClaudeClient
        return ClaudeClient(model=model or "claude-opus-4-5")
    if name == "gemini":
        from .gemini import GeminiClient
        return GeminiClient(model=model or "gemini-2.5-flash")
    if name == "llmgateway":
        from .llmgateway import LLMGatewayClient
        return LLMGatewayClient(model=model or "zai/glm-4.7-flash")
    if name == "dummy":
        from .dummy import DummyClient
        return DummyClient()
    if name == "webchat":
        from .webchat import WebChatClient
        return WebChatClient(model=model or "webchat")
    raise ValueError(f"unknown LLM client: {name}")
