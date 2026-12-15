"""可选的 Langfuse 接入。

分工：Langfuse 用于开发期排查（自动记录每次 LLM 与工具调用的完整上下文），
自研 trace 用于演示（按业务语义展示 Agent 协作链路）。两者互补。

设计原则：**完全可选**。没装 langfuse、没配密钥、或者 Langfuse 服务不可达时，
整条链路必须照常运行，只是少了这一路旁路数据。
"""

from __future__ import annotations

import os
from typing import Any

_handler: Any = None
_initialized = False


def is_configured() -> bool:
    return bool(
        os.getenv("LANGFUSE_PUBLIC_KEY", "").strip()
        and os.getenv("LANGFUSE_SECRET_KEY", "").strip()
    )


def get_callback_handler() -> Any | None:
    """返回 LangChain 兼容的回调处理器；不可用时返回 None。

    env 需要：
        LANGFUSE_PUBLIC_KEY=...
        LANGFUSE_SECRET_KEY=...
        LANGFUSE_HOST=https://cloud.langfuse.com   # 自部署时改为自己的地址
    """
    global _handler, _initialized
    if _initialized:
        return _handler
    _initialized = True

    if not is_configured():
        return None

    # langfuse 的导入路径在不同大版本间变过，逐个尝试
    for importer in (
        lambda: __import__("langfuse.langchain", fromlist=["CallbackHandler"]).CallbackHandler(),
        lambda: __import__("langfuse.callback", fromlist=["CallbackHandler"]).CallbackHandler(),
    ):
        try:
            _handler = importer()
            return _handler
        except Exception:  # noqa: BLE001 — 未安装或版本不匹配都走降级
            continue
    return None


def flush() -> None:
    """把缓冲区里的数据推给 Langfuse。进程退出前调用。"""
    try:
        client = __import__("langfuse").get_client()
        client.flush()
    except Exception:  # noqa: BLE001
        pass


def describe() -> str:
    """给界面显示当前状态。"""
    if not is_configured():
        return "未启用（缺少 LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY）"
    if get_callback_handler() is None:
        return "已配置但不可用（未安装 langfuse 或服务不可达）"
    return "已启用"
