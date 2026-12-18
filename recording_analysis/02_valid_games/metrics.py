"""Layer 1 metrics and exact activity queries, with optional catalog final-score metadata.

From the repository root, with numpy and pyarrow installed:
    python recording_analysis/02_valid_games/metrics.py --build
    python recording_analysis/02_valid_games/metrics.py --build --force --workers 4
    python recording_analysis/02_valid_games/metrics.py --serve
Node uses --serve (one JSON request/reply per line). No SG fitting or raw-recording access occurs.
"""
from __future__ import annotations

import argparse
import configparser
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import time
import traceback

import numpy as np
import pyarrow.parquet as pq

HERE = Path(__file__).resolve().parent  # all generated files and saved settings stay inside this folder
SOURCE = HERE.parent / "01_intermediates"  # sole telemetry input; final scores use the optional catalog below
CATALOG = HERE.parent / "00_catalog" / "data" / "catalog.parquet"  # final ledger score per side; never infer it from weights
DATA = SOURCE / "data"
CACHE = HERE / "data"  # ignored, reproducible metrics and sorted speed distributions
INI = HERE / "valid_games.ini"  # explicit Save settings is the only browser write to a source-controlled file
VERSION = 1  # fixed-metric cache version; the lightweight score overlay does not rebuild speed distributions
METRICS = [
    ("total_score", "Total score", "points", "Score"),
    ("total_dial_travel_deg", "Total dial travel", "robot deg", "Movement"),
    *[(f"dial_travel_j{j}_deg", f"Dial J{j} travel", "robot deg", "Movement") for j in range(1, 7)],
    ("dominant_dial_share_pct", "Largest dial travel share", "%", "Movement"),
    ("active_share_pct", "Active-input share", "%", "Movement"),
    ("active_s", "Active-input duration", "s", "Movement"),
    ("dial_speed_p95_dps", "P95 dial speed", "physical dial deg/s", "Movement"),
    ("dial_speed_p98_dps", "P98 dial speed", "physical dial deg/s", "Movement"),
    ("lead_p95_deg", "P95 absolute lead", "robot deg", "Movement"),
    ("lead_p98_deg", "P98 absolute lead", "robot deg", "Movement"),
    ("robot_travel_deg", "Robot-joint travel", "deg", "Movement"),
    ("active_play_s", "Unpaused play duration", "s", "Timing"),
    ("configured_play_s", "Configured play duration", "s", "Timing"),
    ("duration_shortfall_s", "Duration shortfall", "s", "Timing"),
    ("practice_s", "Observed practice duration", "s", "Timing"),
    ("free_play_s", "Observed free-play duration", "s", "Timing"),
    ("time_to_free_s", "Unpaused time until free play", "s", "Timing"),
    ("paused_play_s", "Paused play duration", "s", "Timing"),
    ("pause_count", "Pause count", "count", "Timing"),
    ("recording_s", "Whole-recording duration", "s", "Timing"),
    ("position_coverage_pct", "Valid position coverage", "%", "Coverage and faults"),
    ("speed_coverage_pct", "Valid play-speed coverage", "%", "Coverage and faults"),
    ("controller_coverage_pct", "Known practice/free coverage", "%", "Coverage and faults"),
    ("fault_count", "Robot fault count", "count", "Coverage and faults"),
]  # identical ordered choices appear in both axis radio columns


def finite(value):
    """Convert scalar metrics to JSON-compatible numbers; unknown values remain null."""
    return float(value) if value is not None and math.isfinite(float(value)) else None


def read(path, columns=None):
    """Read projected primitive columns without directory partition inference; absent streams remain absent."""
    return pq.ParquetFile(path).read(columns=columns, use_threads=False) if path.exists() else None


def final_scores():
    """Read final per-side ledger totals from the optional catalog; preserve zero and unknown distinctly."""
    table = read(CATALOG, ["game_id", "side", "score_side_ledger"])
    return {f"{row['game_id']}_{row['side']}": finite(row["score_side_ledger"])
            for row in table.to_pylist()} if table is not None else {}


