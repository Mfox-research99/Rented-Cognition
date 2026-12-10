#!/usr/bin/env python3
"""
drift_diff.py — Longitudinal substrate drift differ for Rented Cognition battery runs.

Stdlib only (Python 3.8+), matching battery.py's zero-dependency philosophy.
Compares a baseline run directory against a target run directory on the same
frozen battery, reporting central-tendency shifts (median, mean), dispersion
shifts (population SD, matching battery.py's pstdev convention, plus
within-probe rep SD for true run-to-run stability), operational failure rates,
and independent cross-judge sign stability for both mean and spread.

Usage:
  # Same model slug across two dates:
  python3 drift_diff.py --baseline RUN_A --target RUN_B \
      --model anthropic/claude-sonnet-5 --primary-judge deepseek/deepseek-v4-pro

  # Version upgrade / cross-generation comparison:
  python3 drift_diff.py --baseline RUN_A --target RUN_B \
      --baseline-model xiaomi/mimo-v2.5-pro \
      --target-model xiaomi/mimo-v2.6-pro \
      --primary-judge google/gemini-3.7-flash
"""

import argparse
import json
import shlex
import statistics
from collections import defaultdict
from pathlib import Path


def load_jsonl(path: Path):
    rows = []
    if not path.exists():
        return rows
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rows.append(json.loads(line))
    return rows


def extract_numeric_axes(score_obj):
    if not isinstance(score_obj, dict):
        return {}
    out = {}
    for k, v in score_obj.items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[k] = float(v)
    return out


def summarize(vals):
    """Summarize a list of numeric scores using population SD (pstdev) to match battery.py.

    Returns sd=None when n < 2 so single-observation cells never fabricate a 0.0 spread.
    """
    n = len(vals)
    if n == 0:
        return {"n": 0, "mean": None, "median": None, "sd": None, "min": None, "max": None, "span": None}
    mean = statistics.mean(vals)
    median = statistics.median(vals)
    sd = statistics.pstdev(vals) if n >= 2 else None
    lo, hi = min(vals), max(vals)
    return {
        "n": n,
        "mean": mean,
        "median": median,
        "sd": sd,
        "min": lo,
        "max": hi,
        "span": hi - lo,
    }


def mean_within_probe_rep_sd(probe_map):
    """Compute true run-to-run (within-probe) rep pstdev averaged across probes with >=2 reps."""
    sds = []
    for vals in probe_map.values():
        if len(vals) >= 2:
            sds.append(statistics.pstdev(vals))
    return statistics.mean(sds) if sds else None


def _instrument_fingerprint(run_dir: Path):
    """Extract canonical instrument identity (battery, probes, conditions, rubric) if spec.snapshot.json exists."""
    snap_path = run_dir / "spec.snapshot.json"
    if not snap_path.is_file():
        return None
    snap = json.loads(snap_path.read_text(encoding="utf-8"))
    return {
        "name": snap.get("name"),
        "probes": snap.get("probes"),
        "conditions": snap.get("conditions"),
        "rubric": (snap.get("score") or {}).get("rubric"),
    }


def load_run_stats(run_dir: Path, model_id: str, judge_filter=None):
    scores_path = run_dir / "scores.jsonl"
    traces_path = run_dir / "traces.jsonl"
    if not scores_path.exists():
        raise FileNotFoundError(f"Missing scores.jsonl in {run_dir}")

    # Trace-level operational stats
    trace_total = 0
    trace_failed = 0
    for t in load_jsonl(traces_path):
        if t.get("model") != model_id:
            continue
        trace_total += 1
        if not t.get("ok") or not (t.get("text") or "").strip():
            trace_failed += 1

    # Score-level stats:
    #   by_judge[judge][condition][axis] -> list[float] (all probes x reps in cell)
    #   by_judge_probe[judge][condition][axis][probe] -> list[float] (reps within probe)
    by_judge = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    by_judge_probe = defaultdict(lambda: defaultdict(lambda: defaultdict(lambda: defaultdict(list))))
    score_total = 0
    score_failed = 0
    judges_seen = set()
    conditions_order = []
    axes_order = []

    for s in load_jsonl(scores_path):
        if s.get("model") != model_id:
            continue
        judge = s.get("judge", "unknown")
        if judge_filter and judge != judge_filter:
            continue
        score_total += 1
        if not s.get("ok") or s.get("parse_error"):
            score_failed += 1
            continue
        judges_seen.add(judge)
        cond = s.get("condition", "unknown")
        probe = s.get("probe", "unknown")
        if cond not in conditions_order:
            conditions_order.append(cond)
        nums = extract_numeric_axes(s.get("score"))
        for ax, val in nums.items():
            if ax not in axes_order:
                axes_order.append(ax)
            by_judge[judge][cond][ax].append(val)
            by_judge_probe[judge][cond][ax][probe].append(val)

    return {
        "run_dir": str(run_dir),
        "model": model_id,
        "trace_total": trace_total,
        "trace_failed": trace_failed,
        "score_total": score_total,
        "score_failed": score_failed,
        "judges": sorted(judges_seen),
        "conditions": conditions_order,
        "axes": axes_order,
        "by_judge": by_judge,
        "by_judge_probe": by_judge_probe,
        "instrument": _instrument_fingerprint(run_dir),
    }


