"""Parquet writing with provenance stamps, and the matching staleness check.

Every Layer-1 output carries (builder version, parameter hash, raw-input fingerprint, free-form JSON
stats) in its Parquet footer. `is_current` compares them so a rerun only rebuilds stale units.
Used as `stamp.write_table(tbl, path, version="1", params=h, fingerprint=fp, extra={...})`.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

_KEY_VERSION = b"ra_version"
_KEY_PARAMS = b"ra_params"
_KEY_FINGERPRINT = b"ra_fingerprint"
_KEY_EXTRA = b"ra_extra"

ZSTD_LEVEL = 3  # parquet zstd level; raise (up to ~9) only if size matters more than build time


def write_table(
    table: pa.Table,
    path: Path,
    *,
    version: str,
    params: str,
    fingerprint: str,
    extra: dict[str, Any] | None = None,
) -> int:
    """Atomically write `table` to `path` with provenance stamps; return the file size in bytes.

    Args:
        table: Data to write.
        path: Destination `.parquet` (parent folders are created).
        version: Builder version string; bump it when the builder logic changes.
        params: Hash of the ini sections the builder used (`config.params_hash`).
        fingerprint: Hash of the raw input files (`rawio.files_fingerprint`).
        extra: JSON-serialisable per-unit stats stored in the footer (read by `read_stamp`).
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = dict(table.schema.metadata or {})
    meta[_KEY_VERSION] = version.encode()
    meta[_KEY_PARAMS] = params.encode()
    meta[_KEY_FINGERPRINT] = fingerprint.encode()
    meta[_KEY_EXTRA] = json.dumps(extra or {}, separators=(",", ":"), default=float).encode()
    tmp = path.with_suffix(".parquet.tmp")
    pq.write_table(
        table.replace_schema_metadata(meta), tmp, compression="zstd", compression_level=ZSTD_LEVEL,
        **_encodings(table.schema),
    )
    os.replace(tmp, path)
    return path.stat().st_size


def _encodings(schema: pa.Schema) -> dict[str, Any]:
    """Per-column parquet encodings that shrink these tables ~40% versus the defaults.

    Floats use BYTE_STREAM_SPLIT (zstd then compresses the byte planes), 32/64-bit ints use
    DELTA_BINARY_PACKED (monotonic `bin`/time columns collapse), string/dictionary columns keep
    dictionary encoding; everything else keeps the pyarrow default.
    """
    dict_cols, enc = [], {}
    for field in schema:
        t = field.type
        if pa.types.is_dictionary(t) or pa.types.is_string(t):
            dict_cols.append(field.name)
        elif pa.types.is_floating(t):
            enc[field.name] = "BYTE_STREAM_SPLIT"
        elif pa.types.is_int32(t) or pa.types.is_int64(t):
            enc[field.name] = "DELTA_BINARY_PACKED"
    return {"use_dictionary": dict_cols, "column_encoding": enc}


def read_stamp(path: Path) -> dict[str, Any] | None:
    """Read only the footer of `path`; return stamps plus `n_rows`, or None if missing/unreadable."""
    try:
        pf = pq.ParquetFile(path)
    except (OSError, pa.ArrowInvalid):
        return None
    meta = pf.schema_arrow.metadata or {}
    return {
        "version": meta.get(_KEY_VERSION, b"").decode(),
        "params": meta.get(_KEY_PARAMS, b"").decode(),
        "fingerprint": meta.get(_KEY_FINGERPRINT, b"").decode(),
        "extra": json.loads(meta.get(_KEY_EXTRA, b"{}").decode() or "{}"),
        "n_rows": pf.metadata.num_rows,
    }


def is_current(path: Path, version: str, params: str, fingerprint: str) -> dict[str, Any] | None:
    """Return the stamp dict if `path` exists and matches all three stamps, else None."""
    stamp = read_stamp(path)
    if (
        stamp
        and stamp["version"] == version
        and stamp["params"] == params
        and stamp["fingerprint"] == fingerprint
    ):
        return stamp
    return None
