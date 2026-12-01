#!/usr/bin/env python3
"""Test how much of the risk evaluation survives estimation error.

Usage::

    python3 evaluate_sensitivity.py

No arguments. Simulation settings live in the CONFIG block below; paths, the
NIST scoring tables and the plot style live in ``core_risk.py``.

Reads ``input/Control Traceability Matrix.xlsx`` and writes PNG figures to
``output/``:

=======================================  ==================================
figS01_sensitivity_shift_line.png        deterministic band sweep
figS02_sensitivity_reduction.png         Monte Carlo reduction intervals
=======================================  ==================================

TWO PHASES, AND WHY BOTH

(1) *Deterministic band shift* -- every estimated band moves the same number
    of steps along the 0/2/5/8/10 ladder. This is the fully correlated case:
    all analyst error in the same direction at once.

(2) *Monte Carlo* -- each band is perturbed independently at random and the
    model is rescored across many trials. This is the fully independent
    case.

Real estimation error is correlated within an attack tree but not perfectly,
so it lies between the two. The phases bracket it rather than each
estimating it.

WHAT IS PERTURBED

Only analyst-estimated bands:

* frequency leaves -- the Frequency band and the Likelihood-of-Adverse-Impact
  band (which combine through Table G-5), plus the Impact band;
* condition leaves -- the Impact band only.

Condition-leaf likelihood is NOT perturbed. It is fixed by control status
rather than estimated, so moving it would perturb the definition of the
variants rather than the scoring judgement under test.
"""

from __future__ import annotations

import random

import matplotlib.pyplot as plt
import numpy as np

import core_risk as C
from core_risk import INK, INK_MUTED, INK_SOFT, OUTPUT_DIR, SERIES, Model


# ---------------------------------------------------------------------------
# CONFIG
# ---------------------------------------------------------------------------

# Deterministic sweep: steps along the band ladder, applied to every
# estimated band at once.
SHIFTS = [-2, -1, 0, 1, 2]

# Monte Carlo.
N_TRIALS = 10_000
SEED = 20261009

# Per-band step probability. Each estimated band moves one position down with
# probability P, one up with probability P, and stays put otherwise.
#
# P = 0.25 is the midpoint of the admissible range 0 <= P <= 0.5 and the
# least-committed symmetric choice available: as P approaches zero the model
# perturbs too little to test anything, while P = 0.5 forces every band to
# move. At P = 0.25 an average of half the candidates move per trial, with a
# per-candidate step variance of 2P, or 0.5.
P = 0.25
P_DOWN = min(P, 0.5)
P_SAME = max(1 - 2 * P, 0)
P_UP = min(P, 0.5)

# Percentile bounds reported as the sensitivity interval. These are
# sensitivity intervals, NOT confidence intervals: both phases perturb
# researcher judgement rather than sampling a population.
Q_LO, Q_HI = 5, 95


# ---------------------------------------------------------------------------
# Scoring under perturbation
# ---------------------------------------------------------------------------

def leaf_risk(leaf, variant, freq_d=0, loai_d=0, impact_d=0):
    """Rescore one leaf under one variant with its bands shifted.

    ``freq_d``, ``loai_d`` and ``impact_d`` are step offsets along the band
    ladder. A condition leaf ignores the first two, because its likelihood
    comes from control status rather than from an estimate.

    Returns ``None`` when the leaf is not scored under ``variant``.
    """
    if not leaf.present(variant):
        return None

    impact = C.shift_band(leaf.impact, impact_d)

    if leaf.is_frequency:
        freq = C.shift_band(leaf.freq, freq_d)
        loai = C.shift_band(leaf.loai, loai_d)
        likelihood = C.assess_overall_likelihood(freq, loai)
    else:
        likelihood = leaf.likelihood[variant]

    return C.assess_risk(likelihood, impact)


def total_shifted(m: Model, variant: str, steps: int, leaves=None) -> int:
    """Aggregate risk with every estimated band moved ``steps`` positions."""
    pool = leaves if leaves is not None else m.leaves
    total = 0
    for leaf in pool:
        value = leaf_risk(leaf, variant, freq_d=steps, loai_d=steps,
                          impact_d=steps)
        if value is not None:
            total += value
    return total


def monte_carlo(m: Model, rng: random.Random, leaves=None):
    """One Monte Carlo trial. Returns ``{variant: aggregate risk}``.

    Each leaf draws its own band offsets once, and all three variants are
    then rescored from that same draw. The comparison is therefore paired:
    no trial can favour one variant through draw luck.
    """
    pool = leaves if leaves is not None else m.leaves

    def draw():
        r = rng.random()
        if r < P_DOWN:
            return -1
        return 1 if r > P_DOWN + P_SAME else 0

    totals = {v: 0 for v in m.variant_names}
    for leaf in pool:
        freq_d, loai_d, impact_d = draw(), draw(), draw()
        for variant in m.variant_names:
            value = leaf_risk(leaf, variant, freq_d=freq_d, loai_d=loai_d,
                              impact_d=impact_d)
            if value is not None:
                totals[variant] += value
    return totals


