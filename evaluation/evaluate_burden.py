#!/usr/bin/env python3
"""Render the workflow-burden figures and the risk-burden comparison.

Usage::

    python3 evaluate_burden.py

No arguments. Paths, column names, thresholds and the data model live in
``core_burden.py``; plot style comes from ``core_risk.py``.

Reads ``input/Fabrication Workflow Burden.xlsx`` -- and, for the comparison
figure, ``input/Control Traceability Matrix.xlsx`` -- and writes PNG figures
to ``output/``:

=======================================  ==================================
figB01_burden_ratio_dot.png              elapsed time relative to baseline
figB02_bypass_pressure_bar.png           Bypass Pressure Ratio by workflow
figC01_risk_vs_burden_scatter.png        variant-level cost against benefit
=======================================  ==================================

SCOPE OF THE MEASUREMENT

Four directly observed measures, no task model and no predicted time.
Elapsed time is wall clock for the whole run and therefore includes
unattended equipment time where a workflow has any: W6 spends most of its
duration waiting for the printer to flash. Absolute durations are comparable
WITHIN a workflow across variants, which is what every ratio here rests on,
and not BETWEEN workflows of different character.

If the Control Traceability Matrix is missing or unreadable, the two burden
figures are still produced and the comparison figure is skipped.
"""

from __future__ import annotations

import matplotlib.pyplot as plt
import numpy as np

import core_burden as B
import core_risk as C
from core_burden import (BPR_HIGH, BPR_OK, BURDEN_HIGH, BURDEN_OK,
                         VERDICT_FILL, BurdenModel, verdict)
from core_risk import INK, INK_MUTED, INK_SOFT, OUTPUT_DIR, SERIES


# ---------------------------------------------------------------------------
# Burden figures
# ---------------------------------------------------------------------------

def fig_burden_ratio(m: BurdenModel):
    """figB01 -- elapsed time relative to baseline, against the thresholds.

    Shaded bands are the acceptance thresholds fixed before data collection:
    acceptable to 1.5x, marginal to 2.5x, high burden beyond. The vertical
    rule is parity with baseline.

    The observational variant should sit on that rule in every workflow. It
    imposes no workflow change by design, and the laboratory segmentation
    applies the baseline forward policy to it unchanged, so a departure would
    mean mediation had leaked into the observational build rather than that
    observing costs time. This figure is therefore a validity check on the
    observational series and a result on the mediated series.
    """
    workflows = [w for w in m.operator_workflows()
                 if m.ratio(w.id, "Mediated") is not None]
    if not workflows:
        return None

    fig, ax = plt.subplots(
        figsize=(9.0, max(3.6, 0.52 * len(workflows) + 2.0)))

    high = max(2.7, max(m.ratio(w.id, "Mediated")
                        for w in workflows) * 1.14)
    low = 0.6

    ax.axvspan(low, BURDEN_OK, color=VERDICT_FILL["Acceptable"], alpha=0.22,
               zorder=0, lw=0)
    ax.axvspan(BURDEN_OK, BURDEN_HIGH, color=VERDICT_FILL["Marginal"],
               alpha=0.22, zorder=0, lw=0)
    ax.axvspan(BURDEN_HIGH, high, color=VERDICT_FILL["High"], alpha=0.22,
               zorder=0, lw=0)
    ax.axvline(1.0, color=INK_SOFT, lw=1.2, zorder=4)

    # Connector between the two variant points, so the per-workflow spread
    # reads as one row rather than two unrelated dots.
    for i, w in enumerate(workflows):
        ratios = [m.ratio(w.id, v) for v in ("Observational", "Mediated")]
        ratios = [r for r in ratios if r is not None]
        if len(ratios) > 1:
            ax.plot([min(ratios), max(ratios)], [i, i], color="#bfbeb8",
                    lw=1.5, zorder=2, solid_capstyle="round")

    for variant in ("Observational", "Mediated"):
        points = [(m.ratio(w.id, variant), i)
                  for i, w in enumerate(workflows)
                  if m.ratio(w.id, variant) is not None]
        ax.scatter([p[0] for p in points], [p[1] for p in points], s=62,
                   color=SERIES[variant], label=variant, zorder=4,
                   edgecolors="#ffffff", linewidths=1.1)

    for i, w in enumerate(workflows):
        ratio = m.ratio(w.id, "Mediated")
        ax.text(ratio + (high - low) * 0.012, i, f"{ratio:.2f}x",
                va="center", fontsize=7.8, color=INK_SOFT)

    ax.set_yticks(np.arange(len(workflows)))
    ax.set_yticklabels([f"{w.id}: {w.name[:34]}" for w in workflows],
                       fontsize=8.2)
    ax.invert_yaxis()
    ax.set_xlim(low, high)
    ax.set_xlabel(
        "Total Elapsed Time Relative to Baseline (1.0 = no change)")
    ax.legend(loc="lower right", ncols=1)

    return C.finish(fig, ax, OUTPUT_DIR / "figB01_burden_ratio_dot.png")


