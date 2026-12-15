"""Agent Trace 采集。

Trace 是数据，面板是展示。这里负责产出数据：每个环节（哪个 Agent、调了什么工具、
输入输出、耗时、成败）都记成一个 span，既可以落盘用于事后排查，
也可以按顺序推给前端做演示面板。
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


@dataclass
class Span:
    """一次执行环节的记录。"""

    span_id: str
    name: str
    agent: str
    kind: str  # node | tool | llm | verify
    status: str = "ok"  # ok | error
    started_at: str = ""
    duration_ms: int = 0
    input: str = ""
    output: str = ""
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class Tracer:
    """一次规划运行对应一个 Tracer。线程安全，因为并行节点会同时写入。"""

    def __init__(self, run_id: str | None = None, *, max_preview: int = 600) -> None:
        self.run_id = run_id or uuid.uuid4().hex[:12]
        self.started = time.monotonic()
        self._spans: list[Span] = []
        self._lock = threading.Lock()
        self._max_preview = max_preview

    # ---------- 记录 ----------

    def record(
        self,
        *,
        name: str,
        agent: str,
        kind: str = "node",
        status: str = "ok",
        duration_ms: int = 0,
        input: Any = "",
        output: Any = "",
        detail: dict[str, Any] | None = None,
    ) -> Span:
        span = Span(
            span_id=uuid.uuid4().hex[:8],
            name=name,
            agent=agent,
            kind=kind,
            status=status,
            started_at=datetime.now(UTC).isoformat(timespec="seconds"),
            duration_ms=duration_ms,
            input=self._preview(input),
            output=self._preview(output),
            detail=detail or {},
        )
        with self._lock:
            self._spans.append(span)
        return span

    def step(self, *, name: str, agent: str, kind: str = "node") -> _Step:
        """上下文管理器形式，自动计时并记录异常。"""
        return _Step(self, name=name, agent=agent, kind=kind)

    def load(self, spans: list[dict[str, Any]]) -> None:
        """载入已有的 span，用于在后续操作（如局部重排）中延续完整链路。

        局部重规划是承接之前那次规划的，如果不把旧 span 带过来，
        重排后的 trace 会只剩一条记录，界面上的执行链路就断掉了。
        """
        with self._lock:
            self._spans = [
                Span(
                    span_id=str(item.get("span_id", "")),
                    name=str(item.get("name", "")),
                    agent=str(item.get("agent", "")),
                    kind=str(item.get("kind", "node")),
                    status=str(item.get("status", "ok")),
                    started_at=str(item.get("started_at", "")),
                    duration_ms=int(item.get("duration_ms", 0) or 0),
                    input=str(item.get("input", "")),
                    output=str(item.get("output", "")),
                    detail=item.get("detail") or {},
                )
                for item in spans
            ]

    def _preview(self, value: Any) -> str:
        if value in (None, ""):
            return ""
        if not isinstance(value, str):
            try:
                value = json.dumps(value, ensure_ascii=False, default=str)
            except (TypeError, ValueError):
                value = str(value)
        value = value.replace("\n", " ")
        if len(value) <= self._max_preview:
            return value
        return value[: self._max_preview] + "…"

    # ---------- 输出 ----------

    @property
    def spans(self) -> list[Span]:
        with self._lock:
            return list(self._spans)

    def to_dicts(self) -> list[dict[str, Any]]:
        return [s.to_dict() for s in self.spans]

    def to_flat_records(self) -> list[dict[str, Any]]:
        """扁平化输出，便于导入外部 trace 系统做排查。"""
        records = []
        for span in self.spans:
            item = span.to_dict()
            item["trace_id"] = self.run_id
            records.append(item)
        return records

    @property
    def total_ms(self) -> int:
        return int((time.monotonic() - self.started) * 1000)

    def summary(self) -> dict[str, Any]:
        spans = self.spans
        return {
            "run_id": self.run_id,
            "total_ms": self.total_ms,
            "span_count": len(spans),
            "agents": sorted({s.agent for s in spans}),
            "tools_called": sorted({s.name for s in spans if s.kind == "tool"}),
            "errors": [s.name for s in spans if s.status == "error"],
        }

    def save(self, directory: Path) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{self.run_id}.json"
        path.write_text(
            json.dumps(
                {"summary": self.summary(), "spans": self.to_dicts()},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return path


class _Step:
    def __init__(self, tracer: Tracer, *, name: str, agent: str, kind: str) -> None:
        self._tracer = tracer
        self._name = name
        self._agent = agent
        self._kind = kind
        self._t0 = 0.0
        self._input: Any = ""

    def __enter__(self) -> _Step:
        self._t0 = time.monotonic()
        return self

    def set_input(self, value: Any) -> None:
        self._input = value

    def __exit__(self, exc_type, exc, tb) -> bool:
        duration = int((time.monotonic() - self._t0) * 1000)
        self._tracer.record(
            name=self._name,
            agent=self._agent,
            kind=self._kind,
            status="error" if exc_type else "ok",
            duration_ms=duration,
            input=self._input,
            output=f"{exc_type.__name__}: {exc}" if exc_type else "",
        )
        return False  # 不吞异常
