"""A small catalog agent for testing splitpoint, with three backends.

claude_code (default): headless Claude Code on a subscription login, tools served over MCP.
api: a hand-written Messages API loop, billed per token.
scripted: the same loop against a rule-based fake model; no model calls (see scripted.py).

`variant` picks v1 or a planted bug (see variants.py).
"""

from __future__ import annotations

import hashlib
import json
import sys
from typing import Any

from splitpoint import Recorder, Task, traced_anthropic
from splitpoint.adapters.claude_code import ClaudeCode, McpServer, default_claude_bin
from splitpoint.examples.toy_agent import variants
from splitpoint.examples.toy_agent.tools import CATALOG, normalize_args
from splitpoint.examples.toy_agent.variants import SYSTEM_PROMPT

DEFAULT_MODEL = "claude-sonnet-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_TURNS = 20

__all__ = ["SYSTEM_PROMPT", "ToyAgent", "ToyClaudeCodeAgent", "make_agent"]


class ToyAgent:
    def __init__(
        self,
        client: Any,
        *,
        model: str = DEFAULT_MODEL,
        effort: str = "medium",
        max_tokens: int = 16000,
        fallbacks: bool = True,
        variant: str = "v1",
        slip: float = 0.0,
        seed: int = 0,
    ):
        self.client = client
        # The share of samples that ignore the calculator rule, as a real model sometimes ignores
        # an instruction. Which samples slip is fixed by (seed, task, sample).
        self.slip = slip
        self.seed = seed
        self.variant = variants.check(variant)
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens
        self.fallbacks = fallbacks

    def metadata(self) -> dict[str, Any]:
        return {**_hashes(self.variant), "backend": "api"}

    def run(self, task: Task, rec: Recorder) -> str:
        client = traced_anthropic(self.client, rec)
        system = variants.system_prompt(self.variant)
        if self.slip and _chance(self.seed, task.id, rec.sample_index) < self.slip:
            system = system.replace(variants.CALCULATOR_RULE, "")
        messages: list[dict[str, Any]] = [{"role": "user", "content": task.input}]
        for _ in range(MAX_TURNS):
            response = self._create(client, system, messages)
            if response.stop_reason == "refusal":
                details = getattr(response, "stop_details", None)
                raise RuntimeError(f"model refused: {getattr(details, 'category', None)}")

            # Thinking blocks go back unchanged; the API needs them on the next call.
            messages.append({"role": "assistant", "content": response.content})
            tool_uses = [b for b in response.content if b.type == "tool_use"]
            if not tool_uses:
                return "".join(b.text for b in response.content if b.type == "text").strip()

            results = []
            for block in tool_uses:
                args = normalize_args(block.name, block.input)
                result, is_error = variants.run_tool(self.variant, block.name, args)
                rec.tool_call(block.name, args, result, is_error=is_error, raw_args=block.input)
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": json.dumps(result),
                        "is_error": is_error,
                    }
                )
            # All results of one turn go back in one message, or the model stops calling
            # tools in parallel.
            messages.append({"role": "user", "content": results})
        raise RuntimeError(f"toy agent hit its {MAX_TURNS}-turn limit")

    def _create(self, client: Any, system: str, messages: list[dict[str, Any]]) -> Any:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": system,
            "tools": variants.tools(self.variant),
            "messages": messages,
            "thinking": {"type": "adaptive", "display": "summarized"},
            "output_config": {"effort": self.effort},
        }
        if not self.fallbacks:
            return client.messages.create(**kwargs)
        # A refused request is retried on another model; the Recorder flags that sample
        # as mixed_model, because it no longer measures `model` alone.
        return client.beta.messages.create(**kwargs, betas=[FALLBACK_BETA], fallbacks="default")


class ToyClaudeCodeAgent:
    def __init__(self, cc: ClaudeCode, variant: str = "v1"):
        self.cc = cc
        self.variant = variant

    def metadata(self) -> dict[str, Any]:
        version = self.cc.version()
        return {**_hashes(self.variant), "backend": "claude_code", "claude_code_version": version}

    def run(self, task: Task, rec: Recorder) -> str:
        seconds = task.budget.max_seconds
        return self.cc.run(task.input, rec, timeout_s=seconds + 30 if seconds else 600)


def _chance(seed: int, task_id: str, sample: int) -> float:
    digest = hashlib.sha256(f"{seed}|{task_id}|{sample}".encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def _hashes(variant: str) -> dict[str, str]:
    prompt = variants.system_prompt(variant) + json.dumps(variants.tools(variant), sort_keys=True)
    # The catalog, not the tool code: v2-tool is a code bug, and `check` must still compare it.
    data = json.dumps(CATALOG, sort_keys=True)
    return {
        "variant": variant,
        "prompt_hash": hashlib.sha256(prompt.encode()).hexdigest()[:12],
        "data_hash": hashlib.sha256(data.encode()).hexdigest()[:12],
    }


def make_agent(config: dict[str, Any]) -> ToyAgent | ToyClaudeCodeAgent:
    backend = config.get("backend", "claude_code")
    variant = variants.check(config.get("variant", "v1"))
    if backend == "claude_code":
        server = McpServer(
            name="toy",
            command=[sys.executable, "-m", "splitpoint.examples.toy_agent.mcp_server"],
            tools=[t["name"] for t in variants.tools(variant)],
            env={"TOY_VARIANT": variant},
        )
        cc = ClaudeCode(
            model=config.get("model", DEFAULT_MODEL),
            effort=config.get("effort", "medium"),
            system_prompt=variants.system_prompt(variant),
            server=server,
            normalize_args=normalize_args,
            claude_bin=[config.get("claude_bin") or default_claude_bin()],
        )
        return ToyClaudeCodeAgent(cc, variant)
    if backend == "scripted":
        from splitpoint.examples.toy_agent.scripted import ToyPolicy
        from splitpoint.testing import ScriptedLLM

        return ToyAgent(
            ScriptedLLM(ToyPolicy()),
            model="scripted",
            fallbacks=False,
            variant=variant,
            slip=float(config.get("slip", 0.0)),
            seed=int(config.get("seed", 0)),
        )
    if backend != "api":
        raise ValueError(f"backend must be claude_code, api or scripted, got {backend!r}")

    import anthropic

    return ToyAgent(
        anthropic.Anthropic(),
        model=config.get("model", DEFAULT_MODEL),
        effort=config.get("effort", "medium"),
        fallbacks=config.get("fallbacks", True),
        variant=variant,
    )
