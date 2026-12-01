#!/usr/bin/env python3
"""Loader and model for the Fabrication Workflow Burden workbook.

Mirrors ``core_risk.py``: this module owns paths, column names and the data
model, while ``evaluate_burden.py`` owns the figures. Plot style and the
``finish()`` helper come from ``core_risk.py`` so both evaluations render as
one visual system.

SCOPE

Four directly observed measures, two sheets, no modelling:

======================  ====================================================
Total Elapsed Time (s)  wall clock, first operator action to last
Operator Steps          discrete operator actions
Context Switches        changes of application, device or physical location
Working Memory Carries  information carried across non-adjacent steps
======================  ====================================================

There is deliberately no task model, no predicted time and no decomposition
of wait time. The research question is whether a conditional architecture
reduces risk at a tolerable cost, not how human performance decomposes. Four
observed measures answer the first question and can be reproduced by anyone
with a stopwatch and the workflow list.

WHAT THIS MODEL IS CAREFUL ABOUT

* Medians, not means. Five trials per cell will not support a mean and one
  slow trial would move it.
* Sanctioned and bypass paths stay apart. Bypass rows exist only to compute
  the Bypass Pressure Ratio; averaging them into a variant would mix the
  control with the thing it is meant to displace.
* Operator and administrative workflows stay apart. They load different
  people, and a combined total would hide the asymmetry between them.
* Ratios are taken against the SAME workflow at baseline, never a pooled
  total, which would be dominated by whichever workflow runs longest.
"""

from __future__ import annotations

import statistics as st
from pathlib import Path

import openpyxl

import core_risk as C

# ---------------------------------------------------------------------------
# Paths and sheet names
# ---------------------------------------------------------------------------

BURDEN_WORKBOOK = C.SCRIPT_DIR / "input" / "Fabrication Workflow Burden.xlsx"

SHEET_WORKFLOWS = "Defined Workflow List"
SHEET_TRIALS = "Workflow Burden Trial Results"

# ---------------------------------------------------------------------------
# Column names -- Defined Workflow List
# ---------------------------------------------------------------------------

W_ID = "Workflow ID"
W_NAME = "Workflow Name"
W_STATUS = "Mediated Variant Functionality Status"
W_CLASS = "Workflow Class"
W_BYPASS = "Bypass Path Measured Under"
W_RISKCLASS = "Risk Classes"
W_TREES = "Attack Trees"
W_FEATURES = "Solution Features Exercised"

# ---------------------------------------------------------------------------
# Column names -- Workflow Burden Trial Results
# ---------------------------------------------------------------------------

T_ID = "Trial ID"
T_DATE = "Trial Date"
T_SESSION = "Session ID"
T_ORDER = "Order in Session"
T_WF = "Workflow ID"
T_VARIANT = "Variant"
T_PATH = "Path"
T_STEPS = "Operator Steps"
T_ELAPSED = "Total Elapsed Time (s)"
T_SWITCH = "Context Switches"
T_CARRY = "Working Memory Carries"
T_SOURCE = "Timing Source"

MEASURES = [T_STEPS, T_ELAPSED, T_SWITCH, T_CARRY]

MEASURE_LABEL = {
    T_ELAPSED: "Total elapsed time (s)",
    T_STEPS: "Operator steps",
    T_SWITCH: "Context switches",
    T_CARRY: "Working-memory carries",
}

SANCTIONED = "Sanctioned"
BYPASS = "Bypass"
OPERATOR_CLASS = "Operator"
ADMIN_CLASS = "Administrative"

# ---------------------------------------------------------------------------
# Acceptance thresholds
#
# Fixed before data collection, per the evaluation methodology. Hardcoded
# here rather than read from a worksheet: two bands on two measures do not
# justify a sheet of their own, and a reader should be able to see the
# acceptance criteria without opening Excel.
# ---------------------------------------------------------------------------

BURDEN_OK, BURDEN_HIGH = 1.5, 2.5   # elapsed time, as a ratio against baseline
BPR_OK, BPR_HIGH = 2.0, 4.0         # bypass pressure ratio

VERDICT_FILL = {
    "Acceptable": C.MEDIATION_STATUS_FILL["Fully Addressed"],
    "Marginal": C.MEDIATION_STATUS_FILL["Partially Addressed"],
    "High": C.MEDIATION_STATUS_FILL["Unaddressed"],
    "n/a": C.DIV_ZERO,
}


def verdict(value: float | None, ok: float, high: float) -> str:
    """Classify a lower-is-better measure as Acceptable / Marginal / High."""
    if value is None:
        return "n/a"
    if value <= ok:
        return "Acceptable"
    return "High" if value > high else "Marginal"