def fingerprint():
    """Identify the completed producer build and metric definition for generated-cache invalidation."""
    manifest = DATA / "manifest.parquet"
    if not manifest.exists():
        raise FileNotFoundError("Build/copy 01_intermediates/data/manifest.parquet first")
    stat = manifest.stat()
    producer = (SOURCE / "intermediates.ini").read_bytes()
    return hashlib.sha256(producer + f"{VERSION}:{stat.st_mtime_ns}:{stat.st_size}".encode()).hexdigest()


def producer_dt():
    """Use the producer's actual bin width, independent of classification thresholds."""
    cfg = configparser.ConfigParser()
    cfg.read(SOURCE / "intermediates.ini", encoding="utf-8")
    return cfg.getfloat("grid", "bin_ms") / 1000


def overlap_weights(starts, width, intervals):
    """Return exact overlap seconds for uniform bins or held observations against disjoint intervals."""
    ends = starts + width  # width may be a scalar bin duration or a per-observation hold duration
    weights = np.zeros(len(starts), dtype=float)
    for left, right in intervals:
        mask = (starts < right) & (ends > left)
        weights[mask] += np.maximum(0, np.minimum(ends[mask], right)-np.maximum(starts[mask], left))
    return weights


def position_travel(bins, positions, stage_ids):
    """Sum observed consecutive position differences per dial; gaps/unknown stages/stage changes never bridge.

    Called by build_side with mapped robot-degree positions. Pause changes retain the same stage ID.
    Returns NaN for an axis with no measurable pair, preserving unknown separately from zero travel.
    """
    adjacent = (np.diff(bins) == 1) & (stage_ids[:-1] >= 0) & (stage_ids[1:] == stage_ids[:-1])
    valid = adjacent[:, None] & np.isfinite(positions[:-1]) & np.isfinite(positions[1:])
    travel = np.where(valid, np.abs(np.diff(positions, axis=0)), 0).sum(axis=0)
    travel[~valid.any(axis=0)] = np.nan
    return travel


def controller_metrics(table, play, unpaused):
    """Measure fresh practice/free intervals; ignore early zero codes before the last recorded practice step.

    A code is held until the next observation, capped at 250 ms. Free entry may occur while paused;
    practice/free durations and time-to-entry use unpaused play. IDs are practice stages, not people.
    """
    empty = dict(entered_free=None, practice_s=None, free_play_s=None, time_to_free_s=None, _controller_s=0)
    if not play:
        return dict(entered_free=False, practice_s=0, free_play_s=0, time_to_free_s=None, _controller_s=0)
    if table is None or not len(table):
        return empty
    times = table["t_rel_us"].to_numpy() / 1e6
    players = table["practice_player"].to_numpy().astype(float)
    order = np.argsort(times, kind="stable")
    times, players = times[order], players[order]
    unique = np.r_[True, np.diff(times) > 0]
    times, players = times[unique], players[unique]
    ends = np.minimum(np.r_[times[1:], times[-1]+.25], times+.25)  # stale gaps never become free play
    starts = np.flatnonzero(np.r_[True, (players[1:] != players[:-1]) | (times[1:]-ends[:-1] > 1e-7)])
    last = np.r_[starts[1:]-1, len(times)-1]
    times, players, ends = times[starts], players[starts], ends[last]
    known = np.isfinite(players) & (players == np.floor(players)) & (players >= 0) & (players <= 6)
    in_play = overlap_weights(times, ends-times, play)
    running = overlap_weights(times, ends-times, unpaused)
    practice = known & (players >= 1) & (in_play > 0)
    last_practice = float(np.max(times[practice])) if practice.any() else -math.inf
    free = known & (players == 0) & (times > last_practice) & (in_play > 0)
    if not np.any(known & (in_play > 0)):
        return empty
    entry = None
    if free.any():
        entry = min(max(times[i], left) for i in np.flatnonzero(free)
                    for left, right in play if times[i] < right and ends[i] > left)
    elapsed = sum(max(0, min(right, entry)-left) for left, right in unpaused) if entry is not None else None
    return dict(entered_free=bool(free.any()), practice_s=float(running[practice].sum()),
                free_play_s=float(running[free].sum()), time_to_free_s=elapsed,
                _controller_s=float(running[known].sum()))


