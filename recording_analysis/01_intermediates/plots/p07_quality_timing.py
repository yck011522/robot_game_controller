"""Tier 1: coverage, stream quality, timing, practice and candidate filters.

Run from the repository root in PowerShell (existing game environment):
    & C:\\Users\\yck01\\miniconda3\\envs\\game\\python.exe recording_analysis\\01_intermediates\\plots\\p07_quality_timing.py
    & C:\\Users\\yck01\\miniconda3\\envs\\game\\python.exe recording_analysis\\01_intermediates\\plots\\p07_quality_timing.py --only C4,C5 --formats png,pdf
    & C:\\Users\\yck01\\miniconda3\\envs\\game\\python.exe recording_analysis\\01_intermediates\\plots\\p07_quality_timing.py --only A5,A7 --recompute

All ranges and filters are in plots.ini. A5 incorporates A6; A7 incorporates A8.
C2 already exists as C1b, so no duplicate figure is made. C5 uses frame counts,
never person IDs, and assumes zero skeleton clock offset (alignment unverified).
"""
from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

from plot_common import L1_DATA, PALETTE, PlotEnv, add_args

STREAMS = ("state_intervals", "haptic_20hz", "robot_20hz", "controller", "weight_b3",
           "skeleton_frames", "skeleton_detections", "audio_10hz")  # independent outputs; omit fault-only windows


def metadata(env: PlotEnv) -> pd.DataFrame:
    """Called by A2/A5/A7; read manifest output sizes and raw spacing statistics."""
    source = (L1_DATA / "manifest.parquet").as_posix()  # existing manifest; no telemetry scan
    sql = f"""SELECT game_id, side, dataset, status, n_rows, bytes,
        try_cast(json_extract(stats, '$.median_dt_ms') AS DOUBLE) AS median_dt_ms,
        try_cast(json_extract(stats, '$.max_gap_s') AS DOUBLE) AS max_gap_s
        FROM read_parquet('{source}', hive_partitioning=false)"""  # spacing refers to raw inputs
    return env.cached("A2_A5_A7_metadata", sql)


def timing(env: PlotEnv) -> pd.DataFrame:
    """Called by B3/B4/B6/B7/B8; summarize recorded state intervals per game."""
    sql = """SELECT g.*, s.recording_s, s.to_play_s, s.pause_count, s.t0_ns,
        s.play_start_us, s.play_end_us FROM g JOIN (
        SELECT game_id, (max(t_end_us)-min(t_start_us))/1e6 AS recording_s,
        (min(t_start_us) FILTER (WHERE stage='play')-min(t_start_us))/1e6 AS to_play_s,
        count(*) FILTER (WHERE stage='play' AND paused) AS pause_count,
        min(t0_ns) AS t0_ns, min(t_start_us) FILTER (WHERE stage='play') AS play_start_us,
        max(t_end_us) FILTER (WHERE stage='play') AS play_end_us
        FROM state GROUP BY game_id) s USING (game_id)"""  # exact interval durations, not sample counts
    return env.cached("B3_B8_timing", sql)


def practice(env: PlotEnv) -> pd.DataFrame:
    """Called by C4/C5; bound each team's observed practice rows inside active play.

    End is the next controller timestamp, capped at the state interval end.
    The envelope includes internal pauses. Missing practice remains missing.
    This bounds the observed sequence; it does not establish who participated.
    """
    sql = """WITH c AS (
        SELECT game_id, side, t_rel_us, practice_player,
        lead(t_rel_us) OVER (PARTITION BY game_id,side ORDER BY t_rel_us) AS next_us
        FROM controller), p AS (
        SELECT c.game_id,c.side,min(c.t_rel_us) AS practice_start_us,
        max(least(coalesce(c.next_us,s.t_end_us),s.t_end_us)) AS practice_end_us,
        sum((least(coalesce(c.next_us,s.t_end_us),s.t_end_us)-c.t_rel_us)/1e6)
            AS observed_practice_s
        FROM c JOIN state s ON c.game_id=s.game_id AND c.t_rel_us>=s.t_start_us
        AND c.t_rel_us<s.t_end_us WHERE s.stage='play' AND NOT s.paused
        AND c.practice_player BETWEEN 1 AND 6 GROUP BY 1,2)
        SELECT c.game_id,c.side,p.* EXCLUDE(game_id,side)
        FROM catalog c LEFT JOIN p USING(game_id,side) WHERE c.folder_exists"""  # keep teams with no observed practice
    return env.cached("C4_C5_practice", sql)


