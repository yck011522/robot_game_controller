"""Tier 2: defined exploratory relationships, faults, scores and temporal game runs.

Run from the repository root in PowerShell using the existing game environment:
    & C:\\Users\\yck01\\miniconda3\\envs\\game\\python.exe recording_analysis\\01_intermediates\\plots\\p08_relationships.py
    & C:\\Users\\yck01\\miniconda3\\envs\\game\\python.exe recording_analysis\\01_intermediates\\plots\\p08_relationships.py --only D7,H7,H8
    & C:\\Users\\yck01\\miniconda3\\envs\\game\\python.exe recording_analysis\\01_intermediates\\plots\\p08_relationships.py --only K2,K3,K4,K5 --formats png,pdf
    & C:\\Users\\yck01\\miniconda3\\envs\\game\\python.exe recording_analysis\\01_intermediates\\plots\\p08_relationships.py --only D2,E3,F2 --recompute

Definitions are recorded in dev.md. Temporal runs are proximity groups, not
identified player groups. No learning effect or causal profile effect is inferred.
Scores come only from the ledger. Missing sensor values remain missing.
"""
from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

from p07_quality_timing import activity
from play_sample import get_controller_sample, get_play_sample
from plot_common import PALETTE, PlotEnv, add_args


def teams(env: PlotEnv) -> pd.DataFrame:
    """Called by travel/score/fault plots; return ledger metrics and observed robot coverage."""
    total = "+".join(f"c.dist_ledger_rad_j{joint}" for joint in range(1, 7))  # whole-recording travel in radians
    sql = f"""SELECT c.game_id,c.side,c.profile_name,c.score_side_ledger AS score,
        {','.join(f'c.dist_ledger_rad_j{joint}' for joint in range(1, 7))},{total} AS travel,
        g.play_active_s,g.play_paused_s,g.play_cd0_s,coalesce(f.n_faults,0) AS n_faults,
        f.first_fault_s,coalesce(f.fault_s,0) AS fault_s,
        coalesce(m.robot_ok,false) AS robot_ok FROM catalog c JOIN g USING(game_id)
        LEFT JOIN (SELECT game_id,side,count(*) AS n_faults,sum(dur_s) AS fault_s,
        min(play_elapsed_s) AS first_fault_s FROM fault_events WHERE stage_at_start='play'
        GROUP BY 1,2) f USING(game_id,side)
        LEFT JOIN (SELECT game_id,side,status IN ('built','skipped') AND n_rows>0 AS robot_ok
        FROM plot_manifest WHERE dataset='robot_20hz') m USING(game_id,side)
        WHERE c.folder_exists"""  # absence of events is zero only when robot coverage exists
    return env.cached("C9_G2_H7_teams", sql)


def scatter(env: PlotEnv, pid: str, df: pd.DataFrame, x: str, y: str,
            xlabel: str, ylabel: str, stem: str) -> None:
    """Called by relationship plots; draw all finite observations with true zeros visible."""
    df = df[np.isfinite(df[x]) & np.isfinite(df[y])]  # remove only missing/nonfinite pairs
    fig, ax = env.figure(7.5, 5)  # compact pooled figure
    ax.scatter(df[x], df[y], s=6, alpha=0.22, color=PALETTE[0], linewidths=0)
    ax.set(xlabel=xlabel, ylabel=ylabel, title=f"{pid}  n={len(df):,}; descriptive association")
    if env.opt(f"plot.{pid}", "xscale", "linear") == "symlog":
        ax.set_xscale("symlog", linthresh=float(env.opt(f"plot.{pid}", "linthresh", "1")))
    if env.opt(f"plot.{pid}", "yscale", "linear") == "symlog":
        ax.set_yscale("symlog", linthresh=float(env.opt(f"plot.{pid}", "linthresh", "1")))
    ax.set_xlim(left=0)
    ax.set_ylim(bottom=0)
    if y == "score":
        ax.text(0.03, 0.96, f"zero ledger scores: {(df.score == 0).sum():,} ({(df.score == 0).mean():.1%})",
                transform=ax.transAxes, va="top", fontsize=8)
    env.save(fig, stem)


