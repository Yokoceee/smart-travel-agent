"""四个 Agent 节点 + 校验节点 + 收尾节点。

模式划分：
- 景点 Agent、住宿 Agent → 模式 A，LLM 自主决定调用哪些工具、调用几次
- 天气 Agent            → 模式 B，参数固定，代码直接取数后交给 LLM 解读
- 计划生成 Agent        → 结构化生成
- 校验器               → 纯确定性代码
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Any

from ..config import Settings
from ..llm import LLM
from ..observability import Tracer
from ..providers import Providers
from ..schemas import (
    Attraction,
    DayPlan,
    GeoPoint,
    HardConstraints,
    Hotel,
    PlanItem,
    PriceRange,
    TripPlan,
    VerificationReport,
    WeatherBundle,
)
from ..tools import TravelToolkit
from .intake import parse_constraints
from .models import (
    AttractionSelection,
    HotelSelection,
    TripPlanOut,
)
from .react import run_tool_agent
from .verifier import MAX_REVISIONS, verify_plan


@dataclass
class Runtime:
    settings: Settings
    providers: Providers
    toolkit: TravelToolkit
    llm: LLM
    tracer: Tracer
    city: str


# --------------------------------------------------------------------------
# 工具函数
# --------------------------------------------------------------------------


def _parse_hhmm(text: str, default: time) -> time:
    text = (text or "").strip()
    for fmt in ("%H:%M", "%H:%M:%S", "%H：%M"):
        try:
            return datetime.strptime(text, fmt).time()
        except ValueError:
            continue
    return default


def _pool_from_outputs(outputs: list[tuple[str, str]], tool_name: str) -> dict[str, dict]:
    """从工具返回里建立 id → 原始候选 的索引，用于回填事实字段。"""
    pool: dict[str, dict] = {}
    for name, raw in outputs:
        if name != tool_name:
            continue
        try:
            items = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, dict) and item.get("id"):
                pool[str(item["id"])] = item
    return pool


def _constraints(state: dict[str, Any]) -> HardConstraints:
    return HardConstraints.model_validate(state["constraints"])


def _dry_run_banner(settings: Settings) -> str:
    return "" if settings.use_real_data else "（当前为离线 mock 数据）"


# --------------------------------------------------------------------------
# 入口节点：需求解析
# --------------------------------------------------------------------------


def build_intake_node(rt: Runtime) -> Callable[[dict], dict]:
    """把用户的自然语言需求解析成结构化硬性条件。

    侧边栏只保留目的地、日期、预算这类必须先确定的字段；
    同行人、体力、每日时段等由用户用自己的话讲，在这里统一解析。
    """

    def intake_node(state: dict[str, Any]) -> dict[str, Any]:
        request = state.get("request", "")
        if not request.strip():
            return {"events": []}

        with rt.tracer.step(name="需求解析", agent="编排器", kind="llm") as span:
            span.set_input(request)
            overrides = parse_constraints(rt.llm, request)
            merged, notes = overrides.apply_to(state["constraints"])

        if not notes:
            return {"events": [{"agent": "编排器", "text": "需求中没有额外条件，沿用侧边栏设置"}]}
        return {
            "constraints": merged,
            "events": [{"agent": "编排器", "text": f"从需求中解析出：{'；'.join(notes)}"}],
        }

    return intake_node


# --------------------------------------------------------------------------
# 天气 Agent：模式 B —— 参数固定，代码直接取数
# --------------------------------------------------------------------------


def build_weather_node(rt: Runtime) -> Callable[[dict], dict]:
    def weather_node(state: dict[str, Any]) -> dict[str, Any]:
        c = _constraints(state)
        with rt.tracer.step(name="天气查询", agent="天气 Agent", kind="node") as span:
            span.set_input({"city": rt.city, "start": str(c.start_date), "end": str(c.end_date)})
            daily, hourly = [], []
            if hasattr(rt.providers.weather, "fetch"):
                daily, hourly = rt.providers.weather.fetch(
                    rt.city, start=c.start_date, end=c.end_date
                )
            else:
                daily = rt.providers.weather.daily_weather(
                    rt.city, start=c.start_date, end=c.end_date
                )

            bundle = WeatherBundle(
                city=rt.city,
                start_date=c.start_date,
                end_date=c.end_date,
                daily=daily,
                hourly=hourly,
                alerts=[
                    f"{d.date} 降水概率 {d.precipitation_prob}%，建议优先室内行程"
                    for d in daily
                    if d.is_rainy
                ],
            )
            if not daily:
                bundle.alerts.append(
                    "行程日期超出天气预报范围（最长约 16 天），"
                    "当前无法获取逐日天气，出行前请重新查询"
                )
            bundle.summary = _summarize_weather(bundle)

        rainy = sum(1 for d in bundle.daily if d.is_rainy)
        return {
            "weather": bundle.model_dump(mode="json"),
            "events": [
                {
                    "agent": "天气 Agent",
                    "text": f"取到 {len(bundle.daily)} 天天气，其中 {rainy} 天降水概率偏高",
                }
            ],
        }

    return weather_node


def _summarize_weather(bundle: WeatherBundle) -> str:
    if not bundle.daily:
        return "未取到天气数据。"
    parts = []
    for d in bundle.daily:
        temp = ""
        if d.temp_min is not None and d.temp_max is not None:
            temp = f"{d.temp_min:.0f}~{d.temp_max:.0f}℃"
        rain = f"降水概率 {d.precipitation_prob}%" if d.precipitation_prob is not None else ""
        parts.append(f"{d.date} {d.condition_day or ''} {temp} {rain}".strip())
    return "；".join(parts)


# --------------------------------------------------------------------------
# 景点 Agent：模式 A —— LLM 自主调用工具
# --------------------------------------------------------------------------

ATTRACTION_SYSTEM = """你是景点推荐专家，负责为用户的行程挑选合适的景点。

