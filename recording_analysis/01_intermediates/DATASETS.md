# Layer 1 data files

This document explains how each Layer 1 file is made and what each row means.
Layer 1 is the folder `01_intermediates/data/`. The terms are in the glossary in `../summary.md`.


Current clean build (2026-12-18): 12.86 GB of intermediate Parquet, zero build errors, and 47 regenerated regular PNG plots. Motion output contains 76,308,268 haptic rows and 75,162,276 robot rows. The manifest is the authoritative inventory.

## 1. Purpose

Layer 1 changes the raw logs in `recordings/` into smaller files.
The new files have flat columns, fixed units and one shared time scale.
The build program never changes the raw logs.

## 2. Folder layout

Each dataset has its own folder. Each folder has one sub-folder for each date.

```
01_intermediates/data/<dataset>/date=YYYY-MM-DD/<HH-MM-SS>_<side>.parquet
01_intermediates/data/state_intervals/date=YYYY-MM-DD/<HH-MM-SS>.parquet   (no side)
01_intermediates/data/weight_b3/date=YYYY-MM-DD/<HH-MM-SS>.parquet         (no side)
```

- `<HH-MM-SS>` is the start time of the game folder. The time zone is Hong Kong local time.
- `<side>` is `a` or `b`. It is the team.
- One file holds one team-game. The exceptions are `state_intervals` and `weight_b3`. They hold one game.

The other files in `data/` are control files. Section 5 describes them.

## 3. Rules for all datasets

### 3.1 Keys

- Each file has the column `game_id` (text, for example `2026-07-11_16-03-08`).
- Each file with a side has the column `side` (`a` or `b`).
- Use these two columns to join datasets.

### 3.2 Time origin and bins

- The time origin t0 is the first time stamp in `state_global.parquet` of the game.
- All gameplay datasets use t0. Their times are relative to t0.
- A bin is a time slot of 50 ms (20 Hz). The column `bin` is the whole number `floor((time - t0) / 50 ms)`.
- Bin 0 starts at t0. A negative bin is a sample before t0.
- Skeleton and audio files keep the clock of their device. Do not join them to gameplay bins without a clock offset.

### 3.3 Units and joints

- Angles are in degrees. Speeds are in degrees per second. Torque is in milliampere.
- The column suffix `_j1` to `_j6` gives the joint. Player N moves joint N. Joint 1 is the base.
- `dial_deg` is in robot space. The gear ratio is already applied. It is -0.1 in all profile files that we have.
- `dialv_*` is the dial speed in dial space. It shows how fast the hand turns the dial.
- Lead is `dial_deg - q_deg`. A positive lead means the dial is ahead of the robot.

### 3.4 Missing values

- NaN means "no valid value". The builder writes NaN when the raw gap around the bin is longer than 0.05 s.
- Never fill NaN with zero. Zero is a real value.
- Position telemetry normally continues during pauses. SG speed is available through pauses when acquisition remains continuous; complete-window requirements create additional missing speed near stage changes, acquisition gaps and stream edges.

### 3.5 Stamps

Each file has three stamps in its footer. They are the builder version, the parameter hash and the input fingerprint.
The runner compares the stamps. If one stamp changes, the runner rebuilds that file. The footer also has a JSON text with the stats of the file.

## 4. Datasets

### 4.1 `state_intervals`

Source: `state_global.parquet`. Size: 0.02 GB. Files: 4,908. Rows: 20,906.

How the file is made:

1. Read the rows of `state_global.parquet`. Sort them by time.
2. Set t0 to the first time stamp.
3. Start a new interval when `stage` or `paused` changes.
4. Set the end of an interval to the start of the next interval. The last interval ends at the last time stamp.
5. Write the countdown value of the first row and of the last row of each interval.

One row is one interval. In an interval, the stage and the pause state do not change.
The file has no `side` column. Both teams use the same state.

| Column | Meaning |
|---|---|
| `t0_ns` | Wall-clock time of t0 in nanoseconds since 1970. |
| `seg_idx` | Number of the interval in the game. It starts at 0. |
| `stage` | Game stage: `daydreaming`, `idle`, `tutorial`, `play`, `reset` or `conclusion`. |
| `paused` | `true` when the game is paused. |
| `t_start_us`, `t_end_us` | Start and end of the interval in microseconds after t0. |
| `bin_start`, `bin_end` | The same times as bins. |
| `countdown_start_s`, `countdown_end_s` | Countdown at the first and last row of the interval, in seconds. |
| `n_rows` | Number of raw rows in the interval. |

