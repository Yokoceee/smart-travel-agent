"""导出模块测试：.ics 结构与转义、Markdown 输出。"""

from __future__ import annotations

from datetime import date, time
from pathlib import Path

from src.export import to_ics, write_markdown
from src.schemas import (
    DayPlan,
    GeoPoint,
    PlanItem,
    TripPlan,
)


def make_plan() -> TripPlan:
    items = [
        PlanItem(
            kind="attraction",
            title="西湖",
            start_time=time(9, 0),
            end_time=time(11, 30),
            duration_min=150,
            location=GeoPoint(lat=30.2227, lng=120.1213),
            cost_min=0,
            cost_max=0,
            reason="免费户外经典",
        ),
        PlanItem(
            kind="meal",
            title="午餐",
            start_time=time(11, 45),
            end_time=time(12, 45),
            duration_min=60,
            cost_min=50,
            cost_max=100,
        ),
    ]
    day = DayPlan(
        date=date(2026, 10, 2),
        day_index=1,
        items=items,
        total_cost_min=50,
        total_cost_max=100,
        commute_minutes=40,
    )
    plan = TripPlan(
        destination="杭州",
        start_date=date(2026, 10, 2),
        end_date=date(2026, 10, 2),
        days=[day],
    )
    plan.total_cost_min = 50
    plan.total_cost_max = 100
    return plan


class TestICS:
    def test_has_required_structure(self):
        ics = to_ics(make_plan())
        assert ics.startswith("BEGIN:VCALENDAR")
        assert ics.rstrip().endswith("END:VCALENDAR")
        assert ics.count("BEGIN:VEVENT") == 2
        assert ics.count("END:VEVENT") == 2
        assert "VERSION:2.0" in ics

    def test_event_times_are_correct(self):
        ics = to_ics(make_plan())
        assert "DTSTART:20261002T090000" in ics
        assert "DTEND:20261002T113000" in ics

    def test_summary_escapes_special_chars(self):
        plan = make_plan()
        plan.days[0].items[0].title = "西湖, 苏堤; 半日"
        ics = to_ics(plan)
        assert "西湖\\, 苏堤\\; 半日" in ics

    def test_crlf_line_endings(self):
        ics = to_ics(make_plan())
        assert "\r\n" in ics

    def test_uid_is_unique_per_event(self):
        ics = to_ics(make_plan())
        uids = [line for line in ics.splitlines() if line.startswith("UID:")]
        assert len(uids) == len(set(uids))

    def test_all_events_have_dtstamp(self):
        ics = to_ics(make_plan())
        assert ics.count("DTSTAMP:") == 2


class TestMarkdown:
    def test_write_creates_file(self, tmp_path: Path):
        path = write_markdown(make_plan(), directory=tmp_path)
        assert path.exists()
        content = path.read_text(encoding="utf-8")
        assert "杭州" in content
        assert "西湖" in content

    def test_filename_contains_dates(self, tmp_path: Path):
        path = write_markdown(make_plan(), directory=tmp_path)
        assert "2026-10-02" in path.name