def histogram(env: PlotEnv, pid: str, values: pd.Series, label: str, stem: str) -> None:
    """Called by scalar timing plots; show zero values and overflow explicitly."""
    values = values[np.isfinite(values)].astype(float)  # exclude missing measurements, preserve real zeros
    upper = float(env.opt(f"plot.{pid}", "xmax"))  # last displayed edge, set in plots.ini
    bins = int(env.opt(f"plot.{pid}", "bins", "60"))  # number of equal-width display bins
    fig, ax = env.figure()  # single pooled distribution
    ax.hist(values.clip(upper=np.nextafter(upper, 0)), bins=np.linspace(0, upper, bins + 1), color=PALETTE[0])
    ax.set(xlabel=label, ylabel="games", yscale="log",
           title=f"{pid}  n={len(values):,}; zero={(values == 0).sum():,}; above range={(values > upper).sum():,}")
    env.save(fig, stem)


def plot_a1(env: PlotEnv) -> None:
    """Called by main; count unique on-disk games per day, stacked by ledger profile."""
    df = env.cached("A1", "SELECT DISTINCT game_id,date,profile_name FROM catalog WHERE folder_exists")  # one row per game
    table = df.assign(profile_name=df.profile_name.fillna("not in ledger")).groupby(["date", "profile_name"]).size().unstack(fill_value=0)  # daily counts
    table.index = pd.to_datetime(table.index)  # calendar axis including dates without games
    table = table.reindex(pd.date_range(table.index.min(), table.index.max()), fill_value=0)
    fig, ax = env.figure(12, 4.5)  # enough width for the full installation period
    base = np.zeros(len(table))  # bottom of each stacked daily bar
    for index, column in enumerate(table.columns):  # profile labels and their palette positions
        ax.bar(table.index, table[column], bottom=base, width=1, label=column, color=PALETTE[index % len(PALETTE)])
        base += table[column].to_numpy()
    ax.set(ylabel="games", title=f"A1  Games per day by profile (n={len(df):,})")
    ax.legend(fontsize=7)
    fig.autofmt_xdate()
    env.save(fig, "A1_games_per_day")


def plot_a2(env: PlotEnv) -> None:
    """Called by main; show usable Layer 1 outputs as shares of expected daily units."""
    df = metadata(env)  # small manifest table
    catalog = env.cached("A2_denominators", "SELECT game_id,side,date FROM catalog WHERE folder_exists")  # include games without media manifest rows
    dates = sorted(catalog.date.unique())  # days with game folders
    table = pd.DataFrame(index=STREAMS, columns=dates, dtype=float)  # NaN means no manifest observation
    for dataset in STREAMS:  # per-game or per-team denominator follows manifest units
        sub = df[df.dataset == dataset].copy()  # all statuses, including no_input
        sub["date"] = sub.game_id.str[:10]  # folder date
        sub["usable"] = sub.status.isin(["built", "skipped"]) & (sub.n_rows > 0)  # readable nonempty outputs
        expected = catalog.drop_duplicates("game_id") if dataset in ("state_intervals", "weight_b3") else catalog  # unit type
        denominator = expected.groupby("date").size().reindex(dates)  # all on-disk games, including pre-media era
        table.loc[dataset] = sub.groupby("date").usable.sum().reindex(dates, fill_value=0) / denominator
    fig, ax = env.figure(12, 4.5)  # dataset rows against calendar days
    image = ax.imshow(table.to_numpy(dtype=float), aspect="auto", vmin=0, vmax=1, cmap="viridis")  # share, not raw file count
    ax.grid(False)
    ax.set_yticks(range(len(STREAMS)), STREAMS)
    ax.set_xticks(range(0, len(dates), 14), [date[5:] for date in dates[::14]], rotation=60)
    ax.set_title("A2  Nonempty Layer 1 availability by date (weight_b3 = bucket B3 only)")
    fig.colorbar(image, ax=ax, label="share of expected game/team-game units")
    env.save(fig, "A2_dataset_availability")


