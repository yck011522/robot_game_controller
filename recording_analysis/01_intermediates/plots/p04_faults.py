"""p04_faults: protective stops (G1, G4, G7).

G1  fault duration: ECDF and histogram (log time axis).
G4  fault rate per 100 robot-minutes of active play: by profile (with 95% interval) and by week.
G7  the seconds before a fault start (median and inter-quartile band) against control windows taken
    from the same team-game: robot speed, robot acceleration peak, velocity jitter, dial speed, lead.

Run (repo root, conda env `game`; PY = C:\\Users\\yck01\\miniconda3\\envs\\game\\python.exe):
    PY recording_analysis\\01_intermediates\\plots\\p04_faults.py
    PY recording_analysis\\01_intermediates\\plots\\p04_faults.py --only G7
"""
from __future__ import annotations

import argparse

import numpy as np
import pandas as pd
from scipy.stats import chi2

from plot_common import BIN_S, PALETTE, PlotEnv, add_args



def plot_g1(env: PlotEnv) -> None:
    """G1: ECDF and histogram of fault durations."""
    df = env.cached("G1", "SELECT dur_s, stage_at_start FROM fault_events")
    lo, hi = float(env.opt("plot.G1", "xmin")), float(env.opt("plot.G1", "xmax"))
    fig, (a1, a2) = env.figure(11, 4.2, ncols=2)
    d = np.sort(df.dur_s.to_numpy())
    a1.plot(d, np.arange(1, len(d) + 1) / len(d), color=PALETTE[0])
    for q in (0.5, 0.9, 0.99):
        a1.axhline(q, color="gray", lw=0.6)
        a1.text(lo * 1.1, q + 0.005, f"{q:.0%} = {np.quantile(d, q):.1f} s", fontsize=7)
    a1.set(xscale="log", xlim=(lo, hi), xlabel="fault duration (s)", ylabel="share of faults",
           title=f"G1a  Fault duration ECDF (n={len(d)})")
    a2.hist(d.clip(lo, hi), bins=np.geomspace(lo, hi, 50), color=PALETTE[0])
    a2.set(xscale="log", xlabel="fault duration (s)", ylabel="faults", title="G1b  Fault duration histogram")
    env.save(fig, "G1_fault_duration")


