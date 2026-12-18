"""INI loading and per-section hashing used for stale-output detection.

Used as `cfg = config.load_ini(path)`; `config.params_hash(cfg, "robot_20hz", "grid")` is stored in
every Layer-1 output so a changed threshold marks only the affected datasets stale.
"""
from __future__ import annotations

import configparser
import hashlib
from pathlib import Path


def load_ini(path: Path) -> configparser.ConfigParser:
    """Parse an .ini file (no `%` interpolation, `;`/`#` full-line comments) and return it."""
    cfg = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=(";", "#"))
    with open(path, encoding="utf-8") as fh:
        cfg.read_file(fh)
    return cfg


def params_hash(cfg: configparser.ConfigParser, *sections: str) -> str:
    """Return a 12-char hash of the key/value pairs of the named sections (order independent)."""
    parts: list[str] = []
    for name in sorted(sections):
        if cfg.has_section(name):
            parts.extend(f"{name}.{k}={v}" for k, v in sorted(cfg.items(name)))
    return hashlib.sha1("\n".join(parts).encode("utf-8")).hexdigest()[:12]
