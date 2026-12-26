"""极简 MCP stdio 客户端。

官方 Python SDK 只提供异步接口，而 LangGraph 与 Streamlit 这条链路里同步调用更省心，
因此这里实现一个同步、可复用会话的最小客户端。

协议要点：
- stdio 传输使用「按行分隔的 JSON」(newline-delimited JSON)，不是 LSP 那种
  Content-Length 头。
- 先 initialize，再发 notifications/initialized，之后才能 tools/call。
- 响应按 id 匹配。服务端可能先插播通知，所以读取时要循环跳过无关消息。
"""

from __future__ import annotations

import contextlib
import json
import queue
import subprocess
import threading
import time
from typing import Any


class MCPError(RuntimeError):
    pass


class StdioMCPClient:
    """与一个 MCP stdio 服务端保持长连接会话。"""

    def __init__(
        self,
        command: str,
        args: list[str],
        *,
        env: dict[str, str] | None = None,
        cwd: str | None = None,
        client_name: str = "travel-assistant",
        client_version: str = "0.1.0",
        timeout: float = 30.0,
    ) -> None:
        self._timeout = timeout
        self._next_id = 0
        self._lock = threading.Lock()

        # stderr 直接丢弃，避免服务端日志填满管道导致阻塞（需要排查时可改为文件）
        self._proc = subprocess.Popen(
            [command, *args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
            cwd=cwd,
        )

        # 用后台线程把 stdout 推进队列，这样读取可以带超时
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._reader = threading.Thread(target=self._pump, daemon=True)
        self._reader.start()

        self.server_info: dict[str, Any] = {}
        self._initialize(client_name, client_version)

    # ---------- 内部 ----------

    def _pump(self) -> None:
        assert self._proc.stdout is not None
        for line in self._proc.stdout:
            self._lines.put(line)
        self._lines.put(None)  # 进程结束标记

    def _send(self, payload: dict[str, Any]) -> None:
        if self._proc.stdin is None:
            raise MCPError("MCP 进程的标准输入不可用")
        self._proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self._proc.stdin.flush()

    def _read(self) -> dict[str, Any]:
        try:
            line = self._lines.get(timeout=self._timeout)
        except queue.Empty as exc:
            raise MCPError(f"MCP 响应超时（{self._timeout}s）") from exc
        if line is None:
            raise MCPError("MCP 进程已退出")
        line = line.strip()
        if not line:
            return {}
        try:
            return json.loads(line)
        except json.JSONDecodeError as exc:
            raise MCPError(f"MCP 返回非 JSON: {line[:200]}") from exc

    def _request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._lock:
            self._next_id += 1
            req_id = self._next_id
            self._send(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "method": method,
                    "params": params or {},
                }
            )
            deadline = time.monotonic() + self._timeout
            while True:
                if time.monotonic() > deadline:
                    raise MCPError(f"MCP 调用 {method} 超时")
                msg = self._read()
                if msg.get("id") != req_id:
                    continue  # 通知或其它请求的响应，跳过
                if "error" in msg:
                    raise MCPError(f"MCP {method} 失败: {msg['error']}")
                result = msg.get("result")
                return result if isinstance(result, dict) else {}

    def _notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params or {}})

    def _initialize(self, name: str, version: str) -> None:
        result = self._request(
            "initialize",
            { 
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": name, "version": version},
            },
        )
        self.server_info = result.get("serverInfo", {}) if result else {}
        self._notify("notifications/initialized")

    # ---------- 对外 ----------

    def list_tools(self) -> list[dict[str, Any]]:
        return self._request("tools/list").get("tools", [])

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> str:
        """调用工具并返回拼接后的文本内容。"""
        result = self._request("tools/call", {"name": name, "arguments": arguments or {}})
        if result.get("isError"):
            raise MCPError(f"工具 {name} 返回错误: {result}")
        chunks: list[str] = []
        for item in result.get("content", []) or []:
            if isinstance(item, dict) and item.get("type") == "text":
                chunks.append(str(item.get("text", "")))
        return "\n".join(chunks)

    def call_tool_json(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        """调用工具并把返回的文本按 JSON 解析。"""
        text = self.call_tool(name, arguments)
        if not text.strip():
            return None
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            # 部分工具返回非严格 JSON，交给调用方决定怎么处理
            return text

    def close(self) -> None:
        try:
            if self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
        finally:
            for stream in (self._proc.stdin, self._proc.stdout):
                if stream is not None:
                    with contextlib.suppress(OSError):
                        stream.close()

    def __enter__(self) -> StdioMCPClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
