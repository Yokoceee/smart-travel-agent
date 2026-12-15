"""校验器规则测试。纯确定性代码，不依赖网络与 LLM。"""

from __future__ import annotations

from datetime import date, time

from src.agents.verifier import verify_plan
from src.schemas import (
    Attraction,
    DayPlan,
    GeoPoint,
    HardConstraints,
    PlanItem,
    SourceRef,
    TripPlan,
    WeatherBundle,
    WeatherDaily,
)


def make_constraints(**kwargs) -> HardConstraints:
    base = {
        "destination": "杭州",
        "start_date": date(2026, 10, 5),  # 周一
        "end_date": date(2026, 10, 5),
        "daily_start_time": time(9, 0),
        "daily_end_time": time(18, 0),  # 540 分钟
    }
    return HardConstraints(**{**base, **kwargs})


def make_item(kind="attraction", minutes=120, attraction_id=None, cost=0) -> PlanItem:
    return PlanItem(
        kind=kind,
        title="测试项",
        start_time=time(9, 0),
        end_time=time(11, 0),
        duration_min=minutes,
        attraction_id=attraction_id,
        cost_min=cost,
        cost_max=cost,
    )


def make_plan(items, commute=0, hotels=None) -> TripPlan:
    day = DayPlan(
        date=date(2026, 10, 5),
        day_index=1,
        items=items,
        commute_minutes=commute,
        total_cost_min=sum(i.cost_min for i in items),
        total_cost_max=sum(i.cost_max for i in items),
    )
    plan = TripPlan(
        destination="杭州",
        start_date=date(2026, 10, 5),
        end_date=date(2026, 10, 5),
        days=[day],
        hotel_recommendations=hotels or [],
    )
    plan.total_cost_min = day.total_cost_min
    plan.total_cost_max = day.total_cost_max
    return plan


def make_attraction(**kwargs) -> Attraction:
    base = {
        "id": "a1",
        "name": "测试景点",
        "city": "杭州",
        "location": GeoPoint(lat=30.2, lng=120.1),
        "source": SourceRef(provider="mock"),
    }
    return Attraction(**{**base, **kwargs})


class TestDailyTime:
    def test_passes_within_limit(self):
        report = verify_plan(make_plan([make_item(minutes=300)], commute=100), make_constraints())
        assert report.passed

    def test_detects_overrun(self):
        report = verify_plan(make_plan([make_item(minutes=400)], commute=200), make_constraints())
        assert not report.passed
        assert any(i.rule == "daily_time_overrun" for i in report.issues)


class TestBudget:
    def test_detects_hard_overrun(self):
        plan = make_plan([make_item(cost=600)])
        report = verify_plan(plan, make_constraints(budget_total=500))
        assert not report.passed
        assert any(i.rule == "budget_overrun" for i in report.issues)

    def test_within_budget_passes(self):
        plan = make_plan([make_item(cost=100)])
        report = verify_plan(plan, make_constraints(budget_total=500))
        assert report.passed


class TestWeather:
    def _weather(self, prob: int) -> WeatherBundle:
        return WeatherBundle(
            city="杭州",
            start_date=date(2026, 10, 5),
            end_date=date(2026, 10, 5),
            daily=[
                WeatherDaily(
                    date=date(2026, 10, 5),
                    city="杭州",
                    precipitation_prob=prob,
                    source=SourceRef(provider="mock"),
                )
            ],
        )

    def test_flags_outdoor_on_rainy_day(self):
        attraction = make_attraction(is_outdoor=True)
        plan = make_plan([make_item(attraction_id="a1")])
        report = verify_plan(
            plan, make_constraints(), attractions=[attraction], weather=self._weather(80)
        )
        assert any(i.rule == "rain_vs_outdoor" for i in report.issues)

    def test_no_flag_on_dry_day(self):
        attraction = make_attraction(is_outdoor=True)
        plan = make_plan([make_item(attraction_id="a1")])
        report = verify_plan(
            plan, make_constraints(), attractions=[attraction], weather=self._weather(10)
        )
        assert not any(i.rule == "rain_vs_outdoor" for i in report.issues)


class TestClosedDay:
    def test_detects_monday_closure(self):
        attraction = make_attraction(closed_days=["周一"])
        plan = make_plan([make_item(attraction_id="a1")])
        report = verify_plan(plan, make_constraints(), attractions=[attraction])
        assert not report.passed
        assert any(i.rule == "closed_day_conflict" for i in report.issues)


class TestPace:
    def test_flags_too_many_attractions(self):
        items = [make_item(attraction_id=f"a{i}") for i in range(4)]
        report = verify_plan(make_plan(items), make_constraints(physical_level="relaxed"))
        assert any(i.rule == "pace_too_intense" for i in report.issues)


class TestFeedback:
    def test_feedback_text_mentions_rules(self):
        plan = make_plan([make_item(minutes=400)], commute=200)
        report = verify_plan(plan, make_constraints())
        assert "daily_time_overrun" in report.feedback_text()

    def test_empty_feedback(self):
        plan = make_plan([make_item(minutes=100)])
        report = verify_plan(plan, make_constraints())
        assert report.feedback_text() == "校验通过，无需修改。"
