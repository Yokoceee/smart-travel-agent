"""旅行助手 Benchmark 数据集、回放数据源与评分器测试。"""

from __future__ import annotations

import pytest

from src.agents.models import DayPlanOut, PlanItemOut, TripPlanOut
from src.benchmark.fixtures import build_fixture, build_replay_providers
from src.benchmark.models import BenchmarkCase, LLMRunStats
from src.benchmark.runner import (
    SINGLE_AGENT_SYSTEM,
    VariantExecution,
    _materialize_single_plan,
    _single_agent_prompt,
    load_cases,
    run_benchmark,
)
from src.benchmark.scoring import evaluate_case
from src.config import Settings
from src.schemas import DayPlan, HardConstraints, PlanItem, TripPlan


def _case(case_id: str) -> BenchmarkCase:
    return next(case for case in load_cases() if case.id == case_id)


def _plan(
    case: BenchmarkCase,
    attraction_ids: list[list[str]],
    hotel_id: str | None,
) -> TripPlan:
    fixture = build_fixture(case)
    hotels = fixture.hotel_by_id
    days: list[DayPlan] = []
    for offset, day_attraction_ids in enumerate(attraction_ids):
        day_date = case.constraints.start_date.fromordinal(
            case.constraints.start_date.toordinal() + offset
        )
        items = [
            PlanItem(
                kind="attraction",
                title=f"景点 {attraction_id}",
                start_time="09:00",
                end_time="11:00",
                duration_min=120,
                attraction_id=attraction_id,
            )
            for attraction_id in day_attraction_ids
        ]
        days.append(
            DayPlan(
                date=day_date,
                day_index=offset + 1,
                items=items,
                total_cost_min=0,
                total_cost_max=0,
            )
        )

    hotel = hotels.get(hotel_id or "")
    nights = max(1, case.constraints.day_count - 1)
    hotel_min = (hotel.price.min if hotel and hotel.price else 0) * nights
    return TripPlan(
        destination=case.city,
        start_date=case.constraints.start_date,
        end_date=case.constraints.end_date,
        days=days,
        hotel_recommendations=[hotel] if hotel else [],
        chosen_hotel_id=hotel_id,
        total_cost_min=hotel_min,
        total_cost_max=hotel_min,
    )


def test_dataset_has_50_cases_and_fixture_inventory():
    cases = load_cases()
    assert len(cases) == 50
    assert sum(case.split == "dev" for case in cases) == 20
    assert sum(case.split == "test" for case in cases) == 30
    assert len({case.id for case in cases}) == len(cases)
    for case in cases:
        fixture = build_fixture(case)
        assert len(fixture.attractions) == 8
        assert len(fixture.hotels) == 8
        assert len(fixture.weather) == case.constraints.day_count


def test_replay_providers_are_deterministic_and_filterable():
    case = _case("dev-003")
    fixture = build_fixture(case)
    providers = build_replay_providers(case, fixture)

    museums = providers.attractions.search_attractions("杭州", category="博物馆")
    assert museums
    assert all("博物馆" in (item.category or "") for item in museums)

    hotels = providers.hotels.search_hotels(
        "杭州",
        checkin=case.constraints.start_date,
        checkout=case.constraints.end_date,
        near_poi="西湖",
        max_price=500,
        limit=20,
    )
    assert hotels
    assert all("西湖" in (item.nearby_landmark or "") for item in hotels)
    assert all(item.price and item.price.min <= 500 for item in hotels)

    first = providers.route.commute(
        tuple(fixture.attractions[0].location.model_dump().values()),
        tuple(fixture.attractions[1].location.model_dump().values()),
        target_name="飞来峰",
        mode="transit",
    )
    second = providers.route.commute(
        tuple(fixture.attractions[0].location.model_dump().values()),
        tuple(fixture.attractions[1].location.model_dump().values()),
        target_name="飞来峰",
        mode="transit",
    )
    assert first.duration_min == second.duration_min
    assert first.distance_m == second.distance_m


def test_single_agent_react_prompt_does_not_preload_candidates():
    case = _case("dev-001")
    fixture = build_fixture(case)
    prompt = _single_agent_prompt(case, fixture)
    combined = SINGLE_AGENT_SYSTEM + "\n" + prompt

    assert fixture.attractions[0].id not in prompt
    assert fixture.hotels[0].id not in prompt
    assert "search_attractions" in combined
    assert "search_hotels" in combined
    assert "max_price=500" in prompt


def test_perfect_plan_passes_all_hard_rules():
    case = _case("dev-010")
    fixture = build_fixture(case)
    hotel = next(item for item in fixture.hotels if item.price and item.price.min <= 1000)
    plan = _plan(case, [[fixture.attractions[0].id], [fixture.attractions[1].id]], hotel.id)

    score = evaluate_case(case, fixture, plan, completed=True)

    assert score.schema_valid
    assert score.hard_constraints_passed
    assert score.end_to_end_success
    assert score.grounding_rate == pytest.approx(1.0)
    assert score.failed_rules == []


