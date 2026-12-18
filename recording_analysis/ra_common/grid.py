"""Time-grid helpers: bin indices, per-bin reductions and gap-aware interpolation.

All Layer-1 time-series datasets share an integer `bin` = floor((ts - t0) / bin_ns) where `t0` is the
first `state_global` timestamp of the game. These helpers turn irregular raw samples into that grid.
"""
from __future__ import annotations

import numpy as np


def bin_index(ts_ns: np.ndarray, t0_ns: int, bin_ns: int) -> np.ndarray:
    """Return int64 `floor((ts_ns - t0_ns) / bin_ns)` for each raw timestamp."""
    return np.floor_divide(ts_ns.astype(np.int64) - np.int64(t0_ns), np.int64(bin_ns))


def grid_bins(first_ts_ns: int, last_ts_ns: int, t0_ns: int, bin_ns: int) -> np.ndarray:
    """Bins whose START time lies inside `[first_ts, last_ts]` (so interpolation never extrapolates)."""
    lo = -(-(int(first_ts_ns) - int(t0_ns)) // bin_ns)  # ceil division
    hi = (int(last_ts_ns) - int(t0_ns)) // bin_ns
    return np.arange(lo, hi + 1, dtype=np.int64)


def interp_to_grid(
    rel_ns: np.ndarray, values: np.ndarray, bins: np.ndarray, bin_ns: int, max_gap_s: float
) -> np.ndarray:
    """Linearly interpolate `values` (N, k) at each bin start time; NaN where samples are too sparse.

    Args:
        rel_ns: Sorted raw sample times relative to t0 (ns), shape (N,).
        values: Raw samples, shape (N, k).
        bins: Output bin indices (see `grid_bins`).
        bin_ns: Bin width in ns.
        max_gap_s: If the two raw samples bracketing a bin start are further apart than this, the
            output is NaN instead of a straight line across a recording gap (ini: `max_interp_gap_s`).

    Returns:
        float64 array (len(bins), k).
    """
    grid_ns = bins * np.int64(bin_ns)
    out = np.empty((len(bins), values.shape[1]), dtype=np.float64)
    x = rel_ns.astype(np.float64)
    g = grid_ns.astype(np.float64)
    for j in range(values.shape[1]):
        out[:, j] = np.interp(g, x, values[:, j])
    right = np.clip(np.searchsorted(rel_ns, grid_ns, side="right"), 1, len(rel_ns) - 1)
    gap_s = (rel_ns[right] - rel_ns[right - 1]) / 1e9
    out[gap_s > max_gap_s, :] = np.nan
    return out


def reduce_by_bin(
    sample_bins: np.ndarray, values: np.ndarray, bins: np.ndarray
) -> dict[str, np.ndarray]:
    """Aggregate raw samples per output bin.

    Args:
        sample_bins: Non-decreasing bin index of every raw sample (N,).
        values: Raw samples (N, k); NaNs poison their bin (use finite inputs).
        bins: Output bin indices, sorted (M,).

    Returns:
        Dict of (M, k) float64 arrays `mean`, `max`, `min` (NaN for bins with no samples) and an
        int32 (M,) array `count`.
    """
    m, k = len(bins), values.shape[1]
    out = {n: np.full((m, k), np.nan) for n in ("mean", "max", "min")}
    count = np.zeros(m, dtype=np.int32)
    if len(sample_bins) == 0:
        out["count"] = count
        return out
    uniq, start, cnt = np.unique(sample_bins, return_index=True, return_counts=True)
    sums = np.add.reduceat(values, start, axis=0)
    maxs = np.maximum.reduceat(values, start, axis=0)
    mins = np.minimum.reduceat(values, start, axis=0)
    pos = np.searchsorted(bins, uniq)
    ok = (pos < m) & (bins[np.minimum(pos, m - 1)] == uniq)  # drop samples outside the grid
    pos = pos[ok]
    out["mean"][pos] = sums[ok] / cnt[ok][:, None]
    out["max"][pos] = maxs[ok]
    out["min"][pos] = mins[ok]
    count[pos] = cnt[ok]
    out["count"] = count
    return out


def signed_peak(vmax: np.ndarray, vmin: np.ndarray) -> np.ndarray:
    """Per element, return whichever of `vmax`/`vmin` has the larger magnitude (keeps the sign)."""
    return np.where(np.abs(vmax) >= np.abs(vmin), vmax, vmin)
