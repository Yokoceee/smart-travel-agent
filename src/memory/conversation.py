"""对话历史管理：滑动窗口 + 摘要压缩。

为什么不能无限追加：token 会爆炸，而且早期内容对当前决策的价值快速衰减。
做法是保留最近 N 条原文，更早的部分压缩成一段摘要存起来。
"""

from __future__ import annotations

from .store import MemoryStore

WINDOW_SIZE = 8
SUMMARIZE_THRESHOLD = 14


class Conversation:
    """一次会话的读写封装。"""

    def __init__(self, store: MemoryStore, conversation_id: str, user_id: str) -> None:
        self._store = store
        self.conversation_id = conversation_id
        self.user_id = user_id
        store.ensure_conversation(conversation_id, user_id)

    def add(self, role: str, content: str) -> None:
        self._store.add_message(self.conversation_id, role, content)

    def context(self) -> list[dict[str, str]]:
        """返回注入提示词的对话上下文：摘要 + 最近若干轮原文。"""
        out: list[dict[str, str]] = []
        summary = self._store.load_summary(self.conversation_id)
        if summary:
            out.append({"role": "system", "content": f"（更早的对话摘要）{summary}"})
        out.extend(self._store.recent_messages(self.conversation_id, WINDOW_SIZE))
        return out

    def needs_summary(self) -> bool:
        return self._store.message_count(self.conversation_id) > SUMMARIZE_THRESHOLD

    def compress(self, llm) -> str | None:
        """把超出窗口的旧消息压缩成摘要。返回新摘要，或 None 表示无需压缩。"""
        if not self.needs_summary():
            return None

        messages = self._store.recent_messages(self.conversation_id, 200)
        older = messages[:-WINDOW_SIZE]
        if not older:
            return None

        previous = self._store.load_summary(self.conversation_id) or "（无）"
        transcript = "\n".join(f"{m['role']}: {m['content']}" for m in older)
        try:
            summary = llm.text(
                [
                    {
                        "role": "system",
                        "content": (
                            "把下面的旅行咨询对话压缩成一段简洁摘要，"
                            "保留目的地、日期、预算、偏好和已确认的结论，"
                            "去掉寒暄与重复内容。只输出摘要正文。"
                        ),
                    },
                    {
                        "role": "user",
                        "content": f"已有摘要：\n{previous}\n\n新增对话：\n{transcript}",
                    },
                ],
                temperature=0.2,
            )
        except Exception:  # noqa: BLE001 — 压缩失败就继续用滑动窗口
            return None

        self._store.save_summary(self.conversation_id, summary.strip())
        return summary.strip()