Notes:

- The countdown does not change when the game is paused.
- The last interval can have zero length. A `reset` interval often has one row.
- The recording starts at tutorial entry. It ends at the end of play.

### 4.2 `haptic_20hz`

Source: `<side>/haptic.parquet` (about 100 Hz). Output: 20 Hz; counts and sizes are recorded in `data/manifest.parquet`.

How the file is made:

1. Read timestamps, mapped `dial_robot_deg`, physical `dial_pos_rad` and `torque_ma`; sort by time.
2. Keep bins whose start lies between the first and last raw sample. Interpolate mapped dial positions at each bin start; gaps above 50 ms remain NaN.
3. Convert physical `dial_pos_rad` to degrees, with no robot gear conversion. Interpolate on a 100 Hz internal grid.
4. Fit a centered quadratic Savitzky?Golay first derivative using 51 points (500 ms first-to-last support). Compute signed velocity before taking any absolute values.
5. Require a complete finite window within one acquisition run and game stage. Raw gaps above 50 ms, missing coordinates and stage changes split runs. Pause changes do not split a run. No extrapolation or edge padding is used; roughly 250 ms at each run edge remains unavailable.
6. Reduce signed SG velocity into each 50 ms output bin: arithmetic mean and signed greatest-magnitude sample. A bin containing unsupported SG points remains NaN. Ordinary speed plots use `abs(dialv_mean_dps)`; activity thresholds are a Layer 2 decision.
7. Aggregate torque from raw samples into mean and signed peak. `n_src` counts raw haptic samples, not interpolated SG points.
8. Count mapped-position single-sample spikes in footer statistics. No activity classifier or reset rejection rule is applied.

One row is one 50 ms bin of one team.

| Column | Meaning |
|---|---|
| `bin` | Bin number (section 3.2). |
| `n_src` | Number of raw samples in the bin. It is 0 when the bin has no raw sample. |
| `dial_deg_j1` to `_j6` | Dial position in robot space, in degrees. |
| `dialv_mean_dps_j1` to `_j6` | Mean dial speed in the bin, in dial degrees per second. |
| `dialv_peak_dps_j1` to `_j6` | SG velocity sample with greatest absolute magnitude in the bin; sign kept. |
| `torque_mean_ma_j1` to `_j6` | Mean motor current in the bin, in milliampere. |
| `torque_peak_ma_j1` to `_j6` | Motor current of the sample with the largest size in the bin. The sign is kept. |

Note: A spike is a jump of more than `spike_deg` (20 degrees) for one sample. The value then comes back. The full corpus has one team-game with spikes.

### 4.3 `robot_20hz`

Source: `<side>/robot_actual.parquet` (about 65 Hz). Output: 20 Hz; counts and sizes are recorded in `data/manifest.parquet`.

How the file is made:

1. Read the time, `q_rad`, `qd_rad_s`, `fault_active` and `fault_reason`. Sort by time.
2. Change the angles to degrees.
3. Make the bin list, in the same way as for `haptic_20hz`.
4. Interpolate `q_deg` at each bin start. Calculate `qd_dps` as the mean signed SG derivative of `q_rad` converted to robot degrees, using exactly the 100 Hz internal grid, 500 ms window and boundary rules described for haptic speed. Use NaN for unsupported windows and position gaps above 50 ms.
5. Retain raw reported `qd_rad_s` only as an input to the acceleration/jitter diagnostics below; it is not stored as the speed signal. For each raw sample, calculate the acceleration. It is the size of the velocity change divided by the time step. Use 0 when the time step is more than 0.1 s.
6. Set `acc_peak_dps2` to the largest acceleration in the bin.
7. For each joint, subtract a moving average of 5 samples from the velocity. Set `qd_hf_rms_dps` to the root mean square (RMS) of the difference in the bin.
8. Set `fault_code` to the largest fault code of the samples in the bin. Keep the last code for bins without samples.
9. Save the total path length of each joint in the footer. The runner uses the raw samples for this value.

One row is one 50 ms bin of one team.

