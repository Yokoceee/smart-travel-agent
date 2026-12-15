"""局部重规划：只重排某一天，其余保持不动。

用户说「第二天太赶了，去掉一个」时，正确的做法不是整趟重新生成——
那样第一天的酒店、第三天的行程都会变，用户得重新看一遍。
这里把改动范围限制在指定的一天。
"""

from __future__ import annotations

import json
from datetime import date

from ..llm import LLM
from ..observability import Tracer
from ..schemas import (
    Attraction,
    DayPlan,
    HardConstraints,
    Hotel,
    PlanItem,
    TripPlan,
    WeatherBundle,
)
from .models import DayPlanOut
from .nodes import _parse_hhmm  # noqa: PLC2701 — 与整图共用同一套时间解析

REPLAN_SYSTEM = """你在修订一份已有行程中的某一天。

硬性要求：
1. 只修改指定的这一天，其它日期完全不动。
2. 不能新增不存在的景点或酒店，只能用给定的候选。
3. 每天的活动时长加通勤时间不得超过用户的每日可用时间。
4. 遵守体力档位与降水概率约束。
5. 时间为 24 小时制 HH:MM。"""


def replan_day(
    llm: LLM,
    tracer: Tracer,
    *,
    plan: TripPlan,
    day_index: int,
    feedback: str,
    constraints: HardConstraints,
    attractions: list[Attraction],
    hotels: list[Hotel],
    weather: WeatherBundle | None,
) -> DayPlan:
    """重排 plan 中第 day_index 天，返回新的 DayPlan。"""
    target = next((d for d in plan.days if d.day_index == day_index), None)
    if target is None:
        raise ValueError(f"行程中没有第 {day_index} 天")

    others = [
        {
            "day_index": d.day_index,
            "date": str(d.date),
            "items": [{"title": i.title, "start": i.start_time.strftime("%H:%M")} for i in d.items],
        }
        for d in plan.days
        if d.day_index != day_index
    ]
    current = {
        "day_index": target.day_index,
        "date": str(target.date),
        "commute_minutes": target.commute_minutes,
        "items": [
            {
                "kind": i.kind,
                "title": i.title,
                "start": i.start_time.strftime("%H:%M"),
                "end": i.end_time.strftime("%H:%M"),
                "duration_min": i.duration_min,
                "attraction_id": i.attraction_id,
                "cost_min": i.cost_min,
                "cost_max": i.cost_max,
            }
            for i in target.items
        ],
    }

    daily = weather.for_date(target.date) if weather else None
    pool = [
        {
            "id": a.id,
            "name": a.name,
            "is_free": a.is_free,
            "is_outdoor": a.is_outdoor,
            "suggest_duration_min": a.suggest_duration_min,
            "indoor_backup_ids": a.indoor_backup_ids,
        }
        for a in attractions
    ]

    prompt = f"""目的地：{plan.destination}
每日可用时间：{constraints.daily_start_time.strftime("%H:%M")} -
{constraints.daily_end_time.strftime("%H:%M")}（{constraints.daily_minutes} 分钟）
体力档位：{constraints.physical_level}，每天最多 {constraints.max_attractions_per_day()} 个景点

【需要修改的那一天】
{json.dumps(current, ensure_ascii=False)}

【其它日期（不要改动，仅供避免重复）】
{json.dumps(others, ensure_ascii=False)}

【当天天气】
{
        json.dumps(
            {
                "date": str(target.date),
                "condition": daily.condition_day if daily else None,
                "rain_prob": daily.precipitation_prob if daily else None,
            },
            ensure_ascii=False,
        )
    }

【可选景点】
{json.dumps(pool, ensure_ascii=False)}

【用户的要求】
{feedback}

请输出修改后的这一天，date 保持为 {target.date}，day_index 保持为 {day_index}。"""

    with tracer.step(name=f"局部重排 Day{day_index}", agent="计划生成 Agent", kind="llm") as span:
        span.set_input({"feedback": feedback})
        out = llm.structured(
            [
                {"role": "system", "content": REPLAN_SYSTEM},
                {"role": "user", "content": prompt},
            ],
            DayPlanOut,
            temperature=0.3,
        )

    attr_map = {a.id: a for a in attractions}
    hotel_map = {h.id: h for h in hotels}
    items = []
    for item in out.items:
        attr = attr_map.get(item.attraction_id or "")
        hotel = hotel_map.get(item.hotel_id or "")
        items.append(
            PlanItem(
                kind=item.kind,
                title=item.title,
                start_time=_parse_hhmm(item.start, constraints.daily_start_time),
                end_time=_parse_hhmm(item.end, constraints.daily_end_time),
                duration_min=max(0, item.duration_min),
                location=attr.location if attr else (hotel.location if hotel else None),
                attraction_id=item.attraction_id,
                hotel_id=item.hotel_id,
                cost_min=max(0, item.cost_min),
                cost_max=max(0, item.cost_max),
                reason=item.reason,
                notes=item.notes,
            )
        )

    try:
        day_date = date.fromisoformat(out.date)
    except ValueError:
        day_date = target.date

    return DayPlan(
        date=day_date,
        day_index=day_index,
        items=items,
        total_cost_min=sum(i.cost_min for i in items),
        total_cost_max=sum(i.cost_max for i in items),
        commute_minutes=max(0, out.commute_minutes),
        notes=out.notes,
    )
