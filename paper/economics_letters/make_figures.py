"""Generate publication-quality vector PDFs for the Economics Letters manuscript.

Produces pure-white-background, print-width figures with readable typography
and zero embedded captions (captions belong in LaTeX):
  - figures/stretch_by_group.pdf  (Figure 1)
  - figures/calibration.pdf       (Figure 2)

Run from anywhere:
  python3 paper/economics_letters/make_figures.py
"""

import os
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
FIGURES = HERE / "figures"
FIGURES.mkdir(exist_ok=True)

# Resolve relative data paths used by fit/stretch.py
os.chdir(REPO / "primaries")
sys.path.insert(0, str(REPO / "fit"))
sys.path.insert(0, str(REPO / "primaries"))

import midterm_test  # noqa: E402
import party  # noqa: E402
import stretch  # noqa: E402

PLATFORMS = ["Kalshi", "Polymarket"]
MIDTERMS = "#1b9e77"   # crisp publication teal-green
PRIMARY = "#d95f02"    # crisp publication burnt orange
WHITE = "#ffffff"
INK = "#111111"
INK_2 = "#333333"
MUTED = "#666666"
GRID = "#e6e6e6"
SPINE = "#bbbbbb"

plt.rcParams.update({
    "figure.facecolor": WHITE,
    "axes.facecolor": WHITE,
    "savefig.facecolor": WHITE,
    "savefig.edgecolor": WHITE,
    "axes.edgecolor": SPINE,
    "axes.linewidth": 0.8,
    "axes.labelcolor": INK,
    "text.color": INK,
    "xtick.color": INK_2,
    "ytick.color": INK,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "font.family": "sans-serif",
    "font.sans-serif": ["DejaVu Sans", "Helvetica", "Arial"],
    "axes.titlesize": 10.5,
    "axes.titleweight": "bold",
    "axes.titlelocation": "left",
    "axes.labelsize": 9.5,
    "xtick.labelsize": 8.5,
    "ytick.labelsize": 8.8,
    "legend.fontsize": 8.0,
    "legend.frameon": True,
    "legend.facecolor": WHITE,
    "legend.edgecolor": "none",
    "legend.framealpha": 0.9,
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
    "text.parse_math": False,
})


def load_data():
    contests = party.contests()
    kept = contests[contests["included"]].reset_index(drop=True)
    us = kept[kept["group"] == "US primary"].reset_index(drop=True)

    paper = {}
    for p in PLATFORMS:
        d = stretch.load(p, us_only=False)
        paper[p] = d[d["election_key"] != midterm_test.TEST_DAY].reset_index(drop=True)

    paper_primaries = {
        (p, str(c))
        for p in PLATFORMS
        for c in paper[p].loc[paper[p]["kind"] == "Primary", "contest_id"]
    }
    us["held_out"] = [
        (p, str(c)) not in paper_primaries
        for p, c in zip(us["platform"], us["contest_id"])
    ]

    midterms = {
        p: midterm_test.night(
            p, midterm_test.TEST_DAY, midterm_test.TEST_SNAPSHOT, midterm_test.RUNOFF_STATES
        )[0]
        for p in PLATFORMS
    }
    return us, midterms


