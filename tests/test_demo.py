import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class DemoTests(unittest.TestCase):
    def test_end_to_end_contract_boundary(self):
        proc = subprocess.run(
            [sys.executable, str(ROOT / "run_demo.py")],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("DEMO OK", proc.stdout)

        audit = json.loads((ROOT / "out" / "audit.json").read_text(encoding="utf-8"))
        summary = audit["summary"]
        self.assertTrue(summary["pre_blocked"])
        self.assertEqual(summary["clean_verdict"], "PASS")
        self.assertEqual(summary["tampered_verdict"], "FAIL")
        self.assertIn("value_out_of_range", summary["tampered_codes"])

        clean_event = next(
            event for event in audit["events"] if event["event"] == "validate"
        )
        self.assertNotIn(
            "unit_missing",
            [item["code"] for item in clean_event["fails"]],
        )


if __name__ == "__main__":
    unittest.main()
