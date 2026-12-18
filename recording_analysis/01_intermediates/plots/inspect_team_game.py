"""Inspect six dial speeds and dial-minus-robot leads for one team-game.

Run from the repository root in PowerShell with the existing game environment:
    & C:\\Users\\yck01\\miniconda3\\envs\\game\\python.exe recording_analysis\\01_intermediates\\plots\\inspect_team_game.py --game 2026-09-27_16-31-14 --side a
    & C:\\Users\\yck01\\miniconda3\\envs\\game\\python.exe recording_analysis\\01_intermediates\\plots\\inspect_team_game.py --game 2026-09-27_16-31-14 --side a --start-s 0 --end-s 300 --formats png,pdf
    & C:\\Users\\yck01\\miniconda3\\envs\\game\\python.exe recording_analysis\\01_intermediates\\plots\\inspect_team_game.py --game 2026-09-27_16-31-14 --side a --start-s 150 --end-s 170 --reference-speed-dps 1
    & C:\\Users\\yck01\\miniconda3\\envs\\game\\python.exe recording_analysis\\01_intermediates\\plots\\inspect_team_game.py --game 2026-09-27_16-31-14 --side a --start-s 0 --end-s 300 --yscale linear
    & C:\\Users\\yck01\\miniconda3\\envs\\game\\python.exe recording_analysis\\01_intermediates\\plots\\inspect_team_game.py --game 2026-09-27_16-31-14 --side a --start-s 0 --end-s 300 --yscale linear --absolute-lead --lead-max-deg 10

Time zero is the first play state. Negative times show tutorial. Every 20 Hz
intermediate bin is plotted, without sampling or filling gaps. Speed is the
absolute value of the mean signed dial speed in that bin, in dial degrees/s.
Lead is dial position minus robot position, in robot degrees; --absolute-lead
shows its magnitude. --lead-max-deg limits only the displayed lead axis, not
the values, and reports the share of finite displayed points above the limit.
The speed reference line is a visual aid, not an implemented activity rule.
Figures go under plots/diagnostics/. No filters or source datasets are changed.
"""
from __future__ import annotations

import argparse
import configparser

import numpy as np
import pandas as pd
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

from plot_common import HERE, L1_DATA, PALETTE, PlotEnv


def dataset_path(dataset: str, game_id: str, side: str | None = None):
    """Called by load_data; locate one game's existing Layer 1 parquet file."""
    date, clock = game_id.split("_", 1)  # date partition and time part of the recording key
    suffix = f"_{side}" if side else ""  # state is shared; motion/controller are per side
    return L1_DATA / dataset / f"date={date}" / f"{clock}{suffix}.parquet"


def load_data(game_id: str, side: str) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.Series, float]:
    """Called by main; join unsampled haptic/robot bins and load state, controller and ledger context."""
    state = pd.read_parquet(dataset_path("state_intervals", game_id))  # shared game stage intervals
    controller = pd.read_parquet(dataset_path("controller", game_id, side))  # practice_player at native rate
    haptic = pd.read_parquet(dataset_path("haptic_20hz", game_id, side))  # dial speeds/positions in 50 ms bins
    robot = pd.read_parquet(dataset_path("robot_20hz", game_id, side))  # measured robot positions on the same grid
    data = haptic.merge(robot, on=["game_id", "side", "bin"], how="outer", suffixes=("_h", "_r"), validate="one_to_one").sort_values("bin")  # missing positions stay NaN
    settings = configparser.ConfigParser()  # actual grid width; do not silently assume 20 Hz if it changes
    settings.read(HERE.parent / "intermediates.ini", encoding="utf-8")
    bin_s = settings.getfloat("grid", "bin_ms") / 1000  # grid duration in seconds
    play = state[state.stage.eq("play")]  # first play interval anchors elapsed time
    if play.empty:
        raise ValueError(f"{game_id} has no recorded play stage")
    play_start_s = float(play.t_start_us.min()) / 1e6  # first play entry, relative to recording t0
    data["time_s"] = data.bin * bin_s - play_start_s  # plot axis in wall time since play entry, including pauses
    for joint in range(1, 7):  # six paired dial/robot positions, both in robot space
        data[f"lead_j{joint}"] = data[f"dial_deg_j{joint}"] - data[f"q_deg_j{joint}"]
    catalog = pd.read_parquet(HERE.parents[1] / "00_catalog" / "data" / "catalog.parquet")  # ledger scores and travel only
    row = catalog[catalog.game_id.eq(game_id) & catalog.side.eq(side)].iloc[0]  # one ledger context row per side
    return data, state, controller, row, play_start_s