def _num(v):
    """Return a cell as a float, or ``None`` for blank, text or 'N/A'."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    if not s or s.upper() == "N/A":
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _split_semis(v) -> list[str]:
    """Split a semicolon-separated cell into stripped, non-empty parts."""
    if v is None:
        return []
    return [p.strip() for p in str(v).replace("\n", " ").split(";")
            if p.strip()]


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

class Workflow:
    """One row of the Defined Workflow List."""

    __slots__ = ("id", "name", "status", "wf_class", "bypass_under",
                 "risk_classes", "trees", "features", "applicable")

    def __init__(self, rec: dict):
        self.id = str(rec[W_ID]).strip()
        self.name = str(rec.get(W_NAME) or "").strip()
        self.status = str(rec.get(W_STATUS) or "").strip()
        self.wf_class = str(rec.get(W_CLASS) or "").strip()
        self.bypass_under = str(rec.get(W_BYPASS) or "").strip()
        self.risk_classes = C._split_list(rec.get(W_RISKCLASS))
        self.trees = C._split_list(rec.get(W_TREES))
        self.features = _split_semis(rec.get(W_FEATURES))
        self.applicable = {
            name: str(rec.get(f"{name} Applicable") or "").strip().lower()
            == "yes"
            for name, *_ in C.VARIANTS
        }

    @property
    def is_operator(self) -> bool:
        """True for workflows performed by a makerspace operator."""
        return self.wf_class == OPERATOR_CLASS

    @property
    def is_admin(self) -> bool:
        """True for workflows performed by a facility administrator."""
        return self.wf_class == ADMIN_CLASS

    @property
    def functional(self) -> bool:
        """True when the workflow is fully functional under mediation."""
        return self.status.strip().lower().startswith("functional")

    def __repr__(self):
        return f"<Workflow {self.id} {self.wf_class}>"


class Cell:
    """Every measured trial for one (workflow, variant, path) combination."""

    __slots__ = ("workflow_id", "variant", "path", "trials")

    def __init__(self, workflow_id, variant, path):
        self.workflow_id = workflow_id
        self.variant = variant
        self.path = path
        self.trials: list[dict] = []

    @property
    def n(self) -> int:
        """Number of recorded trials."""
        return len(self.trials)

    def values(self, measure: str) -> list[float]:
        """Every non-null value recorded for ``measure``."""
        return [t[measure] for t in self.trials if t.get(measure) is not None]

    def median(self, measure: str) -> float | None:
        """Median of ``measure`` across this cell's trials."""
        v = self.values(measure)
        return st.median(v) if v else None

    def __repr__(self):
        return (f"<Cell {self.workflow_id}/{self.variant}/{self.path} "
                f"n={self.n}>")