工作要求：
1. 先用 search_attractions 工具获取候选景点，必要时调整关键词或类别多搜几轮。
2. 只从工具返回的候选里挑选，绝不虚构不存在的景点。
3. 用 measure_commute 核实地标之间的真实通勤时间，避免排出实际到不了的行程。
4. 挑选时严格遵守用户的硬性条件（体力档位、必去/必不去、同行人）。
5. 最后按要求的 JSON 结构输出你的选择，id 必须来自工具返回结果。"""


def build_attraction_node(rt: Runtime) -> Callable[[dict], dict]:
    def attraction_node(state: dict[str, Any]) -> dict[str, Any]:
        c = _constraints(state)
        user_prompt = _attraction_prompt(
            rt, c, state.get("request", ""), state.get("profile_context", "")
        )

        with rt.tracer.step(name="景点筛选", agent="景点 Agent", kind="node"):
            loop = run_tool_agent(
                rt.llm,
                rt.toolkit.attraction_tools,
                system_prompt=ATTRACTION_SYSTEM,
                user_prompt=user_prompt,
                tracer=rt.tracer,
                agent_name="景点 Agent",
                max_steps=4,
            )
            pool = _pool_from_outputs(loop.outputs, "search_attractions")
            selection = _extract_attractions(rt, loop.final_text, pool, c)

        return {
            "attractions": [a.model_dump(mode="json") for a in selection],
            "events": [
                {
                    "agent": "景点 Agent",
                    "text": (
                        f"检索到 {len(pool)} 个候选，选定 {len(selection)} 个"
                        f"（调用工具 {len(loop.tool_calls)} 次）"
                    ),
                }
            ],
        }

    return attraction_node


def _attraction_prompt(rt: Runtime, c: HardConstraints, request: str, profile: str = "") -> str:
    return f"""目的地：{rt.city}
