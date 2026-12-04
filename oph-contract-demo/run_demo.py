#!/usr/bin/env python3
"""End-to-end OPH contract demo: pre-block, execute, strict validate, audit."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from contracts import validate

ROOT = Path(__file__).resolve().parent
SOLVER = ROOT / "mock_solver.py"
CASE = ROOT / "case.json"
OUT = ROOT / "out"


def write_json(path: Path, data: dict) -> None:
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def run_solver(case_path: Path, result_path: Path) -> tuple[int, str, str]:
    command = [sys.executable, str(SOLVER), str(case_path), "--out", str(result_path)]
    proc = subprocess.run(command, capture_output=True, text=True)
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def contract(observed: dict, case_path: Path, result_path: Path) -> dict:
    command = (
        f'"{sys.executable}" "{SOLVER}" "{case_path}"'
        f' --out "{result_path}"'
    )
    return {
        "software": "OPH demo mock solver (stdlib)",
        "script": str(SOLVER),
        "cmd": command,
        "inputs": ["W_UM", "L_UM", "RHO_OHM_SQ", "POWER_W"],
        "outputs": ["R_OHM", "T_MAX_K"],
        "ports": {
            "W_UM": {"kind": "metric", "unit": "um", "range": [0.1, 1000]},
            "L_UM": {"kind": "metric", "unit": "um", "range": [0.1, 1000]},
            "RHO_OHM_SQ": {
                "kind": "metric",
                "unit": "ohm/sq",
                "range": [0.001, 1000000],
            },
            "POWER_W": {"kind": "metric", "unit": "W", "range": [0, 1000]},
            "R_OHM": {"kind": "metric", "unit": "ohm", "range": [1, 1000]},
            "T_MAX_K": {"kind": "metric", "unit": "K", "range": [250, 500]},
        },
        "observed": observed,
        "notes": (
            "Toy engineering case. The solver is deterministic and has no "
            "commercial-software dependency. The range check is a domain gate, "
            "not a physical truth claim."
        ),
    }


def fail_codes(result: dict) -> list[str]:
    return [item["code"] for item in result.get("fails", [])]


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for name in ("valid_case.json", "valid_result.json", "audit.json"):
        path = OUT / name
        if path.exists():
            path.unlink()

    valid_case = json.loads(CASE.read_text(encoding="utf-8"))
    invalid_case = dict(valid_case, w_um=0.0)

    # 1) P_pre: reject an invalid input before launching any process.
    pre_blocked = invalid_case["w_um"] <= 0
    pre_block_event = {
        "event": "pre_block",
        "case": "invalid_width_zero",
        "decision": "blocked",
        "reason": "W_UM must be > 0",
        "solver_launched": False,
    }

    # 2) Execute the valid case; R means the process ran and produced a file.
    valid_path = OUT / "valid_case.json"
    write_json(valid_path, valid_case)
    valid_result_path = OUT / "valid_result.json"
    clean_rc, clean_stdout, clean_stderr = run_solver(valid_path, valid_result_path)
    valid_result = json.loads(valid_result_path.read_text(encoding="utf-8"))
    observed = {
        "R_OHM": valid_result["R_OHM"],
        "T_MAX_K": valid_result["T_MAX_K"],
    }

    clean_contract = contract(observed, valid_path, valid_result_path)
    clean = validate(clean_contract, strict_units=True)

    # 3) V: the solver can exit 0 while the observed quantity is outside range.
    tampered_observed = dict(observed)
    tampered_observed["R_OHM"] = 0.0081
    tampered_contract = contract(tampered_observed, valid_path, valid_result_path)
    tampered = validate(tampered_contract, strict_units=True)

    audit = {
        "schema": "oph-contract-demo/audit/v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "case": "toy_resistor_thermal",
        "events": [
            pre_block_event,
            {
                "event": "execute",
                "case": "valid",
                "command": clean_contract["cmd"],
                "exit_code": clean_rc,
                "artifact": str(valid_result_path.relative_to(ROOT)),
                "stdout": clean_stdout,
                "stderr": clean_stderr,
            },
            {
                "event": "validate",
                "profile": "strict-units",
                "contract_verdict": clean["verdict"],
                "fails": clean["fails"],
                "warns": clean["warns"],
                "ports": clean["stats"],
            },
            {
                "event": "validate_tampered",
                "profile": "strict-units",
                "contract_verdict": tampered["verdict"],
                "fails": tampered["fails"],
                "warns": tampered["warns"],
                "note": (
                    "solver exited 0, but R_OHM=0.0081 is outside [1, 1000]; "
                    "this is the R != V case"
                ),
            },
        ],
        "summary": {
            "pre_blocked": pre_blocked,
            "solver_exit_code": clean_rc,
            "clean_verdict": clean["verdict"],
            "tampered_verdict": tampered["verdict"],
            "tampered_codes": fail_codes(tampered),
        },
    }
    audit_path = OUT / "audit.json"
    write_json(audit_path, audit)

    print("PRE-BLOCK  invalid width: solver_launched=False")
    print(f"CLEAN      verdict={clean['verdict']}  "
          f"unit_missing={fail_codes(clean).count('unit_missing')}")
    print(f"TAMPERED   verdict={tampered['verdict']}  "
          f"code={','.join(fail_codes(tampered)) or 'none'}")
    print(f"audit      {audit_path}")
    print(f"result     {valid_result_path}")

    ok = (
        pre_blocked
        and clean_rc == 0
        and clean["verdict"] == "PASS"
        and "unit_missing" not in fail_codes(clean)
        and tampered["verdict"] == "FAIL"
        and "value_out_of_range" in fail_codes(tampered)
    )
    if ok:
        print("DEMO OK")
        return 0
    print("DEMO FAILED")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
