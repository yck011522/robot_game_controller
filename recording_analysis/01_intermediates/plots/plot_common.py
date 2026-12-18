"""Shared helpers for the Layer-1 exploration plots (DuckDB views, aggregate cache, ini options, saving).

Used by the `pNN_*.py` plot scripts as:
    from plot_common import PlotEnv
    env = PlotEnv(args)                      # opens DuckDB, registers the Layer-1 views
    df = env.cached("B1_hist", sql, params)  # runs the query once, then reads the parquet cache
    fig, ax = env.figure(); ...; env.save(fig, "B1_play_active_hist")
Plot options (ranges, bins, thresholds, filters) live in `plots.ini`; change them there, then redraw.
"""
from __future__ import annotations

import argparse
import configparser
import hashlib
import sys
import warnings
from pathlib import Path

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent))  # recording_analysis/ (for ra_common)
from ra_common import paths  # noqa: E402

L1_DATA = paths.stage_data_dir("01_intermediates")  # 01_intermediates/data
CACHE_DIR = L1_DATA / "plot_cache"  # aggregate query results (safe to delete)
PLOTS_DIR = HERE  # figures are written next to the scripts
INI_PATH = HERE / "plots.ini"
GRID_CFG = configparser.ConfigParser()  # shared timing, configured by intermediates.ini
GRID_CFG.read(HERE.parent / "intermediates.ini", encoding="utf-8")
BIN_S = GRID_CFG.getfloat("grid", "bin_ms") / 1000  # seconds per output bin
BIN_NS = round(BIN_S * 1e9)  # nanoseconds per output bin for native-clock joins

# Layer-1 dataset -> view name used in SQL.
VIEWS = {
    "state": "state_intervals", "haptic": "haptic_20hz", "robot": "robot_20hz",
    "controller": "controller", "weight_b3": "weight_b3", "fault_events": "fault_events",
    "skel_frames": "skeleton_frames", "skel_det": "skeleton_detections", "audio": "audio_10hz",
    "fault_win_robot": "fault_win_robot",
}
PALETTE = ["#0072B2", "#E69F00", "#009E73", "#D55E00", "#CC79A7", "#56B4E9", "#F0E442", "#000000"]


def add_args(ap: argparse.ArgumentParser) -> None:
    """Add the CLI options every plot script shares."""
    ap.add_argument("--only", default="", help="comma list of plot ids to make, e.g. B1,B2 (default: all)")
    ap.add_argument("--recompute", action="store_true", help="ignore the aggregate cache and rerun queries")
    ap.add_argument("--formats", default="", help="override ini: comma list such as png,pdf")
    ap.add_argument("--cohort", type=Path, help="Layer 2 CSV with game_id, side and classification")
    ap.add_argument("--output-dir", type=Path, help="figure output directory")


