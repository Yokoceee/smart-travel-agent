"""模式 A：LLM 自主调用工具的 ReAct 循环。

为什么不用 create_react_agent：
我们需要对工具调用做细粒度的 trace 记录，并且最终的产出要经过结构化抽取，
自己实现这个循环只有几十行，但可控性和可观测性都好得多。
"""

from __future__ import annotations

import json
from typing import Any

from langchain_core.utils.function_calling import convert_to_openai_tool

from ..llm import LLM
from ..observability import Tracer


class ToolLoopResult:
    def __init__(
        self,
        final_text: str,
        steps: int,
        tool_calls: list[str],
        outputs: list[tuple[str, str]] | None = None,
    ) -> None:
        self.final_text = final_text
        self.steps = steps
        self.tool_calls = tool_calls
        # 记录「工具名 → 原始返回」，供调用方回填事实字段，
        # 这样 LLM 只需要做选择，不必复述经纬度之类的数据（避免幻觉）。
        self.outputs: list[tuple[str, str]] = outputs or []


def run_tool_agent(
    llm: LLM,
    tools: list,
    *,
    system_prompt: str,
    user_prompt: str,
    tracer: Tracer,
    agent_name: str,
    max_steps: int = 4,
    temperature: float = 0.2,
) -> ToolLoopResult:
    """让模型自行决定调用哪些工具、调用几次，直到它给出最终答复。"""
    tool_map = {t.name: t for t in tools}
    openai_tools = [convert_to_openai_tool(t) for t in tools]

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    called: list[str] = []
    outputs: list[tuple[str, str]] = []

    for step in range(1, max_steps + 1):
        with tracer.step(name=f"{agent_name}·推理第{step}轮", agent=agent_name, kind="llm"):
            resp = llm.chat(messages, tools=openai_tools, temperature=temperature)
        msg = resp.choices[0].message

        if not msg.tool_calls:
            return ToolLoopResult(msg.content or "", step, called, outputs)

        messages.append(
            {
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": [tc.model_dump() for tc in msg.tool_calls],
            }
        )

        for call in msg.tool_calls:
            name = call.function.name
            try:
                args = json.loads(call.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            called.append(name)

            with tracer.step(name=name, agent=agent_name, kind="tool") as span:
                span.set_input(args)
                tool = tool_map.get(name)
                if tool is None:
                    result = json.dumps({"error": f"未知工具 {name}"}, ensure_ascii=False)
                else:
                    try:
                        result = tool.invoke(args)
                    except Exception as exc:  # noqa: BLE001 — 工具失败要让模型知道并重试
                        result = json.dumps(
                            {"error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False
                        )
                span.set_input(args)
            # 把工具结果回灌给模型
            text_result = result if isinstance(result, str) else str(result)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": text_result,
                }
            )
            outputs.append((name, text_result))
            # 记录工具输出（_Step 默认只记输入，这里补一条输出）
            tracer.record(name=f"{name}·结果", agent=agent_name, kind="tool", output=text_result)

    # 达到步数上限仍未收敛，强制要一个结论
    messages.append(
        {
            "role": "user",
            "content": "已达到工具调用上限，请立刻基于已有信息给出最终结论，不要再调用工具。",
        }
    )
    with tracer.step(name=f"{agent_name}·强制收敛", agent=agent_name, kind="llm"):
        resp = llm.chat(messages, temperature=temperature)
    return ToolLoopResult(resp.choices[0].message.content or "", max_steps, called, outputs)
