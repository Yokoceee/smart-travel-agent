"""Benchmark 执行器与结果汇总。"""

from __future__ import annotations

import hashlib
import json
import math
import time
from collections import Counter, defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import UTC, date, datetime
from datetime import time as datetime_time
from pathlib import Path
from typing import Any

from langgraph.graph import END, START, StateGraph

from ..agents.graph import TripPlanner
from ..agents.models import TripPlanOut
from ..agents.nodes import (
    Runtime,
    build_attraction_node,
    build_finalize_node,
    build_hotel_node,
    build_intake_node,
    build_planner_node,
    build_weather_node,
)
from ..agents.react import run_tool_agent
from ..agents.state import TripState
from ..config import PROJECT_ROOT, Settings
from ..llm import LLM
from ..observability import Tracer
from ..providers import Providers
from ..schemas import (
    DayPlan,
    GeoPoint,
    HardConstraints,
    Hotel,
    PlanItem,
    TripPlan,
)
from ..tools import build_toolkit
from .fixtures import (
    FixtureData,
    build_fixture,
    build_replay_providers,
    city_profile,
)
from .metering import MeteredLLM
from .models import (
    BenchmarkCase,
    BenchmarkReport,
    CaseRunRecord,
    LLMRunStats,
    VariantName,
    VariantSummary,
)
from .scoring import evaluate_case

DEFAULT_CASES_PATH = PROJECT_ROOT / "benchmarks" / "travel" / "cases.jsonl"
VARIANT_LABELS: dict[VariantName, str] = {
    "single": "单 Agent ReAct 基线",
    "multi": "多 Agent（无校验）",
    "full": "完整系统（含校验纠错）",
}

SINGLE_AGENT_MAX_STEPS = 14
SINGLE_AGENT_SYSTEM = """你是国内旅行规划系统的单 Agent ReAct 基线。
你需要独立完成完整流程，而不是等待其他 Agent 提供中间结果：

1. 结合用户原话和结构化条件，确定日期、天数、总预算、每晚住宿预算、体力、
   交通偏好、必去、避开和其他附加要求。
2. 调用 search_attractions 获取候选景点；必要时调整关键词或类别再搜。
   只能选择工具实际返回的景点 id，不能虚构景点。
3. 调用 search_hotels 获取候选酒店。用户指定每晚预算时，必须传入
   max_price=每晚预算上限；预算是硬约束，任何情况下都不能放宽，
   也不能把超预算酒店列入最终推荐。
4. 用 measure_commute 核实主要景点之间、酒店与景点之间的真实通勤时间，
   不要把不可行的路线排进行程。
5. 根据给定天气合理安排室内外活动；降水概率高于 60% 的日期优先室内景点。
6. 输出完整逐日行程，遵守每日时间窗、总预算、每晚住宿预算、体力上限、
   必去/避开和闭馆日，不能新增工具未返回的景点或酒店。
7. 最后检查日期连续、交通已排入时间轴、预算区间和所有硬性条件。

可用工具只有 search_attractions、search_hotels、measure_commute。
工具返回的候选和通勤数据是事实依据；天气数据会在用户消息中直接给出。
最终整理输出时，chosen_hotel_ids 的首项是最终采用的酒店，
后面可以列出最多 5 家预算内备选酒店。"""


@dataclass
class VariantExecution:
    plan: TripPlan | None
    completed: bool
    error: str | None
    wall_latency_ms: int
    llm: LLMRunStats
    events: list[dict[str, Any]]
    verification: dict[str, Any] | None = None
    trace_summary: dict[str, Any] | None = None


