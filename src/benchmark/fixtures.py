"""受控的国内旅行测试数据。

这些数据用于固定条件下的相对比较，不是实时景点/酒店/天气快照。
每个用例都从同一数据源接口返回数据，因此单 Agent、多 Agent、完整系统
看到的外部信息完全一致。
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from ..providers import Providers
from ..schemas import (
    Attraction,
    CommuteInfo,
    GeoPoint,
    Hotel,
    PriceRange,
    SourceRef,
    WeatherDaily,
)
from .models import BenchmarkCase

_FIXED_FETCHED_AT = datetime(2027, 1, 1, tzinfo=UTC)
_ATTRACTION_OFFSETS = (
    (0.010, 0.012),
    (-0.012, 0.015),
    (0.018, -0.011),
    (-0.017, -0.014),
    (0.024, 0.022),
    (-0.025, 0.009),
    (0.006, -0.028),
    (-0.008, 0.027),
)
_HOTEL_TEMPLATES = (
    ("轻居酒店", "经济型", "¥2xx", 4.2),
    ("悦居酒店", "经济型", "¥3xx", 4.4),
    ("云栖酒店", "四星级", "¥4xx", 4.6),
    ("臻选酒店", "四星级", "¥4xx", 4.5),
    ("雅致酒店", "精品型", "¥5xx", 4.7),
    ("花园酒店", "五星级", "¥6xx", 4.8),
    ("国际酒店", "五星级", "¥8xx", 4.9),
    ("度假酒店", "豪华型", "¥1xxx", 4.8),
)
_MONTHLY_HIGH = (4, 6, 11, 18, 24, 28, 31, 30, 26, 20, 13, 6)


@dataclass(frozen=True)
class CityProfile:
    slug: str
    center: tuple[float, float]
    climate_offset: float
    attractions: tuple[tuple[str, str, bool, tuple[str, ...]], ...]
    hotel_landmarks: tuple[str, ...]


CITY_PROFILES: dict[str, CityProfile] = {
    "北京": CityProfile(
        "beijing",
        (39.9042, 116.4074),
        0,
        (
            ("故宫博物院", "博物馆", False, ("周一",)),
            ("天坛公园", "历史古迹", True, ()),
            ("颐和园", "自然风光", True, ()),
            ("中国国家博物馆", "博物馆", False, ("周一",)),
            ("八达岭长城", "历史古迹", True, ()),
            ("南锣鼓巷", "人文历史", True, ()),
            ("北京环球影城", "主题乐园", True, ()),
            ("什刹海", "自然风光", True, ()),
        ),
        ("前门", "王府井", "西单", "国贸", "鼓楼", "中关村", "南站", "朝阳门"),
    ),
    "上海": CityProfile(
        "shanghai",
        (31.2304, 121.4737),
        3,
        (
            ("上海博物馆", "博物馆", False, ("周一",)),
            ("外滩", "城市地标", True, ()),
            ("豫园", "历史古迹", True, ()),
            ("上海科技馆", "博物馆", False, ("周一",)),
            ("东方明珠", "城市地标", False, ()),
            ("朱家角古镇", "人文历史", True, ()),
            ("武康路历史街区", "人文历史", True, ()),
            ("上海迪士尼乐园", "主题乐园", True, ()),
        ),
        ("人民广场", "外滩", "静安寺", "陆家嘴", "徐家汇", "虹桥", "浦东", "新天地"),
    ),
    "杭州": CityProfile(
        "hangzhou",
        (30.2741, 120.1551),
        3,
        (
            ("西湖", "自然风光", True, ()),
            ("灵隐寺", "历史古迹", True, ()),
            ("浙江省博物馆", "博物馆", False, ("周一",)),
            ("西溪国家湿地公园", "自然风光", True, ()),
            ("中国丝绸博物馆", "博物馆", False, ("周一",)),
            ("宋城", "主题乐园", True, ()),
            ("良渚博物院", "博物馆", False, ("周一",)),
            ("河坊街", "人文历史", True, ()),
        ),
        ("西湖", "灵隐寺", "武林广场", "西溪", "钱江新城", "湖滨", "杭州东站", "龙井"),
    ),
    "成都": CityProfile(
        "chengdu",
        (30.5728, 104.0668),
        2,
        (
            ("熊猫基地", "自然风光", True, ()),
            ("武侯祠", "历史古迹", True, ()),
            ("杜甫草堂", "人文历史", True, ()),
            ("成都博物馆", "博物馆", False, ("周一",)),
            ("宽窄巷子", "人文历史", True, ()),
            ("都江堰", "自然风光", True, ()),
            ("金沙遗址博物馆", "博物馆", False, ("周一",)),
            ("春熙路", "城市地标", True, ()),
        ),
        ("春熙路", "天府广场", "宽窄巷子", "武侯祠", "熊猫基地", "成都东站", "太古里", "人民公园"),
    ),
    "西安": CityProfile(
        "xian",
        (34.3416, 108.9398),
        0,
        (
            ("兵马俑", "历史古迹", True, ()),
            ("陕西历史博物馆", "博物馆", False, ("周一",)),
            ("大雁塔", "历史古迹", True, ()),
            ("西安城墙", "历史古迹", True, ()),
            ("回民街", "人文历史", True, ()),
            ("大明宫国家遗址公园", "历史古迹", True, ()),
            ("西安博物院", "博物馆", False, ("周一",)),
            ("华清宫", "历史古迹", True, ()),
        ),
        ("钟楼", "大雁塔", "回民街", "南门", "小寨", "西安北站", "曲江", "高新"),
    ),
    "广州": CityProfile(
        "guangzhou",
        (23.1291, 113.2644),
        6,
        (
            ("广东省博物馆", "博物馆", False, ("周一",)),
            ("沙面岛", "人文历史", True, ()),
            ("陈家祠", "历史古迹", True, ()),
            ("白云山", "自然风光", True, ()),
            ("广州塔", "城市地标", False, ()),
            ("北京路步行街", "人文历史", True, ()),
            ("南越王博物院", "博物馆", False, ("周一",)),
            ("长隆野生动物世界", "主题乐园", True, ()),
        ),
        ("珠江新城", "北京路", "陈家祠", "沙面", "广州塔", "天河城", "广州南站", "白云山"),
    ),
    "厦门": CityProfile(
        "xiamen",
        (24.4798, 118.0894),
        6,
        (
            ("鼓浪屿", "自然风光", True, ()),
            ("厦门大学", "人文历史", True, ()),
            ("南普陀寺", "历史古迹", True, ()),
            ("厦门科技馆", "博物馆", False, ("周一",)),
            ("曾厝垵", "人文历史", True, ()),
            ("胡里山炮台", "历史古迹", True, ()),
            ("厦门园林植物园", "自然风光", True, ()),
            ("华侨博物院", "博物馆", False, ("周一",)),
        ),
        ("中山路", "鼓浪屿", "厦门大学", "曾厝垵", "环岛路", "厦门北站", "五缘湾", "会展中心"),
    ),
    "青岛": CityProfile(
        "qingdao",
        (36.0671, 120.3826),
        -1,
        (
            ("栈桥", "城市地标", True, ()),
            ("青岛啤酒博物馆", "博物馆", False, ()),
            ("八大关", "人文历史", True, ()),
            ("青岛海底世界", "博物馆", False, ()),
            ("崂山", "自然风光", True, ()),
            ("青岛博物馆", "博物馆", False, ("周一",)),
            ("小鱼山公园", "自然风光", True, ()),
            ("台东步行街", "人文历史", True, ()),
        ),
        ("栈桥", "五四广场", "八大关", "台东", "崂山", "青岛站", "奥帆中心", "李村"),
    ),
}


@dataclass
class FixtureData:
    attractions: list[Attraction]
    hotels: list[Hotel]
    weather: list[WeatherDaily]

    @property
    def attraction_by_id(self) -> dict[str, Attraction]:
        return {item.id: item for item in self.attractions}

    @property
    def hotel_by_id(self) -> dict[str, Hotel]:
        return {item.id: item for item in self.hotels}

    @property
    def weather_by_date(self) -> dict[date, WeatherDaily]:
        return {item.date: item for item in self.weather}


def _source(raw_id: str) -> SourceRef:
    return SourceRef(
        provider="benchmark_fixture",
        fetched_at=_FIXED_FETCHED_AT,
        raw_id=raw_id,
    )


def build_fixture(case: BenchmarkCase) -> FixtureData:
    """按用例生成一份固定、可复现的景点/酒店/天气数据。"""

    profile = CITY_PROFILES.get(case.city)
    if profile is None:
        raise ValueError(f"Benchmark 没有城市 «{case.city}» 的受控数据")

    center_lat, center_lng = profile.center
    attractions: list[Attraction] = []
    for index, (name, category, is_outdoor, closed_days) in enumerate(profile.attractions):
        d_lat, d_lng = _ATTRACTION_OFFSETS[index % len(_ATTRACTION_OFFSETS)]
        attraction_id = f"bench-{profile.slug}-a-{index + 1:02d}"
        attractions.append(
            Attraction(
                id=attraction_id,
                name=name,
                city=case.city,
                address=f"{case.city}市测试区{name}",
                location=GeoPoint(lat=center_lat + d_lat, lng=center_lng + d_lng),
                category=category,
                description=f"受控测试景点：{name}",
                rank_text=f"{case.city}{category}榜第{index + 1}名",
                is_free=index % 3 == 0,
                suggest_duration_min=90 + (index % 3) * 30,
                is_outdoor=is_outdoor,
                closed_days=list(closed_days),
                source=_source(attraction_id),
            )
        )

    hotels: list[Hotel] = []
    for index, ((suffix, star, price_raw, rating), landmark) in enumerate(
        zip(_HOTEL_TEMPLATES, profile.hotel_landmarks, strict=True)
    ):
        d_lat, d_lng = _ATTRACTION_OFFSETS[(index + 2) % len(_ATTRACTION_OFFSETS)]
        hotel_id = f"bench-{profile.slug}-h-{index + 1:02d}"
        hotels.append(
            Hotel(
                id=hotel_id,
                name=f"{case.city}{landmark}{suffix}",
                city=case.city,
                address=f"{case.city}市{landmark}商圈",
                location=GeoPoint(lat=center_lat + d_lat * 0.6, lng=center_lng + d_lng * 0.6),
                star=star,
                price=PriceRange.parse(price_raw),
                rating=rating,
                nearby_landmark=f"近{landmark}",
                source=_source(hotel_id),
            )
        )

    weather: list[WeatherDaily] = []
    for offset, precipitation_prob in enumerate(case.weather_probabilities):
        day = case.constraints.start_date + timedelta(days=offset)
        high = _MONTHLY_HIGH[day.month - 1] + profile.climate_offset
        if precipitation_prob >= 60:
            high -= 2
            condition = "小雨"
        elif precipitation_prob >= 30:
            condition = "晴间多云"
        else:
            condition = "多云"
        weather.append(
            WeatherDaily(
                date=day,
                city=case.city,
                condition_day=condition,
                temp_min=float(high - 7),
                temp_max=float(high),
                precipitation_prob=precipitation_prob,
                wind_scale="3-4级",
                humidity=75 if precipitation_prob >= 60 else 55,
                source=_source(f"{profile.slug}-w-{offset + 1}"),
            )
        )

    return FixtureData(attractions=attractions, hotels=hotels, weather=weather)


class ReplayAttractionProvider:
    def __init__(self, data: FixtureData) -> None:
        self._data = data

    def search_attractions(
        self,
        city: str,
        *,
        keyword: str | None = None,
        category: str | None = None,
        poi_level: int | None = None,
        limit: int = 10,
    ) -> list[Attraction]:
        del city, poi_level
        rows = list(self._data.attractions)
        if keyword:
            needle = keyword.strip().lower()
            rows = [
                row
                for row in rows
                if needle in row.name.lower()
                or needle in (row.category or "").lower()
                or needle in (row.description or "").lower()
            ]
        if category:
            needle = category.strip().lower()
            rows = [
                row
                for row in rows
                if needle in (row.category or "").lower()
                or (row.category or "").lower() in needle
            ]
        return rows[: max(1, min(limit, 20))]


def _star_number(value: str | None) -> int | None:
    if not value:
        return None
    text = value.strip()
    digits = re.findall(r"\d", text)
    if digits:
        return int(digits[0])
    if "五星" in text or "豪华" in text:
        return 5
    if "四星" in text:
        return 4
    if "三星" in text or "经济" in text or "精品" in text:
        return 3
    return None


class ReplayHotelProvider:
    def __init__(self, data: FixtureData) -> None:
        self._data = data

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
        del city, checkin, checkout, keywords, hotel_types
        rows = list(self._data.hotels)
        if near_poi:
            needle = near_poi.strip()
            rows = [
                row
                for row in rows
                if needle in row.name
                or needle in (row.nearby_landmark or "")
                or (row.nearby_landmark or "").removeprefix("近") in needle
            ]
        if stars:
            wanted = {int(x) for x in re.findall(r"\d", stars)}
            if not wanted:
                number = _star_number(stars)
                wanted = {number} if number is not None else set()
            if wanted:
                rows = [row for row in rows if _star_number(row.star) in wanted]
        if max_price:
            rows = [row for row in rows if row.price and row.price.min <= max_price]

        if sort == "price_asc":
            rows.sort(key=lambda row: row.price.min if row.price else 10**9)
        elif sort == "price_desc":
            rows.sort(key=lambda row: -(row.price.min if row.price else 0))
        elif sort == "rate_desc":
            rows.sort(key=lambda row: -(row.rating or 0))

        return rows[: max(1, min(limit, 20))]


class ReplayWeatherProvider:
    def __init__(self, data: FixtureData) -> None:
        self._data = data

    def daily_weather(self, city: str, *, start: date, end: date) -> list[WeatherDaily]:
        del city
        return [item for item in self._data.weather if start <= item.date <= end]


def _haversine_m(origin: tuple[float, float], destination: tuple[float, float]) -> int:
    lat1, lng1 = map(math.radians, origin)
    lat2, lng2 = map(math.radians, destination)
    d_lat = lat2 - lat1
    d_lng = lng2 - lng1
    value = (
        math.sin(d_lat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(d_lng / 2) ** 2
    )
    return int(6_371_000 * 2 * math.atan2(math.sqrt(value), math.sqrt(1 - value)))


class ReplayRouteProvider:
    def commute(
        self,
        origin: tuple[float, float],
        destination: tuple[float, float],
        *,
        target_name: str = "",
        mode: str = "transit",
    ) -> CommuteInfo:
        straight = _haversine_m(origin, destination)
        distance_m = int(straight * 1.35)
        meters_per_minute = {"walking": 80, "transit": 250, "driving": 500}.get(mode, 250)
        duration_min = max(5, math.ceil(distance_m / meters_per_minute))
        return CommuteInfo(
            target_name=target_name,
            mode=mode,
            distance_m=distance_m,
            duration_min=duration_min,
            source=SourceRef(provider="benchmark_fixture", fetched_at=_FIXED_FETCHED_AT),
        )


def build_replay_providers(case: BenchmarkCase, fixture: FixtureData | None = None) -> Providers:
    data = fixture or build_fixture(case)
    return Providers(
        attractions=ReplayAttractionProvider(data),
        hotels=ReplayHotelProvider(data),
        weather=ReplayWeatherProvider(data),
        route=ReplayRouteProvider(),
    )


def city_profile(city: str) -> CityProfile:
    if city not in CITY_PROFILES:
        raise ValueError(f"未定义城市数据：{city}")
    return CITY_PROFILES[city]


def fixture_debug_dict(data: FixtureData) -> dict[str, Any]:
    """测试与排查时查看数据规模，不用于评分。"""

    return {
        "attractions": len(data.attractions),
        "hotels": len(data.hotels),
        "weather_days": len(data.weather),
    }