出行日期：{c.start_date} ~ {c.end_date}，共 {c.day_count} 天
体力档位：{c.physical_level}（每天最多 {c.max_attractions_per_day()} 个景点）
交通偏好：{c.commute_mode}
同行人：{"、".join(c.companions) or "无特殊说明"}
偏好：{"、".join(c.preferences) or "无特别偏好"}
必去：{"、".join(c.must_visit) or "无"}
不去：{"、".join(c.avoid) or "无"}

用户原话：{request or "（无）"}

【用户长期画像】
{profile or "（暂无）"}

请挑选 {min(c.day_count * c.max_attractions_per_day(), 12)} 个左右的景点，
并判断每个景点是否以户外为主、雨天可替换的室内备选。"""


def _extract_attractions(
    rt: Runtime, final_text: str, pool: dict[str, dict], c: HardConstraints
) -> list[Attraction]:
    if not pool:
        return []
    try:
        with rt.tracer.step(name="景点·结构化抽取", agent="景点 Agent", kind="llm"):
            selection = rt.llm.structured(
                [
                    {
                        "role": "user",
                        "content": (
                            f"以下是候选景点 JSON：\n"
                            f"{json.dumps(list(pool.values()), ensure_ascii=False)}\n\n"
                            f"你的分析结论：\n{final_text}\n\n"
                            "请按 schema 输出最终选择。id 必须来自上面的候选。"
                        ),
                    }
                ],
                AttractionSelection,
            )
    except Exception as exc:  # noqa: BLE001 — 抽取失败时退化为取前若干个候选
        rt.tracer.record(
            name="景点·抽取降级",
            agent="景点 Agent",
            status="error",
            output=str(exc),
        )
        selection = AttractionSelection(
            picks=[
                {"id": k, "reason": "（自动降级选取）"}
                for k in list(pool)[: c.day_count * c.max_attractions_per_day()]
            ]
        )

    out: list[Attraction] = []
    for pick in selection.picks:
        raw = pool.get(pick.id)
        if raw is None:
            continue  # 模型编造了 id，直接丢弃
        out.append(
            Attraction(
                id=pick.id,
                name=raw.get("name") or "",
                city=rt.city,
                address=raw.get("address"),
                location=GeoPoint(lat=raw["lat"], lng=raw["lng"]),
                category=raw.get("category"),
                description=raw.get("description"),
                rank_text=raw.get("rank"),
                is_free=raw.get("is_free"),
                opening_hours=raw.get("opening_hours"),
                closed_days=raw.get("closed_days") or [],
                suggest_duration_min=pick.suggest_duration_min,
                is_outdoor=pick.is_outdoor,
                indoor_backup_ids=pick.indoor_backup_ids,
                images=[raw["image"]] if raw.get("image") else [],
                source={"provider": "fliggy", "raw_id": pick.id},
            )
        )
    return out


# --------------------------------------------------------------------------
# 住宿 Agent：模式 A
# --------------------------------------------------------------------------

HOTEL_SYSTEM = """你是住宿推荐专家，负责为用户的行程挑选合适的酒店。

工作要求：
1. 先用 search_hotels 工具获取候选，并显式传入 max_price=每晚预算上限。
   每晚预算是硬约束，任何情况下都不能放宽预算，也不能推荐超预算酒店。
2. 如果位置、星级等非硬条件导致候选不足，可以调整这些条件重新搜索，
   但重新搜索时必须继续保留 max_price。
