"""Benchmark 的数据契约。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from ..schemas import HardConstraints

VariantName = Literal["single", "multi", "full"]


class BenchmarkCase(BaseModel):
    """一条固定的旅行规划需求。"""

    id: str
    split: Literal["dev", "test"]
    user_input: str
    constraints: HardConstraints
    weather_probabilities: list[int] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_case(self) -> BenchmarkCase:
        expected = self.constraints.day_count
        if len(self.weather_probabilities) != expected:
            raise ValueError(
                f"天气概率数量 {len(self.weather_probabilities)} 与行程天数 {expected} 不一致"
            )
        if any(p < 0 or p > 100 for p in self.weather_probabilities):
            raise ValueError("weather_probabilities 必须在 0~100 之间")
        return self

    @property
    def city(self) -> str:
        return self.constraints.destination


class FailureRule(BaseModel):
    rule: str
    detail: str


class CaseScore(BaseModel):
    """单个用例的可解释评分。"""

    schema_valid: bool
    hard_constraints_passed: bool
    end_to_end_success: bool
    grounding_rate: float
    grounded_references: int
    total_references: int
    rain_adaptation_rate: float | None = None
    failed_rules: list[FailureRule] = Field(default_factory=list)


class LLMRunStats(BaseModel):
    model: str = ""
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    llm_latency_ms: int = 0


class CaseRunRecord(BaseModel):
    """一次实际运行的原始结果与评分，写入 results.jsonl 便于复查。"""

    variant: VariantName
    case_id: str
    split: Literal["dev", "test"]
    run_index: int
    completed: bool
    error: str | None = None
    score: CaseScore
    plan: dict[str, Any] | None = None
    llm: LLMRunStats
    wall_latency_ms: int = 0
    events: list[dict[str, Any]] = Field(default_factory=list)
    verification: dict[str, Any] | None = None
    trace_summary: dict[str, Any] | None = None


class VariantSummary(BaseModel):
    variant: VariantName
    executions: int
    completed_rate: float
    schema_valid_rate: float
    hard_constraint_pass_rate: float
    end_to_end_success_rate: float
    grounding_accuracy: float
    rain_adaptation_rate: float | None
    mean_latency_ms: float
    p95_latency_ms: float
    mean_llm_calls: float
    mean_tokens: float
    failure_rule_counts: dict[str, int] = Field(default_factory=dict)


class BenchmarkReport(BaseModel):
    generated_at: datetime
    metadata: dict[str, Any]
    summaries: dict[VariantName, VariantSummary]