def load_cases(path: Path | str = DEFAULT_CASES_PATH) -> list[BenchmarkCase]:
    """读取 JSONL 并检查 ID 唯一、城市数据和必去景点是否存在。"""

    case_path = Path(path)
    cases: list[BenchmarkCase] = []
    seen_ids: set[str] = set()
    for line_number, line in enumerate(
        case_path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not line.strip():
            continue
        try:
            case = BenchmarkCase.model_validate_json(line)
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"{case_path}:{line_number} 用例格式错误: {exc}") from exc
        if case.id in seen_ids:
            raise ValueError(f"重复用例 id: {case.id}")
        seen_ids.add(case.id)

        # 提前检查城市和必去景点的数据完整性，避免跑到一半才发现测试集写错。
        profile = city_profile(case.city)
        names = [item[0] for item in profile.attractions]
        for required in case.constraints.must_visit:
            if not any(required in name or name in required for name in names):
                raise ValueError(
                    f"用例 {case.id} 的必去景点 «{required}» 不在 {case.city} 数据中"
                )
        cases.append(case)
    if not cases:
        raise ValueError(f"测试集为空: {case_path}")
    return cases


def select_variants(raw: str) -> list[VariantName]:
    aliases: dict[str, VariantName] = {
        "single": "single",
        "multi": "multi",
        "full": "full",
    }
    if raw.strip().lower() == "all":
        return ["single", "multi", "full"]
    selected: list[VariantName] = []
    for item in raw.split(","):
        key = item.strip().lower()
        if not key:
            continue
        if key not in aliases:
            raise ValueError(f"未知 variant: {key}，可选 single、multi、full 或 all")
        variant = aliases[key]
        if variant not in selected:
            selected.append(variant)
    if not selected:
        raise ValueError("至少选择一个 variant")
    return selected


def dataset_sha256(path: Path | str = DEFAULT_CASES_PATH) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _parse_hhmm(text: str, default: datetime_time) -> datetime_time:
    for fmt in ("%H:%M", "%H:%M:%S", "%H：%M"):
        try:
            return datetime.strptime(text.strip(), fmt).time()
        except ValueError:
            continue
    return default


def _candidate_weather(fixture: FixtureData) -> list[dict[str, Any]]:
    return [
        {
            "date": str(item.date),
            "condition": item.condition_day,
            "temp_min": item.temp_min,
            "temp_max": item.temp_max,
            "precip_prob": item.precipitation_prob,
        }
        for item in fixture.weather
    ]


def _single_agent_prompt(case: BenchmarkCase, fixture: FixtureData) -> str:
    constraints = json.dumps(
        case.constraints.model_dump(mode="json"),
        ensure_ascii=False,
    )
    if case.constraints.budget_hotel_per_night is not None:
        hotel_rule = (
            f"调用 search_hotels 时必须传入 "
            f"max_price={case.constraints.budget_hotel_per_night}，"
            "并且最终推荐列表中的每一家酒店都必须在该预算内。"
        )
    else:
        hotel_rule = "用户没有指定每晚酒店预算，search_hotels 可不传 max_price。"
    return (
        "【用户需求】\n"
        f"{case.user_input}\n\n"
        "【结构化硬性条件】\n"
        f"{constraints}\n\n"
        "【天气】\n"
        f"{json.dumps(_candidate_weather(fixture), ensure_ascii=False)}\n\n"
        "【工具使用要求】\n"
        "必须调用 search_attractions 获取景点候选，调用 search_hotels 获取酒店候选，"
        "并用 measure_commute 核实主要节点之间的通勤。\n"
        f"{hotel_rule}\n"
        "工具未返回的景点、酒店或通勤数据不能编造。"
    )