def make_figure1(us, midterms):
    """Figure 1: Stretch b by group (forest plot, Kalshi and Polymarket)."""
    rows = []
    for p in PLATFORMS:
        m = midterms[p].reset_index(drop=True)
        u = us[us["platform"] == p].reset_index(drop=True)
        u_init = u[~u["held_out"]].reset_index(drop=True)
        u_held = u[u["held_out"]].reset_index(drop=True)

        # Midterms: state-level bootstrap
        newton, stretch.fit = stretch.fit, party.fit
        try:
            m_lo, m_hi = stretch.interval(stretch.bootstrap(m, "state")["All"])
        finally:
            stretch.fit = newton
        rows.append({
            "platform": p,
            "label": "General elections, 2026 midterms",
            "contests": len(m),
            "upsets": int((1 - m["won"]).sum()),
            "implied": float((1 - m["price"]).sum()),
            "b": party.fit(m["log_odds"], m["won"]),
            "low": m_lo,
            "high": m_hi,
            "colour": MIDTERMS,
        })

        for label, part in (
            ("Primaries, initial 2-candidate sample", u_init),
            ("Primaries, all (favourite vs. field)", u),
            ("Primaries, held-out sample", u_held),
        ):
            r = party.summary(part, label)
            rows.append({
                "platform": p,
                "label": label,
                "contests": int(r["contests"]),
                "upsets": int(r["upsets"]),
                "implied": float(r["upsets implied"]),
                "b": float(r["b"]),
                "low": float(r["low"]),
                "high": float(r["high"]),
                "colour": PRIMARY,
            })

    df = pd.DataFrame(rows)

    fig, axes = plt.subplots(2, 1, figsize=(7.0, 4.35), sharex=True)
    xlim = (-0.08, 2.55)

    for idx, (ax, p) in enumerate(zip(axes, PLATFORMS)):
        sub = df[df["platform"] == p].reset_index(drop=True)
        n = len(sub)
        ax.axvline(1.0, color=MUTED, linewidth=1.0, linestyle=(0, (4, 3)), zorder=1)
        ax.grid(axis="x", color=GRID, linewidth=0.7, zorder=0)
        ax.set_axisbelow(True)
        ax.tick_params(axis="both", length=0)

        for y, (_, r) in zip(range(n - 1, -1, -1), sub.iterrows()):
            ax.plot(
                [r["low"], r["high"]], [y, y],
                color=r["colour"], linewidth=3.4, solid_capstyle="round", alpha=0.88, zorder=2
            )
            ax.scatter(
                [r["b"]], [y], s=46, color=r["colour"],
                edgecolor=WHITE, linewidth=1.4, zorder=3
            )
            txt = f"{r['b']:.2f}  ({r['contests']}; {r['upsets']} / {r['implied']:.1f})"
            ax.text(
                xlim[1] + 0.08, y, txt,
                va="center", ha="left", fontsize=8.3, color=INK_2,
                clip_on=False,
            )

        ax.set_yticks(range(n))
        ax.set_yticklabels(sub["label"][::-1], fontsize=8.8)
        ax.set_xlim(*xlim)
        ax.set_xticks([0.0, 0.5, 1.0, 1.5, 2.0, 2.5])
        ax.set_ylim(-0.55, n - 0.45)
        ax.set_title(f"{p}", pad=7, fontsize=10.5, fontweight="bold", loc="left")

        if idx == 0:
            ax.text(
                xlim[1] + 0.08, n - 0.28, "b  (N; upsets / implied)",
                va="bottom", ha="left", fontsize=8.0, color=MUTED, style="italic",
                clip_on=False,
            )
            ax.text(
                1.0, n - 0.28, "b = 1",
                va="bottom", ha="center", fontsize=8.0, color=MUTED,
                clip_on=False,
            )

    axes[1].set_xlabel("Log-odds stretch b (with 95% bootstrap interval)", labelpad=6)
    fig.subplots_adjust(left=0.38, right=0.74, top=0.90, bottom=0.13, hspace=0.40)

    out_pdf = FIGURES / "stretch_by_group.pdf"
    fig.savefig(out_pdf, bbox_inches="tight", pad_inches=0.06)
    plt.close(fig)
    print(f"Wrote {out_pdf}")
    print(df[["platform", "label", "contests", "upsets", "implied", "b", "low", "high"]].to_string(index=False))


