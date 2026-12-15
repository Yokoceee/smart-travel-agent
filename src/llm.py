"""DeepSeek 客户端。

DeepSeek 提供 OpenAI 兼容协议，因此直接复用 openai SDK。
模型名以官方文档为准：deepseek-flash（旧名 deepseek-v4-flash 已下线并转发到 V4.1-Flash）。
"""

from __future__ import annotations

import json
from typing import Any, TypeVar

from openai import OpenAI
from pydantic import BaseModel, ValidationError

from .config import Settings

TModel = TypeVar("TModel", bound=BaseModel)


class LLMError(RuntimeError):
    pass


class LLM:
    def __init__(self, settings: Settings) -> None:
        if not settings.deepseek_key:
            raise LLMError("未配置 DEEPSEEK_API_KEY")
        self._settings = settings
        self._client = OpenAI(
            api_key=settings.deepseek_key,
            base_url=settings.deepseek_base_url,
        )

    @property
    def model(self) -> str:
        return self._settings.deepseek_model

    def _extra_body(self) -> dict[str, Any]:
        if not self._settings.deepseek_thinking:
            return {}
        return {
            "thinking": {"type": "enabled"},
            "reasoning_effort": self._settings.deepseek_reasoning_effort,
        }

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.3,
        json_mode: bool = False,
    ) -> Any:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "extra_body": self._extra_body(),
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        return self._client.chat.completions.create(**kwargs)

    def text(self, messages: list[dict[str, Any]], **kwargs: Any) -> str:
        resp = self.chat(messages, **kwargs)
        return resp.choices[0].message.content or ""

    def structured(
        self,
        messages: list[dict[str, Any]],
        model_cls: type[TModel],
        *,
        temperature: float = 0.2,
        max_retries: int = 2,
    ) -> TModel:
        """要求模型输出符合给定 Pydantic 模型的 JSON，并做校验与重试。

        schema 通过 system 消息注入（DeepSeek 的 json_object 模式要求提示词中
        明确给出 JSON 结构），失败时把校验错误回传给模型让它修正。
        """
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
            resp = self.chat(convo, temperature=temperature, json_mode=True)
            raw = resp.choices[0].message.content or ""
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


def _strip_code_fence(text: str) -> str:
    """模型偶尔会裹上 ```json ... ```，这里剥掉。"""
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        return "\n".join(lines).strip()
    return stripped
