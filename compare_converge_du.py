#!/usr/bin/env python3
"""
Compare CFD timing logs in Converge_dU format.

Expected line format:
    <step>(<label>) <seconds>(s)
Example:
    12(IBMSERA7) 3.07e-01(s)

Usage examples:
    python compare_converge_du.py \
        --baseline "C:/.../flood-noSpeedUp/Converge_dU" \
        --case "opt1=C:/.../flood-speedUp1/Converge_dU" \
        --case "opt2=C:/.../flood-speedUp2/Converge_dU"

    python compare_converge_du.py \
        --baseline "C:/.../baseline/Converge_dU" \
        --case "speedupA=C:/.../speedupA/Converge_dU" \
        --skip-steps 5 --top-labels 12 --csv summary.csv
"""

from __future__ import annotations

import argparse
import csv
import math
import re
from dataclasses import dataclass
from pathlib import Path
from statistics import mean, median
from typing import Dict, List, Tuple

LINE_RE = re.compile(
    r"^\s*(?P<step>\d+)\((?P<label>[^)]+)\)\s+(?P<sec>[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\(s\)\s*$"
)


@dataclass
class Entry:
    step: int
    label: str
    sec: float


@dataclass
class CaseStats:
    name: str
    path: Path
    entries: List[Entry]
    step_totals: Dict[int, float]
    label_means: Dict[str, float]
    step_count: int
    line_count: int


def parse_case(path: Path, skip_steps: int) -> Tuple[List[Entry], Dict[int, float], Dict[str, float]]:
    entries: List[Entry] = []

    with path.open("r", encoding="utf-8", errors="ignore") as f:
        for raw in f:
            m = LINE_RE.match(raw)
            if not m:
                continue
            step = int(m.group("step"))
            if step < skip_steps:
                continue
            label = m.group("label")
            sec = float(m.group("sec"))
            entries.append(Entry(step=step, label=label, sec=sec))

    if not entries:
        raise ValueError(f"No parseable timing lines found in: {path}")

    step_totals: Dict[int, float] = {}
    label_values: Dict[str, List[float]] = {}

    for e in entries:
        step_totals[e.step] = step_totals.get(e.step, 0.0) + e.sec
        label_values.setdefault(e.label, []).append(e.sec)

    label_means = {k: mean(v) for k, v in label_values.items() if v}
    return entries, step_totals, label_means


def pct(a: float, b: float) -> float:
    if b == 0.0:
        return math.nan
    return 100.0 * a / b


def p95(values: List[float]) -> float:
    if not values:
        return math.nan
    s = sorted(values)
    idx = min(len(s) - 1, int(math.ceil(0.95 * len(s))) - 1)
    return s[idx]


def parse_case_arg(case_arg: str) -> Tuple[str, Path]:
    if "=" not in case_arg:
        p = Path(case_arg)
        return p.parent.name or p.stem, p
    name, p = case_arg.split("=", 1)
    return name.strip(), Path(p.strip())


def resolve_converge_du_path(path: Path) -> Path:
    # Accept either a directory (containing Converge_dU) or a direct file path.
    if path.is_dir():
        return path / "Converge_dU"
    return path


def summarize_case(name: str, path: Path, skip_steps: int) -> CaseStats:
    entries, step_totals, label_means = parse_case(path, skip_steps)
    return CaseStats(
        name=name,
        path=path,
        entries=entries,
        step_totals=step_totals,
        label_means=label_means,
        step_count=len(step_totals),
        line_count=len(entries),
    )


def print_header(title: str) -> None:
    print("\n" + "=" * 80)
    print(title)
    print("=" * 80)


def fmt(x: float) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "nan"
    return f"{x:.6f}"


