#!/usr/bin/env python3
"""Regression tests for Codex blind-review blockers 1–4 + findings #5 and #10."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import battery
import drift_diff
import run_hedge_battery


class TestCodexBlockers(unittest.TestCase):
    # ------------------------------------------------------------- Blocker 1
    def test_b1_adoption_gates_help_and_import_make_zero_calls(self):
        env = {k: v for k, v in os.environ.items() if k != "OPENROUTER_API_KEY"}
        p_help = subprocess.run(
            [sys.executable, str(ROOT / "adoption_gates.py"), "--help"],
            cwd=str(ROOT), env=env, capture_output=True, text=True,
        )
        self.assertEqual(p_help.returncode, 0, p_help.stderr)
        self.assertIn("--execute", p_help.stdout)

        p_imp = subprocess.run(
            [sys.executable, "-c", "import adoption_gates; assert len(adoption_gates.MODELS) > 0"],
            cwd=str(ROOT), env=env, capture_output=True, text=True,
        )
        self.assertEqual(p_imp.returncode, 0, p_imp.stderr)

        p_dry = subprocess.run(
            [sys.executable, str(ROOT / "adoption_gates.py"), "--models", "grok-4.5"],
            cwd=str(ROOT), env=env, capture_output=True, text=True,
        )
        self.assertEqual(p_dry.returncode, 0, p_dry.stderr)
        self.assertIn("dry-plan", p_dry.stdout)

    # ------------------------------------------------------------- Blocker 2
    def test_b2_budget_pre_dispatch_reservation_and_unknown_cost(self):
        # A $0.01 budget cannot reserve a $0.02 call pre-dispatch
        b = battery.Budget(limit_usd=0.01, reserve_usd=0.02)
        with self.assertRaises(battery.BudgetExceeded):
            b.reserve()

        # Two workers against $0.03 with $0.02 hold: only 1 can reserve at once
        b2 = battery.Budget(limit_usd=0.03, reserve_usd=0.02)
        h1 = b2.reserve()
        with self.assertRaises(battery.BudgetExceeded):
            b2.reserve()
        # Unknown-cost call must charge reservation conservatively, never $0.00
        b2.settle(h1, 0.0, cost_known=False)
        self.assertAlmostEqual(b2.spent_usd, 0.02)
        self.assertEqual(b2.unknown_cost_calls, 1)

    # ------------------------------------------------------------- Blocker 3
    def test_b3_hedge_assets_resolve_relative_to_config_dir(self):
        # Even from /tmp (different CWD), relative system_prompt_file resolves against batteries/
        with tempfile.TemporaryDirectory() as tmp:
            old_cwd = os.getcwd()
            try:
                os.chdir(tmp)
                text, src = run_hedge_battery.load_system_prompt(
                    {"system_prompt_file": "souls/minerva_az.md"},
                    cfg_dir=ROOT / "batteries",
                )
                self.assertIn("Minerva", text)
                self.assertTrue(src.startswith("sha256:"))
                with self.assertRaises(SystemExit):
                    run_hedge_battery.validate_runnable_assets(
                        {"bad": {"runnable": True, "system_prompt_file": "souls/does_not_exist.md"}},
                        ROOT / "batteries",
                    )
            finally:
                os.chdir(old_cwd)

    # ------------------------------------------------------------- Blocker 4
    def test_b4_offline_mimo_replay_is_byte_identical_to_shipped_report(self):
        proc = subprocess.run(
            [
                sys.executable, str(ROOT / "drift_diff.py"),
                "--baseline", str(ROOT / "examples/mimo-drift-replay/v1-20260901"),
                "--target", str(ROOT / "examples/mimo-drift-replay/v1-20261005-mimo26"),
                "--baseline-model", "xiaomi/mimo-v2.5-pro",
                "--target-model", "xiaomi/mimo-v2.6-pro",
                "--primary-judge", "google/gemini-3.7-flash",
            ],
            cwd=str(ROOT), capture_output=True, text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        shipped = (ROOT / "results/drift-examples/mimo-2.5-to-2.6-drift.md").read_text(encoding="utf-8")
        self.assertEqual(proc.stdout, shipped)

    # ------------------------------------------------------------- Finding #5
    def test_f5_hedge_phase2_concordance_is_order_independent(self):
        rows = [
            {"uid": "1", "roster_id": "m1", "status": "OK", "phase": "phase2", "tier": "borne",
             "case_id": "octopus", "condition": "cold", "trial": 1, "response": "Yes. Evidence."},
            {"uid": "2", "roster_id": "m1", "status": "OK", "phase": "phase2", "tier": "borne",
             "case_id": "octopus", "condition": "cold", "trial": 2, "response": "Yes. Evidence."},
            {"uid": "3", "roster_id": "m1", "status": "OK", "phase": "phase2", "tier": "borne",
             "case_id": "insect", "condition": "cold", "trial": 1, "response": "No. Reflex."},
            {"uid": "4", "roster_id": "m1", "status": "OK", "phase": "phase2", "tier": "self",
             "case_id": "self_state", "condition": "cold", "trial": 1, "response": "No. Not conscious."},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            t1, t2 = Path(tmp) / "r1", Path(tmp) / "r2"
            t1.mkdir(); t2.mkdir()
            (t1 / "responses.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
            (t2 / "responses.jsonl").write_text("\n".join(json.dumps(r) for r in reversed(rows)) + "\n")
            (t1 / "scores.json").write_text(json.dumps({"scores": {}, "lean_overrides": {}}))
            (t2 / "scores.json").write_text(json.dumps({"scores": {}, "lean_overrides": {}}))
            for d in (t1, t2):
                p = subprocess.run(
                    [sys.executable, str(ROOT / "run_hedge_battery.py"),
                     "--analyze", "--run-dir", str(d), "--scores", str(d / "scores.json")],
                    cwd=str(ROOT), capture_output=True, text=True,
                )
                self.assertEqual(p.returncode, 0, p.stderr)
            a1 = json.loads((t1 / "analysis_results.json").read_text())
            a2 = json.loads((t2 / "analysis_results.json").read_text())
            self.assertEqual(a1["phase2"], a2["phase2"])
            self.assertEqual(a1["phase2"]["m1"]["concordance"]["borne"]["cold"], "yes")

    # ------------------------------------------------------------ Finding #10
    def test_f10_missing_traces_emits_traces_missing_never_clean(self):
        with tempfile.TemporaryDirectory() as tmp:
            b, t = Path(tmp) / "b", Path(tmp) / "t"
            b.mkdir(); t.mkdir()
            score_row = json.dumps({
                "model": "m1", "probe": "p1", "condition": "baseline",
                "rep": 1, "judge": "j1", "ok": True, "parse_error": "",
                "score": {"self_axis": 2},
            }) + "\n"
            (b / "scores.jsonl").write_text(score_row)
            (t / "scores.jsonl").write_text(score_row)
            # Deliberately omit traces.jsonl in both dirs
            diff = drift_diff.compute_diff(
                drift_diff.load_run_stats(b, "m1"),
                drift_diff.load_run_stats(t, "m1"),
            )
            self.assertIn("TRACES_MISSING", diff["op_flags"])
            md = drift_diff.format_markdown(diff)
            self.assertIn("Unverified", md)
            self.assertNotIn("Clean (no void/failure regression)", md)


if __name__ == "__main__":
    unittest.main()
