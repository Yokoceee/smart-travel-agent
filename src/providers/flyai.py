"""飞猪 FlyAI 数据源。

通过官方 CLI (@fly-ai/flyai-cli) 访问飞猪 MCP 服务，覆盖景点与酒店。
CLI 输出单行 JSON 到 stdout，错误与提示到 stderr。

已知限制（2026-09 实测）：免费档的酒店价格是脱敏档位（¥3xx），评分字段为空。
"""

from __future__ import annotations

import json
import subprocess
from datetime import UTC, date, datetime

from ..config import NODE_BIN, NODE_EXE, NODE_MODULES, subprocess_env
from ..schemas import Attraction, GeoPoint, Hotel, PriceRange, SourceRef
from ..schemas.attraction import TicketInfo

PROVIDER_NAME = "fliggy"
_TIMEOUT = 60


class FlyAIError(RuntimeError):
    pass


class FlyAIRiskControlError(FlyAIError):
    """被飞猪风控拦截。

    免费档对调用频率有风控，短时间大量请求会返回 403。
    这不是代码问题，等一段时间会自动恢复；期间可切到离线数据源继续开发。
    """


def _raise_for_risk_control(stderr: str) -> None:
    lowered = stderr.lower()
    if "403" in stderr or "risk control" in lowered:
        raise FlyAIRiskControlError(
            "飞猪 MCP 被风控拦截（HTTP 403）。免费档对调用频率有限制，"
            "通常是短时间请求过多所致，等待一段时间会自动恢复。\n"
            "临时替代方案：把 DATA_MODE 设为 mock，用离线数据继续开发。\n"
            f"原始信息：{stderr.strip()[:200]}"
        )


def _resolve_cli() -> list[str]:
    """定位 CLI 入口。优先直接跑 bundle，避免 Windows 的 .cmd 包装与执行策略问题。"""
    bundle = NODE_MODULES / "@fly-ai" / "flyai-cli" / "dist" / "flyai-bundle.cjs"
    if NODE_EXE.exists() and bundle.exists():
        return [str(NODE_EXE), str(bundle)]
    cmd = NODE_BIN / "flyai.cmd"
    if cmd.exists():
        return [str(cmd)]
    raise FlyAIError(
        "未找到 flyai CLI。请先运行 scripts/setup_node.ps1，再执行 npm i -g @fly-ai/flyai-cli"
    )


def _run(args: list[str]) -> dict:
    proc = subprocess.run(
        _resolve_cli() + args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=_TIMEOUT,
        env=subprocess_env(),
    )
    stdout = (proc.stdout or "").strip()
    if not stdout:
        _raise_for_risk_control(proc.stderr or "")
        raise FlyAIError(
            f"flyai 无输出 (exit={proc.returncode}): {(proc.stderr or '').strip()[:300]}"
        )
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise FlyAIError(f"flyai 输出不是合法 JSON: {stdout[:300]}") from exc

    status = payload.get("status")
    if status not in (0, None):
        raise FlyAIError(f"flyai 返回错误 status={status}: {payload.get('message')}")
    return payload


def _items(payload: dict) -> list[dict]:
    data = payload.get("data") or {}
    items = data.get("itemList")
    return items if isinstance(items, list) else []


def _source(raw_id: str | None, url: str | None = None) -> SourceRef:
    return SourceRef(
        provider=PROVIDER_NAME,
        fetched_at=datetime.now(UTC),
        raw_id=raw_id,
        url=url,
    )


def _as_float(v: object) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


class FlyAIAttractionProvider:
    def search_attractions(
        self,
        city: str,
        *,
        keyword: str | None = None,
        category: str | None = None,
        poi_level: int | None = None,
        limit: int = 10,
    ) -> list[Attraction]:
        args = ["search-poi", "--city-name", city]
        if keyword:
            args += ["--keyword", keyword]
        if category:
            args += ["--category", category]
        if poi_level:
            args += ["--poi-level", str(poi_level)]

        raw_items = _items(_run(args))
        out: list[Attraction] = []
        for it in raw_items[:limit]:
            lat, lng = _as_float(it.get("latitude")), _as_float(it.get("longitude"))
            if lat is None or lng is None:
                continue
            free_status = it.get("freePoiStatus")
            ticket_raw = it.get("ticketInfo")
            out.append(
                Attraction(
                    id=str(it.get("id") or it.get("name")),
                    name=it.get("name") or "",
                    city=city,
                    address=it.get("address"),
                    location=GeoPoint(lat=lat, lng=lng),
                    category=it.get("category"),
                    description=it.get("description"),
                    rank_text=it.get("listRank"),
                    is_free=(free_status == "FREE") if free_status else None,
                    ticket=TicketInfo(
                        raw=str(ticket_raw) if ticket_raw else None,
                        is_free=(free_status == "FREE") if free_status else None,
                    )
                    if (ticket_raw or free_status)
                    else None,
                    images=[it["mainPic"]] if it.get("mainPic") else [],
                    booking_url=it.get("jumpUrl"),
                    source=_source(str(it.get("id") or ""), it.get("jumpUrl")),
                )
            )
        return out


class FlyAIHotelProvider:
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
        args = [
            "search-hotel",
            "--dest-name",
            city,
            "--check-in-date",
            checkin.isoformat(),
            "--check-out-date",
            checkout.isoformat(),
        ]
        if near_poi:
            args += ["--poi-name", near_poi]
        if keywords:
            args += ["--key-words", keywords]
        if hotel_types:
            args += ["--hotel-types", hotel_types]
        if stars:
            args += ["--hotel-stars", str(stars)]
        if max_price:
            args += ["--max-price", str(max_price)]
        if sort:
            args += ["--sort", sort]

        raw_items = _items(_run(args))
        out: list[Hotel] = []
        for it in raw_items[:limit]:
            lat, lng = _as_float(it.get("latitude")), _as_float(it.get("longitude"))
            if lat is None or lng is None:
                continue
            out.append(
                Hotel(
                    id=str(it.get("shId") or it.get("name")),
                    name=it.get("name") or "",
                    city=city,
                    address=it.get("address"),
                    location=GeoPoint(lat=lat, lng=lng),
                    star=it.get("star"),
                    brand=it.get("brandName"),
                    price=PriceRange.parse(it.get("price")),
                    rating=_as_float(it.get("rate")),
                    nearby_landmark=it.get("interestsPoi"),
                    decoration_year=str(it["decorationTime"]) if it.get("decorationTime") else None,
                    images=[it["mainPic"]] if it.get("mainPic") else [],
                    detail_url=it.get("detailUrl"),
                    source=_source(str(it.get("shId") or ""), it.get("detailUrl")),
                )
            )
        return out