def test_day_without_attraction_is_allowed():
    case = _case("dev-010")
    fixture = build_fixture(case)
    hotel = next(item for item in fixture.hotels if item.price and item.price.min <= 1000)
    plan = _plan(case, [[fixture.attractions[0].id], []], hotel.id)
    plan.days[1].items = [
        PlanItem(
            kind="meal",
            title="自由活动与用餐",
            start_time="12:00",
            end_time="13:00",
            duration_min=60,
        )
    ]
    plan.days[1].total_cost_min = 0
    plan.days[1].total_cost_max = 0

    score = evaluate_case(case, fixture, plan, completed=True)

    assert score.hard_constraints_passed


def test_scorer_detects_budget_time_pace_and_invalid_references():
    case = _case("dev-010")
    fixture = build_fixture(case)
    ids = [item.id for item in fixture.attractions]
    plan = _plan(case, [[ids[0], ids[1], ids[2]], [], ["不存在的景点"]], "不存在的酒店")
    plan.days[0].items[0].start_time = plan.days[0].items[0].start_time.replace(hour=7)
    plan.days[0].items[-1].end_time = plan.days[0].items[-1].end_time.replace(hour=22)
    plan.total_cost_min = 99999
    plan.hotel_recommendations = []

    score = evaluate_case(case, fixture, plan, completed=True)
    rules = {item.rule for item in score.failed_rules}

    assert not score.hard_constraints_passed
    assert not score.end_to_end_success
    assert score.grounding_rate < 1.0
    assert {
        "budget_total_exceeded",
        "daily_time_window",
        "pace_exceeded",
        "invalid_hotel",
    }.issubset(rules)


def test_rain_adaptation_uses_fixture_ground_truth():
    case = _case("dev-003")
    fixture = build_fixture(case)
    hotel = next(
        item
        for item in fixture.hotels
        if item.price and item.price.min <= 500 and "西湖" in (item.nearby_landmark or "")
    )
    # 第 2 天降水概率 75%，安排户外景点西湖。
    plan = _plan(
        case,
        [[fixture.attractions[1].id], [fixture.attractions[0].id], [fixture.attractions[7].id]],
        hotel.id,
    )

    score = evaluate_case(case, fixture, plan, completed=True)

    assert score.hard_constraints_passed
    assert score.rain_adaptation_rate == pytest.approx(0.0)


def test_single_agent_materialization_does_not_silently_fix_hallucinations():
    case = _case("dev-010")
    fixture = build_fixture(case)
    out = TripPlanOut(
        summary="测试",
        days=[
            DayPlanOut(
                date="2027-08-09",
                day_index=1,
                items=[
                    PlanItemOut(
                        kind="attraction",
                        title="编造景点",
                        start="09:00",
                        end="11:00",
                        duration_min=120,
                        attraction_id="fake-attraction",
                    )
                ],
            ),
            DayPlanOut(
                date="2027-08-10",
                day_index=2,
                items=[
                    PlanItemOut(
                        kind="attraction",
                        title="西湖",
                        start="09:00",
                        end="11:00",
                        duration_min=120,
                        attraction_id=fixture.attractions[0].id,
                    )
                ],
            ),
        ],
        chosen_hotel_ids=["fake-hotel"],
    )

    plan = _materialize_single_plan(case.constraints, out, fixture)

    assert plan.days[0].items[0].attraction_id == "fake-attraction"
    assert plan.chosen_hotel_id == "fake-hotel"
    score = evaluate_case(case, fixture, plan, completed=True)
    assert score.end_to_end_success is False
    assert score.grounding_rate < 1.0


def test_failed_execution_is_scored_as_zero():
    case = _case("dev-010")
    fixture = build_fixture(case)
    score = evaluate_case(case, fixture, None, completed=False)
    assert not score.schema_valid
    assert not score.hard_constraints_passed
    assert not score.end_to_end_success
    assert score.grounding_rate == 0.0


def test_hard_constraints_model_dump_roundtrip():
    case = _case("dev-001")
    restored = HardConstraints.model_validate(case.constraints.model_dump(mode="json"))
    assert restored == case.constraints


def test_parallel_runner_preserves_task_order(monkeypatch):
    cases = load_cases()[:2]

    def fake_execute(variant, case, settings, *, fixture=None):
        del settings, fixture
        return VariantExecution(
            plan=None,
            completed=False,
            error="fake",
            wall_latency_ms=1,
            llm=LLMRunStats(),
            events=[],
        )

    monkeypatch.setattr("src.benchmark.runner.execute_variant", fake_execute)
    records = run_benchmark(
        cases,
        ["single", "full"],
        Settings(deepseek_key="test-key", trace_enabled=False),
        runs=1,
        workers=2,
    )

    assert [(row.variant, row.case_id) for row in records] == [
        ("single", cases[0].id),
        ("single", cases[1].id),
        ("full", cases[0].id),
        ("full", cases[1].id),
    ]
