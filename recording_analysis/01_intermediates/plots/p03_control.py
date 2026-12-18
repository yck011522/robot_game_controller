"""p03_control: concurrency, lead and speed limiting (D1, E1, E7, F1).

D1  how many dials move at the same time (k = 0..6) for several speed thresholds, practice against free play.
E1  lead (dial angle minus robot angle) histogram per joint, free play.
E7  share of free-play time with |lead| above a threshold, per joint.
F1  histograms of the three speed-limit factors clamp_final, clamp_prox and clamp_path.

Run (repo root, conda env `game`; PY = C:\\Users\\yck01\\miniconda3\\envs\\game\\python.exe):
    PY recording_analysis\\01_intermediates\\plots\\p03_control.py
    PY recording_analysis\\01_intermediates\\plots\\p03_control.py --only E1,E7
"""
from __future__ import annotations

import argparse

import numpy as np

from play_sample import get_controller_sample, get_play_sample
from plot_common import PALETTE, PlotEnv, add_args


def plot_d1(env: PlotEnv) -> None:
    """D1: distribution of the number of simultaneously moving dials, and mean k against threshold."""
    df = env.apply_game_filter(get_play_sample(env), "D1")
    cols = [f"dialv_mean_dps_j{j}" for j in range(1, 7)]
    thrs = env.floats("thresholds", "active_dps")
    fig, axes = env.figure(12.5, 4.2, ncols=3)
    grid = np.geomspace(0.5, 200, 40)
    for ph, ls in (("practice", "--"), ("free", "-")):
        sub = np.abs(df[df.phase == ph][cols].to_numpy())
        if len(sub) == 0:
            continue
        axes[2].plot(grid, [(sub > t).sum(axis=1).mean() for t in grid], ls=ls, color=PALETTE[0], label=f"{ph}")
        ax = axes[0] if ph == "free" else axes[1]
        w = 0.8 / len(thrs)
        for i, t in enumerate(thrs):
            k = (sub > t).sum(axis=1)
            share = np.bincount(k, minlength=7) / len(k)
            ax.bar(np.arange(7) + (i - (len(thrs) - 1) / 2) * w, share, w, color=PALETTE[i], label=f"> {t:g} deg/s")
        ax.set(yscale="log", xlabel="dials moving at the same time (k)", ylabel="share of bins",
               title=f"D1  {ph} phase (n={len(sub)} bins)")
        ax.legend(fontsize=8)
    axes[2].set(xscale="log", xlabel="speed threshold (deg/s of the dial)", ylabel="mean number of moving dials",
                title="D1  Mean k against threshold")
    axes[2].legend(fontsize=8)
    env.save(fig, "D1_concurrency_k")


def plot_e1(env: PlotEnv) -> None:
    """E1: lead histogram for each joint (free play)."""
    df = env.apply_game_filter(get_play_sample(env), "E1")
    df = df[df.phase == "free"]
    xmax, nb = float(env.opt("plot.E1", "lead_xmax")), int(env.opt("plot.E1", "bins"))
    bins = np.linspace(-xmax, xmax, nb + 1)
    fig, axes = env.figure(12, 6.6, nrows=2, ncols=3, sharex=True, sharey=True)
    for j, ax in enumerate(axes.ravel(), start=1):
        v = df[f"lead_deg_j{j}"].to_numpy()
        v = v[np.isfinite(v)]
        ax.hist(np.clip(v, -xmax, xmax), bins=bins, color=PALETTE[j - 1])
        for t in env.floats("thresholds", "lead_deg"):
            ax.axvline(t, color="gray", ls="--", lw=0.7)
            ax.axvline(-t, color="gray", ls="--", lw=0.7)
        ax.set(yscale="log", title=f"j{j}   P95 |lead| = {np.percentile(np.abs(v), 95):.1f} deg   n={len(v)}")
        if j > 3:
            ax.set_xlabel("lead = dial angle - robot angle (deg)")
    fig.suptitle("E1  Lead per joint, free play (outer bins include larger values)")
    env.save(fig, "E1_lead_hist")


def plot_e7(env: PlotEnv) -> None:
    """E7: share of free-play time with |lead| above a threshold, per joint."""
    df = env.apply_game_filter(get_play_sample(env), "E7")
    df = df[df.phase == "free"]
    thr = np.linspace(0, float(env.opt("plot.E7", "thr_max")), 120)
    fig, ax = env.figure(7, 4.4)
    for j in range(1, 7):
        v = np.abs(df[f"lead_deg_j{j}"].to_numpy())
        v = v[np.isfinite(v)]
        ax.plot(thr, [(v > t).mean() for t in thr], color=PALETTE[j - 1], label=f"j{j}")
    for t in env.floats("thresholds", "lead_deg"):
        ax.axvline(t, color="gray", ls="--", lw=0.7)
    ax.set(yscale="log", xlabel="lead threshold (deg)", ylabel="share of free-play time with |lead| above it",
           title="E7  Time spent with a large lead")
    ax.legend(ncols=3, fontsize=8)
    env.save(fig, "E7_lead_share_vs_threshold")


def plot_f1(env: PlotEnv) -> None:
    """F1: histograms of clamp_final, clamp_prox and clamp_path (1.0 = no limiting)."""
    df = env.apply_game_filter(get_controller_sample(env), "F1")
    nb = int(env.opt("plot.F1", "bins"))
    bins = np.linspace(0, 1, nb + 1)
    lim = float(env.opt("thresholds", "limited_clamp"))
    fig, axes = env.figure(12.5, 4.2, ncols=3, sharey=True)
    for ax, col in zip(axes, ("clamp_final", "clamp_prox", "clamp_path")):
        for ph, color in (("free", PALETTE[0]), ("practice", PALETTE[1])):
            v = df[df.phase == ph][col].to_numpy()
            if len(v):
                ax.hist(v, bins=bins, histtype="step", lw=1.5, color=color, weights=np.full(len(v), 1 / len(v)),
                        label=f"{ph}: {np.mean(v < lim):.1%} below {lim:g}")
        ax.set(yscale="log", xlabel=col, title=f"F1  {col}")
        ax.legend(fontsize=8)
    axes[0].set_ylabel("share of controller rows")
    fig.suptitle(f"F1  Speed-limit factors in play (n={len(df)} sampled rows; collision in {df.in_collision.mean():.2%})")
    env.save(fig, "F1_clamp_hist")


def main() -> None:
    """Make the plots of this script (all, or those named by --only)."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    add_args(ap)
    env = PlotEnv(ap.parse_args())
    env.make_game_table()
    for pid, fn in (("D1", plot_d1), ("E1", plot_e1), ("E7", plot_e7), ("F1", plot_f1)):
        if env.wanted(pid):
            fn(env)


if __name__ == "__main__":
    main()
