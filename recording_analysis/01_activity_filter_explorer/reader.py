"""Read-only Layer 1 adapter for the activity explorer; no speed fitting or raw recordings.

Run from the repository root with an existing Python containing numpy and pyarrow:
    python recording_analysis/01_activity_filter_explorer/reader.py --index
    python recording_analysis/01_activity_filter_explorer/reader.py --side 2026-08-09_14-47-00_a --start 0 --end 300
    python recording_analysis/01_activity_filter_explorer/reader.py --serve
Node uses --serve: one JSON request/reply per line, keeping Python imports warm.
"""
from __future__ import annotations

import argparse
import configparser
import json
import math
from pathlib import Path
import re
import sys
import traceback

import numpy as np
import pyarrow.parquet as pq

HERE = Path(__file__).resolve().parent  # portable folder; Layer 1 stays beside the explorer
DATA = HERE.parent / "01_intermediates" / "data"  # only intermediate telemetry is read
CATALOG = HERE.parent / "00_catalog" / "data" / "catalog.parquet"  # optional profile/final-score metadata
MAX_VIEW_S = 1800  # detailed views are bounded to 30 minutes, including for multi-hour recordings
PINNED = {
    "2026-09-18_11-16-40_b": ("low", "Nearly still"),
    "2026-10-22_17-51-00_b": ("low", "Occasional input"),
    "2026-09-27_16-31-14_a": ("low", "Borderline low"),
    "2026-08-09_14-47-00_a": ("high", "Active reference"),
    "2026-07-11_15-32-38_a": ("high", "Sustained activity"),
    "2026-10-11_16-22-15_b": ("high", "Highly active"),
}  # historical examples, never classifications of the rebuilt data


def finite(value):
    """Convert optional numeric metadata to JSON null without inventing zero values."""
    return float(value) if value is not None and math.isfinite(float(value)) else None


def read(path, columns=None, filters=None):
    """Read projected Parquet columns, optionally pruning a selected bin range; absent files stay absent."""
    return pq.read_table(path, columns=columns, filters=filters) if path.exists() else None


def source_config():
    """Read the producer's actual timing/filter settings rather than duplicating viewer tunables."""
    cfg = configparser.ConfigParser()  # processing belongs to Layer 1, never this adapter
    cfg.read(DATA.parent / "intermediates.ini", encoding="utf-8")
    return {"dt": cfg.getfloat("grid", "bin_ms") / 1000,
            "windowMs": cfg.getfloat("sg_speed", "window_ms"), "maxViewS": MAX_VIEW_S}


def library():
    """Build a lightweight corpus index from the manifest and optional catalog, without reading signals."""
    manifest = read(DATA / "manifest.parquet", ["dataset", "status", "game_id", "side", "stats"])
    if manifest is None:
        raise FileNotFoundError("Layer 1 manifest is missing. Copy or build 01_intermediates/data first.")
    metadata = {}  # optional human context; telemetry never falls back to raw recordings
    catalog = read(CATALOG, ["game_id", "side", "profile_name", "score_side_ledger"])
    if catalog is not None:
        metadata = {(r["game_id"], r["side"]): r for r in catalog.to_pylist()}
    travel = {}  # whole-recording travel from the robot builder footer statistics, not downsampled positions
    sides = []  # available haptic sides, including a side whose robot stream may be absent
    records = manifest.to_pylist()
    for row in records:
        if row["dataset"] == "robot_20hz" and row["status"] in ("built", "skipped"):
            stats = json.loads(row["stats"])
            values = [stats.get(f"travel_rad_j{j}") for j in range(1, 7)]
            travel[(row["game_id"], row["side"])] = finite(sum(values)) if all(v is not None for v in values) else None
    for row in records:
        if row["dataset"] != "haptic_20hz" or row["status"] not in ("built", "skipped"):
            continue
        game, side = row["game_id"], row["side"]
        key = f"{game}_{side}"  # validated again before constructing any telemetry path
        meta = metadata.get((game, side), {})
        group, label = PINNED.get(key, ("custom", "Side-game"))
        sides.append(dict(key=key, game=game, side=side, group=group, label=label,
                          profile=meta.get("profile_name") or "Profile unavailable",
                          score=finite(meta.get("score_side_ledger")), travelRad=travel.get((game, side)), pilotShare=None))
    sides.sort(key=lambda r: r["key"])
    return dict(version=3, defaultKey="2026-09-27_16-31-14_a", sides=sides, **source_config())


