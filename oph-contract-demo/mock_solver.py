#!/usr/bin/env python3
"""Deterministic toy solver used by the OPH contract demo.

Input is a JSON object with:
  w_um, l_um, rho_ohm_sq, power_w, t_amb_k

Output is a JSON object with:
  R_OHM, T_MAX_K

The formulas are intentionally simple. They are not a TCAD or FEA model.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def solve(case: dict) -> dict:
    w_um = float(case["w_um"])
    l_um = float(case["l_um"])
    rho_ohm_sq = float(case["rho_ohm_sq"])
    power_w = float(case["power_w"])
    t_amb_k = float(case["t_amb_k"])

    if w_um <= 0 or l_um <= 0 or rho_ohm_sq <= 0:
        raise ValueError("width, length and sheet resistance must be positive")
    if power_w < 0:
        raise ValueError("power must be non-negative")

    # Toy model: resistance of a rectangular sheet plus a fixed thermal rise.
    r_ohm = rho_ohm_sq * (l_um / w_um)
    t_max_k = t_amb_k + 50.0 * power_w
    return {"R_OHM": round(r_ohm, 6), "T_MAX_K": round(t_max_k, 6)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("case", help="input JSON file")
    parser.add_argument("--out", help="optional output JSON file")
    args = parser.parse_args(argv)

    try:
        case = json.loads(Path(args.case).read_text(encoding="utf-8"))
        result = solve(case)
    except Exception as exc:  # noqa: BLE001 - CLI must report a clean error
        print(f"mock_solver: {exc}", file=sys.stderr)
        return 2

    text = json.dumps(result, indent=2, ensure_ascii=False)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
