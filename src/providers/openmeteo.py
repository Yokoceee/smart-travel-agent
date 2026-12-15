"""Open-Meteo 数据源：逐日与逐小时天气。

免费、无需 key。本项目主要用它拿**降水概率**——高德天气不提供这个字段，
而行程编排恰恰最依赖它（下雨天要换室内景点）。
"""

from __future__ import annotations

from datetime import date

import httpx

from ..schemas import SourceRef, WeatherDaily, WeatherHourly
from ..schemas.common import _now

PROVIDER_NAME = "open-meteo"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"

# WMO 天气代码 → 中文描述
WMO_CODES: dict[int, str] = {
    0: "晴",
    1: "晴间多云",
    2: "多云",
    3: "阴",
    45: "雾",
    48: "雾凇",
    51: "小毛毛雨",
    53: "毛毛雨",
    55: "大毛毛雨",
    56: "冻毛毛雨",
    57: "强冻毛毛雨",
    61: "小雨",
    63: "中雨",
    65: "大雨",
    66: "冻雨",
    67: "强冻雨",
    71: "小雪",
    73: "中雪",
    75: "大雪",
    77: "雪粒",
    80: "阵雨",
    81: "中阵雨",
    82: "强阵雨",
    85: "小阵雪",
    86: "大阵雪",
    95: "雷阵雨",
    96: "雷阵雨伴冰雹",
    99: "强雷阵雨伴冰雹",
}


def describe(code: int | None) -> str | None:
    if code is None:
        return None
    return WMO_CODES.get(int(code), f"未知({code})")


class OpenMeteoWeatherProvider:
    def __init__(self, timeout: float = 20.0) -> None:
        self._timeout = timeout
        self._coord_cache: dict[str, tuple[float, float]] = {}

    # ---- 地理编码：把城市名转成坐标 ----

    def geocode(self, city: str) -> tuple[float, float]:
        if city in self._coord_cache:
            return self._coord_cache[city]
        resp = httpx.get(
            GEOCODE_URL,
            params={"name": city, "count": 1, "language": "zh", "format": "json"},
            timeout=self._timeout,
        )
        resp.raise_for_status()
        results = resp.json().get("results") or []
        if not results:
            raise ValueError(f"无法解析城市坐标: {city}")
        lat = float(results[0]["latitude"])
        lng = float(results[0]["longitude"])
        self._coord_cache[city] = (lat, lng)
        return (lat, lng)

    # ---- 天气 ----

    def fetch(self, city: str, *, start, end) -> tuple[list[WeatherDaily], list[WeatherHourly]]:
        lat, lng = self.geocode(city)
        # forecast_days 是「从今天起算的天数」，不是行程天数。
        # 之前按行程长度取值，导致行程在 14 天后出发时取到的预报覆盖不到行程日期。
        horizon = max(1, (end - date.today()).days + 1)
        forecast_days = min(16, horizon)  # Open-Meteo 免费档上限 16 天
        resp = httpx.get(
            FORECAST_URL,
            params={
                "latitude": lat,
                "longitude": lng,
                "daily": ",".join(
                    [
                        "weather_code",
                        "temperature_2m_max",
                        "temperature_2m_min",
                        "precipitation_probability_max",
                        "precipitation_sum",
                        "wind_speed_10m_max",
                        "uv_index_max",
                    ]
                ),
                "hourly": ",".join(
                    [
                        "temperature_2m",
                        "precipitation_probability",
                        "precipitation",
                    ]
                ),
                "timezone": "Asia/Shanghai",
                "forecast_days": forecast_days,
            },
            timeout=self._timeout,
        )
        resp.raise_for_status()
        data = resp.json()

        daily_raw = data.get("daily") or {}
        daily: list[WeatherDaily] = []
        for i, day_str in enumerate(daily_raw.get("time") or []):
            day = _parse_date(day_str)
            if day is None or day < start or day > end:
                continue
            daily.append(
                WeatherDaily(
                    date=day,
                    city=city,
                    condition_day=describe(_pick(daily_raw.get("weather_code"), i)),
                    temp_min=_pick(daily_raw.get("temperature_2m_min"), i),
                    temp_max=_pick(daily_raw.get("temperature_2m_max"), i),
                    precipitation_prob=_as_int(
                        _pick(daily_raw.get("precipitation_probability_max"), i)
                    ),
                    precipitation_mm=_pick(daily_raw.get("precipitation_sum"), i),
                    uv_index=_pick(daily_raw.get("uv_index_max"), i),
                    source=SourceRef(provider=PROVIDER_NAME, fetched_at=_now()),
                )
            )

        hourly_raw = data.get("hourly") or {}
        hourly: list[WeatherHourly] = []
        for i, ts in enumerate(hourly_raw.get("time") or []):
            if not isinstance(ts, str) or "T" not in ts:
                continue
            day = _parse_date(ts.split("T")[0])
            if day is None or day < start or day > end:
                continue
            hourly.append(
                WeatherHourly(
                    datetime=ts,
                    temp=_pick(hourly_raw.get("temperature_2m"), i),
                    precipitation_prob=_as_int(
                        _pick(hourly_raw.get("precipitation_probability"), i)
                    ),
                    precipitation_mm=_pick(hourly_raw.get("precipitation"), i),
                    source=SourceRef(provider=PROVIDER_NAME, fetched_at=_now()),
                )
            )
        return daily, hourly

    def daily_weather(self, city: str, *, start, end) -> list[WeatherDaily]:
        daily, _ = self.fetch(city, start=start, end=end)
        return daily


def _pick(seq: object, index: int) -> object:
    if isinstance(seq, list) and 0 <= index < len(seq):
        return seq[index]
    return None


def _as_int(value: object) -> int | None:
    if value is None:
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def _parse_date(text: object) -> date | None:
    if not isinstance(text, str):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None
