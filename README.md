# OPH Contract Demo

A minimal, dependency-free demonstration of the contract boundary used by
**OPH** (the contract-governed orchestration layer described in the accompanying
manuscript). It is not a commercial solver and it does not claim physical
correctness. It demonstrates three behaviours on one toy engineering case:

1. a declared, unit-bearing contract can pass strict validation;
2. an invalid input is blocked before any solver process is launched;
3. a solver that exits successfully can still fail domain verification when its
   observed value violates the contract range (`R != V`).

The validator in `contracts.py` is extracted directly from the OPH reference
implementation so the demo exercises the same PASS / WARN / FAIL semantics,
including strict unit checks and range checks.

## Run

Requires Python 3.10+ and no third-party packages.

```bash
python run_demo.py
```

Expected terminal summary:

```text
PRE-BLOCK  invalid width: solver_launched=False
CLEAN      verdict=PASS  unit_missing=0
TAMPERED   verdict=FAIL  code=value_out_of_range
DEMO OK
```

Generated files:

- `out/valid_result.json` — mock solver output for the valid case;
- `out/audit.json` — pre-block, execution, clean validation, and tampered
  validation records.

Run the full test suite (end-to-end demo + 10-case validator self-test):

```bash
python -m unittest discover -s tests -v
```

## What this is, and is not

This is a **mechanism demo**. The mock solver uses a deliberately simple
resistance and temperature formula, not a TCAD/FEA model. It shows how OPH
separates:

- `R` (runnability: the process exited 0 and produced an artifact);
- `V` (domain verification: the observed quantity is inside the declared
  engineering range);
- the audit record (what was promised, what ran, what was produced, what was
  checked).

It does **not** show a success-rate advantage, solver speed, token savings, or
physical correctness. Those claims require the bounded experiments in the
manuscript, not this toy case.

## Layout

```text
contracts.py          OPH contract validator (self-contained, stdlib only)
mock_solver.py        deterministic toy solver
run_demo.py           pre-block + execute + validate + audit
case.json             valid toy input
tests/test_demo.py    end-to-end contract boundary test
tests/test_validator.py  10-case validator self-test
out/                  generated artifacts (ignored by git)
```

## License

MIT. See `LICENSE`.