def _materialize_single_plan(
    constraints: HardConstraints,
    out: TripPlanOut,
    fixture: FixtureData,
) -> TripPlan:
    """把单 Agent 输出转成与完整系统相同的 TripPlan，方便统一评分。"""

    attraction_map = fixture.attraction_by_id
    hotel_map = fixture.hotel_by_id
    days: list[DayPlan] = []
    for day_out in out.days:
        items: list[PlanItem] = []
        for item in day_out.items:
            attraction = attraction_map.get(item.attraction_id or "")
            hotel = hotel_map.get(item.hotel_id or "")
            location: GeoPoint | None = (
                attraction.location if attraction else hotel.location if hotel else None
            )
            items.append(
                PlanItem(
                    kind=item.kind,
                    title=item.title,
                    start_time=_parse_hhmm(item.start, constraints.daily_start_time),
                    end_time=_parse_hhmm(item.end, constraints.daily_end_time),
                    duration_min=max(0, item.duration_min),
                    location=location,
                    attraction_id=item.attraction_id,
                    hotel_id=item.hotel_id,
                    cost_min=max(0, item.cost_min),
                    cost_max=max(0, item.cost_max),
                    reason=item.reason,
                    notes=item.notes,
                )
            )
        days.append(
            DayPlan(
                date=date.fromisoformat(day_out.date),
                day_index=day_out.day_index,
                items=items,
                total_cost_min=sum(item.cost_min for item in items),
                total_cost_max=sum(item.cost_max for item in items),
                commute_minutes=max(0, day_out.commute_minutes),
                notes=day_out.notes,
            )
        )

    recommendations: list[Hotel] = []
    seen: set[str] = set()
    for hotel_id in out.chosen_hotel_ids:
        if hotel_id in seen:
            continue
        seen.add(hotel_id)
        if hotel_id in hotel_map:
            recommendations.append(hotel_map[hotel_id])

    chosen_id = out.chosen_hotel_ids[0] if out.chosen_hotel_ids else None
    chosen = hotel_map.get(chosen_id or "")
    nights = max(1, constraints.day_count - 1)
    hotel_cost_min = (chosen.price.min if chosen and chosen.price else 0) * nights
    hotel_cost_max = (chosen.price.max if chosen and chosen.price else 0) * nights

    return TripPlan(
        destination=constraints.destination,
        start_date=constraints.start_date,
        end_date=constraints.end_date,
        days=days,
        hotel_recommendations=recommendations,
        chosen_hotel_id=chosen_id,
        total_cost_min=sum(day.total_cost_min for day in days) + hotel_cost_min,
        total_cost_max=sum(day.total_cost_max for day in days) + hotel_cost_max,
        summary=out.summary,
        risks=out.risks,
    )


def _tool_output_pool(
    outputs: list[tuple[str, str]],
    tool_name: str,
) -> dict[str, dict[str, Any]]:
    pool: dict[str, dict[str, Any]] = {}
    for name, raw in outputs:
        if name != tool_name:
            continue
        try:
            items = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, dict) and item.get("id"):
                pool[str(item["id"])] = item
    return pool


def _run_single(
    case: BenchmarkCase,
    fixture: FixtureData,
    providers: Providers,
    llm: MeteredLLM,
) -> tuple[TripPlan, list[dict[str, Any]], dict[str, Any]]:
    tracer = Tracer(f"bench-{case.id}-single")
    toolkit = build_toolkit(providers, city=case.city)
    loop = run_tool_agent(
        llm,  # type: ignore[arg-type]
        toolkit.all_tools,
        system_prompt=SINGLE_AGENT_SYSTEM,
        user_prompt=_single_agent_prompt(case, fixture),
        tracer=tracer,
        agent_name="单 Agent ReAct",
        max_steps=SINGLE_AGENT_MAX_STEPS,
        temperature=0.2,
    )
    attraction_pool = _tool_output_pool(loop.outputs, "search_attractions")
    hotel_pool = _tool_output_pool(loop.outputs, "search_hotels")
    constraints = json.dumps(
        case.constraints.model_dump(mode="json"),
        ensure_ascii=False,
    )
    with tracer.step(
        name="单 Agent·结构化行程",
        agent="单 Agent ReAct",
        kind="llm",
    ):
        out = llm.structured(
            [
                {"role": "system", "content": SINGLE_AGENT_SYSTEM},
                {
                    "role": "user",
                    "content": (
                        f"【用户需求】\n{case.user_input}\n\n"
                        f"【结构化硬性条件】\n{constraints}\n\n"
                        "【工具返回的景点候选】\n"
                        f"{json.dumps(list(attraction_pool.values()), ensure_ascii=False)}\n\n"
                        "【工具返回的酒店候选】\n"
                        f"{json.dumps(list(hotel_pool.values()), ensure_ascii=False)}\n\n"
                        "【天气】\n"
                        f"{json.dumps(_candidate_weather(fixture), ensure_ascii=False)}\n\n"
                        f"【你的分析结论】\n{loop.final_text}\n\n"
                        "请按 TripPlanOut 结构输出完整行程，只使用工具返回的景点和酒店 id。"
                    ),
                },
            ],
            TripPlanOut,
            temperature=0.3,
        )
    plan = _materialize_single_plan(case.constraints, out, fixture)
    events = [
        {
            "agent": "单 Agent ReAct",
            "text": (
                f"完成 {len(loop.tool_calls)} 次工具调用，"
                f"推理 {loop.steps} 轮，选定 {len(plan.days)} 天行程"
            ),
        }
    ]
    return plan, events, tracer.summary()


