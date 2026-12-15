"""回归用例：工具返回给模型的字段必须带上图片与详情链接。

之前踩过两次同样的坑：Provider 明明取到了图片，但工具层的字段裁剪把 image
丢掉了，重建数据对象时又没赋值，结果界面上一直没有图。
"""

from __future__ import annotations

import json
from datetime import date

from src.schemas import Attraction, GeoPoint, Hotel, PriceRange, SourceRef
from src.tools.travel_tools import _attraction_brief, _hotel_brief


def make_attraction() -> Attraction:
    return Attraction(
        id="a1",
        name="西湖",
        city="杭州",
        location=GeoPoint(lat=30.22, lng=120.12),
        images=["https://example.com/xihu.jpg"],
        source=SourceRef(provider="fliggy"),
    )


def make_hotel() -> Hotel:
    return Hotel(
        id="h1",
        name="测试酒店",
        city="杭州",
        location=GeoPoint(lat=30.25, lng=120.16),
        price=PriceRange(min=500, max=599, raw="¥5xx"),
        images=["https://example.com/hotel.jpg"],
        detail_url="https://example.com/detail",
        highlights=["近西湖", "性价比高"],
        source=SourceRef(provider="fliggy"),
    )


class TestAttractionBrief:
    def test_includes_image(self):
        brief = _attraction_brief(make_attraction())
        assert brief["image"] == "https://example.com/xihu.jpg"

    def test_image_none_when_missing(self):
        a = make_attraction()
        a.images = []
        assert _attraction_brief(a)["image"] is None

    def test_brief_is_json_serializable(self):
        json.dumps(_attraction_brief(make_attraction()), ensure_ascii=False)


class TestHotelBrief:
    def test_includes_image_and_detail_url(self):
        brief = _hotel_brief(make_hotel())
        assert brief["image"] == "https://example.com/hotel.jpg"
        assert brief["detail_url"] == "https://example.com/detail"

    def test_includes_price_range(self):
        brief = _hotel_brief(make_hotel())
        assert brief["price"] == {"raw": "¥5xx", "min": 500, "max": 599}

    def test_brief_is_json_serializable(self):
        json.dumps(_hotel_brief(make_hotel()), ensure_ascii=False)


class TestSearchToolEndToEnd:
    """用离线数据源跑一遍工具，确认字段确实能从 Provider 流到模型。"""

    def test_attraction_tool_returns_images(self):
        from src.config import Settings
        from src.providers import build_providers
        from src.tools import build_toolkit

        providers = build_providers(Settings(data_mode="mock"))
        toolkit = build_toolkit(providers, city="杭州")
        tool = {t.name: t for t in toolkit.attraction_tools}["search_attractions"]
        items = json.loads(tool.invoke({"limit": 3}))
        assert items
        assert all("image" in item for item in items)

    def test_hotel_tool_returns_price_and_image(self):
        from src.config import Settings
        from src.providers import build_providers
        from src.tools import build_toolkit

        providers = build_providers(Settings(data_mode="mock"))
        toolkit = build_toolkit(providers, city="杭州")
        tool = {t.name: t for t in toolkit.hotel_tools}["search_hotels"]
        items = json.loads(
            tool.invoke(
                {
                    "checkin": date.today().isoformat(),
                    "checkout": date.today().isoformat(),
                    "limit": 3,
                }
            )
        )
        assert items
        for item in items:
            assert "image" in item
            assert "price" in item