@lru_cache(maxsize=16)
def state_rows(game):
    """Reuse tiny shared state tables for adjacent sides during a build; cleared when producer changes."""
    date, clock = game.split("_")
    table = read(DATA / "state_intervals" / f"date={date}" / f"{clock}.parquet")
    return sorted(table.to_pylist(), key=lambda row: row["seg_idx"]) if table is not None else []


def quantiles(values, weights):
    """Return duration-weighted empirical P95/P98; every valid unpaused-play bin contributes its overlap."""
    valid = np.isfinite(values) & (weights > 0)
    if not valid.any():
        return None, None
    order = np.argsort(values[valid], kind="stable")
    sorted_values, cumulative = values[valid][order], np.cumsum(weights[valid][order])
    return tuple(float(sorted_values[min(np.searchsorted(cumulative, q*cumulative[-1]), len(order)-1)]) for q in (.95, .98))


def build_side(task):
    """Aggregate one manifest side using only Layer 1; return scalar metrics plus its sorted any-dial speeds."""
    game, side, robot_stats, dt = task
    row = dict(game_id=game, side=side, key=f"{game}_{side}")
    row.update({name: None for name, _, _, _ in METRICS})
    row.update(entered_free=None, _valid_speed_s=0, _cdf_corrections=[])
    date, clock = game.split("_")
    partition, suffix = f"date={date}", f"{clock}_{side}.parquet"
    states = state_rows(game)
    if not states:
        return row, np.empty(0, dtype=np.float32)
    play = [(s["t_start_us"]/1e6, s["t_end_us"]/1e6) for s in states if s["stage"] == "play"]
    unpaused = [(s["t_start_us"]/1e6, s["t_end_us"]/1e6) for s in states if s["stage"] == "play" and not s["paused"]]
    first, last = states[0]["t_start_us"]/1e6, max(s["t_end_us"] for s in states)/1e6
    active_s = sum(b-a for a,b in unpaused)
    configured = next((finite(s["countdown_start_s"]) for s in states if s["stage"] == "play"), None)
    row.update(active_play_s=active_s, configured_play_s=configured,
               duration_shortfall_s=configured-active_s if configured is not None else None,
               paused_play_s=sum(b-a for a,b in play)-active_s,
               pause_count=sum(s["stage"] == "play" and s["paused"] for s in states), recording_s=last-first)
    controller = read(DATA / "controller" / partition / suffix, ["t_rel_us", "practice_player"])
    control = controller_metrics(controller, play, unpaused)
    row.update({k:v for k,v in control.items() if not k.startswith("_")})
    row["controller_coverage_pct"] = 100*control["_controller_s"]/active_s if active_s > 0 else None
    distances = [robot_stats.get(f"travel_rad_j{j}") for j in range(1,7)]
    row["robot_travel_deg"] = finite(sum(distances)*180/np.pi) if all(v is not None for v in distances) else None
    row["fault_count"] = robot_stats.get("n_fault_episodes")
    haptic = read(DATA / "haptic_20hz" / partition / suffix,
                  ["bin"]+[f"{prefix}_j{j}" for prefix in ("dial_deg", "dialv_mean_dps") for j in range(1,7)])
    if haptic is None or not len(haptic):
        return row, np.empty(0, dtype=np.float32)
    bins = haptic["bin"].to_numpy().astype(np.int64)
    times = bins*dt
    positions = np.column_stack([haptic[f"dial_deg_j{j}"].to_numpy() for j in range(1,7)]).astype(float)
    speed = np.column_stack([haptic[f"dialv_mean_dps_j{j}"].to_numpy() for j in range(1,7)])
    weights = overlap_weights(times, dt, unpaused)
    whole = overlap_weights(times, dt, [(first,last)])
    state_starts = np.array([s["t_start_us"]/1e6 for s in states])
    state_ends = np.array([s["t_end_us"]/1e6 for s in states])
    stages = np.array([s["stage"] for s in states])
    epochs = np.cumsum(np.r_[True, stages[1:] != stages[:-1]])  # pauses keep the same stage epoch
    ix = np.searchsorted(state_starts, times, side="right")-1
    safe = np.clip(ix,0,len(states)-1)
    stage_ids = np.where((ix >= 0) & (times < state_ends[safe]), epochs[safe], -1)
    travel = position_travel(bins, positions, stage_ids)
    for j in range(6):
        row[f"dial_travel_j{j+1}_deg"] = finite(travel[j])
    total = finite(travel.sum())
    row.update(total_dial_travel_deg=total,
               dominant_dial_share_pct=float(travel.max()/total*100) if total is not None and total > 0 else None,
               position_coverage_pct=100*whole[np.isfinite(positions).all(axis=1)].sum()/(last-first) if last > first else None)
    valid = np.isfinite(speed).all(axis=1) & (weights > 0)
    maximum = np.max(np.abs(speed), axis=1)
    row["dial_speed_p95_dps"],row["dial_speed_p98_dps"] = quantiles(maximum, np.where(valid,weights,0))
    row["_valid_speed_s"] = float(weights[valid].sum())
    row["speed_coverage_pct"] = 100*row["_valid_speed_s"]/active_s if active_s > 0 else None
    partial = valid & (np.abs(weights-dt) > 1e-8)
    row["_cdf_corrections"] = list(zip(maximum[partial].astype(float).tolist(), (weights[partial]-dt).tolist()))
    robot = read(DATA / "robot_20hz" / partition / suffix, ["bin"]+[f"q_deg_j{j}" for j in range(1,7)])
    if robot is not None and len(robot):
        robot_bins = robot["bin"].to_numpy()
        ri = np.searchsorted(robot_bins,bins)
        aligned = ri < len(robot_bins)
        ri = np.minimum(ri,len(robot_bins)-1)
        aligned &= robot_bins[ri] == bins
        q = np.column_stack([robot[f"q_deg_j{j}"].to_numpy()[ri] for j in range(1,7)]).astype(float)
        lead = np.abs(positions-q)
        lead_valid = aligned & np.isfinite(lead).all(axis=1)
        row["lead_p95_deg"], row["lead_p98_deg"] = quantiles(lead.max(axis=1), np.where(lead_valid,weights,0))
    return row, np.sort(maximum[valid]).astype(np.float32)


