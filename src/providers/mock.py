"""离线数据源。

用途：单元测试、无网络开发、演示兜底。与真实 Provider 实现同一接口，
因此切换只需改配置，Agent 层零改动。
"""

from __future__ import annotations

from datetime import UTC, date, datetime

from ..schemas import Attraction, GeoPoint, Hotel, PriceRange, SourceRef, WeatherDaily


def _src(raw_id: str) -> SourceRef:
    return SourceRef(provider="mock", fetched_at=datetime.now(UTC), raw_id=raw_id)


_MOCK_ATTRACTIONS = [
    ("西湖", 30.222741, 120.121303, "山湖田园", "杭州自然风光景点榜第3名", True),
    ("飞来峰", 30.239119, 120.101101, "历史古迹", "浙江历史古迹景点榜第3名", False),
    ("灵隐寺", 30.240999, 120.101303, "历史古迹", "杭州人文古迹榜第1名", False),
    ("西溪国家湿地公园", 30.267000, 120.070000, "自然风光", "杭州自然风光榜第5名", False),
    ("浙江省博物馆", 30.253000, 120.155000, "博物馆", "杭州博物馆榜第1名", True),
]

_MOCK_HOTELS = [
    ("杭州西湖国宾馆", 30.236, 120.135, "五星级", "¥1xxx", "近杨公堤"),
    ("杭州城中香格里拉", 30.253, 120.163, "五星级", "¥9xx", "近武林广场"),
    ("杭州西子湖四季酒店", 30.245, 120.129, "豪华型", "¥2xxx", "近曲院风荷"),
    ("杭州黄龙饭店", 30.265, 120.131, "五星级", "¥7xx", "近黄龙体育中心"),
    ("杭州维景国际大酒店", 30.257, 120.174, "五星级", "¥7xx", "近凤起路地铁站"),
]


class MockAttractionProvider:
    def search_attractions(
        self,
        city: str,
        *,
        keyword: str | None = None,
        category: str | None = None,
        poi_level: int | None = None,
        limit: int = 10,
    ) -> list[Attraction]:
        rows = _MOCK_ATTRACTIONS
        if keyword:
            rows = [r for r in rows if keyword in r[0]]
        if category:
            rows = [r for r in rows if category in r[3]]
        return [
            Attraction(
                id=f"mock-a-{i}",
                name=name,
                city=city,
                location=GeoPoint(lat=lat, lng=lng),
                category=cat,
                rank_text=rank,
                is_free=is_free,
                source=_src(f"mock-a-{i}"),
            )
            for i, (name, lat, lng, cat, rank, is_free) in enumerate(rows[:limit])
        ]


class MockHotelProvider:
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
        rows = _MOCK_HOTELS
        if near_poi:
            rows = [r for r in rows if near_poi in r[5]]
        hotels = [
            Hotel(
                id=f"mock-h-{i}",
                name=name,
                city=city,
                location=GeoPoint(lat=lat, lng=lng),
                star=star,
                price=PriceRange.parse(price),
                nearby_landmark=landmark,
                source=_src(f"mock-h-{i}"),
            )
            for i, (name, lat, lng, star, price, landmark) in enumerate(rows)
        ]
        if max_price:
            hotels = [h for h in hotels if h.price and h.price.min <= max_price]
        return hotels[:limit]


class MockWeatherProvider:
    def daily_weather(self, city: str, *, start: date, end: date) -> list[WeatherDaily]:
        out: list[WeatherDaily] = []
        day = start
        i = 0
        while day <= end:
            rainy = i % 3 == 2
            out.append(
                WeatherDaily(
                    date=day,
                    city=city,
                    condition_day="小雨" if rainy else "多云",
                    temp_min=18.0 + i,
                    temp_max=26.0 + i,
                    precipitation_prob=75 if rainy else 15,
                    wind_scale="3-4级",
                    humidity=70,
                    source=_src(f"mock-w-{i}"),
                )
            )
            day = date.fromordinal(day.toordinal() + 1)
            i += 1
        return out
