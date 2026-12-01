#!/usr/bin/env python3
"""Shared model, scoring tables and plot style for the risk evaluation.

This module owns everything the risk-side scripts have in common:

* the NIST SP 800-30 Rev. 1 semi-quantitative scales and the two lookup
  tables used to turn band assignments into a risk value;
* the loader that reads the Control Traceability Matrix workbook into
  ``Leaf`` / ``Node`` objects and an ``Attack Tree Edges`` adjacency list;
* gate propagation (OR takes MAX, AND takes MIN) over those edges; and
* the matplotlib style every figure in the project is drawn with.

Nothing here writes a figure or a file. ``evaluate_risk.py``,
``evaluate_sensitivity.py`` and ``evaluate_burden.py`` import from here.

IMPORTANT -- the workbook is read for its *cached* formula results. The
per-variant scoring columns are Excel formulas, and openpyxl reads the value
Excel stored beside each one. Any tool that saves the workbook without
recalculating drops that cache; openpyxl does exactly this. Edit the workbook
in Excel or LibreOffice only.
"""

from __future__ import annotations

import re
import textwrap
from pathlib import Path

import matplotlib

# Select the non-interactive backend before pyplot is imported, so the scripts
# run unchanged over SSH and in CI where no display is attached.
matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402  (must follow matplotlib.use)
import openpyxl  # noqa: E402
from openpyxl.utils.cell import range_boundaries  # noqa: E402

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
WORKBOOK = SCRIPT_DIR / "input" / "Control Traceability Matrix.xlsx"
OUTPUT_DIR = SCRIPT_DIR / "output"

# Worksheet names inside the Control Traceability Matrix.
SHEET_TREE = "Attack Tree Structure"
SHEET_LEAF = "Attack Leaf Risk Matrix"
SHEET_EDGES = "Attack Tree Edges"

# ---------------------------------------------------------------------------
# Figure settings
# ---------------------------------------------------------------------------

DPI = 200
PLOT_STYLE = "ggplot"

# ---------------------------------------------------------------------------
# Solution variants
#
# Each entry is (display name, status column, likelihood column, risk column)
# as those columns appear in the Attack Leaf Risk Matrix sheet.
# ---------------------------------------------------------------------------

VARIANTS = [
    ("Baseline", "Baseline Status", "Baseline Likelihood",
     "Baseline Residual Risk Score"),
    ("Observational", "Observational Status", "Observational Likelihood",
     "Observational Residual Risk Score"),
    ("Mediated", "Mediated Status", "Mediated Likelihood",
     "Mediated Residual Risk"),
]
BASELINE = VARIANTS[0][0]

# ---------------------------------------------------------------------------
# Column names
# ---------------------------------------------------------------------------

# Attack Tree Edges sheet.
E_TREE = "Tree"
E_PARENT = "Parent ID"
E_CHILD = "Child ID"
E_ORDER = "Child Order"
EDGE_COLUMNS = [E_TREE, E_PARENT, E_CHILD, E_ORDER]

# Attack Leaf Risk Matrix sheet.
C_ID = "ID"
C_DESC = "Attack Leaf Description"
C_TYPE = "Attack Leaf Type"
C_TREES = "Attack Trees"
C_RISKCLASS = "Risk classes"
C_CONDTYPE = "Conditional Type"
C_VAL_FREQ = "Value | Frequency"
C_VAL_LOAI = "Value | Likelihood of Adverse Impact"
C_VAL_OL = "Value | Overall Likelihood"
C_VAL_IMPACT = "Value | Impact"
C_FEATURE = "Solution Feature"
C_CONFIDENCE = "[T] Solution Effect Confidence"

# ---------------------------------------------------------------------------
# Control status
#
# A condition leaf does not get an analyst-estimated likelihood. Its likelihood
# is read off its control status under each variant, which follows from the
# feature set rather than from judgement. This mapping is what makes the
# per-variant comparison definitional rather than estimated.
# ---------------------------------------------------------------------------

