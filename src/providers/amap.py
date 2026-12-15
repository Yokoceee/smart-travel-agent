"""高德数据源：天气、路径规划、POI 检索与详情。

通过官方 MCP server（@amap/amap-maps-mcp-server）以 stdio 方式接入。

坐标约定：本项目内部统一用 GeoPoint(lat, lng)，
而高德的工具参数与返回值都使用「经度,纬度」，所有转换都集中在 _lnglat() 里。
"""

from __future__ import annotations

import atexit
import threading
from datetime import UTC, date, datetime
from typing import Any

from ..config import NODE_EXE, NODE_MODULES, subprocess_env
from ..schemas import CommuteInfo, GeoPoint, SourceRef, WeatherDaily
from .mcp_stdio import MCPError, StdioMCPClient

PROVIDER_NAME = "amap"


class AMapError(RuntimeError):
    pass


def _lnglat(point: GeoPoint | tuple[float, float]) -> str:
    """把内部坐标转成高德要求的「经度,纬度」字符串。

    接受 GeoPoint 或 (lat, lng) 元组。
    """
    if isinstance(point, GeoPoint):
        lat, lng = point.lat, point.lng
    else:
        lat, lng = point
    return f"{lng:.6f},{lat:.6f}"


def _source(raw_id: str | None = None) -> SourceRef:
    return SourceRef(provider=PROVIDER_NAME, fetched_at=datetime.now(UTC), raw_id=raw_id)


def _to_int(value: Any) -> int | None:
    if value in (None, "", []):
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _to_float(value: Any) -> float | None:
    if value in (None, "", []):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class AMapClient:
    """高德 MCP 会话。内部持有一个长连接子进程，线程安全。"""

    _instance: AMapClient | None = None
    _instance_lock = threading.Lock()

    def __init__(self, api_key: str, timeout: float = 60.0) -> None:
        if not api_key:
            raise AMapError("未配置 AMAP_MAPS_API_KEY")

        package_dir = NODE_MODULES / "@amap" / "amap-maps-mcp-server"
        server_js = package_dir / "build" / "index.js"
        if not NODE_EXE.exists() or not server_js.exists():
            raise AMapError(
                "未找到高德 MCP server，请先运行 scripts/setup_node.ps1 "
                "并执行 npm i -g @amap/amap-maps-mcp-server"
            )

        env = subprocess_env()
        env["AMAP_MAPS_API_KEY"] = api_key

        self._client = StdioMCPClient(
            str(NODE_EXE),
            [str(server_js)],
            env=env,
            # 关键：SDK 依赖嵌套在包目录里，ESM 裸模块解析必须从包目录出发
            cwd=str(package_dir),
            timeout=timeout,
        )

    @classmethod
    def shared(cls, api_key: str, timeout: float = 60.0) -> AMapClient:
        """进程内共享的单例，避免每个 Provider 各起一个 Node 进程。"""
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = cls(api_key, timeout)
                atexit.register(cls._instance.close)
            return cls._instance

    def call(self, tool: str, arguments: dict[str, Any]) -> Any:
        try:
            return self._client.call_tool_json(tool, arguments)
        except MCPError as exc:
            raise AMapError(f"高德工具 {tool} 调用失败: {exc}") from exc

    def call_text(self, tool: str, arguments: dict[str, Any]) -> str:
        try:
            return self._client.call_tool(tool, arguments)
        except MCPError as exc:
            raise AMapError(f"高德工具 {tool} 调用失败: {exc}") from exc

    def close(self) -> None:
        self._client.close()


class AMapWeatherProvider:
    """高德天气。

    注意：高德只返回天气现象、气温和风力，**不返回降水概率**。
    降水概率由 Open-Meteo 提供，二者通过 CompositeWeatherProvider 合并。
    """

    def __init__(self, client: AMapClient) -> None:
        self._client = client

    def daily_weather(self, city: str, *, start: date, end: date) -> list[WeatherDaily]:
        payload = self._client.call("maps_weather", {"city": city})
        if not isinstance(payload, dict):
            raise AMapError(f"高德天气返回格式异常: {str(payload)[:200]}")

        out: list[WeatherDaily] = []
        for item in payload.get("forecasts") or []:
            raw_date = item.get("date")
            if not raw_date:
                continue
            try:
                day = date.fromisoformat(str(raw_date))
            except ValueError:
                continue
            if day < start or day > end:
                continue
            out.append(
                WeatherDaily(
                    date=day,
                    city=payload.get("city") or city,
                    condition_day=item.get("dayweather"),
                    condition_night=item.get("nightweather"),
                    temp_min=_to_float(item.get("nighttemp_float") or item.get("nighttemp")),
                    temp_max=_to_float(item.get("daytemp_float") or item.get("daytemp")),
                    wind_direction=item.get("daywind"),
                    wind_scale=item.get("daypower"),
                    source=_source(),
                )
            )
        return out


class AMapRouteProvider:
    """高德路径规划。把「行程是否可行」建立在真实路网之上。"""

    def __init__(self, client: AMapClient, city: str = "") -> None:
        self._client = client
        self._city = city

    def commute(
        self,
        origin: GeoPoint | tuple[float, float],
        destination: GeoPoint | tuple[float, float],
        *,
        target_name: str = "",
        mode: str = "transit",
    ) -> CommuteInfo:
        o, d = _lnglat(origin), _lnglat(destination)

        if mode == "transit":
            payload = self._client.call(
                "maps_direction_transit_integrated",
                {
                    "origin": o,
                    "destination": d,
                    "city": self._city or "全国",
                    "cityd": self._city or "全国",
                },
            )
            route = (payload or {}).get("route") or {}
            transits = route.get("transits") or []
            first = transits[0] if transits else {}
            return CommuteInfo(
                target_name=target_name,
                mode=mode,
                distance_m=_to_int(route.get("distance")),
                duration_min=_sec_to_min(_to_int(first.get("duration"))),
                source=_source(),
            )

        # 步行与驾车走距离测量接口，返回结构更简单
        measure_type = "3" if mode == "walking" else "1"
        payload = self._client.call(
            "maps_distance",
            {"origins": o, "destination": d, "type": measure_type},
        )
        results = (payload or {}).get("results") or []
        first = results[0] if results else {}
        return CommuteInfo(
            target_name=target_name,
            mode=mode,
            distance_m=_to_int(first.get("distance")),
            duration_min=_sec_to_min(_to_int(first.get("duration"))),
            source=_source(),
        )


def _sec_to_min(seconds: int | None) -> int | None:
    if seconds is None:
        return None
    return max(1, round(seconds / 60))


class AMapPOIProvider:
    """高德 POI 检索与详情。用于补充飞猪缺少的营业时间与评分。"""

    def __init__(self, client: AMapClient) -> None:
        self._client = client

    def text_search(self, keywords: str, city: str = "") -> list[dict[str, Any]]:
        payload = self._client.call("maps_text_search", {"keywords": keywords, "city": city})
        if not isinstance(payload, dict):
            return []
        return payload.get("pois") or []

    def search_nearby(
        self, keywords: str, center: GeoPoint, radius: int = 2000
    ) -> list[dict[str, Any]]:
        payload = self._client.call(
            "maps_around_search",
            {
                "keywords": keywords,
                "location": _lnglat(center),
                "radius": str(radius),
            },
        )
        if not isinstance(payload, dict):
            return []
        return payload.get("pois") or []

    def detail(self, poi_id: str) -> dict[str, Any]:
        payload = self._client.call("maps_search_detail", {"id": poi_id})
        if not isinstance(payload, dict):
            return {}
        pois = payload.get("pois") or []
        return pois[0] if pois else {}