def main() -> None:
    ap = argparse.ArgumentParser(description="Compare baseline vs speedup Converge_dU logs.")
    ap.add_argument("--baseline", required=True, help="Path to baseline Converge_dU")
    ap.add_argument(
        "--case",
        action="append",
        default=[],
        help="Case in form name=path (can be repeated). If no name given, parent folder name is used.",
    )
    ap.add_argument("--skip-steps", type=int, default=0, help="Ignore steps < N (warmup) [default: 0]")
    ap.add_argument("--top-labels", type=int, default=10, help="How many labels to show [default: 10]")
    ap.add_argument("--csv", default="", help="Optional output CSV summary path")
    args = ap.parse_args()

    baseline_path = resolve_converge_du_path(Path(args.baseline))
    if not baseline_path.exists():
        raise FileNotFoundError(f"Baseline file not found: {baseline_path}")

    if not args.case:
        raise ValueError("Provide at least one --case name=path")

    case_specs = [(name, resolve_converge_du_path(path)) for name, path in (parse_case_arg(c) for c in args.case)]
    for _, p in case_specs:
        if not p.exists():
            raise FileNotFoundError(f"Case file not found: {p}")

    base = summarize_case("baseline", baseline_path, args.skip_steps)
    cases = [summarize_case(name, path, args.skip_steps) for name, path in case_specs]

    base_step_vals = list(base.step_totals.values())
    base_mean_step = mean(base_step_vals)

    print_header("Baseline Summary")
    print(f"file: {base.path}")
    print(f"steps analyzed: {base.step_count}")
    print(f"timing lines parsed: {base.line_count}")
    print(f"mean step time [s]:   {fmt(base_mean_step)}")
    print(f"median step time [s]: {fmt(median(base_step_vals))}")
    print(f"p95 step time [s]:    {fmt(p95(base_step_vals))}")
    print(f"min step time [s]:    {fmt(min(base_step_vals))}")
    print(f"max step time [s]:    {fmt(max(base_step_vals))}")

    # Baseline bottlenecks by average label time
    base_total_label_mean = sum(base.label_means.values())
    top_base_labels = sorted(base.label_means.items(), key=lambda kv: kv[1], reverse=True)[: args.top_labels]

    print_header(f"Baseline Top {args.top_labels} Labels")
    print(f"{'label':24} {'mean[s]':>12} {'share[%]':>10}")
    for lbl, v in top_base_labels:
        share = pct(v, base_total_label_mean)
        print(f"{lbl:24} {v:12.6f} {share:10.2f}")

    rows_for_csv = []

    for case in cases:
        step_vals = list(case.step_totals.values())
        case_mean_step = mean(step_vals)
        speedup = base_mean_step / case_mean_step if case_mean_step > 0 else math.nan
        reduction = (1.0 - case_mean_step / base_mean_step) * 100.0 if base_mean_step > 0 else math.nan

        print_header(f"Case: {case.name}")
        print(f"file: {case.path}")
        print(f"steps analyzed: {case.step_count}")
        print(f"timing lines parsed: {case.line_count}")
        print(f"mean step time [s]:   {fmt(case_mean_step)}")
        print(f"median step time [s]: {fmt(median(step_vals))}")
        print(f"p95 step time [s]:    {fmt(p95(step_vals))}")
        print(f"speedup vs baseline:  {fmt(speedup)}x")
        print(f"time reduction:       {fmt(reduction)}%")

        rows_for_csv.append(
            {
                "case": case.name,
                "file": str(case.path),
                "steps": case.step_count,
                "lines": case.line_count,
                "mean_step_s": case_mean_step,
                "median_step_s": median(step_vals),
                "p95_step_s": p95(step_vals),
                "speedup_vs_baseline": speedup,
                "time_reduction_pct": reduction,
            }
        )

        common_labels = sorted(set(base.label_means).intersection(case.label_means))
        deltas = []
        for lbl in common_labels:
            b = base.label_means[lbl]
            c = case.label_means[lbl]
            s = (b / c) if c > 0 else math.nan
            d = c - b
            deltas.append((lbl, b, c, s, d))

        # Biggest baseline bottlenecks (absolute mean time)
        deltas_by_base = sorted(deltas, key=lambda x: x[1], reverse=True)[: args.top_labels]
        print(f"\nTop {args.top_labels} baseline bottlenecks in this case:")
        print(f"{'label':24} {'base[s]':>10} {'case[s]':>10} {'speedup':>10} {'delta[s]':>10}")
        for lbl, b, c, s, d in deltas_by_base:
            print(f"{lbl:24} {b:10.6f} {c:10.6f} {s:10.3f} {d:10.6f}")

        # Biggest regressions / improvements by delta
        print(f"\nLargest regressions (positive delta):")
        regressions = [x for x in deltas if x[4] > 0]
        regressions.sort(key=lambda x: x[4], reverse=True)
        for lbl, b, c, s, d in regressions[: min(args.top_labels, len(regressions))]:
            print(f"  {lbl:24} +{d:.6f}s  ({s:.3f}x)")

        print(f"Largest improvements (negative delta):")
        improvements = [x for x in deltas if x[4] < 0]
        improvements.sort(key=lambda x: x[4])
        for lbl, b, c, s, d in improvements[: min(args.top_labels, len(improvements))]:
            print(f"  {lbl:24} {d:.6f}s  ({s:.3f}x)")

    if args.csv:
        csv_path = Path(args.csv)
        with csv_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=[
                    "case",
                    "file",
                    "steps",
                    "lines",
                    "mean_step_s",
                    "median_step_s",
                    "p95_step_s",
                    "speedup_vs_baseline",
                    "time_reduction_pct",
                ],
            )
            writer.writeheader()
            writer.writerows(rows_for_csv)
        print(f"\nWrote CSV summary: {csv_path}")


if __name__ == "__main__":
    main()
