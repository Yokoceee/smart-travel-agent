"""旅行相关的 LLM 工具集合。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from typing import Any

from langchain_core.tools import BaseTool, tool

from ..providers import Providers


def _dumps(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


def _attraction_brief(a) -> dict[str, Any]:
    """裁剪景点字段。只给模型真正用于决策的信息，避免无谓的 token 消耗。"""
    return {
        "id": a.id,
        "name": a.name,
        "category": a.category,
        "address": a.address,
        "lat": round(a.location.lat, 6),
        "lng": round(a.location.lng, 6),
        "rank": a.rank_text,
        "is_free": a.is_free,
        "description": (a.description or "")[:160],
        "opening_hours": a.opening_hours,
        "closed_days": a.closed_days,
        "suggest_duration_min": a.suggest_duration_min,
        "image": a.images[0] if a.images else None,
    }


def _hotel_brief(h) -> dict[str, Any]:
    price = None
    if h.price:
        price = {"raw": h.price.raw, "min": h.price.min, "max": h.price.max}
    return {
        "id": h.id,
        "name": h.name,
        "star": h.star,
        "price": price,
        "rating": h.rating,
        "address": h.address,
        "lat": round(h.location.lat, 6),
        "lng": round(h.location.lng, 6),
        "nearby_landmark": h.nearby_landmark,
        "image": h.images[0] if h.images else None,
        "detail_url": h.detail_url,
    }


@dataclass
class TravelToolkit:
    """一次性构建好的工具集合，按 Agent 分发。"""

    attraction_tools: list[BaseTool]
    hotel_tools: list[BaseTool]
    all_tools: list[BaseTool]


def build_toolkit(providers: Providers, *, city: str = "") -> TravelToolkit:
    """按数据源装配工具。

    city 作为默认值绑定进工具，减少模型需要填的参数，也避免它把城市填错。
    """

    @tool
    def search_attractions(
        keyword: str = "",
        category: str = "",
        limit: int = 8,
    ) -> str:
        """搜索目的地的景点候选。可按关键词或类别过滤。

        Args:
            keyword: 景点名称关键词，留空表示不限。
            category: 景点类别，例如 自然风光、历史古迹、主题乐园、博物馆。
            limit: 最多返回几条。
        """
        items = providers.attractions.search_attractions(
            city,
            keyword=keyword or None,
            category=category or None,
            limit=max(1, min(limit, 20)),
        )
        return _dumps([_attraction_brief(a) for a in items])

    @tool
    def search_hotels(
        checkin: str,
        checkout: str,
        near_poi: str = "",
        stars: str = "",
        max_price: int = 0,
        sort: str = "",
        limit: int = 8,
    ) -> str:
        """搜索住宿候选。

        Args:
            checkin: 入住日期，格式 YYYY-MM-DD。
            checkout: 退房日期，格式 YYYY-MM-DD。
            near_poi: 希望靠近的景点或地标名称，例如 西湖。
            stars: 星级过滤，例如 "5" 或 "4,5"。
            max_price: 每晚最高价，0 表示不限。
            sort: 排序方式，可选 distance_asc、price_asc、price_desc、rate_desc。
            limit: 最多返回几条。
        """
        items = providers.hotels.search_hotels(
            city,
            checkin=date.fromisoformat(checkin),
            checkout=date.fromisoformat(checkout),
            near_poi=near_poi or None,
            stars=stars or None,
            max_price=max_price or None,
            sort=sort or None,
            limit=max(1, min(limit, 20)),
        )
        if max_price and not sort:
            # 数据源的默认排序把便宜酒店排在前面，模型容易直接挑最便宜的那家。
            # 用户给了预算就是想花在这个区间，所以按价格从高到低重排候选，
            # 让贴近预算上限的选项先出现。不额外发请求。
            items.sort(key=lambda h: -(h.price.min if h.price else 0))
        return _dumps([_hotel_brief(h) for h in items])

    @tool
    def measure_commute(
        origin_lat: float,
        origin_lng: float,
        dest_lat: float,
        dest_lng: float,
        mode: str = "transit",
        target_name: str = "",
    ) -> str:
        """测量两点之间的真实通勤距离与时间。用于判断行程是否排得下。

        Args:
            origin_lat: 起点纬度。
            origin_lng: 起点经度。
            dest_lat: 终点纬度。
            dest_lng: 终点经度。
            mode: 交通方式，可选 transit（公交地铁）、walking（步行）、driving（驾车）。
            target_name: 终点名称，仅用于标注。
        """
        if providers.route is None:
            return _dumps({"error": "当前数据源不支持路径规划（mock 模式）"})
        info = providers.route.commute(
            (origin_lat, origin_lng),
            (dest_lat, dest_lng),
            target_name=target_name,
            mode=mode if mode in {"transit", "walking", "driving"} else "transit",
        )
        return _dumps(
            {
                "target": info.target_name,
                "mode": info.mode,
                "distance_m": info.distance_m,
                "duration_min": info.duration_min,
            }
        )

    attraction_tools: list[BaseTool] = [search_attractions, measure_commute]
    hotel_tools: list[BaseTool] = [search_hotels, measure_commute]
    return TravelToolkit(
        attraction_tools=attraction_tools,
        hotel_tools=hotel_tools,
        all_tools=[search_attractions, search_hotels, measure_commute],
    )
