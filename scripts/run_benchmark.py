"""运行旅行助手 Benchmark。

示例：
    uv run python scripts\\run_benchmark.py --list-cases
    uv run python scripts\\run_benchmark.py --split dev --limit 3 --variants all
    uv run python scripts\\run_benchmark.py --variants all --runs 3
"""

from __future__ import annotations

import argparse
import contextlib
import sys
from dataclasses import replace
from datetime import datetime
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    with contextlib.suppress(AttributeError, OSError):
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.benchmark.models import CaseRunRecord  # noqa: E402
from src.benchmark.runner import (  # noqa: E402
    DEFAULT_CASES_PATH,
    VARIANT_LABELS,
    build_report,
    load_cases,
    render_markdown,
    run_benchmark,
    select_variants,
    write_outputs,
)
from src.config import PROJECT_ROOT, load_settings  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="智能旅行助手 · 离线 Benchmark")
    parser.add_argument(
        "--cases",
        default=str(DEFAULT_CASES_PATH),
        help="JSONL 测试集路径",
    )
    parser.add_argument(
        "--list-cases",
        action="store_true",
        help="只列出测试用例，不调用模型",
    )
    parser.add_argument(
        "--variants",
        default="all",
        help="single、multi、full，逗号分隔；all 表示三组全跑",
    )
    parser.add_argument(
        "--split",
        choices=["all", "dev", "test"],
        default="all",
        help="选择数据集划分",
    )
    parser.add_argument(
        "--case-id",
        default="",
        help="只跑指定用例，多个 id 用逗号分隔",
    )
    parser.add_argument("--limit", type=int, default=0, help="最多跑多少条用例，0 表示不限")
    parser.add_argument("--runs", type=int, default=1, help="每种方案对每条用例运行几轮")
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="并发的用例-方案任务数；默认 1，建议先小规模验证后再调高",
    )
    parser.add_argument(
        "--output-dir",
        default="",
        help="结果输出目录，默认写入 benchmarks/results/<时间戳>/",
    )
    parser.add_argument("--model", default="", help="临时覆盖 DEEPSEEK 模型名")
    return parser.parse_args()


def _select_cases(
    cases_path: Path,
    *,
    split: str,
    case_ids_raw: str,
    limit: int,
):
    cases = load_cases(cases_path)
    if split != "all":
        cases = [case for case in cases if case.split == split]
    if case_ids_raw.strip():
        wanted = {item.strip() for item in case_ids_raw.split(",") if item.strip()}
        cases = [case for case in cases if case.id in wanted]
        missing = wanted - {case.id for case in cases}
        if missing:
            raise ValueError(f"找不到用例: {', '.join(sorted(missing))}")
    if limit > 0:
        cases = cases[:limit]
    if not cases:
        raise ValueError("筛选后没有可运行用例")
    return cases


def _print_cases(cases) -> None:
    print(f"共 {len(cases)} 条用例")
    print("id              split  city    days  total_budget  hotel/night  weather_probabilities")
    for case in cases:
        c = case.constraints
        print(
            f"{case.id:<15} {case.split:<6} {case.city:<6} "
            f"{c.day_count:<5} {str(c.budget_total or '-'):<13} "
            f"{str(c.budget_hotel_per_night or '-'):<12} {case.weather_probabilities}"
        )


def _progress(record: CaseRunRecord) -> None:
    label = VARIANT_LABELS[record.variant]
    if not record.completed:
        status = "ERROR"
    elif record.score.end_to_end_success:
        status = "PASS"
    else:
        status = "FAIL"
    rules = ",".join(rule.rule for rule in record.score.failed_rules)
    suffix = f" [{rules}]" if rules else ""
    print(
        f"[{label}] {record.case_id} #{record.run_index} "
        f"{status} {record.wall_latency_ms / 1000:.1f}s "
        f"calls={record.llm.calls} tokens={record.llm.total_tokens}{suffix}",
        flush=True,
    )


def main() -> int:
    args = parse_args()
    cases_path = Path(args.cases).expanduser().resolve()
    try:
        cases = _select_cases(
            cases_path,
            split=args.split,
            case_ids_raw=args.case_id,
            limit=args.limit,
        )
        variants = select_variants(args.variants)
    except ValueError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2

    if args.list_cases:
        _print_cases(cases)
        return 0

    settings = load_settings()
    if not settings.deepseek_key:
        print("错误：未配置 DEEPSEEK_API_KEY，无法运行真实 Benchmark。", file=sys.stderr)
        return 2
    if args.model.strip():
        settings = replace(settings, deepseek_model=args.model.strip())
    # Benchmark 固定使用回放数据，不触碰真实 API，也不在主项目 data/runs 下落日志。
    settings = replace(settings, data_mode="mock", trace_enabled=False)

    print(
        f"Benchmark 开始：{len(cases)} 条用例 × {len(variants)} 种方案 × {args.runs} 轮，"
        f"并发 {args.workers}，模型 {settings.deepseek_model}"
    )
    records = run_benchmark(
        cases,
        variants,
        settings,
        runs=args.runs,
        workers=args.workers,
        progress=_progress,
    )
    report = build_report(
        cases,
        variants,
        records,
        runs=args.runs,
        model=settings.deepseek_model,
        settings=settings,
        dataset_path=cases_path,
    )

    if args.output_dir:
        output_dir = Path(args.output_dir).expanduser().resolve()
    else:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        output_dir = PROJECT_ROOT / "benchmarks" / "results" / stamp
    write_outputs(output_dir, report, records)

    print()
    print(render_markdown(report))
    print(f"结果已保存：{output_dir}")
    print(f"- 汇总：{output_dir / 'summary.json'}")
    print(f"- 原始结果：{output_dir / 'results.jsonl'}")
    print(f"- 可读报告：{output_dir / 'report.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