def atomic_json(path, value):
    """Publish small progress/config-cache JSON atomically so HTTP readers never see a partial file."""
    temporary = path.with_suffix(path.suffix+".tmp")
    temporary.write_text(json.dumps(value, separators=(",",":"), allow_nan=False), encoding="utf-8")
    os.replace(temporary,path)


def build(force=False, workers=4):
    """Stream deterministic per-side metrics/CDFs to ignored cache files; publish the stamp last."""
    CACHE.mkdir(exist_ok=True)
    signature = fingerprint()
    stamp = CACHE / "stamp.json"
    if not force and stamp.exists() and json.loads(stamp.read_text())["fingerprint"] == signature and all((CACHE/p).exists() for p in ("rows.json","speeds.f32")):
        return
    state_rows.cache_clear()
    manifest = read(DATA/"manifest.parquet",["dataset","game_id","side","stats","status"]).to_pylist()
    units = sorted({(r["game_id"],r["side"]) for r in manifest if r["dataset"] == "haptic_20hz"})
    robot = {(r["game_id"],r["side"]):json.loads(r["stats"]) for r in manifest if r["dataset"] == "robot_20hz" and r["status"] in ("built","skipped")}
    dt = producer_dt()
    tasks = [(game,side,robot.get((game,side),{}),dt) for game,side in units]
    rows, offset = [], 0
    started = time.monotonic()
    atomic_json(CACHE/"progress.json",dict(done=0,total=len(tasks),building=True))
    with tempfile.TemporaryDirectory(prefix="build_",dir=CACHE) as scratch:
        scratch = Path(scratch).resolve()  # owned temporary files remain strictly inside the generated cache directory
        assert scratch.is_relative_to(CACHE.resolve())
        with (scratch/"speeds.f32").open("wb") as stream, ThreadPoolExecutor(max_workers=workers) as pool:
            for count,(row,values) in enumerate(pool.map(build_side,tasks),1):
                row.update(_cdf_start=offset,_cdf_count=len(values))
                values.tofile(stream)
                offset += len(values)
                rows.append(row)
                if count % 50 == 0 or count == len(tasks):
                    atomic_json(CACHE/"progress.json",dict(done=count,total=len(tasks),building=True,elapsedS=time.monotonic()-started))
        if fingerprint() != signature:
            raise RuntimeError("Layer 1 changed during preparation; retry after its build finishes")
        (scratch/"rows.json").write_text(json.dumps(rows,separators=(",",":"),allow_nan=False),encoding="utf-8")
        for name in ("rows.json","speeds.f32"):
            os.replace(scratch/name,CACHE/name)
    atomic_json(stamp,dict(fingerprint=signature,version=VERSION,dt=dt,sides=len(rows),samples=offset))
    atomic_json(CACHE/"progress.json",dict(done=len(rows),total=len(rows),building=False,elapsedS=time.monotonic()-started))


