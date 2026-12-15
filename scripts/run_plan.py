"""命令行跑一次完整规划。

用法:
    uv run python scripts\\run_plan.py
    uv run python scripts\\run_plan.py --city 成都 --days 4 --budget 6000
"""

from __future__ import annotations

import argparse
import contextlib
import sys
from datetime import date, time, timedelta
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    with contextlib.suppress(AttributeError, OSError):
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.agents import TripPlanner  # noqa: E402
from src.agents.render import render_plan  # noqa: E402
from src.config import load_settings  # noqa: E402
from src.schemas import HardConstraints  # noqa: E402


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="智能旅行助手 · 命令行规划")
    p.add_argument("--city", default="杭州")
    p.add_argument("--days", type=int, default=3)
    p.add_argument("--start", default="", help="出发日期 YYYY-MM-DD，默认 14 天后")
    p.add_argument("--budget", type=int, default=5000, help="总预算上限（元）")
    p.add_argument("--hotel-budget", type=int, default=800, help="每晚住宿预算（元）")
    p.add_argument(
        "--pace",
        default="normal",
        choices=["relaxed", "normal", "intense"],
        help="体力档位",
    )
    p.add_argument("--request", default="", help="自然语言需求")
    p.add_argument(
        "--user",
        default="",
        help="用户 ID。传入后启用长期记忆（读取画像并写入更新）",
    )
    p.add_argument(
        "--export",
        action="store_true",
        help="导出 Markdown 与 .ics 日历到 data/exports/",
    )
    p.add_argument(
        "--replan-day",
        type=int,
        default=0,
        help="只重排第几天（配合 --feedback 使用）",
    )
    p.add_argument("--feedback", default="", help="局部重排时的修改要求")
    p.add_argument("--show-trace", action="store_true")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    settings = load_settings()
    for warning in settings.warnings:
        print(f"[warn] {warning}")

    start = date.fromisoformat(args.start) if args.start else date.today() + timedelta(days=14)
    end = start + timedelta(days=max(1, args.days) - 1)

    constraints = HardConstraints(
        destination=args.city,
        start_date=start,
        end_date=end,
        daily_start_time=time(9, 0),
        daily_end_time=time(20, 0),
        budget_total=args.budget,
        budget_hotel_per_night=args.hotel_budget,
        physical_level=args.pace,
        commute_mode="transit",
        preferences=["自然风光", "人文历史"],
    )

    print(f"开始规划：{args.city} {start} ~ {end}（共 {constraints.day_count} 天）")
    print("=" * 70)

    planner = TripPlanner(settings)
    result = planner.plan(args.request, constraints, user_id=args.user or None)

    if args.replan_day and args.feedback:
        print(f"\n>>> 局部重排 Day{args.replan_day}：{args.feedback}")
        result = planner.replan_day(result, constraints, args.replan_day, args.feedback)

    print(render_plan(result.plan, result.verification))

    if result.profile is not None:
        print()
        print("=" * 70)
        print(f"长期画像（用户 {result.profile.user_id}）")
        print(result.profile.to_prompt_text())
        if result.profile_changes:
            print(f"本次新增记忆：{'、'.join(result.profile_changes)}")

    if args.export:
        from src.export import to_ics, write_markdown

        md_path = write_markdown(result.plan, result.verification)
        ics_path = md_path.with_suffix(".ics")
        ics_path.write_text(to_ics(result.plan), encoding="utf-8")
        print()
        print(f"已导出：{md_path}")
        print(f"已导出：{ics_path}")

    print()
    print("=" * 70)
    print("执行摘要")
    for key, value in result.trace.items():
        print(f"  {key}: {value}")

    if args.show_trace:
        print()
        print("=" * 70)
        print("Agent 执行链路")
        for event in result.events:
            print(f"  [{event.get('agent')}] {event.get('text')}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
