"""LLM 面向的结构化输出模型。

与内部数据模型刻意分开的原因：
- 时间用 "HH:MM" 字符串，比 Pydantic 的 time 类型更容易被模型稳定生成；
- 景点/酒店只让模型返回 id 与判断，经纬度等事实字段由代码回填，杜绝幻觉。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class AttractionPick(BaseModel):
    id: str = Field(description="候选列表中的景点 id，必须来自工具返回结果")
    reason: str = Field(description="推荐理由，结合用户偏好与硬性条件")
    suggest_duration_min: int = Field(default=120, description="建议游玩时长（分钟）")
    is_outdoor: bool = Field(default=False, description="是否以户外活动为主")
    indoor_backup_ids: list[str] = Field(
        default_factory=list, description="雨天可替换的室内景点 id"
    )


class AttractionSelection(BaseModel):
    picks: list[AttractionPick]
    notes: str = ""


class HotelPick(BaseModel):
    id: str = Field(description="候选列表中的酒店 id，必须来自工具返回结果")
    reason: str = Field(description="推荐理由，说明位置、价格档位与适用性")
    highlights: list[str] = Field(
        default_factory=list,
        description="2-4 个短标签，每个不超过 6 个字，如 近西湖、性价比高、新装修、地铁口",
    )


class HotelSelection(BaseModel):
    picks: list[HotelPick]
    notes: str = ""


PlanItemKind = Literal["attraction", "meal", "rest", "transfer", "checkin", "checkout", "activity"]


class PlanItemOut(BaseModel):
    kind: PlanItemKind
    title: str
    start: str = Field(description="开始时间，格式 HH:MM")
    end: str = Field(description="结束时间，格式 HH:MM")
    duration_min: int = Field(description="时长（分钟）")
    attraction_id: str | None = Field(default=None, description="景点类活动的景点 id")
    hotel_id: str | None = Field(default=None, description="住宿相关的酒店 id")
    cost_min: int = Field(default=0, description="该活动最低花费估算（元）")
    cost_max: int = Field(default=0, description="该活动最高花费估算（元）")
    reason: str | None = None
    notes: str | None = None


class DayPlanOut(BaseModel):
    date: str = Field(description="日期，格式 YYYY-MM-DD")
    day_index: int = Field(description="第几天，从 1 开始")
    items: list[PlanItemOut]
    commute_minutes: int = Field(default=0, description="当天通勤总时长（分钟）")
    notes: str | None = None


class TripPlanOut(BaseModel):
    summary: str = Field(description="行程总览，两三句话")
    days: list[DayPlanOut]
    chosen_hotel_ids: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list, description="需要提醒用户注意的风险")
