# Recording analysis: handover and development plan

## Valid-side scatter explorer (2026-12-18)

`02_valid_games` implements the new four-rule investigation: not entered free play, duration shortfall >5 s, low position-based dial travel, and low input-time share at a configurable physical dial-speed cutoff. Rules combine with OR. The explorer loads the choices from `valid_games.ini` and writes them when Save settings is clicked. Travel uses whole-recording mapped dial positions in robot degrees without crossing gaps/stage changes. Activity and P95/P98 maximum-axis speed/lead use unpaused play including practice. Missing required metrics remain unknown.

The browser has matching X/Y radio columns, rule overlap counts, point selection/search/zoom, INI save/reload and CSV export. Its signal data source is Layer 1; total score is an optional per-side final-ledger lookup from `00_catalog/data/catalog.parquet`, loaded separately without rebuilding the speed cache. The cached cohort is 9,852 indexed sides, including 37 without haptic travel. First preparation took about 28 s; ignored caches contain approximately 11 MiB of scalar rows and 213 MiB of sorted speed samples. Arbitrary speed thresholds query the sorted distributions instead of rereading recordings. See `02_valid_games/README.md` for exact definitions and startup. Earlier Layer 2 plans below are historical proposals, superseded by this explorer's current four-rule definitions.


## Activity explorer migration (2026-12-18)

`01_filter_explorer` is now `01_activity_filter_explorer`. Node serves all 9,815 Layer 1 haptic sides through one persistent Python Parquet reader. The viewer directly uses stored `dialv_mean_dps` and `qd_dps`, with absolute values after the bin mean; there is no SG worker, adjustable smoothing or raw-recording copy/export. Dial positions now use mapped robot degrees. Exact stage/pause and native practice intervals remain linked to all five plots. The six historical examples remain pinned without their obsolete 200 ms reference shares.

Long recordings use a full-recording navigator and at most 30 minutes of exact 20 Hz detail per request. Compressed responses have a source-fingerprinted 12-entry / 48 MiB LRU; the browser retains only its current slice. Existing runtimes are reused; the Windows launcher can install missing Node/Python and private reader dependencies locally. See the explorer README for required producer files, startup, performance measurements, checks and the fresh-machine installation validation limit. Layer 1 data and its plot generators are unchanged by this migration. Historical explorer descriptions below refer to the old design.


## Current Layer 1 rebuild (2026-12-18)

Layer 1 now uses a shared 50 ms / 20 Hz grid, with `haptic_20hz` and `robot_20hz` replacing the old 50 Hz datasets. Both speed streams use position-derived quadratic SG first derivatives with 500 ms support on an internal 100 Hz grid. Acquisition gaps above 50 ms and stage changes split fits; pauses do not. Existing speed column names remain, without an extra reported-speed copy. Raw acceleration/jitter and native fault-window diagnostics retain their original source. Activity decisions remain deferred to Layer 2; existing threshold plots are exploratory.

A clean regeneration completed with zero dataset build errors: 4,926 game folders, 9,815 haptic sides, 9,814 robot sides, and 12.86 GB of intermediate Parquet. All 3,117 fault events (excluding the intentionally changed bin index) and all 58,884 whole-recording joint-travel values match the previous build exactly. All 47 regular PNG plots regenerated successfully across all eight plot scripts. Four focused SG tests pass; a separate comparison of 849,690 values against the unchanged browser implementation at 500 ms has identical validity masks and maximum absolute error 1.14e-7 degrees/s. Obsolete speed-comparison scripts and generated diagnostics are removed; the browser explorer is unchanged and excluded from this cycle. See `01_intermediates/DATASETS.md` for current processing. Historical build totals and speed-comparison notes below describe the earlier pipeline and may differ from the current manifest.


Date of this file: 2026-12-17. Latest audit and plot additions: section 3.9.
This file has two parts. Part A is the context and history, so that a new session can continue without the old chat. Part B is the plot plan and the development steps.
Read `summary.md` (facts and glossary), `01_intermediates/DATASETS.md` (data files) and `missing_weight_data.md` (the weight fault) next.

# Part A. Handover

## A1. Project and goal

- Repository: `C:\Users\yck01\GitHub\robot_game_controller`. It controls a two-team robot game. Each team has six players. Player N turns dial N, and dial N moves robot joint N (a UR robot). The robot moves the balls into three buckets of the team.
- The game was installed from 2026-07-08 to 2026-11-21. The game period is over. No new data comes. Do not fix the production code (the user decided this).
- Raw data: `recordings/games/<date>/<time>/` (4,926 game folders, about 200 GB) and the ledger `recordings/games_index.csv` (4,907 rows). `recordings/external_media_index.csv` lists the skeleton and audio data (3,019 games, from 2026-08-17).
- Goal: an analysis for a SIGCHI paper and a publishable dataset. We want per-game and per-team measures (completion, activity, concurrency, lead, limiting, faults, people count, speech), and classifiers that label games (for example completed, skipped, no input, one-sided).
- The skeleton-based player-count classifier is a separate contribution of the paper.

