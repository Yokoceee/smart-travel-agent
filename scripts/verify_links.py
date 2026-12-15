"""链路验证：逐个检查数据源与 LLM 是否可用，并打印样例数据。

用法:
    uv run python scripts\\verify_links.py
"""

from __future__ import annotations

import contextlib
import sys
import traceback
from datetime import date, timedelta
from pathlib import Path

# Windows 控制台默认 GBK，强制切到 UTF-8，避免中文与符号乱码
for _stream in (sys.stdout, sys.stderr):
    with contextlib.suppress(AttributeError, OSError):
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import load_settings  # noqa: E402

CITY = "杭州"
START = date.today() + timedelta(days=20)
END = START + timedelta(days=2)

_results: list[tuple[str, str, str]] = []


def check(name: str):
    def deco(fn):
        def wrapper():
            try:
                detail = fn() or ""
                _results.append((name, "OK", detail))
            except Exception as exc:  # noqa: BLE001
                _results.append((name, "FAIL", f"{type(exc).__name__}: {exc}"))
                if "--verbose" in sys.argv:
                    traceback.print_exc()

        return wrapper

    return deco


@check("飞猪 · 景点")
def check_flyai_attractions() -> str:
    from src.providers.flyai import FlyAIAttractionProvider

    items = FlyAIAttractionProvider().search_attractions(CITY, limit=3)
    lines = [f"  返回 {len(items)} 条"]
    for a in items:
        lines.append(
            f"    · {a.name} | {a.category} | {a.location.lat:.4f},{a.location.lng:.4f}"
            f" | {a.rank_text or '无榜单'}"
        )
    return "\n".join(lines)


@check("飞猪 · 酒店")
def check_flyai_hotels() -> str:
    from src.providers.flyai import FlyAIHotelProvider

    items = FlyAIHotelProvider().search_hotels(CITY, checkin=START, checkout=END, limit=3)
    lines = [f"  返回 {len(items)} 条"]
    for h in items:
        price = f"{h.price.raw} → [{h.price.min},{h.price.max}]" if h.price else "无价格"
        lines.append(f"    · {h.name} | {h.star} | {price} | {h.nearby_landmark or '无地标'}")
    return "\n".join(lines)


@check("飞猪 · 景点周边酒店")
def check_flyai_hotel_near_poi() -> str:
    from src.providers.flyai import FlyAIHotelProvider

    items = FlyAIHotelProvider().search_hotels(
        CITY, checkin=START, checkout=END, near_poi="西湖", sort="distance_asc", limit=3
    )
    lines = [f"  返回 {len(items)} 条"]
    for h in items:
        lines.append(f"    · {h.name} | {h.price.raw if h.price else '无价格'}")
    return "\n".join(lines)


@check("Open-Meteo · 逐日天气")
def check_openmeteo() -> str:
    import httpx

    resp = httpx.get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": 30.2741,
            "longitude": 120.1551,
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "timezone": "Asia/Shanghai",
            "forecast_days": 5,
        },
        timeout=20,
    )
    resp.raise_for_status()
    data = resp.json()["daily"]
    lines = [f"  返回 {len(data['time'])} 天"]
    for i in range(min(3, len(data["time"]))):
        lines.append(
            f"    · {data['time'][i]} {data['temperature_2m_min'][i]}~"
            f"{data['temperature_2m_max'][i]}°C 降水概率 "
            f"{data['precipitation_probability_max'][i]}%"
        )
    return "\n".join(lines)


@check("高德 · MCP 服务")
def check_amap_mcp() -> str:
    import json
    import subprocess

    from src.config import NODE_EXE, NODE_MODULES, subprocess_env

    amap_pkg = NODE_MODULES / "@amap" / "amap-maps-mcp-server"
    server_js = amap_pkg / "build" / "index.js"
    if not NODE_EXE.exists():
        raise RuntimeError("未找到项目内 Node，请先运行 scripts/setup_node.ps1")
    if not server_js.exists():
        raise RuntimeError("未安装高德 MCP server，请运行: npm i -g @amap/amap-maps-mcp-server")

    settings = load_settings()
    if not settings.amap_key:
        raise RuntimeError("未配置 AMAP_MAPS_API_KEY")

    # 用最小 MCP 客户端连上去，列出可用工具
    script = f"""
import {{Client}} from '@modelcontextprotocol/sdk/client/index.js';
import {{StdioClientTransport}} from '@modelcontextprotocol/sdk/client/stdio.js';
const t = new StdioClientTransport({{
  command: {json.dumps(str(NODE_EXE))},
  args: [{json.dumps(str(server_js))}],
  env: {{...process.env, AMAP_MAPS_API_KEY: {json.dumps(settings.amap_key)}}},
}});
const c = new Client(
  {{name: 'probe', version: '1.0'}},
  {{capabilities: {{}}}},
);
await c.connect(t);
const r = await c.listTools();
console.log(JSON.stringify(r.tools.map(x => x.name)));
await c.close();
"""
    proc = subprocess.run(
        [str(NODE_EXE), "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
        env=subprocess_env(),
        # 关键：@modelcontextprotocol/sdk 是嵌套安装在 amap 包内的，
        # ESM 的裸模块解析要从包目录出发，否则报 ERR_MODULE_NOT_FOUND。
        cwd=str(amap_pkg),
    )
    out = (proc.stdout or "").strip()
    if not out:
        raise RuntimeError(f"无输出 (exit={proc.returncode}): {(proc.stderr or '')[:400]}")
    tools = json.loads(out.splitlines()[-1])
    return f"  可用工具 {len(tools)} 个: {', '.join(tools)}"


@check("DeepSeek · tool calling")
def check_deepseek() -> str:
    from openai import OpenAI

    settings = load_settings()
    if not settings.deepseek_key:
        raise RuntimeError("未配置 DEEPSEEK_API_KEY")

    client = OpenAI(api_key=settings.deepseek_key, base_url=settings.deepseek_base_url)
    tools = [
        {
            "type": "function",
            "function": {
                "name": "get_weather",
                "description": "查询指定城市的天气",
                "parameters": {
                    "type": "object",
                    "properties": {"city": {"type": "string", "description": "城市名"}},
                    "required": ["city"],
                },
            },
        }
    ]
    resp = client.chat.completions.create(
        model=settings.deepseek_model,
        messages=[{"role": "user", "content": "杭州今天天气怎么样？"}],
        tools=tools,
        tool_choice="auto",
    )
    calls = resp.choices[0].message.tool_calls or []
    if not calls:
        raise RuntimeError("模型未发起 tool call，DeepSeek 的 function calling 可能不可用")
    return f"  模型成功发起调用: {calls[0].function.name}({calls[0].function.arguments})"


def main() -> int:
    settings = load_settings()
    settings.ensure_dirs()

    print("=" * 68)
    print("  链路验证  目的地:", CITY, f" 日期: {START} ~ {END}")
    print("=" * 68)

    for fn in (
        check_flyai_attractions,
        check_flyai_hotels,
        check_flyai_hotel_near_poi,
        check_openmeteo,
        check_amap_mcp,
        check_deepseek,
    ):
        fn()

    failed = 0
    for name, status, detail in _results:
        mark = "✓" if status == "OK" else "✗"
        print(f"\n{mark} {name}  [{status}]")
        if detail:
            print(detail)
        if status != "OK":
            failed += 1

    print("\n" + "=" * 68)
    print(f"  结果: {len(_results) - failed}/{len(_results)} 通过")
    if settings.warnings:
        for w in settings.warnings:
            print(f"  ! {w}")
    print("=" * 68)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
