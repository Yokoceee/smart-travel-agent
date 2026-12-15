# 智能旅行助手

基于多 Agent 架构的国内旅行规划系统。输入目的地、日期和硬性条件，输出逐日行程
（景点安排 + 住宿推荐 + 天气提示 + 预算估算 + 可行性校验）。

## 架构

```
用户请求 + 硬性条件
        │
        ▼
   START ──┬── 景点 Agent   (模式 A: LLM 自主调用工具)
           ├── 天气 Agent   (模式 B: 代码固定流程)
           └── 住宿 Agent   (模式 A)
        │
        ▼ 扇入聚合
   计划生成 Agent ──▶ 可行性校验器 ──(不通过，带反馈)──┐
        ▲                                              │
        └──────────────────────────────────────────────┘
        │ (通过 / 达重试上限)
        ▼
   汇总 ──▶ 时间轴 + 地图 + 预算账本 + Agent Trace
```

**模式 A（LLM 自主调用工具）** 用于有决策空间的模块——住宿 Agent 会在候选超预算时
自己决定放宽条件重搜，这个逻辑没有写在代码里。

**模式 B（代码固定流程）** 用于参数固定的模块——天气查询一次调用即可，
包成 tool 只会白多一轮 LLM 往返。

判定标准只有一条：**这个取数动作是否需要 LLM 参与决策。**

校验不通过时，问题会以结构化文本回传给计划生成 Agent 触发重排（Reflexion 模式），
最多两轮。实测中第一版行程经常因每日时长超限被拦下，第二版修正后才输出。

详见 [DESIGN.md](DESIGN.md)。

## 数据源

| 用途 | 数据源 | 接入方式 | 需要 key |
|---|---|---|---|
| 景点、住宿 | 飞猪 FlyAI | 官方 CLI → 飞猪 MCP | 否（可选） |
| 天气现象/风力、路线、POI 详情 | 高德 | MCP (stdio) | **是** |
| 降水概率、UV、逐小时天气 | Open-Meteo | REST | 否 |
| 离线 / 测试 | Mock | 内置 | 否 |

**核心原则：Agent 层不感知数据来源。** 所有数据源都实现在
`src/providers/base.py` 定义的 Protocol 之下，替换实现时 Agent 代码零改动。

## 环境搭建

### Python 环境（uv）

项目用 **uv** 管理，会根据 `.python-version` 自动下载 Python 3.13，
不依赖系统里已装的 Python 版本。

```powershell
uv sync                      # 安装依赖
uv run python ...            # 运行脚本
uv add <包名>                 # 添加依赖
uv run ruff check .          # 代码检查
uv run pytest                # 跑测试
```

依赖声明在 `pyproject.toml`，锁定版本在 `uv.lock`（应提交到版本库）。

### Node 环境

飞猪 CLI 与高德 MCP server 都是 Node 程序：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_node.ps1
```

安装到项目内 `.tools\node`，不需要管理员权限，删除 `.tools` 即可完全卸载。

> PowerShell 默认禁止运行 `npm.ps1`，请使用 `npm.cmd` / `npx.cmd`。

### 配置密钥

```powershell
Copy-Item .env.example .env
```

编辑 `.env`，至少填入 `AMAP_MAPS_API_KEY` 与 `DEEPSEEK_API_KEY`。

- 高德开放平台：https://lbs.amap.com/ —— **Key 类型必须选「Web服务」**
- DeepSeek：https://platform.deepseek.com/
- 飞猪 FlyAI（可选）：https://open.fly.ai/

## 使用

### 验证链路

```powershell
uv run python scripts\verify_links.py
```

逐项检查飞猪景点、飞猪酒店、景点周边酒店、Open-Meteo、高德 MCP、DeepSeek tool calling。

### 命令行规划

```powershell
uv run python scripts\run_plan.py --city 杭州 --days 3 --budget 6000 --show-trace
```

### Web 界面

```powershell
uv run streamlit run src/ui/app.py
```

左侧边栏是**硬指标窗口**（目的地、日期、预算、体力档位、同行人、必去/不去），
这些条件会被注入 Agent 作为必须满足的约束。主区域有四个标签页：
行程、地图、预算、Agent Trace。

### 调试工具

```powershell
uv run python scripts\dump_amap_tools.py   # 打印高德 MCP 的工具与参数 schema
uv run python scripts\probe_amap.py        # 探测高德各接口的返回结构
```

## 可观测性

每次规划都会把完整执行链路落盘到 `data/runs/<run_id>.json`，
记录每个 span 的 Agent、工具、输入输出、耗时与状态。

界面的 Agent Trace 标签页按业务语义展示协作链路，例如：

```
[景点 Agent] 检索到 71 个候选，选定 9 个（调用工具 22 次）
[住宿 Agent] 检索到 24 个候选，选定 3 个（调用工具 16 次）
[天气 Agent] 取到 2 天天气，其中 0 天降水概率偏高
[计划生成 Agent] 生成第 1 版行程，共 3 天，预估花费 1976~2617 元
[校验器] 校验未通过，发现 3 个错误、0 个提醒
[计划生成 Agent] 生成第 2 版行程，共 3 天，预估花费 3255~4061 元
[校验器] 校验通过，发现 0 个错误、0 个提醒
```

## 已知限制

**飞猪免费档的酒店价格是脱敏档位**（`¥3xx`），评分为空。价格按区间处理
（`¥3xx` → [300, 399]），评分缺失时用飞猪榜单与高德 POI 评分补足。
因此精确比价做不了，但价格档位过滤与预算估算可用。

**天气只覆盖未来 16 天**（Open-Meteo 上限），且高德天气只提供约 4 天。
行程日期超出范围时，系统会如实标注"天气数据未提供"，不会编造。

**费用为估算值**。门票价格来自模型基于常识的估计，不是实时票价，
行程中已标注"以现场为准"。

## 目录结构

```
src/
  config.py              配置与路径解析
  llm.py                 DeepSeek 客户端（含结构化输出与重试）
  schemas/               数据契约（Pydantic）
    common.py            坐标、价格区间、来源标注
    attraction.py        景点
    hotel.py             酒店、通勤
    weather.py           天气
    plan.py              行程、硬性约束、校验报告
  providers/             数据源（Agent 不感知具体来源）
    base.py              四个 Protocol —— Agent 与外部世界唯一的合同
    amap.py              高德 MCP 客户端与天气/路线/POI
    flyai.py             飞猪 CLI 封装
    openmeteo.py         Open-Meteo 天气
    composite.py         多源合并
    mock.py              离线数据源
    mcp_stdio.py         极简 MCP stdio 客户端
  tools/                 暴露给 LLM 的工具（模式 A）
  agents/
    state.py             LangGraph 共享状态
    models.py            面向 LLM 的结构化输出模型
    react.py             工具调用循环
    nodes.py             四个 Agent + 校验 + 收尾节点
    verifier.py          确定性可行性校验
    graph.py             编排图与对外入口
    render.py            行程渲染
  observability/         trace 采集与落盘
  ui/app.py              Streamlit 界面
scripts/                 环境搭建、链路验证、命令行运行、调试工具
tests/                   单元测试
data/                    缓存与运行记录（gitignore）
```

