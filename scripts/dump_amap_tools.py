"""打印高德 MCP 的工具清单与参数 schema，用于确认调用契约。

用法: uv run python scripts\\dump_amap_tools.py
"""

from __future__ import annotations

import contextlib
import json
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    with contextlib.suppress(AttributeError, OSError):
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import NODE_EXE, NODE_MODULES, load_settings, subprocess_env  # noqa: E402
from src.providers.mcp_stdio import StdioMCPClient  # noqa: E402


def main() -> int:
    settings = load_settings()
    amap_pkg = NODE_MODULES / "@amap" / "amap-maps-mcp-server"
    server_js = amap_pkg / "build" / "index.js"

    env = subprocess_env()
    env["AMAP_MAPS_API_KEY"] = settings.amap_key

    with StdioMCPClient(
        str(NODE_EXE),
        [str(server_js)],
        env=env,
        cwd=str(amap_pkg),
        timeout=60,
    ) as client:
        print("server:", json.dumps(client.server_info, ensure_ascii=False))
        for tool in client.list_tools():
            print("\n" + "=" * 70)
            print("TOOL:", tool.get("name"))
            print("DESC:", (tool.get("description") or "").strip()[:200])
            schema = tool.get("inputSchema") or {}
            props = schema.get("properties") or {}
            required = set(schema.get("required") or [])
            print("PARAMS:")
            for name, spec in props.items():
                flag = "*" if name in required else " "
                desc = (spec.get("description") or "").replace("\n", " ")[:70]
                print(f"  {flag} {name}: {spec.get('type')} — {desc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