class Explorer:
    """Own warm cached summaries and a memory-mapped CDF; Node requests only side-level scalar results."""

    def __init__(self):
        """Defer the potentially expensive first build until a data request, keeping health/settings fast."""
        self.signature = None
        self.rows = []
        self.speeds = None
        self.dt = None
        self.scores = {}  # small metadata lookup, independent of the large generated speed cache
        self.score_signature = None  # catalog size/mtime invalidates only the score lookup

    def data(self, threshold):
        """Evaluate an arbitrary strict any-dial threshold using binary searches and partial-bin corrections."""
        if not math.isfinite(threshold) or threshold < 0:
            raise ValueError("Speed threshold must be finite and nonnegative")
        signature = fingerprint()
        if signature != self.signature:
            self.speeds = None  # release the previous mapping before replacing stale generated files on Windows
            build()
            self.rows = json.loads((CACHE/"rows.json").read_text(encoding="utf-8"))
            self.speeds = np.memmap(CACHE/"speeds.f32",dtype=np.float32,mode="r") if (CACHE/"speeds.f32").stat().st_size else np.empty(0,dtype=np.float32)
            self.dt = producer_dt()
            self.signature = signature
        score_stat = CATALOG.stat() if CATALOG.exists() else None
        score_signature = (score_stat.st_mtime_ns, score_stat.st_size) if score_stat is not None else None
        if score_signature != self.score_signature:
            self.scores = final_scores()
            self.score_signature = score_signature
        output = []
        for stored in self.rows:
            row = {key:value for key,value in stored.items() if not key.startswith("_")}
            row["total_score"] = self.scores.get(row["key"])  # metadata overlay keeps existing cached positions/speeds intact
            start,count = stored["_cdf_start"],stored["_cdf_count"]
            values = self.speeds[start:start+count]
            above = count-int(np.searchsorted(values,threshold,side="right"))
            active = above*self.dt + sum(correction for value,correction in stored["_cdf_corrections"] if value > threshold)
            valid = stored["_valid_speed_s"]
            row.update(active_s=float(max(0,min(valid,active))) if valid > 0 else None,
                       active_share_pct=float(max(0,min(100,active/valid*100))) if valid > 0 else None)
            output.append(row)
        return dict(rows=output, speedDps=threshold, fingerprint=signature,
                    metrics=[dict(id=k,label=label,unit=unit,group=group) for k,label,unit,group in METRICS])


