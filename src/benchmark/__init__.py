"""旅行助手离线 Benchmark。

Benchmark 与业务 Agent 分离：输入、工具返回和评分都在这一层固定下来，
便于对单 Agent、普通多 Agent、完整系统做可重复对照。
"""

from .fixtures import FixtureData, build_fixture, build_replay_providers
from .models import BenchmarkCase, CaseRunRecord, CaseScore
from .scoring import evaluate_case

__all__ = [
    "BenchmarkCase",
    "CaseRunRecord",
    "CaseScore",
    "FixtureData",
    "build_fixture",
    "build_replay_providers",
    "evaluate_case",
]
