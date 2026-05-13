from __future__ import annotations
import json
import uuid
from openai import OpenAI
from .base import LLMClient, Response, TextBlock, ToolUseBlock


class OpenAIClient(LLMClient):
    """OpenAI ChatGPT client with tool support."""

    def __init__(self, model: str = "gpt-4-turbo"):
        self.client = OpenAI()
        self.model = model

    def chat(self, system: str, messages: list[dict], tools: list[dict]) -> Response:
        # Convert messages to OpenAI format
        openai_messages = [{"role": "system", "content": system}]

        for msg in messages:
            role = msg["role"]
            content = msg["content"]

            if isinstance(content, str):
                openai_messages.append({"role": role, "content": content})
            elif isinstance(content, list):
                # Convert mixed text/tool content
                text_parts = []
                tool_results = []

                for block in content:
                    if block.get("type") == "text":
                        text_parts.append(block["text"])
                    elif block.get("type") == "tool_result":
                        # OpenAI puts tool results in a separate message
                        tool_results.append({
                            "tool_call_id": block["tool_use_id"],
                            "content": block["content"]
                        })

                if text_parts:
                    openai_messages.append({
                        "role": role,
                        "content": "\n".join(text_parts)
                    })

                # Add tool result messages
                for tr in tool_results:
                    openai_messages.append({
                        "role": "tool",
                        "tool_call_id": tr["tool_call_id"],
                        "content": tr["content"]
                    })

        # Convert tools to OpenAI format
        openai_tools = None
        if tools:
            openai_tools = []
            for tool in tools:
                openai_tools.append({
                    "type": "function",
                    "function": {
                        "name": tool["name"],
                        "description": tool.get("description", ""),
                        "parameters": tool["input_schema"]
                    }
                })

        # Make API call
        response = self.client.chat.completions.create(
            model=self.model,
            messages=openai_messages,
            tools=openai_tools,
            tool_choice="auto" if openai_tools else None,
        )

        return self._convert_response(response)

    def _convert_response(self, response) -> Response:
        """Convert OpenAI response to orchestrator format."""
        message = response.choices[0].message
        blocks = []

        # Add text content if present
        if message.content:
            blocks.append(TextBlock(text=message.content))

        # Add tool calls if present
        if message.tool_calls:
            for tool_call in message.tool_calls:
                blocks.append(ToolUseBlock(
                    id=tool_call.id,
                    name=tool_call.function.name,
                    input=json.loads(tool_call.function.arguments)
                ))

        return Response(content=blocks)
