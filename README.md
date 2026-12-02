# Securing Tactical Innovation

**A Fabrication-layer Cybersecurity Solution for U.S. Army Makerspaces.**

Brenden M. Shutt · Georgia Institute of Technology · Fall 2026

This repository holds everything needed to reproduce the evaluation reported
in the practicum final report: the prototype service, the laboratory
configuration, the scoring and analysis code, and the two workbooks the
results are computed from.

---

## Research Summary

Regular U.S. Army units at division echelon and below commonly operate makerspaces that
fabricate components installed on fielded systems, outside the tranditional acquisition
process. The information systems supporting these
facilities are defended to a recognizable baseline, but that baseline stops
at the fabrication layer. Three deficiencies persist:

1. Technical data moves without integrity verification or provenance.
2. Fabrication workflows produce no auditable activity record.
3. Identity and attribution resolve to a device rather than to an operator.

This research proposes a **conditional architecture** consisting of a locally hosted
service that mediates the technical data lifecycle and evaluates it against
two criteria across three network variants:

| Variant | Position of the service | Features |
|---|---|---|
| **Baseline** | N/A | Current Practice |
| **Observational** | Off-Path (polls and reports) | 5 (Detective & Forensic) |
| **Mediated** | On-path (sole sanctioned path) | 14 (Preventive, Detective, & Forensic) |

**Criterion 1: risk** is assessed analytically. A threat model of eight risk
classes and nine attack narratives is decomposed into four attack trees and
64 scored leaves, using the NIST SP 800-30 Rev. 1 semi-quantitative scales.

**Criterion 2: burden** is measured empirically. Nine workflows are timed in
a segmented laboratory network across 130 trials, using four directly
observed measures: total elapsed time, operator steps, context switches and
working-memory carries.

**Headline Results:** the mediated variant reduces residual risk across the
common 47-leaf set by **41.0%** and drives **three of the four** attack trees to
Very Low risk, at a median operator burden of **1.77×** the baseline while cutting
administrative review time by **88%** relative to the observational variant. The observational variant reduces risk
by **6.3%** at negligible operator cost and denies no attack path.

---

## Repository layout

```
├── evaluation/                  Analysis code and source data
│   ├── core_risk.py             Risk model, NIST scoring tables, plot style
│   ├── core_burden.py           Burden model and acceptance thresholds
│   ├── evaluate_risk.py         → figR01–figR04
│   ├── evaluate_burden.py       → figB01, figB02, figC01
│   ├── evaluate_sensitivity.py  → figS01, figS02
│   ├── input/                   The two source workbooks
│   └── lab/
│       └── segment_network_pi5.sh   Variant switching (runs on the Pi 5)
│
├── fabguard/                    The prototype mediating service
│   ├── config.py                All configuration (no CLI arguments)
│   ├── run.py                   Entry point
│   ├── adapters/                Equipment and repository adapters
│   ├── core/                    Database, event log, identity, scheduler
│   ├── features/                Detective features (polling collectors)
│   ├── services/                Preventive and availability features
│   ├── tools/                   Operator utilities and the self-test
│   ├── web/                     Flask portal and templates
│   └── README.md                Prototype architecture and feature notes
│
└── setup/                       One-time lab host provisioning
    ├── pi2_setup_nas.sh         Raspberry Pi 2 — Samba repository
    ├── pi5_setup_wifi_ap.sh     Raspberry Pi 5 — lab Wi-Fi access points
    ├── pi5_setup_wired_segment.sh  Raspberry Pi 5 — wired storage segment
    ├── pi5_mount_lab_store.sh   Raspberry Pi 5 — mount the Pi 2 share
    └── .env.example             Copy to .env and fill in
```

Every setup script names its target device in the filename. Nothing in
`setup/` runs on a workstation.

---

## Reproducing the Evaluation

This needs no hardware. The analysis reads the two
workbooks in `evaluation/input/` and writes PNG figures to
`evaluation/output/`.

### Requirements

Python 3.10 or later, plus:

```bash
pip install matplotlib numpy openpyxl
```

### Run

```bash
cd evaluation
python3 evaluate_risk.py          # risk scoring       → 4 figures
python3 evaluate_burden.py        # workflow burden    → 3 figures
python3 evaluate_sensitivity.py   # robustness         → 2 figures
```

The scripts take no arguments; everything is configured in `core_risk.py`,
`core_burden.py` and the CONFIG block of `evaluate_sensitivity.py`. They are
independent and may be run in any order. Each prints its totals so the
published figures can be checked against a fresh run:

```
leaves     : 64   
trees      : AN-1, AN-3, AN-5, AN-7
risk score : Baseline 315 | Observational 295 | Mediated 186 (common 47-leaf set)
```

`evaluate_sensitivity.py` runs 10,000 Monte Carlo trials under a fixed seed
(20261009) and takes a couple of seconds to complete. It also prints the acceptance check
for the deterministic phase: whether the variant ordering survives a
systematic band shift.

### Figures produced