def plot_a5(env: PlotEnv) -> None:
    """Called by main; plot raw-stream median spacing and maximum gaps from manifest stats."""
    df = metadata(env)  # spacing keys exist only for telemetry builders
    fig, axes = env.figure(11, 4.5, ncols=2)  # A5 median dt and merged A6 largest gap
    for axis, column, label in zip(axes, ("median_dt_ms", "max_gap_s"), ("median raw sample interval (ms)", "largest raw sample gap (s)")):
        for index, dataset in enumerate(STREAMS):  # one ECDF per stream with spacing metadata
            values = np.sort(df.loc[(df.dataset == dataset) & (df[column] > 0), column].dropna())  # positive measured spacing
            if len(values):
                axis.plot(values, np.arange(1, len(values) + 1) / len(values), label=f"{dataset} (n={len(values)})", color=PALETTE[index])
        axis.set(xscale="log", xlabel=label, ylabel="share of units", ylim=(0, 1))
        axis.legend(fontsize=6)
    axes[1].axvline(float(env.opt("plot.A5", "gap_reference_s")), ls="--", color="gray", label="interpolation gap limit")
    axes[1].legend(fontsize=6)  # include the reference line added after stream labels
    fig.suptitle("A5 (+A6)  Raw stream spacing; absent metadata is omitted")
    env.save(fig, "A5_stream_spacing_gaps")


def plot_a7(env: PlotEnv) -> None:
    """Called by main; compare Layer 1 row count and compressed size with recorded duration."""
    df = metadata(env).merge(timing(env)[["game_id", "recording_s"]], on="game_id", validate="many_to_one")  # one duration per game
    fig, axes = env.figure(12, 4.5, ncols=2)  # row counts and compressed output sizes
    for index, dataset in enumerate(STREAMS):  # keep every nonempty output without sampling
        sub = df[(df.dataset == dataset) & (df.n_rows > 0) & (df.recording_s > 0)]  # no-input units have no size
        axes[0].scatter(sub.recording_s, sub.n_rows, s=3, alpha=0.2, color=PALETTE[index], label=dataset)
        axes[1].scatter(sub.recording_s, sub.bytes / 1e6, s=3, alpha=0.2, color=PALETTE[index])
    for axis in axes:  # log scales retain short games and large pause tails
        axis.set(xscale="log", yscale="log", xlabel="whole recorded state window (s)")
    axes[0].set(ylabel="Layer 1 output rows")
    axes[1].set(ylabel="Layer 1 compressed output (MB)")
    axes[0].legend(fontsize=6, markerscale=3)
    fig.suptitle("A7 (+A8)  Output size against duration; media clocks are independent")
    env.save(fig, "A7_rows_bytes_duration")


def plot_timing(env: PlotEnv, pid: str) -> None:
    """Called by main for B3/B4/B6/B7/B8; draw pooled timing summaries."""
    df = env.apply_game_filter(timing(env), pid)  # configurable preliminary game filter
    if pid == "B3":
        df = df[df.play_cd0_s.notna()]  # only games with recorded play
        upper = float(env.opt("plot.B3", "xmax"))  # common display bound, seconds
        fig, ax = env.figure(6, 5)  # equal axes make early endings visible
        ax.scatter(df.play_cd0_s, df.play_active_s, s=6, alpha=0.3, color=PALETTE[0])
        ax.plot([0, upper], [0, upper], color="gray", ls="--")
        outside = ((df.play_cd0_s > upper) | (df.play_active_s > upper)).sum()  # explicitly count cropped outliers
        ax.set(xlabel="configured play countdown at entry (s)", ylabel="recorded active play (s)",
               title=f"B3  Configured against active play (n={len(df):,}; outside axes={outside})")
        ax.set_xlim(0, upper)
        ax.set_ylim(0, upper)
        env.save(fig, "B3_configured_actual_play")
        return
    column, label, stem = {  # source metric, display label, output filename
        "B4": ("tutorial_s", "tutorial elapsed time including pauses (s)", "B4_tutorial_duration"),
        "B6": ("play_paused_s", "total paused time during play (s)", "B6_play_pause_time"),
        "B7": ("pause_count", "number of paused play intervals", "B7_play_pause_count"),
        "B8": ("to_play_s", "first recorded state to first play state (s)", "B8_time_to_play"),
    }[pid]
    if pid != "B4":
        df = df[df.play_cd0_s.notna()]  # no recorded play is not a zero-pause game
    histogram(env, pid, df[column], label, stem)


