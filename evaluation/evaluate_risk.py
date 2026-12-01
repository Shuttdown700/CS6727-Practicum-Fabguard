#!/usr/bin/env python3
"""Render the risk-evaluation figures from the Control Traceability Matrix.

Usage::

    python3 evaluate_risk.py

No arguments. Input and output paths, the NIST scoring tables and the plot
style all live in ``core_risk.py``.

Reads ``input/Control Traceability Matrix.xlsx`` and writes PNG figures to
``output/``:

====================================  =====================================
figR01_aggregate_risk_bar.png         aggregate risk by variant, split by
                                      leaf type
figR02_tree_delta_bar.png             per-tree change against baseline
figR03_coverage_stacked_bar.png       condition-leaf control status counts
figR04_tree_propagation_bar.png       gate-propagated root values
====================================  =====================================

TWO SENSES OF "TREE-LEVEL RISK"

This script reports both, because they answer different questions and the
report relies on the difference between them:

*Aggregate* (figR02) sums leaf risk over the leaves whose ``Attack Trees``
field names that tree. It measures how much risk material the tree carries.
A leaf shared between two trees counts once in each, so tree totals
deliberately do not sum to the grand total.

*Propagated* (figR04) pushes MIN/MAX up through the AND/OR gates to the root.
It measures whether a complete attack path is still feasible. A tree can
retain substantial risk material and still propagate to zero, because one
effective control under an AND gate collapses the whole branch.

Propagation needs the optional ``Attack Tree Edges`` sheet (columns Tree /
Parent ID / Child ID / Child Order). Without it figR04 is skipped and the
other three figures are produced as normal.
"""

from __future__ import annotations

from collections import Counter

import matplotlib.pyplot as plt
import numpy as np

import core_risk as C
from core_risk import (DIV_BAD, DIV_GOOD, DIV_ZERO, INK_MUTED, INK_SOFT,
                       OUTPUT_DIR, SERIES, Model)


# ---------------------------------------------------------------------------
# Drawing helpers
# ---------------------------------------------------------------------------

def label_bars(ax, bars, fmt="{:.0f}", dy=0.6, fontsize=7.6,
               skip_zero=False):
    """Write the value above each bar.

    Two of the three series colours sit below a 3:1 contrast ratio against
    the ggplot panel, so the figures carry direct value labels rather than
    relying on colour alone to convey magnitude.
    """
    for bar in bars:
        height = bar.get_height()
        if skip_zero and height == 0:
            continue
        ax.text(bar.get_x() + bar.get_width() / 2, height + dy,
                fmt.format(height), ha="center", va="bottom",
                fontsize=fontsize, color=INK_SOFT)


def grouped_bars(ax, categories, series_values, width=0.26):
    """Draw one bar per variant within each category.

    Returns ``{variant: bar_container}`` so the caller can label them.
    """
    x = np.arange(len(categories))
    count = len(series_values)
    out = {}
    for i, (name, values) in enumerate(series_values.items()):
        offset = (i - (count - 1) / 2) * width
        out[name] = ax.bar(x + offset, values, width * 0.92, label=name,
                           color=SERIES[name], edgecolor="none", zorder=3)
    ax.set_xticks(x)
    ax.set_xticklabels(categories)
    return out


# ---------------------------------------------------------------------------
# Figures
# ---------------------------------------------------------------------------

def fig_aggregate(m: Model):
    """figR01 -- aggregate leaf-level risk by variant, split by leaf type.

    Splitting frequency from condition leaves is the point of this figure.
    Frequency risk is identical in all three columns by construction, so the
    entire variant effect lives in the condition leaves, and the frequency
    total is the share of baseline risk this architecture cannot reach.
    """
    common = m.common_leaves()
    freq = [lf for lf in common if lf.is_frequency]
    cond = [lf for lf in common if lf.is_condition]

    categories = [
        f"Frequency Leaves\n(n={len(freq)})",
        f"Condition Leaves\n(n={len(cond)})",
        f"Common Set\n(n={len(common)})",
    ]
    values = {v: [m.total(v, freq), m.total(v, cond), m.total(v, common)]
              for v in m.variant_names}

    fig, ax = plt.subplots(figsize=(8.2, 5.0))
    for container in grouped_bars(ax, categories, values).values():
        label_bars(ax, container, dy=3)

    ax.set_ylabel("Aggregate Leaf-Level Risk Score")
    ax.set_title(
        f"Aggregate Leaf-Level Risk by Variant "
        f"(Common {len(common)}-Leaf Set)")
    ax.legend(loc="upper left", ncols=3)
    ax.set_ylim(0, max(values[C.BASELINE]) * 1.18)

    return C.finish(fig, ax, OUTPUT_DIR / "figR01_aggregate_risk_bar.png")


