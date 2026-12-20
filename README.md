# Favourites in US election markets: contrasting biases in general elections and primaries

Nikita Kirillov, Maastricht University

Replication code, cleaned datasets, and *Economics Letters* manuscript for the study of favourite--longshot calibration on Kalshi and Polymarket across US general elections and primaries.

- **Pre-registration (archived 29 October 2026, before the 2026 midterms):** [10.5281/zenodo.23776845](https://doi.org/10.5281/zenodo.23776845) (git tag `v1.0-preregistration`)
- **Raw election market pulls (`pull/data/`):** [10.5281/zenodo.23776979](https://doi.org/10.5281/zenodo.23776979)

---

## Headline results

For each contest, we fit the log-odds stretch parameter `b` by maximum likelihood:

$$\Pr(\text{favourite wins}) = \frac{p_f^b}{p_f^b + (1 - p_f)^b}$$

where $p_f$ is the favourite's normalized price just before polls close (excluding contests with $p_f > 0.95$). At $b = 1$, prices are calibrated; $b > 1$ indicates underconfidence (favourites win more often than priced); $b < 1$ indicates overconfidence (favourites lose more often than priced). All intervals are 95% percentile bootstrap intervals (2,000 resamples, seed `20261101`), resampling states for single general-election nights and election days when pooling primaries across dates.

### 1. Pre-registered 2026 midterm general elections (final run, 12 December 2026)

| Sample | Platform | Contests | States | Upsets (implied) | `b` | 95% CI | Pre-registered reading |
|---|---|---:|---:|---:|---:|---|---|
| 2024 baseline (5 Nov 2024) | Kalshi | 60 | 29 | 12 (16.1) | **1.97** | [1.27, 3.77] | Frozen benchmark |
| 2024 baseline (5 Nov 2024) | Polymarket | 35 | 26 | 3 (7.4) | **1.83** | [0.99, $\infty$) | Frozen benchmark |
| 2026 midterms (all eligible) | Kalshi | 204 | 37 | 43 (43.7) | **1.26** | [0.87, 2.18] | Inconclusive |
| 2026 midterms (all eligible) | Polymarket | 162 | 34 | 28 (33.5) | **1.50** | [1.08, 2.39] | Underconfidence persists |
| 2026 midterms (dual-listed) | Kalshi | 157 | 34 | 28 (33.5) | **1.51** | [1.06, 2.43] | Exploratory |
| 2026 midterms (dual-listed) | Polymarket | 157 | 34 | 28 (33.0) | **1.48** | [1.05, 2.38] | Exploratory |

### 2. US primaries extension (2024–2026, favourite vs. field)

| Sample | Platform | Contests | Upsets (implied) | `b` | 95% CI |
|---|---|---:|---:|---:|---|
| All US primaries | Kalshi | 319 | 83 (53.0) | **0.66** | [0.54, 0.81] |
| All US primaries | Polymarket | 141 | 39 (27.7) | **0.69** | [0.42, 1.02] |
| All US primaries (pooled) | Both | 460 | 122 (80.8) | **0.67** | [0.52, 0.84] |
| Discovery (2-candidate) | Kalshi | 78 | 31 (13.8) | **0.32** | [0.02, 0.69] |
| Discovery (2-candidate) | Polymarket | 23 | 6 (3.7) | **0.88** | [0.41, 1.66] |
| Held-out primaries | Kalshi | 241 | 52 (39.2) | **0.80** | [0.63, 1.02] |
| Held-out primaries | Polymarket | 123 | 33 (24.5) | **0.69** | [0.40, 1.09] |
| Held-out primaries (pooled) | Both | 364 | 85 (63.7) | **0.77** | [0.59, 0.99] |
| Volume > general-election median | Kalshi | 50 | 15 (11.0) | **0.62** | [0.26, 1.17] |
| Volume > general-election median | Polymarket | 49 | 16 (10.5) | **0.55** | [0.15, 1.10] |

*Note:* Polymarket retired its minute-by-minute price-history endpoint after the pre-registered study, so the primary extension uses last-trade prices within 24 hours; 18 of the 23 Polymarket discovery primaries pass those rules and enter the 141-contest sample ($18 + 123 = 141$).

---

## Repository structure (`main`)

```text
pull/                 API pull scripts for Kalshi and Polymarket (raw dumps on Zenodo)
cleaning/             Binary election filtering, rule decisions, and cleaned JSONs
calendar_and_prices/  Election calendar, price snapshots, and rule-application scripts
fit/                  Log-odds stretch estimator (stretch.py), pre-registered midterm
                      test (midterm_test.py), notebooks, results, and PDF figures
primaries/            Multi-candidate US primaries and party-contests pipeline,
                      primaries.ipynb, tables, and PDF figures
paper/economics_letters/
                      Economics Letters manuscript (main.tex, references.bib,
                      online_appendix.tex, highlights.txt, figures/*.pdf)
SHA256SUMS_v1.0_preregistration
                      SHA-256 manifest from the frozen pre-registration tag
```

### Branches and tags

- **`main`** (this branch): Clean, self-contained replication package and *Economics Letters* manuscript.
- **`dashboards-and-backtests`**: Interactive web dashboard (`dashboard-engine/`), trading backtest (`backtest/`), longer working-paper draft, preliminary 10 November 2026 midterm snapshot, PNG figure copies, and raw API response caches (`*.jsonl.gz`).
- **`v1.0-preregistration`** (git tag): Immutable pre-election snapshot archived on Zenodo before 3 November 2026.

---

## Reproducing the results

Install dependencies (Python 3.9+):

```bash
pip install -r requirements.txt
```

1. **Verify the pre-registered midterm test:**
   ```bash
   cd fit
   python3 midterm_test.py --self-test      # verifies frozen 2024 baseline numbers
   python3 midterm_test.py --stage final    # reproduces fit/results/midterm_test_final.*
   ```
2. **Reproduce general-election fits and midterm comparisons:**
   Execute `fit/kalshi_fit.ipynb`, `fit/polymarket_fit.ipynb`, and `fit/midterm_comparison.ipynb`.
3. **Reproduce the US primaries extension and robustness checks:**
   Execute `primaries/primaries.ipynb` (reads `primaries/party_calendar.csv`, `primaries/party_prices.csv`, `primaries/data/general_contests_volume.csv`, and `calendar_and_prices/contest_prices.csv`).
4. **Verify pre-registration SHA-256 hashes (before the 3 November 2026 vote):**
   ```bash
   git checkout v1.0-preregistration
   shasum -a 256 -c SHA256SUMS
   ```
   (Download `pull/data/` from [Zenodo 10.5281/zenodo.23776979](https://doi.org/10.5281/zenodo.23776979) to also verify the four raw pull files.)
