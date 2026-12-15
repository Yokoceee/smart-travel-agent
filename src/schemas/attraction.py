"""景点数据模型。"""

from __future__ import annotations

from pydantic import BaseModel, Field

from .common import GeoPoint, SourceRef


class TicketInfo(BaseModel):
    raw: str | None = None
    is_free: bool | None = None
    price_text: str | None = None


class Attraction(BaseModel):
    id: str
    name: str
    city: str
    address: str | None = None
    location: GeoPoint

    category: str | None = None  # 历史古迹 / 山湖田园 / 主题乐园 ...
    description: str | None = None
    rank_text: str | None = None  # 飞猪榜单，如「杭州自然风光景点榜第3名」
    is_free: bool | None = None
    ticket: TicketInfo | None = None

    # 由高德补充的字段
    opening_hours: str | None = None
    closed_days: list[str] = Field(default_factory=list)
    rating: float | None = None
    suggest_duration_min: int | None = None

    # 供编排使用
    is_outdoor: bool | None = None
    indoor_backup_ids: list[str] = Field(default_factory=list)

    images: list[str] = Field(default_factory=list)
    booking_url: str | None = None
    source: SourceRef
