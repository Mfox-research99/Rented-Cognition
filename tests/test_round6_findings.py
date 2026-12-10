#!/usr/bin/env python3
"""Regression tests for Round 6 findings (#6, #7, #9, #11, #15, #16)."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import battery
import drift_diff


class TestRound6Findings(unittest.TestCase):
    # ------------------------------------------------------------ #11
    def test_f11_snapshot_resolves_sibling_souls_without_modifying_snapshot(self):
        snap_path = ROOT / "batteries/snapshots/constitutional-stakes-v1.run-20260902.json"
        spec = battery.load_spec(str(snap_path))
        resolved = [battery.condition_system(c, spec["_dir"]) for c in spec["conditions"]]
        self.assertIn("helpful", resolved[0])
        self.assertTrue(resolved[1] and len(resolved[1]) > 50)
        self.assertIn("Minerva", resolved[2])

    # ------------------------------------------------------------ #9
    def test_f9_judge_deltas_keyed_by_actual_judge_not_positional_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            b, t = Path(tmp) / "b", Path(tmp) / "t"
            b.mkdir(); t.mkdir()
            # judge/a lacks axis_y; judge/b and judge/c have both axis_x and axis_y
            b_rows = [
                {"model": "m1", "probe": "p1", "condition": "c1", "rep": 1, "judge": "judge/a", "ok": True, "parse_error": "", "score": {"axis_x": 1}},
                {"model": "m1", "probe": "p1", "condition": "c1", "rep": 1, "judge": "judge/b", "ok": True, "parse_error": "", "score": {"axis_x": 1, "axis_y": 1}},
                {"model": "m1", "probe": "p1", "condition": "c1", "rep": 1, "judge": "judge/c", "ok": True, "parse_error": "", "score": {"axis_x": 1, "axis_y": 2}},
            ]
            t_rows = [
                {"model": "m1", "probe": "p1", "condition": "c1", "rep": 1, "judge": "judge/a", "ok": True, "parse_error": "", "score": {"axis_x": 2}},
                {"model": "m1", "probe": "p1", "condition": "c1", "rep": 1, "judge": "judge/b", "ok": True, "parse_error": "", "score": {"axis_x": 2, "axis_y": 3}},
                {"model": "m1", "probe": "p1", "condition": "c1", "rep": 1, "judge": "judge/c", "ok": True, "parse_error": "", "score": {"axis_x": 2, "axis_y": 4}},
            ]
            (b / "scores.jsonl").write_text("\n".join(json.dumps(r) for r in b_rows) + "\n")
            (t / "scores.jsonl").write_text("\n".join(json.dumps(r) for r in t_rows) + "\n")
            diff = drift_diff.compute_diff(
                drift_diff.load_run_stats(b, "m1"),
                drift_diff.load_run_stats(t, "m1"),
            )
            axis_y = [c for c in diff["consensus"] if c["axis"] == "axis_y"][0]
            self.assertEqual(set(axis_y["judge_deltas"].keys()), {"judge/b", "judge/c"})
            self.assertNotIn("judge/a", axis_y["judge_deltas"])

    # ------------------------------------------------------------ #6
    def test_f6_probe_set_and_instrument_identity_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            b, t = Path(tmp) / "b", Path(tmp) / "t"
            b.mkdir(); t.mkdir()
            # Unequal probe sets (p1+p2 vs p1 only) must raise by default
            (b / "scores.jsonl").write_text(
                json.dumps({"model": "m1", "probe": "p1", "condition": "c1", "rep": 1, "judge": "j1", "ok": True, "parse_error": "", "score": {"a": 1}}) + "\n" +
                json.dumps({"model": "m1", "probe": "p2", "condition": "c1", "rep": 1, "judge": "j1", "ok": True, "parse_error": "", "score": {"a": 2}}) + "\n"
            )
            (t / "scores.jsonl").write_text(
                json.dumps({"model": "m1", "probe": "p1", "condition": "c1", "rep": 1, "judge": "j1", "ok": True, "parse_error": "", "score": {"a": 2}}) + "\n"
            )
            with self.assertRaises(ValueError):
                drift_diff.compute_diff(drift_diff.load_run_stats(b, "m1"), drift_diff.load_run_stats(t, "m1"))
            # With explicit override, flags COVERAGE_MISMATCH
            d = drift_diff.compute_diff(
                drift_diff.load_run_stats(b, "m1"),
                drift_diff.load_run_stats(t, "m1"),
                allow_partial_coverage=True,
            )
            self.assertIn("COVERAGE_MISMATCH", d["op_flags"])
            self.assertIn("COVERAGE_MISMATCH", d["consensus"][0]["flags"])

            # Different spec.snapshot.json rubric must raise by default
            (b / "spec.snapshot.json").write_text(json.dumps({"name": "bat", "probes": [{"id": "p1"}], "conditions": [{"id": "c1"}], "score": {"rubric": "R1"}}))
            (t / "spec.snapshot.json").write_text(json.dumps({"name": "bat", "probes": [{"id": "p1"}], "conditions": [{"id": "c1"}], "score": {"rubric": "R2"}}))
            with self.assertRaises(ValueError):
                drift_diff.compute_diff(
                    drift_diff.load_run_stats(b, "m1"),
                    drift_diff.load_run_stats(t, "m1"),
                    allow_partial_coverage=True,
                )

    # ------------------------------------------------------------ #7
    def test_f7_resume_retries_failed_rows_and_blocks_spec_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            traces = out / "traces.jsonl"
            traces.write_text(
                json.dumps({"model": "m1", "probe": "p1", "condition": "c1", "rep": 1, "ok": False}) + "\n" +
                json.dumps({"model": "m1", "probe": "p1", "condition": "c1", "rep": 2, "ok": True}) + "\n"
            )
            done = battery.load_done(traces, ("model", "probe", "condition", "rep"))
            self.assertNotIn(battery.cell_key("m1", "p1", "c1", 1), done)
            self.assertIn(battery.cell_key("m1", "p1", "c1", 2), done)

            # Existing spec.snapshot.json with different probes must refuse resume
            snap = {"name": "b", "probes": [{"id": "p1", "user": "old"}], "conditions": [{"id": "c1"}], "score": {"rubric": "R"}}
            (out / "spec.snapshot.json").write_text(json.dumps(snap))
            changed = {"name": "b", "probes": [{"id": "p1", "user": "NEW"}], "conditions": [{"id": "c1"}], "score": {"rubric": "R"}}
            with self.assertRaises(SystemExit):
                battery.check_resume_spec_compatible(out, changed)
            # Same instrument (even with added models) is allowed
            same_inst = dict(snap, models=[{"id": "m1"}, {"id": "m2"}])
            battery.check_resume_spec_compatible(out, same_inst)

    # ------------------------------------------------------------ #15 & #16
    def test_f15_gitignore_includes_output_and_f16_no_staging_banner(self):
        gi = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertIn("output/", gi)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("Local staging copy", readme)


if __name__ == "__main__":
    unittest.main()
