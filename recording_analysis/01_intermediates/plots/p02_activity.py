"""p02_activity: how much the robot and the dials move (C1, C3, C6, C7).

C1  total robot travel per team-game (log x) and per-joint travel (ledger distance, whole recording).
C3  travel of side a against side b for each game (one-sided games lie near an axis).
C6  histogram of dial speed per joint, practice phase against free play (sampled 20 Hz bins).
C7  share of play time a dial moves faster than a threshold, as a function of the threshold.

Run (repo root, conda env `game`; PY = C:\\Users\\yck01\\miniconda3\\envs\\game\\python.exe):
    PY recording_analysis\\01_intermediates\\plots\\p02_activity.py
    PY recording_analysis\\01_intermediates\\plots\\p02_activity.py --only C6,C7
"""
from __future__ import annotations

import argparse

import numpy as np

from play_sample import get_play_sample
from plot_common import PALETTE, PlotEnv, add_args

JOINTS = [f"j{j}" for j in range(1, 7)]


def plot_c1(env: PlotEnv) -> None:
    """C1: histograms of total and per-joint robot travel per team-game."""
    filt = env.game_filter_sql("C1")
    cols = ", ".join(f"c.dist_ledger_rad_j{j}" for j in range(1, 7))
    total = " + ".join(f"c.dist_ledger_rad_j{j}" for j in range(1, 7))
    df = env.cached("C1", f"SELECT c.game_id, c.side, {total} AS total_rad, {cols} FROM catalog c "
                          f"JOIN g ON g.game_id = c.game_id WHERE c.dist_ledger_rad_j1 IS NOT NULL AND {filt}")
    lo, hi, nb = float(env.opt("plot.C1", "log_min")), float(env.opt("plot.C1", "log_max")), int(env.opt("plot.C1", "bins"))
    bins = np.geomspace(lo, hi, nb)
    fig, (a1, a2) = env.figure(11, 4.2, ncols=2)
    a1.hist(df.total_rad.clip(lower=lo), bins=bins, color=PALETTE[0])
    a1.set(xscale="log", xlabel="total travel of the 6 joints (rad, whole recording)", ylabel="team-games",
           title=f"C1a  Robot travel per team-game (n={len(df)})")
    for j in range(1, 7):
        a2.hist(df[f"dist_ledger_rad_j{j}"].clip(lower=lo), bins=bins, histtype="step", lw=1.4, color=PALETTE[j - 1], label=f"j{j}")
    a2.set(xscale="log", xlabel="travel of one joint (rad)", ylabel="team-games", title="C1b  Travel per joint")
    a2.legend(ncols=2, fontsize=8)
    env.save(fig, "C1_robot_travel_hist")


def plot_c3(env: PlotEnv) -> None:
    """C3: scatter of side-a travel against side-b travel for each game."""
    filt = env.game_filter_sql("C3")
    total = " + ".join(f"c.dist_ledger_rad_j{j}" for j in range(1, 7))
    df = env.cached("C3", f"SELECT c.game_id, c.side, {total} AS total_rad FROM catalog c JOIN g ON g.game_id = c.game_id "
                          f"WHERE c.dist_ledger_rad_j1 IS NOT NULL AND {filt}")
    p = df.pivot(index="game_id", columns="side", values="total_rad").reindex(columns=["a", "b"]).dropna()
    lo = 0.05
    fig, ax = env.figure(5.6, 5.6)
    rng = np.random.default_rng(1)
    jit = lambda s: s.clip(lower=lo) * np.exp(rng.normal(0, 0.03, len(s)))  # small jitter separates identical points
    ax.scatter(jit(p["a"]), jit(p["b"]), s=6, alpha=0.3, color=PALETTE[0], lw=0)
    ax.plot([lo, 3000], [lo, 3000], color="gray", lw=0.8)
    ax.set(xscale="log", yscale="log", xlim=(lo, 3000), ylim=(lo, 3000), xlabel="side a total travel (rad)",
           ylabel="side b total travel (rad)", title=f"C3  Travel of the two sides per game (n={len(p)})")
    env.save(fig, "C3_travel_a_vs_b")


def _free_abs_speed(env: PlotEnv, plot_id: str):
    """Return the filtered sample with absolute dial speeds (deg/s) of the 6 joints as a (N, 6) array per phase."""
    df = env.apply_game_filter(get_play_sample(env), plot_id)
    cols = [f"dialv_mean_dps_j{j}" for j in range(1, 7)]
    return {ph: np.abs(sub[cols].to_numpy()) for ph, sub in df.groupby("phase")}, len(df)


def plot_c6(env: PlotEnv) -> None:
    """C6: dial speed histograms per joint, one panel per phase."""
    speeds, n = _free_abs_speed(env, "C6")
    lo, hi, nb = (float(env.opt("plot.C6", "speed_log_min")), float(env.opt("plot.C6", "speed_log_max")),
                  int(env.opt("plot.C6", "bins")))
    bins = np.geomspace(lo, hi, nb)
    fig, axes = env.figure(11, 4.2, ncols=2, sharey=True)
    for ax, ph in zip(axes, ("practice", "free")):
        a = speeds.get(ph)
        if a is None:
            continue
        for j in range(6):
            v = a[:, j]
            below = np.mean(v < lo)
            ax.hist(v[v >= lo], bins=bins, histtype="step", lw=1.4, color=PALETTE[j], weights=np.full((v >= lo).sum(), 1 / len(v)),
                    label=f"j{j + 1} ({below:.0%} below {lo:g})")
        for t in env.floats("thresholds", "active_dps"):
            ax.axvline(t, color="gray", ls="--", lw=0.8)
        ax.set(xscale="log", yscale="log", xlabel="dial speed (deg/s of the dial, mean per 50 ms bin)",
               title=f"C6  {ph} phase (n={len(a)} bins)")
        ax.legend(fontsize=7)
    axes[0].set_ylabel("share of bins")
    env.save(fig, "C6_dial_speed_hist")


def plot_c7(env: PlotEnv) -> None:
    """C7: share of free-play time with dial speed above a threshold, per joint."""
    speeds, n = _free_abs_speed(env, "C7")
    thr = np.geomspace(0.1, 300, 60)
    fig, ax = env.figure(7, 4.4)
    a = speeds.get("free")
    for j in range(6):
        ax.plot(thr, [(a[:, j] > t).mean() for t in thr], color=PALETTE[j], label=f"j{j + 1}")
    for t in env.floats("thresholds", "active_dps"):
        ax.axvline(t, color="gray", ls="--", lw=0.8)
    ax.set(xscale="log", xlabel="speed threshold (deg/s of the dial)", ylabel="share of free-play time above threshold",
           title=f"C7  How often a dial moves faster than the threshold (n={len(a)} bins)")
    ax.legend(ncols=3, fontsize=8)
    env.save(fig, "C7_active_share_vs_threshold")


def main() -> None:
    """Make the plots of this script (all, or those named by --only)."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    add_args(ap)
    env = PlotEnv(ap.parse_args())
    env.make_game_table()
    for pid, fn in (("C1", plot_c1), ("C3", plot_c3), ("C6", plot_c6), ("C7", plot_c7)):
        if env.wanted(pid):
            fn(env)


if __name__ == "__main__":
    main()