MEDIATION_STATUS_LIKELIHOOD = {
    "Unaddressed": 10,
    "Partially Addressed": 5,
    "Fully Addressed": 0,
}
MEDIATION_STATUS_ORDER = [
    "Unaddressed",
    "Partially Addressed",
    "Fully Addressed",
]
MEDIATION_STATUS_CONSTANT = "Constant"
MEDIATION_STATUS_NA = "N/A"

# ---------------------------------------------------------------------------
# NIST SP 800-30 Rev. 1 semi-quantitative scales
# ---------------------------------------------------------------------------

BANDS = [
    ("Very Low", 0),
    ("Low", 2),
    ("Moderate", 5),
    ("High", 8),
    ("Very High", 10),
]
BAND_NAME = {v: n for n, v in BANDS}
BAND_VALUE = {n: v for n, v in BANDS}
BAND_LADDER = [v for _, v in BANDS]

# Table G-5 -- overall likelihood, indexed [frequency][likelihood of adverse
# impact]. Frequency leaves use this to combine their two estimated bands.
TABLE_G5_OVERALL_LIKELIHOOD = {
    10: {0: 2, 2: 5, 5: 8, 8: 10, 10: 10},
    8: {0: 2, 2: 5, 5: 5, 8: 8, 10: 10},
    5: {0: 2, 2: 2, 5: 5, 8: 5, 10: 8},
    2: {0: 0, 2: 2, 5: 2, 8: 5, 10: 5},
    0: {0: 0, 2: 0, 5: 2, 8: 2, 10: 5},
}

# Table I-2 -- level of risk, indexed [overall likelihood][impact]. Every leaf
# resolves through this table, whatever its type.
TABLE_I2_LEVEL_OF_RISK = {
    10: {0: 0, 2: 2, 5: 5, 8: 8, 10: 10},
    8: {0: 0, 2: 2, 5: 5, 8: 8, 10: 10},
    5: {0: 0, 2: 2, 5: 5, 8: 5, 10: 8},
    2: {0: 0, 2: 2, 5: 2, 8: 2, 10: 5},
    0: {0: 0, 2: 0, 5: 0, 8: 2, 10: 2},
}

# ---------------------------------------------------------------------------
# Palette
# ---------------------------------------------------------------------------

SERIES = {
    "Baseline": "#2a78d6",
    "Observational": "#eb6834",
    "Mediated": "#1baf7a",
}

DIV_GOOD = "#81c784"   # a reduction against baseline
DIV_BAD = "#e57373"    # an increase against baseline
DIV_ZERO = "#9b9a94"   # no change

INK = "#0b0b0b"
INK_SOFT = "#52514e"
INK_MUTED = "#6e6d68"

MEDIATION_STATUS_FILL = {
    "Unaddressed": "#e57373",
    "Partially Addressed": "#ffd54f",
    "Fully Addressed": "#81c784",
}


# ---------------------------------------------------------------------------
# Scoring helpers
# ---------------------------------------------------------------------------

def normalize_canonical(header) -> str:
    """Reduce a column header to letters and digits for tolerant matching."""
    return re.sub(r"[^a-z0-9]", "", str(header or "").lower())


def assess_overall_likelihood(freq: int, loai: int) -> int:
    """Combine a frequency band and a likelihood-of-adverse-impact band.

    Implements NIST SP 800-30 Rev. 1 Table G-5.
    """
    return TABLE_G5_OVERALL_LIKELIHOOD[freq][loai]


def assess_risk(likelihood: int, impact: int) -> int:
    """Combine an overall likelihood band and an impact band into a risk value.

    Implements NIST SP 800-30 Rev. 1 Table I-2.
    """
    return TABLE_I2_LEVEL_OF_RISK[likelihood][impact]


def shift_band(value: int, steps: int) -> int:
    """Move a band value ``steps`` positions along the 0/2/5/8/10 ladder.

    Clamps at both ends, which is why the deterministic sweep in
    ``evaluate_sensitivity.py`` compresses at +/-2 rather than running away.
    """
    index = BAND_LADDER.index(value)
    clamped = max(0, min(len(BAND_LADDER) - 1, index + steps))
    return BAND_LADDER[clamped]