| Column | Meaning |
|---|---|
| `bin`, `n_src` | Bin number and number of raw samples in the bin. |
| `fault_code` | 0 = no fault. 1 = `protective_stop`. 2 = `rtde_control_error`. 3 = `emergency_stop`. 4 = `safety_stop`. 5 = `program_not_running`. 6 = `rtde_receive_error`. 99 = other. |
| `q_deg_j1` to `_j6` | Measured joint angle, in degrees. |
| `qd_dps_j1` to `_j6` | Mean signed position-derived SG joint velocity in the bin, in robot degrees per second. |
| `acc_peak_dps2_j1` to `_j6` | Largest raw acceleration in the bin, in degrees per second squared. |
| `qd_hf_rms_dps_j1` to `_j6` | Jitter proxy: RMS of the fast part of the velocity, in degrees per second. |

Warnings:

- The raw robot file has a gap of about 2.7 s near the end of each protective stop. In the gap, `q_deg` and `qd_dps` are NaN. `fault_code` stays at the fault value.
- The jitter proxy is not a measure of vibration. The raw sample rate is only about 65 Hz.
- The footer value `travel_rad_j1` to `_j6` is equal to the ledger distance for all 58,860 checked values.

### 4.4 `fault_events`

Source: `<side>/robot_actual.parquet` and `state_global.parquet`. The builder of `robot_20hz` makes this file.
Size: 0.01 GB. Files: 1,815 (only teams with a fault). Rows: 3,117.

How the file is made:

1. Find each run of consecutive raw samples with `fault_active` true.
2. Set the start to the time of the first sample of the run.
3. Set the end to the time of the first sample after the run. If the run reaches the end of the data, use the last sample time.
4. Write the reasons in order. Join them with `>`.
5. Find the stage and the countdown at the start time.
6. Find the pause that starts between 1 s before and 2 s after the fault start.
7. Calculate the pause times.

One row is one fault episode of one team.

| Column | Meaning |
|---|---|
| `event_idx` | Number of the episode in the team-game. It starts at 0. |
| `t0_ns` | Wall-clock time of t0, in nanoseconds. |
| `start_us`, `end_us` | Start and end of the fault, in microseconds after t0. |
| `start_bin` | Bin of the start. |
| `dur_s` | Duration of the fault, in seconds. |
| `first_reason`, `reasons` | First reason, and all reasons in order (for example `protective_stop>rtde_control_error`). |
| `stage_at_start`, `paused_at_start` | Stage and pause state when the fault starts. |
| `countdown_at_start_s` | Game countdown at the start. |
| `play_elapsed_s` | Configured play time minus the countdown. It is NaN when the stage is not `play`. |
| `pause_start_us`, `pause_end_us` | Start and end of the matching pause. The value is -1 when no pause matches. |
| `pause_dur_s` | Pause duration, in seconds. It is NaN when no pause matches. |
| `pause_tail_s` | Pause end minus fault end, in seconds. |
| `pause_lead_ms` | Pause start minus fault start, in milliseconds. |

### 4.5 `controller`

Source: `<side>/game_controller.parquet` (about 15 Hz). Size: 1.79 GB. Files: 9,815. Rows: 104.6 million.

How the file is made:

1. Read all columns, but not `prox_zones`. Sort by time.
2. Change the angles and velocities to degrees.
3. Write the rows at the raw rate. The builder does not change the time scale.

One row is one raw controller sample of one team.

| Column | Meaning |
|---|---|
| `t_rel_us`, `bin` | Time after t0, in microseconds, and the bin. |
| `in_collision` | `true` when the collision model reports a collision. |
| `first_hit_detail` | Text of the first collision. It is empty when there is none. |
| `practice_player` | 0 = no practice. 1 to 6 = the player who does practice now. |
| `clamp_path` | Speed factor (0 to 1) from the path check. |
| `clamp_prox` | Speed factor (0 to 1) from the proximity check. |
| `clamp_final` | Final speed factor (0 to 1). A value below 1 means the speed is limited. |
| `q_target_deg_j1` to `_j6` | Joint target of the planner, in degrees. |
| `v_cmd_dps_j1` to `_j6` | Commanded joint velocity before the limit, in degrees per second. |
| `v_out_dps_j1` to `_j6` | Joint velocity after the limit, in degrees per second. |

### 4.6 `weight_b3`

This dataset holds the weight of one bucket only: bucket B3 of team b (load cells 11 and 12).
The recorder wrote the weight files with the wrong load cells. Read `../missing_weight_data.md` before you use this dataset.

