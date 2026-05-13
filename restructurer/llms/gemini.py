from __future__ import annotations
import json
import uuid
import time
from typing import Dict, List, Optional
from .base import LLMClient, Response, TextBlock, ToolUseBlock


class GeminiClient(LLMClient):
    """Google Gemini client with tool call handling."""

    def __init__(self, model: str = "gemini-1.5-pro"):
        from google import genai
        from google.genai import types

        self.genai = genai
        self.types = types
        self.client = genai.Client()
        self.model = model

        # Track tool calls across turns for response correlation
        self._pending_tool_calls: Dict[str, str] = {}  # id -> name
        self._turn_count = 0

    def chat(self, system: str, messages: list[dict], tools: list[dict]) -> Response:
        self._turn_count += 1

        # Build Gemini contents
        contents = self._build_contents(system, messages)

        # Configure tools
        gemini_tools = None
        if tools:
            function_declarations = []
            for tool in tools:
                function_declarations.append(self.types.FunctionDeclaration(
                    name=tool["name"],
                    description=tool.get("description", ""),
                    parameters=tool["input_schema"]
                ))
            gemini_tools = [self.types.Tool(function_declarations=function_declarations)]

        # Make API call with retry
        config = self.types.GenerateContentConfig(
            tools=gemini_tools,
            automatic_function_calling=self.types.AutomaticFunctionCallingConfig(disable=True),
        )

        response = self._call_with_retry(contents, config)
        return self._convert_response(response)

    def _build_contents(self, system: str, messages: list[dict]) -> list:
        """Build Gemini Content objects from orchestrator messages."""
        contents = []

        # Add system instruction as first user message
        contents.append(self.types.Content(
            role="user",
            parts=[self.types.Part(text=f"System instruction: {system}\n\nProceed.")]
        ))

        for msg in messages:
            role = "model" if msg["role"] == "assistant" else "user"
            content = msg["content"]

            if isinstance(content, str):
                contents.append(self.types.Content(
                    role=role,
                    parts=[self.types.Part(text=content)]
                ))
            elif isinstance(content, list):
                parts = []

                for block in content:
                    if block.get("type") == "text":
                        parts.append(self.types.Part(text=block["text"]))

                    elif block.get("type") == "tool_use":
                        # Store mapping for future responses
                        tool_id = block["id"]
                        self._pending_tool_calls[tool_id] = block["name"]
                        parts.append(self.types.Part(function_call=self.types.FunctionCall(
                            name=block["name"],
                            args=block.get("input", {})
                        )))

                    elif block.get("type") == "tool_result":
                        # Gemini expects function response
                        tool_id = block["tool_use_id"]
                        tool_name = self._pending_tool_calls.get(tool_id, "unknown")
                        parts.append(self.types.Part(function_response=self.types.FunctionResponse(
                            name=tool_name,
                            response={"result": block.get("content", "")}
                        )))

                if parts:
                    contents.append(self.types.Content(role=role, parts=parts))

        return contents

    def _convert_response(self, response) -> Response:
        """Convert Gemini response to orchestrator format."""
        blocks = []

        if not response.candidates:
            return Response(content=[TextBlock(text="")])

        candidate = response.candidates[0]
        if not candidate.content or not candidate.content.parts:
            return Response(content=[TextBlock(text="")])

        for part in candidate.content.parts:
            if part.text:
                blocks.append(TextBlock(text=part.text))
            elif part.function_call:
                # Generate a unique ID for this tool call
                tool_id = f"gemini_{self._turn_count}_{uuid.uuid4().hex[:8]}"
                self._pending_tool_calls[tool_id] = part.function_call.name

                blocks.append(ToolUseBlock(
                    id=tool_id,
                    name=part.function_call.name,
                    input=dict(part.function_call.args) if part.function_call.args else {}
                ))

        return Response(content=blocks if blocks else [TextBlock(text="")])

    def _call_with_retry(self, contents: list, config) -> any:
        """Call Gemini API with retry logic."""
        max_retries = 3
        base_delay = 2

        for attempt in range(max_retries):
            try:
                return self.client.models.generate_content(
                    model=self.model,
                    contents=contents,
                    config=config,
                )
            except Exception as e:
                error_msg = str(e)

                # Check for retryable errors
                is_retryable = any([
                    "429" in error_msg,  # Rate limit
                    "500" in error_msg,  # Server error
                    "503" in error_msg,  # Service unavailable
                    "deadline" in error_msg.lower(),
                    "timeout" in error_msg.lower(),
                ])

                if not is_retryable or attempt == max_retries - 1:
                    raise

                delay = base_delay * (2 ** attempt)
                print(f"\033[0;33m[gemini] Retry {attempt + 1}/{max_retries} after {delay}s: {error_msg[:100]}\033[0m")
                time.sleep(delay)

        raise RuntimeError("Unreachable")