def plot_c9(env: PlotEnv) -> None:
    """Called by main; show each joint's share of a team's whole-recording travel."""
    df = env.apply_game_filter(teams(env), "C9")  # preliminary filter only
    df = df[df.travel > 0]  # zero total travel has no defined composition
    fig, ax = env.figure(8, 4.5)  # overlay six normalized distributions
    for joint in range(1, 7):  # one recorded path per dial/joint
        ax.hist(df[f"dist_ledger_rad_j{joint}"] / df.travel, bins=np.linspace(0, 1, int(env.opt("plot.C9", "bins")) + 1),
                histtype="step", label=f"j{joint}", color=PALETTE[joint - 1])
    ax.set(xlabel="joint travel / total travel (whole recording)", ylabel="team-games",
           title=f"C9  Joint contributions to travel (n={len(df):,}, zero totals excluded)")
    ax.legend(ncols=3)
    env.save(fig, "C9_joint_travel_share")


def plot_d2(env: PlotEnv) -> None:
    """Called by main; show pairwise simultaneous dial activity in sampled free-play bins."""
    df = env.apply_game_filter(get_play_sample(env), "D2")  # shared reproducible sampled bins
    speeds = df.loc[df.phase == "free", [f"dialv_mean_dps_j{joint}" for joint in range(1, 7)]].to_numpy()  # dial-space speeds
    speeds = speeds[np.isfinite(speeds).all(axis=1)]  # unknown bins cannot count as inactivity
    thresholds = env.floats("thresholds", "active_dps")  # candidate moving-dial definitions
    fig, axes = env.figure(4.8 * len(thresholds), 4.8, ncols=len(thresholds), squeeze=False)  # space for individual colorbars
    for ax, threshold in zip(axes.ravel(), thresholds):  # joint probability, not person identity
        active = (np.abs(speeds) > threshold).astype(float)  # floating dtype avoids integer/bool matrix overflow
        probability = active.T @ active / len(active) if len(active) else np.full((6, 6), np.nan)  # diagonal is marginal activity
        image = ax.imshow(probability, vmin=0, vmax=1, cmap="viridis")  # common color scale
        ax.grid(False)
        ax.set_xticks(range(6), [f"j{joint}" for joint in range(1, 7)])
        ax.set_yticks(range(6), [f"j{joint}" for joint in range(1, 7)])
        ax.set_title(f"D2  >{threshold:g} dial deg/s\nn={len(active):,} free-play bins", fontsize=9)
        fig.colorbar(image, ax=ax, label="share of valid bins", shrink=0.8)  # individual colorbar participates in tight_layout
        for row in range(6):  # annotate percentages for comparison at low activity
            for column in range(6):
                ax.text(column, row, f"{probability[row, column]:.0%}", ha="center", va="center", fontsize=7,
                        color="white" if probability[row, column] < 0.5 else "black")
    env.save(fig, "D2_pairwise_dial_activity")


def plot_d7(env: PlotEnv) -> None:
    """Called by main; compare exact active-play mean concurrency with final ledger score."""
    df = activity(env).merge(teams(env)[["game_id", "side", "score"]], on=["game_id", "side"], validate="one_to_one")  # per-team aggregate
    df = env.apply_game_filter(df, "D7")  # applies chosen preliminary filters after aggregation
    thresholds = env.floats("thresholds", "active_dps")  # no single activity threshold is finalized
    fig, axes = env.figure(4.5 * len(thresholds), 4.5, ncols=len(thresholds), squeeze=False)  # sensitivity panels
    for index, (ax, threshold) in enumerate(zip(axes.ravel(), thresholds)):  # same team may appear in each panel
        sub = df.dropna(subset=[f"mean_k_{index}", "score"])  # exclude missing bins and ledger scores
        ax.scatter(sub[f"mean_k_{index}"], sub.score, s=5, alpha=0.2, color=PALETTE[0])
        ax.set_yscale("symlog", linthresh=1)
        ax.set(xlim=(0, 6), ylim=(0, None), xlabel="mean moving-dial count during active play",
               ylabel="final ledger score", title=f"D7  >{threshold:g} dial deg/s; n={len(sub):,}\nzero scores={(sub.score == 0).mean():.1%}")
    env.save(fig, "D7_concurrency_ledger_score")