def _poisson_ci(k: np.ndarray, exposure: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Exact 95% Poisson interval of the rate k/exposure."""
    lo = np.where(k > 0, chi2.ppf(0.025, 2 * np.maximum(k, 1)) / 2, 0.0)
    hi = chi2.ppf(0.975, 2 * (k + 1)) / 2
    return lo / exposure, hi / exposure


def plot_g4(env: PlotEnv) -> None:
    """G4: fault rate per 100 robot-minutes of active play, by profile and by week."""
    sql = """
        SELECT g.game_id, g.profile_name, g.date, g.play_active_s * ns.n_sides / 60.0 AS robot_min,
               coalesce(f.n, 0) AS n_faults
        FROM g
        JOIN (SELECT game_id, count(*) AS n_sides FROM catalog WHERE bytes_robot_actual IS NOT NULL GROUP BY 1) ns USING (game_id)
        LEFT JOIN (SELECT game_id, count(*) AS n FROM fault_events WHERE stage_at_start = 'play' GROUP BY 1) f USING (game_id)
        WHERE g.profile_name IS NOT NULL
    """
    df = env.cached("G4", sql)
    min_exp = float(env.opt("plot.G4", "min_exposure_min"))
    by = df.groupby("profile_name").agg(k=("n_faults", "sum"), exp=("robot_min", "sum"), games=("game_id", "size")).reset_index()
    by = by[by.exp >= min_exp]
    rate = by.k / by.exp * 100
    lo, hi = _poisson_ci(by.k.to_numpy(), by.exp.to_numpy())
    fig, (a1, a2) = env.figure(12, 4.4, ncols=2, gridspec_kw={"width_ratios": [1, 1.6]})
    x = np.arange(len(by))
    a1.bar(x, rate, color=PALETTE[: len(by)], yerr=[rate - lo * 100, hi * 100 - rate], capsize=3)
    a1.set_xticks(x, [f"{p}\n{int(k)} faults\n{e:.0f} min" for p, k, e in zip(by.profile_name, by.k, by.exp)], fontsize=7)
    a1.set(ylabel="faults per 100 robot-minutes of active play", title="G4a  Fault rate by profile (95% interval)")
    df["week"] = pd.to_datetime(df.date).dt.to_period("W").dt.start_time
    wk = df.groupby("week").agg(k=("n_faults", "sum"), exp=("robot_min", "sum")).reset_index()
    wk = wk[wk.exp >= 60]
    wl, wh = _poisson_ci(wk.k.to_numpy(), wk.exp.to_numpy())
    a2.errorbar(wk.week, wk.k / wk.exp * 100, yerr=[(wk.k / wk.exp - wl) * 100, (wh - wk.k / wk.exp) * 100],
                fmt="o-", color=PALETTE[0], ms=3, lw=1, capsize=2)
    top = a2.get_ylim()[1]
    for i, (p, sub) in enumerate(df.groupby("profile_name")):  # shade each profile's date span
        a2.axvspan(pd.to_datetime(sub.date).min(), pd.to_datetime(sub.date).max(), color=PALETTE[i % 8], alpha=0.08)
        a2.text(pd.to_datetime(sub.date).min(), top * 0.97, p, fontsize=6, va="top", rotation=0)
    a2.set(ylabel="faults per 100 robot-minutes", title="G4b  Fault rate by week (weeks with at least 60 robot-minutes)")
    fig.autofmt_xdate()
    env.save(fig, "G4_fault_rate")


def _grid_expr(env: PlotEnv) -> str:
    """SQL select list of the five per-bin features for a join of robot r and haptic h (NaN -> NULL)."""
    def g(tpl: str) -> str:
        parts = [f"(CASE WHEN isnan({tpl.format(j=j)}) THEN NULL ELSE {tpl.format(j=j)} END)" for j in range(1, 7)]
        return "greatest(" + ", ".join(parts) + ")"
    return (f"{g('abs(r.qd_dps_j{j})')} AS qd_max, {g('r.acc_peak_dps2_j{j}')} AS acc_max, "
            f"{g('r.qd_hf_rms_dps_j{j}')} AS hf_max, {g('abs(h.dialv_peak_dps_j{j})')} AS dialv_max, "
            f"{g('abs(h.dial_deg_j{j} - r.q_deg_j{j})')} AS lead_max")


def _controls(env: PlotEnv, ev: pd.DataFrame, pre_bins: int, post_bins: int) -> pd.DataFrame:
    """Draw random control anchors inside NOT-paused play segments of the same team-games as the faults.

    A control window [anchor - pre_bins, anchor + post_bins] must lie inside one non-paused play segment
    and end at least 1 s before that segment ends (so no fault is about to start).
    """
    per = int(env.opt("plot.G7", "controls_per_fault"))
    rng = np.random.default_rng(int(env.opt("plot.G7", "control_seed")))
    seg = env.con.execute("SELECT game_id, bin_start, bin_end FROM state WHERE stage = 'play' AND NOT paused").fetchdf()
    seg = {g: grp[["bin_start", "bin_end"]].to_numpy() for g, grp in seg.groupby("game_id")}
    rows = []
    for r in ev.itertuples():
        s = seg.get(r.game_id)
        if s is None:
            continue
        lo = s[:, 0] + pre_bins
        hi = s[:, 1] - post_bins - int(round(1 / BIN_S))
        ok = hi > lo
        if not ok.any():
            continue
        w = (hi - lo)[ok].astype(float)
        for _ in range(per):
            i = rng.choice(np.flatnonzero(ok), p=w / w.sum())
            rows.append((r.game_id, r.side, int(rng.integers(lo[i], hi[i])), r.event_idx))
    return pd.DataFrame(rows, columns=["game_id", "side", "anchor_bin", "event_idx"]).reset_index(names="win_id")


def plot_g7(env: PlotEnv) -> None:
    """G7: median and IQR of five features around fault starts and around matched control windows."""
    pre, post = float(env.opt("plot.G7", "pre_s")), float(env.opt("plot.G7", "post_s"))
    pre_b, post_b = int(round(pre / BIN_S)), int(round(post / BIN_S))
    ev = env.con.execute("SELECT game_id, side, event_idx, start_bin AS anchor_bin FROM fault_events "
                         "WHERE stage_at_start = 'play'").fetchdf().reset_index(names="win_id")
    ctl = _controls(env, ev, pre_b, post_b)
    env.con.register("ev_df", ev)
    env.con.register("ctl_df", ctl)
    feats = _grid_expr(env)

    def windows(tbl: str, tag: str) -> pd.DataFrame:
        sql = (f"SELECT w.win_id, (r.bin - w.anchor_bin) AS rel, {feats} FROM {tbl} w "
               f"JOIN robot r ON r.game_id = w.game_id AND r.side = w.side AND r.bin BETWEEN w.anchor_bin - {pre_b} AND w.anchor_bin + {post_b} "
               f"LEFT JOIN haptic h ON h.game_id = r.game_id AND h.side = r.side AND h.bin = r.bin")
        return env.cached(f"G7_{tag}", sql, (pre_b, post_b, len(ev), len(ctl), env.opt("plot.G7", "control_seed")))

    fa, co = windows("ev_df", "faults"), windows("ctl_df", "controls")
    names = {"qd_max": "max robot joint speed (deg/s)", "acc_max": "max robot acceleration peak (deg/s^2)",
             "hf_max": "max velocity jitter (RMS, deg/s)", "dialv_max": "max dial peak speed (deg/s of the dial)",
             "lead_max": "max |lead| over joints (deg)"}
    fig, axes = env.figure(12.5, 7, nrows=2, ncols=3, sharex=True)
    for ax, (col, label) in zip(axes.ravel(), names.items()):
        for df, color, lab in ((co, PALETTE[2], f"controls (n={co.win_id.nunique()})"), (fa, PALETTE[3], f"faults (n={fa.win_id.nunique()})")):
            q = df.groupby("rel")[col].quantile([0.25, 0.5, 0.75]).unstack()
            ax.plot(q.index * BIN_S, q[0.5], color=color, label=lab)
            ax.fill_between(q.index * BIN_S, q[0.25], q[0.75], color=color, alpha=0.2)
        ax.axvline(0, color="gray", lw=0.8)
        ax.set(ylabel=label, xlabel="time relative to fault start (s)")
        ax.legend(fontsize=7)
    axes.ravel()[-1].axis("off")
    fig.suptitle("G7  Median and inter-quartile band before faults against control windows of the same team-games")
    env.save(fig, "G7_fault_epochs")


def main() -> None:
    """Make the plots of this script (all, or those named by --only)."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    add_args(ap)
    env = PlotEnv(ap.parse_args())
    env.make_game_table()
    for pid, fn in (("G1", plot_g1), ("G4", plot_g4), ("G7", plot_g7)):
        if env.wanted(pid):
            fn(env)


if __name__ == "__main__":
    main()