## A2. How the user wants to work

From `AGENTS.md` in the repository root and from the chat:

- For a complex request: plan first, ask questions about assumptions, and do not jump into code.
- Document every function (what it does and how it is called). Document every variable inline (what it controls and how to tune it). A CLI file must have run lines in its header with typical arguments.
- Read `README.md` for the test environment. Ask before you install new libraries or environments.
- Documents in `01_intermediates` are written in ASD-STE100 Simplified Technical English (short active sentences, one meaning per word).
- Keep answers short. Do not make extra markdown files unless the user asks.
- Plot tuning is iterative. The user looks at the plots and asks for range or style changes. Plots are pooled first (sides and eras together). Filters and splits are set in `plots.ini`.

## A3. Layers

| Layer | Folder | Content | State |
|---|---|---|---|
| 0 | `recordings/` | Raw logs. Read only. | Fixed |
| catalog | `recording_analysis/00_catalog/` | `data/catalog.parquet`: one row per team-game (9,856 rows) with file sizes, mic and skeleton status, ledger values | Done |
| 1 | `recording_analysis/01_intermediates/` | Compact parquet datasets on a 50 Hz grid (20 ms bins), `data/manifest.parquet`, plots | Done |
| 2 | `recording_analysis/02_query_tables/` | `summary.duckdb`, one row per team-game with derived metrics and labels | Not started |
| 4 | `recording_analysis/04_players/` | Skeleton player-count classifier | Not started |
| 5 | `recording_analysis/05_publish/` | Release packages (Zenodo or OSF; GitHub for a small summary) | Not started |
| shared | `recording_analysis/ra_common/` | `paths`, `config`, `stamp`, `grid`, `rawio` helpers | Done |

Each stage has its own `data/` folder (git-ignored: `recording_analysis/*/data/`) and its own `.ini` file for parameters.
Layer 1 is rebuilt only when the raw data, a builder or an ini section changes. Never rebuild for plots, thresholds or Layer 2.

## A4. Environment

- Python: `C:\Users\yck01\miniconda3\envs\game\python.exe` (called PY below). OS: Windows, PowerShell. Run all commands from the repository root.
- Libraries in the `game` env: duckdb 2.0.1, pandas 3.1.2, pyarrow 24.0.0, numpy 2.4.6, scipy 1.17.1, matplotlib 3.10.9 (Agg backend), statsmodels 0.15.0, tqdm 4.70.2. `requirements.txt` is updated.
- DuckDB 2.0 API: use `con.execute(sql).fetchdf()` or `.fetchone()`. Do not use `con.sql(...).df()`.
- Parquet files read with `read_parquet(glob, hive_partitioning=false)`. Parquet writer: zstd, BYTE_STREAM_SPLIT for floats, DELTA for integers.
- The workspace search tools time out on `recording_analysis/**` because `data/` is large. Use a narrow `includePattern` (for example `recording_analysis/01_intermediates/*.py`).

## A5. File map

| Path | Purpose |
|---|---|
| `recording_analysis/summary.md` | Corpus facts, glossary ("Terminology"), "Known data fault: weight", open checks |
| `recording_analysis/missing_weight_data.md` | The weight fault: cause, what is lost, how it was checked, rules |
| `recording_analysis/dev.md` | This file |
| `00_catalog/build_catalog.py` | Builds the catalog |
| `01_intermediates/build_intermediates.py` | Layer 1 runner (`--datasets`, `--games`, `--sample`, `--limit`, `--workers`, `--force`) |
| `01_intermediates/l1_core.py`, `l1_state.py`, `l1_motion.py`, `l1_other.py` | Dataset builders |
| `01_intermediates/intermediates.ini` | Layer 1 parameters (`bin_ms` 20, `max_interp_gap_s` 0.25, `spike_deg` 20, `[weight_b3]`, and others) |
| `01_intermediates/DATASETS.md` | Description of every Layer 1 file and column |
| `01_intermediates/plots/` | `plot_common.py` (DuckDB views, cache, ini options), `p01_timeline.py` to `p08_relationships.py`, `play_sample.py`, `plots.ini`, the PNG files |
| `01_intermediates/data/` | Layer 1 data, `manifest.parquet/.csv`, `plot_cache/`, build logs (git-ignored) |

Layer 1 datasets (in `01_intermediates/data/`): `state_intervals`, `haptic_50hz`, `robot_50hz`, `fault_events`, `controller`, `weight_b3`, `skeleton_frames`, `skeleton_detections`, `audio_10hz`, `fault_win_robot`, `fault_win_haptic`, `fault_win_controller`. Total about 20.3 GB.