def make_figure2(us, midterms):
    """Figure 2: Calibration curves and empirical win rates by price band."""
    bands = [0.5, 0.6, 0.7, 0.8, 0.9, 0.95]
    curve_x = np.linspace(0.5, 0.95, 200)

    fig, axes = plt.subplots(1, 2, figsize=(7.0, 3.65), sharey=True)

    for ax, p in zip(axes, PLATFORMS):
        sets = [
            ("2026 midterms", midterms[p], MIDTERMS),
            ("US primaries", us[us["platform"] == p], PRIMARY),
        ]
        ax.grid(axis="both", color=GRID, linewidth=0.7, zorder=0)
        ax.set_axisbelow(True)
        ax.tick_params(axis="both", length=2.5, color=SPINE)

        # Diagonal reference line (labelled in legend to avoid mid-plot collisions)
        ax.plot(
            [0.5, 0.95], [0.5, 0.95],
            color=MUTED, linewidth=1.1, linestyle=(0, (4, 3)), zorder=1,
            label="Calibrated (b = 1)",
        )

        for k, (name, d, colour) in enumerate(sets):
            t = (
                d.groupby(pd.cut(d["price"], bands).rename("band"), observed=True)
                .agg(n=("won", "size"), wins=("won", "sum"), price=("price", "mean"))
                .reset_index()
            )
            t = t[t["n"] >= 3].reset_index(drop=True)
            low, high = stretch.wilson(t["wins"].to_numpy(), t["n"].to_numpy())
            share = t["wins"] / t["n"]
            # Slight horizontal offset so general (left) and primary (right) intervals stay distinct
            x = t["price"].to_numpy() + (k - 0.5) * 0.012

            ax.vlines(x, low, high, color=colour, linewidth=1.2, alpha=0.45, zorder=2)
            ax.scatter(x, share, s=22, color=colour, edgecolor=WHITE, linewidth=0.5, alpha=0.9, zorder=3)

            for idx_b, (xi, lo, hi, n_val) in enumerate(zip(x, low, high, t["n"])):
                if k == 0:
                    # General elections: place all green counts cleanly above upper Wilson end
                    # (and above the fitted green curve on Kalshi (0.6, 0.7] so green stays separated from orange)
                    if p == "Kalshi" and idx_b == 1:
                        y_txt = 0.725
                        va = "bottom"
                    else:
                        y_txt = min(hi + 0.026, 1.025)
                        va = "bottom"
                else:
                    # Primaries: place count below lower Wilson end
                    y_txt = lo - 0.022
                    va = "top"
                ax.text(
                    xi, y_txt, f"{int(n_val)}",
                    ha="center", va=va, fontsize=7.6, color=colour, fontweight="medium",
                    zorder=5,
                    bbox=dict(boxstyle="round,pad=0.08", facecolor=WHITE, edgecolor="none", alpha=0.88),
                )

            b = party.fit(d["log_odds"], d["won"])
            ax.plot(
                curve_x, stretch.stretch(curve_x, b),
                color=colour, linewidth=2.2, zorder=4,
                label=f"{name}: b = {b:.2f} (N = {len(d)})",
            )

        ax.set_title(f"{p}", pad=7, fontsize=10.5, fontweight="bold", loc="left")
        ax.set_xlabel("Favourite's price (share of field)", labelpad=5)
        ax.set_xlim(0.48, 0.975)
        ax.set_xticks([0.5, 0.6, 0.7, 0.8, 0.9])
        ax.set_ylim(-0.085, 1.09)
        ax.set_yticks([0.0, 0.2, 0.4, 0.6, 0.8, 1.0])
        ax.legend(loc="lower right", handlelength=1.6, borderpad=0.35, labelspacing=0.32)

    axes[0].set_ylabel("Share of favourites that won", labelpad=5)
    fig.tight_layout(w_pad=1.6)

    out_pdf = FIGURES / "calibration.pdf"
    fig.savefig(out_pdf, bbox_inches="tight", pad_inches=0.06)
    plt.close(fig)
    print(f"Wrote {out_pdf}")


if __name__ == "__main__":
    us_df, midterms_map = load_data()
    make_figure1(us_df, midterms_map)
    make_figure2(us_df, midterms_map)
