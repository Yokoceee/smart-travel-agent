"""需求解析：把用户的一句话需求解析成结构化的硬性条件。

侧边栏只保留「必须先确定」的字段（目的地、日期、预算），
其余条件由用户用自己的话讲，交给这一步解析。

没提到的字段一律留空，由调用方保留原值——不能凭空替用户做决定。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from ..llm import LLM

INTAKE_SYSTEM = """你负责把用户的旅行需求解析成结构化条件。

规则：
1. 只解析用户明确表达或可以合理推断的信息，不要凭空编造。
2. 用户没提到的字段一律留空（null 或空数组），不要填默认值。
3. 「不要太赶」「节奏慢一点」→ physical_level = relaxed；
   「想多看点」「行程紧凑」→ intense；没提就留空。
4. 「每天睡到自然醒」「不看日出」→ 可推断 daily_start_hour 较晚；
   「想看日出」「早出晚归」→ daily_start_hour 较早。
5. 「带爸妈」「带孩子」→ companions 填 老人 / 儿童。

示例：
输入「带爸妈去，节奏慢点，不吃辣，一定要去故宫」
输出 {companions: ["老人"], physical_level: "relaxed", dietary: ["不吃辣"],
      must_visit: ["故宫"], 其余留空}"""


class ConstraintOverrides(BaseModel):
    """从自然语言里解析出的条件。空值表示用户没提，保留原设置。"""

    daily_start_hour: int | None = Field(
        default=None, description="每天最早出发的小时（0-23），未提及留空"
    )
    daily_end_hour: int | None = Field(
        default=None, description="每天最晚结束的小时（0-23），未提及留空"
    )
    companions: list[str] = Field(
        default_factory=list, description="同行人，如 老人、儿童、婴儿、孕妇"
    )
    physical_level: Literal["relaxed", "normal", "intense"] | None = Field(
        default=None, description="体力档位，未提及留空"
    )
    preferences: list[str] = Field(
        default_factory=list, description="旅行偏好，如 自然风光、博物馆、小众"
    )
    must_visit: list[str] = Field(default_factory=list, description="一定要去的地方")
    avoid: list[str] = Field(default_factory=list, description="明确不想去或想避开的东西")
    dietary: list[str] = Field(default_factory=list, description="饮食限制，如 不吃辣、素食")
    budget_total: int | None = Field(
        default=None, description="总预算（元），仅在用户明确给出数字时填写"
    )
    budget_hotel_per_night: int | None = Field(
        default=None,
        description="每晚住宿预算（元）。注意区分：「预算 500 一晚的酒店」填这里，"
        "「总共 5000 元」填 budget_total",
    )
    hotel_near_poi: str | None = Field(default=None, description="希望住宿靠近的景点或地标")

    def apply_to(self, constraints: dict) -> tuple[dict, list[str]]:
        """把解析结果合并进硬性条件。返回新条件与本次生效的改动说明。"""
        from datetime import time

        merged = dict(constraints)
        notes: list[str] = []

        if self.daily_start_hour is not None and 0 <= self.daily_start_hour <= 23:
            merged["daily_start_time"] = time(self.daily_start_hour, 0).isoformat()
            notes.append(f"每日出发时间 → {self.daily_start_hour}:00")
        if self.daily_end_hour is not None and 0 <= self.daily_end_hour <= 23:
            merged["daily_end_time"] = time(self.daily_end_hour, 0).isoformat()
            notes.append(f"每日结束时间 → {self.daily_end_hour}:00")

        for field in ("companions", "preferences", "must_visit", "avoid", "dietary"):
            incoming = getattr(self, field)
            if not incoming:
                continue
            current = list(merged.get(field) or [])
            added = [x for x in incoming if x not in current]
            if added:
                merged[field] = [*current, *added]
                notes.append(f"{field} → {'、'.join(added)}")

        if self.physical_level:
            merged["physical_level"] = self.physical_level
            notes.append(f"体力档位 → {self.physical_level}")
        if self.budget_total:
            merged["budget_total"] = self.budget_total
            notes.append(f"总预算 → {self.budget_total} 元")
        if self.budget_hotel_per_night:
            merged["budget_hotel_per_night"] = self.budget_hotel_per_night
            notes.append(f"每晚住宿预算 → {self.budget_hotel_per_night} 元")
        if self.hotel_near_poi:
            merged["hotel_near_poi"] = self.hotel_near_poi
            notes.append(f"住宿靠近 → {self.hotel_near_poi}")

        return merged, notes


def parse_constraints(llm: LLM, request: str) -> ConstraintOverrides:
    """解析用户需求。失败时返回空结果，不影响主流程。"""
    if not request.strip():
        return ConstraintOverrides()
    try:
        return llm.structured(
            [
                {"role": "system", "content": INTAKE_SYSTEM},
                {"role": "user", "content": request},
            ],
            ConstraintOverrides,
            temperature=0.0,
            max_retries=1,
        )
    except Exception:  # noqa: BLE001
        return ConstraintOverrides()
