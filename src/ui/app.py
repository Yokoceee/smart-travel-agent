"""Streamlit Web 界面。

启动: uv run streamlit run src/ui/app.py
"""

from __future__ import annotations

import dataclasses
import sys
from datetime import date, time, timedelta
from pathlib import Path

import pandas as pd
import pydeck as pdk
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from src.agents import TripPlanner  # noqa: E402
from src.agents.render import render_plan  # noqa: E402
from src.config import load_settings  # noqa: E402
from src.schemas import HardConstraints  # noqa: E402

st.set_page_config(page_title="智能旅行助手", page_icon="🧭", layout="wide")

PHYSICAL_LABELS = {
    "relaxed": "轻松（每天最多 2 个景点）",
    "normal": "适中（每天最多 3 个景点）",
    "intense": "紧凑（每天最多 4 个景点）",
}


def _split(text: str) -> list[str]:
    return [x.strip() for x in text.replace("、", ",").split(",") if x.strip()]


def render_sidebar() -> tuple[HardConstraints, str, str]:
    """侧边栏就是用户自己填的硬指标窗口。"""
    with st.sidebar:
        st.header("🧭 硬性条件")
        st.caption("这些条件会注入 Agent，作为必须满足的硬指标。")

        destination = st.text_input("目的地", value="杭州")

        default_start = date.today() + timedelta(days=14)
        picked = st.date_input("出行日期", value=(default_start, default_start + timedelta(days=2)))
        if isinstance(picked, (tuple, list)):
            start_date, end_date = picked[0], picked[-1]
        else:
            start_date = end_date = picked

        col1, col2 = st.columns(2)
        with col1:
            budget_total = st.number_input("总预算（元）", min_value=0, value=5000, step=500)
        with col2:
            budget_hotel = st.number_input("每晚住宿（元）", min_value=0, value=800, step=100)

        start_h, end_h = st.slider(
            "每日可用时段",
            min_value=6,
            max_value=23,
            value=(9, 20),
            format="%d 点",
        )

        physical = st.radio(
            "体力档位",
            options=list(PHYSICAL_LABELS),
            format_func=lambda k: PHYSICAL_LABELS[k],
            index=1,
        )

        commute = st.selectbox(
            "交通偏好",
            options=["transit", "walking", "driving"],
            format_func={
                "transit": "公共交通",
                "walking": "以步行为主",
                "driving": "自驾/打车",
            }.get,
        )

        companions = st.multiselect("同行人", ["老人", "儿童", "婴儿", "孕妇"], default=[])
        preferences = st.multiselect(
            "偏好",
            ["自然风光", "人文历史", "主题乐园", "博物馆", "美食", "小众"],
            default=["自然风光", "人文历史"],
        )
        must_visit = st.text_input("必去（逗号分隔）", value="")
        avoid = st.text_input("不去（逗号分隔）", value="")
        hotel_near = st.text_input("希望住得靠近", value="")

        st.divider()
        user_id = st.text_input(
            "用户 ID（启用长期记忆）",
            value="demo-user",
            help="填入后，系统会记住你的一贯偏好、忌口、消费档位，下次自动带上。"
            "留空则本次规划完全无状态。",
        )

        settings = load_settings()
        for warning in settings.warnings:
            st.warning(warning, icon="⚠️")

    constraints = HardConstraints(
        destination=destination.strip() or "杭州",
        start_date=start_date,
        end_date=end_date,
        daily_start_time=time(int(start_h), 0),
        daily_end_time=time(int(end_h), 0),
        budget_total=int(budget_total) or None,
        budget_hotel_per_night=int(budget_hotel) or None,
        physical_level=physical,
        commute_mode=commute,
        companions=companions,
        preferences=preferences,
        must_visit=_split(must_visit),
        avoid=_split(avoid),
        hotel_near_poi=hotel_near.strip() or None,
    )
    return constraints, settings.data_mode, user_id.strip()