def practice_intervals(controller, phases, play_start):
    """Convert fresh native controller observations to P1-P6/free intervals; preserve unknown gaps and pauses."""
    if controller is None or not len(controller):
        return []
    times = controller["t_rel_us"].to_numpy() / 1e6 - play_start
    players = controller["practice_player"].to_numpy()
    order = np.argsort(times, kind="stable")  # retain the first observation at a duplicate timestamp
    times, players = times[order], players[order]
    keep = np.r_[True, np.diff(times) > 0]
    times, players = times[keep], players[keep]
    ends = np.minimum(np.r_[times[1:], times[-1] + .25], times + .25)  # maximum controller hold is 250 ms
    starts = np.flatnonzero(np.r_[True, (players[1:] != players[:-1]) | (times[1:]-ends[:-1] > 1e-7)])  # merge only continuous observations of the same code
    last = np.r_[starts[1:]-1, len(times)-1]  # preserve each run's exact final held observation
    times, players, ends = times[starts], players[starts], ends[last]
    output = []
    for phase in phases:
        if phase["stage"] != "play":
            continue
        for i in np.flatnonzero((times < phase["end"]) & (ends > phase["start"])):
            player = finite(players[i])
            if player is None or player != int(player) or not 0 <= player <= 6:
                continue
            start, end = max(times[i], phase["start"]), min(ends[i], phase["end"])
            if end <= start:
                continue
            if output and output[-1]["player"] == int(player) and abs(output[-1]["end"] - start) < 1e-7:
                output[-1]["end"] = float(end)
            else:
                output.append(dict(start=float(start), end=float(end), player=int(player)))
    return output


def matrix(table, prefix, bins):
    """Align a six-axis signal to the requested common grid; absent rows stay NaN."""
    output = np.full((6, len(bins)), np.nan)
    if table is not None and len(table) and len(bins):
        positions = table["bin"].to_numpy().astype(np.int64) - bins[0]
        for j in range(6):
            output[j, positions] = table[f"{prefix}_j{j+1}"].to_numpy()
    return output


def channels(values):
    """Serialize full stored float values with JSON null for missing samples; do not round analysis data."""
    objects = values.astype(object)  # JSON has null but does not have NaN
    objects[~np.isfinite(values)] = None
    return objects.tolist()


