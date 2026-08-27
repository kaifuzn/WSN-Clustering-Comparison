# WSN Clustering Comparison

[![CI](https://github.com/kaifuzn/WSN-Clustering-Comparison/actions/workflows/ci.yml/badge.svg)](https://github.com/kaifuzn/WSN-Clustering-Comparison/actions/workflows/ci.yml)

[Русская версия](README.ru.md) · [Manuscript](paper/manuscript.docx) · [Full results](results/paper/report.md)

Research artifact for **“Comparative Analysis of K-Means, Fuzzy C-Means, and LEACH for Energy-Efficient Cluster-Head Selection in Wireless Sensor Networks.”** It provides a controlled, reproducible comparison of three cluster-head selection mechanisms under one first-order radio model:

- probabilistic LEACH with temporal cluster-head rotation;
- geometry-only K-Means with the physical node nearest each centroid selected as cluster head;
- geometry-only Fuzzy C-Means (FCM) with hardened memberships and the physical node nearest each fuzzy center selected as cluster head.

The published experiment covers 23 baseline and sensitivity configurations, 30 paired Monte Carlo replications per configuration, and 2,070 algorithm runs. Topology seeds are shared within each paired replication; algorithm-specific seeds are deterministic.

![Baseline lifetime comparison](results/paper/figures/fig_lifetime_metrics.png)

## Key baseline results

| Algorithm | FND, rounds | HND, rounds | LND, rounds | Energy / delivered packet, J | CH Jain fairness |
|---|---:|---:|---:|---:|---:|
| LEACH | **556.1** | 896.4 | 1,298.6 | 5.639×10⁻⁴ | **0.897** |
| K-Means | 75.3 | 1,044.1 | **2,036.7** | 4.895×10⁻⁴ | 0.845 |
| FCM | 74.3 | **1,064.0** | 2,008.0 | **4.890×10⁻⁴** | 0.853 |

LEACH best delays the first node death and distributes cluster-head duty most evenly. FCM yields the highest half-node lifetime and lowest mean energy per delivered packet. K-Means yields the longest last-node lifetime. Bootstrap confidence intervals, Friedman tests, paired Wilcoxon tests with Holm correction, and rank-biserial effect sizes are available in [the generated report](results/paper/report.md) and [statistics table](results/paper/statistics.csv).

## Reproduce the experiment

Python 3.10 or newer is recommended; the published artifacts were generated with Python 3.12.10. From the repository root:

```bash
python -m venv .venv

# Linux/macOS
source .venv/bin/activate

# Windows PowerShell
# .venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
python -m pip install -r requirements-lock.txt
```

Run the fast validation first:

```bash
python -m unittest discover -s tests -v
python wsn_full_experiments.py \
  --preset smoke \
  --scenarios S0 \
  --replications 1 \
  --max-rounds 50 \
  --no-pdf \
  --output results/generated/smoke
```

Reproduce all paper scenarios with 30 paired replications and up to 5,000 rounds:

```bash
python wsn_full_experiments.py \
  --preset paper \
  --jobs 4 \
  --output results/reproduced
```

On Windows PowerShell, enter the command on one line or replace each trailing `\` with a backtick. Parallel completion order does not affect the sorted CSV outputs or deterministic seeds; runtime measurements naturally depend on the machine and load.

To rebuild the DOCX manuscript from the checked-in paper results and figures:

```bash
python scripts/build_manuscript.py
```

## Experimental design

The baseline uses 100 nodes in a 100×100 m field, initial energy 0.5 J, target cluster-head fraction 0.05, a base station at (50, 150) m, 4,000-bit data packets, seed `20260825`, and a 5,000-round cap.

| Scenario | Factor | Levels |
|---|---|---|
| S0 | Baseline | One reference configuration |
| S1 | Node count at fixed area | 50, 100, 200, 500 |
| S2 | Square field side | 50, 100, 200, 300 m |
| S3 | Target CH fraction | 0.03, 0.05, 0.07, 0.10 |
| S4 | Base-station location | center, edge, outside |
| S5 | Initial node energy | 0.25, 0.5, 1.0 J |
| S6 | Density-preserving scale | 50, 100, 200, 400 nodes |

Reported metrics include FND/HND/LND, residual and consumed energy, delivered packets, energy per delivered packet, cluster-head assignment fairness (Jain index, CV, Gini), cluster-size CV, member-to-head distance, and end-to-end run time.

## Repository layout

```text
.
├── wsn_full_experiments.py     # simulation, statistics, plots, and report
├── requirements.txt            # compatible dependency ranges
├── requirements-lock.txt       # versions used for the published artifacts
├── tests/                       # deterministic core checks
├── scripts/build_manuscript.py # regenerate the DOCX manuscript
├── paper/                       # manuscript and editable skeleton
└── results/paper/               # published data, statistics, figures, and seeds
```

The most useful result files are:

- `config.json`: full simulation and radio configuration;
- `seeds.csv`: paired topology and algorithm seeds;
- `run_metrics.csv`: per-run lifetime, energy, fairness, and runtime metrics;
- `round_metrics.csv.gz`: baseline round-level survival and energy curves;
- `summary.csv`: mean, SD, median, IQR, and bootstrap 95% CI;
- `statistics.csv`: Friedman and paired Wilcoxon-Holm results with effect sizes;
- `figures/`: publication figures in PNG and PDF;
- `samples/`: baseline clustering snapshots in compressed NumPy format.

## Scope and limitations

- K-Means and FCM are intentionally geometry-only baselines; they do not use residual energy. Repeated selection of centroid-near nodes is therefore an expected mechanism, not an implementation error.
- Control/setup traffic, collisions, retransmissions, and MAC contention are not modeled. The comparison isolates data-plane clustering effects and is favorable to centralized K-Means/FCM.
- Runtime is end-to-end wall-clock time for a complete algorithm run, not an isolated clustering-kernel benchmark.
- The results support a phase-specific trade-off, not a universal winner. Small K-Means/FCM differences should not be extrapolated beyond the tested configurations.

## Citation and license

The manuscript still contains author, affiliation, ORCID, journal, and DOI placeholders. Until those metadata are finalized, cite the article title together with this repository URL and the exact commit used.

No software or data license has been selected yet. Public visibility alone does not grant reuse rights; add an explicit license before inviting third-party reuse or contributions.