def fig_tree_delta(m: Model):
    """figR02 -- per-tree change in aggregate risk against baseline.

    One diverging panel per solution variant. Green is a reduction, red an
    increase, grey no change. AN-7 increases under the mediated variant
    because the architecture introduces a service that can fail: a real cost
    of the design rather than an artefact of the scoring.
    """
    variants = [v for v in m.variant_names if v != C.BASELINE]
    trees = m.trees

    fig, axes = plt.subplots(1, len(variants), figsize=(10.4, 4.2),
                             sharex=True)
    if len(variants) == 1:
        axes = [axes]

    def present(tree, variant):
        """True when any leaf of ``tree`` is scored under ``variant``."""
        return any(lf.present(variant) for lf in m.leaves_in(tree))

    # One symmetric x-limit across both panels, so the panels are comparable.
    deltas = []
    for v in variants:
        deltas += [m.tree_total(t, v) - m.tree_total(t, C.BASELINE)
                   for t in trees
                   if present(t, v) or present(t, C.BASELINE)]
    limit = max(abs(min(deltas)), abs(max(deltas))) * 1.34 or 1

    for ax, variant in zip(axes, variants):
        y = np.arange(len(trees))
        for i, tree in enumerate(trees):
            # A tree absent under both variants is left blank rather than
            # drawn as a zero bar, which would assert "no effect" where the
            # honest statement is "the tree does not exist here".
            if not present(tree, variant) and not present(tree, C.BASELINE):
                continue

            delta = m.tree_total(tree, variant) - m.tree_total(tree,
                                                               C.BASELINE)
            colour = DIV_ZERO if delta == 0 else (
                DIV_GOOD if delta < 0 else DIV_BAD)
            ax.barh(i, delta, 0.6, color=colour, edgecolor="none", zorder=3)

            offset = limit * 0.025
            ax.text(delta + (offset if delta >= 0 else -offset), i,
                    f"{delta:+d}" if delta else "0", va="center",
                    ha="left" if delta >= 0 else "right",
                    fontsize=8, color=INK_SOFT)

        ax.set_yticks(y)
        ax.set_yticklabels(trees)
        ax.invert_yaxis()
        ax.axvline(0, color=INK_SOFT, lw=1.1, zorder=4)
        ax.set_xlim(-limit, limit)
        ax.set_title(f"{variant} vs. {C.BASELINE}", fontsize=10.5)
        ax.set_xlabel("Change in Aggregate Leaf-Level Risk")

    return C.finish(fig, axes, OUTPUT_DIR / "figR02_tree_delta_bar.png")


