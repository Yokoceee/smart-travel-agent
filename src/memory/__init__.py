"""记忆层。

四层记忆的分工：

| 层 | 内容 | 存储 | 生命周期 |
|---|---|---|---|
| 工作记忆 | 当前行程草稿与图状态 | LangGraph State | 单次运行 |
| 对话历史 | 多轮消息，滑动窗口 + 摘要压缩 | SQLite | 单会话 |
| 长期画像 | 常驻城市、偏好、忌口、同行人、预算档 | SQLite | 跨会话 |
| 语义记忆 | 历史偏好条目，可检索 | SQLite（可选向量库） | 跨会话 |
"""

from .extractor import ProfileUpdate, extract_profile_updates
from .profile import UserProfile
from .store import MemoryStore, get_store

__all__ = [
    "MemoryStore",
    "get_store",
    "UserProfile",
    "ProfileUpdate",
    "extract_profile_updates",
]
