"""Filesystem layout helpers shared by all recording_analysis stages.

Used as `from ra_common import paths`; every stage script resolves its own `data/` folder and the
raw `recordings/` folder through this module so nothing hard-codes absolute paths.
"""
from __future__ import annotations

from pathlib import Path

ANALYSIS_DIR = Path(__file__).resolve().parents[1]  # recording_analysis/
REPO_ROOT = ANALYSIS_DIR.parent  # repo root (contains recordings/, config/, src/)
RECORDINGS_DIR = REPO_ROOT / "recordings"  # raw logs, read-only for every stage
GAMES_DIR = RECORDINGS_DIR / "games"  # recordings/games/<date>/<time>/
LEDGER_CSV = RECORDINGS_DIR / "games_index.csv"  # one row per game (written by the recorder)
EXTERNAL_MEDIA_CSV = RECORDINGS_DIR / "external_media_index.csv"  # one row per game with media pulls

SIDES = ("a", "b")  # team folders inside each game folder


def stage_dir(stage_name: str) -> Path:
    """Return `recording_analysis/<stage_name>/` (e.g. `stage_dir("01_intermediates")`)."""
    return ANALYSIS_DIR / stage_name


def stage_data_dir(stage_name: str) -> Path:
    """Return the gitignored output folder `recording_analysis/<stage_name>/data/`, creating it."""
    path = stage_dir(stage_name) / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def game_id(date: str, time: str) -> str:
    """Build the canonical game key `YYYY-MM-DD_HH-MM-SS` from the folder names (HK local time)."""
    return f"{date}_{time}"


def split_game_id(gid: str) -> tuple[str, str]:
    """Inverse of `game_id`: `"2026-08-18_11-10-21"` -> `("2026-08-18", "11-10-21")`."""
    date, time = gid.split("_", 1)
    return date, time


def game_dir(gid: str) -> Path:
    """Return the raw folder of a game, e.g. `recordings/games/2026-08-18/11-10-21`."""
    date, time = split_game_id(gid)
    return GAMES_DIR / date / time


def list_game_folders() -> list[tuple[str, Path]]:
    """List every `recordings/games/<date>/<time>/` folder as sorted `(game_id, path)` pairs."""
    out: list[tuple[str, Path]] = []
    if not GAMES_DIR.is_dir():
        return out
    for date_dir in sorted(p for p in GAMES_DIR.iterdir() if p.is_dir()):
        for time_dir in sorted(p for p in date_dir.iterdir() if p.is_dir()):
            out.append((game_id(date_dir.name, time_dir.name), time_dir))
    return out