def side_payload(key, index, start=None, end=None):
    """Load one bounded view from Layer 1, retaining full-recording state context and exact stored velocities."""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}_[ab]", key):
        raise ValueError("Invalid side-game key")
    meta = next((dict(r) for r in index["sides"] if r["key"] == key), None)
    if meta is None:
        raise ValueError("Side-game is not available in the Layer 1 manifest")
    date, clock = meta["game"].split("_")
    partition, suffix = f"date={date}", f"{clock}_{meta['side']}.parquet"
    state = read(DATA / "state_intervals" / partition / f"{clock}.parquet").to_pylist()
    play = [r for r in state if r["stage"] == "play"]
    play_start = min(r["t_start_us"] for r in play) / 1e6 if play else 0  # display clock is play entry
    dt = index["dt"]
    hpath, rpath = (DATA / name / partition / suffix for name in ("haptic_20hz", "robot_20hz"))
    hbins = read(hpath, ["bin"])["bin"].to_numpy()  # one compact integer column establishes exact bounds
    bounds = [float(hbins[0] * dt - play_start), float((hbins[-1]+1) * dt - play_start)]
    phases = [dict(start=r["t_start_us"]/1e6-play_start, end=r["t_end_us"]/1e6-play_start,
                   stage=r["stage"], paused=r["paused"]) for r in state]
    play_end = max((p["end"] for p in phases if p["stage"] == "play"), default=bounds[1])
    left = max(bounds[0], min(1 if play_end > 1 else 0, bounds[1]-dt)) if start is None else float(start)
    right = min(bounds[1], max(left+dt, min(play_end, left+300))) if end is None else float(end)
    if not math.isfinite(left) or not math.isfinite(right) or right <= left or right-left > MAX_VIEW_S + 1e-6:
        raise ValueError(f"Choose a finite time range no longer than {MAX_VIEW_S/60:g} minutes")
    if left < bounds[0]-dt or right > bounds[1]+dt:
        raise ValueError("Requested range is outside this recording")
    lo = max(int(hbins[0]), math.floor((left+play_start)/dt))
    hi = min(int(hbins[-1]), math.ceil((right+play_start)/dt))  # include a point at the right display edge
    bins = np.arange(lo, hi+1, dtype=np.int64)
    filters = [("bin", ">=", lo), ("bin", "<=", hi)]
    haptic = read(hpath, ["bin"]+[f"{p}_j{j}" for p in ("dial_deg", "dialv_mean_dps") for j in range(1,7)], filters)
    robot = read(rpath, ["bin"]+[f"{p}_j{j}" for p in ("q_deg", "qd_dps") for j in range(1,7)], filters)
    hp, hv = matrix(haptic, "dial_deg", bins), matrix(haptic, "dialv_mean_dps", bins)
    rp, rv = matrix(robot, "q_deg", bins), matrix(robot, "qd_dps", bins)
    controller = read(DATA / "controller" / partition / suffix, ["t_rel_us", "practice_player"])
    meta.update(activePlayS=sum((r["t_end_us"]-r["t_start_us"])/1e6 for r in play if not r["paused"]),
                pausedPlayS=sum((r["t_end_us"]-r["t_start_us"])/1e6 for r in play if r["paused"]),
                configuredPlayS=finite(play[0]["countdown_start_s"]) if play else None)
    return dict(version=3, meta=meta, dt=dt, start=float(lo*dt-play_start), count=len(bins),
                bounds=bounds, view=[left,right], windowMs=index["windowMs"], maxViewS=MAX_VIEW_S,
                signals=dict(dialPosition=channels(hp), dialSpeed=channels(np.abs(hv)), lead=channels(np.abs(hp-rp)),
                             robotPosition=channels(rp), robotSpeed=channels(np.abs(rv))),
                phases=phases, practice=practice_intervals(controller,phases,play_start))


def main():
    """Serve the Node JSON-line protocol, or print a diagnostic index/side payload using documented CLI options."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--serve", action="store_true", help="persistent JSON-line protocol for the Node server")
    parser.add_argument("--index", action="store_true", help="print the available side-game library")
    parser.add_argument("--side", help="game_side key, e.g. 2026-08-09_14-47-00_a")
    parser.add_argument("--start", type=float, help="view start in seconds since play entry")
    parser.add_argument("--end", type=float, help="view end in seconds since play entry; at most 30 minutes after start")
    args = parser.parse_args()
    index, fingerprint = None, None  # refresh the small library whenever its producer manifest/catalog changes
    if not args.serve:
        index = library()
        print(json.dumps(side_payload(args.side,index,args.start,args.end) if args.side else index, allow_nan=False))
        return
    for line in sys.stdin:
        request = {}  # always return a matching error instead of killing the persistent reader
        try:
            request = json.loads(line)
            current = tuple((p.stat().st_mtime_ns,p.stat().st_size) if p.exists() else None
                            for p in (DATA/"manifest.parquet", CATALOG, DATA.parent/"intermediates.ini"))
            if current != fingerprint:
                index, fingerprint = library(), current
            result = index if request["type"] == "index" else side_payload(request["key"],index,request.get("start"),request.get("end"))
            print(json.dumps(dict(id=request["id"],result=result),separators=(",",":"),allow_nan=False),flush=True)
        except Exception as error:
            traceback.print_exc(file=sys.stderr)
            print(json.dumps(dict(id=request.get("id"),error=str(error))),flush=True)


if __name__ == "__main__":
    main()
