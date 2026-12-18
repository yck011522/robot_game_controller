"""Core types and helpers shared by the Layer-1 builders (units, output paths, table assembly).

A *dataset spec* (see `Dataset`) describes one Layer-1 dataset: which raw files it reads, which ini
sections affect it and the `build(unit, ctx)` function that returns its output tables. The runner
in `build_intermediates.py` handles staleness, writing and the manifest.
"""
from __future__ import annotations

import configparser
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pyarrow as pa

from ra_common import rawio

JOINTS = 6  # one dial/joint per player: j1 = base ... j6 = wrist 3


@dataclass(frozen=True)
class Unit:
    """One unit of work: a game (`side is None`) or one team-game (`side` = 'a' or 'b')."""

    game_id: str
    side: str | None
    folder: Path  # raw recordings/games/<date>/<time>/

    @property
    def date(self) -> str:
        """Calendar date part of `game_id` (used for the `date=` output partition)."""
        return self.game_id.split("_", 1)[0]

    @property
    def time(self) -> str:
        """Clock time part of `game_id` (used in the output file name)."""
        return self.game_id.split("_", 1)[1]

    @property
    def side_dir(self) -> Path:
        """Raw folder of this unit's team (`<game>/a`); only valid for side units."""
        assert self.side is not None
        return self.folder / self.side


@dataclass
class Context:
    """Run-wide settings handed to every builder."""

    cfg: configparser.ConfigParser  # parsed intermediates.ini
    out_root: Path  # 01_intermediates/data
    bin_ns: int = 50_000_000  # grid bin width in ns (from [grid] bin_ms)
    max_gap_s: float = 0.05  # [grid] max_interp_gap_s


@dataclass(frozen=True)
class Dataset:
    """Registry entry for one Layer-1 dataset."""

    name: str  # primary output name == folder under data/
    per: str  # 'game' or 'side'
    version: str  # bump when the builder logic changes (forces a rebuild of this dataset only)
    sections: tuple[str, ...]  # ini sections hashed into the staleness stamp
    inputs: Callable[[Unit, Context], list[Path]]  # raw (or upstream) files whose fingerprint is stamped
    build: Callable[[Unit, Context], dict[str, tuple[pa.Table, dict[str, Any]]] | None]
    outputs: tuple[str, ...] = field(default=())  # all output names (primary first)


def out_path(root: Path, dataset: str, unit: Unit) -> Path:
    """Return `data/<dataset>/date=<date>/<time>[_<side>].parquet` for a unit."""
    suffix = f"_{unit.side}" if unit.side else ""
    return root / dataset / f"date={unit.date}" / f"{unit.time}{suffix}.parquet"


def const_column(value: str | None, n: int) -> pa.Array:
    """Dictionary-encoded constant string column (costs ~nothing in parquet)."""
    return pa.array([value] * n, type=pa.string()).dictionary_encode()


def assemble(unit: Unit, columns: dict[str, np.ndarray | pa.Array]) -> pa.Table:
    """Build a table with leading `game_id`/`side` key columns followed by `columns`."""
    n = len(next(iter(columns.values())))
    arrays: dict[str, Any] = {"game_id": const_column(unit.game_id, n)}
    if unit.side:
        arrays["side"] = const_column(unit.side, n)
    arrays.update(columns)
    return pa.table(arrays)


def joint_columns(prefix: str, mat: np.ndarray, dtype: Any = np.float32) -> dict[str, np.ndarray]:
    """Split an (N, 6) matrix into columns `<prefix>_j1 .. <prefix>_j6` cast to `dtype`."""
    return {f"{prefix}_j{j + 1}": mat[:, j].astype(dtype) for j in range(mat.shape[1])}


def load_state(folder: Path) -> dict[str, np.ndarray] | None:
    """Read `state_global.parquet` sorted by time; return None if the file is missing.

    Returns:
        Dict with `ts` (int64 ns), `stage` (object), `paused` (bool), `countdown` (float64) and
        scalar `t0` = first timestamp (the game's time origin shared by every dataset).
    """
    path = folder / "state_global.parquet"
    if not path.exists():
        return None
    d = rawio.read_columns(path, ["ts_wall_ns", "stage", "paused", "countdown_s"])
    order = np.argsort(d["ts_wall_ns"], kind="stable")
    ts = d["ts_wall_ns"].astype(np.int64)[order]
    if len(ts) == 0:
        return None
    return {
        "ts": ts,
        "stage": d["stage"][order],
        "paused": d["paused"].astype(bool)[order],
        "countdown": d["countdown_s"].astype(np.float64)[order],
        "t0": np.int64(ts[0]),
    }


def stats_dt(ts_ns: np.ndarray) -> dict[str, float]:
    """Row-count and spacing stats of a raw stream: n, median/p99 dt (ms) and the largest gap (s)."""
    out: dict[str, float] = {"n_rows": float(len(ts_ns))}
    if len(ts_ns) > 1:
        dt = np.diff(ts_ns) / 1e6
        out.update(median_dt_ms=float(np.median(dt)), p99_dt_ms=float(np.percentile(dt, 99)),
                   max_gap_s=float(dt.max() / 1e3))
    return out
