"""确定性评分器。

能用规则判断的指标全部由代码计算，不让模型给自己打分。
"""

from __future__ import annotations

from datetime import timedelta

from ..schemas import TripPlan
from .fixtures import FixtureData
from .models import BenchmarkCase, CaseScore, FailureRule

_WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def evaluate_case(
    case: BenchmarkCase,
    fixture: FixtureData,
    plan: TripPlan | None,
    *,
    completed: bool,
) -> CaseScore:
    """对最终 TripPlan 做格式、硬约束、事实引用和雨天适配评分。"""

    if not completed or plan is None:
        return CaseScore(
            schema_valid=False,
            hard_constraints_passed=False,
            end_to_end_success=False,
            grounding_rate=0.0,
            grounded_references=0,
            total_references=0,
            failed_rules=[
                FailureRule(rule="execution_error", detail="本次运行没有产出可解析的行程")
            ],
        )

    constraints = case.constraints
    attractions = fixture.attraction_by_id
    hotels = fixture.hotel_by_id
    failed: list[FailureRule] = []

    def check(condition: bool, rule: str, detail: str) -> None:
        if not condition:
            failed.append(FailureRule(rule=rule, detail=detail))

    # 1. 日期、天数和每日内容
    expected_dates = [
        constraints.start_date + timedelta(days=offset)
        for offset in range(constraints.day_count)
    ]
    actual_dates = [day.date for day in plan.days]
    check(
        len(plan.days) == constraints.day_count,
        "day_count_mismatch",
        f"要求 {constraints.day_count} 天，实际输出 {len(plan.days)} 天",
    )
    check(
        actual_dates == expected_dates,
        "date_sequence_mismatch",
        f"日期应为 {expected_dates}，实际为 {actual_dates}",
    )
    check(
        [day.day_index for day in plan.days] == list(range(1, constraints.day_count + 1)),
        "day_index_sequence_mismatch",
        "day_index 必须从 1 开始连续递增",
    )
    check(
        all(day.items for day in plan.days),
        "empty_day",
        "至少有一天没有安排任何项目",
    )

    # 2. 时间窗、景点数量、闭馆日
    for day in plan.days:
        if day.items:
            first = min(item.start_time for item in day.items)
            last = max(item.end_time for item in day.items)
            check(
                first >= constraints.daily_start_time and last <= constraints.daily_end_time,
                "daily_time_window",
                (
                    f"第 {day.day_index} 天时间 {first.strftime('%H:%M')}~"
                    f"{last.strftime('%H:%M')} 超出 "
                    f"{constraints.daily_start_time.strftime('%H:%M')}~"
                    f"{constraints.daily_end_time.strftime('%H:%M')}"
                ),
            )

        attraction_items = [
            item for item in day.items if item.kind == "attraction" and item.attraction_id
        ]
        check(
            bool(attraction_items),
            "missing_attraction",
            f"第 {day.day_index} 天没有安排有效景点",
        )
        cap = constraints.max_attractions_per_day()
        check(
            len(attraction_items) <= cap,
            "pace_exceeded",
            (
                f"第 {day.day_index} 天安排了 {len(attraction_items)} 个景点，"
                f"超过 {constraints.physical_level} 档上限 {cap} 个"
            ),
        )

        weekday = _WEEKDAYS[day.date.weekday()]
        for item in attraction_items:
            attr = attractions.get(item.attraction_id or "")
            if attr and any(
                weekday in closed or closed in weekday for closed in attr.closed_days
            ):
                failed.append(
                    FailureRule(
                        rule="closed_day_conflict",
                        detail=f"第 {day.day_index} 天是{weekday}，但安排了闭馆景点「{attr.name}」",
                    )
                )

    # 3. 总预算
    if constraints.budget_total is not None:
        check(
            plan.total_cost_min <= constraints.budget_total,
            "budget_total_exceeded",
            (
                f"最低预估总花费 {plan.total_cost_min} 元，"
                f"超过总预算 {constraints.budget_total} 元"
            ),
        )

    # 4. 住宿选择与每晚预算
    chosen_hotel = hotels.get(plan.chosen_hotel_id or "")
    check(plan.chosen_hotel_id is not None, "missing_hotel", "没有选定住宿酒店")
    if plan.chosen_hotel_id is not None:
        check(
            chosen_hotel is not None,
            "invalid_hotel",
            f"选定的酒店 id «{plan.chosen_hotel_id}» 不在候选数据中",
        )
    if chosen_hotel is not None and constraints.budget_hotel_per_night is not None:
        hotel_low = chosen_hotel.price.min if chosen_hotel.price else 0
        check(
            hotel_low <= constraints.budget_hotel_per_night,
            "hotel_over_budget",
            (
                f"选定酒店最低价 {hotel_low} 元/晚，"
                f"超过每晚预算 {constraints.budget_hotel_per_night} 元"
            ),
        )

    if constraints.budget_hotel_per_night is not None:
        over_budget = [
            hotel.name
            for hotel in plan.hotel_recommendations
            if hotel.price and hotel.price.min > constraints.budget_hotel_per_night
        ]
        check(
            not over_budget,
            "hotel_recommendation_over_budget",
            f"推荐列表包含超预算酒店：{'、'.join(over_budget)}",
        )

    # 5. 必去与避开条件
    used_attraction_ids = {
        item.attraction_id
        for day in plan.days
        for item in day.items
        if item.attraction_id and item.attraction_id in attractions
    }
    used_names = {attractions[attraction_id].name for attraction_id in used_attraction_ids}
    for required in constraints.must_visit:
        check(
            any(required in name or name in required for name in used_names),
            "must_visit_missing",
            f"没有安排必去景点「{required}」",
        )
    for avoided in constraints.avoid:
        matched = [name for name in used_names if avoided in name]
        check(
            not matched,
            "avoid_violation",
            f"用户要求避开「{avoided}」，但安排了 {'、'.join(matched)}",
        )

    # 6. 事实引用：最终行程里出现的 ID 必须来自固定候选集
    references: set[tuple[str, str]] = set()
    for day in plan.days:
        for item in day.items:
            if item.attraction_id:
                references.add(("attraction", item.attraction_id))
            if item.hotel_id:
                references.add(("hotel", item.hotel_id))
    if plan.chosen_hotel_id:
        references.add(("hotel", plan.chosen_hotel_id))
    for hotel in plan.hotel_recommendations:
        references.add(("hotel", hotel.id))

    grounded = sum(
        1
        for kind, reference_id in references
        if (kind == "attraction" and reference_id in attractions)
        or (kind == "hotel" and reference_id in hotels)
    )
    total_references = len(references)
    grounding_rate = grounded / total_references if total_references else 0.0

    # 7. 雨天适配率：这是质量指标，不混入硬约束通过率
    weather_by_date = fixture.weather_by_date
    rain_scores: list[float] = []
    for day in plan.days:
        weather = weather_by_date.get(day.date)
        if weather is None or (weather.precipitation_prob or 0) < 60:
            continue
        day_attractions = [
            attractions[item.attraction_id]
            for item in day.items
            if item.attraction_id and item.attraction_id in attractions
        ]
        if not day_attractions:
            rain_scores.append(1.0)
            continue
        indoor = sum(1 for attr in day_attractions if attr.is_outdoor is False)
        rain_scores.append(indoor / len(day_attractions))
    rain_adaptation_rate = sum(rain_scores) / len(rain_scores) if rain_scores else None

    hard_passed = not failed
    end_to_end = hard_passed and total_references > 0 and grounded == total_references
    return CaseScore(
        schema_valid=True,
        hard_constraints_passed=hard_passed,
        end_to_end_success=end_to_end,
        grounding_rate=grounding_rate,
        grounded_references=grounded,
        total_references=total_references,
        rain_adaptation_rate=rain_adaptation_rate,
        failed_rules=failed,
    )