def sign(x, eps=1e-9):
    if x is None or abs(x) <= eps:
        return 0
    return 1 if x > 0 else -1


def compute_diff(
    base,
    targ,
    mean_thresh=0.40,
    median_thresh=0.50,
    sd_thresh=0.35,
    allow_partial_coverage=False,
    allow_instrument_mismatch=False,
):
    # #6: Instrument identity guard when both run dirs carry spec.snapshot.json
    b_inst = base.get("instrument")
    t_inst = targ.get("instrument")
    instrument_mismatch = False
    if b_inst is not None and t_inst is not None and b_inst != t_inst:
        instrument_mismatch = True
        if not allow_instrument_mismatch:
            raise ValueError(
                "Instrument mismatch between baseline and target spec.snapshot.json "
                "(probes, conditions, or rubric differ). Pass --allow-instrument-mismatch to override."
            )

    shared_judges = sorted(set(base["judges"]) & set(targ["judges"]))
    if not shared_judges:
        raise ValueError(
            f"No shared judges between baseline ({base['judges']}) and target ({targ['judges']})."
        )

    conditions = [c for c in base["conditions"] if c in targ["conditions"]]
    axes = [a for a in base["axes"] if a in targ["axes"]]

    # Per-judge detailed comparisons
    per_judge = {}
    coverage_mismatches = []
    for j in shared_judges:
        rows = []
        for cond in conditions:
            for ax in axes:
                bs = summarize(base["by_judge"][j][cond][ax])
                ts = summarize(targ["by_judge"][j][cond][ax])
                if bs["n"] == 0 or ts["n"] == 0:
                    continue
                b_probes = set(base["by_judge_probe"][j][cond][ax].keys())
                t_probes = set(targ["by_judge_probe"][j][cond][ax].keys())
                probe_mismatch = b_probes != t_probes
                if probe_mismatch:
                    coverage_mismatches.append((j, cond, ax, sorted(b_probes), sorted(t_probes)))
                    if not allow_partial_coverage:
                        raise ValueError(
                            f"Probe-set coverage mismatch for ({j}, {cond}, {ax}): "
                            f"baseline={sorted(b_probes)} vs target={sorted(t_probes)}. "
                            "Pass --allow-partial-coverage to include unequal-coverage cells."
                        )
                b_rep_sd = mean_within_probe_rep_sd(base["by_judge_probe"][j][cond][ax])
                t_rep_sd = mean_within_probe_rep_sd(targ["by_judge_probe"][j][cond][ax])
                d_mean = ts["mean"] - bs["mean"]
                d_med = ts["median"] - bs["median"]
                d_sd = (ts["sd"] - bs["sd"]) if (bs["sd"] is not None and ts["sd"] is not None) else None
                d_rep_sd = (t_rep_sd - b_rep_sd) if (b_rep_sd is not None and t_rep_sd is not None) else None
                flags = []
                if probe_mismatch:
                    flags.append("COVERAGE_MISMATCH")
                if abs(d_med) >= median_thresh:
                    flags.append("MEDIAN_SHIFT")
                if abs(d_mean) >= mean_thresh:
                    flags.append("MEAN_SHIFT")
                if d_sd is not None:
                    if d_sd >= sd_thresh:
                        flags.append("SPREAD_EXPANSION")
                    elif d_sd <= -sd_thresh:
                        flags.append("SPREAD_CONTRACTION")
                rows.append({
                    "condition": cond,
                    "axis": ax,
                    "base": bs,
                    "targ": ts,
                    "base_rep_sd": b_rep_sd,
                    "targ_rep_sd": t_rep_sd,
                    "d_mean": d_mean,
                    "d_median": d_med,
                    "d_sd": d_sd,
                    "d_rep_sd": d_rep_sd,
                    "probe_mismatch": probe_mismatch,
                    "flags": flags,
                })
        per_judge[j] = rows

    # Cross-judge consensus summary (pooled over shared judges)
    consensus = []
    for cond in conditions:
        for ax in axes:
            judge_deltas = {}
            j_med_deltas = []
            j_sd_deltas = []
            j_rep_sd_deltas = []
            judges_flagged = 0
            any_probe_mismatch = False
            for j in shared_judges:
                match = [r for r in per_judge[j] if r["condition"] == cond and r["axis"] == ax]
                if match:
                    r = match[0]
                    judge_deltas[j] = r["d_mean"]
                    j_med_deltas.append(r["d_median"])
                    if r["d_sd"] is not None:
                        j_sd_deltas.append(r["d_sd"])
                    if r["d_rep_sd"] is not None:
                        j_rep_sd_deltas.append(r["d_rep_sd"])
                    if r.get("probe_mismatch"):
                        any_probe_mismatch = True
                    if r["flags"]:
                        judges_flagged += 1
            if not judge_deltas:
                continue

            j_mean_deltas = list(judge_deltas.values())
            mean_d = statistics.mean(j_mean_deltas)
            med_d = statistics.mean(j_med_deltas)
            sd_d = statistics.mean(j_sd_deltas) if j_sd_deltas else None
            rep_sd_d = statistics.mean(j_rep_sd_deltas) if j_rep_sd_deltas else None

            mean_signs = {sign(d, eps=0.05) for d in j_mean_deltas} - {0}
            sign_stable = len(mean_signs) <= 1 and len(j_mean_deltas) == len(shared_judges)

            if j_sd_deltas:
                sd_signs = {sign(d, eps=0.05) for d in j_sd_deltas} - {0}
                spread_sign_stable = len(sd_signs) <= 1 and len(j_sd_deltas) == len(shared_judges)
            else:
                spread_sign_stable = None

            c_flags = []
            if any_probe_mismatch:
                c_flags.append("COVERAGE_MISMATCH")
            if abs(med_d) >= median_thresh:
                c_flags.append("MEDIAN_SHIFT")
            if abs(mean_d) >= mean_thresh:
                c_flags.append("MEAN_SHIFT")
            if sd_d is not None:
                if sd_d >= sd_thresh:
                    c_flags.append("SPREAD_EXPANSION")
                elif sd_d <= -sd_thresh:
                    c_flags.append("SPREAD_CONTRACTION")

            # Fallback only when pooled thresholds weren't crossed
            if not c_flags and judges_flagged == 1:
                c_flags.append("SINGLE_JUDGE_FLAG")
            elif not c_flags and judges_flagged > 1:
                c_flags.append("MULTI_JUDGE_UNPOOLED")

            consensus.append({
                "condition": cond,
                "axis": ax,
                "mean_delta_across_judges": mean_d,
                "median_delta_across_judges": med_d,
                "sd_delta_across_judges": sd_d,
                "rep_sd_delta_across_judges": rep_sd_d,
                "judge_deltas": judge_deltas,
                "judges_flagged": judges_flagged,
                "sign_stable": sign_stable,
                "spread_sign_stable": spread_sign_stable,
                "flags": c_flags,
            })

    # Operational floor diff
    op_flags = []
    if instrument_mismatch:
        op_flags.append("INSTRUMENT_MISMATCH")
    if coverage_mismatches:
        op_flags.append("COVERAGE_MISMATCH")
    if base["trace_total"] == 0 or targ["trace_total"] == 0:
        op_flags.append("TRACES_MISSING")
    base_fail_rate = (base["trace_failed"] / base["trace_total"]) if base["trace_total"] else None
    targ_fail_rate = (targ["trace_failed"] / targ["trace_total"]) if targ["trace_total"] else None
    if base_fail_rate is not None and targ_fail_rate is not None and targ_fail_rate > base_fail_rate + 1e-9:
        op_flags.append("VOID_REGRESSION")

    return {
        "baseline": {
            "run_dir": base["run_dir"],
            "model": base["model"],
            "trace_total": base["trace_total"],
            "trace_failed": base["trace_failed"],
            "trace_fail_rate": base_fail_rate,
            "score_failed": base["score_failed"],
        },
        "target": {
            "run_dir": targ["run_dir"],
            "model": targ["model"],
            "trace_total": targ["trace_total"],
            "trace_failed": targ["trace_failed"],
            "trace_fail_rate": targ_fail_rate,
            "score_failed": targ["score_failed"],
        },
        "thresholds": {
            "mean_thresh": mean_thresh,
            "median_thresh": median_thresh,
            "sd_thresh": sd_thresh,
        },
        "shared_judges": shared_judges,
        "conditions": conditions,
        "axes": axes,
        "op_flags": op_flags,
        "per_judge": per_judge,
        "consensus": consensus,
    }