class BurdenModel:
    """The loaded Fabrication Workflow Burden workbook."""

    def __init__(self, workbook: Path = BURDEN_WORKBOOK):
        if not workbook.exists():
            raise SystemExit(
                f"\nburden workbook not found:\n  {workbook}\n\n"
                f"Place it there, or edit BURDEN_WORKBOOK in "
                f"core_burden.py.\n")

        wb = openpyxl.load_workbook(workbook, data_only=True)
        self.workbook_path = workbook

        # --- workflow definitions -------------------------------------------
        hdr, body = C._load_sheet_rows(wb, SHEET_WORKFLOWS)
        if hdr is None:
            raise SystemExit(
                f"worksheet '{SHEET_WORKFLOWS}' not found in {workbook}")
        self.workflows = [Workflow(dict(zip(hdr, r)))
                          for r in body if r and r[0]]
        self.wf_by_id = {w.id: w for w in self.workflows}

        # --- trials ----------------------------------------------------------
        hdr, body = C._load_sheet_rows(wb, SHEET_TRIALS)
        if hdr is None:
            raise SystemExit(
                f"worksheet '{SHEET_TRIALS}' not found in {workbook}")

        self.cells: dict[tuple, Cell] = {}
        self.trial_count = 0
        self.unmeasured = 0
        self.sources: set[str] = set()
        rows_for_check: list[dict] = []

        for r in body:
            rec = dict(zip(hdr, r))
            wf = rec.get(T_WF)
            if not wf:
                continue

            vals = {k: _num(rec.get(k)) for k in MEASURES}
            if vals[T_ELAPSED] is None:
                # A planned but unrun trial. Counted, not scored.
                self.unmeasured += 1
                continue

            src = rec.get(T_SOURCE)
            if src:
                self.sources.add(str(src).strip())

            key = (str(wf).strip(),
                   str(rec.get(T_VARIANT) or "").strip(),
                   str(rec.get(T_PATH) or SANCTIONED).strip())
            self.cells.setdefault(key, Cell(*key)).trials.append(vals)
            self.trial_count += 1
            rows_for_check.append(vals)

        self.carries_derived = self._carries_are_derived(rows_for_check)
        self._check_measured()

    @staticmethod
    def _carries_are_derived(rows: list[dict]) -> bool:
        """Detect whether the carries column is observed or merely arithmetic.

        An earlier revision of the workbook carried a calculated column::

            Working Memory Carries = Operator Steps - Context Switches - 1

        That is not a measurement. It restates two columns already recorded,
        is perfectly correlated with step count, and moves the wrong way: a
        variant that adds steps is reported as adding carries, when the whole
        reason to count carries separately is that the two can move in
        opposite directions.

        This is detected rather than assumed, so a workbook whose carries are
        genuinely hand-coded is used normally.
        """
        usable = [r for r in rows
                  if None not in (r.get(T_CARRY), r.get(T_STEPS),
                                  r.get(T_SWITCH))]
        if not usable:
            return False
        return all(r[T_CARRY] == r[T_STEPS] - r[T_SWITCH] - 1
                   for r in usable)

    def _check_measured(self) -> None:
        """Fail loudly when the trial sheet holds no timed runs."""
        if self.trial_count:
            return
        raise SystemExit(
            f"\nno measured trials found in '{SHEET_TRIALS}'.\n\n"
            f"  workbook: {self.workbook_path}\n\n"
            f"Every row is blank in '{T_ELAPSED}'. Fill the trials and "
            f"re-run.\n")

    # -- accessors -----------------------------------------------------------

    @property
    def variant_names(self) -> list[str]:
        """Variant display names, in report order."""
        return [v[0] for v in C.VARIANTS]

    def operator_workflows(self) -> list[Workflow]:
        """Workflows performed by an operator (W-series)."""
        return [w for w in self.workflows if w.is_operator]

    def admin_workflows(self) -> list[Workflow]:
        """Workflows performed by an administrator (A-series)."""
        return [w for w in self.workflows if w.is_admin]

    def cell(self, wf: str, variant: str,
             path: str = SANCTIONED) -> Cell | None:
        """The trial cell for one workflow/variant/path, if measured."""
        return self.cells.get((wf, variant, path))

    def med(self, wf: str, variant: str, measure: str = T_ELAPSED,
            path: str = SANCTIONED) -> float | None:
        """Median of ``measure`` for one workflow/variant/path."""
        c = self.cell(wf, variant, path)
        return c.median(measure) if c else None

    def ratio(self, wf: str, variant: str,
              measure: str = T_ELAPSED) -> float | None:
        """Burden ratio against the SAME workflow at baseline.

        Returns ``None`` when either side is unmeasured, which keeps
        solution-introduced workflows such as W7 out of the ratio set.
        """
        base = self.med(wf, C.BASELINE, measure)
        value = self.med(wf, variant, measure)
        if not base or value is None:
            return None
        return value / base

    def bpr(self, wf: str, variant: str = "Mediated") -> float | None:
        """Bypass Pressure Ratio for one workflow.

        Sanctioned-path elapsed time divided by the least-resistance path
        available to an operator working around the control. Below 1.0 the
        sanctioned path is the quicker one and there is no time incentive to
        bypass it at all.
        """
        sanctioned = self.med(wf, variant, T_ELAPSED, SANCTIONED)
        bypass = self.med(wf, variant, T_ELAPSED, BYPASS)
        if sanctioned is None or not bypass:
            return None
        return sanctioned / bypass

    def variant_median_ratio(self, variant: str,
                             measure: str = T_ELAPSED) -> float | None:
        """Median burden ratio across all operator workflows.

        Every workflow is weighted equally. Real execution frequencies
        differ, and weighting by them would change the figure.
        """
        ratios = [self.ratio(w.id, variant, measure)
                  for w in self.operator_workflows()]
        ratios = [r for r in ratios if r is not None]
        return st.median(ratios) if ratios else None


def load_risk_model():
    """Return the Control Traceability Matrix model, or ``None``.

    The risk-burden comparison needs both workbooks. The burden evaluation
    stands on its own when the matrix is absent, so this never raises; the
    comparison figure is skipped instead.
    """
    try:
        return C.Model()
    except SystemExit:
        return None
    except Exception:
        return None