def _build_no_verify_graph(runtime: Runtime):
    graph = StateGraph(TripState)
    graph.add_node("intake", build_intake_node(runtime))
    graph.add_node("attraction", build_attraction_node(runtime))
    graph.add_node("weather", build_weather_node(runtime))
    graph.add_node("hotel", build_hotel_node(runtime))
    graph.add_node("planner", build_planner_node(runtime))
    graph.add_node("finalize", build_finalize_node(runtime))

    graph.add_edge(START, "intake")
    for name in ("attraction", "weather", "hotel"):
        graph.add_edge("intake", name)
        graph.add_edge(name, "planner")
    graph.add_edge("planner", "finalize")
    graph.add_edge("finalize", END)
    return graph.compile()


def _run_multi(
    case: BenchmarkCase,
    providers: Providers,
    settings: Settings,
    llm: MeteredLLM,
) -> tuple[TripPlan, list[dict[str, Any]], dict[str, Any]]:
    tracer = Tracer(f"bench-{case.id}-multi")
    runtime = Runtime(
        settings=settings,
        providers=providers,
        toolkit=build_toolkit(providers, city=case.city),
        llm=llm,  # type: ignore[arg-type]
        tracer=tracer,
        city=case.city,
    )
    graph = _build_no_verify_graph(runtime)
    initial: TripState = {
        "request": case.user_input,
        "constraints": case.constraints.model_dump(mode="json"),
        "profile_context": "",
        "revision": 0,
        "events": [],
        "errors": [],
    }
    state = graph.invoke(initial)
    plan = TripPlan.model_validate(state["plan"])
    return plan, list(state.get("events") or []), tracer.summary()


def _run_full(
    case: BenchmarkCase,
    providers: Providers,
    settings: Settings,
    llm: MeteredLLM,
) -> tuple[TripPlan, list[dict[str, Any]], dict[str, Any] | None, dict[str, Any]]:
    planner = TripPlanner(settings=settings, providers=providers, city=case.city)
    planner.llm = llm  # type: ignore[assignment]
    result = planner.plan(
        request=case.user_input,
        constraints=case.constraints,
        run_id=f"bench-{case.id}-full",
    )
    return (
        result.plan,
        list(result.events),
        result.verification.model_dump(mode="json"),
        result.trace,
    )


