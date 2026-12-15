"""探测高德 MCP 各工具的返回结构，用于编写解析逻辑。

用法: uv run python scripts\\probe_amap.py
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

# 西湖(经度,纬度) 与 飞来峰(经度,纬度)
XIHU = "120.121303,30.222741"
FEILAIFENG = "120.101101,30.239119"

CALLS: list[tuple[str, dict]] = [
    ("maps_weather", {"city": "杭州"}),
    ("maps_text_search", {"keywords": "博物馆", "city": "杭州"}),
    (
        "maps_direction_transit_integrated",
        {"origin": XIHU, "destination": FEILAIFENG, "city": "杭州", "cityd": "杭州"},
    ),
    ("maps_distance", {"origins": XIHU, "destination": FEILAIFENG, "type": "3"}),
]


def main() -> int:
    settings = load_settings()
    amap_pkg = NODE_MODULES / "@amap" / "amap-maps-mcp-server"
    env = subprocess_env()
    env["AMAP_MAPS_API_KEY"] = settings.amap_key

    with StdioMCPClient(
        str(NODE_EXE),
        [str(amap_pkg / "build" / "index.js")],
        env=env,
        cwd=str(amap_pkg),
        timeout=60,
    ) as client:
        for name, args in CALLS:
            print("\n" + "=" * 70)
            print("CALL:", name, json.dumps(args, ensure_ascii=False))
            try:
                raw = client.call_tool(name, args)
            except Exception as exc:  # noqa: BLE001
                print("ERROR:", exc)
                continue
            try:
                parsed = json.loads(raw)
                print(json.dumps(parsed, ensure_ascii=False, indent=1)[:2600])
            except json.JSONDecodeError:
                print(raw[:2600])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