Source: `a/weight.parquet` (about 18 Hz). The side b file is read only for a check. Size: 0.022 GB. Files: 4,907 (one for each game). Rows: 1.10 million.

How the file is made:

1. Read the time, `bucket_1_g` (load cell 11) and `bucket_2_g` (load cell 12) from the side a file. Sort by time.
2. Keep the first row and the last row.
3. Keep a row when a load cell differs by 1 g or more from the last kept row.
4. Keep a row when 5 s passed since the last kept row.
5. Drop all other rows.
6. Calculate `b3_g` as `max(0, cell11_g) + max(0, cell12_g)`. This is the rule of the game controller for a bucket sum.

One row is one kept sample. Use the value as a step function. The value stays the same until the next row.

| Column | Meaning |
|---|---|
| `game_id` | Game key. There is no `side` column. |
| `t_rel_us`, `bin` | Time after t0, in microseconds, and the bin. |
| `cell11_g`, `cell12_g` | Tared value of load cell 11 and of load cell 12, in grams. They can be negative (drift). |
| `b3_g` | Bucket B3 sum of team b, in grams. It does not use the deadband `score_min_increment_g` of the game controller. |
| `keep_reason` | 0 = first row. 1 = change. 2 = heartbeat. 3 = last row. |

The stats in the footer and in the manifest have two checks of the recorder fault. They are `a_b3_zero_frac` (share of side a `bucket_3_g` rows that are 0; it must be 1.0) and `b_file_all_zero` (it must be true).
All 4,907 games passed both checks, so the fault is in every game.

Warning:

- This dataset is not the score. It is one of the three buckets of team b.
- The other five buckets (A1, A2, A3, B1, B2) have no weight data. The data has no score over time.
- Use the final score in the ledger (`score_a`, `score_b`) as the score.
- In the last row of a game, `b3_g` is 0 for most games (75% of the games have 2 g or less). The correlation between the final `b3_g` and the ledger score of team b is 0.49 (4,905 games; Spearman 0.35).

### 4.7 `skeleton_frames`

Source: `skeleton/<side>/frames.parquet`. Size: 0.04 GB. Files: 6,030. Rows: 33.1 million.

How the file is made: sort the rows by `frame_id` and keep the three columns.
One row is one camera frame. The Jetson clock sets the time.

| Column | Meaning |
|---|---|
| `frame_id` | Number of the camera frame. |
| `ts_unix_ms` | Time of the frame in milliseconds since 1970 (Jetson clock). |
| `people_count` | Number of people that the tracker finds in the frame. |

### 4.8 `skeleton_detections`

Source: `skeleton/<side>/skeleton.parquet`. Size: 1.18 GB. Files: 6,030. Rows: 79.8 million.

How the file is made:

1. Read the 17 key points of each detection (x, y and score).
2. Calculate the mean score.
3. Calculate the center. Weight each key point with its score.
4. Calculate the bounding box. Use only key points with a score of 0.3 or more. If fewer than two key points pass, use all of them.
5. Count the key points with a score of 0.3 or more.

One row is one detected person in one frame. The file does not keep the raw key points.
A camera with no detection gets an empty file.

| Column | Meaning |
|---|---|
| `frame_id`, `ts_unix_ms` | Frame number and Jetson time. |
| `person_id` | Track number from the tracker. One person can get many numbers in one game. |
| `score_mean` | Mean key-point score. |
| `cx`, `cy` | Score-weighted center, in camera pixels. |
| `bbox_w`, `bbox_h` | Width and height of the bounding box, in pixels. |
| `n_kp_conf` | Number of key points with a score of 0.3 or more. |

### 4.9 `audio_10hz`

Source: `audio/<side><n>/vad.parquet` and `opensmile_lld.parquet` for the six microphones. Size: 0.56 GB. Files: 5,932. Rows: 21.9 million.

How the file is made:

1. Set the bin to `floor(time_ms / 100)`. The time is the time of the audio file.
2. For each microphone, calculate the share of voice-activity (VAD) frames that are on in each bin.
3. For each microphone, calculate the mean and the maximum of `Loudness_sma3` in each bin.
4. Write NaN for a missing microphone or bin.

One row is one 100 ms audio bin of one team.

