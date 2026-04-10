"""Google Gemini implementation of LLMClient.

The orchestrator's transcript format is Anthropic-shaped: assistant turns contain
`tool_use` blocks with IDs, user turns contain `tool_result` blocks referencing
those IDs. Gemini's format is different: conversation is a list of Content
objects with `function_call` and `function_response` parts, correlated by name
rather than by ID. This client translates between the two formats on each call.

We disable automatic function calling so we run the tool loop ourselves, and
return a Response object shaped like ClaudeClient's so the orchestrator does
not need to know which backend it's talking to.
"""
from __future__ import annotations

import uuid
from .base import LLMClient, Response, TextBlock, ToolUseBlock


class GeminiClient(LLMClient):
    def __init__(self, model: str = "gemini-2.5-flash-lite"):
        from google import genai
        self.genai = genai
        from google.genai import types
        self.types = types
        # Picks up GEMINI_API_KEY or GOOGLE_API_KEY from env.
        self.client = genai.Client()
        self.model = model

    # ---------- Tool schema translation ----------

    def _translate_tools(self, tools: list[dict]):
        """Anthropic-style tool declarations -> Gemini Tool(function_declarations=...)."""
        decls = []
        for t in tools:
            decls.append(self.types.FunctionDeclaration(
                name=t["name"],
                description=t.get("description", ""),
                parameters_json_schema=t["input_schema"],
            ))
        return [self.types.Tool(function_declarations=decls)]

    # ---------- Message translation ----------

    def _translate_messages(self, messages: list[dict]):
        """Anthropic-style messages -> list[types.Content].

        Handles:
        - plain string content
        - lists of assistant blocks (text / tool_use)
        - lists of user blocks (tool_result)
        """
        T = self.types
        out: list = []
        # Map tool_use_id -> function name, so we can label function_responses.
        id_to_name: dict[str, str] = {}

        for msg in messages:
            role = "user" if msg["role"] == "user" else "model"
            content = msg["content"]

            if isinstance(content, str):
                out.append(T.Content(role=role, parts=[T.Part(text=content)]))
                continue

            parts = []
            for block in content:
                btype = block.get("type")
                if btype == "text":
                    parts.append(T.Part(text=block["text"]))
                elif btype == "tool_use":
                    id_to_name[block["id"]] = block["name"]
                    parts.append(T.Part(function_call=T.FunctionCall(
                        name=block["name"], args=block.get("input") or {},
                    )))
                elif btype == "tool_result":
                    tu_id = block["tool_use_id"]
                    name = id_to_name.get(tu_id, "unknown_tool")
                    result = block.get("content", "")
                    if not isinstance(result, str):
                        result = str(result)
                    parts.append(T.Part.from_function_response(
                        name=name, response={"result": result},
                    ))
                # Silently skip unknown block types.
            if parts:
                out.append(T.Content(role=role, parts=parts))
        return out

    # ---------- Response translation ----------

    def _translate_response(self, resp) -> Response:
        """Gemini response -> Response(content=[TextBlock|ToolUseBlock, ...])."""
        blocks = []
        candidates = getattr(resp, "candidates", None) or []
        if not candidates:
            return Response(content=[TextBlock(text="")])
        content = getattr(candidates[0], "content", None)
        if content is None or not getattr(content, "parts", None):
            return Response(content=[TextBlock(text=getattr(resp, "text", "") or "")])

        for part in content.parts:
            # Text part
            text = getattr(part, "text", None)
            if text:
                blocks.append(TextBlock(text=text))
                continue
            # Function call part
            fc = getattr(part, "function_call", None)
            if fc is not None and getattr(fc, "name", None):
                args = dict(fc.args) if fc.args else {}
                blocks.append(ToolUseBlock(
                    id=f"gemini_{uuid.uuid4().hex[:12]}",
                    name=fc.name,
                    input=args,
                ))
                continue
            # Other part types (thoughts, etc.) are ignored.

        if not blocks:
            blocks = [TextBlock(text="")]
        return Response(content=blocks)

    # ---------- Main entry ----------

    # HTTP status codes worth retrying on. 503 = UNAVAILABLE (overloaded),
    # 429 = RESOURCE_EXHAUSTED (rate limit), 500/504 = transient server errors.
    _RETRY_CODES = {429, 500, 503, 504}
    _AUTO_RETRIES = 4
    _BASE_DELAY = 4.0  # seconds; doubles each retry

    def chat(self, system, messages, tools):
        import time
        from google.genai import errors as gerrors
        T = self.types
        gemini_contents = self._translate_messages(messages)
        gemini_tools = self._translate_tools(tools)
        config = T.GenerateContentConfig(
            system_instruction=system,
            tools=gemini_tools,
            automatic_function_calling=T.AutomaticFunctionCallingConfig(disable=True),
        )

        attempt = 0
        while True:
            try:
                resp = self.client.models.generate_content(
                    model=self.model,
                    contents=gemini_contents,
                    config=config,
                )
                return self._translate_response(resp)
            except gerrors.APIError as e:
                code = getattr(e, "code", None) or getattr(e, "status_code", None)
                if code not in self._RETRY_CODES:
                    raise
                attempt += 1
                if attempt <= self._AUTO_RETRIES:
                    delay = self._BASE_DELAY * (2 ** (attempt - 1))
                    print(f"\n\033[0;33m[gemini] transient error {code}: "
                          f"{getattr(e, 'message', str(e))[:120]}\033[0m")
                    print(f"\033[0;33m[gemini] auto-retry {attempt}/"
                          f"{self._AUTO_RETRIES} in {delay:.0f}s...\033[0m")
                    time.sleep(delay)
                    continue
                # Out of automatic retries. Ask the human.
                print(f"\n\033[1;31m[gemini] {self._AUTO_RETRIES} automatic retries "
                      f"exhausted. Last error: {code} {getattr(e, 'message', str(e))[:200]}\033[0m")
                while True:
                    ans = input("Retry? [r=retry now / w=wait 60s then retry / "
                                "a=abort phase] ").strip().lower()
                    if ans == "r":
                        break
                    if ans == "w":
                        time.sleep(60)
                        break
                    if ans == "a":
                        raise
                # Reset the auto-retry counter so the human can keep nudging it.
                attempt = 0