def plot_c4(env: PlotEnv) -> None:
    """Called by main; show observed practice duration, with missing sequences counted."""
    df = env.apply_game_filter(practice(env), "C4")  # one row per on-disk team-game
    values = df.observed_practice_s.dropna()  # absent practice is not a measured zero duration
    upper = float(env.opt("plot.C4", "xmax"))  # display overflow is included in last bin
    fig, ax = env.figure()  # pooled teams
    ax.hist(values.clip(upper=np.nextafter(upper, 0)), bins=int(env.opt("plot.C4", "bins")), range=(0, upper), color=PALETTE[0])
    ax.set(xlabel="observed active practice time (s, controller intervals)", ylabel="team-games",
           title=f"C4  Practice duration (n={len(values):,}; no practice observed={df.observed_practice_s.isna().sum():,}; >range={(values > upper).sum()})")
    env.save(fig, "C4_practice_duration")


def plot_c5(env: PlotEnv) -> None:
    """Called by main; maximum skeleton frame people_count during each team's practice.

    Apply the configured assumed skeleton offset to frame timestamps. Use the
    observed practice envelope, including internal pauses. Never use person_id.
    Missing skeleton coverage remains NULL; zero means actual zero-person frames.
    """
    bounds = practice(env)  # per-team practice envelope from controller records
    env.con.register("practice_bounds", bounds)  # temporary query input; not a new dataset
    offset = float(env.opt("plot.C5", "skeleton_offset_s"))  # assumed correction added to Jetson times
    sql = f"""SELECT p.game_id,p.side,max(f.people_count) AS max_people,count(f.frame_id) AS n_frames
        FROM practice_bounds p JOIN (SELECT game_id,min(t0_ns) AS t0_ns FROM state GROUP BY 1) s USING(game_id)
        LEFT JOIN skel_frames f ON p.game_id=f.game_id AND p.side=f.side
        AND (f.ts_unix_ms-s.t0_ns/1e6+{offset * 1000}) >= p.practice_start_us/1000.0
        AND (f.ts_unix_ms-s.t0_ns/1e6+{offset * 1000}) < p.practice_end_us/1000.0
        WHERE p.practice_start_us IS NOT NULL GROUP BY 1,2"""  # time subtraction avoids large timestamp multiplication
    df = env.apply_game_filter(env.cached("C5", sql, offset), "C5")  # all frames in practice, no ID tracking
    values = df.max_people.dropna()  # missing frames do not imply zero people
    counts = values.clip(upper=6).value_counts().reindex(range(7), fill_value=0)  # retain above-six detections in overflow category
    fig, ax = env.figure(8, 4.5)  # long caption states alignment assumption
    ax.bar(range(7), counts, color=PALETTE[0])
    ax.set_xticks(range(7), ["0", "1", "2", "3", "4", "5", "6+"])
    ax.set(xlabel="maximum people_count in any practice frame (6+ includes counts above six)", ylabel="team-games",
           title=f"C5  Max people during practice; alignment not verified\nassumed offset={offset:g}s; observed={len(values):,}; no overlapping frames={(df.n_frames == 0).sum():,}")
    env.save(fig, "C5_practice_max_people")


def plot_c12(env: PlotEnv) -> None:
    """Called by main; compare active play with whole-recording ledger travel and candidate cuts."""
    total = "+".join(f"c.dist_ledger_rad_j{joint}" for joint in range(1, 7))  # all six recorded joint paths
    df = env.cached("C12", f"SELECT c.game_id,c.side,g.play_active_s,{total} AS total_rad FROM catalog c JOIN g USING(game_id) WHERE c.folder_exists AND g.play_cd0_s IS NOT NULL")  # ledger travel includes tutorial/practice
    df = env.apply_game_filter(df, "C12").dropna(subset=["total_rad"])  # missing ledger distance is not zero
    short = float(env.opt("filters", "min_play_s"))  # candidate short-game cutoff
    idle = float(env.opt("plot.C12", "travel_cut_rad"))  # candidate no-input proxy, not a final label
    fig, ax = env.figure(8, 5)  # symmetric log keeps true zero travel visible
    ax.scatter(df.play_active_s, df.total_rad, s=5, alpha=0.25, color=PALETTE[0])
    ax.axvline(short, color=PALETTE[3], ls="--", label=f"active play < {short:g}s: {(df.play_active_s < short).sum():,}")
    ax.axhline(idle, color=PALETTE[1], ls="--", label=f"whole-recording travel < {idle:g}rad: {(df.total_rad < idle).sum():,}")
    ax.set(yscale="symlog", xlabel="active play time (s)", ylabel="whole-recording ledger travel (rad)",
           title=f"C12  Candidate filters (n={len(df):,} team-games); travel includes tutorial")
    ax.set_ylim(bottom=0)  # travel is nonnegative; suppress misleading negative symlog ticks
    ax.legend(fontsize=8)
    env.save(fig, "C12_play_time_travel")


