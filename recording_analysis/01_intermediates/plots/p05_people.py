"""p05_people: what the skeleton camera sees (I1, I2, I4). Input for the player-count classifier.

I1  share of camera frames by `people_count`, per side (play frames, not paused).
I2  carpet plot: mean `people_count` of every team-game against time since play start.
I4  number of distinct tracker ids against the largest `people_count`, per team-game.

The camera clock (Unix ms) is mapped to the game clock with offset 0 (see summary.md, open checks).

Run (repo root, conda env `game`; PY = C:\\Users\\yck01\\miniconda3\\envs\\game\\python.exe):
    PY recording_analysis\\01_intermediates\\plots\\p05_people.py
    PY recording_analysis\\01_intermediates\\plots\\p05_people.py --only I2
"""
from __future__ import annotations

import argparse

import numpy as np

from plot_common import BIN_NS, BIN_S, PALETTE, PlotEnv, add_args


PREP = [
    "CREATE OR REPLACE TEMP TABLE gt AS SELECT game_id, any_value(t0_ns) AS t0, "
    "min(bin_start) FILTER (WHERE stage = 'play') AS play_start_bin FROM state GROUP BY 1",
    f"CREATE OR REPLACE TEMP TABLE skf AS SELECT f.game_id, f.side, f.people_count, "
    f"CAST(floor((f.ts_unix_ms * 1000000.0 - gt.t0) / {BIN_NS}) AS BIGINT) AS bin, gt.play_start_bin "
    f"FROM skel_frames f JOIN gt USING (game_id)",
    f"CREATE OR REPLACE TEMP TABLE skd AS SELECT d.game_id, d.side, d.person_id, "
    f"CAST(floor((d.ts_unix_ms * 1000000.0 - gt.t0) / {BIN_NS}) AS BIGINT) AS bin "
    f"FROM skel_det d JOIN gt USING (game_id)",
]
IN_PLAY = "JOIN state s ON s.game_id = {a}.game_id AND {a}.bin >= s.bin_start AND {a}.bin < s.bin_end AND s.stage = 'play' AND NOT s.paused"


def plot_i1(env: PlotEnv) -> None:
    """I1: share of play frames per people_count value, one bar group per side."""
    sql = ("SELECT f.game_id, f.side, f.people_count, count(*) AS n FROM skf f " + IN_PLAY.format(a="f") +
           " GROUP BY 1, 2, 3")
    df = env.apply_game_filter(env.cached("I1", sql, prep=PREP), "I1")
    fig, ax = env.figure(7.5, 4.2)
    kmax = int(min(df.people_count.max(), 14))
    for i, side in enumerate(("a", "b")):
        sub = df[df.side == side].groupby("people_count").n.sum().reindex(range(kmax + 1), fill_value=0)
        ax.bar(np.arange(kmax + 1) + (i - 0.5) * 0.4, sub / sub.sum(), 0.4, color=PALETTE[i],
               label=f"side {side} (mean {np.average(sub.index, weights=sub.values):.2f}, {int(sub.sum()):,} frames)")
    ax.set(xlabel="people_count in the camera frame", ylabel="share of play frames", title="I1  People seen by each camera in play")
    ax.legend(fontsize=8)
    env.save(fig, "I1_people_count_hist")


def plot_i2(env: PlotEnv) -> None:
    """I2: carpet plot of mean people_count against time since play start, per side."""
    t0, t1, tb = (float(env.opt("plot.I2", k)) for k in ("t_min", "t_max", "tbin"))
    sql = (f"SELECT game_id, side, CAST(floor(((bin - play_start_bin) * {BIN_S}) / {tb}) AS INT) AS tb, avg(people_count) AS people "
           f"FROM skf WHERE play_start_bin IS NOT NULL AND (bin - play_start_bin) * {BIN_S} BETWEEN {t0} AND {t1} GROUP BY 1, 2, 3")
    df = env.apply_game_filter(env.cached("I2", sql, (t0, t1, tb), prep=PREP), "I2")
    fig, axes = env.figure(13, 9, ncols=2, sharey=False)
    ntb = int((t1 - t0) / tb)
    for ax, side in zip(axes, ("a", "b")):
        sub = df[df.side == side]
        games = sorted(sub.game_id.unique())
        if env.opt("plot.I2", "sort", "chronological") == "mean_people":  # order rows by their mean count
            games = list(sub.groupby("game_id").people.mean().sort_values().index)
        row = {g: i for i, g in enumerate(games)}
        m = np.full((len(games), ntb), np.nan)
        for r in sub.itertuples():
            j = r.tb - int(t0 // tb)
            if 0 <= j < ntb:
                m[row[r.game_id], j] = r.people
        im = ax.imshow(m, aspect="auto", cmap="viridis", vmin=0, vmax=8, extent=(t0, t1, len(games), 0), interpolation="nearest")
        ax.axvline(0, color="white", lw=0.6)
        ax.grid(False)
        ax.set(xlabel="time since play start (s)", title=f"I2  side {side}: {len(games)} team-games, oldest at top")
    axes[0].set_ylabel("team-game (chronological)")
    fig.colorbar(im, ax=axes, label="mean people_count in 5 s bin", shrink=0.6, location="right", pad=0.02, fraction=0.02)
    env.save(fig, "I2_people_carpet")


def plot_i4(env: PlotEnv) -> None:
    """I4: 2-D histogram of distinct tracker ids against the largest people_count per team-game."""
    sql = ("WITH a AS (SELECT f.game_id, f.side, max(f.people_count) AS max_people FROM skf f " + IN_PLAY.format(a="f") + " GROUP BY 1, 2), "
           "b AS (SELECT d.game_id, d.side, count(DISTINCT d.person_id) AS n_ids FROM skd d " + IN_PLAY.format(a="d") + " GROUP BY 1, 2) "
           "SELECT a.game_id, a.side, a.max_people, coalesce(b.n_ids, 0) AS n_ids FROM a LEFT JOIN b USING (game_id, side)")
    df = env.apply_game_filter(env.cached("I4", sql, prep=PREP), "I4")
    xm, ym = 14, 80
    h = np.zeros((ym + 1, xm + 1))
    for r in df.itertuples():
        h[min(r.n_ids, ym), min(r.max_people, xm)] += 1
    fig, ax = env.figure(7, 5.5)
    im = ax.imshow(h, origin="lower", aspect="auto", cmap="magma_r", norm=__import__("matplotlib.colors", fromlist=["LogNorm"]).LogNorm(vmin=1, vmax=h.max()))
    ax.grid(False)
    ax.set(xlabel="largest people_count in play frames", ylabel="distinct tracker ids in play",
           title=f"I4  Tracker id churn (n={len(df)} team-games)")
    fig.colorbar(im, label="team-games")
    ax.plot([0, xm], [0, xm], color="gray", lw=0.6)
    env.save(fig, "I4_track_ids_vs_people")


def main() -> None:
    """Make the plots of this script (all, or those named by --only)."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    add_args(ap)
    env = PlotEnv(ap.parse_args())
    env.make_game_table()
    for pid, fn in (("I1", plot_i1), ("I2", plot_i2), ("I4", plot_i4)):
        if env.wanted(pid):
            fn(env)


if __name__ == "__main__":
    main()
