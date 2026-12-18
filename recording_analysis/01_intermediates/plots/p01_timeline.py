"""p01_timeline: game timeline and usage plots (B1, B2, K1).

B1  active play time per game (seconds of play stage that were not paused), stacked by profile.
B2  countdown seconds left when play ended, stacked by profile (0 = timer ran out, large = skipped).
K1  game starts by weekday and hour of day (local time).

Run (repo root, conda env `game`; PY = C:\\Users\\yck01\\miniconda3\\envs\\game\\python.exe):
    PY recording_analysis\\01_intermediates\\plots\\p01_timeline.py
    PY recording_analysis\\01_intermediates\\plots\\p01_timeline.py --only B1 --formats png,pdf
    PY recording_analysis\\01_intermediates\\plots\\p01_timeline.py --recompute     # refresh the cache
"""
from __future__ import annotations

import argparse

import numpy as np

from plot_common import PALETTE, PlotEnv, add_args


def plot_b1(env: PlotEnv) -> None:
    """B1: histogram of per-game active play seconds, stacked by profile."""
    filt = env.game_filter_sql("B1")
    df = env.cached("B1", f"SELECT game_id, profile_name, play_active_s, play_cd0_s FROM g WHERE play_cd0_s IS NOT NULL AND {filt}")
    xmax, bw = float(env.opt("plot.B1", "xmax")), float(env.opt("plot.B1", "binwidth"))
    bins = np.arange(0, xmax + bw, bw)
    fig, ax = env.figure()
    profiles = sorted(df.profile_name.fillna("(not in ledger)").unique())
    data = [df[df.profile_name.fillna("(not in ledger)") == p].play_active_s.clip(upper=xmax - 1e-6) for p in profiles]
    ax.hist(data, bins=bins, stacked=True, label=profiles, color=PALETTE[: len(profiles)])
    ax.set(xlabel="active play time per game (s, pauses excluded)", ylabel="games",
           title=f"B1  Active play time  (n={len(df)} games; last bin includes longer games)")
    if env.opt("plot.B1", "ylog", "false") == "true":
        ax.set_yscale("log")
    ax.legend(title="profile", fontsize=8)
    env.save(fig, "B1_play_active_hist")


def plot_b2(env: PlotEnv) -> None:
    """B2: histogram of the countdown left at the end of play."""
    filt = env.game_filter_sql("B2")
    df = env.cached("B2", f"SELECT profile_name, play_cd_end_s FROM g WHERE play_cd0_s IS NOT NULL AND {filt}")
    bw = float(env.opt("plot.B2", "binwidth"))
    bins = np.arange(0, df.play_cd_end_s.max() + bw, bw)
    fig, ax = env.figure()
    profiles = sorted(df.profile_name.fillna("(not in ledger)").unique())
    data = [df[df.profile_name.fillna("(not in ledger)") == p].play_cd_end_s for p in profiles]
    ax.hist(data, bins=bins, stacked=True, label=profiles, color=PALETTE[: len(profiles)])
    ax.set_yscale("log")
    ax.set(xlabel="countdown left when play ended (s)", ylabel="games (log scale)",
           title=f"B2  Time left at end of play  (n={len(df)})")
    ax.legend(title="profile", fontsize=8)
    env.save(fig, "B2_countdown_left_hist")


def plot_k1(env: PlotEnv) -> None:
    """K1: heatmap of game starts by weekday and local hour."""
    df = env.cached("K1", "SELECT weekday, CAST(floor(play_start_local_hour) AS INT) AS hour, count(*) AS n "
                          "FROM g WHERE weekday IS NOT NULL GROUP BY 1, 2")
    h0, h1 = int(env.opt("plot.K1", "hour_min")), int(env.opt("plot.K1", "hour_max"))
    grid = np.zeros((7, h1 - h0 + 1))
    for r in df.itertuples():
        if h0 <= r.hour <= h1:
            grid[int(r.weekday), r.hour - h0] = r.n
    fig, ax = env.figure(7.5, 3.6)
    im = ax.imshow(grid, aspect="auto", cmap="viridis")
    ax.set_yticks(range(7), ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"])
    ax.set_xticks(range(0, h1 - h0 + 1), [str(h) for h in range(h0, h1 + 1)])
    ax.grid(False)
    for (i, j), v in np.ndenumerate(grid):
        if v:
            ax.text(j, i, int(v), ha="center", va="center", color="white" if v < grid.max() * 0.6 else "black", fontsize=7)
    fig.colorbar(im, ax=ax, label="games started")
    ax.set(xlabel="hour of day (local)", title=f"K1  Game starts by weekday and hour (n={int(grid.sum())})")
    env.save(fig, "K1_weekday_hour_heatmap")


def main() -> None:
    """Make the plots of this script (all, or those named by --only)."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    add_args(ap)
    env = PlotEnv(ap.parse_args())
    env.make_game_table()
    for pid, fn in (("B1", plot_b1), ("B2", plot_b2), ("K1", plot_k1)):
        if env.wanted(pid):
            fn(env)


if __name__ == "__main__":
    main()
