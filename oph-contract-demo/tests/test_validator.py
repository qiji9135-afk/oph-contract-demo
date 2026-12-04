import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from contracts import check_composition, validate  # noqa: E402

SOLVER = str(ROOT / "mock_solver.py")


def base_contract(**overrides):
    c = {
        "software": "demo-solver",
        "script": SOLVER,
        "cmd": f"python {SOLVER} case.json",
        "inputs": ["W_UM"],
        "outputs": ["R_OHM"],
        "ports": {
            "W_UM": {"kind": "metric", "unit": "um", "range": [0.1, 1000]},
            "R_OHM": {"kind": "metric", "unit": "ohm", "range": [1, 1000]},
        },
        "observed": {"R_OHM": 25.0},
    }
    c.update(overrides)
    return c


class ValidatorSelfTests(unittest.TestCase):
    def test_01_valid_strict_pass(self):
        res = validate(base_contract(), strict_units=True)
        self.assertEqual(res["verdict"], "PASS")

    def test_02_non_dict_fails(self):
        res = validate("not-a-dict")
        self.assertEqual(res["verdict"], "FAIL")
        self.assertIn("not_object", [f["code"] for f in res["fails"]])

    def test_03_missing_required_field(self):
        c = base_contract()
        del c["software"]
        res = validate(c)
        self.assertEqual(res["verdict"], "FAIL")
        self.assertIn("missing_field", [f["code"] for f in res["fails"]])

    def test_04_script_not_executable_suffix(self):
        with tempfile.NamedTemporaryFile(suffix=".txt", delete=True) as tf:
            res = validate(base_contract(script=tf.name, cmd=f"cat {tf.name}"))
            self.assertEqual(res["verdict"], "FAIL")
            self.assertIn("script_not_executable", [f["code"] for f in res["fails"]])

    def test_05_duplicate_port_name(self):
        res = validate(base_contract(outputs=["R_OHM", "R_OHM"]))
        self.assertEqual(res["verdict"], "FAIL")
        self.assertIn("duplicate_name", [f["code"] for f in res["fails"]])

    def test_06_invalid_range_lo_gt_hi(self):
        ports = {
            "W_UM": {"kind": "metric", "unit": "um", "range": [100, 10]},
            "R_OHM": {"kind": "metric", "unit": "ohm", "range": [1, 1000]},
        }
        res = validate(base_contract(ports=ports))
        self.assertEqual(res["verdict"], "FAIL")
        self.assertIn("range_invalid", [f["code"] for f in res["fails"]])

    def test_07_strict_unit_missing(self):
        ports = {
            "W_UM": {"kind": "metric", "unit": "um"},
            "R_OHM": {"kind": "metric"},
        }
        res = validate(base_contract(ports=ports), strict_units=True)
        self.assertEqual(res["verdict"], "FAIL")
        self.assertIn("unit_missing", [f["code"] for f in res["fails"]])

    def test_08_observed_out_of_range(self):
        res = validate(base_contract(observed={"R_OHM": 0.0081}), strict_units=True)
        self.assertEqual(res["verdict"], "FAIL")
        self.assertIn("value_out_of_range", [f["code"] for f in res["fails"]])

    def test_09_no_inputs_warning(self):
        res = validate(base_contract(inputs=[]), strict_units=True)
        self.assertEqual(res["verdict"], "WARN")
        self.assertIn("no_inputs", [w["code"] for w in res["warns"]])

    def test_10_composition_unit_mismatch(self):
        prev = {
            "outputs": ["R_OHM"],
            "ports": {"R_OHM": {"kind": "metric", "unit": "ohm"}},
        }
        nxt = {
            "inputs": ["R_OHM"],
            "ports": {"R_OHM": {"kind": "metric", "unit": "kohm"}},
        }
        comp = check_composition(prev, nxt)
        self.assertEqual(comp["missing"], [])
        self.assertEqual(comp["unit_mismatch"], ["R_OHM"])


if __name__ == "__main__":
    unittest.main()
