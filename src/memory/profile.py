"""长期用户画像。跨会话持久化，注入到 Agent 的硬性条件里。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

PhysicalLevel = Literal["relaxed", "normal", "intense"]
BudgetLevel = Literal["economy", "comfort", "luxury"]


class UserProfile(BaseModel):
    """结构化画像字段。

    这里刻意只放「稳定、可复用」的信息——常驻城市、固定偏好、忌口、同行人。
    单次行程特有的东西（这次想去哪、这次预算多少）不进画像，
    否则画像会被噪音污染，用几次之后就失效了。
    """

    user_id: str
    home_city: str | None = None
    preferences: list[str] = Field(default_factory=list)
    avoid: list[str] = Field(default_factory=list)
    companions: list[str] = Field(default_factory=list)
    dietary: list[str] = Field(default_factory=list)
    budget_level: BudgetLevel | None = None
    physical_level: PhysicalLevel | None = None
    visited_cities: list[str] = Field(default_factory=list)
    updated_at: str = ""

    def touch(self) -> None:
        self.updated_at = datetime.now(UTC).isoformat(timespec="seconds")

    def merge(self, update: dict) -> list[str]:
        """把新提取到的信息合并进画像，返回本次新增的内容（用于提示用户）。

        合并规则：列表类字段取并集，标量字段仅在新值非空且与旧值不同时覆盖。
        """
        changed: list[str] = []

        for field in ("preferences", "avoid", "companions", "dietary"):
            incoming = update.get(field) or []
            current: list[str] = getattr(self, field)
            for item in incoming:
                item = str(item).strip()
                if item and item not in current:
                    current.append(item)
                    changed.append(f"{field}:{item}")

        for field in ("home_city", "budget_level", "physical_level"):
            incoming = update.get(field)
            if incoming and getattr(self, field) != incoming:
                setattr(self, field, incoming)
                changed.append(f"{field}:{incoming}")

        if changed:
            self.touch()
        return changed

    def to_prompt_text(self) -> str:
        """渲染成注入 Agent 提示词的文本。"""
        parts: list[str] = []
        if self.home_city:
            parts.append(f"常驻城市：{self.home_city}")
        if self.preferences:
            parts.append(f"一贯偏好：{'、'.join(self.preferences)}")
        if self.avoid:
            parts.append(f"一贯回避：{'、'.join(self.avoid)}")
        if self.companions:
            parts.append(f"常见同行人：{'、'.join(self.companions)}")
        if self.dietary:
            parts.append(f"饮食限制：{'、'.join(self.dietary)}")
        if self.budget_level:
            label = {"economy": "经济", "comfort": "舒适", "luxury": "高端"}[self.budget_level]
            parts.append(f"消费档位：{label}")
        if self.physical_level:
            label = {"relaxed": "轻松", "normal": "适中", "intense": "紧凑"}[self.physical_level]
            parts.append(f"体力档位：{label}")
        if self.visited_cities:
            parts.append(f"去过的城市：{'、'.join(self.visited_cities[-8:])}")
        return "\n".join(parts) if parts else "（暂无历史画像）"
