"""A scripted stand-in for the Anthropic client, so agent tests make no model calls.

A policy function reads each request (system prompt, tools, messages) and returns the reply,
so a script can react to tool results and errors the way a model would.
"""

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

Policy = Callable[[dict[str, Any]], Any]


class ScriptedLLM:
    """Drop-in for `anthropic.Anthropic()`: `messages.create` and `beta.messages.create`."""

    def __init__(self, policy: Policy, model: str = "scripted"):
        self.model = model
        self.requests: list[dict[str, Any]] = []

        def create(**kwargs: Any) -> Any:
            # A copy: agents keep appending to the same message list after the call.
            self.requests.append({**kwargs, "messages": list(kwargs.get("messages", []))})
            reply = policy(kwargs)
            reply.model = self.model
            return reply

        self.messages = SimpleNamespace(create=create)
        self.beta = SimpleNamespace(messages=self.messages)

    @classmethod
    def replay(cls, replies: list[Any], model: str = "scripted") -> ScriptedLLM:
        """Returns the given replies in order, whatever the request."""
        queue = list(replies)
        return cls(lambda _: queue.pop(0), model)


def text_reply(text: str) -> Any:
    return _reply([SimpleNamespace(type="text", text=text)], "end_turn")


def tool_reply(*calls: tuple[str, dict[str, Any]], id_prefix: str = "tu") -> Any:
    blocks = [
        SimpleNamespace(type="tool_use", id=f"{id_prefix}{i}", name=name, input=args)
        for i, (name, args) in enumerate(calls)
    ]
    return _reply(blocks, "tool_use")


def tool_results(request: dict[str, Any]) -> list[dict[str, Any]]:
    """The tool_result blocks of the request's last message, in order."""
    messages = request.get("messages") or []
    if not messages or messages[-1].get("role") != "user":
        return []
    content = messages[-1].get("content")
    if not isinstance(content, list):
        return []
    return [b for b in content if isinstance(b, dict) and b.get("type") == "tool_result"]


def _reply(content: list[Any], stop_reason: str) -> Any:
    usage = SimpleNamespace(
        input_tokens=0, output_tokens=0, cache_read_input_tokens=0, cache_creation_input_tokens=0
    )
    return SimpleNamespace(content=content, stop_reason=stop_reason, usage=usage, model=None)
