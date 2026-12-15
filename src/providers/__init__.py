"""数据源接入层。

核心约定：Agent 只依赖这里的 Protocol，永远不直接依赖某个具体数据源。
替换数据源 = 新增一个实现类，Agent 代码零改动。

`build_providers()` 是唯一的装配点，按配置决定用真实数据源还是离线数据源。
"""

from __future__ import annotations

from dataclasses import dataclass

from ..config import Settings
from .base import AttractionProvider, HotelProvider, RouteProvider, WeatherProvider


@dataclass
class Providers:
    """一次装配好的数据源集合。"""

    attractions: AttractionProvider
    hotels: HotelProvider
    weather: WeatherProvider
    route: RouteProvider | None = None

    @property
    def mode(self) -> str:
        return "mock" if self.route is None else "real"


def build_providers(settings: Settings) -> Providers:
    """按配置装配数据源。

    DATA_MODE=mock 时全部走内置样例数据，完全离线，用于测试与演示兜底。
    """
    if not settings.use_real_data:
        from .mock import (
            MockAttractionProvider,
            MockHotelProvider,
            MockWeatherProvider,
        )

        return Providers(
            attractions=MockAttractionProvider(),
            hotels=MockHotelProvider(),
            weather=MockWeatherProvider(),
            route=None,
        )

    from .amap import AMapClient, AMapRouteProvider, AMapWeatherProvider
    from .composite import CompositeWeatherProvider
    from .flyai import FlyAIAttractionProvider, FlyAIHotelProvider
    from .openmeteo import OpenMeteoWeatherProvider

    route = None
    weather: WeatherProvider = OpenMeteoWeatherProvider()
    if settings.amap_key:
        client = AMapClient.shared(settings.amap_key)
        route = AMapRouteProvider(client)
        weather = CompositeWeatherProvider(weather, AMapWeatherProvider(client))

    return Providers(
        attractions=FlyAIAttractionProvider(),
        hotels=FlyAIHotelProvider(),
        weather=weather,
        route=route,
    )


__all__ = [
    "AttractionProvider",
    "HotelProvider",
    "WeatherProvider",
    "RouteProvider",
    "Providers",
    "build_providers",
]