def plot_e3(env: PlotEnv) -> None:
    """Called by main; show speed/absolute-lead density per joint in sampled free play."""
    df = env.apply_game_filter(get_play_sample(env), "E3")  # shared sample; no new full-resolution join
    df = df[df.phase == "free"]  # practice follows a different control sequence
    bins = int(env.opt("plot.E3", "bins"))  # two-dimensional display resolution
    fig, axes = env.figure(12, 7, ncols=3, nrows=2)  # six independently labelled joints
    for joint, ax in enumerate(axes.ravel(), 1):  # preserve per-joint relationships
        speed = np.abs(df[f"dialv_mean_dps_j{joint}"].to_numpy())  # hand speed in dial degrees/s
        lead = np.abs(df[f"lead_deg_j{joint}"].to_numpy())  # robot-space degrees
        valid = np.isfinite(speed) & np.isfinite(lead)  # missing robot positions stay excluded
        image = ax.hexbin(np.log10(1 + speed[valid]), np.log10(1 + lead[valid]), gridsize=bins, bins="log", mincnt=1, cmap="viridis")  # log1p retains zeros
        ax.set(xlabel="log10(1 + dial speed [deg/s])", ylabel="log10(1 + |lead| [deg])", title=f"E3  j{joint}; n={valid.sum():,}")
        fig.colorbar(image, ax=ax, label="sampled bins")
    env.save(fig, "E3_dial_speed_lead")


def plot_f2(env: PlotEnv) -> None:
    """Called by main; cross-tabulate path and proximity limiting in sampled controller rows."""
    df = env.apply_game_filter(get_controller_sample(env), "F2")  # native-rate sample, not a duration-weighted metric
    threshold = float(env.opt("thresholds", "limited_clamp"))  # candidate limiter definition
    fig, axes = env.figure(10, 4.5, ncols=2)  # separate practice and free play
    for ax, phase in zip(axes, ("practice", "free")):  # compare control phases without joining audio/skeleton
        sub = df[df.phase == phase].dropna(subset=["clamp_path", "clamp_prox"])  # missing factors are not unbounded
        states = (sub.clamp_path < threshold).astype(int) + 2 * (sub.clamp_prox < threshold).astype(int)  # 0 none,1 path,2 prox,3 both
        counts = np.bincount(states, minlength=4)  # all four combinations, including absent ones
        ax.bar(range(4), counts / max(len(sub), 1), color=PALETTE[:4])
        ax.set_xticks(range(4), ["neither", "path only", "proximity only", "both"], rotation=20)
        ax.set(ylabel="share of sampled controller rows", title=f"F2  {phase}; n={len(sub):,}; clamp < {threshold:g}")
    env.save(fig, "F2_limiter_overlap")


def plot_g2(env: PlotEnv) -> None:
    """Called by main; count play faults including zero-event teams with robot coverage."""
    df = env.apply_game_filter(teams(env), "G2")  # one row per team-game
    df = df[df.robot_ok & df.play_cd0_s.notna()]  # absent robot recordings cannot establish zero faults
    upper = int(env.opt("plot.G2", "max_count"))  # last bar combines counts at/above this value
    counts = df.n_faults.clip(upper=upper).value_counts().reindex(range(upper + 1), fill_value=0)  # preserve zero-event teams
    fig, ax = env.figure()  # pooled profile and side counts
    ax.bar(counts.index, counts, color=PALETTE[0])
    ax.set_xticks(range(upper + 1), [str(value) if value < upper else f"{upper}+" for value in range(upper + 1)])
    ax.set(xlabel="fault episodes starting during play", ylabel="team-games", yscale="log",
           title=f"G2  Fault counts (n={len(df):,}; any fault={(df.n_faults > 0).mean():.1%})")
    env.save(fig, "G2_fault_count")


def plot_g3(env: PlotEnv) -> None:
    """Called by main; compare fault duration with its matched global pause duration."""
    df = env.cached("G3", "SELECT game_id,side,dur_s,pause_dur_s FROM fault_events WHERE pause_start_us>=0")  # matching performed in Layer 1
    df = env.apply_game_filter(df, "G3")  # optional preliminary game selection
    scatter(env, "G3", df, "dur_s", "pause_dur_s", "fault duration (s; first non-fault sample ends fault)",
            "matched global pause duration (s)", "G3_fault_pause_duration")


