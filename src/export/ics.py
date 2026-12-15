"""把行程导出成 .ics 日历文件，可直接导入手机日历。

时间使用「浮动时间」（不带时区后缀），因为在本地日历里按当地时间展示正是
用户期望的行为，也避免引入 VTIMEZONE 块带来的兼容性问题。
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from ..schemas import TripPlan

KIND_LABEL = {
    "attraction": "景点",
    "meal": "用餐",
    "rest": "休息",
    "transfer": "交通",
    "checkin": "入住",
    "checkout": "退房",
    "activity": "活动",
}


def _escape(text: str) -> str:
    """ICS 文本转义：反斜杠、分号、逗号、换行。"""
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def _fold(line: str) -> str:
    """按 RFC 5545 折行，每行不超过 75 个八位组。"""
    encoded = line.encode("utf-8")
    if len(encoded) <= 75:
        return line

    chunks: list[str] = []
    current = ""
    for char in line:
        if len((current + char).encode("utf-8")) > 73:
            chunks.append(current)
            current = " " + char
        else:
            current += char
    if current:
        chunks.append(current)
    return "\r\n".join(chunks)


def to_ics(plan: TripPlan, *, calendar_name: str | None = None) -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    name = calendar_name or f"{plan.destination}行程"

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Smart Travel Assistant//Multi-Agent Trip Planner//CN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_escape(name)}",
    ]

    counter = 0
    for day in plan.days:
        for item in day.items:
            counter += 1
            label = KIND_LABEL.get(item.kind, item.kind)
            description_parts = [f"[{label}]"]
            if item.reason:
                description_parts.append(item.reason)
            if item.notes:
                description_parts.append(f"提示：{item.notes}")
            if item.cost_max:
                description_parts.append(f"预估花费：¥{item.cost_min}~{item.cost_max}")

            lines.extend(
                [
                    "BEGIN:VEVENT",
                    f"UID:travel-{plan.start_date}-{counter}@smart-travel-assistant",
                    f"DTSTAMP:{stamp}",
                    "DTSTART:"
                    + f"{day.date.strftime('%Y%m%d')}T"
                    + item.start_time.strftime("%H%M%S"),
                    "DTEND:" + f"{day.date.strftime('%Y%m%d')}T" + item.end_time.strftime("%H%M%S"),
                    f"SUMMARY:{_escape(f'{label}·{item.title}')}",
                    "DESCRIPTION:" + _escape("\n".join(description_parts)),
                    f"LOCATION:{_escape(plan.destination)}",
                    "END:VEVENT",
                ]
            )

    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"


def write_ics(plan: TripPlan, path: Path | str) -> Path:
    """写入 .ics 文件。

    必须用 newline="" 打开：否则 Windows 上 Python 会把我们已经写好的 \r\n
    再翻译一次变成 \r\r\n，产生不符合 RFC 5545 的文件，部分日历客户端会拒绝导入。
    """
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="") as fh:
        fh.write(to_ics(plan))
    return out