def settings(value=None):
    """Read or strictly validate/save only the agreed INI fields; called by the local Node settings API."""
    schema = {"not_free_play":{"enabled":bool,"min_free_play_s":float},
              "short_duration":{"enabled":bool,"shortfall_s":float},
              "low_travel":{"enabled":bool,"min_robot_deg":float},
              "low_interval":{"enabled":bool,"speed_dps":float,"min_percent":float},
              "scatter":{"x":str,"y":str,"x_scale":str,"y_scale":str}}
    cfg = configparser.ConfigParser()
    cfg.read(INI,encoding="utf-8")
    if value is None:
        return {section:{key:cfg.getboolean(section,key) if kind is bool else kind(cfg[section][key]) for key,kind in fields.items()} for section,fields in schema.items()}
    if not isinstance(value,dict) or set(value) != set(schema):
        raise ValueError("Unexpected settings sections")
    for section,fields in schema.items():
        if not isinstance(value[section],dict) or set(value[section]) != set(fields):
            raise ValueError(f"Unexpected settings in {section}")
        for key,kind in fields.items():
            item = value[section][key]
            if kind is bool and not isinstance(item,bool):
                raise ValueError("Rule switches must be boolean")
            if kind is float and (isinstance(item,bool) or not isinstance(item,(int,float)) or not math.isfinite(item) or item < 0):
                raise ValueError("Thresholds must be finite and nonnegative")
            if kind is str and not isinstance(item,str):
                raise ValueError("Axis settings must be strings")
            cfg[section][key] = str(item).lower() if kind is bool else str(item)
    keys = {r[0] for r in METRICS}
    if value["scatter"]["x"] not in keys or value["scatter"]["y"] not in keys:
        raise ValueError("Unknown scatter metric")
    if any(value["scatter"][key] not in ("linear","log1p") for key in ("x_scale","y_scale")) or value["low_interval"]["min_percent"] > 100:
        raise ValueError("Invalid scale or percentage")
    temporary = INI.with_suffix(".ini.tmp")
    with temporary.open("w",encoding="utf-8") as stream:
        stream.write("; Saved exploratory settings. Enabled exclusion rules combine with OR.\n")
        cfg.write(stream)
    os.replace(temporary,INI)
    return settings()


def main():
    """CLI build or persistent Node protocol; source files remain read-only except explicit settings saves."""
    parser = argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--build",action="store_true",help="prepare summaries and sorted speed distributions")
    parser.add_argument("--force",action="store_true",help="rebuild generated summaries even when current")
    parser.add_argument("--workers",type=int,default=4,help="parallel side readers; reduce to 1 on limited machines")
    parser.add_argument("--serve",action="store_true",help="persistent JSON-line protocol used by Node")
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("workers must be positive")
    if not args.serve:
        build(args.force,args.workers)
        print((CACHE/"stamp.json").read_text())
        return
    explorer = Explorer()
    for line in sys.stdin:
        request = {}
        try:
            request = json.loads(line)
            if request["type"] == "data":
                result = explorer.data(float(request["speed"]))
            elif request["type"] == "settings":
                result = settings(request.get("value"))
            else:
                raise ValueError("Unknown request type")
            print(json.dumps(dict(id=request["id"],result=result),separators=(",",":"),allow_nan=False),flush=True)
        except Exception as error:
            traceback.print_exc(file=sys.stderr)
            CACHE.mkdir(exist_ok=True)
            atomic_json(CACHE/"progress.json",dict(building=False,error=str(error)))
            print(json.dumps(dict(id=request.get("id"),error=str(error))),flush=True)


if __name__ == "__main__":
    main()
