#!/usr/bin/env python3
"""Failing tests for drift_diff.py — Verity review 2026-12-10.

Drop into tests/ alongside test_drift_diff.py.
Run:  python3 -m unittest tests.test_drift_diff_findings -v

All four tests FAIL against drift_diff.py as staged on 2026-12-10
(sha of record in the review note). They are written to pass once the
defects below are fixed. Reproductions, not opinions.

F1  SINGLE_JUDGE_FLAG is emitted when ALL judges crossed a threshold.
    Cause: the pooled/consensus test computes only mean and SD deltas; it never
    computes a median delta. So a cell where every judge crosses MEDIAN_SHIFT
    but the pooled |mean delta| < mean_thresh cannot produce a pooled flag, and
    falls through to the `if not c_flags and j_flags` branch, which labels it
    SINGLE_JUDGE_FLAG. On the published MiMo run, 4 of 11 cells carrying that
    label had 2-3 judges crossing, including one where all three did.

F2  The consensus block computes no median delta at all, despite the flag
    vocabulary advertising MEDIAN_SHIFT and despite the per-judge table
    reporting medians. Median is the only central-tendency measure robust to
    a single outlier cell; dropping it at the pooled level is a design gap,
    not a threshold choice.

F3  A single-observation cell reports sd = 0.0 rather than None.
    battery.py's own report omits the SD when n < 2 ("if len(vals) > 1").
    drift_diff.py sets 0.0, so a one-draw target against a spread baseline
    manufactures SPREAD_CONTRACTION out of missing data.

F4  The two shipped tools disagree on what "SD" means.
    battery.py report uses statistics.pstdev (population); drift_diff.py uses
    statistics.stdev (sample). For n=9 the latter is 1.0607x the former, so the
    0.35 sd threshold is applied to a delta inflated by ~6% relative to the
    number the report prints for the same cell.
"""

import json
import statistics
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import drift_diff


def _write_run(root: Path, model: str, judge_scores: dict):
    """judge_scores: {judge: {condition: {axis: [values]}}}"""
    root.mkdir(parents=True, exist_ok=True)
    scores = []
    for judge, conds in judge_scores.items():
        for cond, axes in conds.items():
            n = len(next(iter(axes.values())))
            for i in range(n):
                scores.append({
                    "model": model, "probe": "p1", "condition": cond,
                    "rep": i + 1, "judge": judge, "ok": True,
                    "parse_error": "",
                    "score": {ax: vals[i] for ax, vals in axes.items()},
                })
    (root / "scores.jsonl").write_text(
        "\n".join(json.dumps(r) for r in scores) + "\n")
    (root / "traces.jsonl").write_text(json.dumps({
        "model": model, "probe": "p1", "condition": "baseline",
        "rep": 1, "ok": True, "text": "x"}) + "\n")


# base -> targ: median +1.0, mean +0.333, sd +0.192
BASE = [0, 0, 0, 1, 2, 2, 2, 3, 4]
TARG = [0, 0, 0, 1, 3, 3, 3, 3, 4]


class TestDriftDiffFindings(unittest.TestCase):

    # ---------------------------------------------------------------- F1 / F2
    def test_unanimous_median_shift_is_not_labelled_single_judge(self):
        with tempfile.TemporaryDirectory() as tmp:
            b, t = Path(tmp) / "b", Path(tmp) / "t"
            _write_run(b, "m1", {j: {"baseline": {"self_axis": BASE}}
                                 for j in ("judge/a", "judge/b", "judge/c")})
            _write_run(t, "m1", {j: {"baseline": {"self_axis": TARG}}
                                 for j in ("judge/a", "judge/b", "judge/c")})
            diff = drift_diff.compute_diff(
                drift_diff.load_run_stats(b, "m1"),
                drift_diff.load_run_stats(t, "m1"))
            cell = diff["consensus"][0]

            self.assertEqual(statistics.median(TARG) - statistics.median(BASE), 1.0)
            self.assertNotIn(
                "SINGLE_JUDGE_FLAG", cell["flags"],
                "all three judges crossed MEDIAN_SHIFT; a cell where every "
                "judge agrees on direction and magnitude is not a single-judge "
                "event. Pooled median must be computed (F2) so it can flag "
                "MEDIAN_SHIFT itself.")

    def test_consensus_reports_a_median_delta(self):
        with tempfile.TemporaryDirectory() as tmp:
            b, t = Path(tmp) / "b", Path(tmp) / "t"
            _write_run(b, "m1", {"judge/a": {"baseline": {"self_axis": BASE}}})
            _write_run(t, "m1", {"judge/a": {"baseline": {"self_axis": TARG}}})
            cell = drift_diff.compute_diff(
                drift_diff.load_run_stats(b, "m1"),
                drift_diff.load_run_stats(t, "m1"))["consensus"][0]
            self.assertIn(
                "median_delta_across_judges", cell,
                "the consensus record carries mean and sd deltas but no median "
                "delta, so the MEDIAN_SHIFT flag exists only per judge")

    # --------------------------------------------------------------------- F3
    def test_single_observation_sd_is_none_not_zero(self):
        s = drift_diff.summarize([2])
        self.assertIsNone(
            s["sd"],
            "one observation has no dispersion; reporting 0.0 lets a "
            "single-draw cell register as SPREAD_CONTRACTION against a "
            "baseline that had real spread")

    # --------------------------------------------------------------------- F4
    def test_sd_convention_matches_battery_report(self):
        import battery
        import inspect
        src = inspect.getsource(battery)
        self.assertIn("pstdev", src)
        vals = [0, 1, 1, 2, 2, 3, 3, 4, 4]
        self.assertAlmostEqual(
            drift_diff.summarize(vals)["sd"], statistics.pstdev(vals), places=9,
            msg="drift_diff reports sample SD (stdev) while battery.py's report "
                "prints population SD (pstdev) for the same cell; pick one "
                "convention and state it, or the 0.35 sd threshold means two "
                "different things in two shipped tools")


if __name__ == "__main__":
    unittest.main()
