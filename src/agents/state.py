"""LangGraph 共享状态。

三个并行节点分别写各自的结果字段，互不冲突；
events 与 errors 会被并行写入，因此用 operator.add 作为 reducer 做合并。
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict


class TripState(TypedDict, total=False):
    # 输入
    request: str
    constraints: dict[str, Any]
    profile_context: str  # 长期用户画像的文本形式，注入各 Agent 提示词

    # 三个并行 Agent 的产出
    attractions: list[dict[str, Any]]
    hotels: list[dict[str, Any]]
    weather: dict[str, Any]

    # 计划与校验
    plan: dict[str, Any]
    verification: dict[str, Any]
    revision: int

    # 观测
    events: Annotated[list[dict[str, Any]], operator.add]
    errors: Annotated[list[str], operator.add]