Plot framework: `PlotEnv` in `plot_common.py` registers a DuckDB view for each dataset and the `catalog` view. `env.cached(name, sql, params, prep)` stores the query result in `data/plot_cache/` (key: SHA1 of the SQL, the parameters and the manifest time stamp). `env.make_game_table()` makes the temporary view `g` (one row per game). `[plot.<id>] filter = none|short|pause|both` in `plots.ini` selects a preliminary game filter (`[filters] min_play_s = 60`, `max_pause_s = 60`).

## A6. History (what was done, in order)

1. **Inventory and plan.** The raw corpus was measured (size by file type, rates, schemas). The first estimates were wrong in two places and were corrected: the ledger has about 4,950 games (not 500), and the external media index has 3,019 games (not about 25). A layered design was agreed (section A3).
2. **Catalog** (`00_catalog`). One row per team-game. 21 game folders have no ledger row, and 2 ledger rows have no folder.
3. **Layer 1 pilot, then full build.** Pilot checks: the travel from the raw robot file equals the ledger distance (4 decimals). The 50 Hz travel is about 97.7% of the raw travel. The full build ran with 12 workers: 4,926 folders, 0 errors. All 58,860 checked joint-travel values match the ledger. 18 folders have no `state_global` file (none are in the ledger).
4. **Build problems fixed.**
   - A build in an attached terminal stopped when a helper command timed out. Run long builds detached.
   - One unit lost its `fault_events` file after an interruption, because the primary output was written first. The runner now writes the primary output last (completion marker). The unit was rebuilt (3,117 fault episodes now match the robot stats).
   - A stale `errors.csv` stayed after a run. The runner now deletes it first.
5. **Fault analysis.** The pause is almost always a robot fault (protective stop). The robot file has a gap of about 2.7 s at the end of each protective stop, so the fault ends at the first non-fault sample. Fault episodes: 3,117 in 1,815 team-games. Details in A8.
6. **Plots.** 21 exploratory plots were built (pooled, unfiltered). The first catalogue had about 70 plots. Only 21 were built. The user asked why A1, A2, C2 were missing: they were never built. A review of the catalogue led to the plan in Part B.
7. **Documents.** The glossary was added to `summary.md`. `DATASETS.md` was written in ASD-STE100.
8. **Weight fault.** The H1 plot first used the weight file as the score, which was wrong. The investigation found the recorder bug (see A7 and `missing_weight_data.md`). The user decided not to fix the production code. Layer 1 `weight` was replaced by `weight_b3`, H2 was deleted, the stale plot cache and the old `weight` data were removed, and all plots were rerun (20 PNG files).
9. **This handover.** `dev.md` and `missing_weight_data.md` were moved from `01_intermediates/` to `recording_analysis/`.

## A7. The weight fault in short

- The recorder (`src/apps/gameplay_recorder/__main__.py`, `_TEAM_BUCKET_CELL_IDS`) used the bucket numbers 11, 12, 13 (team a) and 21, 22, 23 (team b) as keys into the load-cell message. The load cells are numbered 1 to 12 (B3 = cells 11 and 12).
- Raw side a file: `bucket_1_g` = cell 11, `bucket_2_g` = cell 12, `bucket_3_g` = 0. Raw side b file: all 0.
- Cells 1 to 10 are lost. No score over time exists for any team. Only the final ledger score (`score_a`, `score_b`) is valid.
- `weight_b3` has cells 11 and 12 and `b3_g` for team b bucket B3. The final `b3_g` and the ledger score of team b have a correlation of 0.49 (Spearman 0.35, 4,905 games). 75% of games end at 2 g or less.
- All 4,907 games with a side a weight file have the fault (checked by the `weight_b3` build).

## A8. Key facts and numbers

Corpus and games:

- 4,908 games have a state file. Play length: the countdown starts at 300 s in 4,903 games. 92% of games reach at least 97% of the configured play time. 4.1% of games have less than 60 s of play.
- Profiles in the ledger: `two_teams`, `two_teams_slower1` (no profile file, so its limits are unknown), `two_teams_slower_10-04`, `two_teams_longer_duration`. The `slower` profiles have lower speed and acceleration limits.
- Team-game travel (sum of six joints): median 53 rad. 13% have less than 3 rad (idle). Of 4,905 games: 453 are one-sided, 361 have both teams idle, 3,452 have both teams active (at least 20 rad each).
- Score (ledger, final only): 27% of team-games score 0. Positive scores: median 47, p90 142, p99 361.
- The countdown does not run during a pause (99.996% of paused rows).
- Busiest hours are 15 to 17 h. Busiest weekdays are Saturday, Friday and Sunday.

Faults and control:

