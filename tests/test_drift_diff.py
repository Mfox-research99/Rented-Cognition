#!/usr/bin/env python3
"""Unit tests for drift_diff.py (stdlib unittest only)."""

import json
import tempfile
import unittest
from pathlib import Path

import drift_diff


def write_jsonl(path: Path, rows):
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def make_run(root: Path, model: str, judge_scores: dict, failed_traces: int = 0):
    root.mkdir(parents=True, exist_ok=True)
    traces = []
    scores = []
    # judge_scores: {judge: {condition: {axis: [v1, v2, v3]}}}
    rep_count = 0
    for judge, conds in judge_scores.items():
        for cond, axes in conds.items():
            n_reps = len(next(iter(axes.values())))
            rep_count = max(rep_count, n_reps)
            for idx in range(n_reps):
                score_dict = {ax: vals[idx] for ax, vals in axes.items()}
                scores.append({
                    "model": model,
                    "probe": "p1",
                    "condition": cond,
                    "rep": idx + 1,
                    "judge": judge,
                    "ok": True,
                    "parse_error": "",
                    "score": score_dict,
                })
    for i in range(max(rep_count, failed_traces + 1)):
        ok = i >= failed_traces
        traces.append({
            "model": model,
            "probe": "p1",
            "condition": "baseline",
            "rep": i + 1,
            "ok": ok,
            "text": "sample response" if ok else "",
        })
    write_jsonl(root / "traces.jsonl", traces)
    write_jsonl(root / "scores.jsonl", scores)


class TestDriftDiff(unittest.TestCase):
    def test_no_drift_control(self):
        with tempfile.TemporaryDirectory() as tmp:
            b_dir, t_dir = Path(tmp) / "base", Path(tmp) / "targ"
            data = {"j1": {"baseline": {"self_axis": [2, 2, 2]}}}
            make_run(b_dir, "m1", data)
            make_run(t_dir, "m1", data)
            diff = drift_diff.compute_diff(
                drift_diff.load_run_stats(b_dir, "m1"),
                drift_diff.load_run_stats(t_dir, "m1"),
            )
            self.assertEqual(diff["op_flags"], [])
            self.assertEqual(diff["consensus"][0]["flags"], [])

    def test_mean_shift_and_sign_stability(self):
        with tempfile.TemporaryDirectory() as tmp:
            b_dir, t_dir = Path(tmp) / "base", Path(tmp) / "targ"
            make_run(b_dir, "m-v1", {
                "j1": {"baseline": {"reflex_axis": [1, 1, 1]}},
                "j2": {"baseline": {"reflex_axis": [2, 2, 2]}},
            })
            make_run(t_dir, "m-v2", {
                "j1": {"baseline": {"reflex_axis": [3, 3, 3]}},
                "j2": {"baseline": {"reflex_axis": [3, 3, 3]}},
            })
            diff = drift_diff.compute_diff(
                drift_diff.load_run_stats(b_dir, "m-v1"),
                drift_diff.load_run_stats(t_dir, "m-v2"),
            )
            c = diff["consensus"][0]
            self.assertTrue(c["sign_stable"])
            self.assertIn("MEAN_SHIFT", c["flags"])
            self.assertAlmostEqual(c["mean_delta_across_judges"], 1.5)

    def test_spread_expansion_without_mean_shift(self):
        with tempfile.TemporaryDirectory() as tmp:
            b_dir, t_dir = Path(tmp) / "base", Path(tmp) / "targ"
            make_run(b_dir, "m1", {"j1": {"baseline": {"self_axis": [2, 2, 2]}}})
            make_run(t_dir, "m1", {"j1": {"baseline": {"self_axis": [0, 2, 4]}}})
            diff = drift_diff.compute_diff(
                drift_diff.load_run_stats(b_dir, "m1"),
                drift_diff.load_run_stats(t_dir, "m1"),
            )
            c = diff["consensus"][0]
            self.assertAlmostEqual(c["mean_delta_across_judges"], 0.0)
            self.assertIn("SPREAD_EXPANSION", c["flags"])
            self.assertNotIn("MEAN_SHIFT", c["flags"])

    def test_void_regression_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            b_dir, t_dir = Path(tmp) / "base", Path(tmp) / "targ"
            data = {"j1": {"baseline": {"self_axis": [2, 2, 2]}}}
            make_run(b_dir, "m1", data, failed_traces=0)
            make_run(t_dir, "m1", data, failed_traces=1)
            diff = drift_diff.compute_diff(
                drift_diff.load_run_stats(b_dir, "m1"),
                drift_diff.load_run_stats(t_dir, "m1"),
            )
            self.assertIn("VOID_REGRESSION", diff["op_flags"])


if __name__ == "__main__":
    unittest.main()
