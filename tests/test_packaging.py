#!/usr/bin/env python3
"""Packaging & preflight tests for Rented Cognition (stdlib unittest only)."""

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestPackaging(unittest.TestCase):
    def test_hedge_runner_verify_only_exits_zero(self):
        proc = subprocess.run(
            [sys.executable, str(ROOT / "run_hedge_battery.py"), "--verify-only"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"run_hedge_battery.py --verify-only failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
        )
        self.assertIn("VERIFY-ONLY passed", proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