def fig_bypass_pressure(m: BurdenModel):
    """figB02 -- Bypass Pressure Ratio against its thresholds.

    How much more time the sanctioned path costs than the quickest route
    available to an operator working around the control. Below the solid
    rule at 1.0 the sanctioned path is the *quicker* one, so there is no
    time incentive to bypass it.

    Read alongside bypass availability rather than alone: under the mediated
    ruleset the network bypass is denied, so the quickest remaining route is
    physical access to the equipment. Pressure and availability are different
    questions, and Degraded-Mode Operation exists to cover the gap.
    """
    rows = [(w, m.bpr(w.id)) for w in m.workflows
            if m.bpr(w.id) is not None]
    if not rows:
        return None

    fig, ax = plt.subplots(figsize=(8.4, 4.6))
    x = np.arange(len(rows))
    colours = [VERDICT_FILL[verdict(r, BPR_OK, BPR_HIGH)] for _w, r in rows]
    bars = ax.bar(x, [r for _w, r in rows], 0.5, color=colours,
                  edgecolor="none", zorder=3)

    for bar, (_w, ratio) in zip(bars, rows):
        ax.text(bar.get_x() + bar.get_width() / 2, ratio + 0.035,
                f"{ratio:.2f}x", ha="center", va="bottom", fontsize=8.4,
                color=INK_SOFT)

    ax.axhline(1.0, color=INK_SOFT, lw=1.2, zorder=4)
    ax.axhline(BPR_OK, color=VERDICT_FILL["Marginal"], lw=1.3, ls="--",
               zorder=4)

    ax.set_xticks(x)
    ax.set_xticklabels([w.id for w, _ in rows])
    ax.set_ylabel("BPR (Sanctioned Path / Least-Resistance Path)")
    ax.set_title("Bypass Pressure Ratio (BPR) by Workflow (Mediated Variant)")
    ax.set_ylim(0, max(max(r for _w, r in rows) * 1.25, BPR_OK * 1.2))

    return C.finish(fig, ax, OUTPUT_DIR / "figB02_bypass_pressure_bar.png")


# ---------------------------------------------------------------------------
# Risk-burden comparison -- needs both workbooks
# ---------------------------------------------------------------------------

def fig_risk_vs_burden(m: BurdenModel, risk):
    """figC01 -- risk reduction against workflow burden, by variant.

    Marker area grows with the risk the variant INTRODUCES, so a large marker
    has bought its reduction partly by creating new exposure.

    Benefit is measured on the common leaf set, the only like-for-like
    comparison. Cost is the median ratio across operator workflows, which
    weights every workflow equally; real execution frequencies differ, and
    weighting by them would change the picture. Read this as a template for
    the comparison rather than as a deployment decision.
    """
    common = risk.common_leaves()
    base = risk.total(C.BASELINE, common)

    points = []
    for variant in m.variant_names:
        burden = m.variant_median_ratio(variant) or 1.0
        reduction = 100.0 * (base - risk.total(variant, common)) / base
        introduced = risk.total(variant, risk.variant_only_leaves(variant))
        points.append((variant, burden, reduction, introduced))

    fig, ax = plt.subplots(figsize=(7.8, 5.6))
    for variant, burden, reduction, introduced in points:
        ax.scatter([burden], [reduction], s=150 + 7.0 * introduced,
                   color=SERIES[variant], zorder=4, edgecolors="#ffffff",
                   linewidths=1.4, label=variant)
        caption = f"{variant}\n{reduction:.1f}% at {burden:.2f}x"
        if introduced:
            caption += f"\n+{introduced:.0f} pts introduced"
        ax.annotate(caption, (burden, reduction), textcoords="offset points",
                    xytext=(14, -6), fontsize=8.2, color=INK_SOFT, va="top")

    ax.axvline(1.0, color=INK_SOFT, lw=1.1, zorder=2)
    ax.axhline(0.0, color=INK_SOFT, lw=1.1, zorder=2)

    high = max(2.8, max(p[1] for p in points) * 1.3)
    for edge, label, colour in ((BURDEN_OK, "marginal",
                                 VERDICT_FILL["Marginal"]),
                                (BURDEN_HIGH, "high burden",
                                 VERDICT_FILL["High"])):
        if edge < high:
            ax.axvline(edge, color=colour, lw=1.2, ls="--", zorder=2)
            ax.text(edge, -2.0, f" {label} ({edge:g}x)", fontsize=7.2,
                    color=INK_MUTED)

    ax.set_xlabel("Median Workflow Burden Relative to Baseline "
                  "(Elapsed Time, 1.0 = no change)")
    ax.set_ylabel(f"Risk Reduction Against Baseline, "
                  f"Common {len(common)} Leaf Set (%)")
    ax.set_xlim(0.85, high)
    ax.set_ylim(-6, max(p[2] for p in points) * 1.25)

    return C.finish(fig, ax,
                    OUTPUT_DIR / "figC01_risk_vs_burden_scatter.png")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    """Load both workbooks, render each figure, report what was written."""
    C.apply_style()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    model = BurdenModel()
    risk = B.load_risk_model()

    written = []
    for builder in (fig_burden_ratio, fig_bypass_pressure):
        path = builder(model)
        if path:
            written.append(path)

    if risk is not None:
        path = fig_risk_vs_burden(model, risk)
        if path:
            written.append(path)

    median = model.variant_median_ratio("Mediated")
    print(f"burden workbook : {model.workbook_path}")
    risk_label = risk.workbook_path if risk else "NOT LOADED -- skipped"
    print(f"risk workbook   : {risk_label}")
    print(f"output          : {OUTPUT_DIR}")
    print(f"trials          : {model.trial_count} across "
          f"{len(model.cells)} cells")
    print(f"median burden   : mediated {median:.2f}x against baseline "
          f"(elapsed time)")
    if model.carries_derived:
        print("WARNING         : the working-memory carries column is "
              "calculated, not observed, and is omitted")
    print()
    for path in written:
        print(f"  {path.name}")


if __name__ == "__main__":
    main()
