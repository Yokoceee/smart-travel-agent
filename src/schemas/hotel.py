"""住宿数据模型。"""

from __future__ import annotations

from pydantic import BaseModel, Field

from .common import GeoPoint, PriceRange, SourceRef


class CommuteInfo(BaseModel):
    """酒店到某个锚点的通勤信息，由高德路径规划填充。"""

    target_name: str
    mode: str = "transit"  # walking | transit | driving
    distance_m: int | None = None
    duration_min: int | None = None
    source: SourceRef | None = None


class Hotel(BaseModel):
    id: str
    name: str
    city: str
    address: str | None = None
    location: GeoPoint

    star: str | None = None  # 经济型 / 四星级 / 五星级 / 豪华型
    brand: str | None = None
    price: PriceRange | None = None
    rating: float | None = None
    nearby_landmark: str | None = None  # 如「近武林广场」
    decoration_year: str | None = None

    # 由高德/编排补充
    commute_to_attractions: list[CommuteInfo] = Field(default_factory=list)
    recommend_reason: str | None = None
    # 短标签，用于界面上一眼扫过，如「近西湖」「性价比高」「新装修」
    highlights: list[str] = Field(default_factory=list)

    images: list[str] = Field(default_factory=list)
    detail_url: str | None = None
    source: SourceRef