# ---------------------------------------------------------------------------
# Acceptance checks
# ---------------------------------------------------------------------------

def ordering_flips(m: Model, totals_by_shift: dict[int, dict[str, int]]):
    """Variant pairs that reverse order anywhere in the shift range.

    The acceptance criterion for the deterministic phase is that this comes
    back empty: the ranking of the variants must survive a systematic one-
    or two-band estimation error in either direction.
    """
    names = m.variant_names
    flips = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            signs = []
            for shift in sorted(totals_by_shift):
                delta = totals_by_shift[shift][a] - totals_by_shift[shift][b]
                if delta != 0:
                    signs.append((shift, 1 if delta > 0 else -1))
            if len({sign for _, sign in signs}) > 1:
                flips.append((a, b, signs))
    return flips


def ties(m: Model, totals_by_shift: dict[int, dict[str, int]]):
    """Shifts at which two variants land on the same total.

    A tie is a loss of resolution from band clamping at the ends of the
    ladder, not a reversal, and is reported separately for that reason.
    """
    out = []
    names = m.variant_names
    for shift in sorted(totals_by_shift):
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                if totals_by_shift[shift][a] == totals_by_shift[shift][b]:
                    out.append((shift, a, b, totals_by_shift[shift][a]))
    return out


# ---------------------------------------------------------------------------
# Figures
# ---------------------------------------------------------------------------

def fig_shift_band(m: Model, common):
    """figS01 -- aggregate risk under a systematic band shift.

    Bands clamp at the ends of the ladder, so the curves compress at +/-2 as
    leaves pile up on Very High or Very Low. That compression is the scale's
    ceiling rather than a finding, which is why the +/-1 rows are the
    informative ones and +/-2 is a stress case.
    """
    fig, ax = plt.subplots(figsize=(8.6, 5.2))

    series = {v: [total_shifted(m, v, s, common) for s in SHIFTS]
              for v in m.variant_names}

    # Shade the spread between best and worst variant at each shift.
    low = [min(series[v][i] for v in m.variant_names)
           for i in range(len(SHIFTS))]
    high = [max(series[v][i] for v in m.variant_names)
            for i in range(len(SHIFTS))]
    ax.fill_between(SHIFTS, low, high, color=SERIES[C.BASELINE], alpha=0.07,
                    zorder=1, label="spread across variants")

    for variant in m.variant_names:
        ax.plot(SHIFTS, series[variant], marker="o", color=SERIES[variant],
                label=variant, zorder=3, markeredgecolor="#ffffff",
                markeredgewidth=1.0)
        ax.annotate(f"{series[variant][-1]}",
                    (SHIFTS[-1], series[variant][-1]),
                    textcoords="offset points", xytext=(8, 0), va="center",
                    fontsize=8.5, color=INK_SOFT)

    ax.axvline(0, color=INK_MUTED, lw=1.0, ls=":", zorder=2)
    ax.set_xticks(SHIFTS)
    ax.set_xticklabels(
        [f"{s:+d}" if s else "0\n(relative to scored values)"
         for s in SHIFTS])
    ax.set_xlabel("Systematic Band Shift to Every Estimated Band")
    ax.set_ylabel(
        f"Aggregate Leaf-Level Risk (Common {len(common)} Leaf Set)")
    ax.legend(loc="upper left")
    ax.set_xlim(SHIFTS[0] - 0.15, SHIFTS[-1] + 0.5)

    path = C.finish(fig, ax,
                    OUTPUT_DIR / "figS01_sensitivity_shift_line.png")
    # Hand the totals back so main() can run the acceptance checks without
    # recomputing the sweep.
    return path, {s: {v: series[v][i] for v in m.variant_names}
                  for i, s in enumerate(SHIFTS)}