def summarize(data: pd.DataFrame, state: pd.DataFrame, controller: pd.DataFrame, row: pd.Series) -> tuple[float, float, float, float]:
    """Called by main; print completion, travel and exact observed active-play trace statistics."""
    play = state[state.stage.eq("play")]  # include paused intervals for separate interruption count
    configured = float(play.sort_values("seg_idx").iloc[0].countdown_start_s)  # timer at first play entry
    active_s = float(((play.loc[~play.paused, "t_end_us"] - play.loc[~play.paused, "t_start_us"]) / 1e6).sum())  # unpaused state duration
    paused_s = float(((play.loc[play.paused, "t_end_us"] - play.loc[play.paused, "t_start_us"]) / 1e6).sum())  # paused play duration
    travel = row[[f"dist_ledger_rad_j{joint}" for joint in range(1, 7)]].sum(min_count=6)  # whole-recording six-joint path, radians
    inside = np.zeros(len(data), dtype=bool)  # bin membership matches the existing C13 aggregate
    for segment in play[~play.paused].itertuples():  # exact state-bin ranges, no tutorial or pause bins
        inside |= data.bin.ge(segment.bin_start).to_numpy() & data.bin.lt(segment.bin_end).to_numpy()
    speed = np.abs(data.loc[inside, [f"dialv_mean_dps_j{joint}" for joint in range(1, 7)]].to_numpy())  # six hand-speed channels
    speed = speed[np.isfinite(speed).all(axis=1)]  # unknown channels are not interpreted as still
    print(f"{row.game_id} side {row.side}: configured={configured:.3f}s active={active_s:.6f}s deficit={configured-active_s:.6f}s paused={paused_s:.3f}s travel={travel:.6f}rad ledger_score={row.score_side_ledger}")
    for threshold in (1, 5, 15, 40):  # diagnostic sensitivity values, not selected filter thresholds
        print(f"  any dial > {threshold:g} deg/s: {(speed > threshold).any(axis=1).mean():.3%} of {len(speed)} valid active-play bins")
    print("  per-joint statistics during unpaused play:")
    for joint in range(1, 7):  # distinguish brief input and persistent offset in each channel
        values = data.loc[inside, f"lead_j{joint}"].to_numpy()  # signed robot-space lead
        values = values[np.isfinite(values)]  # do not fill invalid robot positions
        print(f"    j{joint}: speed p95={np.percentile(speed[:,joint-1],95):.3f} max={speed[:,joint-1].max():.3f} dial-deg/s; lead median={np.median(values):.3f}, abs p95={np.percentile(np.abs(values),95):.3f}, max abs={np.max(np.abs(values)):.3f} robot-deg")
    print("  controller practice positions observed:", sorted(controller.practice_player.dropna().unique().tolist()))
    return configured, active_s, paused_s, float(travel)