| File | Shows |
|---|---|
| `figR01_aggregate_risk_bar.png` | Aggregate risk by variant, split frequency vs condition leaves |
| `figR02_tree_delta_bar.png` | Per-tree change in risk against baseline |
| `figR03_coverage_stacked_bar.png` | Condition-leaf control status counts by variant |
| `figR04_tree_propagation_bar.png` | Gate-propagated root value per tree |
| `figB01_burden_ratio_dot.png` | Elapsed time relative to baseline, against the thresholds |
| `figB02_bypass_pressure_bar.png` | Bypass Pressure Ratio by workflow |
| `figC01_risk_vs_burden_scatter.png` | Risk reduction against workflow burden |
| `figS01_sensitivity_shift_line.png` | Deterministic band sweep, −2 to +2 |
| `figS02_sensitivity_reduction.png` | Monte Carlo reduction intervals |

### ⚠ Editing the workbooks

The per-variant scoring columns in `Control Traceability Matrix.xlsx` are
Excel formulas, and the loader reads the **cached result** stored beside each
one. Any tool that saves the workbook without recalculating discards that
cache: **openpyxl does exactly this**. The formulas survive; their values do
not, and the scripts will refuse to run with an explanatory error.

Edit these workbooks in Excel or LibreOffice only. Never write to them with a
script.

---

## Running the prototype

`fabguard` is a Flask application. It runs on any host for a functional walk
through, and on the laboratory network core for the measured trials.

```bash
pip install -r fabguard/requirements.txt
python3 -m fabguard.run            # from the repository root
```

The portal listens on `0.0.0.0:8080`. On first start it seeds an operator
account from `BOOTSTRAP_USER` / `BOOTSTRAP_PASSWORD` in `fabguard/config.py`
and prints a warning; change both before any use beyond a local trial, and
replace `SECRET_KEY` in the same file.

All configuration lives in `fabguard/config.py` — printers, repository paths,
polling intervals, feature toggles. There are no command-line arguments.

Useful entry points:

```bash
python3 -m fabguard.tools.selftest          # end-to-end check against a simulated printer
python3 -m fabguard.tools.adduser           # add an account
python3 -m fabguard.tools.reset             # clear the database and event log
python3 -m fabguard.core.eventlog           # verify the append-only log's hash chain
```

Runtime state (SQLite database, event log, cached artifacts) is written to
`fabguard/data/` and is gitignored. See `fabguard/README.md` for the
architecture and the per-feature notes.

---

## Rebuilding the laboratory

Needed only to repeat the burden measurements. The laboratory is three
network segments (operator, fabrication and storage) on commodity hardware:

| Role | Device |
|---|---|
| Network core, monitoring host, application host | Raspberry Pi 5 |
| Storage segment (Samba repository) | Raspberry Pi 2 |
| Operator workstation | Any laptop |
| Fabrication segment | Prusa MK4 over PrusaLink |

1. Copy `setup/.env.example` to `setup/.env` and fill it in.
2. On the **Pi 2**: `sudo ./setup/pi2_setup_nas.sh`
3. On the **Pi 5**: `sudo ./setup/pi5_setup_wifi_ap.sh`, then
   `sudo ./setup/pi5_setup_wired_segment.sh`, then
   `sudo ./setup/pi5_mount_lab_store.sh`
4. On the **Pi 5**, verify the segment addressing once:
   `sudo ./evaluation/lab/segment_network_pi5.sh setup`

Then select a variant before each trial block:

```bash
sudo ./evaluation/lab/segment_network_pi5.sh baseline
sudo ./evaluation/lab/segment_network_pi5.sh observational
sudo ./evaluation/lab/segment_network_pi5.sh mediated
sudo ./evaluation/lab/segment_network_pi5.sh status      # show current state
sudo ./evaluation/lab/segment_network_pi5.sh teardown    # restore
```

Variant selection is applied as network policy rather than application
configuration: under `mediated`, direct workstation access to the repository
and the printers is denied, which is what makes the sanctioned path the only
path. The same script manages time-limited break-glass exceptions for
Degraded-Mode Operation.

**One divergence from a real deployment.** In this laboratory the routing,
monitoring and application functions share a single device. In a deployed
makerspace the network is centrally managed and the service would be an
ordinary host, with segmentation applied by the network team. The
architecture does not require the service to be the policy enforcement point, but it does require an enforcement point the facility can act on, or a
break-glass exception inherits enterprise support latency and defeats its own
purpose.

---

## Scope and data handling

All equipment is personally owned commercial off-the-shelf hardware. Nothing
in this repository is classified, controlled unclassified, or
site-identifying. The makerspace archetype is de-identified to role class and
organization type; no unit, installation or site is named.

The workbooks contain analyst-assigned ordinal risk bands and measured
workflow timings. They contain no operational technical data.

---

## Citation

Shutt, B. M. (2026). *Securing Tactical Innovation: A Fabrication-Layer
Cybersecurity Solution for Army Makerspaces.* Cybersecurity Practicum final
report, Georgia Institute of Technology.

## License

See [LICENSE](LICENSE).
