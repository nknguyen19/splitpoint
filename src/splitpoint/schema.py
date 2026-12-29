"""File formats shared by splitpoint and the agents it runs: tasks, traces, scores, run manifests.

They live in one module because agents import them; docs/reference.md describes them.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEMA_VERSION = 1

# A path into a JSON answer: `verdict`, `numbers[*].value`, `actions[*].action`.
FIELD_PATH = re.compile(r"^[A-Za-z_]\w*(\[\*\])?(\.[A-Za-z_]\w*(\[\*\])?)*$")
SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


class _Model(BaseModel):
    # Typos in a task file should fail loudly, not be ignored.
    model_config = ConfigDict(extra="forbid")


# --- Tasks -----------------------------------------------------------------------------


class NumericCheck(_Model):
    value: float
    tolerance: float = Field(default=0.0, ge=0)


class FieldCheck(_Model):
    """One check on one field of a JSON answer; exactly one of the attributes is set."""

    exact: Any = None
    one_of: list[Any] | None = None
    includes_any: list[Any] | None = None
    includes_all: list[Any] | None = None
    none_of: list[Any] | None = None
    numeric: NumericCheck | None = None
    regex: str | None = None
    judge: str | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> FieldCheck:
        # model_fields_set keeps `exact: null`, which is a real check.
        if len(self.model_fields_set) != 1:
            names = ", ".join(type(self).model_fields)
            got = ", ".join(sorted(self.model_fields_set)) or "nothing"
            raise ValueError(f"a field check needs exactly one of: {names} (got {got})")
        if self.regex is not None:
            re.compile(self.regex)
        return self

    @property
    def kind(self) -> str:
        return next(iter(self.model_fields_set))


class FinalAnswerSpec(_Model):
    type: Literal["exact", "regex", "contains", "numeric", "judge", "json"]
    value: Any = None
    tolerance: float = Field(default=0.0, ge=0)
    rubric: str | None = None
    fields: dict[str, FieldCheck] | None = None

    @model_validator(mode="after")
    def _needs(self) -> FinalAnswerSpec:
        if self.type in ("exact", "regex", "contains", "numeric") and self.value is None:
            raise ValueError(f"final_answer type '{self.type}' needs a value")
        if self.type == "numeric" and not isinstance(self.value, int | float):
            raise ValueError("final_answer type 'numeric' needs a number as value")
        if self.type == "regex":
            re.compile(str(self.value))
        if self.type == "judge" and not self.rubric:
            raise ValueError("final_answer type 'judge' needs a rubric")
        if self.type == "json":
            if not self.fields:
                raise ValueError("final_answer type 'json' needs fields")
            bad = [p for p in self.fields if not FIELD_PATH.match(p)]
            if bad:
                raise ValueError(f"not a valid field path: {bad}")
        return self


class ToolsSpec(_Model):
    # A list inside it means any one of those tools.
    required: list[str | Annotated[list[str], Field(min_length=1)]] = Field(default_factory=list)
    forbidden: list[str] = Field(default_factory=list)
    sequence: list[str] = Field(default_factory=list)
    mode: Literal["strict", "in_order"] = "in_order"


class GroundingSpec(_Model):
    ids_field: str | None = None
    numbers_field: str | None = None
    numbers_fields: list[str] | None = None
    number_keys: list[str] = Field(default_factory=lambda: ["value"])
    input_numbers: bool = False  # numbers in the task's input count as evidence too

    @model_validator(mode="after")
    def _paths(self) -> GroundingSpec:
        if self.numbers_field is not None and self.numbers_fields is not None:
            raise ValueError("give numbers_field or numbers_fields, not both")
        paths = [p for p in (self.ids_field, *self.number_paths) if p is not None]
        bad = [p for p in paths if not FIELD_PATH.match(p)]
        if bad:
            raise ValueError(f"not a valid field path: {bad}")
        return self

    @property
    def number_paths(self) -> list[str]:
        if self.numbers_fields is not None:
            return list(self.numbers_fields)
        return [self.numbers_field] if self.numbers_field else []


class Expect(_Model):
    final_answer: FinalAnswerSpec | None = None
    tools: ToolsSpec | None = None
    grounding: GroundingSpec | None = None


class Budget(_Model):
    """Limits for one sample. Unset means no limit; docs/reference.md §1 says what each counts."""

    max_steps: int | None = Field(default=None, gt=0)
    max_llm_calls: int | None = Field(default=None, gt=0)
    max_output_tokens: int | None = Field(default=None, gt=0)
    max_context_tokens: int | None = Field(default=None, gt=0)
    max_cost_usd: float | None = Field(default=None, gt=0)
    max_seconds: float | None = Field(default=None, gt=0)


class Task(_Model):
    id: str
    input: str
    context: dict[str, Any] = Field(default_factory=dict)
    ground_truth: str | None = None
    allowed_tools: list[str] | None = None
    expect: Expect = Field(default_factory=Expect)
    budget: Budget = Field(default_factory=Budget)
    tags: list[str] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _slug(cls, v: str) -> str:
        if not SLUG.match(v):
            raise ValueError("task id may use letters, digits, '_', '.', '-' only")
        return v


# --- Traces ----------------------------------------------------------------------------


class LLMCallStep(_Model):
    kind: Literal["llm_call"] = "llm_call"
    index: int
    turn: int
    elapsed_ms: int
    model: str
    effort: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cache_write_1h_tokens: int = 0  # the part of cache_write_tokens in the 1-hour cache
    stop_reason: str | None = None
    text: str | None = None
    thinking_summary: str | None = None

    @property
    def context_tokens(self) -> int:
        return self.input_tokens + self.cache_read_tokens + self.cache_write_tokens


class ToolCallStep(_Model):
    kind: Literal["tool_call"] = "tool_call"
    index: int
    turn: int
    elapsed_ms: int
    name: str
    args: dict[str, Any]
    raw_args: dict[str, Any] | None = None
    result: Any = None
    is_error: bool = False


class FinalAnswerStep(_Model):
    kind: Literal["final_answer"] = "final_answer"
    index: int
    turn: int
    elapsed_ms: int
    text: str


Step = Annotated[LLMCallStep | ToolCallStep | FinalAnswerStep, Field(discriminator="kind")]


class Usage(_Model):
    llm_calls: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cache_write_1h_tokens: int = 0
    # None means at least one call used a model missing from the price table.
    cost_usd: float | None = 0.0


class Trace(_Model):
    schema_version: int = SCHEMA_VERSION
    run_id: str
    task_id: str
    sample_index: int
    agent_label: str
    status: Literal["ok", "error", "budget_exceeded"]
    error: str | None = None
    mixed_model: bool = False
    steps: list[Step] = Field(default_factory=list)
    final_answer: str | None = None
    usage: Usage = Field(default_factory=Usage)
    # The plan's usage-limit windows as last reported during the sample, e.g. {"five_hour": 0.4}.
    plan_usage: dict[str, float] = Field(default_factory=dict)
    started_at: datetime
    ended_at: datetime


# --- Scores and runs -------------------------------------------------------------------


class ScoreResult(_Model):
    """One check on one trace. `scorer` names the check, e.g. `final_answer.total`."""

    scorer: str
    passed: bool | None = Field(
        description="None: not scored, e.g. a judge check with no saved verdict"
    )
    score: float | None = Field(default=None, ge=0, le=1)
    reason: str = ""
    step_index: int | None = Field(default=None, description="the step that caused a failure")


class SampleScores(_Model):
    task_id: str
    sample_index: int
    status: Literal["ok", "error", "budget_exceeded"]
    results: list[ScoreResult]


class RunScores(_Model):
    schema_version: int = SCHEMA_VERSION
    run_id: str
    tasks_path: str
    scored_at: datetime
    warnings: list[str] = Field(default_factory=list)
    samples: list[SampleScores]


class RunManifest(_Model):
    schema_version: int = SCHEMA_VERSION
    run_id: str
    label: str
    agent: str
    config: dict[str, Any] = Field(default_factory=dict)
    model: str | None = None
    effort: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    k: int
    concurrency: int = 1
    tasks: dict[str, str] = Field(description="task id -> sha256 of its task file")
    tasks_path: str | None = Field(default=None, description="where the tasks were loaded from")
    splitpoint_version: str
    git_sha: str | None = None
    started_at: datetime
    ended_at: datetime | None = None
    aborted: str | None = Field(
        default=None, description="why the run stopped early; such a run is incomplete"
    )
