"""p06_media_score: media availability and scores (A3, A4, H1).

A3  per week: share of team-games by number of working microphones (0..6) and with skeleton data.
A4  per week and microphone: share of team-games where that microphone delivered feature files.
H1  final score of each team-game from the ledger (the only recorded score), histogram.
    The recorded weight files cannot give a score (see ../../missing_weight_data.md).

Run (repo root, conda env `game`; PY = C:\\Users\\yck01\\miniconda3\\envs\\game\\python.exe):
    PY recording_analysis\\01_intermediates\\plots\\p06_media_score.py
    PY recording_analysis\\01_intermediates\\plots\\p06_media_score.py --only A3,A4
"""
from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

from plot_common import PALETTE, PlotEnv, add_args

MEDIA_START = "2026-08-17"  # first game with external media (external_media_index.csv)


def _weekly(env: PlotEnv, name: str, select: str) -> pd.DataFrame:
    """Run `select` over catalog rows from the first media date, adding a `week` start-date column."""
    df = env.cached(name, f"SELECT date, {select} FROM catalog WHERE folder_exists AND date >= '{MEDIA_START}'")
    df["week"] = pd.to_datetime(df.date).dt.to_period("W").dt.start_time
    return df


def plot_a3(env: PlotEnv) -> None:
    """A3: stacked share of team-games by working-microphone count, plus skeleton availability."""
    df = _weekly(env, "A3", "n_mics_ok, (bytes_skeleton_frames IS NOT NULL) AS has_skel")
    t = df.groupby(["week", "n_mics_ok"]).size().unstack(fill_value=0).reindex(columns=range(7), fill_value=0)
    share = t.div(t.sum(axis=1), axis=0)
    fig, ax = env.figure(9, 4.4)
    cmap = __import__("matplotlib").colormaps["viridis"]
    ax.stackplot(share.index, share.T.to_numpy(), labels=[f"{k} mics" for k in share.columns],
                 colors=[cmap(k / 6) for k in range(7)], alpha=0.9)
    sk = df.groupby("week").has_skel.mean()
    ax.plot(sk.index, sk, color="red", lw=1.6, label="skeleton data present")
    ax.set(ylabel="share of team-games", ylim=(0, 1), title=f"A3  Working microphones and skeleton by week (n={len(df)} team-games)")
    ax.legend(ncols=4, fontsize=7, loc="lower left")
    fig.autofmt_xdate()
    env.save(fig, "A3_media_availability")


def plot_a4(env: PlotEnv) -> None:
    """A4: heatmap of per-microphone availability by week, one panel per side."""
    mic = ", ".join(f"mic_ok_m{m}" for m in range(1, 7))
    df = _weekly(env, "A4", f"side, {mic}")
    fig, axes = env.figure(12, 4, ncols=2, sharey=True)
    for ax, side in zip(axes, ("a", "b")):
        sub = df[df.side == side]
        m = np.array([sub.groupby("week")[f"mic_ok_m{k}"].mean() for k in range(1, 7)])
        weeks = sorted(sub.week.unique())
        im = ax.imshow(m, aspect="auto", cmap="RdYlGn", vmin=0, vmax=1)
        ax.grid(False)
        ax.set_xticks(range(0, len(weeks), 2), [str(pd.Timestamp(w).date())[5:] for w in weeks[::2]], rotation=60, fontsize=7)
        ax.set_yticks(range(6), [f"mic {k}" for k in range(1, 7)])
        ax.set_title(f"A4  side {side}")
    fig.colorbar(im, ax=axes, label="share of team-games with the microphone", shrink=0.8)
    env.save(fig, "A4_mic_availability")


def plot_h1(env: PlotEnv) -> None:
    """H1: histogram of the ledger score per team-game (zero scores are counted in the title)."""
    sql = ("SELECT game_id, side, score_side_ledger AS score FROM catalog "
           "WHERE folder_exists AND score_side_ledger IS NOT NULL")
    df = env.apply_game_filter(env.cached("H1", sql), "H1")
    hi = float(env.opt("plot.H1", "log_max"))
    fig, ax = env.figure(7.5, 4.2)
    zero = (df.score < 1).mean()
    pos = df[df.score >= 1].score
    for i, side in enumerate(("a", "b")):
        ax.hist(pos[df.side == side].clip(upper=hi), bins=np.geomspace(1, hi, 50), histtype="step", lw=1.6, color=PALETTE[i], label=f"side {side}")
    ax.set(xscale="log", xlabel="final ledger score", ylabel="team-games",
           title=f"H1  Final score  ({zero:.0%} of team-games scored 0; n={len(df)})")
    ax.legend()
    env.save(fig, "H1_final_score_hist")


def main() -> None:
    """Make the plots of this script (all, or those named by --only)."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    add_args(ap)
    env = PlotEnv(ap.parse_args())
    env.make_game_table()
    for pid, fn in (("A3", plot_a3), ("A4", plot_a4), ("H1", plot_h1)):
        if env.wanted(pid):
            fn(env)


if __name__ == "__main__":
    main()