def fig_reduction_distribution(m: Model, dist, common):
    """figS02 -- Monte Carlo distribution of the percentage risk reduction.

    This distributes the quantity the report actually claims. The ratio is
    computed per trial, so numerator and denominator move together, which is
    why a reduction is far better determined than either total on its own.

    Box is the interquartile range, the capped line the 5th-95th percentile,
    the diamond the as-scored value. The x-axis is scaled to the data: these
    intervals are only a few points wide and would be slivers on a fixed
    0-100 scale.
    """
    variants = [v for v in m.variant_names if v != C.BASELINE]
    fig, ax = plt.subplots(figsize=(8.4, 3.3))

    base = np.asarray(dist[C.BASELINE], dtype=float)
    safe_base = np.where(base == 0, np.nan, base)

    # First pass: find the overall span so the axis can be sized once.
    spans = []
    for variant in variants:
        values = np.asarray(dist[variant], dtype=float)
        reduction = 100.0 * (base - values) / safe_base
        spans += list(np.nanpercentile(reduction, [Q_LO, Q_HI]))

    for i, variant in enumerate(variants):
        values = np.asarray(dist[variant], dtype=float)
        reduction = 100.0 * (base - values) / safe_base
        lo, q1, med, q3, hi = np.percentile(reduction,
                                            [Q_LO, 25, 50, 75, Q_HI])
        colour = SERIES[variant]

        ax.plot([lo, hi], [i, i], color=colour, lw=2.0, zorder=3,
                solid_capstyle="butt")
        for edge in (lo, hi):  # end caps, so the interval reads as bounded
            ax.plot([edge, edge], [i - 0.11, i + 0.11], color=colour, lw=2.0,
                    zorder=3)
        ax.add_patch(plt.Rectangle((q1, i - 0.21), q3 - q1, 0.42,
                                   facecolor=colour, edgecolor="#ffffff",
                                   linewidth=1.4, zorder=4, alpha=0.9))
        ax.plot([med, med], [i - 0.21, i + 0.21], color="#ffffff", lw=2.0,
                zorder=5)

        as_scored = (100.0
                     * (m.total(C.BASELINE, common) - m.total(variant, common))
                     / m.total(C.BASELINE, common))
        ax.plot([as_scored], [i], marker="D", ms=7, color=INK, zorder=6,
                markeredgecolor="#ffffff", markeredgewidth=1.0)
        ax.text(hi + (max(spans) - min(spans)) * 0.035, i,
                f"{med:.1f}%   [{lo:.1f}, {hi:.1f}]", va="center",
                fontsize=8.6, color=INK_SOFT)

    ax.plot([], [], marker="D", ms=7, color=INK, ls="none", label="as scored")
    ax.set_yticks(np.arange(len(variants)))
    ax.set_yticklabels([f"{v}\nvs {C.BASELINE}" for v in variants])
    ax.set_xlabel("Per-Trial Risk Reduction against Baseline (%)")
    ax.legend(loc="upper right")

    pad = (max(spans) - min(spans)) * 0.10
    ax.set_xlim(max(0.0, min(spans) - pad), max(spans) + pad * 4.2)
    ax.set_ylim(len(variants) - 0.55, -0.55)

    return C.finish(fig, ax,
                    OUTPUT_DIR / "figS02_sensitivity_reduction.png")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    """Run both phases, render the figures, and print the acceptance checks."""
    C.apply_style()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    model = Model()
    common = model.common_leaves()

    # Monte Carlo phase. One draw per leaf per trial, shared across variants.
    rng = random.Random(SEED)
    dist = {v: [] for v in model.variant_names}
    for _ in range(N_TRIALS):
        totals = monte_carlo(model, rng, common)
        for variant in model.variant_names:
            dist[variant].append(totals[variant])

    shift_path, totals_by_shift = fig_shift_band(model, common)
    written = [shift_path,
               fig_reduction_distribution(model, dist, common)]

    print(f"workbook : {model.workbook_path}")
    print(f"output   : {OUTPUT_DIR}")
    print(f"trials   : {N_TRIALS:,} (seed {SEED}, P={P})   "
          f"common set: {len(common)} leaves")
    print()

    # Phase 1 acceptance check: the variant ordering must not reverse.
    flips = ordering_flips(model, totals_by_shift)
    if flips:
        print("ORDERING UNSTABLE -- a variant pair reverses within the "
              "shift range:")
        for a, b, _signs in flips:
            print(f"  {a} vs {b}")
    else:
        print(f"ordering stable across shifts "
              f"{SHIFTS[0]:+d} to {SHIFTS[-1]:+d}")

    for shift, a, b, value in ties(model, totals_by_shift):
        print(f"  tie at {shift:+d}: {a} = {b} = {value} "
              f"(band clamping, not a reversal)")
    print()

    # Phase 2: the reported sensitivity intervals.
    for variant in model.variant_names:
        values = np.asarray(dist[variant], dtype=float)
        lo, hi = np.percentile(values, [Q_LO, Q_HI])
        print(f"  {variant:<14} as scored "
              f"{model.total(variant, common):>4}   "
              f"p{Q_LO}-p{Q_HI} {lo:.0f}-{hi:.0f}")
    print()

    for path in written:
        print(f"  {path.name}")


if __name__ == "__main__":
    main()