class PlotEnv:
    """Holds the DuckDB connection, the ini options and the helper methods of one plot script."""

    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.cfg = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=(";", "#"))
        self.cfg.read(INI_PATH, encoding="utf-8")
        self.only = {s.strip() for s in args.only.split(",") if s.strip()}
        self.formats = [f for f in (args.formats or self.cfg.get("general", "formats")).split(",") if f]
        cohort = getattr(args, "cohort", None)  # side classification snapshot from saved rules
        self.output_dir = getattr(args, "output_dir", None) or PLOTS_DIR
        if cohort and self.output_dir.resolve() == PLOTS_DIR.resolve():
            raise ValueError("Choose a separate --output-dir for filtered plots")
        self.cohort_key = hashlib.sha256(cohort.read_bytes()).hexdigest() if cohort else None
        self.cache_dir = self.output_dir.parent / "plot_cache" if cohort else CACHE_DIR
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.con = duckdb.connect()
        self.con.execute(f"SET memory_limit='{self.cfg.get('general', 'duckdb_memory_limit')}'")
        self.con.execute(f"SET temp_directory='{(L1_DATA / 'duckdb_tmp').as_posix()}'")
        self.con.execute("SET preserve_insertion_order=false")
        cat = (paths.stage_data_dir("00_catalog") / "catalog.parquet").as_posix()
        if cohort:
            retained = pd.read_csv(cohort, dtype=str)
            retained = retained.loc[retained.classification.eq("retained"), ["game_id", "side"]].drop_duplicates()
            self.con.register("retained_sides", retained)
            self.con.execute("CREATE TEMP VIEW retained_games AS SELECT DISTINCT game_id FROM retained_sides")
        self.register_view("catalog", f"SELECT * FROM read_parquet('{cat}')", "side")
        manifest = L1_DATA / "manifest.parquet"
        if manifest.exists():
            self.register_view("plot_manifest", f"SELECT * FROM read_parquet('{manifest.as_posix()}', hive_partitioning=false)", "mixed")
        for view, folder in VIEWS.items():
            glob = (L1_DATA / folder).as_posix() + "/*/*.parquet"
            if any((L1_DATA / folder).glob("*/*.parquet")):
                source = f"SELECT * FROM read_parquet('{glob}', hive_partitioning=false)"
                self.register_view(view, source, "game" if view in ("state", "weight_b3") else "side")
                if view == "state" and cohort:
                    self.con.execute(f"CREATE VIEW all_recorded_state AS {source}")
        plt.rcParams.update({"font.size": 9, "axes.grid": True, "grid.alpha": 0.25,
                             "axes.spines.top": False, "axes.spines.right": False,
                             "figure.dpi": 110, "savefig.dpi": 150})

    def register_view(self, name: str, source: str, unit: str) -> None:
        """Register a plot source and apply the cohort at its native side or game grain."""
        if self.cohort_key:
            side = "EXISTS (SELECT 1 FROM retained_sides r WHERE r.game_id = d.game_id AND r.side = d.side)"
            game = "EXISTS (SELECT 1 FROM retained_games r WHERE r.game_id = d.game_id)"
            predicate = {"side": side, "game": game,
                         "mixed": f"CASE WHEN coalesce(d.side, '') = '' THEN {game} ELSE {side} END"}[unit]
            source = f"SELECT d.* FROM ({source}) d WHERE {predicate}"
        self.con.execute(f"CREATE VIEW {name} AS {source}")

    # ---- options -------------------------------------------------------------------------
    def opt(self, section: str, key: str, default: str = "") -> str:
        """Read `[section] key` from plots.ini (falls back to `[general]`, then `default`)."""
        for sec in (section, "general"):
            if self.cfg.has_option(sec, key):
                return self.cfg.get(sec, key)
        return default

    def floats(self, section: str, key: str) -> list[float]:
        """Read a comma list of numbers from plots.ini."""
        return [float(x) for x in self.opt(section, key).split(",") if x.strip()]

    def wanted(self, plot_id: str) -> bool:
        """True if the user did not restrict `--only` or listed this plot id."""
        return not self.only or plot_id in self.only

    # ---- filters ---------------------------------------------------------------------------
    def game_filter_sql(self, plot_id: str, alias: str = "g") -> str:
        """SQL predicate (on per-game columns `play_active_s`, `play_paused_s`) for a plot's ini filter.

        `[plot.<id>] filter = none | short | pause | both` selects the preliminary flags
        `[filters] min_play_s` (drop games with less active play) and `max_pause_s` (drop games with
        more pause time). Returns `TRUE` when no filter applies.
        """
        mode = "none" if self.cohort_key else self.opt(f"plot.{plot_id}", "filter", "none")
        parts = []
        if mode in ("short", "both"):
            parts.append(f"{alias}.play_active_s >= {self.opt('filters', 'min_play_s')}")
        if mode in ("pause", "both"):
            parts.append(f"{alias}.play_paused_s <= {self.opt('filters', 'max_pause_s')}")
        return " AND ".join(parts) if parts else "TRUE"

    def apply_game_filter(self, df: pd.DataFrame, plot_id: str) -> pd.DataFrame:
        """Keep only rows of `df` (needs a `game_id` column) whose game passes the plot's ini filter."""
        pred = self.game_filter_sql(plot_id)
        if pred == "TRUE":
            return df
        ok = set(self.con.execute(f"SELECT game_id FROM g WHERE {pred}").fetchdf().game_id)
        return df[df.game_id.isin(ok)]

    # ---- cache -----------------------------------------------------------------------------
    def cached(self, name: str, sql: str, params: object = None, *, prep: list[str] | None = None) -> pd.DataFrame:
        """Return the result of `sql` as a DataFrame, using a parquet cache keyed by the query text.

        Args:
            name: Cache file prefix (usually the plot id).
            sql: Final SELECT to run.
            params: Anything that changes the result but is not in `sql` (sample rate, seed ...).
            prep: SQL statements run first (temp tables) only when the cache misses.
        """
        man = L1_DATA / "manifest.parquet"  # rewritten by every Layer-1 build, so new data busts the cache
        stamp = man.stat().st_mtime_ns if man.exists() else 0
        catalog_path = paths.stage_data_dir("00_catalog") / "catalog.parquet"  # ledger/context source used by plots
        catalog_stamp = catalog_path.stat().st_mtime_ns  # invalidate aggregates when catalog values change
        key_parts = (sql, params, prep, stamp, catalog_stamp)
        if self.cohort_key:
            key_parts += (self.cohort_key,)
        key = hashlib.sha1(repr(key_parts).encode()).hexdigest()[:10]
        path = self.cache_dir / f"{name}_{key}.parquet"
        if path.exists() and not self.args.recompute:
            return pd.read_parquet(path)
        for stmt in prep or []:
            self.con.execute(stmt)
        df = self.con.execute(sql).fetchdf()
        for old in self.cache_dir.glob(f"{name}_*.parquet"):
            old.unlink()
        df.to_parquet(path, index=False)
        return df

    # ---- figures ---------------------------------------------------------------------------
    def figure(self, w: float = 7.0, h: float = 4.2, **kw):
        """Create a figure and one axes (`kw` goes to `plt.subplots`)."""
        return plt.subplots(figsize=(w, h), **kw)

    def save(self, fig, stem: str) -> None:
        """Save `fig` as `<stem>.<fmt>` in the plots folder for each configured format and close it."""
        with warnings.catch_warnings():  # colorbars across several axes trigger a harmless layout warning
            warnings.simplefilter("ignore")
            fig.tight_layout()
        for fmt in self.formats:
            fig.savefig(self.output_dir / f"{stem}.{fmt}")
        plt.close(fig)
        print(f"  saved {stem}", flush=True)

    # ---- shared per-game table ------------------------------------------------------------
    def make_game_table(self) -> None:
        """Create the temp view `g` with one row per game: profile, play seconds and pause seconds.

        Columns: game_id, profile_name, play_cd0_s (configured play length = countdown at play start),
        play_cd_end_s (countdown left at the end of play), play_active_s (play seconds not paused),
        play_paused_s (play seconds paused), tutorial_s, n_segments.
        """
        self.con.execute("""
            CREATE OR REPLACE TEMP VIEW g AS
            WITH s AS (
              SELECT game_id,
                     sum(CASE WHEN stage='play' AND NOT paused THEN (t_end_us - t_start_us)/1e6 ELSE 0 END) AS play_active_s,
                     sum(CASE WHEN stage='play' AND paused THEN (t_end_us - t_start_us)/1e6 ELSE 0 END) AS play_paused_s,
                     sum(CASE WHEN stage='tutorial' THEN (t_end_us - t_start_us)/1e6 ELSE 0 END) AS tutorial_s,
                     arg_min(countdown_start_s, seg_idx) FILTER (WHERE stage='play') AS play_cd0_s,
                     arg_max(countdown_end_s, seg_idx) FILTER (WHERE stage='play') AS play_cd_end_s,
                     count(*) AS n_segments
              FROM state GROUP BY game_id)
            SELECT s.*, c.profile_name, c.play_start_local_hour, c.weekday, c.date
            FROM s LEFT JOIN (SELECT DISTINCT ON (game_id) game_id, profile_name, play_start_local_hour, weekday, date
                              FROM catalog) c USING (game_id)
        """)
