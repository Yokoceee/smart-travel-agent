"""把行程导出成 Markdown 文件。"""

from __future__ import annotations

from pathlib import Path

from ..agents.render import render_plan
from ..schemas import TripPlan, VerificationReport


def to_markdown(plan: TripPlan, report: VerificationReport | None = None) -> str:
    return render_plan(plan, report)


def write_markdown(
    plan: TripPlan,
    report: VerificationReport | None = None,
    directory: Path | str = "data/exports",
) -> Path:
    out_dir = Path(directory)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{plan.destination}_{plan.start_date}_{plan.end_date}.md"
    path.write_text(to_markdown(plan, report), encoding="utf-8")
    return path