3. 只从工具返回的候选里挑选，绝不虚构酒店。
4. 用 measure_commute 计算酒店到主要景点的时间，位置是否合适要有真实依据。
5. 注意：价格是档位区间（如 ¥3xx 表示 300-399 元），不是精确金额。
6. 最后按要求的 JSON 结构输出选择，id 必须来自工具返回结果。"""


def build_hotel_node(rt: Runtime) -> Callable[[dict], dict]:
    def hotel_node(state: dict[str, Any]) -> dict[str, Any]:
        c = _constraints(state)
        # 住宿与景点并行执行，此时 attractions 可能还没写入，
        # 因此退回用用户显式给出的锚点，避免丢失位置约束。
        anchors = [a["name"] for a in state.get("attractions", [])[:4]]
        if not anchors:
            anchors = [x for x in [c.hotel_near_poi, *c.must_visit] if x]
        user_prompt = _hotel_prompt(rt, c, anchors, state.get("profile_context", ""))

        with rt.tracer.step(name="住宿筛选", agent="住宿 Agent", kind="node"):
            loop = run_tool_agent(
                rt.llm,
                rt.toolkit.hotel_tools,
                system_prompt=HOTEL_SYSTEM,
                user_prompt=user_prompt,
                tracer=rt.tracer,
                agent_name="住宿 Agent",
                max_steps=4,
            )
            raw_pool = _pool_from_outputs(loop.outputs, "search_hotels")
            pool = _filter_hotels_by_budget(raw_pool, c.budget_hotel_per_night)
            retried_with_budget = False
            if c.budget_hotel_per_night is not None and not pool:
                pool = _search_budget_hotels(rt, c)
                retried_with_budget = bool(pool)
            final_text = loop.final_text
            if retried_with_budget:
                final_text += (
                    f"\n原候选没有每晚 {c.budget_hotel_per_night} 元内的酒店，"
                    "已按预算上限重新检索，请只从新候选中选择。"
                )
            hotels = _extract_hotels(
                rt,
                final_text,
                pool,
                budget=c.budget_hotel_per_night,
            )

        detail = (
            f"检索到 {len(raw_pool)} 个候选，预算内 {len(pool)} 个，选定 {len(hotels)} 个"
            f"（调用工具 {len(loop.tool_calls)} 次）"
        )
        if retried_with_budget:
            detail += f"；原候选均不符合每晚 {c.budget_hotel_per_night} 元预算，已重搜"
        elif c.budget_hotel_per_night is not None and not pool:
            detail += f"；未找到每晚 {c.budget_hotel_per_night} 元内的酒店"
        return {
            "hotels": [h.model_dump(mode="json") for h in hotels],
            "events": [{"agent": "住宿 Agent", "text": detail}],
        }

    return hotel_node


def _hotel_prompt(rt: Runtime, c: HardConstraints, anchors: list[str], profile: str = "") -> str:
    if c.budget_hotel_per_night is not None:
        budget_rule = (
            f"每晚预算上限：{c.budget_hotel_per_night} 元（硬约束）。"
            f"调用 search_hotels 时必须传入 max_price={c.budget_hotel_per_night}，"
            "任何情况下都不能放宽预算。"
        )
    else:
        budget_rule = "每晚预算上限：未指定。"
    return f"""目的地：{rt.city}
入住：{c.start_date}  离店：{c.end_date}（{c.day_count} 晚）
{budget_rule}
希望靠近：{c.hotel_near_poi or "未指定"}
同行人：{"、".join(c.companions) or "无特殊说明"}
主要景点：{"、".join(anchors) or "尚未确定"}

【用户长期画像】
{profile or "（暂无）"}

{_dry_run_banner(rt.settings)}

请挑选 6 家酒店候选并说明推荐理由。挑选原则：
1. 必须在预算范围内；预算充足时优先推荐接近预算上限的高性价比选择，
   不要一味挑最便宜的——用户给预算就是要花在这个区间。
