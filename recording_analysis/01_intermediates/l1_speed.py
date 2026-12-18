"""Position-derived SG velocities, called by the haptic and robot Layer-1 builders."""
from __future__ import annotations

import numpy as np
from scipy.signal import savgol_filter

from ra_common import grid


def speed_bins(ts: np.ndarray, position: np.ndarray, state: dict, bins: np.ndarray,
               bin_ns: int, cfg) -> dict[str, np.ndarray]:
    """Fit signed SG derivatives on continuous position runs and reduce them into output bins.

    Builders pass sorted wall-clock timestamps, six positions in degrees, and loaded state.
    Pauses do not split a run. Stage changes, missing positions and acquisition gaps do.
    Complete centered windows are required; unsupported values remain NaN, never zero.
    """
    step_ns = int(cfg.getfloat("sg_speed", "step_ms") * 1_000_000)  # internal interpolation spacing
    span = int(round(cfg.getfloat("sg_speed", "window_ms") * 1_000_000 / step_ns))  # first-to-last support
    degree = cfg.getint("sg_speed", "polyorder")  # quadratic gives the explorer's centered slope
    gap_ns = int(cfg.getfloat("grid", "max_interp_gap_s") * 1e9)  # maximum bracketing raw gap
    if span % 2 or span < 2 or degree >= span + 1 or bin_ns % step_ns:
        raise ValueError("SG support must have an even span and output bins must align to its grid")
    unique = np.r_[True, np.diff(ts) > 0]  # deterministic first sample at duplicated timestamps
    ts, position = ts[unique], position[unique]
    t0 = int(state["t0"])  # common game clock; integer subtraction preserves precision
    rel = ts - t0
    fine_bins = grid.grid_bins(ts[0], ts[-1], t0, step_ns)  # only points inside recorded support
    fine = fine_bins * step_ns
    changed = np.r_[True, state["stage"][1:] != state["stage"][:-1]]  # deliberately ignore paused
    stage_starts = state["ts"][changed] - t0
    stage = np.searchsorted(stage_starts, rel, side="right") - 1
    stage[(rel < 0) | (ts > state["ts"][-1])] = -1  # unknown state outside recording
    complete = np.isfinite(position).all(axis=1)  # all six coordinates must be observed
    breaks = np.r_[True, (np.diff(rel) > gap_ns) | (np.diff(stage) != 0)] | ~complete | np.r_[False, ~complete[:-1]]
    runs = np.cumsum(breaks)  # each uninterrupted acquisition/stage run gets its own ID
    left = np.searchsorted(rel, fine, side="right") - 1
    right = np.searchsorted(rel, fine, side="left")
    inside = (left >= 0) & (right < len(rel))
    left, right = np.clip(left, 0, len(rel)-1), np.clip(right, 0, len(rel)-1)
    valid = inside & complete[left] & complete[right] & (runs[left] == runs[right]) & (stage[left] >= 0)
    run_id = np.where(valid, runs[left], -1)
    values = np.column_stack([np.interp(fine, rel, position[:, j]) for j in range(6)])
    velocity = np.full_like(values, np.nan)  # retain missing support at gaps and run edges
    starts = np.flatnonzero(np.r_[True, np.diff(run_id) != 0])
    ends = np.r_[starts[1:], len(fine)]
    half = span // 2  # 250 ms trimmed on each side for a 500 ms window
    for start, end in zip(starts, ends):
        if run_id[start] < 0 or end-start < span+1:
            continue
        derivative = savgol_filter(values[start:end], span+1, degree, deriv=1,
                                   delta=step_ns/1e9, axis=0, mode="interp")
        velocity[start+half:end-half] = derivative[half:-half]
    return grid.reduce_by_bin(np.floor_divide(fine, bin_ns), velocity, bins)
