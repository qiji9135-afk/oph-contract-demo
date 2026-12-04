# -*- coding: utf-8 -*-
"""Contract validator for OPH subagent hand-offs.

Responsibilities
----------------
1. Define the hand-off contract schema (required fields, types, script
   executability, and port units/ranges).
2. Return a structured PASS / WARN / FAIL verdict with machine-readable codes
   for a single contract.
3. Replay recorded run directories (runs/*.json) and summarize contract,
   structural, and strict-unit pass rates by failure/warning code.

Validation profiles
-------------------
- Structural (default): missing required fields, missing or non-executable
  script, empty outputs, invalid names, or duplicate port names -> FAIL.
- Quality warnings: empty inputs, mixed metric/file outputs, cmd/script
  mismatch, or annotated port names -> WARN.
- Strict units (--strict-units): every metric port must declare a unit; any
  declared range must satisfy lo <= hi.
- Semantic range check (optional observed): if an observed value is provided
  and the port declares a valid range, the value must fall within [lo, hi].

Usage
-----
    python contracts.py --replay --roots ./runs --out-dir ./out
    python contracts.py --replay --strict-units --roots ./runs --out-dir ./out
    python contracts.py --file path/to/run.json

No third-party dependencies; compatible with standard CPython 3.10+.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys

# ---------------------------------------------------------------- schema

EXEC_SUFFIXES = {".py", ".m", ".java", ".bat", ".cmd", ".sh", ".exe", ".c", ".cpp"}
FILE_SUFFIXES = {
    ".json", ".csv", ".txt", ".png", ".svg", ".jpg", ".jpeg", ".pdf",
    ".mph", ".str", ".log", ".dat", ".in", ".out", ".xlsx", ".h5", ".hdf5",
    ".xml", ".yaml", ".yml", ".zip", ".m", ".py",
}
METRIC_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
FILE_RE = re.compile(r"^[A-Za-z0-9_.\-]+\.[A-Za-z0-9]{1,8}$")
ANNOT_RE = re.compile(r"[(,;]")

SCHEMA = {
    "version": "1.0",
    "required": ["software", "script", "cmd", "inputs", "outputs"],
    "optional": ["notes", "ports", "observed"],
    "fields": {
        "software": {"type": "str", "min_len": 1, "max_len": 64},
        "script": {"type": "str", "absolute": True, "must_exist": True,
                   "suffix": sorted(EXEC_SUFFIXES)},
        "cmd": {"type": "str", "min_len": 1, "max_len": 2000},
        "inputs": {"type": "list", "max_items": 64},
        "outputs": {"type": "list", "min_items": 1, "max_items": 64},
        "notes": {"type": "str", "max_len": 4000, "required": False},
        "ports": {"type": "dict", "required": False},
    },
    "port": {
        "kind": ["metric", "file"],
        "metric_unit_required_in_strict_mode": True,
        "range": "two numbers [lo, hi] with lo <= hi",
    },
}

# ---------------------------------------------------------------- helpers


def normalize_name(raw):
    """Strip inline annotations such as 'stage1_in.json (optional)' -> 'stage1_in.json'.

    Returns (name, annotated).
    """
    s = str(raw or "").strip()
    if not s:
        return "", False
    cut = ANNOT_RE.search(s)
    annotated = cut is not None
    if cut:
        s = s[:cut.start()].strip()
    s = s.strip().strip("\"'")
    return s, annotated


def classify(name):
    """Classify a port name as 'metric' (scalar quantity) or 'file' (artifact)."""
    low = name.lower()
    for suf in sorted(FILE_SUFFIXES, key=len, reverse=True):
        if low.endswith(suf):
            return "file"
    if FILE_RE.match(name):
        return "file"
    return "metric"


def _as_list(v):
    if v is None:
        return []
    if isinstance(v, (list, tuple)):
        return [str(x) for x in v]
    return [str(v)]


def _add(bucket, code, detail=""):
    bucket.append({"code": code, "detail": detail})


# ---------------------------------------------------------------- validator


def validate(contract, strict_units=False):
    """Validate a single hand-off contract.

    Returns dict: verdict (PASS/WARN/FAIL), fails[], warns[], ports[], stats{}.
    """
    fails, warns = [], []

    if not isinstance(contract, dict):
        _add(fails, "not_object", "contract is not a JSON object")
        return {"verdict": "FAIL", "fails": fails, "warns": warns,
                "ports": [], "stats": {}}

    # Required fields
    for key in SCHEMA["required"]:
        if key not in contract or contract.get(key) in (None, ""):
            _add(fails, "missing_field", key)

    # software
    sw = contract.get("software")
    if sw is not None and not isinstance(sw, str):
        _add(fails, "field_type", "software must be a string")
    elif isinstance(sw, str) and len(sw) > 64:
        _add(fails, "field_too_long", "software > 64")

    # script
    script = contract.get("script")
    if isinstance(script, str) and script.strip():
        if not os.path.isabs(script):
            _add(warns, "script_relative", script)
        if not os.path.exists(script):
            _add(fails, "script_missing", script)
        else:
            suf = os.path.splitext(script)[1].lower()
            if suf not in EXEC_SUFFIXES:
                _add(fails, "script_not_executable",
                     "suffix %s is not in executable set" % (suf or "<none>"))
    elif script not in (None, ""):
        _add(fails, "field_type", "script must be a string")

    # cmd
    cmd = contract.get("cmd")
    if isinstance(cmd, str) and cmd.strip():
        if isinstance(script, str) and script.strip():
            stem = os.path.splitext(os.path.basename(script))[0]
            if stem and (stem not in cmd) and (os.path.basename(script) not in cmd):
                _add(warns, "cmd_script_mismatch",
                     "cmd does not reference script %s" % os.path.basename(script))
    elif cmd not in (None, ""):
        _add(fails, "field_type", "cmd must be a string")

    # inputs / outputs
    inputs = [normalize_name(x) for x in _as_list(contract.get("inputs"))]
    outputs = [normalize_name(x) for x in _as_list(contract.get("outputs"))]
    in_names = [n for n, _ in inputs if n]
    out_names = [n for n, _ in outputs if n]

    if any(a for _, a in inputs) or any(a for _, a in outputs):
        _add(warns, "annotated_names",
             "inline annotations stripped at first delimiter")

    if not out_names:
        _add(fails, "outputs_empty", "outputs list is empty")
    if not in_names:
        _add(warns, "no_inputs", "inputs list is empty; stage accepts no upstream parameters")

    for label, names in (("inputs", in_names), ("outputs", out_names)):
        if len(names) != len(set(names)):
            dup = sorted({n for n in names if names.count(n) > 1})
            _add(fails, "duplicate_name", "%s: %s" % (label, ",".join(dup)))
        for n in names:
            kind = classify(n)
            if kind == "metric" and not METRIC_RE.match(n):
                _add(fails, "invalid_name", "%s: %s" % (label, n))
            if kind == "file" and not FILE_RE.match(n):
                _add(fails, "invalid_name", "%s: %s" % (label, n))

    kinds = {classify(n) for n in out_names}
    if len(kinds) > 1:
        _add(warns, "mixed_output_kinds", "outputs mix metric and file ports")

    # ports (optional): units and ranges
    ports = contract.get("ports") or {}
    port_rows = []
    if isinstance(ports, dict):
        for name, spec in ports.items():
            name = str(name)
            spec = spec if isinstance(spec, dict) else {}
            kind = spec.get("kind") or classify(name)
            unit = spec.get("unit")
            rng = spec.get("range")
            row = {"name": name, "kind": kind, "unit": unit, "range": rng}
            if kind not in ("metric", "file"):
                _add(fails, "port_kind_invalid", name)
            if rng is not None:
                if (not isinstance(rng, (list, tuple)) or len(rng) != 2
                        or not all(isinstance(x, (int, float)) for x in rng)):
                    _add(fails, "range_invalid", name)
                elif rng[0] > rng[1]:
                    _add(fails, "range_invalid", "%s: lo > hi" % name)
            if strict_units and kind == "metric" and not unit:
                _add(fails, "unit_missing", name)
            port_rows.append(row)

    if strict_units:
        declared = {r["name"] for r in port_rows}
        for n in in_names + out_names:
            if classify(n) == "metric" and n not in declared:
                _add(fails, "unit_missing", n)

    # Semantic range check (optional): observed values vs. declared ranges
    observed_checked = 0
    observed = contract.get("observed")
    if observed is not None:
        if not isinstance(observed, dict):
            _add(fails, "observed_invalid", "observed must be a {name: value} mapping")
        else:
            spec_by_name = {r["name"]: r for r in port_rows}
            for name, val in observed.items():
                name = str(name)
                spec = spec_by_name.get(name)
                if spec is None:
                    _add(warns, "observed_undeclared", name)
                    continue
                if spec.get("kind") != "metric":
                    continue
                try:
                    num = float(val)
                except (TypeError, ValueError):
                    _add(fails, "observed_not_numeric", "%s=%r" % (name, val))
                    continue
                rng = spec.get("range")
                if (isinstance(rng, (list, tuple)) and len(rng) == 2
                        and all(isinstance(x, (int, float)) for x in rng)
                        and rng[0] <= rng[1]):
                    observed_checked += 1
                    if not (rng[0] <= num <= rng[1]):
                        _add(fails, "value_out_of_range",
                             "%s=%g not in [%g, %g]" % (name, num, rng[0], rng[1]))

    # notes
    notes = contract.get("notes")
    if isinstance(notes, str) and len(notes) > 4000:
        _add(warns, "notes_too_long", "notes > 4000 characters")

    verdict = "FAIL" if fails else ("WARN" if warns else "PASS")
    stats = {
        "inputs": len(in_names),
        "outputs": len(out_names),
        "input_kinds": sorted({classify(n) for n in in_names}),
        "output_kinds": sorted(kinds) if out_names else [],
        "declared_ports": len(port_rows),
        "observed_checked": observed_checked,
    }
    return {"verdict": verdict, "fails": fails, "warns": warns,
            "ports": port_rows, "stats": stats}


def check_composition(prev, nxt):
    """Cross-stage composability check: verify upstream outputs cover downstream inputs.

    Performs name-level matching and, where declared in ports, unit consistency checks.
    Returns {"missing": [...], "unused": [...], "unit_mismatch": [...]}.
    """
    p_out = {normalize_name(x)[0] for x in _as_list((prev or {}).get("outputs"))}
    n_in = [normalize_name(x)[0] for x in _as_list((nxt or {}).get("inputs"))]
    missing = [n for n in n_in if n and n not in p_out]
    unused = sorted(n for n in p_out if n and n not in n_in)

    def unit_map(c):
        out = {}
        for k, v in ((c or {}).get("ports") or {}).items():
            if isinstance(v, dict) and v.get("unit"):
                out[str(k)] = v["unit"]
        return out

    pu, nu = unit_map(prev), unit_map(nxt)
    mismatch = [n for n in n_in if n in pu and n in nu and pu[n] != nu[n]]
    return {"missing": missing, "unused": unused, "unit_mismatch": mismatch}


# ---------------------------------------------------------------- replay


SMOKE_RE = re.compile(r"reply only|do not call any tool|smoke test", re.IGNORECASE)


def collect_runs(roots):
    """Walk runs/*.json under root directories and de-duplicate by (id, software)."""
    found, seen, dup = [], set(), 0
    for root in roots:
        if not os.path.isdir(root):
            continue
        for dirpath, _dirnames, filenames in os.walk(root):
            if os.path.basename(dirpath) != "runs":
                continue
            for fn in sorted(filenames):
                if not fn.endswith(".json"):
                    continue
                path = os.path.join(dirpath, fn)
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        rec = json.load(f)
                except Exception:
                    continue
                key = (str(rec.get("id")), str(rec.get("software")))
                if key in seen:
                    dup += 1
                    continue
                seen.add(key)
                rec["_path"] = path
                found.append(rec)
    found.sort(key=lambda r: (str(r.get("started") or ""), str(r.get("id") or "")))
    return found, dup


def replay(roots, strict_units=False):
    runs, dup = collect_runs(roots)
    rows = []
    for rec in runs:
        contract = rec.get("contract")
        smoke = bool(SMOKE_RE.search(str(rec.get("task") or "")))
        if contract:
            result = validate(contract, strict_units=strict_units)
        else:
            result = {"verdict": "FAIL",
                      "fails": [{"code": "no_contract", "detail": "run produced no contract"}],
                      "warns": [], "stats": {}}
        rows.append({
            "id": rec.get("id"),
            "software": rec.get("software"),
            "smoke": smoke,
            "has_contract": bool(contract),
            "verdict": result["verdict"],
            "fails": ";".join(x["code"] for x in result["fails"]),
            "warns": ";".join(x["code"] for x in result["warns"]),
            "inputs": result["stats"].get("inputs", 0),
            "outputs": result["stats"].get("outputs", 0),
            "model": rec.get("model"),
            "path": rec.get("_path"),
        })
    return rows, dup


def summarize(rows, strict_units=False):
    total = len(rows)
    with_ct = sum(1 for r in rows if r["has_contract"])
    verdict = {k: sum(1 for r in rows if r["verdict"] == k) for k in ("PASS", "WARN", "FAIL")}
    structural_pass = verdict["PASS"] + verdict["WARN"]
    real = [r for r in rows if not r["smoke"]]
    real_pass = sum(1 for r in real if r["verdict"] in ("PASS", "WARN"))
    fail_codes, warn_codes = {}, {}
    for r in rows:
        for c in filter(None, r["fails"].split(";")):
            fail_codes[c] = fail_codes.get(c, 0) + 1
        for c in filter(None, r["warns"].split(";")):
            warn_codes[c] = warn_codes.get(c, 0) + 1
    return {
        "total_runs": total,
        "with_contract": with_ct,
        "verdict": verdict,
        "structural_pass": structural_pass,
        "contract_pass_rate": round(structural_pass / with_ct, 4) if with_ct else 0.0,
        "run_pass_rate": round(structural_pass / total, 4) if total else 0.0,
        "real_runs": len(real),
        "real_pass": real_pass,
        "real_pass_rate": round(real_pass / len(real), 4) if real else 0.0,
        "fail_codes": dict(sorted(fail_codes.items(), key=lambda kv: -kv[1])),
        "warn_codes": dict(sorted(warn_codes.items(), key=lambda kv: -kv[1])),
        "strict_units": bool(strict_units),
    }


# ---------------------------------------------------------------- cli


def _dump(rows, summary, out_dir, tag=""):
    os.makedirs(out_dir, exist_ok=True)
    jp = os.path.join(out_dir, "contract_report%s.json" % tag)
    cp = os.path.join(out_dir, "contract_report%s.csv" % tag)
    with open(jp, "w", encoding="utf-8") as f:
        json.dump({"summary": summary, "rows": rows}, f, ensure_ascii=False, indent=1)
    fields = ["id", "software", "smoke", "has_contract", "verdict",
              "fails", "warns", "inputs", "outputs", "model", "path"]
    with open(cp, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k) for k in fields})
    return jp, cp


def main(argv=None):
    ap = argparse.ArgumentParser(description="OPH contract validator and run replay")
    ap.add_argument("--replay", action="store_true", help="replay recorded run directories")
    ap.add_argument("--strict-units", action="store_true", help="require unit declarations on all metric ports")
    ap.add_argument("--file", help="validate a single run JSON file")
    ap.add_argument("--roots", nargs="+", default=["./runs"], help="root directories to search for runs/*.json")
    ap.add_argument("--out-dir", default="./out", help="directory for replay report outputs")
    args = ap.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if args.file:
        with open(args.file, "r", encoding="utf-8") as f:
            rec = json.load(f)
        res = validate(rec.get("contract") or {}, strict_units=args.strict_units)
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0 if res["verdict"] != "FAIL" else 1

    if not args.replay:
        ap.print_help()
        return 2

    rows, dup = replay(args.roots, strict_units=args.strict_units)
    summary = summarize(rows, strict_units=args.strict_units)
    summary["duplicate_files"] = dup
    tag = "_strict" if args.strict_units else ""
    jp, cp = _dump(rows, summary, args.out_dir, tag)

    print("Total runs (de-duplicated): %d" % summary["total_runs"])
    print("With contract: %d / Without contract: %d" % (
        summary["with_contract"], summary["total_runs"] - summary["with_contract"]))
    print("Verdicts: PASS=%d WARN=%d FAIL=%d" % (
        summary["verdict"]["PASS"], summary["verdict"]["WARN"], summary["verdict"]["FAIL"]))
    print("Structural pass (PASS+WARN): %d/%d = %.1f%%; run-level %d/%d = %.1f%%" % (
        summary["structural_pass"], summary["with_contract"],
        100 * summary["contract_pass_rate"], summary["structural_pass"],
        summary["total_runs"], 100 * summary["run_pass_rate"]))
    print("Excluding smoke runs: %d/%d = %.1f%%" % (
        summary["real_pass"], summary["real_runs"], 100 * summary["real_pass_rate"]))
    if args.strict_units:
        print("Strict unit profile enabled (every metric port requires a unit)")
    print("Fail codes:", json.dumps(summary["fail_codes"], ensure_ascii=False))
    print("Warn codes:", json.dumps(summary["warn_codes"], ensure_ascii=False))
    print("Report JSON:", jp)
    print("Report CSV:", cp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
