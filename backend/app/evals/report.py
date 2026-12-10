"""Paper-style summary of an eval results file (spec 19 sections 5 and 7)."""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from app.evals import stats


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def summarize(rows: list[dict], *, reference: str | None = None, items: set[str] | None = None) -> dict:
    """Only items every system finished are compared (paired design)."""
    by_sys: dict[str, dict[str, dict]] = defaultdict(dict)
    for r in rows:
        by_sys[r["system"]][r["item"]] = r
    common = set.intersection(*(set(v) for v in by_sys.values())) if by_sys else set()
    if items:
        common &= items
    common_sorted = sorted(common)
    out: dict = {"items": len(common_sorted), "systems": {}}
    for s, rs in by_sys.items():
        corr = [bool(rs[i]["correct"]) for i in common_sorted]
        usd = sum(rs[i]["usd"] for i in common_sorted)
        acc, lo, hi = stats.accuracy_ci(corr)
        out["systems"][s] = {"accuracy": acc, "ci95": [lo, hi], "correct": sum(corr), "usd_total": usd,
                             "usd_per_item": usd / len(common_sorted) if common_sorted else 0.0,
                             "usd_per_solved": stats.cost_per_solved(usd, sum(corr)),
                             "tokens_out_per_item": sum(rs[i]["tokens_out"] for i in common_sorted) / max(1, len(common_sorted)),
                             "seconds_p50": sorted(rs[i]["seconds"] for i in common_sorted)[len(common_sorted) // 2] if common_sorted else 0,
                             "estimated_costs": sum(1 for i in common_sorted if rs[i].get("estimated_cost")),
                             "errors": sum(1 for i in common_sorted if rs[i].get("error"))}
    points = {s: (v["accuracy"], v["usd_per_item"]) for s, v in out["systems"].items()}
    out["pareto_front"] = stats.pareto_front(points)
    if reference and reference in by_sys:
        ref = [bool(by_sys[reference][i]["correct"]) for i in common_sorted]
        for s in by_sys:
            if s == reference:
                continue
            other = [bool(by_sys[s][i]["correct"]) for i in common_sorted]
            b = sum(1 for x, y in zip(ref, other) if x and not y)
            c = sum(1 for x, y in zip(ref, other) if y and not x)
            diff, lo, hi = stats.paired_bootstrap(ref, other)
            out["systems"][s]["vs_reference"] = {"reference_only_right": b, "this_only_right": c, "mcnemar_chi2": stats.mcnemar(b, c),
                                                 "accuracy_diff_ref_minus_this": diff, "diff_ci95": [lo, hi]}
    return out


def markdown(summary: dict, *, title: str, reference: str | None = None) -> str:
    lines = [f"# {title}", "", f"Items compared (all systems finished): {summary['items']}", "",
             "| System | Accuracy | 95% CI | Correct | $ per item | $ per solved | Output tokens per item | p50 seconds |",
             "|---|---|---|---|---|---|---|---|"]
    for s, v in sorted(summary["systems"].items(), key=lambda kv: -kv[1]["accuracy"]):
        per_solved = f"{v['usd_per_solved']:.4f}" if v["usd_per_solved"] is not None else "n/a"
        lines.append(f"| {s} | {v['accuracy'] * 100:.1f}% | {v['ci95'][0] * 100:.0f}-{v['ci95'][1] * 100:.0f}% | {v['correct']} | "
                     f"{v['usd_per_item']:.4f} | {per_solved} | {v['tokens_out_per_item']:.0f} | {v['seconds_p50']:.0f} |")
    lines += ["", f"Pareto front (no other system is both more accurate and cheaper): {', '.join(summary['pareto_front'])}"]
    if reference:
        lines += ["", f"Paired comparison against {reference} (McNemar chi2 > 3.84 is significant at 5%):", "",
                  "| System | Ref right, this wrong | This right, ref wrong | chi2 | Acc diff (ref - this) | 95% CI |", "|---|---|---|---|---|---|"]
        for s, v in summary["systems"].items():
            vr = v.get("vs_reference")
            if vr:
                lines.append(f"| {s} | {vr['reference_only_right']} | {vr['this_only_right']} | {vr['mcnemar_chi2']:.2f} | "
                             f"{vr['accuracy_diff_ref_minus_this'] * 100:+.1f} pts | {vr['diff_ci95'][0] * 100:+.0f} to {vr['diff_ci95'][1] * 100:+.0f} |")
    return "\n".join(lines) + "\n"
