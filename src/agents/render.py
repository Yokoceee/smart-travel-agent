"""把 TripPlan 渲染成可读文本，供命令行与界面共用。"""

from __future__ import annotations

from ..schemas import TripPlan, VerificationReport

WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

KIND_LABEL = {
    "attraction": "景点",
    "meal": "用餐",
    "rest": "休息",
    "transfer": "交通",
    "checkin": "入住",
    "checkout": "退房",
    "activity": "活动",
}


def render_plan(plan: TripPlan, report: VerificationReport | None = None) -> str:
    lines: list[str] = []
    lines.append(f"# {plan.destination} {plan.start_date} ~ {plan.end_date}")
    if plan.summary:
        lines.append("")
        lines.append(plan.summary)

    lines.append("")
    lines.append(
        f"预估总花费：{plan.total_cost_min} ~ {plan.total_cost_max} 元"
        + (f"（第 {plan.revision} 版）" if plan.revision else "")
    )

    for day in plan.days:
        weekday = WEEKDAYS[day.date.weekday()]
        lines.append("")
        lines.append(f"## Day {day.day_index} · {day.date} {weekday}")
        if day.notes:
            lines.append(f"> {day.notes}")
        for item in day.items:
            label = KIND_LABEL.get(item.kind, item.kind)
            cost = ""
            if item.cost_max:
                cost = f"  ¥{item.cost_min}~{item.cost_max}"
            lines.append(
                f"- **{item.start_time.strftime('%H:%M')}-"
                f"{item.end_time.strftime('%H:%M')}** [{label}] {item.title}{cost}"
            )
            if item.reason:
                lines.append(f"  - {item.reason}")
            if item.notes:
                lines.append(f"  - 提示：{item.notes}")
        lines.append(
            f"  - 当日小计：¥{day.total_cost_min}~{day.total_cost_max}，"
            f"通勤约 {day.commute_minutes} 分钟"
        )

    if plan.hotel_recommendations:
        lines.append("")
        lines.append("## 住宿推荐")
        for hotel in plan.hotel_recommendations:
            price = hotel.price.raw if hotel.price else "价格未知"
            mark = "【行程采用】" if hotel.id == plan.chosen_hotel_id else ""
            lines.append(f"- **{hotel.name}**{mark}（{hotel.star or '档位未知'}，{price}）")
            if hotel.nearby_landmark:
                lines.append(f"  - 位置：{hotel.nearby_landmark}")
            if hotel.price:
                lines.append(f"  - 价格档位：{hotel.price.min}~{hotel.price.max} 元/晚")
            if hotel.detail_url:
                lines.append(f"  - [飞猪详情]({hotel.detail_url})")
            if hotel.recommend_reason:
                lines.append(f"  - {hotel.recommend_reason}")

    if plan.risks:
        lines.append("")
        lines.append("## 风险提示")
        for risk in plan.risks:
            lines.append(f"- {risk}")

    if report is not None and report.issues:
        lines.append("")
        lines.append("## 可行性校验")
        for issue in report.issues:
            prefix = "❌" if issue.level == "error" else "⚠️"
            scope = f"Day{issue.day_index} " if issue.day_index else ""
            lines.append(f"- {prefix} {scope}{issue.detail}")

    return "\n".join(lines)
