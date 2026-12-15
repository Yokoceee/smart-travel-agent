"""数据源抽象接口。

这三个 Protocol 是 Agent 与外部世界之间唯一的合同。
飞猪、高德、Open-Meteo、Mock 都实现它们，因此可以互相替换。
"""

from __future__ import annotations

from datetime import date
from typing import Protocol, runtime_checkable

from ..schemas import Attraction, CommuteInfo, Hotel, WeatherDaily


@runtime_checkable
class AttractionProvider(Protocol):
    def search_attractions(
        self,
        city: str,
        *,
        keyword: str | None = None,
        category: str | None = None,
        poi_level: int | None = None,
        limit: int = 10,
    ) -> list[Attraction]:
        """按城市搜索景点候选。"""
        ...


@runtime_checkable
class HotelProvider(Protocol):
    def search_hotels(
        self,
        city: str,
        *,
        checkin: date,
        checkout: date,
        near_poi: str | None = None,
        keywords: str | None = None,
        hotel_types: str | None = None,
        stars: str | None = None,
        max_price: int | None = None,
        sort: str | None = None,
        limit: int = 10,
    ) -> list[Hotel]:
        """按城市与入住区间搜索酒店候选。"""
        ...


@runtime_checkable
class WeatherProvider(Protocol):
    def daily_weather(self, city: str, *, start: date, end: date) -> list[WeatherDaily]:
        """获取逐日天气。"""
        ...


@runtime_checkable
class RouteProvider(Protocol):
    def commute(
        self,
        origin: tuple[float, float],
        destination: tuple[float, float],
        *,
        target_name: str = "",
        mode: str = "transit",
    ) -> CommuteInfo:
        """计算两点间通勤。用于把「行程是否可行」建立在真实路网上。"""
        ...
