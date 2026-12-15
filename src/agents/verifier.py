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

    # 规则 1：每日时间不超上限
    daily_limit = constraints.daily_minutes
    for day in plan.days:
        used = sum(item.duration_min for item in day.items) + day.commute_minutes
        if used > daily_limit:
            issues.append(
                VerificationIssue(
                    level="error",
                    day_index=day.day_index,
                    rule="daily_time_overrun",
                    detail=(
                        f"第 {day.day_index} 天预计占用 {used} 分钟，"
                        f"超出可用时间 {daily_limit} 分钟（含通勤 {day.commute_minutes} 分钟）"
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

    # 规则 3：雨天不宜安排户外景点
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

    # 规则 4：不去闭馆日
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
    # 规则 5：每天景点数量与体力匹配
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
