"""Records Anthropic Messages API calls on a Recorder, without importing the SDK.

Wrap the client once per sample; then use it as usual. Only `messages.create` and
`beta.messages.create` are recorded; streaming calls are not.
"""

from __future__ import annotations

from typing import Any

from splitpoint.recorder import Recorder


def traced_anthropic(client: Any, rec: Recorder) -> TracedClient:
    return TracedClient(client, rec)


def record_response(rec: Recorder, response: Any, *, effort: str | None = None) -> None:
    usage = response.usage
    texts, thinking = [], []
    for block in response.content:
        if block.type == "text":
            texts.append(block.text)
        elif block.type == "thinking" and getattr(block, "thinking", ""):
            thinking.append(block.thinking)
    rec.llm_call(
        response.model,
        usage.input_tokens or 0,
        usage.output_tokens or 0,
        cache_read_tokens=getattr(usage, "cache_read_input_tokens", None) or 0,
        cache_write_tokens=getattr(usage, "cache_creation_input_tokens", None) or 0,
        cache_write_1h_tokens=getattr(
            getattr(usage, "cache_creation", None), "ephemeral_1h_input_tokens", None
        )
        or 0,
        stop_reason=response.stop_reason,
        text="\n".join(texts) or None,
        thinking_summary="\n".join(thinking) or None,
        effort=effort,
    )


class _TracedMessages:
    def __init__(self, messages: Any, rec: Recorder):
        self._messages = messages
        self._rec = rec

    def create(self, **kwargs: Any) -> Any:
        response = self._messages.create(**kwargs)
        effort = (kwargs.get("output_config") or {}).get("effort")
        record_response(self._rec, response, effort=effort)
        return response

    def __getattr__(self, name: str) -> Any:
        return getattr(self._messages, name)


class _TracedBeta:
    def __init__(self, beta: Any, rec: Recorder):
        self._beta = beta
        self.messages = _TracedMessages(beta.messages, rec)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._beta, name)


class TracedClient:
    def __init__(self, client: Any, rec: Recorder):
        self._client = client
        self.messages = _TracedMessages(client.messages, rec)
        self.beta = _TracedBeta(client.beta, rec)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)
