"""01_intermediates: build the Layer-1 datasets (raw parquet -> compact, typed, time-aligned parquet).

Reads the unit list from `00_catalog/data/catalog.parquet` and the raw files under `recordings/`
(read-only). Writes `01_intermediates/data/<dataset>/date=YYYY-MM-DD/<time>[_<side>].parquet`, a
`manifest.parquet`/`manifest.csv` (one row per output file with row counts, sizes, stats) and
`errors.csv`. Outputs are stamped with (builder version, ini-section hash, raw-input fingerprint);
a rerun rebuilds only stale units, so it is cheap to resume or extend.

Datasets (`--datasets` names): state_intervals, haptic_20hz, robot_20hz (+fault_events), controller,
weight_b3 (bucket B3 only; see recording_analysis/missing_weight_data.md), skeleton (skeleton_frames + skeleton_detections), audio_10hz, fault_windows
(fault_win_robot/haptic/controller; needs robot_20hz built first, which the default order does).

Run (from the repo root, conda env `game`; PY = C:\\Users\\yck01\\miniconda3\\envs\\game\\python.exe):
    # pilot: 2 known games + ~30 evenly spaced games, 4 workers
    PY recording_analysis\\01_intermediates\\build_intermediates.py --sample 30 --games 2026-07-11_16-03-08,2026-08-18_11-10-21 --workers 4
    # rebuild one dataset for a handful of games after changing its ini section / builder version
    PY recording_analysis\\01_intermediates\\build_intermediates.py --datasets robot_20hz,fault_windows --limit 50 --force
    # rebuild only the weight_b3 dataset for all games
    PY recording_analysis\\01_intermediates\\build_intermediates.py --datasets weight_b3 --workers 12 --force
    # full run, everything stale or missing (resumable; Ctrl-C and rerun is safe)
    PY recording_analysis\\01_intermediates\\build_intermediates.py --workers 8
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
from tqdm import tqdm  # noqa: E402

import l1_motion, l1_other, l1_state  # noqa: E402
from l1_core import Context, Dataset, Unit, out_path  # noqa: E402
from ra_common import config, paths, rawio, stamp  # noqa: E402

STAGE = "01_intermediates"
INI_PATH = HERE / "intermediates.ini"

# Registry in build order (fault_windows must come after robot_20hz, which writes fault_events).
DATASETS: list[Dataset] = [
    Dataset("state_intervals", "game", "1", ("grid",), l1_state.inputs, l1_state.build,
            ("state_intervals",)),
    Dataset("haptic_20hz", "side", "2", ("grid", "haptic_20hz", "sg_speed"), l1_motion.haptic_inputs,
            l1_motion.build_haptic, ("haptic_20hz",)),
    Dataset("robot_20hz", "side", "2", ("grid", "robot_20hz", "fault_events", "sg_speed"), l1_motion.robot_inputs,
            l1_motion.build_robot, ("robot_20hz", "fault_events")),
    Dataset("controller", "side", "1", ("grid",), l1_motion.controller_inputs,
            l1_motion.build_controller, ("controller",)),
    Dataset("weight_b3", "game", "1", ("grid", "weight_b3"), l1_other.weight_inputs, l1_other.build_weight,
            ("weight_b3",)),
    Dataset("skeleton", "side", "1", ("skeleton",), l1_other.skeleton_inputs, l1_other.build_skeleton,
            ("skeleton_frames", "skeleton_detections")),
    Dataset("audio_10hz", "side", "1", ("audio_10hz",), l1_other.audio_inputs, l1_other.build_audio,
            ("audio_10hz",)),
    Dataset("fault_windows", "side", "1", ("grid", "fault_windows"), l1_other.fault_windows_inputs,
            l1_other.build_fault_windows,
            ("fault_win_robot", "fault_win_haptic", "fault_win_controller")),
]
BY_NAME = {d.name: d for d in DATASETS}

_CTX: Context | None = None  # per-process cache of the parsed ini


def get_context(out_root: Path) -> Context:
    """Parse the ini once per process and return the shared build `Context`."""
    global _CTX
    if _CTX is None:
        cfg = config.load_ini(INI_PATH)
        _CTX = Context(cfg=cfg, out_root=out_root,
                       bin_ns=int(cfg.getfloat("grid", "bin_ms") * 1_000_000),
                       max_gap_s=cfg.getfloat("grid", "max_interp_gap_s"))
    return _CTX


def run_unit(task: tuple[str, str | None, str, list[str], str, bool]) -> list[dict]:
    """Worker: build (or skip) every requested dataset for ONE unit and return status rows.

    Called by the pool as `run_unit((game_id, side_or_None, folder, dataset_names, out_root, force))`.
    Returns one dict per output file with `status` in {built, skipped, no_input, error}.
    """
    gid, side, folder, names, out_root_s, force = task
    out_root = Path(out_root_s)
    ctx = get_context(out_root)
    unit = Unit(gid, side, Path(folder))
    rows: list[dict] = []
    for name in names:
        ds = BY_NAME[name]
        t_start = time.perf_counter()
        base = {"game_id": gid, "side": side or ""}
        try:
            fp = rawio.files_fingerprint(ds.inputs(unit, ctx))
            ph = config.params_hash(ctx.cfg, *ds.sections)
            primary = out_path(out_root, ds.outputs[0], unit)
            if not force and stamp.is_current(primary, ds.version, ph, fp):
                for o in ds.outputs:
                    s = stamp.read_stamp(out_path(out_root, o, unit))
                    if s:
                        rows.append({**base, "dataset": o, "status": "skipped", "n_rows": s["n_rows"],
                                     "bytes": out_path(out_root, o, unit).stat().st_size,
                                     "stats": json.dumps(s["extra"]), "seconds": 0.0})
                continue
            result = ds.build(unit, ctx)
            if not result:
                for o in ds.outputs:  # nothing to build now: drop any stale output
                    out_path(out_root, o, unit).unlink(missing_ok=True)
                rows.append({**base, "dataset": ds.outputs[0], "status": "no_input", "n_rows": 0,
                             "bytes": 0, "stats": "{}", "seconds": time.perf_counter() - t_start})
                continue
            secs = time.perf_counter() - t_start
            for o in reversed(ds.outputs):  # primary is written LAST: it is the completion marker
                path = out_path(out_root, o, unit)
                if o in result:
                    table, extra = result[o]
                    size = stamp.write_table(table, path, version=ds.version, params=ph,
                                             fingerprint=fp, extra=extra)
                    rows.append({**base, "dataset": o, "status": "built", "n_rows": table.num_rows,
                                 "bytes": size, "stats": json.dumps(extra, default=float), "seconds": secs})
                else:
                    path.unlink(missing_ok=True)
        except Exception:  # keep going; the error is reported in errors.csv
            rows.append({**base, "dataset": ds.outputs[0], "status": "error", "n_rows": 0, "bytes": 0,
                         "stats": json.dumps({"error": traceback.format_exc()[-600:]}),
                         "seconds": time.perf_counter() - t_start})
    return rows


def select_units(args: argparse.Namespace, names: list[str]) -> list[tuple]:
    """Turn the catalog + CLI selection into worker tasks `(gid, side, folder, datasets, out_root, force)`."""
    cat = pd.read_parquet(paths.stage_data_dir("00_catalog") / "catalog.parquet")
    cat = cat[cat.folder_exists].sort_values(["game_id", "side"])
    game_ids = list(dict.fromkeys(cat.game_id))
    picked: list[str] = []
    if args.games:
        picked += [g for g in args.games.split(",") if g in set(game_ids)]
    if args.sample:  # evenly spaced across the whole date range
        step = max(len(game_ids) // args.sample, 1)
        picked += game_ids[::step][: args.sample]
    if args.limit:
        picked += game_ids[: args.limit]
    if picked:
        game_ids = sorted(set(picked))
    keep = set(game_ids)
    cat = cat[cat.game_id.isin(keep)]
    out_root = paths.stage_data_dir(STAGE)
    game_ds = [n for n in names if BY_NAME[n].per == "game"]
    side_ds = [n for n in names if BY_NAME[n].per == "side"]
    tasks: list[tuple] = []
    if game_ds:
        for gid in game_ids:
            tasks.append((gid, None, str(paths.game_dir(gid)), game_ds, str(out_root), args.force))
    for r in cat.itertuples(index=False):
        todo = []
        for n in side_ds:
            if n == "skeleton" and pd.isna(r.bytes_skeleton_frames) and pd.isna(r.bytes_skeleton_skeleton):
                continue  # no skeleton files for this team
            if n == "audio_10hz" and r.n_mics_ok == 0:
                continue
            todo.append(n)
        if todo:
            tasks.append((r.game_id, r.side, str(paths.game_dir(r.game_id)), todo, str(out_root), args.force))
    return tasks


def update_manifest(rows: list[dict], out_root: Path) -> pd.DataFrame:
    """Merge this run's status rows into `manifest.parquet` (latest row per output/game/side wins)."""
    new = pd.DataFrame(rows)
    path = out_root / "manifest.parquet"
    if path.exists():
        new = pd.concat([pd.read_parquet(path), new], ignore_index=True)
    new = new.drop_duplicates(["dataset", "game_id", "side"], keep="last")
    new.to_parquet(path, index=False, compression="zstd")
    new.drop(columns=["stats"]).to_csv(out_root / "manifest.csv", index=False)
    return new


