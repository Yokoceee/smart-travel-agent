"""暴露给 LLM 的工具层（模式 A 使用）。

这一层只做三件事：把 Provider 的能力包装成带 schema 的函数、裁剪返回字段以节省 token、
把结果序列化成模型友好的 JSON。Agent 通过这里取数，不直接碰 Provider。
"""

from .travel_tools import TravelToolkit, build_toolkit

__all__ = ["TravelToolkit", "build_toolkit"]