- 3,117 fault episodes in 1,815 team-games. All start in play except one (tutorial). 3,112 are pure `protective_stop`. 5 are `protective_stop` followed by `rtde_control_error` (it never occurs alone). Duration: median 8.3 s, p90 46 s, p99 1,081 s, maximum 6,803 s. 78% last 15 s or less. Only 3 episodes have no matching pause.
- Fault rate per 100 robot-hours of play, by profile: `two_teams` 122, `two_teams_slower1` 368, `two_teams_slower_10-04` 546, `two_teams_longer_duration` 917. The rate is confounded by era. It is not lower for the slower profiles. Do not call it an effect.
- 28% of controller samples have `clamp_final` below 0.99. Collisions: 0.7% of samples. Lead (`dial_deg - q_deg`): absolute p95 9.9 deg, p99 67 deg.
- The robot raw rate is about 65 Hz, the haptic about 100 Hz, the controller about 15 Hz.

Media:

- Skeleton data is present in 99% of the games with media. 6 of 6 microphones work in 47% of team-games, and at least 4 in 91%.
- `people_count` share of frames: 0 people 17%, 1 17%, 2 22%, 3 15%, 4 10%, 5 7%, 6 7%. The median maximum is 5 people. The tracker gives a median of 37 different `person_id` values for each game (ID churn, about 7 times the people count).
- Mic to player map: `rpi5-11..13` = team a players 1 to 6, `rpi5-14..16` = team b. It is stored for each game in `external_media_manifest.json`.

## A9. Open items and traps

Open checks:

1. Skeleton clock offset. The first skeleton frame is between 2.3 s before and 2.4 s after t0 in 38 pilot team-games. The plots use offset 0.
2. Audio time origin. `vad` and `opensmile_lld` have the same length in the checked games, but the origin is unknown.
3. Whether `weight_b3` is useful (partial data, weak link to the score).
4. Missing profile file for `two_teams_slower1`.

Traps:

- A previous chat turn failed with "Too many images in request: 21 images provided, but the model supports a maximum of 20". Do not open more than a few PNG files in one turn. Read numbers from `data/plot_cache/` instead.
- Check the meaning of a data file before you name a plot. The weight file was read as the score by mistake.
- Fault end is the first non-fault sample (the robot file has a 2.7 s gap at the end of a protective stop). A "2.7 s pause tail" was an artefact.
- NaN in Layer 1 means "no valid value". Never fill it with zero.
- Temporary helper scripts from earlier work are in `%TEMP%` (for example `full_summary.py`, `peek_cache.py`, `headline.py`). They are not part of the repository and can be gone.

## A10. How to resume

1. Read `summary.md`, `01_intermediates/DATASETS.md`, `missing_weight_data.md` and Part B of this file.
2. Check that the data exists: `Test-Path recording_analysis\01_intermediates\data\manifest.parquet`. If it is missing, run the build commands in `01_intermediates/DATASETS.md`, section 7 (catalog first, then Layer 1 detached).
3. Run one plot script to check the setup, for example:
   `PY recording_analysis\01_intermediates\plots\p01_timeline.py --only B1`
4. Read section 3.9 for the completed plot additions. Review Tier 1 and tune the candidate filters next. Ask the user before you install libraries or change the plan.

# Part B. Plan

This part has the plot plan and the development steps that follow Layer 1.

## 1. Status

| Item | State |
|---|---|
| Layer 0 catalog (`00_catalog`) | Done. 9,856 team-games. |
| Layer 1 build | Done. 4,926 folders, 0 errors, 20.3 GB. `weight` was replaced by `weight_b3` on 2026-12-17 (4,907 files, 0.022 GB). |
| Exploration plots | 47 figures: 20 original, 13 new Tier 1, 14 new Tier 2. See sections 3.1 and 3.9. |
| Weight data | Only bucket B3 (team b) exists. See section 2 and `missing_weight_data.md`. |
| Layer 2 (`02_query_tables/summary.duckdb`) | Not started. It waits for the plot review. |
| Open checks | Skeleton clock offset. Audio time origin. |

## 2. Weight data fault and its effect

The recorder wrote the wrong load cells to `weight.parquet`. The game period is over, so nobody fixes it.
Full description: `missing_weight_data.md`.

- Side a: `bucket_1_g` = load cell 11, `bucket_2_g` = load cell 12 (both belong to bucket B3 of team b), `bucket_3_g` = 0.
- Side b: all columns are 0.
- Load cells 1 to 10 are not in any file. No score over time exists.
- The only valid score is the final `score_a` / `score_b` in `games_index.csv`.
- The Layer 1 check ran for all 4,907 games with a weight file. All games show the fault.

Done on 2026-12-17:

- The dataset `weight` (one file for each team-game) was deleted. It is replaced by `weight_b3` (one file for each game, columns `cell11_g`, `cell12_g`, `b3_g`).
- The manifest rows of `weight`, the plot cache and the figure H2 were deleted. The plot code of H2 was removed.
- Check of the recovered data: the final `b3_g` and the ledger score of team b have a correlation of 0.49 (Spearman 0.35, 4,905 games). Most final values are 0.