2. 六家之间要有差异（位置、档次、风格），覆盖面广一些，方便用户权衡。
3. 价格是脱敏档位（¥5xx 表示 500-599 元），判断是否超预算时按档位下沿比较。"""


def _price_min(value: Any) -> int | None:
    if isinstance(value, PriceRange):
        return value.min
    if isinstance(value, dict):
        try:
            return PriceRange.model_validate(value).min
        except (TypeError, ValueError):
            raw = value.get("raw")
            parsed = PriceRange.parse(raw if isinstance(raw, str) else None)
            return parsed.min if parsed else None
    if isinstance(value, str):
        parsed = PriceRange.parse(value)
        return parsed.min if parsed else None
    return None


def _filter_hotels_by_budget(
    pool: dict[str, dict],
    budget: int | None,
) -> dict[str, dict]:
    """按价格档位下沿过滤候选；预算未指定时保持原样。"""

    if budget is None:
        return dict(pool)
    filtered: dict[str, dict] = {}
    for hotel_id, raw in pool.items():
        price_min = _price_min(raw.get("price"))
        if price_min is not None and price_min <= budget:
            filtered[hotel_id] = raw
    return filtered


def _hotel_to_pool_item(hotel: Hotel) -> dict[str, Any]:
    return {
        "id": hotel.id,
        "name": hotel.name,
        "address": hotel.address,
        "lat": hotel.location.lat,
        "lng": hotel.location.lng,
        "star": hotel.star,
        "price": hotel.price.model_dump(mode="json") if hotel.price else None,
        "rating": hotel.rating,
        "nearby_landmark": hotel.nearby_landmark,
        "image": hotel.images[0] if hotel.images else None,
        "detail_url": hotel.detail_url,
    }


def _search_budget_hotels(rt: Runtime, c: HardConstraints) -> dict[str, dict]:
    """候选全部超预算时，用 max_price 再检索一次；不放宽每晚预算。"""

    if c.budget_hotel_per_night is None:
        return {}
    try:
        items = rt.providers.hotels.search_hotels(
            rt.city,
            checkin=c.start_date,
            checkout=c.end_date,
            near_poi=c.hotel_near_poi,
            max_price=c.budget_hotel_per_night,
            limit=20,
        )
    except Exception as exc:  # noqa: BLE001
        rt.tracer.record(
            name="住宿·预算重搜降级",
            agent="住宿 Agent",
            status="error",
            output=str(exc),
        )
        return {}
    pool = {item.id: _hotel_to_pool_item(item) for item in items}
    return _filter_hotels_by_budget(pool, c.budget_hotel_per_night)


def _extract_hotels(
    rt: Runtime,
    final_text: str,
    pool: dict[str, dict],
    *,
    budget: int | None = None,
) -> list[Hotel]:
    pool = _filter_hotels_by_budget(pool, budget)
    if not pool:
        return []
    try:
        with rt.tracer.step(name="住宿·结构化抽取", agent="住宿 Agent", kind="llm"):
            selection = rt.llm.structured(
                [
                    {
                        "role": "user",
                        "content": (
                            f"候选酒店 JSON：\n"
                            f"{json.dumps(list(pool.values()), ensure_ascii=False)}\n\n"
                            f"你的分析结论：\n{final_text}\n\n"
                            "请按 schema 输出最终选择，id 必须来自上面的候选。"
                        ),
                    }
                ],
                HotelSelection,
            )
    except Exception as exc:  # noqa: BLE001
        rt.tracer.record(name="住宿·抽取降级", agent="住宿 Agent", status="error", output=str(exc))
        selection = HotelSelection(
            picks=[{"id": k, "reason": "（自动降级选取）"} for k in list(pool)[:3]]
        )

    out: list[Hotel] = []
    seen: set[str] = set()
    for pick in selection.picks:
        if pick.id in seen:
            continue
        raw = pool.get(pick.id)
        if raw is None:
            continue
        price = raw.get("price")
        price_min = _price_min(price)
        if budget is not None and (price_min is None or price_min > budget):
            continue
        seen.add(pick.id)
        out.append(
            Hotel(
                id=pick.id,
                name=raw.get("name") or "",
                city=rt.city,
                address=raw.get("address"),
                location=GeoPoint(lat=raw["lat"], lng=raw["lng"]),
                star=raw.get("star"),
                price=price,
                rating=raw.get("rating"),
                nearby_landmark=raw.get("nearby_landmark"),
                recommend_reason=pick.reason,
                highlights=pick.highlights,
                images=[raw["image"]] if raw.get("image") else [],
                detail_url=raw.get("detail_url"),
                source={"provider": "fliggy", "raw_id": pick.id},
            )
        )
    if not out:
        for hotel_id, raw in list(pool.items())[:3]:
            price = raw.get("price")
            price_min = _price_min(price)
            if budget is not None and (price_min is None or price_min > budget):
                continue
            out.append(
                Hotel(
                    id=hotel_id,
                    name=raw.get("name") or "",
                    city=rt.city,
                    address=raw.get("address"),
                    location=GeoPoint(lat=raw["lat"], lng=raw["lng"]),
                    star=raw.get("star"),
                    price=price,
                    rating=raw.get("rating"),
                    nearby_landmark=raw.get("nearby_landmark"),
                    recommend_reason="（预算内自动补选）",
                    images=[raw["image"]] if raw.get("image") else [],
                    detail_url=raw.get("detail_url"),
                    source={"provider": "fliggy", "raw_id": hotel_id},
                )
            )
    return out


# --------------------------------------------------------------------------
# 计划生成 Agent
# --------------------------------------------------------------------------

PLANNER_SYSTEM = """你是行程编排专家。你会拿到已经定稿的景点、住宿候选和天气数据，
把它们编排成逐日行程。