def draw(args: argparse.Namespace, data: pd.DataFrame, state: pd.DataFrame, controller: pd.DataFrame, row: pd.Series,
         play_start_s: float, configured: float, active_s: float, paused_s: float, travel: float) -> None:
    """Called by main; save six speed/lead trace pairs, preserving gaps and optional lead display bounds."""
    env = PlotEnv(argparse.Namespace(only="", recompute=False, formats=args.formats))  # shared figure styling/output formats
    fig, axes = env.figure(15, 14, nrows=6, ncols=2, sharex=True)  # one dial per row, speed left and lead right
    lower = float(data.time_s.min()) if args.start_s is None else args.start_s  # optional diagnostic time-window start
    upper = float(data.time_s.max()) if args.end_s is None else args.end_s  # optional diagnostic time-window end
    if lower >= upper:
        raise ValueError("--start-s must be smaller than --end-s")
    selected = data[data.time_s.between(lower, upper)]  # retain every bin inside the requested wall-time window
    if selected.empty:
        raise ValueError("Requested window contains no recorded bins")
    for joint, pair in enumerate(axes, 1):  # independent y ranges keep small movements visible
        left, right = pair  # absolute dial speed and signed dial-minus-robot lead axes
        for axis in pair:  # tutorial and play pause backgrounds, independent of any activity rule
            for segment in state.itertuples():
                start = segment.t_start_us / 1e6 - play_start_s  # interval start on plot clock
                end = segment.t_end_us / 1e6 - play_start_s  # exclusive interval end
                if segment.stage == "tutorial" or (segment.stage == "play" and segment.paused):
                    axis.axvspan(start, end, color="lightgray" if segment.stage == "tutorial" else "salmon", alpha=0.45, lw=0)
            axis.axvline(0, color="black", lw=0.8)  # shared play entry marker
            axis.set_xlim(lower, upper)
            if args.yscale == "symlog":
                axis.set_yscale("symlog", linthresh=1)  # optional compressed tails; preserves signed lead
            else:
                axis.set_yscale("linear")  # ordinary linear axes for direct amplitude comparison
        left.plot(selected.time_s, selected[f"dialv_mean_dps_j{joint}"].abs(), color=PALETTE[joint-1], lw=0.65)
        left.axhline(args.reference_speed_dps, color="gray", ls="--", lw=0.8)  # visual threshold candidate only
        left.set_ylabel(f"j{joint} |dial speed|\n(dial deg/s)")
        left.set_ylim(bottom=0)
        lead_values = selected[f"lead_j{joint}"].abs() if args.absolute_lead else selected[f"lead_j{joint}"]  # display magnitude on request; source values stay unchanged
        right.plot(selected.time_s, lead_values, color=PALETTE[joint-1], lw=0.65)
        right.axhline(0, color="gray", lw=0.6)  # zero position difference
        right.set_ylabel(f"j{joint} {'|lead|' if args.absolute_lead else 'lead'}\n(robot deg)")
        if args.absolute_lead:
            right.set_ylim(bottom=0)  # absolute differences cannot be negative
        if args.lead_max_deg is not None:
            right.set_ylim(0 if args.absolute_lead else -args.lead_max_deg, args.lead_max_deg)  # same lead bounds for all six joints
            finite_lead = lead_values[np.isfinite(lead_values)]  # gaps do not count as below-range values
            above = finite_lead.abs().gt(args.lead_max_deg).mean()  # report genuine over-range values instead of silently clipping data
            right.text(0.98, 0.93, f"{above:.2%} above {args.lead_max_deg:g} deg", transform=right.transAxes, ha="right", va="top", fontsize=7)
    axes[0,0].set_title("Absolute dial speed (mean per 50 ms bin)")
    axes[0,1].set_title("Absolute lead = |dial position - robot position|" if args.absolute_lead else "Signed lead = dial position - robot position")
    for axis in axes[-1]:  # time includes pauses so their effect is visible rather than compressed
        axis.set_xlabel("time since play entry (s); negative = tutorial")
    observed_practice = sorted(controller.loc[controller.t_rel_us.ge(play_start_s * 1e6), "practice_player"].dropna().unique().tolist())  # controller positions during recorded play
    fig.suptitle(f"{args.game}  side {args.side.upper()} | whole-recording travel {travel:.3f} rad\nconfigured {configured:g}s; active play {active_s:.3f}s; paused play {paused_s:.3f}s; ledger score {row.score_side_ledger:g}\npractice_player values during play: {observed_practice} (0 = free play)", y=0.997)
    fig.legend(handles=[Patch(color="lightgray", alpha=0.45, label="tutorial"), Patch(color="salmon", alpha=0.45, label="paused play"),
                        Line2D([], [], color="gray", ls="--", label=f"{args.reference_speed_dps:g} dial deg/s reference (not a rule)")], loc="upper center", bbox_to_anchor=(0.5,0.957), ncol=3, fontsize=8)
    fig.tight_layout(rect=(0,0,1,0.935))  # reserve space for metadata and reference legend
    output = HERE / "diagnostics"  # requested inspection artifacts, separate from aggregate plot catalogue
    output.mkdir(exist_ok=True)
    suffix = "" if args.start_s is None and args.end_s is None else f"_{lower:g}_{upper:g}s"  # preserve whole-recording figure when making zooms
    if args.yscale == "linear":
        suffix += "_linear"  # retain the earlier symlog figures for comparison
    if args.absolute_lead:
        suffix += "_abslead"  # distinguish absolute and signed diagnostic views
    if args.lead_max_deg is not None:
        suffix += f"_max{args.lead_max_deg:g}deg"  # preserve earlier unconstrained views
    for fmt in env.formats:  # PNG by default; PDF available through the CLI
        path = output / f"{args.game}_{args.side}_speed_lead{suffix}.{fmt}"
        fig.savefig(path)
        print(f"  saved {path}")
    env.con.close()


def main() -> None:
    """CLI entry; read one team-game and generate diagnostic figures without applying filters."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)  # documented inspection-only CLI
    parser.add_argument("--game", required=True, help="game ID, e.g. 2026-09-27_16-31-14")
    parser.add_argument("--side", required=True, choices=("a","b"), help="team side to inspect")
    parser.add_argument("--start-s", type=float, default=None, help="optional start in seconds since play entry")
    parser.add_argument("--end-s", type=float, default=None, help="optional end in seconds since play entry")
    parser.add_argument("--reference-speed-dps", type=float, default=5, help="visual speed reference only; dial degrees/s")
    parser.add_argument("--yscale", choices=("linear", "symlog"), default="symlog", help="Y-axis scale for both speed and lead panels")
    parser.add_argument("--absolute-lead", action="store_true", help="plot lead magnitude instead of signed lead")
    parser.add_argument("--lead-max-deg", type=float, default=None, help="fixed lead display maximum in robot degrees; source values are not clipped")
    parser.add_argument("--formats", default="png", help="comma-separated output formats, e.g. png,pdf")
    args = parser.parse_args()  # no selection thresholds are changed by these display options
    if args.lead_max_deg is not None and args.lead_max_deg <= 0:
        parser.error("--lead-max-deg must be positive")
    data, state, controller, row, play_start = load_data(args.game, args.side)  # existing per-game source files
    configured, active_s, paused_s, travel = summarize(data, state, controller, row)  # numerical context printed for review
    draw(args, data, state, controller, row, play_start, configured, active_s, paused_s, travel)


if __name__ == "__main__":
    main()
