"""组合数据源：把多个来源合并成一份更完整的输出。"""

from __future__ import annotations

from datetime import date

from ..schemas import WeatherDaily


class CompositeWeatherProvider:
    """以主源为基础，用叠加源补齐字段。

    分工：
    - Open-Meteo 提供降水概率、UV、小时级数据（高德没有这些）
    - 高德提供中文天气现象与风力描述（Open-Meteo 的 WMO 代码翻译较为机械）
    """

    def __init__(self, primary, overlay) -> None:
        self._primary = primary
        self._overlay = overlay

    def daily_weather(self, city: str, *, start: date, end: date) -> list[WeatherDaily]:
        merged = {d.date: d for d in self._primary.daily_weather(city, start=start, end=end)}
        try:
            overlay_items = self._overlay.daily_weather(city, start=start, end=end)
        except Exception:  # noqa: BLE001 — 叠加源不可用时不应影响主流程
            overlay_items = []

        for ov in overlay_items:
            base = merged.get(ov.date)
            if base is None:
                merged[ov.date] = ov
                continue
            if ov.condition_day:
                base.condition_day = ov.condition_day
            if ov.condition_night:
                base.condition_night = ov.condition_night
            if ov.wind_direction:
                base.wind_direction = ov.wind_direction
            if ov.wind_scale:
                base.wind_scale = ov.wind_scale
            # 主源缺温度时才用叠加源
            if base.temp_max is None:
                base.temp_max = ov.temp_max
            if base.temp_min is None:
                base.temp_min = ov.temp_min

        return [merged[k] for k in sorted(merged)]

    def fetch(self, city: str, *, start: date, end: date):
        """透传主源的逐日+逐小时查询（叠加源没有小时级数据）。"""
        if hasattr(self._primary, "fetch"):
            return self._primary.fetch(city, start=start, end=end)
        return self.daily_weather(city, start=start, end=end), []