def execute_variant(
    variant: VariantName,
    case: BenchmarkCase,
    settings: Settings,
    *,
    fixture: FixtureData | None = None,
) -> VariantExecution:
    fixture = fixture or build_fixture(case)
    started = time.perf_counter()
    meter: MeteredLLM | None = None
    try:
        meter = MeteredLLM(LLM(settings))
        providers = build_replay_providers(case, fixture)
        if variant == "single":
            plan, events, trace_summary = _run_single(case, fixture, providers, meter)
            verification = None
        else:
            if variant == "multi":
                plan, events, trace_summary = _run_multi(case, providers, settings, meter)
                verification = None
            else:
                plan, events, verification, trace_summary = _run_full(
                    case,
                    providers,
                    settings,
                    meter,
                )
        return VariantExecution(
            plan=plan,
            completed=True,
            error=None,
            wall_latency_ms=int((time.perf_counter() - started) * 1000),
            llm=meter.stats(),
            events=events,
            verification=verification,
            trace_summary=trace_summary,
        )
    except Exception as exc:  # noqa: BLE001 — 失败也要记录为一次可评分的运行
        return VariantExecution(
            plan=None,
            completed=False,
            error=f"{type(exc).__name__}: {exc}",
            wall_latency_ms=int((time.perf_counter() - started) * 1000),
            llm=meter.stats() if meter else LLMRunStats(),
            events=[],
        )


def run_benchmark(
    cases: list[BenchmarkCase],
    variants: list[VariantName],
    settings: Settings,
    *,
    runs: int = 1,
    workers: int = 1,
    progress: Callable[[CaseRunRecord], None] | None = None,
) -> list[CaseRunRecord]:
    if runs < 1:
        raise ValueError("runs 必须 >= 1")
    if workers < 1:
        raise ValueError("workers 必须 >= 1")

    tasks: list[tuple[int, VariantName, BenchmarkCase, int]] = []
    index = 0
    for variant in variants:
        for case in cases:
            for run_index in range(1, runs + 1):
                tasks.append((index, variant, case, run_index))
                index += 1

    def run_one(
        task: tuple[int, VariantName, BenchmarkCase, int],
    ) -> tuple[int, CaseRunRecord]:
        task_index, variant, case, run_index = task
        fixture = build_fixture(case)
        execution = execute_variant(variant, case, settings, fixture=fixture)
        score = evaluate_case(
            case,
            fixture,
            execution.plan,
            completed=execution.completed,
        )
        return task_index, CaseRunRecord(
            variant=variant,
            case_id=case.id,
            split=case.split,
            run_index=run_index,
            completed=execution.completed,
            error=execution.error,
            score=score,
            plan=execution.plan.model_dump(mode="json") if execution.plan else None,
            llm=execution.llm,
            wall_latency_ms=execution.wall_latency_ms,
            events=execution.events,
            verification=execution.verification,
            trace_summary=execution.trace_summary,
        )

    if workers == 1:
        records = []
        for task in tasks:
            _, record = run_one(task)
            records.append(record)
            if progress is not None:
                progress(record)
        return records

    ordered: list[CaseRunRecord | None] = [None] * len(tasks)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(run_one, task) for task in tasks]
        for future in as_completed(futures):
            task_index, record = future.result()
            ordered[task_index] = record
            if progress is not None:
                progress(record)
    return [record for record in ordered if record is not None]


