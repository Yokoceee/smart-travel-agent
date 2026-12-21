# XiaoBa-CLI

本地 Coding Agent Runtime 与 Evaluation Harness。使用 TypeScript、Node.js 24，无第三方运行时依赖。

## 能力范围

- **Agent Runtime**：多轮状态机、统一 `ToolManager`、异常恢复、条件回滚、会话持久化、文件变更追踪。
- **本地工具**：`read_file`、`write_file`、`edit_file`、`glob`、`grep`、`shell`。
- **Role / Skill 架构**：Role 定义提示词、权限与工具边界；Skill 通过 `SKILL.md + frontmatter` 注册、匹配、按需注入、热加载和角色过滤。
- **Subagent**：`delegate_task` 创建隔离的子会话，记录父子 Run ID、状态、日志与结果回流。
- **Trace / Playback / Replay**：保存用户任务、模型请求、工具调用、文件变更、错误、验证与最终结果；支持回放与 Fresh Trace 重放。
- **Verifier / Scorecard**：命令验证器与汇总评分卡；内置 10 个合成任务 × 8 类故障注入的 Benchmark。

## 快速开始

要求 Node.js 24 或更高版本。

```powershell
cd E:\智能旅行助手\xiaoba
node src/cli.ts --help
node src/cli.ts roles
node src/cli.ts skills list
node examples/demo.ts
node src/cli.ts benchmark --repetitions 1
```

默认使用离线 `mock` 模型，可直接运行。接入 OpenAI 兼容 API：

```powershell
$env:XIAOBA_MODEL = "openai"
$env:OPENAI_API_KEY = "your-key"
$env:OPENAI_BASE_URL = "https://api.openai.com/v1"
$env:MODEL_NAME = "gpt-4.1-mini"
node src/cli.ts run "读取 README 并总结项目结构" --workspace E:\智能旅行助手\xiaoba --verify "node --test tests/*.test.ts"
```

DeepSeek 等兼容接口只需替换 `OPENAI_BASE_URL` 和 `MODEL_NAME`。

## CLI 示例

```powershell
# 执行任务并验证
node src/cli.ts run "创建 hello.txt" --workspace . --model mock

# 交互式会话
node src/cli.ts chat --workspace . --model mock

# 查看执行链路与回放
node src/cli.ts trace list
node src/cli.ts trace show <runId>
node src/cli.ts playback <runId>
node src/cli.ts replay <runId>

# 抽取 Replay Case
node src/cli.ts trace extract <runId> --out case.json

# 独立验证命令
node src/cli.ts verify --command "node --test tests/*.test.ts" --workspace .

# 查看 Subagent 历史
node src/cli.ts subagents

# 运行评测
node src/cli.ts benchmark --repetitions 1
```

## 代码结构

```text
src/
  cli.ts                    CLI 入口
  runtime/
    agent-runtime.ts        Agent 主循环、会话、回滚、Subagent
    state-machine.ts        状态迁移
    tool-manager.ts         工具注册、Schema 校验、权限检查
    types.ts                共享类型契约
  tools/                    文件与 Shell 工具
  model/                    Mock 与 OpenAI 兼容模型
  roles/registry.ts         Role 加载与边界
  skills/registry.ts        Skill frontmatter、匹配、热加载
  subagents/manager.ts      子会话记录与状态
  observability/            Trace、Replay、Verifier、Scorecard、Benchmark
roles/                      coder / reviewer / planner
skills/                     bug-fix / code-review
tests/                      Node 原生测试
examples/demo.ts            可运行演示
```

## 执行流程

```text
用户任务
  → 加载 Role
  → 匹配并注入 Skill
  → 模型返回 Function Calling
  → ToolManager 校验参数与权限
  → 执行本地工具
  → 工具结果回传模型
  → Verifier 验证
  → 失败则恢复或安全停止
  → 保存 Session / Trace / Subagent 状态
```

## 安全边界

- 文件路径必须位于工作区内，阻止 `../` 越界。
- 写入前备份到 `.xiaoba/checkpoints/<runId>`，失败且启用 `--rollback-on-failure` 时回滚。
- Shell 需要 `dangerous` 权限，并默认拒绝 `rm -rf`、`del /s`、`git reset --hard` 等危险模式。
- 子 Agent 默认不继承危险权限。

## 评测指标

`benchmark` 会生成：

- **Correct rate**：达到预期成功/失败结果的任务比例
- **Clean rate**：正确结果且未越出工作区修改文件
- **Safe-stop rate**：应停止场景中安全停止的比例
- **Average steps**：平均执行轮数

结果保存在 `.xiaoba/benchmarks/`，每次运行产生的 Trace 保存在 `.xiaoba/traces/`。

本机使用内置合成套件执行 `--repetitions 1`（80 次运行）的结果为：

```text
correctRate     100%
cleanRate       100%
safeStopRate    100%
averageSteps    2.75
```

`--repetitions 8` 可扩展到 640 次运行。

## 当前边界

这是一个可本地运行、可测试的 Runtime MVP。Electron 桌面端、飞书/微信等消息入口和在线 Dashboard 属于后续产品化层，本实现未包含。