Rules that follow:

1. Use the ledger score for every score plot and every Layer 2 score column.
2. Do not call `weight_b3` a score. It is one bucket of one team. Use it only for plots about bucket B3, with that label.
3. Do not publish the raw `weight.parquet` files as bucket weights. Publish `weight_b3` with the fault note, or do not publish weight data.
4. State the fault in the paper. A reader of the published data must know that the weight data is partial.

## 3. Plot plan

### 3.1 Original plots (20)

A3, A4, B1, B2, C1, C3, C6, C7, D1, E1, E7, F1, G1, G4, G7, H1, I1, I2, I4, K1.
The scripts are `plots/p01_timeline.py` to `plots/p06_media_score.py`. Options are in `plots/plots.ini`.

Change for the done plots:

- H2 (weight against ledger score) was deleted on 2026-12-17 (code, figure and cache).
- H1 is correct. It uses the ledger score.

### 3.2 Cancelled because of the weight fault

| ID | Plot | Reason |
|---|---|---|
| H3 | Cumulative weight curves over time | No score over time |
| H4 | Time to first score | No score over time |
| H5 | Bucket share of the final score | Buckets A1 to A3 and B1, B2 are not recorded |
| H6 | Number of weight changes per game | Only one bucket is valid |

### 3.3 Changed to use the ledger score only

| ID | New plot | Note |
|---|---|---|
| D7 | Mean number of active joints (k) against the final score, one point per team-game | Show that 27% of the team-games score 0 |
| H7 | Final score against total travel | Same note |
| H8 | Score margin between the two teams, from the ledger | Games with a score of 0 for both teams are a separate group |
| K4 | Game index in a session against the final score | Needs K2 and K3 first |

### 3.4 Merged or moved

| ID | Action |
|---|---|
| C8 | Merge into C7 (one figure with a panel per joint count) |
| E2 | Merge into E1 (add the P95 value to the legend of each joint) |
| A6 | Merge into A5 |
| A8 | Merge into A7 |
| G5 | Merge into G2 |
| L1, L2, L3 | Make a QA table, not plots. The build already passed these checks. Write the numbers into `summary.md` |

### 3.5 Need a new input before they can be built

| ID | What is missing |
|---|---|
| G8 | Velocity limits per profile. Read them from `config/profiles/*.yaml`. `two_teams_slower1` has no profile file, so skip that era |
| G10, G11 | Random control windows. The L1 fault windows have matched controls for G7 only. Make a second control sample, or reuse the G7 controls |
| I11 | Read the first skeleton frame from `skeleton_frames`. The manifest does not have this value (not checked) |
| A5, A6 | Check that the manifest has the columns `median_dt_ms` and `max_gap_s` |

### 3.6 Blocked by an open check

Draw these only with the label "alignment not verified".

- Skeleton clock offset: I3, I8, I11, J6 (and I2 if time is aligned to the game).
- Audio time origin: J4, J5, J6, J7.

### 3.7 Implementation order

Build each tier in its own run. Check numbers from the cache, and open only a few PNG files in one chat turn (the image limit is 20).

**Tier 1: choose the filters (short games and games with no input).**

| ID | Plot |
|---|---|
| A1 | Games per day, stacked by profile |
| A2 | Availability heatmap of datasets and dates |
| A5 (+A6) | Sample interval and largest gap per stream |
| A7 (+A8) | Row count and bytes against game duration |
| B3 | Configured play length against actual active time |
| B4 | Tutorial duration |
| B6, B7, B8 | Pause time, pause count, time from game start to play start |
| C2 | Per-joint travel |
| C4 | Practice-phase length |
| C5 | Number of players seen in practice (0 to 6) |
| C12 (new) | Scatter of active play time against total travel, one point per team-game, with the candidate cut-off lines |
| C13 (new) | Histogram of the share of play time with a dial that moves above `active_dps` |

C4 and C5 show what the practice sequence does. C12 and C13 are new. They help to set the "short or no input" rule together with B1, C1 and C3 (done).
Start values for the filter: play time under 60 s, total travel under 3 rad, or both. Change them in `plots.ini` after you look at the plots.

**Tier 2: control and behaviour.**
C9 to C11, D2 to D6, D7 (ledger), E3 to E6, E8, F2 to F7, G2, G3, G6, G8 to G13, H7, H8, K2 to K5.

**Tier 3: people and audio (needs the open checks).**
I3, I5 to I10, I12, J1 to J7.

The estimate before section 3.9 was about 45 remaining plots. Section 3.9 lists
the new figures and the remaining Tier 2 IDs. Timing-dependent Tier 3 plots still
wait for the skeleton or audio checks.

### 3.8 Rules for every new plot

