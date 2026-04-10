"""LLM Gateway (llmgateway.io) implementation via the openai SDK.
Set LLM_GATEWAY_API_KEY in the environment. Default model should be a free
tool-capable one — query the /v1/models endpoint to pick.
"""
from __future__ import annotations
import os, time
from .base import LLMClient, Response, TextBlock, ToolUseBlock

class LLMGatewayClient(LLMClient):
    _RETRY_CODES = {429, 500, 502, 503, 504}
    _AUTO_RETRIES = 4
    _BASE_DELAY = 4.0

    def __init__(self, model: str = "zai/glm-4.7-flash"):
        from openai import OpenAI
        self.client = OpenAI(
            api_key=os.environ["LLM_GATEWAY_API_KEY"],
            base_url="https://api.llmgateway.io/v1",
        )
        self.model = model

    def _translate_messages(self, messages):
        # Anthropic shape -> OpenAI chat.completions shape
        out = []
        for m in messages:
            role, content = m["role"], m["content"]
            if isinstance(content, str):
                out.append({"role": role, "content": content}); continue
            if role == "assistant":
                text_parts, tool_calls = [], []
                for b in content:
                    if b["type"] == "text": text_parts.append(b["text"])
                    elif b["type"] == "tool_use":
                        tool_calls.append({
                            "id": b["id"], "type": "function",
                            "function": {"name": b["name"],
                                         "arguments": __import__("json").dumps(b.get("input") or {})},
                        })
                msg = {"role": "assistant", "content": "\n".join(text_parts) or None}
                if tool_calls: msg["tool_calls"] = tool_calls
                out.append(msg)
            else:  # user -> tool_result blocks become separate 'tool' role messages
                for b in content:
                    if b["type"] == "tool_result":
                        out.append({"role": "tool", "tool_call_id": b["tool_use_id"],
                                    "content": str(b.get("content", ""))})
        return out

    def _translate_tools(self, tools):
        return [{"type": "function", "function": {
            "name": t["name"], "description": t.get("description", ""),
            "parameters": t["input_schema"],
        }} for t in tools]

    def _translate_response(self, resp):
        msg = resp.choices[0].message
        blocks = []
        if msg.content: blocks.append(TextBlock(text=msg.content))
        for tc in (msg.tool_calls or []):
            import json
            blocks.append(ToolUseBlock(id=tc.id, name=tc.function.name,
                                       input=json.loads(tc.function.arguments or "{}")))
        return Response(content=blocks or [TextBlock(text="")])

    def chat(self, system, messages, tools):
        from openai import APIStatusError
        msgs = [{"role": "system", "content": system}] + self._translate_messages(messages)
        attempt = 0
        while True:
            try:
                resp = self.client.chat.completions.create(
                    model=self.model, messages=msgs,
                    tools=self._translate_tools(tools) if tools else None,
                )
                return self._translate_response(resp)
            except APIStatusError as e:
                if e.status_code not in self._RETRY_CODES: raise
                attempt += 1
                if attempt <= self._AUTO_RETRIES:
                    time.sleep(self._BASE_DELAY * (2 ** (attempt - 1))); continue
                # same human-prompt fallback as GeminiClient
                raise
