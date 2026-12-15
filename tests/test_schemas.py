"""数据契约的单元测试。"""

from __future__ import annotations

from datetime import date, time

import pytest

from src.schemas import GeoPoint, HardConstraints, PriceRange


class TestPriceRange:
    @pytest.mark.parametrize(
        ("raw", "low", "high", "estimated"),
        [
            ("¥3xx", 300, 399, True),
            ("¥1xxx", 1000, 1999, True),
            ("¥9xx", 900, 999, True),
            ("¥6x", 60, 69, True),
            ("¥580", 580, 580, False),
            ("3xx", 300, 399, True),
        ],
    )
    def test_parse(self, raw, low, high, estimated):
        price = PriceRange.parse(raw)
        assert price is not None
        assert (price.min, price.max) == (low, high)
        assert price.is_estimated is estimated
        assert price.raw == raw

    def test_parse_empty(self):
        assert PriceRange.parse(None) is None
        assert PriceRange.parse("") is None
        assert PriceRange.parse("面议") is None

    def test_mid(self):
        assert PriceRange.parse("¥3xx").mid == 349


class TestGeoPoint:
    def test_accepts_string_coordinates(self):
        """飞猪返回的是字符串型经纬度，必须能自动转换。"""
        point = GeoPoint(lat="30.222741", lng="120.121303")
        assert point.lat == pytest.approx(30.222741)
        assert point.lng == pytest.approx(120.121303)

    def test_rejects_out_of_range(self):
        with pytest.raises(ValueError):
            GeoPoint(lat=95.0, lng=120.0)


class TestHardConstraints:
    def _make(self, **kwargs) -> HardConstraints:
        base = {
            "destination": "杭州",
            "start_date": date(2026, 10, 1),
            "end_date": date(2026, 10, 3),
        }
        return HardConstraints(**{**base, **kwargs})

    def test_day_count_is_inclusive(self):
        assert self._make().day_count == 3

    def test_daily_minutes(self):
        c = self._make(daily_start_time=time(9, 0), daily_end_time=time(20, 0))
        assert c.daily_minutes == 660

    @pytest.mark.parametrize(("level", "expected"), [("relaxed", 2), ("normal", 3), ("intense", 4)])
    def test_max_attractions_per_day(self, level, expected):
        assert self._make(physical_level=level).max_attractions_per_day() == expected
