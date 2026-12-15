"""行程与硬性约束模型。"""

from __future__ import annotations

from datetime import date, time
from typing import Literal

from pydantic import BaseModel, Field

from .common import GeoPoint
from .hotel import Hotel

PhysicalLevel = Literal["relaxed", "normal", "intense"]
CommuteMode = Literal["walking", "transit", "driving"]
PlanItemKind = Literal["attraction", "meal", "rest", "transfer", "checkin", "checkout", "activity"]


class HardConstraints(BaseModel):
    """用户在侧边栏填写的硬性条件。

    这些是「硬指标」——Agent 必须满足，而不是尽量满足。
    """

    destination: str
    start_date: date
    end_date: date

    daily_start_time: time = time(9, 0)
    daily_end_time: time = time(20, 0)

    budget_total: int | None = None
    budget_hotel_per_night: int | None = None

    companions: list[str] = Field(default_factory=list)  # 老人 / 儿童 / 婴儿 ...
    physical_level: PhysicalLevel = "normal"
    commute_mode: CommuteMode = "transit"

    must_visit: list[str] = Field(default_factory=list)
    avoid: list[str] = Field(default_factory=list)
    dietary: list[str] = Field(default_factory=list)

    hotel_near_poi: str | None = None  # 希望住宿靠近的景点
    preferences: list[str] = Field(default_factory=list)  # 自然风光 / 人文历史 / 亲子 ...

    @property
    def day_count(self) -> int:
        return (self.end_date - self.start_date).days + 1

    @property
    def daily_minutes(self) -> int:
        start = self.daily_start_time.hour * 60 + self.daily_start_time.minute
        end = self.daily_end_time.hour * 60 + self.daily_end_time.minute
        return max(0, end - start)

    def max_attractions_per_day(self) -> int:
        return {"relaxed": 2, "normal": 3, "intense": 4}[self.physical_level]


class PlanItem(BaseModel):
    kind: PlanItemKind
    title: str
    start_time: time
    end_time: time
    duration_min: int
    location: GeoPoint | None = None
    attraction_id: str | None = None
    hotel_id: str | None = None
    cost_min: int = 0
    cost_max: int = 0
    reason: str | None = None
    notes: str | None = None


class DayPlan(BaseModel):
    date: date
    day_index: int
    items: list[PlanItem] = Field(default_factory=list)
    total_cost_min: int = 0
    total_cost_max: int = 0
    commute_minutes: int = 0
    notes: str | None = None


class TripPlan(BaseModel):
    destination: str
    start_date: date
    end_date: date
    days: list[DayPlan] = Field(default_factory=list)

    hotel_recommendations: list[Hotel] = Field(default_factory=list)
    chosen_hotel_id: str | None = None  # 行程实际采用的那一家
    total_cost_min: int = 0
    total_cost_max: int = 0

    summary: str | None = None
    risks: list[str] = Field(default_factory=list)
    revision: int = 0  # 第几轮回炉


class VerificationIssue(BaseModel):
    """校验器发现的问题。会被作为反馈回传给计划生成 Agent。"""

    level: Literal["error", "warning"]
    day_index: int | None = None
    rule: str
    detail: str
    suggestion: str | None = None


class VerificationReport(BaseModel):
    passed: bool
    issues: list[VerificationIssue] = Field(default_factory=list)

    def feedback_text(self) -> str:
        """把问题格式化成给计划 Agent 的反馈文本。"""
        if not self.issues:
            return "校验通过，无需修改。"
        lines = []
        for issue in self.issues:
            head = f"[{issue.level}] {issue.rule}"
            if issue.day_index is not None:
                head = f"[{issue.level}] Day{issue.day_index} {issue.rule}"
            line = f"- {head}: {issue.detail}"
            if issue.suggestion:
                line += f"（建议：{issue.suggestion}）"
            lines.append(line)
        return "\n".join(lines)
