"""通用基础模型：坐标、价格区间、来源标注。"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from pydantic import BaseModel, Field, field_validator


def _now() -> datetime:
    return datetime.now(UTC)


class GeoPoint(BaseModel):
    """经纬度。国内坐标系为 GCJ-02（高德与飞猪均使用）。"""

    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)

    @field_validator("lat", "lng", mode="before")
    @classmethod
    def _coerce_numeric(cls, v: object) -> object:
        # 飞猪返回的是字符串型经纬度
        if isinstance(v, str):
            return float(v)
        return v

    def as_tuple(self) -> tuple[float, float]:
        return (self.lat, self.lng)


class SourceRef(BaseModel):
    """数据来源标注。每个结果都必须可追溯到具体数据源与获取时间。"""

    provider: str  # fliggy | amap | open-meteo | mock
    fetched_at: datetime = Field(default_factory=_now)
    raw_id: str | None = None
    url: str | None = None


_MASKED_PRICE_RE = re.compile(r"^¥?\s*(\d+)(x+)$", re.IGNORECASE)
_PLAIN_PRICE_RE = re.compile(r"^¥?\s*(\d+)$")


class PriceRange(BaseModel):
    """价格区间。

    飞猪免费档返回的价格是脱敏的，形如 ``¥3xx`` / ``¥1xxx``，
    语义是「档位」而非精确金额，因此统一建模为区间。
    """

    min: int
    max: int
    raw: str
    currency: str = "CNY"
    is_estimated: bool = True

    @property
    def mid(self) -> int:
        return (self.min + self.max) // 2

    @classmethod
    def parse(cls, text: str | None) -> PriceRange | None:
        """把 ``¥3xx`` 解析成 [300, 399]；把 ``¥580`` 解析成 [580, 580]。"""
        if not text:
            return None
        raw = str(text).strip()

        masked = _MASKED_PRICE_RE.match(raw)
        if masked:
            prefix, xs = masked.group(1), masked.group(2)
            scale = 10 ** len(xs)
            low = int(prefix) * scale
            return cls(min=low, max=low + scale - 1, raw=raw, is_estimated=True)

        plain = _PLAIN_PRICE_RE.match(raw)
        if plain:
            value = int(plain.group(1))
            return cls(min=value, max=value, raw=raw, is_estimated=False)

        return None
