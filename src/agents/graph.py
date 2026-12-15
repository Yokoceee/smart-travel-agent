"""LangGraph 编排图。

    START ──┬── 景点 Agent ──┐
            ├── 天气 Agent ──┼──▶ 计划生成 ──▶ 校验器 ──(不通过)──┐
            └── 住宿 Agent ──┘                              ▲      │
                                                            └──────┘
                                            (通过 / 达上限) ──▶ 汇总 ──▶ END

三个信息型 Agent 并行扇出，计划生成节点对其做扇入聚合；
校验不通过时带反馈回到计划生成节点重排，形成回边（Reflexion 模式）。
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass, field
from typing import Any

from langgraph.graph import END, START, StateGraph

from ..config import Settings, load_settings
from ..llm import LLM
from ..memory import UserProfile, extract_profile_updates, get_store
from ..memory.conversation import Conversation
from ..observability import Tracer
from ..observability.langfuse_sink import flush as langfuse_flush
from ..observability.langfuse_sink import get_callback_handler
from ..providers import Providers, build_providers
from ..schemas import (
    Attraction,
    HardConstraints,
    Hotel,
    TripPlan,
    VerificationReport,
    WeatherBundle,
)
from ..tools import build_toolkit
from .nodes import (
    Runtime,
    build_attraction_node,
    build_finalize_node,
    build_hotel_node,
    build_intake_node,
    build_planner_node,
    build_verifier_node,
    build_weather_node,
    route_after_verify,
)
from .replan import replan_day as replan_one_day
from .state import TripState
from .verifier import verify_plan


@dataclass
class TripResult:
    """一次规划的完整结果，含过程数据，便于展示与排查。"""

    plan: TripPlan
    verification: VerificationReport
    weather: WeatherBundle | None = None
    attractions: list[Attraction] = field(default_factory=list)
    hotels: list[Hotel] = field(default_factory=list)
    trace: dict[str, Any] = field(default_factory=dict)
    spans: list[dict[str, Any]] = field(default_factory=list)
    log_path: str | None = None
    events: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    profile: UserProfile | None = None
    profile_changes: list[str] = field(default_factory=list)


def build_graph(rt: Runtime):
    graph = StateGraph(TripState)
    graph.add_node("intake", build_intake_node(rt))
    graph.add_node("attraction", build_attraction_node(rt))
    graph.add_node("weather", build_weather_node(rt))
    graph.add_node("hotel", build_hotel_node(rt))
    graph.add_node("planner", build_planner_node(rt))
    graph.add_node("verifier", build_verifier_node(rt))
    graph.add_node("finalize", build_finalize_node(rt))

    # 入口先做需求解析，把自然语言里的条件固化进 constraints，
    # 三个下游 Agent 才能读到同一份、已解析过的条件。
    graph.add_edge(START, "intake")
    for name in ("attraction", "weather", "hotel"):
        graph.add_edge("intake", name)
        graph.add_edge(name, "planner")  # 三条边汇聚到 planner，构成扇入

    graph.add_edge("planner", "verifier")
    graph.add_conditional_edges(
        "verifier",
        route_after_verify,
        {"revise": "planner", "done": "finalize"},
    )
    graph.add_edge("finalize", END)
    return graph.compile()


class TripPlanner:
    """对外的统一入口。"""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        providers: Providers | None = None,
        city: str = "",
    ) -> None:
        self.settings = settings or load_settings()
        self.city = city
        self.providers = providers or build_providers(self.settings)
        self.llm = LLM(self.settings)
        self.toolkit = build_toolkit(self.providers, city=city)
        # 最近一次运行的日志路径。失败时界面靠它告诉用户去哪儿查。
        self.last_log_path: str | None = None

    def plan(
        self,
        request: str,
        constraints: HardConstraints,
        *,
        run_id: str | None = None,
        progress: Any = None,
        user_id: str | None = None,
        conversation_id: str | None = None,
    ) -> TripResult:
        """执行一次规划。

        progress: 可选回调 progress(node_name, update_dict, spans)。
        传入后会用 graph.stream 推进，每完成一个节点回调一次，供界面实时展示。

        user_id:  传入后启用长期记忆——读取画像注入 Agent，并在结束后更新画像。
        conversation_id: 传入后记录对话历史，并在过长时压缩成摘要。
        """
        tracer = Tracer(run_id)
        runtime = Runtime(
            settings=self.settings,
            providers=self.providers,
            toolkit=build_toolkit(self.providers, city=constraints.destination),
            llm=self.llm,
            tracer=tracer,
            city=constraints.destination,
        )
        graph = build_graph(runtime)

        # ---- 长期记忆：读取画像 ----
        profile: UserProfile | None = None
        if user_id:
            stored = get_store().load_profile(user_id)
            profile = UserProfile.model_validate(stored) if stored else UserProfile(user_id=user_id)
        profile_context = profile.to_prompt_text() if profile else ""

        initial: TripState = {
            "request": request,
            "constraints": constraints.model_dump(mode="json"),
            "profile_context": profile_context,
            "revision": 0,
            "events": [],
            "errors": [],
        }
        try:
            if progress is None:
                final_state = graph.invoke(initial, config=self._graph_config())
            else:
                final_state = dict(initial)
                for chunk in graph.stream(
                    initial, config=self._graph_config(), stream_mode="updates"
                ):
                    for node_name, update in chunk.items():
                        if isinstance(update, dict):
                            for key, value in update.items():
                                # events / errors 用 operator.add，需要累积
                                if key in ("events", "errors") and isinstance(value, list):
                                    final_state.setdefault(key, [])
                                    final_state[key] = [*final_state[key], *value]
                                else:
                                    final_state[key] = value
                        with contextlib.suppress(Exception):
                            progress(node_name, update, tracer.to_dicts())
        except Exception:
            # 失败也必须落日志，否则用户拿不到任何排查线索
            self._save_trace(tracer)
            raise

        log_path = self._save_trace(tracer)
        langfuse_flush()

        weather = None
        if final_state.get("weather"):
            weather = WeatherBundle.model_validate(final_state["weather"])

        plan = TripPlan.model_validate(final_state["plan"])

        # ---- 长期记忆：写入 ----
        changes: list[str] = []
        if profile is not None:
            store = get_store()
            update = extract_profile_updates(self.llm, request)
            if not update.is_empty():
                changes = profile.merge(update.model_dump())
                store.save_profile(profile.user_id, profile.model_dump(mode="json"))
                for item in update.preferences:
                    store.add_memory(profile.user_id, "preference", item, source=request)
                for item in update.avoid:
                    store.add_memory(profile.user_id, "avoid", item, source=request)
            store.save_trip(profile.user_id, plan.model_dump(mode="json"))

        if conversation_id and user_id:
            conv = Conversation(get_store(), conversation_id, user_id)
            if request:
                conv.add("user", request)
            conv.add("assistant", plan.summary or f"已生成 {plan.destination} 行程")
            conv.compress(self.llm)

        return TripResult(
            plan=plan,
            verification=VerificationReport.model_validate(
                final_state.get("verification") or {"passed": True}
            ),
            weather=weather,
            attractions=[Attraction.model_validate(a) for a in final_state.get("attractions", [])],
            hotels=[Hotel.model_validate(h) for h in final_state.get("hotels", [])],
            trace=tracer.summary(),
            spans=tracer.to_dicts(),
            log_path=log_path,
            events=list(final_state.get("events") or []),
            errors=list(final_state.get("errors") or []),
            profile=profile,
            profile_changes=changes,
        )

    @staticmethod
    def _graph_config() -> dict[str, Any]:
        """装配 LangGraph 运行配置。Langfuse 不可用时返回空配置，不影响运行。"""
        handler = get_callback_handler()
        return {"callbacks": [handler]} if handler is not None else {}

    def _save_trace(self, tracer: Tracer) -> str | None:
        """把 trace 落盘（JSON + 可读日志），返回日志文件路径。"""
        if not self.settings.trace_enabled:
            return None
        from ..config import RUNS_DIR

        tracer.save(RUNS_DIR)
        self.last_log_path = str(tracer.save_log(RUNS_DIR))
        return self.last_log_path

    def replan_day(
        self,
        result: TripResult,
        constraints: HardConstraints,
        day_index: int,
        feedback: str,
    ) -> TripResult:
        """只重排指定的一天，其余日期保持不变。

        用户说「第二天太赶了」时用它，避免整趟重新生成导致其它天也变掉。
        """
        tracer = Tracer(result.trace.get("run_id"))
        tracer.load(result.spans)  # 延续原链路，避免重排后 trace 只剩一条
        new_day = replan_one_day(
            self.llm,
            tracer,
            plan=result.plan,
            day_index=day_index,
            feedback=feedback,
            constraints=constraints,
            attractions=result.attractions,
            hotels=result.hotels,
            weather=result.weather,
        )

        plan = result.plan.model_copy(deep=True)
        plan.days = [new_day if d.day_index == day_index else d for d in plan.days]
        plan.days.sort(key=lambda d: d.day_index)
        plan.total_cost_min = sum(d.total_cost_min for d in plan.days)
        plan.total_cost_max = sum(d.total_cost_max for d in plan.days)
        plan.revision += 1

        report = verify_plan(
            plan,
            constraints,
            attractions=result.attractions,
            weather=result.weather,
        )

        replan_log = self._save_trace(tracer) or result.log_path

        return TripResult(
            plan=plan,
            verification=report,
            weather=result.weather,
            attractions=result.attractions,
            hotels=result.hotels,
            trace=tracer.summary(),
            spans=tracer.to_dicts(),
            log_path=replan_log,
            events=[
                *result.events,
                {
                    "agent": "计划生成 Agent",
                    "text": f"局部重排 Day{day_index}：{feedback}",
                },
            ],
            errors=result.errors,
            profile=result.profile,
            profile_changes=[],
        )