def main() -> None:
    st.title("🧭 智能旅行助手")
    st.caption(
        "多 Agent 架构 · 景点 / 天气 / 住宿 三个 Agent 并行取数，"
        "计划生成 Agent 聚合编排，确定性校验器把关可行性"
    )

    constraints, data_mode, user_id = render_sidebar()

    request = st.text_area(
        "用一句话描述你的需求（可选）",
        value="",
        placeholder="例如：想看自然风光和人文景点，不要太赶，路上少走路",
        height=80,
    )
    run = st.button("生成行程", type="primary", use_container_width=True)

    if run:
        settings = dataclasses.replace(load_settings(), data_mode=data_mode)
        planner = TripPlanner(settings)

        with st.status("Agent 正在工作…", expanded=True) as status:
            log_box = st.container()
            written = {"n": 0}

            def on_progress(_node: str, _update: dict, spans: list[dict]) -> None:
                # spans 是累积的，只渲染新增部分
                while written["n"] < len(spans):
                    span = spans[written["n"]]
                    written["n"] += 1
                    icon = {"tool": "🔧", "llm": "🧠", "verify": "✅"}.get(span["kind"], "▸")
                    with log_box:
                        st.markdown(
                            f"`{span['agent']}` {icon} **{span['name']}** · {span['duration_ms']}ms"
                        )

            try:
                result = planner.plan(
                    request,
                    constraints,
                    progress=on_progress,
                    user_id=user_id or None,
                    conversation_id="web-session",
                )
            except Exception as exc:  # noqa: BLE001
                status.update(label=f"规划失败：{exc}", state="error")
                st.exception(exc)
                return

            summary = (
                f"完成 · 共 {result.trace.get('span_count', 0)} 个执行环节，"
                f"耗时 {result.trace.get('total_ms', 0) / 1000:.1f}s"
            )
            status.update(label=summary, state="complete", expanded=False)

        st.session_state["result"] = result
        st.session_state["constraints"] = constraints

    result = st.session_state.get("result")
    if result is None:
        st.info("在左侧填好硬性条件，然后点「生成行程」。", icon="👈")
        return

    render_result(result)


def render_result(result) -> None:
    tab_plan, tab_map, tab_budget, tab_adjust, tab_trace = st.tabs(
        ["📅 行程", "🗺️ 地图", "💰 预算", "✏️ 局部调整", "🔍 Agent Trace"]
    )
    with tab_plan:
        st.markdown(render_plan(result.plan, result.verification))
        render_export(result)
    with tab_map:
        render_map(result)
    with tab_budget:
        render_budget(result)
    with tab_adjust:
        render_adjust(result)
    with tab_trace:
        render_trace(result)


def render_export(result) -> None:
    """导出为下载按钮。日历文件可直接导入手机日历。"""
    from src.export import to_ics, to_markdown

    st.divider()
    st.subheader("导出")
    stem = f"{result.plan.destination}_{result.plan.start_date}_{result.plan.end_date}"
    col1, col2 = st.columns(2)
    with col1:
        st.download_button(
            "📄 下载 Markdown",
            data=to_markdown(result.plan, result.verification),
            file_name=f"{stem}.md",
            mime="text/markdown",
            use_container_width=True,
        )
    with col2:
        st.download_button(
            "📅 下载日历 (.ics)",
            data=to_ics(result.plan),
            file_name=f"{stem}.ics",
            mime="text/calendar",
            use_container_width=True,
        )

    if result.profile is not None:
        st.subheader("长期记忆")
        st.caption(f"用户 {result.profile.user_id}")
        st.text(result.profile.to_prompt_text())
        if result.profile_changes:
            st.success(f"本次新增记忆：{'、'.join(result.profile_changes)}")
        else:
            st.caption("本次没有提取到值得长期记住的信息。")