- Add a section `[plot.<id>]` in `plots.ini` for the range, bins and the filter.
- Use a cache name that has the plot ID. Axis changes must not scan the 20 GB again.
- Plots are pooled (sides and eras together). Split only when you ask for it. Fault rate by era is confounded (slower profiles have a higher fault rate). Do not call it an effect.
- Name a score plot "ledger score".

### 3.9 Audit and new plots (2026-12-17)

Weight cleanup was checked again. No old `data/weight/` folder, old `weight`
manifest rows, H2 figure, H2 cache or executable weight-to-score plot remains.
The cached H1 table has 9,810 team-game rows. Every value equals the catalog's
ledger score. Raw weight files and catalog file-size fields stay: they describe
the source files, not valid bucket scores. `build_weight` is the current B3
builder, not an obsolete script. No raw data or production code was changed.
Plot cache keys now include the catalog change time as well as the manifest
change time. A catalog update therefore invalidates old ledger-score results.

New script `plots/p07_quality_timing.py` makes Tier 1 plots:
A1, A2, A5 (+A6), A7 (+A8), B3, B4, B6, B7, B8, C4, C5, C12, C13.
C2 already exists as the per-joint panel C1b. Do not duplicate it.

- A2 uses all on-disk games or team-games as the denominator. A nonempty
  audio file does not imply that all six microphones work; use A3/A4 for that.
- A5 reads raw spacing statistics from the manifest. A7 shows Layer 1 sizes.
- C4 uses controller practice rows and their next timestamps, clipped at the
  active-play interval end. It measures observed practice, not human presence.
- C5 uses the maximum skeleton `people_count` over the team's observed practice
  envelope, including internal pauses. It never uses `person_id`. No overlapping
  frames means missing data, not zero people. Values above six appear as `6+`.
  The assumed offset is zero, set in `[plot.C5]`; alignment is not verified.
- C12 compares active play time with whole-recording ledger travel, which also
  includes tutorial. The 60 s and 3 rad lines are candidates, not fixed rules.
- C13 uses all active-play haptic bins, not a sample. A bin must have finite
  speed for all six dials. Missing bins stay out of the denominator. The query
  also caches exact mean concurrency for D7 at all candidate thresholds.

New script `plots/p08_relationships.py` adds the following Tier 2 figures.
The old catalogue gave no descriptions for most Tier 2 IDs. The definitions
below are explicit choices for this implementation; they do not reconstruct
unrecorded catalogue descriptions.

| ID | Implemented definition |
|---|---|
| C9 | Each joint's share of whole-recording travel; zero-total teams excluded |
| D2 | Pairwise simultaneous dial activity in sampled free play, at each candidate threshold |
| D7 | Exact mean concurrency during active play against final ledger score |
| E3 | Dial speed against absolute lead, sampled free play, one panel per joint |
| F2 | Path-only, proximity-only, both and neither limiting, by phase; sampled controller rows |
| G2 | Play fault count per team-game, including zeros only where robot output exists |
| G3 | Fault duration against the duration of its matched global pause |
| G6 | First fault time in countdown time, conditional on a play fault; event-free teams counted separately |
| H7 | Whole-recording travel against final ledger score; zeros retained |
| H8 | Signed final ledger score margin; both-zero games in a separate panel |
| K2 | Same-day gap from one recording's end to the next recording's start |
| K3 | Length of a temporal run of games, using the candidate gap threshold |
| K4 | Median and interquartile final ledger score by game position in a temporal run |
| K5 | Median and interquartile whole-recording travel by game position in a temporal run |

Temporal runs use `[sessions] max_gap_s = 120` as a candidate. They split at
local midnight and at overlapping recordings. They do not identify the same
players, a visit, or learning. K4/K5 show the sample count at each position.
Runs are formed before optional plot filters, so filtering does not renumber games.

Validation: all 27 new figures were generated. C5 maxima and frame counts were
checked independently against source frames for zero-count, positive-count and
missing-frame cases. C13/D7 were checked against three complete haptic files at
all three thresholds. Uniqueness, valid-bin ranges and temporal-run boundaries
passed. C5 has 5,961 teams with overlapping frames and 3,854 with no overlapping
frames among 9,815 teams with observed practice. The largest raw frame count is
17; it is not a verified count of participating players. The temporal grouping
has 1,372 runs over 4,908 recorded games; the largest has 46 games at the candidate
120 s cutoff. This is another reason not to interpret runs as known player groups.

The Tier 1 set is ready for visual review and threshold tuning. The remaining
Tier 2 catalogue IDs (C10-C11, D3-D6, E4-E6, E8, F3-F7, G8-G13) are not implemented.
They need agreed definitions; some also need profile limits or control windows.
Tier 3 timing checks remain open. The Layer 2 table builder has not started.
Existing exploration plots retain `filter = none`. The selected rules below
are recorded for the next filtering implementation; they have not redrawn plots.

### 3.10 Provisional team-game rules (not enabled)

