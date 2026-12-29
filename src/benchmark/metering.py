"""给 LLM 调用加一层计量，不改变业务行为。"""

from __future__ import annotations

import json
import threading
import time
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from ..llm import LLM, LLMError
from .models import LLMRunStats

TModel = TypeVar("TModel", bound=BaseModel)


def _strip_code_fence(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        return "\n".join(lines).strip()
    return stripped


def _usage_value(usage: Any, name: str) -> int:
    if usage is None:
        return 0
    if isinstance(usage, dict):
        return int(usage.get(name) or 0)
    return int(getattr(usage, name, 0) or 0)


class MeteredLLM:
    """实现与 LLM 相同的方法，同时记录调用次数、Token 与耗时。"""

    def __init__(self, base: LLM) -> None:
        self._base = base
        self._lock = threading.Lock()
        self.calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.total_tokens = 0
        self.llm_latency_ms = 0

    @property
    def model(self) -> str:
        return self._base.model

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.3,
        json_mode: bool = False,
    ) -> Any:
        started = time.perf_counter()
        with self._lock:
            self.calls += 1
        try:
            response = self._base.chat(
                messages,
                tools=tools,
                temperature=temperature,
                json_mode=json_mode,
            )
        finally:
            elapsed = int((time.perf_counter() - started) * 1000)
            with self._lock:
                self.llm_latency_ms += elapsed

        usage = getattr(response, "usage", None)
        prompt = _usage_value(usage, "prompt_tokens")
        completion = _usage_value(usage, "completion_tokens")
        total = _usage_value(usage, "total_tokens") or prompt + completion
        with self._lock:
            self.prompt_tokens += prompt
            self.completion_tokens += completion
            self.total_tokens += total
        return response

    def text(self, messages: list[dict[str, Any]], **kwargs: Any) -> str:
        response = self.chat(messages, **kwargs)
        return response.choices[0].message.content or ""

    def structured(
        self,
        messages: list[dict[str, Any]],
        model_cls: type[TModel],
        *,
        temperature: float = 0.2,
        max_retries: int = 2,
    ) -> TModel:
        schema = json.dumps(model_cls.model_json_schema(), ensure_ascii=False)
        sys_msg = {
            "role": "system",
            "content": (
                "你必须只输出一个 JSON 对象，不要包含任何解释或 Markdown 代码块。\n"
                f"JSON 必须符合以下 JSON Schema：\n{schema}"
            ),
        }
        convo = [sys_msg, *messages]
        last_error: Exception | None = None

        for _ in range(max_retries + 1):
            response = self.chat(convo, temperature=temperature, json_mode=True)
            raw = response.choices[0].message.content or ""
            try:
                return model_cls.model_validate_json(_strip_code_fence(raw))
            except (ValidationError, ValueError) as exc:
                last_error = exc
                convo.append({"role": "assistant", "content": raw})
                convo.append(
                    {
                        "role": "user",
                        "content": (
                            f"上面的 JSON 不符合 schema，请修正后重新只输出 JSON。错误：{exc}"
                        ),
                    }
                )
        raise LLMError(f"结构化输出重试 {max_retries + 1} 次仍失败: {last_error}")

    def stats(self) -> LLMRunStats:
        with self._lock:
            calls = self.calls
            prompt_tokens = self.prompt_tokens
            completion_tokens = self.completion_tokens
            total_tokens = self.total_tokens
            llm_latency_ms = self.llm_latency_ms
        return LLMRunStats(
            model=self.model,
            calls=calls,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            llm_latency_ms=llm_latency_ms,
        )
