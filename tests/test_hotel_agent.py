"""住宿 Agent 每晚预算硬约束测试。"""

from __future__ import annotations

import json
from datetime import date
from types import SimpleNamespace

from src.agents import nodes
from src.agents.nodes import (
    _extract_hotels,
    _filter_hotels_by_budget,
    build_hotel_node,
)
from src.agents.react import ToolLoopResult
from src.observability import Tracer
from src.schemas import GeoPoint, HardConstraints, Hotel, PriceRange, SourceRef


def _raw_hotel(hotel_id: str, price: str = "¥4xx") -> dict:
    return {
        "id": hotel_id,
        "name": f"酒店 {hotel_id}",
        "address": "测试地址",
        "lat": 30.2,
        "lng": 120.1,
        "star": "四星级",
        "price": PriceRange.parse(price).model_dump(mode="json"),
        "rating": 4.5,
        "nearby_landmark": "近西湖",
        "image": None,
        "detail_url": None,
    }


def _hotel(hotel_id: str, price: str) -> Hotel:
    return Hotel(
        id=hotel_id,
        name=f"酒店 {hotel_id}",
        city="杭州",
        location=GeoPoint(lat=30.2, lng=120.1),
        price=PriceRange.parse(price),
        source=SourceRef(provider="mock"),
    )


class _FakeLLM:
    def __init__(self, picks: list[str]) -> None:
        self.picks = picks
        self.messages: list[dict] | None = None

    def structured(self, messages, model_cls, **kwargs):
        del kwargs
        self.messages = messages
        return model_cls(
            picks=[{"id": hotel_id, "reason": "测试"} for hotel_id in self.picks]
        )


class _FakeHotelProvider:
    def __init__(self, hotels: list[Hotel]) -> None:
        self.hotels = hotels
        self.calls: list[tuple[str, dict]] = []

    def search_hotels(self, city: str, **kwargs) -> list[Hotel]:
        self.calls.append((city, kwargs))
        return self.hotels


def test_filter_hotels_by_budget_keeps_only_price_below_limit():
    pool = {
        "ok": _raw_hotel("ok", "¥5xx"),
        "over": _raw_hotel("over", "¥6xx"),
        "missing": {"id": "missing", "name": "无价格酒店"},
    }
    filtered = _filter_hotels_by_budget(pool, 500)
    assert list(filtered) == ["ok"]


def test_extract_hotels_filters_model_picks_before_returning():
    pool = {
        "ok": _raw_hotel("ok", "¥4xx"),
        "over": _raw_hotel("over", "¥6xx"),
    }
    llm = _FakeLLM(["over", "ok"])
    rt = SimpleNamespace(llm=llm, tracer=Tracer(), city="杭州")

    hotels = _extract_hotels(rt, "选择结果", pool, budget=500)

    assert [hotel.id for hotel in hotels] == ["ok"]
    assert "over" not in str(llm.messages)


def test_hotel_node_retries_with_max_price_when_all_initial_hotels_over_budget(monkeypatch):
    provider = _FakeHotelProvider([_hotel("budget", "¥4xx")])
    llm = _FakeLLM(["budget"])
    rt = SimpleNamespace(
        settings=SimpleNamespace(use_real_data=False),
        providers=SimpleNamespace(hotels=provider),
        toolkit=SimpleNamespace(hotel_tools=[]),
        llm=llm,
        tracer=Tracer(),
        city="杭州",
    )
    constraints = HardConstraints(
        destination="杭州",
        start_date=date(2027, 5, 10),
        end_date=date(2027, 5, 12),
        budget_hotel_per_night=500,
    )

    def fake_run_tool_agent(*args, **kwargs):
        del args, kwargs
        return ToolLoopResult(
            final_text="只找到超预算酒店",
            steps=1,
            tool_calls=["search_hotels"],
            outputs=[
                (
                    "search_hotels",
                    json.dumps([_raw_hotel("over", "¥6xx")], ensure_ascii=False),
                )
            ],
        )

    monkeypatch.setattr(nodes, "run_tool_agent", fake_run_tool_agent)
    result = build_hotel_node(rt)({"constraints": constraints.model_dump(mode="json")})

    assert provider.calls
    assert provider.calls[0][1]["max_price"] == 500
    assert [hotel["id"] for hotel in result["hotels"]] == ["budget"]
    assert "已重搜" in result["events"][0]["text"]
    assert "预算内 1 个" in result["events"][0]["text"]


def test_hotel_node_returns_empty_and_explains_when_retry_still_has_no_budget_hotel(
    monkeypatch,
):
    # 即使数据源错误地返回了超预算酒店，节点也不能把它放进最终结果。
    provider = _FakeHotelProvider([_hotel("still-over", "¥6xx")])
    llm = _FakeLLM(["still-over"])
    rt = SimpleNamespace(
        settings=SimpleNamespace(use_real_data=False),
        providers=SimpleNamespace(hotels=provider),
        toolkit=SimpleNamespace(hotel_tools=[]),
        llm=llm,
        tracer=Tracer(),
        city="杭州",
    )
    constraints = HardConstraints(
        destination="杭州",
        start_date=date(2027, 5, 10),
        end_date=date(2027, 5, 12),
        budget_hotel_per_night=500,
    )

    def fake_run_tool_agent(*args, **kwargs):
        del args, kwargs
        return ToolLoopResult(
            final_text="没有候选",
            steps=1,
            tool_calls=["search_hotels"],
            outputs=[
                (
                    "search_hotels",
                    json.dumps([_raw_hotel("over", "¥6xx")], ensure_ascii=False),
                )
            ],
        )

    monkeypatch.setattr(nodes, "run_tool_agent", fake_run_tool_agent)
    result = build_hotel_node(rt)({"constraints": constraints.model_dump(mode="json")})

    assert result["hotels"] == []
    assert "未找到每晚 500 元内的酒店" in result["events"][0]["text"]