硬性规则：
1. 只能使用给定的景点和酒店，不能新增不存在的地点。
2. 所有活动（含交通、用餐、休息）都必须排在每日可用时段之内：
   第一条不早于开始时间，最后一条不晚于结束时间。
   交通要作为独立的 transfer 项排进时间轴，不要只在别处口头说明。
3. 降水概率高于 60% 的日期，优先安排室内景点。
4. 遵守用户的体力档位，每天景点数量不超过上限。
5. 时间为 24 小时制的 HH:MM。
6. 费用要基于给定信息估算，免费景点记 0，不确定的用区间表示。"""


def build_planner_node(rt: Runtime) -> Callable[[dict], dict]:
    def planner_node(state: dict[str, Any]) -> dict[str, Any]:
        c = _constraints(state)
        revision = state.get("revision", 0)

        attractions = [Attraction.model_validate(a) for a in state.get("attractions", [])]
        hotels = [Hotel.model_validate(h) for h in state.get("hotels", [])]
        weather = WeatherBundle.model_validate(state["weather"]) if state.get("weather") else None

        feedback = ""
        if revision > 0 and state.get("verification"):
            report = VerificationReport.model_validate(state["verification"])
            feedback = (
                "\n\n【上一版行程未通过校验，请针对性修改后重新输出完整行程】\n"
                f"{report.feedback_text()}"
            )

        user_prompt = (
            _planner_prompt(
                rt,
                c,
                attractions,
                hotels,
                weather,
                state.get("request", ""),
                state.get("profile_context", ""),
            )
            + feedback
        )

        with rt.tracer.step(
            name=f"行程编排（第 {revision + 1} 版）", agent="计划生成 Agent", kind="llm"
        ) as span:
            span.set_input({"attractions": len(attractions), "hotels": len(hotels)})
            plan_out = rt.llm.structured(
                [
                    {"role": "system", "content": PLANNER_SYSTEM},
                    {"role": "user", "content": user_prompt},
                ],
                TripPlanOut,
                temperature=0.3,
            )

        plan = _to_trip_plan(rt, c, plan_out, attractions, hotels)
        return {
            "plan": plan.model_dump(mode="json"),
            "events": [
                {
                    "agent": "计划生成 Agent",
                    "text": (
                        f"生成第 {revision + 1} 版行程，共 {len(plan.days)} 天，"
                        f"预估花费 {plan.total_cost_min}~{plan.total_cost_max} 元"
                    ),
                }
            ],
        }

    return planner_node


def _planner_prompt(
    rt: Runtime,
    c: HardConstraints,
    attractions: list[Attraction],
    hotels: list[Hotel],
    weather: WeatherBundle | None,
    request: str,
    profile: str = "",
) -> str:
    attr_json = [
        {
            "id": a.id,
            "name": a.name,
            "category": a.category,
            "lat": a.location.lat,
            "lng": a.location.lng,
            "is_free": a.is_free,
            "is_outdoor": a.is_outdoor,
            "suggest_duration_min": a.suggest_duration_min,
            "indoor_backup_ids": a.indoor_backup_ids,
        }
        for a in attractions
    ]
    hotel_json = [
        {
            "id": h.id,
            "name": h.name,
            "star": h.star,
            "price": h.price.raw if h.price else None,
            "price_min": h.price.min if h.price else None,
            "price_max": h.price.max if h.price else None,
            "nearby_landmark": h.nearby_landmark,
            "lat": h.location.lat,
            "lng": h.location.lng,
        }
        for h in hotels
    ]
    weather_json = (
        [
            {
                "date": str(d.date),
                "condition": d.condition_day,
                "temp": [d.temp_min, d.temp_max],
                "rain_prob": d.precipitation_prob,
            }
            for d in weather.daily
        ]
        if weather
        else []
    )

    return f"""目的地：{rt.city}
