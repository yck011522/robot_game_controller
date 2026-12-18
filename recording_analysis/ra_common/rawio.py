"""Raw parquet reading helpers (column projection, list-column flattening, input fingerprints).

Used by the Layer-1 builders as `d = rawio.read_columns(path, ["ts_wall_ns", "q_rad"])`, which
returns numpy arrays (list<double> columns become (N, 6) float64 arrays).
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Iterable

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq


def _to_numpy(col: pa.ChunkedArray) -> np.ndarray:
    """Convert one Arrow column to numpy; fixed-width list columns become a 2-D float64 array."""
    arr = col.combine_chunks() if isinstance(col, pa.ChunkedArray) else col
    if pa.types.is_list(arr.type) or pa.types.is_large_list(arr.type):
        n = len(arr)
        if n == 0:
            return np.empty((0, 0), dtype=np.float64)
        offsets = arr.offsets.to_numpy()
        widths = np.diff(offsets)
        width = int(widths[0])
        flat = arr.values.to_numpy(zero_copy_only=False).astype(np.float64)
        if np.all(widths == width):
            return flat[offsets[0]: offsets[0] + n * width].reshape(n, width)
        out = np.full((n, int(widths.max())), np.nan)  # ragged: pad with NaN
        for i in range(n):
            out[i, : widths[i]] = flat[offsets[i]: offsets[i + 1]]
        return out
    if pa.types.is_string(arr.type) or pa.types.is_large_string(arr.type):
        return np.asarray(arr.to_pylist(), dtype=object)
    return arr.to_numpy(zero_copy_only=False)


def read_columns(path: Path, columns: Iterable[str]) -> dict[str, np.ndarray]:
    """Read only `columns` from a parquet file and return `{name: numpy array}`."""
    table = pq.read_table(path, columns=list(columns))
    return {name: _to_numpy(table[name]) for name in table.column_names}


def files_fingerprint(paths: Iterable[Path]) -> str:
    """Hash the (name, size, mtime_ns) of each file; missing files hash as `missing`.

    Cheap stand-in for hashing file contents: it changes whenever a raw file is replaced or edited.
    """
    h = hashlib.sha1()
    for p in sorted(paths, key=str):
        try:
            st = p.stat()
            h.update(f"{p.name}|{st.st_size}|{st.st_mtime_ns}\n".encode())
        except OSError:
            h.update(f"{p.name}|missing\n".encode())
    return h.hexdigest()[:16]