def plot_g6(env: PlotEnv) -> None:
    """Called by main; show first fault onset in active countdown time among faulted teams."""
    df = env.apply_game_filter(teams(env), "G6")  # includes event-free exposure for the caption
    df = df[df.robot_ok & df.play_cd0_s.notna()]  # robot coverage and observed play required
    values = df.first_fault_s.dropna()  # event-free teams are not zero-time events
    fig, ax = env.figure()  # descriptive distribution conditional on having a fault
    ax.hist(values, bins=int(env.opt("plot.G6", "bins")), color=PALETTE[0])
    ax.set(xlabel="configured countdown minus countdown at first play fault (s)", ylabel="team-games with a fault",
           title=f"G6  First fault timing; faulted={len(values):,}, event-free={df.first_fault_s.isna().sum():,}\nconditional histogram, not an estimated fault hazard")
    env.save(fig, "G6_first_fault_time")


def plot_h7(env: PlotEnv) -> None:
    """Called by main; compare whole-recording joint travel with final ledger score."""
    df = env.apply_game_filter(teams(env), "H7")  # keep true zero scores
    scatter(env, "H7", df, "travel", "score", "whole-recording ledger travel (rad; includes tutorial)",
            "final ledger score", "H7_travel_ledger_score")


def plot_h8(env: PlotEnv) -> None:
    """Called by main; signed team score margin, with double-zero games in a separate bar."""
    df = env.apply_game_filter(teams(env), "H8")  # complete paired ledger scores required
    paired = df.pivot(index="game_id", columns="side", values="score").reindex(columns=["a", "b"]).dropna()
    zero = (paired.a == 0) & (paired.b == 0)  # a distinct no-score group
    margin = (paired.a - paired.b)[~zero]  # ties with positive scores remain in histogram
    fig, axes = env.figure(10, 4.5, ncols=2, gridspec_kw={"width_ratios": [3, 1]})  # separate categorical count
    axes[0].hist(margin, bins=int(env.opt("plot.H8", "bins")), color=PALETTE[0])
    axes[0].axvline(0, color="gray", ls="--")
    axes[0].set(xlabel="final ledger score a minus b", ylabel="games", title=f"H8  Score margin; at least one positive (n={len(margin):,})")
    axes[1].bar([0], [zero.sum()], color=PALETTE[1])
    axes[1].set_xticks([0], ["both ledger\nscores zero"])
    axes[1].set(ylabel="games", title=f"{zero.mean():.1%} of paired games")
    env.save(fig, "H8_ledger_score_margin")


def sessions(env: PlotEnv) -> pd.DataFrame:
    """Called by K2-K5; group successive game recordings by a tunable temporal gap.

    Use actual recording start/end, excluding ledger-only games. End-before-start
    anomalies are excluded and reported. Overlapping recordings start a new run.
    Split at local midnight. A temporal run does not establish player identity.
    """
    state_source = "all_recorded_state" if env.cohort_key else "state"  # preserve adjacency across exclusions
    sql = f"""SELECT game_id,min(t0_ns) AS t0_ns,min(t_start_us) AS start_us,
        max(t_end_us) AS end_us FROM {state_source} GROUP BY 1"""  # no assumptions about audio or skeleton clocks
    df = env.cached("K2_K5_recording_bounds", sql).sort_values("t0_ns").copy()  # full corpus defines runs before plot filtering
    df["date"] = df.game_id.str[:10]  # folder date is Hong Kong local date
    df["gap_s"] = (df.t0_ns - df.t0_ns.shift()) / 1e9 + (df.start_us - df.end_us.shift()) / 1e6  # previous recording end to next start
    cutoff = float(env.opt("sessions", "max_gap_s"))  # exploratory adjacency cutoff; no inference about repeat visitors
    df["new_run"] = df.gap_s.isna() | (df.gap_s < 0) | (df.gap_s > cutoff) | df.date.ne(df.date.shift())  # no overnight merging
    df["run_id"] = df.new_run.cumsum()  # deterministic run key for the chosen cutoff
    df["game_index"] = df.groupby("run_id").cumcount() + 1  # order within a temporal run, starts at one
    df["run_length"] = df.groupby("run_id").game_id.transform("size")  # useful for interpreting later-position attrition
    return df


