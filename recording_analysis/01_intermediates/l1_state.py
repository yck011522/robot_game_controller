"""Layer-1 dataset `state_intervals`: the game stage / pause state as exact intervals (one per game).

Raw `state_global.parquet` is a ~15 Hz stream of (stage, paused, countdown_s). Rows where neither
stage nor paused changed carry no information, so they are collapsed into intervals. The interval
table is shared by both sides (join on `game_id`); it is NOT duplicated per side.

Columns: game_id, t0_ns, seg_idx, stage, paused, t_start_us / t_end_us (relative to t0),
bin_start / bin_end (grid bins), countdown_start_s / countdown_end_s, n_rows.
`countdown_s` keeps counting down inside a segment, so only its first and last values are stored
(it freezes while paused, so remaining play time = countdown at the segment boundaries).
"""
from __future__ import annotations

from typing import Any

import numpy as np
import pyarrow as pa

from l1_core import Context, Unit, assemble, load_state, stats_dt


def inputs(unit: Unit, ctx: Context) -> list:
    """Raw files this dataset depends on (fingerprinted for staleness)."""
    return [unit.folder / "state_global.parquet"]


def build(unit: Unit, ctx: Context) -> dict[str, tuple[pa.Table, dict[str, Any]]] | None:
    """Collapse one game's `state_global` rows into (stage, paused) intervals.

    Called by the runner as `build(Unit(game_id, None, folder), ctx)`; returns
    `{"state_intervals": (table, stats)}` or None when the game has no state file.
    """
    st = load_state(unit.folder)
    if st is None:
        return None
    ts, stage, paused, countdown, t0 = st["ts"], st["stage"], st["paused"], st["countdown"], st["t0"]
    n = len(ts)
    change = np.ones(n, dtype=bool)
    change[1:] = (stage[1:] != stage[:-1]) | (paused[1:] != paused[:-1])
    starts = np.flatnonzero(change)
    ends = np.append(starts[1:], n)  # exclusive row index of each segment end
    last = ends - 1
    t_start = ts[starts] - t0
    t_end = np.append(ts[starts[1:]], ts[-1]) - t0  # a segment ends where the next one starts
    bin_ns = ctx.bin_ns
    table = assemble(unit, {
        "t0_ns": np.full(len(starts), t0, dtype=np.int64),
        "seg_idx": np.arange(len(starts), dtype=np.int32),
        "stage": pa.array(stage[starts].tolist(), type=pa.string()).dictionary_encode(),
        "paused": paused[starts],
        "t_start_us": (t_start // 1000).astype(np.int64),
        "t_end_us": (t_end // 1000).astype(np.int64),
        "bin_start": (t_start // bin_ns).astype(np.int32),
        "bin_end": (t_end // bin_ns).astype(np.int32),
        "countdown_start_s": countdown[starts].astype(np.float32),
        "countdown_end_s": countdown[last].astype(np.float32),
        "n_rows": (ends - starts).astype(np.int32),
    })
    stats = stats_dt(ts)
    stats.update(t0_ns=int(t0), last_ts_ns=int(ts[-1]), n_segments=int(len(starts)))
    return {"state_intervals": (table, stats)}