def _p95(values: list[int]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return float(ordered[index])


def summarize_records(
    records: list[CaseRunRecord],
    variants: list[VariantName],
) -> dict[VariantName, VariantSummary]:
    grouped: dict[VariantName, list[CaseRunRecord]] = defaultdict(list)
    for record in records:
        grouped[record.variant].append(record)

    summaries: dict[VariantName, VariantSummary] = {}
    for variant in variants:
        rows = grouped.get(variant, [])
        if not rows:
            continue
        count = len(rows)
        grounded = sum(row.score.grounded_references for row in rows)
        references = sum(row.score.total_references for row in rows)
        rain_values = [
            row.score.rain_adaptation_rate
            for row in rows
            if row.score.rain_adaptation_rate is not None
        ]
        failure_counts: Counter[str] = Counter()
        for row in rows:
            failure_counts.update(rule.rule for rule in row.score.failed_rules)

        summaries[variant] = VariantSummary(
            variant=variant,
            executions=count,
            completed_rate=sum(row.completed for row in rows) / count,
            schema_valid_rate=sum(row.score.schema_valid for row in rows) / count,
            hard_constraint_pass_rate=(
                sum(row.score.hard_constraints_passed for row in rows) / count
            ),
            end_to_end_success_rate=(
                sum(row.score.end_to_end_success for row in rows) / count
            ),
            grounding_accuracy=grounded / references if references else 0.0,
            rain_adaptation_rate=(
                sum(rain_values) / len(rain_values) if rain_values else None
            ),
            mean_latency_ms=sum(row.wall_latency_ms for row in rows) / count,
            p95_latency_ms=_p95([row.wall_latency_ms for row in rows]),
            mean_llm_calls=sum(row.llm.calls for row in rows) / count,
            mean_tokens=sum(row.llm.total_tokens for row in rows) / count,
            failure_rule_counts=dict(sorted(failure_counts.items())),
        )
    return summaries


def _pct(value: float | None) -> str:
    if value is None:
        return "-"
    return f"{value * 100:.1f}%"


def render_markdown(report: BenchmarkReport) -> str:
    lines = [
        "# 智能旅行助手 Benchmark 报告",
        "",
        "> 该结果基于仓库内受控离线数据，用于比较同一数据条件下的规划可靠性；"
        "不代表实时景点、酒店和天气质量。",
        "",
        f"- 生成时间：{report.generated_at.isoformat(timespec='seconds')}",
        f"- 模型：{report.metadata.get('model', '')}",
        f"- 用例数：{report.metadata.get('case_count', 0)}",
        f"- 每种方案运行轮数：{report.metadata.get('runs', 1)}",
        "",
        (
            "| 方案 | 执行次数 | 硬约束通过 | 事实引用准确 | 结构合法 | 端到端成功 "
            "| 雨天适配 | 平均耗时 |"
        ),
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for variant in ("single", "multi", "full"):
        summary = report.summaries.get(variant)
        if summary is None:
            continue
        lines.append(
            f"| {VARIANT_LABELS[variant]} | {summary.executions} "
            f"| {_pct(summary.hard_constraint_pass_rate)} "
            f"| {_pct(summary.grounding_accuracy)} "
            f"| {_pct(summary.schema_valid_rate)} "
            f"| {_pct(summary.end_to_end_success_rate)} "
            f"| {_pct(summary.rain_adaptation_rate)} "
            f"| {summary.mean_latency_ms / 1000:.1f}s |"
        )

    lines.extend(["", "## 失败原因分布", ""])
    for variant in ("single", "multi", "full"):
        summary = report.summaries.get(variant)
        if summary is None:
            continue
        lines.append(f"### {VARIANT_LABELS[variant]}")
        if not summary.failure_rule_counts:
            lines.append("")
            lines.append("无硬约束失败。")
        else:
            lines.append("")
            for rule, count in summary.failure_rule_counts.items():
                lines.append(f"- `{rule}`：{count} 次")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def write_outputs(
    output_dir: Path | str,
    report: BenchmarkReport,
    records: list[CaseRunRecord],
) -> Path:
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "summary.json").write_text(
        report.model_dump_json(indent=2),
        encoding="utf-8",
    )
    with (directory / "results.jsonl").open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(record.model_dump_json() + "\n")
    (directory / "report.md").write_text(render_markdown(report), encoding="utf-8")
    return directory


def build_report(
    cases: list[BenchmarkCase],
    variants: list[VariantName],
    records: list[CaseRunRecord],
    *,
    runs: int,
    model: str,
    settings: Settings,
    dataset_path: Path | str = DEFAULT_CASES_PATH,
) -> BenchmarkReport:
    return BenchmarkReport(
        generated_at=datetime.now(UTC),
        metadata={
            "dataset_path": str(Path(dataset_path)),
            "dataset_sha256": dataset_sha256(dataset_path),
            "case_count": len(cases),
            "runs": runs,
            "model": model,
            "thinking": settings.deepseek_thinking,
            "reasoning_effort": settings.deepseek_reasoning_effort,
            "variants": variants,
            "data_mode": "controlled_fixture",
        },
        summaries=summarize_records(records, variants),
    )
