"""记忆模块测试：存储、画像合并、写入策略。"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.memory.conversation import WINDOW_SIZE, Conversation
from src.memory.profile import UserProfile
from src.memory.store import MemoryStore


@pytest.fixture
def store(tmp_path: Path) -> MemoryStore:
    return MemoryStore(tmp_path / "test_memory.db")


class TestStore:
    def test_profile_roundtrip(self, store: MemoryStore):
        assert store.load_profile("u1") is None
        store.save_profile("u1", {"user_id": "u1", "home_city": "上海"})
        loaded = store.load_profile("u1")
        assert loaded is not None
        assert loaded["home_city"] == "上海"

    def test_profile_upsert_overwrites(self, store: MemoryStore):
        store.save_profile("u1", {"user_id": "u1", "home_city": "上海"})
        store.save_profile("u1", {"user_id": "u1", "home_city": "北京"})
        assert store.load_profile("u1")["home_city"] == "北京"

    def test_messages_window(self, store: MemoryStore):
        store.ensure_conversation("c1", "u1")
        for i in range(20):
            store.add_message("c1", "user", f"消息{i}")
        recent = store.recent_messages("c1", WINDOW_SIZE)
        assert len(recent) == WINDOW_SIZE
        assert recent[-1]["content"] == "消息19"  # 最新的在最后

    def test_memory_dedup(self, store: MemoryStore):
        store.add_memory("u1", "preference", "自然风光")
        store.add_memory("u1", "preference", "自然风光")
        assert len(store.list_memories("u1")) == 1

    def test_memory_search(self, store: MemoryStore):
        store.add_memory("u1", "preference", "喜欢自然风光")
        store.add_memory("u1", "avoid", "讨厌人多")
        hits = store.search_memories("u1", "自然")
        assert len(hits) == 1
        assert hits[0]["kind"] == "preference"

    def test_trip_history(self, store: MemoryStore):
        store.save_trip("u1", {"destination": "杭州", "start_date": "2026-10-01"})
        trips = store.list_trips("u1")
        assert len(trips) == 1
        assert trips[0]["destination"] == "杭州"


class TestProfileMerge:
    def test_merge_lists_are_unions(self):
        p = UserProfile(user_id="u1", preferences=["自然风光"])
        changed = p.merge({"preferences": ["自然风光", "博物馆"]})
        assert p.preferences == ["自然风光", "博物馆"]
        assert changed == ["preferences:博物馆"]  # 重复项不算新增

    def test_merge_scalar_only_when_present(self):
        p = UserProfile(user_id="u1", home_city="上海")
        p.merge({"home_city": None})
        assert p.home_city == "上海"
        p.merge({"home_city": "北京"})
        assert p.home_city == "北京"

    def test_empty_merge_reports_nothing(self):
        p = UserProfile(user_id="u1")
        assert p.merge({}) == []
        assert p.updated_at == ""

    def test_prompt_text(self):
        p = UserProfile(
            user_id="u1",
            home_city="上海",
            preferences=["自然风光"],
            avoid=["人多"],
        )
        text = p.to_prompt_text()
        assert "上海" in text
        assert "自然风光" in text
        assert "人多" in text

    def test_empty_prompt_text(self):
        assert UserProfile(user_id="u1").to_prompt_text() == "（暂无历史画像）"


class TestConversation:
    def test_add_and_context(self, store: MemoryStore):
        conv = Conversation(store, "c1", "u1")
        conv.add("user", "我想去杭州")
        conv.add("assistant", "好的")
        ctx = conv.context()
        assert any("杭州" in m["content"] for m in ctx)

    def test_summary_prepended(self, store: MemoryStore):
        conv = Conversation(store, "c1", "u1")
        conv.add("user", "你好")
        store.save_summary("c1", "用户想去杭州")
        ctx = conv.context()
        assert ctx[0]["role"] == "system"
        assert "用户想去杭州" in ctx[0]["content"]

    def test_needs_summary_threshold(self, store: MemoryStore):
        conv = Conversation(store, "c1", "u1")
        for i in range(5):
            conv.add("user", f"m{i}")
        assert not conv.needs_summary()


class TestExtractor:
    def test_empty_input_returns_empty_update(self):
        from src.memory.extractor import ProfileUpdate, extract_profile_updates

        class DummyLLM:
            def structured(self, *a, **k):  # pragma: no cover - 不应被调用
                raise AssertionError("空输入不应触发 LLM 调用")

        update = extract_profile_updates(DummyLLM(), "   ")
        assert isinstance(update, ProfileUpdate)
        assert update.is_empty()

    def test_llm_failure_is_swallowed(self):
        from src.memory.extractor import extract_profile_updates

        class BrokenLLM:
            def structured(self, *a, **k):
                raise RuntimeError("网络挂了")

        update = extract_profile_updates(BrokenLLM(), "我喜欢自然风光")
        assert update.is_empty()  # 记忆抽取失败不能影响主流程

    def test_is_empty_detection(self):
        from src.memory.extractor import ProfileUpdate

        assert ProfileUpdate().is_empty()
        assert not ProfileUpdate(preferences=["自然风光"]).is_empty()
