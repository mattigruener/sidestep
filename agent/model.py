"""The model wrapper: smolagents' LiteLLMModel, with strict tool use for the tools that ask for it (final_answer).

smolagents turns every tool into an OpenAI-style {"type": "function", "function": {name, description,
parameters}} built from `inputs` (smolagents.models.get_tool_json_schema), and LiteLLM's Anthropic chat
transformation (AnthropicConfig._map_tool_helper) drops a `function.strict` flag. A tool given in Anthropic's own
format ({"name", "description", "input_schema", "strict"}) is passed through as it is, so `StrictToolModel` sends
a tool with `strict = True` that way, with its full JSON schema (`tool.parameters`).

Strict must never be dropped silently:
- LiteLLM's Anthropic Messages route retries a request Claude rejects for its strict schemas without `strict`
  (litellm.llms.anthropic.common_utils: is_claude_strict_tools_rejection -> tools_without_strict ->
  warn_claude_strict_tools_dropped, used by base_llm/anthropic_messages/transformation.py and the Rust bridge's
  retried_request). `forbid_strict_fallback()` replaces tools_without_strict and warn_claude_strict_tools_dropped
  with functions that raise StrictToolsDropped, so that retry becomes an error. (The chat-completions route
  smolagents uses has no such retry today: a rejection there raises as it is.)
- `CheckedClient`, the HTTP client handed to LiteLLM, looks at every request body before it is sent and raises
  StrictToolsDropped if a strict tool is in it without `strict: true`, whatever route LiteLLM took.
Either error ends the run with status "error".
"""
from __future__ import annotations

import json

from smolagents import LiteLLMModel
from smolagents.models import get_tool_json_schema


class StrictToolsDropped(RuntimeError):
    pass


def forbid_strict_fallback():
    """Make LiteLLM's 'retry without strict' an error. Idempotent."""
    from litellm.llms.anthropic import common_utils as cu

    if getattr(cu, "_strict_forbidden", False):
        return

    def tools_without_strict(tools):
        if any(isinstance(t, dict) and t.get("strict") is True for t in tools or []):
            raise StrictToolsDropped("Claude rejected the strict tool schema and LiteLLM would retry without "
                                     "strict: refusing. Fix the schema (agent/tools/final_answer.py answer_schema).")
        return None

    def warn_claude_strict_tools_dropped(dropped_count):
        raise StrictToolsDropped(f"LiteLLM dropped strict from {dropped_count} tool(s) after a rejection.")

    cu.tools_without_strict = tools_without_strict
    cu.warn_claude_strict_tools_dropped = warn_claude_strict_tools_dropped
    cu._strict_forbidden = True


def strict_tool_json(tool):
    """A strict tool in Anthropic's format, which LiteLLM passes through unchanged."""
    return {"name": tool.name, "description": tool.description, "input_schema": tool.parameters, "strict": True}


def make_checked_client(strict_names, timeout=600.0):
    from litellm.llms.custom_httpx.http_handler import HTTPHandler

    class CheckedClient(HTTPHandler):
        """LiteLLM's HTTP client, checking each request's tools before sending it. `last_tools` keeps the tools
        of the last request as sent (for tests)."""

        def post(self, url, data=None, json=None, *args, **kwargs):  # noqa: A002 (LiteLLM's signature)
            body = json if json is not None else _loads(data)
            tools = (body or {}).get("tools")
            if tools is not None:
                self.last_tools = tools
                sent = {t.get("name"): t for t in tools if isinstance(t, dict)}
                missing = [n for n in strict_names if n in sent and sent[n].get("strict") is not True]
                if missing:
                    raise StrictToolsDropped(f"request would send {missing} without strict: true")
            return super().post(url, *args, data=data, json=json, **kwargs)

    c = CheckedClient(timeout=timeout)
    c.last_tools = None
    return c


def _loads(data):
    try:
        return json.loads(data) if isinstance(data, (str, bytes)) else data if isinstance(data, dict) else None
    except ValueError:
        return None


class StrictToolModel(LiteLLMModel):
    """LiteLLMModel that sends tools with `strict = True` as strict Anthropic tools, and refuses to let strict be
    dropped on the way (see the module docstring)."""

    def __init__(self, *args, strict_tools=("final_answer",), **kwargs):
        super().__init__(*args, **kwargs)
        forbid_strict_fallback()
        self.strict_tools = set(strict_tools)
        self.http_client = make_checked_client(self.strict_tools)

    def _prepare_completion_kwargs(self, *args, tools_to_call_from=None, **kwargs):
        out = super()._prepare_completion_kwargs(*args, tools_to_call_from=tools_to_call_from, **kwargs)
        if tools_to_call_from:
            out["tools"] = [strict_tool_json(t) if t.name in self.strict_tools and getattr(t, "strict", False)
                            else get_tool_json_schema(t) for t in tools_to_call_from]
            out["client"] = self.http_client
        return out
