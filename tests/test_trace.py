"""Trace 采集测试，包括局部重排后链路延续的回归用例。"""

from __future__ import annotations

import json
from pathlib import Path

from src.observability import Tracer


class TestTracer:
    def test_record_and_summary(self):
        t = Tracer("run-1")
        t.record(name="检索", agent="景点 Agent", kind="tool", duration_ms=120)
        t.record(name="校验", agent="校验器", kind="verify", status="ok")

        s = t.summary()
        assert s["run_id"] == "run-1"
        assert s["span_count"] == 2
        assert "景点 Agent" in s["agents"]
        assert "检索" in s["tools_called"]
        assert s["errors"] == []

    def test_step_records_error_status(self):
        t = Tracer()
        try:
            with t.step(name="会失败的步骤", agent="测试"):
                raise ValueError("boom")
        except ValueError:
            pass
        assert t.spans[0].status == "error"
        assert "boom" in t.spans[0].output

    def test_preview_truncates(self):
        t = Tracer(max_preview=10)
        span = t.record(name="x", agent="a", input="0123456789ABCDEF")
        assert span.input.endswith("…")
        assert len(span.input) == 11

    def test_save_writes_json(self, tmp_path: Path):
        t = Tracer("run-save")
        t.record(name="步骤", agent="测试")
        path = t.save(tmp_path)
        assert path.exists()
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["summary"]["span_count"] == 1
        assert len(data["spans"]) == 1


class TestLoad:
    """回归用例：局部重排必须延续原链路。

    此前重排会新建一个空 Tracer，导致重排后 trace 只剩一条记录，
    界面上的 Agent 执行链路直接断掉。
    """

    def test_load_restores_previous_spans(self):
        first = Tracer("run-x")
        first.record(name="景点筛选", agent="景点 Agent", kind="node")
        first.record(name="search_attractions", agent="景点 Agent", kind="tool")

        second = Tracer("run-x")
        second.load(first.to_dicts())
        second.record(name="局部重排 Day2", agent="计划生成 Agent", kind="llm")

        s = second.summary()
        assert s["span_count"] == 3  # 2 条旧记录 + 1 条新记录
        assert "search_attractions" in s["tools_called"]
        assert "景点 Agent" in s["agents"]

    def test_load_empty_is_noop(self):
        t = Tracer()
        t.load([])
        assert t.spans == []

    def test_load_preserves_status_and_duration(self):
        first = Tracer()
        first.record(name="x", agent="a", kind="tool", status="error", duration_ms=42)
        second = Tracer()
        second.load(first.to_dicts())
        assert second.spans[0].status == "error"
        assert second.spans[0].duration_ms == 42