# ---------------------------------------------------------------------------
# Figure helpers
# ---------------------------------------------------------------------------

def apply_style() -> None:
    """Install the project-wide matplotlib style. Call once per script."""
    plt.style.use(PLOT_STYLE)
    plt.rcParams.update({
        "figure.dpi": DPI,
        "savefig.dpi": DPI,
        "savefig.bbox": "tight",
        "font.size": 9,
        "axes.titlesize": 12,
        "axes.titleweight": "bold",
        "axes.titlepad": 10,
        "axes.labelsize": 9.5,
        "axes.labelcolor": INK_SOFT,
        "axes.edgecolor": "#cfcec8",
        "axes.titlecolor": INK,
        "xtick.color": INK_SOFT,
        "ytick.color": INK_SOFT,
        "xtick.labelsize": 8.5,
        "ytick.labelsize": 8.5,
        "legend.fontsize": 8.5,
        "legend.frameon": False,
        "grid.color": "#ffffff",
        "grid.linewidth": 0.8,
        "lines.linewidth": 2.0,
        "lines.markersize": 8,
        "axes.prop_cycle": matplotlib.cycler(
            color=[SERIES["Baseline"], SERIES["Observational"],
                   SERIES["Mediated"]]
        ),
    })


def finish(fig, ax_or_axes, path: Path, note: str | None = None) -> Path:
    """Write ``fig`` to ``path`` as PNG and close it. Returns the path."""
    if note:
        fig.text(0.005, -(0.55 / fig.get_figheight()), note, ha="left",
                 va="top", fontsize=7.2, color=INK_MUTED, wrap=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(path)
    plt.close(fig)
    return path


# ---------------------------------------------------------------------------
# Workbook loading
# ---------------------------------------------------------------------------

def _load_sheet_rows(wb, sheet_name: str):
    """Return ``(header, body)`` for a worksheet, or ``(None, None)``.

    Prefers an Excel table range when the sheet defines one, so stray notes
    outside the table do not become phantom rows. Falls back to the used
    range when no table is defined.
    """
    if sheet_name not in wb.sheetnames:
        return None, None

    ws = wb[sheet_name]
    ref = None
    try:
        tables = list(ws.tables.items())
        if len(tables) == 1:
            ref = tables[0][1]
        elif tables:
            # Several tables: prefer one named after the sheet, else the
            # largest by area.
            key = re.sub(r"\W+", "", sheet_name).lower()
            match = [r for n, r in tables
                     if re.sub(r"\W+", "", n).lower() == key]
            if match:
                ref = match[0]
            else:
                def area(r):
                    c0, r0, c1, r1 = range_boundaries(r)
                    return (c1 - c0 + 1) * (r1 - r0 + 1)

                ref = max((r for _, r in tables), key=area)
    except Exception:
        ref = None

    cells = list(ws[ref]) if ref else list(ws.iter_rows())
    rows = [tuple(c.value for c in row) for row in cells]
    if not rows:
        return None, None

    header = [str(h).strip() if h is not None else "" for h in rows[0]]
    body = [r for r in rows[1:]
            if any(v is not None and str(v).strip() != "" for v in r)]
    return header, body


def _normalize_cell(v):
    """Strip a cell; map blanks and the literal 'N/A' to ``None``."""
    if v is None:
        return None
    if isinstance(v, str):
        v = v.strip()
        if v == "" or v.upper() == "N/A":
            return None
    return v


def _split_list(v) -> list[str]:
    """Split a comma-separated cell into stripped, non-empty parts."""
    if v is None:
        return []
    return [p.strip() for p in str(v).split(",") if p.strip()]


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

class Leaf:
    """One row of the Attack Leaf Risk Matrix.

    Two leaf kinds behave differently and the distinction drives the whole
    evaluation:

    * a *frequency* leaf carries analyst-estimated frequency and
      likelihood-of-adverse-impact bands and scores identically under every
      variant, because no software feature changes how often ordinary work
      happens; and
    * a *condition* leaf carries an analyst-estimated impact band and takes
      its likelihood from its per-variant control status.
    """

    __slots__ = ("id", "desc", "type", "trees", "risk_classes", "cond_type",
                 "freq", "loai", "ol", "impact", "feature", "confidence",
                 "status", "likelihood", "risk")

    def __init__(self, rec: dict):
        self.id = str(rec[C_ID]).strip()
        self.desc = str(rec.get(C_DESC) or "").strip()
        self.type = str(rec.get(C_TYPE) or "").strip()
        self.trees = _split_list(rec.get(C_TREES))
        self.risk_classes = _split_list(rec.get(C_RISKCLASS))
        self.cond_type = _normalize_cell(rec.get(C_CONDTYPE))
        self.freq = _normalize_cell(rec.get(C_VAL_FREQ))
        self.loai = _normalize_cell(rec.get(C_VAL_LOAI))
        self.ol = _normalize_cell(rec.get(C_VAL_OL))
        self.impact = _normalize_cell(rec.get(C_VAL_IMPACT))

        feat = _normalize_cell(rec.get(C_FEATURE))
        self.feature = None if feat in (None, "None") else str(feat).strip()
        self.confidence = _normalize_cell(rec.get(C_CONFIDENCE))

        # Per-variant status / likelihood / risk. A leaf absent from a variant
        # (AN-7's leaves under the baseline, for instance) holds None in all
        # three, which keeps it out of that variant's totals.
        self.status, self.likelihood, self.risk = {}, {}, {}
        for name, status_col, likelihood_col, risk_col in VARIANTS:
            st = rec.get(status_col)
            st = str(st).strip() if st is not None else None
            if st in (None, "", MEDIATION_STATUS_NA):
                self.status[name] = None
                self.likelihood[name] = None
                self.risk[name] = None
                continue
            self.status[name] = st
            self.likelihood[name] = _normalize_cell(rec.get(likelihood_col))
            self.risk[name] = _normalize_cell(rec.get(risk_col))

    @property
    def is_condition(self) -> bool:
        """True when this leaf is a condition leaf."""
        return self.type.lower().startswith("cond")

    @property
    def is_frequency(self) -> bool:
        """True when this leaf is a frequency leaf."""
        return self.type.lower().startswith("freq")

    def present(self, variant: str) -> bool:
        """True when this leaf is scored under ``variant``."""
        return self.risk.get(variant) is not None

    def short(self, width: int = 46) -> str:
        """Description truncated for use as an axis label."""
        return textwrap.shorten(self.desc, width=width, placeholder="...")

    def __repr__(self):
        return f"<Leaf {self.id} {self.type}>"


class Node:
    """One row of the Attack Tree Structure sheet (a root, gate or leaf)."""

    __slots__ = ("id", "node_type", "gate", "label")

    def __init__(self, rec: dict):
        self.id = str(rec["Node ID"]).strip()
        self.node_type = str(rec.get("Node Type") or "").strip()
        self.gate = _normalize_cell(rec.get("Gate Type"))
        self.label = str(rec.get("Label") or "").strip()

    @property
    def is_root(self) -> bool:
        """True when this node is a tree root."""
        return self.node_type.lower() == "root"

    @property
    def is_gate(self) -> bool:
        """True when this node is an interior gate."""
        return self.node_type.lower() == "gate"

    @property
    def is_leaf(self) -> bool:
        """True when this node is a leaf position."""
        return self.node_type.lower() == "leaf"

    def __repr__(self):
        return f"<Node {self.id} {self.node_type} {self.gate}>"


class Model:
    """The loaded Control Traceability Matrix: leaves, nodes and edges."""

    def __init__(self, workbook: Path = WORKBOOK):
        wb = openpyxl.load_workbook(workbook, data_only=True)
        self.workbook_path = workbook

        # --- leaves ---------------------------------------------------------
        hdr, body = _load_sheet_rows(wb, SHEET_LEAF)
        if hdr is None:
            raise SystemExit(
                f"worksheet '{SHEET_LEAF}' not found in {workbook}")
        self.leaves = [Leaf(dict(zip(hdr, r))) for r in body if r and r[0]]
        self.by_id = {lf.id: lf for lf in self.leaves}

        # --- nodes ----------------------------------------------------------
        hdr, body = _load_sheet_rows(wb, SHEET_TREE)
        if hdr is None:
            raise SystemExit(
                f"worksheet '{SHEET_TREE}' not found in {workbook}")
        self.nodes = [Node(dict(zip(hdr, r))) for r in body if r and r[0]]
        self.node_by_id = {n.id: n for n in self.nodes}
        self.roots = [n.id for n in self.nodes if n.is_root]

        # Trees are the declared roots plus anything a leaf references that
        # the structure sheet does not yet list.
        self.trees = list(self.roots)
        for lf in self.leaves:
            for t in lf.trees:
                if t not in self.trees:
                    self.trees.append(t)

        # --- edges ----------------------------------------------------------
        self.edges = []
        hdr, body = _load_sheet_rows(wb, SHEET_EDGES)
        if hdr is not None:
            cols = {normalize_canonical(h): i for i, h in enumerate(hdr)
                    if normalize_canonical(h)}
            need = {normalize_canonical(E_TREE): E_TREE,
                    normalize_canonical(E_PARENT): E_PARENT,
                    normalize_canonical(E_CHILD): E_CHILD}
            missing = [label for key, label in need.items() if key not in cols]
            if missing:
                raise SystemExit(
                    f"\nworksheet '{SHEET_EDGES}' is present but missing "
                    f"required column(s): {', '.join(missing)}\n\n"
                    f"  workbook: {workbook}\n"
                    f"  found headers: "
                    f"{', '.join(str(h) for h in hdr if h)}\n\n"
                    f"Expected: {' | '.join(EDGE_COLUMNS)}   "
                    f"({E_ORDER} is optional)\n"
                    "Matching ignores case, spaces, underscores and hyphens.\n"
                )

            ci_tree = cols[normalize_canonical(E_TREE)]
            ci_parent = cols[normalize_canonical(E_PARENT)]
            ci_child = cols[normalize_canonical(E_CHILD)]
            ci_order = cols.get(normalize_canonical(E_ORDER))

            for i, r in enumerate(body):
                tree = _normalize_cell(r[ci_tree])
                parent = _normalize_cell(r[ci_parent])
                child = _normalize_cell(r[ci_child])
                if not (tree and parent and child):
                    continue
                order = r[ci_order] if ci_order is not None else None
                self.edges.append({
                    "tree": str(tree).strip(),
                    "parent_id": str(parent).strip(),
                    "child_id": str(child).strip(),
                    "child_order": (order if isinstance(order, (int, float))
                                    else i),
                })

        # Adjacency keyed by (tree, parent) so a shared node can sit in more
        # than one tree with different children.
        self.children = {}
        for e in self.edges:
            self.children.setdefault((e["tree"], e["parent_id"]), []).append(e)
        for key in self.children:
            self.children[key].sort(key=lambda e: e["child_order"])

        self._check_cached_values()

    def _check_cached_values(self) -> None:
        """Fail loudly when the workbook's formula cache has been dropped."""
        if not self.leaves:
            raise SystemExit(
                f"no leaf rows parsed from '{SHEET_LEAF}' "
                f"in {self.workbook_path}")

        blank = [lf.id for lf in self.leaves if lf.impact is None]
        if len(blank) <= len(self.leaves) // 3:
            return

        raise SystemExit(
            f"\n{len(blank)} of {len(self.leaves)} leaves have no impact "
            f"value, and the per-variant risk columns are almost certainly "
            f"empty too.\n\n"
            f"  workbook: {self.workbook_path}\n\n"
            "The scoring columns are Excel formulas and this loader reads the "
            "cached result stored beside each one. That cache is dropped by "
            "any tool that saves the file without recalculating -- openpyxl "
            "does exactly this. The formulas survive; their values do not.\n\n"
            "To fix: open the workbook in Excel or LibreOffice, let it "
            "recalculate, and save. Never write to this workbook with "
            "openpyxl.\n"
        )

    # -- queries -------------------------------------------------------------

    @property
    def has_edges(self) -> bool:
        """True when the optional edge table was loaded."""
        return bool(self.edges)

    @property
    def variant_names(self) -> list[str]:
        """Variant display names, in report order."""
        return [v[0] for v in VARIANTS]

    def leaves_in(self, tree: str) -> list[Leaf]:
        """Leaves whose ``Attack Trees`` field names ``tree``."""
        return [lf for lf in self.leaves if tree in lf.trees]

    def common_leaves(self) -> list[Leaf]:
        """Leaves scored under every variant -- the like-for-like set.

        This is the only basis on which the three variants are directly
        comparable, and every headline reduction in the report is computed
        over it.
        """
        return [lf for lf in self.leaves
                if all(lf.present(v) for v in self.variant_names)]

    def variant_only_leaves(self, variant: str) -> list[Leaf]:
        """Leaves that exist under ``variant`` but not under the baseline.

        For the mediated variant this is AN-7: the risk the architecture
        introduces by becoming a dependency that can fail.
        """
        return [lf for lf in self.leaves
                if lf.present(variant) and not lf.present(BASELINE)]

    def total(self, variant: str, leaves=None) -> int:
        """Summed residual risk for ``variant`` over ``leaves``."""
        pool = self.leaves if leaves is None else leaves
        return sum(lf.risk[variant] for lf in pool if lf.present(variant))

    def tree_total(self, tree: str, variant: str) -> int:
        """Summed residual risk for ``variant`` over one tree's leaves.

        A leaf shared between two trees counts once in each, so tree totals
        deliberately do not sum to the grand total.
        """
        return sum(lf.risk[variant] for lf in self.leaves_in(tree)
                   if lf.present(variant))

    # -- gate propagation ----------------------------------------------------

    def propagate(self, tree: str, variant: str) -> dict[str, int | None]:
        """Resolve leaf values up to the root. Returns ``{node_id: value}``.

        OR gates take MAX (the easiest available path) and AND gates take MIN
        (the weakest necessary link), following the attack-tree semantics of
        Mauw and Oostdijk. Ordinal bands do not support probability
        arithmetic, so no other combination is defined over them.
        """
        if not self.has_edges:
            raise RuntimeError("no edge table loaded; cannot propagate")

        memo: dict[str, int | None] = {}

        def walk(node_id: str, seen: frozenset) -> int | None:
            if node_id in memo:
                return memo[node_id]
            if node_id in seen:
                raise SystemExit(f"cycle in tree {tree} at {node_id}")

            kids = self.children.get((tree, node_id), [])
            if not kids:
                # No children: this position is a leaf.
                lf = self.by_id.get(node_id)
                val = lf.risk[variant] if lf and lf.present(variant) else None
                memo[node_id] = val
                return val

            vals = [v for v in (walk(k["child_id"], seen | {node_id})
                                for k in kids) if v is not None]
            if not vals:
                memo[node_id] = None
                return None

            gate = "OR"
            if node_id in self.node_by_id:
                gate = (self.node_by_id[node_id].gate or "OR").upper()
            memo[node_id] = max(vals) if gate == "OR" else min(vals)
            return memo[node_id]

        walk(tree, frozenset())
        return memo

    def critical_child(self, tree: str,
                       variant: str) -> tuple[str, int] | None:
        """The root child that sets the root value.

        Under an OR root this is the easiest remaining path; under an AND root
        it is the weakest necessary link. Watching it move between variants
        shows whether a control closed the objective or merely redirected the
        adversary to another branch.
        """
        if not self.has_edges:
            return None

        vals = self.propagate(tree, variant)
        kids = self.children.get((tree, tree), [])
        scored = [(k["child_id"], vals.get(k["child_id"])) for k in kids]
        scored = [(c, v) for c, v in scored if v is not None]
        if not scored:
            return None

        gate = (self.node_by_id[tree].gate or "OR").upper()
        picker = max if gate == "OR" else min
        return picker(scored, key=lambda item: item[1])