def activity(env: PlotEnv) -> pd.DataFrame:
    """Called by C13 and D7; cache exact per-team activity at each candidate threshold.

    Read only six speed columns once. Exclude bins with any missing dial from
    the denominator, rather than treating missing speeds as stopped dials.
    """
    thresholds = env.floats("thresholds", "active_dps")  # dial-space deg/s sensitivity choices
    valid = " AND ".join(f"isfinite(h.dialv_mean_dps_j{joint})" for joint in range(1, 7))  # all six known
    measures = []  # SQL aggregate expressions, evaluated in the same scan
    for index, threshold in enumerate(thresholds):  # candidate dial-space speed cutoffs
        moving = "+".join(f"CASE WHEN abs(h.dialv_mean_dps_j{joint})>{threshold} THEN 1 ELSE 0 END" for joint in range(1, 7))  # known moving-joint count
        measures.append(f"avg(CASE WHEN ({moving})>0 THEN 1.0 ELSE 0.0 END) FILTER (WHERE {valid}) AS share_{index}")
        measures.append(f"avg({moving}) FILTER (WHERE {valid}) AS mean_k_{index}")
    sql = f"""SELECT h.game_id,h.side,count(*) AS n_bins,
        count(*) FILTER(WHERE {valid}) AS n_valid,{','.join(measures)}
        FROM haptic h JOIN state s ON h.game_id=s.game_id AND h.bin>=s.bin_start
        AND h.bin<s.bin_end WHERE s.stage='play' AND NOT s.paused GROUP BY 1,2"""  # exact active-play bins
    return env.cached("C13_D7_activity", sql, thresholds)


def plot_c13(env: PlotEnv) -> None:
    """Called by main; histogram exact activity shares from activity(), with missing bins excluded."""
    thresholds = env.floats("thresholds", "active_dps")  # display all configured sensitivity choices
    df = env.apply_game_filter(activity(env), "C13")  # no sampling uncertainty
    fig, ax = env.figure(8, 4.5)  # comparable shares across all candidate thresholds
    for index, threshold in enumerate(thresholds):  # display-only histogram bin count
        values = df[f"share_{index}"].dropna()  # no valid bins remains missing
        ax.hist(values, bins=np.linspace(0, 1, int(env.opt("plot.C13", "bins")) + 1), histtype="step", lw=1.5,
                label=f">{threshold:g} dial deg/s (n={len(values):,})", color=PALETTE[index])
    ax.set(xlabel="share of valid active-play bins with at least one moving dial", ylabel="team-games",
           title=f"C13  Per-team input activity; valid bins={df.n_valid.sum() / df.n_bins.sum():.1%}")
    ax.legend(fontsize=8)
    env.save(fig, "C13_input_active_share")


def main() -> None:
    """CLI entry; create selected Tier 1 figures and cache only their required aggregates."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)  # shared CLI flags
    add_args(parser)
    env = PlotEnv(parser.parse_args())  # existing environment, data and output conventions
    env.make_game_table()
    functions = {"A1": plot_a1, "A2": plot_a2, "A5": plot_a5, "A7": plot_a7,
                 "C4": plot_c4, "C5": plot_c5, "C12": plot_c12, "C13": plot_c13}  # scalar B plots dispatch separately
    for pid in ("A1", "A2", "A5", "A7", "B3", "B4", "B6", "B7", "B8", "C4", "C5", "C12", "C13"):  # plan order
        if env.wanted(pid):
            print(f"Building {pid}", flush=True)
            if pid.startswith("B"):
                plot_timing(env, pid)
            else:
                functions[pid](env)
    env.con.close()


if __name__ == "__main__":
    main()