def fig_coverage(m: Model):
    """figR03 -- condition-leaf control status counts by variant.

    Counted over condition leaves only; frequency leaves carry no control
    status. Read beside figR01: the observational variant moves nine leaves
    to Partially Addressed for a far smaller change in score, and neither
    measure alone tells the whole story.
    """
    variants = m.variant_names
    counts = {
        v: Counter(lf.status[v] for lf in m.leaves
                   if lf.is_condition
                   and lf.status[v] in C.MEDIATION_STATUS_ORDER)
        for v in variants
    }

    fig, ax = plt.subplots(figsize=(7.6, 4.4))
    x = np.arange(len(variants))
    bottom = np.zeros(len(variants))

    for status in C.MEDIATION_STATUS_ORDER:
        values = np.array([counts[v].get(status, 0) for v in variants],
                          dtype=float)
        ax.bar(x, values, 0.54, bottom=bottom, label=status,
               color=C.MEDIATION_STATUS_FILL[status], edgecolor="#ffffff",
               linewidth=2.0, zorder=3)
        for xi, (value, base) in enumerate(zip(values, bottom)):
            if value > 0:
                ax.text(xi, base + value / 2, f"{int(value)}", ha="center",
                        va="center", fontsize=8.5,
                        color="#ffffff" if status == "Unaddressed" else C.INK)
        bottom += values

    ax.set_xticks(x)
    ax.set_xticklabels([f"{v}\n(n={int(sum(counts[v].values()))})"
                        for v in variants])
    ax.set_ylabel("Condition Leaves")
    ax.set_title("Condition-Leaf Control Coverage by Solution Variant")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.13), ncols=3)

    return C.finish(fig, ax, OUTPUT_DIR / "figR03_coverage_stacked_bar.png")


def fig_propagation(m: Model):
    """figR04 -- gate-propagated root value per tree and variant.

    OR gates take MAX (the easiest available path) and AND gates take MIN
    (the weakest necessary link); ordinal bands do not support probability
    arithmetic. One effective control under an AND gate collapses the whole
    branch, so root values fall quickly. Read this with figR01 and figR03,
    never alone.

    'N/A' marks a tree with nothing scored under that variant, which is not
    the same as a root value of zero.

    Returns ``None`` when the workbook has no edge table.
    """
    if not m.has_edges:
        return None

    trees = [t for t in m.trees if t in m.node_by_id]
    roots = {v: [m.propagate(t, v).get(t) for t in trees]
             for v in m.variant_names}

    fig, ax = plt.subplots(figsize=(8.6, 4.8))
    x = np.arange(len(trees))
    width = 0.26
    count = len(m.variant_names)
    absent = []

    for i, variant in enumerate(m.variant_names):
        offset = (i - (count - 1) / 2) * width
        for j, tree in enumerate(trees):
            value = roots[variant][j]
            if value is None:
                absent.append((tree, variant))
                continue
            # Label the series on its first drawn bar only.
            first = all(roots[variant][k] is None for k in range(j))
            ax.bar(x[j] + offset, value, width * 0.92, color=SERIES[variant],
                   zorder=3, label=variant if (j == 0 or first) else None)
            ax.text(x[j] + offset, value + 0.18, f"{value:.0f}", ha="center",
                    va="bottom", fontsize=7.6, color=INK_SOFT)

    for tree, variant in absent:
        j = trees.index(tree)
        i = m.variant_names.index(variant)
        offset = (i - (count - 1) / 2) * width
        ax.text(x[j] + offset, 0.18, "N/A", ha="center", va="bottom",
                fontsize=7.0, style="italic", color=INK_MUTED, rotation=90)

    ax.set_xticks(x)
    ax.set_xticklabels(trees)
    ax.set_ylabel("Gate-Propagated Tree-Level Risk")
    ax.legend(loc="upper right", ncols=3)
    ax.set_ylim(0, 11.6)
    ax.set_yticks(C.BAND_LADDER)

    return C.finish(fig, ax, OUTPUT_DIR / "figR04_tree_propagation_bar.png")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    """Load the matrix, render every figure, and report what was written."""
    C.apply_style()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    model = Model()

    written = []
    for builder in (fig_aggregate, fig_tree_delta, fig_coverage,
                    fig_propagation):
        path = builder(model)
        if path:
            written.append(path)

    common = model.common_leaves()
    print(f"workbook : {model.workbook_path}")
    print(f"output   : {OUTPUT_DIR}")
    print(f"leaves   : {len(model.leaves)}   "
          f"trees: {', '.join(model.trees)}")
    print("totals   : " + "   ".join(
        f"{v} {model.total(v, common)}" for v in model.variant_names)
        + f"   (common {len(common)}-leaf set)")
    if not model.has_edges:
        print("note     : no 'Attack Tree Edges' sheet -- "
              "propagated tree scores skipped")
    print()
    for path in written:
        print(f"  {path.name}")


if __name__ == "__main__":
    main()