日期：{c.start_date} ~ {c.end_date}，共 {c.day_count} 天
每日可用时间：{c.daily_start_time.strftime("%H:%M")} - {c.daily_end_time.strftime("%H:%M")}
即每天 {c.daily_minutes} 分钟
体力档位：{c.physical_level}，每天最多 {c.max_attractions_per_day()} 个景点
交通偏好：{c.commute_mode}
总预算上限：{c.budget_total or "未指定"} 元
每晚住宿预算：{c.budget_hotel_per_night or "未指定"} 元
同行人：{"、".join(c.companions) or "无特殊说明"}
必去：{"、".join(c.must_visit) or "无"}
不去：{"、".join(c.avoid) or "无"}
用户原话：{request or "（无）"}

【用户长期画像】
{profile or "（暂无）"}

【可选景点】
{json.dumps(attr_json, ensure_ascii=False)}

【可选酒店】
{json.dumps(hotel_json, ensure_ascii=False)}

【天气】
{json.dumps(weather_json, ensure_ascii=False)}

请输出 {c.day_count} 天的完整行程。"""


def _to_trip_plan(
    rt: Runtime,
    c: HardConstraints,
    out: TripPlanOut,
    attractions: list[Attraction],
    hotels: list[Hotel],
) -> TripPlan:
    attr_map = {a.id: a for a in attractions}
    hotel_map = {h.id: h for h in hotels}

    days: list[DayPlan] = []
    for day_out in out.days:
        items: list[PlanItem] = []
        for item in day_out.items:
            attr = attr_map.get(item.attraction_id or "")
            hotel = hotel_map.get(item.hotel_id or "")
            location = attr.location if attr else (hotel.location if hotel else None)
            items.append(
                PlanItem(
                    kind=item.kind,
                    title=item.title,
                    start_time=_parse_hhmm(item.start, c.daily_start_time),
                    end_time=_parse_hhmm(item.end, c.daily_end_time),
                    duration_min=max(0, item.duration_min),
                    location=location,
                    attraction_id=item.attraction_id,
                    hotel_id=item.hotel_id,
                    cost_min=max(0, item.cost_min),
                    cost_max=max(0, item.cost_max),
                    reason=item.reason,
                    notes=item.notes,
                )
            )
        try:
            day_date = date.fromisoformat(day_out.date)
        except ValueError:
            day_date = c.start_date
        # 通勤时长由时间轴上的 transfer 项推导，保证与时间轴一致。
        # 直接采信模型自报的数字会出现「时间轴里已有交通项、又额外报一遍通勤」的重复计算。
        transfer_minutes = sum(i.duration_min for i in items if i.kind == "transfer")
        days.append(
            DayPlan(
                date=day_date,
                day_index=day_out.day_index,
                items=items,
                total_cost_min=sum(i.cost_min for i in items),
                total_cost_max=sum(i.cost_max for i in items),
                commute_minutes=transfer_minutes or max(0, day_out.commute_minutes),
                notes=day_out.notes,
            )
        )

    # 全部候选都保留给用户看，只有排序第一的那家进入预算计算。
    hotel_recommendations = list(hotels)
    valid_chosen = [h for h in out.chosen_hotel_ids if h in hotel_map]
    chosen_id = valid_chosen[0] if valid_chosen else (hotels[0].id if hotels else None)
    if chosen_id:
        # 把采用的这家排到最前面，界面按顺序展示
        hotel_recommendations.sort(key=lambda h: 0 if h.id == chosen_id else 1)
    chosen = [h for h in hotel_recommendations if h.id == chosen_id]

    nights = max(1, c.day_count - 1)
    hotel_cost_min = sum((h.price.min if h.price else 0) for h in chosen) * nights
    hotel_cost_max = sum((h.price.max if h.price else 0) for h in chosen) * nights

    return TripPlan(
        destination=rt.city,
        start_date=c.start_date,
        end_date=c.end_date,
        days=days,
        hotel_recommendations=hotel_recommendations,
        chosen_hotel_id=chosen_id,
        total_cost_min=sum(d.total_cost_min for d in days) + hotel_cost_min,
        total_cost_max=sum(d.total_cost_max for d in days) + hotel_cost_max,
        summary=out.summary,
        risks=out.risks,
    )


# --------------------------------------------------------------------------
# 校验节点
# --------------------------------------------------------------------------


def build_verifier_node(rt: Runtime) -> Callable[[dict], dict]:
    def verifier_node(state: dict[str, Any]) -> dict[str, Any]:
        c = _constraints(state)
        plan = TripPlan.model_validate(state["plan"])
        attractions = [Attraction.model_validate(a) for a in state.get("attractions", [])]
        weather = WeatherBundle.model_validate(state["weather"]) if state.get("weather") else None

        with rt.tracer.step(name="可行性校验", agent="校验器", kind="verify"):
            report = verify_plan(plan, c, attractions=attractions, weather=weather)

        errors = [i for i in report.issues if i.level == "error"]
        return {
            "verification": report.model_dump(mode="json"),
            "revision": state.get("revision", 0) + 1,
            "events": [
                {
                    "agent": "校验器",
                    "text": (
                        f"校验{'通过' if report.passed else '未通过'}，"
                        f"发现 {len(errors)} 个错误、"
                        f"{len(report.issues) - len(errors)} 个提醒"
                    ),
                }
            ],
        }

    return verifier_node


def route_after_verify(state: dict[str, Any]) -> str:
    report = VerificationReport.model_validate(state.get("verification") or {"passed": True})
    revision = state.get("revision", 0)
    if report.passed or revision > MAX_REVISIONS:
        return "done"
    return "revise"


# --------------------------------------------------------------------------
# 收尾节点
# --------------------------------------------------------------------------


def build_finalize_node(rt: Runtime) -> Callable[[dict], dict]:
    def finalize_node(state: dict[str, Any]) -> dict[str, Any]:
        plan = TripPlan.model_validate(state["plan"])
        plan.revision = state.get("revision", 0)
        with rt.tracer.step(name="汇总输出", agent="编排器", kind="node"):
            pass
        return {
            "plan": plan.model_dump(mode="json"),
            "events": [
                {
                    "agent": "编排器",
                    "text": f"输出最终行程，共修订 {plan.revision} 次",
                }
            ],
        }

    return finalize_node
