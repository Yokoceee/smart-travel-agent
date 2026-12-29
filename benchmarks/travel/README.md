# 智能旅行助手 Benchmark

这个 Benchmark 用同一组旅行需求和同一份受控工具数据，对比三种实现：

| 名称 | 含义 |
|---|---|
| `single` | 单 Agent ReAct 基线：同一个模型、同一套工具，在最多 14 轮内自行搜索、筛选和编排，不预置候选 |
| `multi` | 多 Agent 基线：保留需求解析、景点/天气/住宿 Agent 和计划生成，但不经过校验器 |
| `full` | 完整系统：多 Agent + 确定性校验器 + 不通过时重排 |

## 数据集

`cases.jsonl` 共 50 条，按 `20 条 dev + 30 条 test` 划分，覆盖北京、上海、杭州、
成都、西安、广州、厦门、青岛，包含 2～6 天行程、低预算、多必去/避开点、
雨天和接近预算上限等场景。每条用例包含：

- 用户自然语言需求
- 结构化硬约束（日期、预算、每晚酒店预算、体力、必去/避开）
- 每日降水概率

景点、酒店和通勤数据由 `src/benchmark/fixtures.py` 固定生成。其作用是消除实时
天气和酒店价格变化对对照实验的干扰，**不是实时数据，也不代表真实酒店价格**。
真实 API 是否可用仍由 `scripts/verify_links.py` 单独检查。

## 运行

```powershell
# 只查看测试集，不调用模型
uv run python scripts\run_benchmark.py --list-cases

# 小规模试跑
uv run python scripts\run_benchmark.py --split dev --limit 3 --variants all

# 只跑某条用例
uv run python scripts\run_benchmark.py --case-id dev-001 --variants single,multi,full

# 最终评测（LLM 有随机性，建议每种方案每条用例跑 3 轮）
uv run python scripts\run_benchmark.py --variants all --runs 3

# 50 条用例并发一轮评测
uv run python scripts\run_benchmark.py --variants all --runs 1 --workers 6
```

需要在项目根目录的 `.env` 中配置 `DEEPSEEK_API_KEY`。Benchmark 会使用
`.env` 中的模型名和推理设置，不调用酒店或天气真实 API。

结果默认写入 `benchmarks/results/<时间戳>/`：

- `report.md`：人直接看的对比表
- `summary.json`：机器可读的汇总指标
- `results.jsonl`：每条用例每次运行的行程、评分、错误、Token 与耗时

## 指标定义

- **硬约束通过率**：日期/天数、每日时间窗、总预算、每晚住宿预算、体力上限、
  必去/避开、闭馆日和酒店选择全部满足的比例。
- **事实引用准确率**：行程出现的景点和酒店 ID 中，来自固定候选集的比例。
- **结构合法率**：是否成功生成可解析并通过数据模型校验的 `TripPlan`。
- **端到端成功率**：正常执行、硬约束全部通过、且所有事实引用均正确的比例。
- **雨天适配率**：降水概率 ≥60% 的日期里，所安排景点为室内景点的比例。
- **Token/耗时**：每个方案的平均 LLM 调用次数、Token 数和墙钟耗时。

评分只检查约束和可验证事实，不判断“行程文案写得好不好”。`full` 如果把模型
在中间步骤编造的 ID 过滤掉，最终行程仍按过滤后的真实输出评分。

某一天没有安排景点也算合法安排，只要当天仍有其他活动且满足时间窗等约束。