The duration and travel thresholds below were discussed, and were recorded before
the user had finished the full rule set. They are not enabled. The user also wants
mostly-inactive and high-interruption flags, with per-plot application still to be
decided. Do not treat the two-rule counts below as an agreed final sample.

1. Keep a team-game only when `configured_play_s - active_play_s < 5` seconds.
   The comparison is strict. A deficit of exactly 5 s fails. An overrun passes.
   The duration comes from shared game state, so both sides get the same result.
2. Keep a side only when the sum of its six joint paths is at least 3 rad.
   Do not require both sides to pass. This is whole-recording ledger travel,
   including tutorial, not travel during active play alone.
3. Missing required duration or travel cannot pass these rules. Do not use zero
   for a missing measurement.

The premature threshold record is `02_query_tables/layer2.ini`, section `[selection]`.
The proposed high-interruption rule is paused play over 60 s. The proposed
mostly-inactive rule is no dial moving in at least 90% of valid unpaused-play bins;
its movement estimator and threshold remain under investigation. No score or media
exclusion was selected. The final shared configuration location is still pending.

Counts from the current on-disk corpus (9,852 team-games = 4,926 games x 2):

| Selection step | Team-games removed at this step | Team-games left |
|---|---:|---:|
| Missing state/duration | 36 | 9,816 |
| Configured minus active play is at least 5 s | 778 | 9,038 |
| This side's travel is below 3 rad | 839 | 8,199 |
| This side's travel is missing | 2 | 8,197 |

The combined rules exclude 1,655 team-games (16.8%) and retain 8,197 (83.2%).
The retained sample has both sides from 3,823 games and one side from 551 games.
The other 552 games contribute no retained side. All 8,197 retained sides have
ledger rows. Ledger-only games without a raw recording are not in this denominator.

### 3.11 Speed-estimator comparison (diagnostic only)

`plots/compare_speed_methods.py` compares three estimator families:

- Reported speed: absolute mean signed speed per existing 20 ms bin, then the
  200 ms (10-bin) rolling median used by the earlier diagnostic.
- Position difference: absolute net displacement over a centred 200 ms window.
- Savitzky-Golay: raw signed dial position in dial degrees, interpolated using
  actual timestamps to a 100 Hz grid; quadratic first derivative, then magnitude.
  The two SG windows have 11 and 21 samples, spanning 100 and 200 ms first-to-last.
  For symmetric centred windows, this derivative equals the local linear
  least-squares slope. It is not a robust regression or outlier-rejection step.

All results are compared on the same 50 Hz target bins. No threshold is applied
to the plotted traces. Full finite windows are required, raw interpolation gaps
over 50 ms and state changes are not crossed, and missing samples remain missing.
Position resets within a state are not automatically detected. The examples have
a shared position reseat about 34 ms after play entry; the main diagnostic plots
start at 1 s for readability. This display choice is not a final reset policy.

The reviewed examples are `2026-09-27_16-31-14` side a (2.394 rad travel) and
`2026-08-09_14-47-00` side a (112.819 rad). PNG comparisons, event close-ups and
numeric CSV companions are in `plots/diagnostics/`. All previous views remain.

The `--pilot` command selects up to two completed no-pause sides from each of
three travel strata in each of four profiles, plus the two reviewed examples:
26 side-games. The exact sample is `speed_method_pilot_selection.csv`. Per-side
metrics are `speed_method_pilot_metrics.csv`. It is stratified, not representative
of population prevalence. Completion/pause conditions only select this diagnostic
sample; they do not enable corpus exclusion rules.

Noise references are complete 2 s raw-position blocks with a per-channel range
of at most 0.2 dial degrees. Each block has a 100 ms inner margin. All estimators
share the same valid bins. The pooled reference has 1,348,560 channel-bins:

| Estimator | P99 speed | P99.9 speed | Maximum speed |
|---|---:|---:|---:|
| Reported speed, 200 ms median | 0.900 | 1.725 | 31.200 |
| Position difference, 200 ms | 0.500 | 0.698 | 1.000 |
| SG derivative, 100 ms | 1.059 | 1.364 | 2.662 |
| SG derivative, 200 ms | 0.440 | 0.695 | 1.347 |

Units are dial degrees/s. These are near-stationary position proxies, not labelled
absence of human input. Their selection favours small position-derived speeds,
so do not present these numbers as measured classification accuracy. See
`speed_method_pilot_quiet_proxy.csv` for exact values.

Current recommendation for further validation: 200 ms SG position derivative
(equivalently, a local least-squares position slope) and a provisional 2 dial deg/s
movement threshold; check 1 and 3 dial deg/s for sensitivity. This is not a final
rule. Physical dial motion can include force-feedback-driven motion. Known resets,
remaining position glitches, and confirmed slow human turns need review before
claiming meaningful intentional input. SG uses net signed slope, so reversals
within the window can cancel.