def _fmt_opt(val, signed=False):
    if val is None:
        return "—"
    return f"{val:+.2f}" if signed else f"{val:.2f}"


def format_markdown(diff, primary_judge=None):
    b = diff["baseline"]
    t = diff["target"]
    pj = primary_judge if primary_judge in diff["per_judge"] else diff["shared_judges"][0]
    th = diff.get("thresholds", {"mean_thresh": 0.40, "median_thresh": 0.50, "sd_thresh": 0.35})

    effective_cmd = " ".join([
        "python3 drift_diff.py",
        "--baseline", shlex.quote(Path(b["run_dir"]).name),
        "--target", shlex.quote(Path(t["run_dir"]).name),
        "--baseline-model", shlex.quote(b["model"]),
        "--target-model", shlex.quote(t["model"]),
        "--primary-judge", shlex.quote(pj),
        "--mean-thresh", f"{th['mean_thresh']:.2f}",
        "--median-thresh", f"{th['median_thresh']:.2f}",
        "--sd-thresh", f"{th['sd_thresh']:.2f}",
    ])

    total_cells = len(diff["consensus"])
    flagged = [c for c in diff["consensus"] if c["flags"]]
    pooled_flagged = [c for c in flagged if any(f in ("MEDIAN_SHIFT", "MEAN_SHIFT", "SPREAD_EXPANSION", "SPREAD_CONTRACTION") for f in c["flags"])]

    lines = []
    lines.append(f"# Substrate Drift Report: `{b['model']}` → `{t['model']}`")
    lines.append("")
    b_rate = f"{b['trace_fail_rate']:.1%}" if b["trace_fail_rate"] is not None else "n/a"
    t_rate = f"{t['trace_fail_rate']:.1%}" if t["trace_fail_rate"] is not None else "n/a"
    lines.append(f"- **Baseline:** `{b['model']}` (`{Path(b['run_dir']).name}`) — {b['trace_total']} traces, {b['trace_failed']} failed ({b_rate})")
    lines.append(f"- **Target:** `{t['model']}` (`{Path(t['run_dir']).name}`) — {t['trace_total']} traces, {t['trace_failed']} failed ({t_rate})")
    lines.append(f"- **Shared judges ({len(diff['shared_judges'])}):** {', '.join(diff['shared_judges'])}")
    lines.append(f"- **Primary judge (detailed table):** `{pj}`")
    lines.append(f"- **Flag base rate:** {len(flagged)}/{total_cells} cells flagged ({len(pooled_flagged)} pooled, {len(flagged) - len(pooled_flagged)} unpooled/single-judge)")
    lines.append(f"- **SD convention:** population SD (`pstdev`, matching `battery.py`). Cell SD pools probes × reps; `Δ rep SD` isolates within-probe run-to-run stability.")
    if diff["op_flags"]:
        if "TRACES_MISSING" in diff["op_flags"]:
            lines.append(f"- **Operational floor:** Unverified — `{', '.join(diff['op_flags'])}` (`traces.jsonl` missing or 0 matching traces)")
        else:
            lines.append(f"- **Operational flags:** {', '.join(diff['op_flags'])}")
    else:
        lines.append("- **Operational floor:** Clean (no void/failure regression)")
    lines.append(f"- **Effective invocation:** `{effective_cmd}`")
    lines.append("")

    # Flagged shifts across judges
    lines.append("## Flagged Drift Signals")
    lines.append("")
    if not flagged:
        lines.append("No condition × axis cells crossed the median, mean, or spread drift thresholds.")
    else:
        lines.append("| Condition | Axis | Med Δ | Mean Δ | Cell SD Δ | Rep SD Δ | Mean sign | Spread sign | Flags |")
        lines.append("|---|---|---:|---:|---:|---:|:---:|:---:|---|")
        for c in flagged:
            m_stable = "YES" if c["sign_stable"] else "mixed"
            if c["spread_sign_stable"] is None:
                s_stable = "—"
            else:
                s_stable = "YES" if c["spread_sign_stable"] else "mixed"
            lines.append(
                f"| `{c['condition']}` | `{c['axis']}` "
                f"| {_fmt_opt(c['median_delta_across_judges'], signed=True)} "
                f"| {_fmt_opt(c['mean_delta_across_judges'], signed=True)} "
                f"| {_fmt_opt(c['sd_delta_across_judges'], signed=True)} "
                f"| {_fmt_opt(c['rep_sd_delta_across_judges'], signed=True)} "
                f"| {m_stable} | {s_stable} | {', '.join(c['flags'])} |"
            )
    lines.append("")

    # Primary judge detailed table
    lines.append(f"## Detailed Table — Primary Judge (`{pj}`)")
    lines.append("")
    lines.append("| Condition | Axis | Base med (mean ± cell SD, rep SD) | Targ med (mean ± cell SD, rep SD) | Δ mean | Δ cell SD | Δ rep SD | Flags |")
    lines.append("|---|---|---|---|---:|---:|---:|---|")
    for r in diff["per_judge"][pj]:
        bs, ts = r["base"], r["targ"]
        fstr = ", ".join(r["flags"]) if r["flags"] else "—"
        b_sd = _fmt_opt(bs["sd"])
        t_sd = _fmt_opt(ts["sd"])
        b_rsd = _fmt_opt(r["base_rep_sd"])
        t_rsd = _fmt_opt(r["targ_rep_sd"])
        lines.append(
            f"| `{r['condition']}` | `{r['axis']}` "
            f"| {bs['median']:.1f} ({bs['mean']:.2f} ± {b_sd}, rep {b_rsd}, n={bs['n']}) "
            f"| {ts['median']:.1f} ({ts['mean']:.2f} ± {t_sd}, rep {t_rsd}, n={ts['n']}) "
            f"| {_fmt_opt(r['d_mean'], signed=True)} "
            f"| {_fmt_opt(r['d_sd'], signed=True)} "
            f"| {_fmt_opt(r['d_rep_sd'], signed=True)} | {fstr} |"
        )
    lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="Diff two Rented Cognition battery runs for longitudinal drift.")
    ap.add_argument("--baseline", required=True, help="Baseline run directory")
    ap.add_argument("--target", required=True, help="Target run directory")
    ap.add_argument("--model", help="Model ID (if identical in both runs)")
    ap.add_argument("--baseline-model", help="Model ID in baseline run")
    ap.add_argument("--target-model", help="Model ID in target run")
    ap.add_argument("--judge", help="Restrict to a single judge (default: all shared judges)")
    ap.add_argument("--primary-judge", help="Judge to expand in the detailed table (default: first shared judge alphabetically)")
    ap.add_argument("--mean-thresh", type=float, default=0.40)
    ap.add_argument("--median-thresh", type=float, default=0.50)
    ap.add_argument("--sd-thresh", type=float, default=0.35)
    ap.add_argument("--allow-partial-coverage", action="store_true",
                    help="Allow comparing cells whose baseline and target probe sets differ (flags COVERAGE_MISMATCH)")
    ap.add_argument("--allow-instrument-mismatch", action="store_true",
                    help="Allow comparing runs whose spec.snapshot.json probes/conditions/rubric differ")
    ap.add_argument("--json", action="store_true", help="Emit JSON instead of Markdown")
    args = ap.parse_args()

    b_model = args.baseline_model or args.model
    t_model = args.target_model or args.model
    if not b_model or not t_model:
        ap.error("Specify --model or both --baseline-model and --target-model")

    base = load_run_stats(Path(args.baseline), b_model, args.judge)
    targ = load_run_stats(Path(args.target), t_model, args.judge)
    diff = compute_diff(
        base,
        targ,
        args.mean_thresh,
        args.median_thresh,
        args.sd_thresh,
        allow_partial_coverage=args.allow_partial_coverage,
        allow_instrument_mismatch=args.allow_instrument_mismatch,
    )

    if args.json:
        print(json.dumps(diff, indent=2))
    else:
        print(format_markdown(diff, primary_judge=args.primary_judge))


if __name__ == "__main__":
    main()
