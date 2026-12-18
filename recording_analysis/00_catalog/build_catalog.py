"""00_catalog: one row per (game, side) describing what raw data exists and what the ledgers say.

Reads (read-only): recordings/games_index.csv, recordings/external_media_index.csv and the folder
tree recordings/games/<date>/<time>/. Writes `00_catalog/data/catalog.parquet` (+ `catalog.csv`).
Layer 1 (`01_intermediates`) takes its list of units from this table.

Run (from the repo root, conda env `game`):
    C:\\Users\\yck01\\miniconda3\\envs\\game\\python.exe recording_analysis\\00_catalog\\build_catalog.py
    ... build_catalog.py --games 2026-07-11_16-03-08,2026-08-18_11-10-21    # quick check of 2 games
    ... build_catalog.py --limit 50                                         # first 50 game keys only
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ra_common import paths, rawio  # noqa: E402

NUM_MICS = 6  # microphones per team: audio/<side><1..6>/
GAMEPLAY_FILES = ("game_controller", "haptic", "robot_actual", "weight")  # per-side parquet files
LEDGER_DIST_COLS = 6  # joint1..6 distance columns per side in the ledger


def read_csv_rows(path: Path) -> list[dict[str, str]]:
    """Read a CSV into a list of dicts (utf-8-sig so a BOM never corrupts the first header)."""
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def file_size(path: Path) -> int | None:
    """Return the file size in bytes, or None if the file does not exist."""
    try:
        return path.stat().st_size
    except OSError:
        return None


def to_float(text: str | None) -> float | None:
    """Parse a CSV cell to float, returning None for empty/invalid cells."""
    try:
        return float(text) if text not in (None, "") else None
    except ValueError:
        return None


def local_clock(iso_text: str | None) -> tuple[float | None, int | None]:
    """Return (local hour-of-day as a float, weekday Mon=0) from an ISO timestamp with offset."""
    if not iso_text:
        return None, None
    try:
        dt = datetime.fromisoformat(iso_text)
    except ValueError:
        return None, None
    return dt.hour + dt.minute / 60 + dt.second / 3600, dt.weekday()


def side_rows(gid: str, folder: Path | None, ledger: dict | None, ext: dict | None) -> list[dict]:
    """Build the two (side a, side b) catalog rows of one game.

    Args:
        gid: Game key `YYYY-MM-DD_HH-MM-SS`.
        folder: Raw game folder, or None if the ledger lists a game that is not on disk.
        ledger: The `games_index.csv` row for this game, or None if absent.
        ext: The `external_media_index.csv` row for this game, or None if absent.

    Returns:
        Two dicts, one per side, with file presence/sizes, ledger values and media status.
    """
    date, time = paths.split_game_id(gid)
    hour, weekday = local_clock((ledger or {}).get("play_entered_at"))
    state_path = folder / "state_global.parquet" if folder else None
    rows = []
    for side in paths.SIDES:
        other = "b" if side == "a" else "a"
        row: dict = {
            "game_id": gid, "date": date, "time": time, "side": side,
            "in_ledger": ledger is not None,
            "folder_exists": folder is not None,
            "profile_name": (ledger or {}).get("profile_name"),
            "tutorial_entered_at": (ledger or {}).get("tutorial_entered_at"),
            "play_entered_at": (ledger or {}).get("play_entered_at"),
            "play_ended_at": (ledger or {}).get("play_ended_at"),
            "play_start_local_hour": hour,  # hour-of-day in HK local time (ledger string offset)
            "weekday": weekday,  # Monday = 0
            "total_game_time_ledger_s": to_float((ledger or {}).get("total_game_time_s")),
            "score_side_ledger": to_float((ledger or {}).get(f"score_{side}")),
            "score_other_ledger": to_float((ledger or {}).get(f"score_{other}")),
        }
        for j in range(1, LEDGER_DIST_COLS + 1):
            row[f"dist_ledger_rad_j{j}"] = to_float((ledger or {}).get(f"{side}_joint{j}_distance_rad"))
        row["bytes_state_global"] = file_size(state_path) if state_path else None
        side_dir = folder / side if folder else None
        gp_paths = [state_path] if state_path else []
        for name in GAMEPLAY_FILES:
            p = side_dir / f"{name}.parquet" if side_dir else None
            row[f"bytes_{name}"] = file_size(p) if p else None
            if p:
                gp_paths.append(p)
        sk_dir = folder / "skeleton" / side if folder else None
        for name in ("frames", "skeleton"):
            row[f"bytes_skeleton_{name}"] = file_size(sk_dir / f"{name}.parquet") if sk_dir else None
        row["bytes_video_mp4"] = file_size(sk_dir / "video.mp4") if sk_dir else None
        n_mics = 0
        raw_flac = 0
        for n in range(1, NUM_MICS + 1):
            mic_dir = folder / "audio" / f"{side}{n}" if folder else None
            vad = file_size(mic_dir / "vad.parquet") if mic_dir else None
            lld = file_size(mic_dir / "opensmile_lld.parquet") if mic_dir else None
            row[f"bytes_audio_vad_m{n}"] = vad
            row[f"bytes_audio_lld_m{n}"] = lld
            row[f"mic_ok_m{n}"] = bool(vad and lld)  # both feature files present
            n_mics += int(bool(vad and lld))
            raw_flac += (file_size(mic_dir / "audio.flac") if mic_dir else None) or 0
        row["n_mics_ok"] = n_mics
        row["bytes_audio_flac"] = raw_flac or None
        row["ext_in_index"] = ext is not None
        row["ext_skeleton_status"] = (ext or {}).get("skeleton_status")
        row["ext_audio_status"] = (ext or {}).get("audio_status")
        row["ext_raw_video"] = (ext or {}).get("raw_video")
        row["ext_raw_audio"] = (ext or {}).get("raw_audio")
        row["ext_devices_missing"] = (ext or {}).get("devices_missing")
        row["fp_gameplay"] = rawio.files_fingerprint(gp_paths) if gp_paths else None
        rows.append(row)
    return rows


def main() -> None:
    """CLI entry: build the catalog and write parquet + csv under 00_catalog/data/."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--games", default="", help="comma list of game_ids to catalog (default: all)")
    ap.add_argument("--limit", type=int, default=0, help="keep only the first N game keys (0 = all)")
    args = ap.parse_args()

    ledger_rows = read_csv_rows(paths.LEDGER_CSV)
    ledger: dict[str, dict] = {}
    dup_keys = 0
    for r in ledger_rows:
        gid = paths.game_id(r["date"], r["time"])
        dup_keys += gid in ledger
        ledger[gid] = r  # later duplicates win; counted below
    ext = {paths.game_id(r["date"], r["time"]): r for r in read_csv_rows(paths.EXTERNAL_MEDIA_CSV)}
    folders = dict(paths.list_game_folders())

    keys = sorted(set(ledger) | set(folders))
    if args.games:
        wanted = set(args.games.split(","))
        keys = [k for k in keys if k in wanted]
    if args.limit:
        keys = keys[: args.limit]

    rows: list[dict] = []
    for i, gid in enumerate(keys, 1):
        rows.extend(side_rows(gid, folders.get(gid), ledger.get(gid), ext.get(gid)))
        if i % 500 == 0:
            print(f"  cataloged {i}/{len(keys)} games", flush=True)
    df = pd.DataFrame(rows)
    out_dir = paths.stage_data_dir("00_catalog")
    df.to_parquet(out_dir / "catalog.parquet", index=False, compression="zstd")
    df.to_csv(out_dir / "catalog.csv", index=False)

    games = df.drop_duplicates("game_id")
    print(f"games: {len(games)}  rows(game x side): {len(df)}")
    print(f"ledger rows: {len(ledger_rows)} (duplicate keys: {dup_keys})")
    print(f"in ledger & on disk: {int((games.in_ledger & games.folder_exists).sum())}")
    print(f"ledger only (no folder): {int((games.in_ledger & ~games.folder_exists).sum())}")
    print(f"folder only (not in ledger): {int((~games.in_ledger & games.folder_exists).sum())}")
    print(f"games with external-media row: {int(games.ext_in_index.sum())}")
    print(f"wrote {out_dir / 'catalog.parquet'}")


if __name__ == "__main__":
    main()