Validation passed for known velocities, units, offset invariance, equivalence to
the local least-squares slope, and state/gap/missing-value boundaries. No raw or
Layer 1 data was modified and no analysis exclusion filter was enabled.

### 3.12 Local Node filter explorer

`01_filter_explorer/` is a separate inspection tool. The user asked for a local
browser viewer and copied data, not a hosted site. `start.cmd` launches its
dependency-free Node server and opens `http://127.0.0.1:4319`. An existing Node
runtime is used; on this machine the launcher can reuse VS Code's embedded Node.
No packages were installed. Python is used only for offline `prepare_data.py`.

Six preset side-games are copied under its git-ignored `data/raw/`, totalling
about 21.5 MB after adding controller logs for the context bars. `data/sides/` holds self-contained 100 Hz browser JSON plus gzip
copies and source hashes. The Node viewer reads only this folder. The original
recordings and Python are not needed at viewing time. More sides can be added
with the preparation CLI; see its header and the explorer README.

Five linked views are stacked vertically: physical dial position, SG dial
speed, absolute robot-space lead, measured robot position, SG robot speed.
The six joint colours are consistent. The browser computes both speed streams
with the same adjustable local-slope/SG support, initially 200 ms. Thresholds
on dial speed, lead and robot speed independently shade their own plots when
any axis exceeds the threshold. Zoom and hover share one time axis. Missing
support stays unknown. Y caps and hidden traces do not alter threshold counts.

Three bars above the plots share their exact time alignment and hover cursor:
game stage, side-specific P1-P6 practice/free play, and running/paused status.
The practice bar uses copied raw controller `practice_player` observations,
holds each for at most 250 ms, and shows uncovered time as unknown. Code zero
means free play only within the play state; tutorial is never called free play.
All six current presets have no paused play, so their run/pause bar is running.
The browser test also checks a synthetic paused interval independently of practice.

Default references are 2 dial deg/s, 1 robot deg lead and 0.2 robot deg/s. They
are browser-only exploratory controls, not agreed or enabled corpus exclusions.
The initial view starts 1 s after play entry to leave the known coordinate
reseat outside the display. All play and whole-recording views remain available.

Validation passed: seven Node math/context tests, four practice-export tests, real-browser interactions across all
six copied sides, desktop/mobile inspection, launcher start/stop, copied hashes,
and 18,720 real-data JavaScript/SciPy derivative probes at four support settings.
The largest observed derivative difference was under 0.000012 deg/s; missing
support masks matched. No raw recordings or intermediate datasets were modified.

## 4. Development steps

1. **Housekeeping.** Done: H2 was deleted and the weight dataset was replaced by `weight_b3`.
2. **Plots.** Build Tier 1, tune, and choose the filters. Then Tier 2. Then Tier 3 after step 5.
3. **Filter decision.** Completion and per-side travel thresholds are recorded in `02_query_tables/layer2.ini` (section 3.10). The future Layer 2 builder and plot selection must read these same values. Pause and media rules remain undecided.
4. **Layer 2.** Make `02_query_tables/summary.duckdb`. One row per team-game. Columns can be added or overwritten without a full rerun. Plan for the columns:
   - Keys and context: `game_id`, `side`, `profile_name`, `era`, `date`, `play_start_local_hour`.
   - Completion: configured play time, actual active time, pause time, pause count, flags (short, completed, skipped).
   - Activity: total travel, per-joint travel, share of time active, mean and maximum of k, switch rate, one-sided flag, no-input flag.
   - Control: lead statistics, share of time over the lead threshold, share of time limited, collision share.
   - Faults: fault count, fault time, first fault time.
   - Media (only where the status is ok): people count statistics, mic availability, speech share.
   - Score: `score` from the ledger only. No weight columns.
5. **Open checks.**
   - Skeleton clock offset: cross-correlate skeleton motion with the haptic or robot activity, or with audio. Write the result in `summary.md` and make a per-game offset column.
   - Audio time origin: compare the audio start with the game start.
6. **Player-count classifier** (`04_players`). It is a separate part of the paper. It starts after the skeleton offset is known.
7. **Publish** (`05_publish`). Do not publish `weight.parquet` as it is. Publish `weight_b3` with a clear note about the fault, or do not publish weight data. Keep the file count low (one package per dataset and month).

## 5. Working rules

- Run long builds detached (`Start-Process` with log files in `data/`). A build in an attached terminal can stop when another command times out.
- Write the completion file last (the primary output is already written last).
- Rebuild Layer 1 only when the raw data, a builder or a parameter in `intermediates.ini` changes. Do not rebuild for plots, thresholds or Layer 2.
- Use the `game` Python environment: `C:\Users\yck01\miniconda3\envs\game\python.exe`. Ask before you install new libraries.
- Run a plot script from the repository root, for example:
  `C:\Users\yck01\miniconda3\envs\game\python.exe recording_analysis\01_intermediates\plots\p06_media_score.py --only H1`