def plot_sessions(env: PlotEnv, pid: str) -> None:
    """Called by main for K2-K5; draw temporal gaps, lengths and per-position ledger metrics."""
    df = sessions(env)  # runs are computed on all recorded games, before filtering
    cutoff = float(env.opt("sessions", "max_gap_s"))  # visible assumption on every run plot
    retained = df.game_id.isin(env.con.execute("SELECT game_id FROM retained_games").fetchnumpy()["game_id"]) if env.cohort_key else pd.Series(True, index=df.index)
    if pid == "K2":
        pairs = retained & retained.shift(fill_value=False)
        values = df.loc[pairs & (df.gap_s >= 0) & df.date.eq(df.date.shift()), "gap_s"]  # exclude overnight gaps and overlapping recordings
        upper = float(env.opt("plot.K2", "xmax"))  # tail included in last display bin
        fig, ax = env.figure()  # gap distribution informs cutoff choice
        ax.hist(values.clip(upper=np.nextafter(upper, 0)), bins=int(env.opt("plot.K2", "bins")), range=(0, upper), color=PALETTE[0])
        ax.axvline(cutoff, color=PALETTE[3], ls="--", label=f"candidate gap {cutoff:g}s")
        ax.set(xlabel="previous recording end to next recording start (s)", ylabel="same-day adjacent pairs", yscale="log",
               title=f"K2  Inter-game gaps; overflow={(values > upper).sum():,}; overlaps={(pairs & (df.gap_s < 0)).sum():,}")
        ax.legend()
        env.save(fig, "K2_intergame_gap")
    elif pid == "K3":
        lengths = df[retained].groupby("run_id").size()  # one count per run
        fig, ax = env.figure()  # integer bars, includes singleton runs
        counts = lengths.value_counts().sort_index()  # no artificial upper cutoff
        ax.bar(counts.index, counts, color=PALETTE[0])
        ax.set(xlabel="retained games per original temporal run" if env.cohort_key else "recorded games in temporal run", ylabel="temporal runs", yscale="log",
               title=f"K3  Run length (gap <= {cutoff:g}s, split at midnight); n={len(lengths):,}")
        env.save(fig, "K3_temporal_run_length")
    else:
        metric = "score" if pid == "K4" else "travel"  # score and whole-recording travel, respectively
        merged = env.apply_game_filter(df.merge(teams(env)[["game_id", "side", metric]], on="game_id", validate="one_to_many"), pid)  # two teams per recorded game
        maximum = int(env.opt(f"plot.{pid}", "max_index"))  # omit later indices explicitly rather than pooling them
        merged = merged[merged.game_index <= maximum].dropna(subset=[metric])  # every shown position has its own sample size
        summary = merged.groupby("game_index")[metric].quantile([0.25, 0.5, 0.75]).unstack()  # descriptive across team-games
        counts = merged.groupby("game_index").size()  # falling counts can bias apparent progression
        fig, ax = env.figure(9, 4.5)  # median and spread, no causal/learning fit
        ax.plot(summary.index, summary[0.5], "o-", color=PALETTE[0], label="median")
        ax.fill_between(summary.index, summary[0.25], summary[0.75], alpha=0.2, color=PALETTE[0], label="interquartile range")
        ax.set_xticks(summary.index, [f"{index}\nn={counts[index]}" for index in summary.index])
        ax.set(xlabel="game position in temporal run (team-game counts below ticks)",
               ylabel="final ledger score" if metric == "score" else "whole-recording travel (rad)",
               title=f"{pid}  Temporal proximity only; player identity unknown; gap <= {cutoff:g}s")
        ax.legend()
        env.save(fig, f"{pid}_run_position_{metric}")


def main() -> None:
    """CLI entry; build selected Tier 2 plots without changing Layer 1 datasets."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)  # shared CLI flags
    add_args(parser)
    env = PlotEnv(parser.parse_args())  # cache and plot configuration
    env.make_game_table()
    functions = {"C9": plot_c9, "D2": plot_d2, "D7": plot_d7, "E3": plot_e3, "F2": plot_f2,
                 "G2": plot_g2, "G3": plot_g3, "G6": plot_g6, "H7": plot_h7, "H8": plot_h8}  # explicit plot definitions
    for pid in (*functions, "K2", "K3", "K4", "K5"):  # chronology follows development plan categories
        if env.wanted(pid):
            print(f"Building {pid}", flush=True)
            if pid.startswith("K"):
                plot_sessions(env, pid)
            else:
                functions[pid](env)
    env.con.close()


if __name__ == "__main__":
    main()
