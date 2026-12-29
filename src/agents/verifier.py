"""可行性校验器：确定性代码，不涉及 LLM。

LLM 负责编排与表达，可行性由这一层保证。任何一条不通过都会变成反馈文本，
回传给计划生成 Agent 触发重排（Reflexion 模式）。
"""

from __future__ import annotations

from ..schemas import (
    Attraction,
    HardConstraints,
    TripPlan,
    VerificationIssue,
    VerificationReport,
    WeatherBundle,
)

RAIN_PROBABILITY_THRESHOLD = 60
MAX_REVISIONS = 2


def verify_plan(
    plan: TripPlan,
    constraints: HardConstraints,
    *,
    attractions: list[Attraction] | None = None,
    weather: WeatherBundle | None = None,
) -> VerificationReport:
    issues: list[VerificationIssue] = []
    attraction_map = {a.id: a for a in (attractions or [])}

    # 规则 1：时间轴必须落在每日可用时段内
    #
    # 注意这里衡量的是「时间轴跨度」而不是「各项时长之和 + 通勤」。
    # 因为交通已经作为 transfer 项排在时间轴里了，再把 commute_minutes 加上去
    # 等于把通勤算了两次，会让所有行程都被误判超时。
    for day in plan.days:
        if not day.items:
            continue
        first = min(item.start_time for item in day.items)
        last = max(item.end_time for item in day.items)
        first_min = first.hour * 60 + first.minute
        last_min = last.hour * 60 + last.minute
        span = last_min - first_min

        if first < constraints.daily_start_time:
            issues.append(
                VerificationIssue(
                    level="error",
                    day_index=day.day_index,
                    rule="starts_too_early",
                    detail=(
                        f"第 {day.day_index} 天第一项安排在 {first.strftime('%H:%M')}，"
                        f"早于可用时段起点 {constraints.daily_start_time.strftime('%H:%M')}"
                    ),
                    suggestion="把当天第一项后移",
                )
            )
        if last > constraints.daily_end_time:
            issues.append(
                VerificationIssue(
                    level="error",
                    day_index=day.day_index,
                    rule="ends_too_late",
                    detail=(
                        f"第 {day.day_index} 天最后一项结束于 {last.strftime('%H:%M')}，"
                        f"晚于可用时段终点 {constraints.daily_end_time.strftime('%H:%M')}"
                    ),
                    suggestion="删减一个活动，或缩短停留时间",
                )
            )
        if span > constraints.daily_minutes:
            issues.append(
                VerificationIssue(
                    level="error",
                    day_index=day.day_index,
                    rule="daily_time_overrun",
                    detail=(
                        f"第 {day.day_index} 天时间轴跨度 {span} 分钟，"
                        f"超出可用时间 {constraints.daily_minutes} 分钟"
                    ),
                    suggestion="删减一个景点，或缩短单个景点的停留时间",
                )
            )

    # 规则 2：总预算不超上限
    if constraints.budget_total is not None:
        if plan.total_cost_min > constraints.budget_total:
            issues.append(
                VerificationIssue(
                    level="error",
                    rule="budget_overrun",
                    detail=(
                        f"预估最低总花费 {plan.total_cost_min} 元，"
                        f"超出预算上限 {constraints.budget_total} 元"
                    ),
                    suggestion="降低住宿档位，或替换为免费景点",
                )
            )
        elif plan.total_cost_max > constraints.budget_total:
            issues.append(
                VerificationIssue(
                    level="warning",
                    rule="budget_tight",
                    detail=(
                        f"预估花费区间上沿 {plan.total_cost_max} 元已超过预算上限"
                        f" {constraints.budget_total} 元，实际支出可能超标"
                    ),
                )
            )

    # 规则 3：所有推荐酒店必须符合每晚预算
    if constraints.budget_hotel_per_night is not None:
        for hotel in plan.hotel_recommendations:
            if hotel.price is None:
                issues.append(
                    VerificationIssue(
                        level="warning",
                        rule="hotel_price_missing",
                        detail=f"推荐酒店「{hotel.name}」缺少价格信息，无法核验每晚预算",
                        suggestion="补充价格信息，或从推荐列表中移除",
                    )
                )
                continue
            if hotel.price.min > constraints.budget_hotel_per_night:
                issues.append(
                    VerificationIssue(
                        level="error",
                        rule="hotel_recommendation_over_budget",
                        detail=(
                            f"推荐酒店「{hotel.name}」每晚价格 {hotel.price.raw}"
                            f"（最低 {hotel.price.min} 元），"
                            f"超过每晚预算 {constraints.budget_hotel_per_night} 元"
                        ),
                        suggestion="移除该酒店，或换用预算范围内的候选",
                    )
                )

    # 规则 4：雨天不宜安排户外景点
    if weather is not None:
        for day in plan.days:
            daily = weather.for_date(day.date)
            if daily is None or not daily.is_rainy:
                continue
            for item in day.items:
                if item.kind != "attraction" or not item.attraction_id:
                    continue
                attr = attraction_map.get(item.attraction_id)
                if attr is not None and attr.is_outdoor is True:
                    issues.append(
                        VerificationIssue(
                            level="warning",
                            day_index=day.day_index,
                            rule="rain_vs_outdoor",
                            detail=(
                                f"当天降水概率 {daily.precipitation_prob}%，"
                                f"但安排了户外景点「{item.title}」"
                            ),
                            suggestion="替换为室内景点，或与其它日期的行程对调",
                        )
                    )

    # 规则 5：不去闭馆日
    weekday_names = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    for day in plan.days:
        today = weekday_names[day.date.weekday()]
        for item in day.items:
            if item.kind != "attraction" or not item.attraction_id:
                continue
            attr = attraction_map.get(item.attraction_id)
            if attr is None:
                continue
            if any(today in closed or closed in today for closed in attr.closed_days):
                issues.append(
                    VerificationIssue(
                        level="error",
                        day_index=day.day_index,
                        rule="closed_day_conflict",
                        detail=f"「{attr.name}」在{today}闭馆，但被排在第 {day.day_index} 天",
                        suggestion="调整到其它日期，或替换为同期开放的景点",
                    )
                )
    # 规则 6：每天景点数量与体力匹配
    cap = constraints.max_attractions_per_day()
    for day in plan.days:
        count = sum(1 for item in day.items if item.kind == "attraction")
        if count > cap:
            issues.append(
                VerificationIssue(
                    level="warning",
                    day_index=day.day_index,
                    rule="pace_too_intense",
                    detail=(
                        f"第 {day.day_index} 天安排了 {count} 个景点，"
                        f"超过体力档位「{constraints.physical_level}」的上限 {cap} 个"
                    ),
                    suggestion="减少景点数量，把节奏放缓",
                )
            )

    passed = not any(i.level == "error" for i in issues)
    return VerificationReport(passed=passed, issues=issues)
