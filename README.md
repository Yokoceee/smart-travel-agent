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

### 一键启动（推荐）

双击项目根目录的 **`start.bat`**。它会自动打开浏览器，关掉窗口即停止服务。

> 该文件必须是 CRLF 换行且只含 ASCII 字符。批处理里混入中文时，
> cmd 用的代码页与 `chcp 65001` 的生效时机不一致，会把命令行从中间截断，
> 报出 "is not recognized as an internal or external command" 之类的错。

### 验证链路

```powershell
uv run python scripts\verify_links.py
```

逐项检查飞猪景点、飞猪酒店、景点周边酒店、Open-Meteo、高德 MCP、DeepSeek tool calling。

### Benchmark 评测

仓库内置 50 条受控旅行需求，对比单 Agent ReAct 基线、无校验多 Agent 和完整系统：

```powershell
uv run python scripts\run_benchmark.py --list-cases
uv run python scripts\run_benchmark.py --split dev --limit 3 --variants all
uv run python scripts\run_benchmark.py --variants all --runs 3
```

评测固定工具返回数据，自动统计硬约束通过率、事实引用准确率、结构合法率、
端到端成功率和雨天适配率。详细说明见
[benchmarks/travel/README.md](benchmarks/travel/README.md)。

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

分两套，分工不同：

**自研 trace（演示用）**——每次规划都会把完整执行链路落盘到
`data/runs/<run_id>.json`，记录每个 span 的 Agent、工具、输入输出、耗时与状态。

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

**Langfuse（开发期排查用，可选）**——装上并配好密钥后自动接入：

```powershell
uv sync --extra langfuse
# 然后 .env 里填 LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY / LANGFUSE_HOST
```

未安装或未配置时自动降级，不影响主链路。

## 记忆

四层记忆，分工明确：

| 层 | 内容 | 存储 | 生命周期 |
|---|---|---|---|
| 工作记忆 | 当前行程草稿与图状态 | LangGraph State | 单次运行 |
| 对话历史 | 多轮消息，滑动窗口 + 摘要压缩 | SQLite | 单会话 |
| 长期画像 | 常驻城市、偏好、忌口、同行人、消费档 | SQLite | 跨会话 |
| 语义记忆 | 历史偏好条目，可检索 | SQLite | 跨会话 |

传入 `--user`（命令行）或在侧边栏填「用户 ID」（界面）即启用。画像会被
渲染成文本注入三个 Agent 的提示词，规划结束后再更新画像。

**写入策略是这里最关键的设计。** 不是所有对话都写进长期记忆——把一次性信息
（这次去杭州、这次预算 5000）也记下来，画像很快会被噪音污染，越用越不准。
所以有一个独立的抽取步骤判断「这条信息是否稳定且可复用」，只在明确表达时才记。

```powershell
uv run python scripts\run_plan.py --user demo-user --request "不喜欢人多，不吃辣"
```

## 导出

行程可导出为 **Markdown** 和 **.ics 日历**（可直接导入手机日历）。

```powershell
uv run python scripts\run_plan.py --export
```

界面里也有下载按钮。.ics 的时间使用浮动时间，且写入时用 `newline=""` 关闭
Windows 的换行翻译——否则会写出 `\r\r\n`，违反 RFC 5545 导致部分客户端拒绝导入。

## 局部重规划

用户说「第二天太赶了」时，不必整趟重新生成——那样第一天和第三天都会变。
局部重规划只重排指定的一天：

```powershell
uv run python scripts\run_plan.py --replan-day 2 --feedback "太赶了，去掉一个景点"
```

界面对应「✏️ 局部调整」标签页。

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
    replan.py            局部重规划（只改一天）
    render.py            行程渲染
  memory/
    store.py             SQLite 持久化（画像 / 对话 / 记忆 / 历史行程）
    profile.py           长期用户画像与合并规则
    conversation.py      滑动窗口 + 摘要压缩
    extractor.py         写入策略：判断什么值得长期记住
  export/
    ics.py               .ics 日历
    markdown.py          Markdown
  observability/
    trace.py             自研 trace 采集与落盘
    langfuse_sink.py     可选 Langfuse 接入（未配置时自动降级）
  ui/app.py              Streamlit 界面
scripts/                 环境搭建、链路验证、命令行运行、调试工具
tests/                   单元测试
data/                    缓存与运行记录（gitignore）
```
