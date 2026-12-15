"""记忆写入策略：判断哪些信息值得长期记住。

这是记忆模块最容易做错的地方——如果把所有对话都写进长期记忆，
画像很快会被一次性信息污染，越用越不准。所以这里用一个独立的判断步骤，
只抽取「稳定、可复用」的字段。
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from ..llm import LLM


class ProfileUpdate(BaseModel):
    """从一段对话里提取出的、值得长期记住的信息。

    看不出稳定信息时，所有字段都留空——这是正常情况，不要硬凑。
    """

    home_city: str | None = Field(
        default=None, description="用户长期居住的城市。仅在明确表达时填写"
    )
    preferences: list[str] = Field(
        default_factory=list, description="一贯的旅行偏好，如 自然风光、博物馆、小众"
    )
    avoid: list[str] = Field(
        default_factory=list, description="一贯回避的东西，如 人多、爬山、早起"
    )
    companions: list[str] = Field(
        default_factory=list, description="经常一起出行的人，如 老人、儿童"
    )
    dietary: list[str] = Field(
        default_factory=list, description="饮食限制或忌口，如 素食、不吃辣、海鲜过敏"
    )
    budget_level: str | None = Field(
        default=None, description="消费档位：economy / comfort / luxury。仅在明确时填写"
    )
    physical_level: str | None = Field(
        default=None, description="体力档位：relaxed / normal / intense。仅在明确时填写"
    )

    def is_empty(self) -> bool:
        return not any(
            [
                self.home_city,
                self.preferences,
                self.avoid,
                self.companions,
                self.dietary,
                self.budget_level,
                self.physical_level,
            ]
        )


EXTRACTOR_SYSTEM = """你负责从用户的话里判断哪些信息值得长期记住。

判断标准——只记「稳定且可复用」的信息：
- 值得记：长期偏好（喜欢自然风光）、固定忌口（不吃辣）、常驻城市、
  常见同行人（每次带老人）、一贯消费习惯。
- 不值得记：本次行程特有的信息（这次去杭州、这次预算 5000、这次住 2 晚）。

如果看不出稳定信息，就返回空值。宁可少记，也不要污染画像。"""


def extract_profile_updates(llm: LLM, user_text: str) -> ProfileUpdate:
    """从用户输入里抽取值得长期记住的信息。"""
    if not user_text.strip():
        return ProfileUpdate()
    try:
        return llm.structured(
            [
                {"role": "system", "content": EXTRACTOR_SYSTEM},
                {"role": "user", "content": user_text},
            ],
            ProfileUpdate,
            temperature=0.0,
            max_retries=1,
        )
    except Exception:  # noqa: BLE001 — 记忆抽取失败不应影响主流程
        return ProfileUpdate()