def main() -> None:
    """CLI entry point; see the module docstring for typical invocations."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--datasets", default="", help="comma list (default: all, in dependency order)")
    ap.add_argument("--games", default="", help="comma list of game_ids to include")
    ap.add_argument("--sample", type=int, default=0, help="add N evenly spaced games (pilot)")
    ap.add_argument("--limit", type=int, default=0, help="add the first N games")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    ap.add_argument("--force", action="store_true", help="rebuild even if outputs look current")
    args = ap.parse_args()

    names = [d.name for d in DATASETS]
    if args.datasets:
        want = args.datasets.split(",")
        bad = [w for w in want if w not in BY_NAME]
        if bad:
            sys.exit(f"unknown datasets {bad}; choose from {names}")
        names = [n for n in names if n in want]
    tasks = select_units(args, names)
    print(f"datasets={names} units={len(tasks)} workers={args.workers} force={args.force}", flush=True)

    out_root = paths.stage_data_dir(STAGE)
    t0 = time.perf_counter()
    rows: list[dict] = []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futs = [pool.submit(run_unit, t) for t in tasks]
        for f in tqdm(as_completed(futs), total=len(futs), unit="unit"):
            rows.extend(f.result())
    man = update_manifest(rows, out_root)

    df = pd.DataFrame(rows)
    print(f"\nelapsed {time.perf_counter() - t0:.1f}s")
    print(df.groupby(["dataset", "status"]).agg(files=("bytes", "size"), MB=("bytes", lambda s: s.sum() / 1e6),
                                               sec=("seconds", "sum")).round(2).to_string())
    err = df[df.status == "error"]
    (out_root / "errors.csv").unlink(missing_ok=True)  # never leave a previous run's errors behind
    if len(err):
        err.to_csv(out_root / "errors.csv", index=False)
        print(f"\n{len(err)} errors (see errors.csv); first: {err.iloc[0].game_id} {err.iloc[0].side} "
              f"{err.iloc[0].dataset} {err.iloc[0].stats[:300]}")
    tot = man[man.status != "no_input"].groupby("dataset").bytes.sum() / 1e9
    print("\nmanifest total GB per dataset:\n" + tot.round(3).to_string())


if __name__ == "__main__":
    main()
