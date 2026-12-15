"""天气数据模型。"""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field

from .common import SourceRef


class WeatherDaily(BaseModel):
    date: date
    city: str

    condition_day: str | None = None
    condition_night: str | None = None
    temp_min: float | None = None
    temp_max: float | None = None

    precipitation_prob: int | None = Field(default=None, ge=0, le=100)
    precipitation_mm: float | None = None
    wind_direction: str | None = None
    wind_scale: str | None = None
    humidity: int | None = None
    uv_index: float | None = None

    source: SourceRef

    @property
    def is_rainy(self) -> bool:
        return (self.precipitation_prob or 0) >= 60

    @property
    def is_extreme_heat(self) -> bool:
        return self.temp_max is not None and self.temp_max >= 35


class WeatherHourly(BaseModel):
    datetime: str
    temp: float | None = None
    precipitation_prob: int | None = None
    precipitation_mm: float | None = None
    source: SourceRef


class WeatherBundle(BaseModel):
    """天气 Agent 的完整输出。"""

    city: str
    start_date: date
    end_date: date
    daily: list[WeatherDaily] = Field(default_factory=list)
    hourly: list[WeatherHourly] = Field(default_factory=list)
    alerts: list[str] = Field(default_factory=list)
    summary: str | None = None

    def for_date(self, day: date) -> WeatherDaily | None:
        return next((d for d in self.daily if d.date == day), None)
