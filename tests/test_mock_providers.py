"""Mock 数据源测试：验证它满足 Protocol 契约，可完全离线运行。"""

from __future__ import annotations

from datetime import date, timedelta

from src.config import Settings
from src.providers import (
    AttractionProvider,
    HotelProvider,
    Providers,
    WeatherProvider,
    build_providers,
)


def mock_settings() -> Settings:
    return Settings(data_mode="mock")


def test_build_providers_returns_mock_in_mock_mode():
    p = build_providers(mock_settings())
    assert isinstance(p, Providers)
    assert p.mode == "mock"
    assert p.route is None  # 离线模式不支持路径规划


def test_mock_providers_satisfy_protocols():
    p = build_providers(mock_settings())
    assert isinstance(p.attractions, AttractionProvider)
    assert isinstance(p.hotels, HotelProvider)
    assert isinstance(p.weather, WeatherProvider)


def test_mock_attractions_have_coordinates():
    p = build_providers(mock_settings())
    items = p.attractions.search_attractions("杭州")
    assert items
    for item in items:
        assert -90 <= item.location.lat <= 90
        assert item.source.provider == "mock"


def test_mock_hotel_price_filter():
    p = build_providers(mock_settings())
    start = date.today() + timedelta(days=10)
    items = p.hotels.search_hotels(
        "杭州", checkin=start, checkout=start + timedelta(days=2), max_price=800
    )
    assert items
    assert all(h.price is not None and h.price.min <= 800 for h in items)


def test_mock_weather_covers_requested_range():
    p = build_providers(mock_settings())
    start = date.today() + timedelta(days=5)
    end = start + timedelta(days=2)
    daily = p.weather.daily_weather("杭州", start=start, end=end)
    assert [d.date for d in daily] == [start, start + timedelta(days=1), end]