def render_adjust(result) -> None:
    """局部重规划：只改某一天，其余不动。"""
    constraints = st.session_state.get("constraints")
    if constraints is None:
        st.warning("缺少硬性条件，请重新生成行程。")
        return

    st.caption("只重排指定的一天，其它日期保持不变。例如「第二天太赶了，去掉一个景点」。")
    days = [d.day_index for d in result.plan.days]
    col1, col2 = st.columns([1, 3])
    with col1:
        day_index = st.selectbox("要调整哪天", options=days, format_func=lambda i: f"Day {i}")
    with col2:
        feedback = st.text_input(
            "修改要求", value="", placeholder="例如：太赶了，去掉一个景点，多留点休息时间"
        )

    if st.button("重新排这一天", type="primary"):
        if not feedback.strip():
            st.warning("请填写修改要求。")
            return
        settings = dataclasses.replace(load_settings(), data_mode="real")
        planner = TripPlanner(settings)
        with st.spinner(f"正在重排 Day{day_index}…"):
            try:
                new_result = planner.replan_day(
                    result, constraints, int(day_index), feedback.strip()
                )
            except Exception as exc:  # noqa: BLE001
                st.error(f"重排失败：{exc}")
                return
        st.session_state["result"] = new_result
        st.rerun()

    if result.verification.issues:
        st.divider()
        st.subheader("当前行程的校验结果")
        for issue in result.verification.issues:
            text = f"{issue.rule}：{issue.detail}"
            (st.error if issue.level == "error" else st.warning)(text)


def render_map(result) -> None:
    palette = [[235, 77, 75], [45, 132, 240], [46, 160, 67]]
    rows = []
    for day in result.plan.days:
        for item in day.items:
            if item.location is None or item.kind != "attraction":
                continue
            rows.append(
                {
                    "name": item.title,
                    "day": f"Day {day.day_index}",
                    "lat": item.location.lat,
                    "lng": item.location.lng,
                    "color": palette[(day.day_index - 1) % len(palette)],
                }
            )
    for hotel in result.plan.hotel_recommendations:
        rows.append(
            {
                "name": f"🏨 {hotel.name}",
                "day": "住宿",
                "lat": hotel.location.lat,
                "lng": hotel.location.lng,
                "color": [255, 176, 32],
            }
        )

    if not rows:
        st.warning("本次行程没有可定位的地点。")
        return

    df = pd.DataFrame(rows)
    layer = pdk.Layer(
        "ScatterplotLayer",
        data=df,
        get_position=["lng", "lat"],
        get_fill_color="color",
        get_radius=280,
        pickable=True,
    )
    st.pydeck_chart(
        pdk.Deck(
            layers=[layer],
            initial_view_state=pdk.ViewState(
                latitude=float(df["lat"].mean()),
                longitude=float(df["lng"].mean()),
                zoom=11,
                pitch=30,
            ),
            tooltip={"text": "{name}\n{day}"},
        )
    )
    st.dataframe(df[["day", "name", "lat", "lng"]], use_container_width=True, hide_index=True)


def render_budget(result) -> None:
    plan = result.plan
    c1, c2, c3 = st.columns(3)
    c1.metric("预估总花费", f"¥{plan.total_cost_min}~{plan.total_cost_max}")
    c2.metric("行程天数", f"{len(plan.days)} 天")
    c3.metric("修订次数", plan.revision)

    rows = [
        {
            "Day": day.day_index,
            "日期": str(day.date),
            "最低花费": day.total_cost_min,
            "最高花费": day.total_cost_max,
            "通勤(分钟)": day.commute_minutes,
        }
        for day in plan.days
    ]
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    if plan.risks:
        st.subheader("风险提示")
        for risk in plan.risks:
            st.warning(risk)

    if result.verification.issues:
        st.subheader("校验发现")
        for issue in result.verification.issues:
            text = f"{issue.rule}：{issue.detail}"
            if issue.level == "error":
                st.error(text)
            else:
                st.warning(text)


def render_trace(result) -> None:
    trace = result.trace
    c1, c2, c3 = st.columns(3)
    c1.metric("执行环节", trace.get("span_count", 0))
    c2.metric("总耗时", f"{trace.get('total_ms', 0) / 1000:.1f}s")
    c3.metric("运行 ID", trace.get("run_id", "-"))

    st.subheader("Agent 协作链路")
    for event in result.events:
        st.markdown(f"- **{event.get('agent')}** · {event.get('text')}")

    st.subheader("工具调用")
    tools = [t for t in trace.get("tools_called", []) if "·" not in t]
    st.write("、".join(tools) or "（无）")

    st.subheader("完整 trace")
    st.caption("已落盘到 data/runs/，可用于事后排查。")
    try:
        from src.config import RUNS_DIR

        files = sorted(RUNS_DIR.glob("*.json"), reverse=True)
        if files:
            st.caption(f"最近一次记录：{files[0].name}")
    except OSError:
        pass


main()