| Column | Meaning |
|---|---|
| `bin` | Audio bin. It is not a gameplay bin. |
| `vad_frac_m1` to `_m6` | Share of VAD frames that are on (0 to 1). Microphone N is player N. |
| `loud_mean_m1` to `_m6` | Mean loudness in the bin. |
| `loud_max_m1` to `_m6` | Maximum loudness in the bin. |

Note: The VAD file and the loudness file of a microphone have the same duration in the checked games.

### 4.10 `fault_win_robot`, `fault_win_haptic`, `fault_win_controller`

Source: the three raw files of a team with a fault. The file `fault_events` gives the fault times.
Size: 0.13 GB in total. Files: 1,815 for each dataset.

How the files are made:

1. Read the start times from `fault_events`.
2. For each fault, select the raw samples from 3 s before to 3 s after the start.
3. Write the samples at the raw rate. Time 0 is the fault start.

One row is one raw sample inside a fault window.
All three files have `event_idx` (number of the fault in `fault_events`) and `t_rel_ms` (time from the fault start, in milliseconds).

| File | Other columns |
|---|---|
| `fault_win_robot` | `q_deg_j*`, `qd_dps_j*`, `fault_active`. |
| `fault_win_haptic` | `dial_deg_j*`, `dialv_dps_j*`, `torque_ma_j*`. |
| `fault_win_controller` | `clamp_path`, `clamp_prox`, `clamp_final`, `in_collision`, `q_target_deg_j*`, `v_cmd_dps_j*`, `v_out_dps_j*`. |

Note: The robot file has no samples during the gap at the end of a protective stop.

## 5. Control files in `data/`

| File | Meaning |
|---|---|
| `manifest.parquet`, `manifest.csv` | One row for each output file. Columns: `game_id`, `side`, `dataset`, `status`, `n_rows`, `bytes`, `seconds` and `stats` (JSON, parquet only). |
| `errors.csv` | Errors of the last run. The runner deletes the file when there is no error. |
| `build_stdout.log`, `build_stderr.log` | Logs of the detached build. |
| `plot_cache/` | Query results of the plots. You can delete the folder. |
| `duckdb_tmp/` | Temporary files of DuckDB. You can delete the folder. |

The `status` column has four values:

- `built`: the runner made the file in this run.
- `skipped`: the file was current.
- `no_input`: the raw input does not exist or has fewer than two rows.
- `error`: the builder failed. Read `errors.csv`.

## 6. When to rebuild

| Change | What to rebuild |
|---|---|
| New or changed raw files | The runner finds them with the fingerprint. Run the build again. |
| A value in `intermediates.ini` | Only the datasets that use that section. |
| A change in builder code | Increase the `version` of that dataset. Run the build again. |
| A new metric from existing columns | Nothing. Use Layer 2 or a plot. |
| A change of `bin_ms` | All gridded datasets. Do this change before a full build. |

## 7. How to build

Use the Python of the `game` environment. Run the commands from the repository root.

```
PY = C:\Users\yck01\miniconda3\envs\game\python.exe
PY recording_analysis\00_catalog\build_catalog.py
PY recording_analysis\01_intermediates\build_intermediates.py --workers 12
PY recording_analysis\01_intermediates\build_intermediates.py --games 2026-07-11_16-03-08 --force
```

Warning: Start a long build as a detached process. A command that shares the terminal can interrupt the build.
After an interruption, run the same command again. The runner skips all finished files.

## 8. How to read a file

```python
import duckdb
con = duckdb.connect()
df = con.execute("""
    SELECT bin, q_deg_j4, qd_dps_j4
    FROM read_parquet('recording_analysis/01_intermediates/data/robot_20hz/*/*.parquet')
    WHERE game_id = '2026-07-11_16-03-08' AND side = 'a'
""").fetchdf()
```

## 9. Known limits

- A 20 Hz grid has a Nyquist frequency of 10 Hz. The robot raw rate is only about 65 Hz.
- 18 game folders have no `state_global` file. They are not in the ledger. They have no Layer 1 files.
- The raw robot file has a gap of about 2.7 s at the end of each protective stop.
- The skeleton clock and the gameplay clock can differ. In 38 pilot team-games, the first skeleton frame starts between 2.3 s before and 2.4 s after t0. A clock offset is not known.
- The origin of the audio time is not known.
- The `weight_b3` dataset has only bucket B3 of team b (see section 4.6 and `../missing_weight_data.md`). It is not the game score. Buckets A1, A2, A3, B1 and B2 have no data.
