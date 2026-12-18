# Recording data: size and frequency facts

Measured read-only on 2026-12-17 from `recordings/games` and `recordings/external_media_index.csv`
(conda env `game`, pyarrow 24.0.0). Raw logs were not modified. Figures marked "sample game" come from
`recordings/games/2026-08-18/11-10-21`, a ~300 s full game, so treat them as one example, not a population statistic.

## Terminology

This glossary uses ASD-STE100 Simplified Technical English. The sections below the glossary do not use it yet.
Terms in the same group are close in meaning.

### Data and files

- **Game**: One play session. It has one folder in `recordings/games/<date>/<time>/`. Two teams play in it.
- **Side**: One of the two teams in a game. The value is `a` or `b`.
- **Team-game**: One side of one game. It is the main unit of analysis. The corpus has about 9,850 team-games.
- **Player**: A person who turns one dial. A team has six players. Player N moves joint N.
- **Joint**: One of the six axes of the robot arm. Joint 1 is the base. Joint 6 is the last wrist.
- **Dial**: The haptic knob of a player. A motor in the dial pushes the dial toward the robot position.
- **Raw log**: A file that the game recorder writes in `recordings/`. The analysis never changes raw logs.
- **Ledger**: The file `recordings/games_index.csv`. It has one row for each game. It has the final score and the joint distances.
- **Catalog**: The table that `00_catalog` builds. It has one row for each team-game. It shows which files exist.
- **Parquet**: A column-based file format. It stores typed columns and compresses well.
- **DuckDB**: A database program that runs SQL on parquet files. It does not need a server.
- **Era**: A period in which one robot profile was in use. The profile name in the ledger shows the era.
- **Profile**: A configuration file in `config/profiles/`. It sets speed limits, game length and hardware.

### Layers

- **Layer 0**: The raw logs in `recordings/`. They are read-only.
- **Layer 1**: Smaller parquet files that `01_intermediates` makes from the raw logs. They have one shared time scale.
- **Layer 2**: Tables with one row for each team-game. They have metrics and labels. `02_query_tables` makes them.
- **Dataset (Layer 1)**: One kind of Layer 1 file, for example `robot_20hz`. `01_intermediates/DATASETS.md` describes each one.
- **Unit**: The part of the data that one build job handles. It is a game or a team-game.
- **Manifest**: The table of all Layer 1 files. It has the row count, the size and the build status of each file.
- **Stamp**: Three values in the footer of a Layer 1 file: builder version, parameter hash and input fingerprint.
- **Stale**: A file is stale when its stamp is different from the current builder, setting or raw input. The runner rebuilds stale files.
- **Fingerprint**: A short code from the name, size and change time of the raw input files.
- **Cache (plots)**: A parquet file with the result of a plot query. The plot scripts reuse it to draw faster.

### Time

- **t0**: The first time stamp in `state_global.parquet` of a game. All gameplay times are relative to t0.
- **Bin**: A time slot of 50 ms (20 Hz). The bin number is `floor((time - t0) / 50 ms)`.
- **Grid**: The list of bins that cover a recording.
- **Interpolation**: The calculation of a value between two raw samples on a straight line.
- **Gap**: A time with no raw samples. The builder writes NaN when a gap is longer than 0.05 s.
- **Native rate**: The sample rate in the raw log. Layer 1 keeps it for the controller and the fault windows.
- **Clock offset**: The time difference between two device clocks. The skeleton and audio offsets are not known yet.

### Game flow

- **Stage**: A step of the game: `daydreaming`, `idle`, `tutorial`, `play`, `reset` or `conclusion`.
- **Tutorial**: The stage that teaches the players. It lasts 90 s in the standard profiles. A player can skip it.
- **Play**: The stage in which the teams score. The standard length is 300 s.
- **Practice**: The first part of play. Each player moves one joint to a target, one player after the other.
- **Free play**: Play after practice. All players can move at the same time.
- **Countdown**: The time that remains in a stage. It does not run when the game is paused.
- **Configured play length**: The countdown at the start of play, in seconds.
- **Active play time**: The play time in which the game is not paused.
- **Completed game**: A game in which the active play time is close to the configured play length.
- **Skipped game**: A game that ends early because an operator pressed the skip button.
- **Aborted game**: A game with very little play time. The exact limit is not set yet.
- **One-sided game**: A game in which one team moves its robot and the other team does not.
- **Session**: A group of games that follow each other with short gaps. The gap limit is not set yet.
- **Rewind**: The robot motion at the end of a game. The robot goes back on the path of the game.

### Robot and safety

- **Pause**: A state in which the game does not run. The recorded column is `paused`.
- **Protective stop**: A safety stop of the UR robot. The robot stops all motion and shows a fault.
- **Fault**: The state in which `fault_active` is true. In this corpus, nearly all faults are protective stops.
- **Fault episode (fault event)**: One run of consecutive fault samples. One row in `fault_events` is one episode.
- **Fault window**: The raw samples from 3 s before to 3 s after a fault start.
- **`rtde_control_error`**: A fault reason. It occurs 5 times in the corpus, always after a protective stop in the same episode.
- **Recovery gap**: The time of about 2.7 s at the end of a protective stop. The robot file has no samples in it.
- **Travel**: The sum of the size of all joint angle changes, in radian. The ledger calls it distance.
- **Velocity limit, acceleration limit**: The maximum joint speed and acceleration that the profile sets.
- **Acceleration peak**: The largest acceleration of the raw samples in a bin.
- **Jitter proxy**: The root mean square of the fast part of the joint velocity. It is not a vibration measure.
- **Spike**: A single raw sample that jumps and returns. The cause can be an encoder fault or a serial fault.

### Control

- **Lead**: Dial position minus robot position, in robot degrees. A large lead means the player runs ahead of the robot.
- **Clamp**: A speed factor from 0 to 1 that the controller applies.
- **`clamp_path`**: The factor from the path check. It is 0 when the direct path is in collision.
- **`clamp_prox`**: The factor from the proximity check. It is below 1 when a joint is near a block.
- **`clamp_final`**: The combined factor. A value below 1 means that the speed is limited.
- **Limited**: A sample with `clamp_final` below the limit in `plots.ini` (0.99).
- **Proximity**: The distance of a joint to a position that the collision model blocks.
- **Collision model**: The simulation that checks the planned motion against the robot cell. It is not a robot sensor.
- **Gear ratio**: The factor from dial degrees to robot degrees. It is -0.1 in the profile files.
- **Haptic torque**: The motor current of a dial, in milliampere.

### Analysis words

- **Active joint**: A joint whose dial speed is above a threshold. The threshold is not set yet.
- **Concurrency (k)**: The number of joints that are active at the same time.
- **Over-lead**: A lead that is larger than a threshold. The threshold is not set yet.
- **Peak**: The sample with the largest size in a bin. The sign is kept.
- **Superposed epoch**: A plot that aligns many events at time 0 and shows the mean over time.
- **Matched control**: A time window without a fault that has the same joint, era and game phase as a fault window.
- **Preliminary flag**: A temporary filter in a plot, for example "short games". It is not a Layer 2 rule.
- **Pooled**: Plotted with all sides and eras together.
- **Split**: Plotted with a separate line or panel for each side or era.

### Score and weight

- **Bucket**: One of three containers of a team. A bucket holds the balls that the robot moves.
- **Load cell**: The sensor that weighs a bucket. Each bucket has two load cells. The system has 12 load cells (numbers 1 to 12).
- **`weight` dataset**: Not built any more. The raw `weight.parquet` files have the wrong load cells (see "Known data fault: weight").
- **`weight_b3` dataset**: The Layer 1 dataset with the load cells 11 and 12 (bucket B3 of team b). It is one bucket, not the game score.
- **Score**: The integer in the ledger. It is the only score in the data. The data has no score over time.

### Media

- **Skeleton**: The body key points that the Jetson camera system finds. Each person has 17 key points.
- **`people_count`**: The number of people that the tracker finds in one camera frame.
- **Detection**: One person in one camera frame.
- **Track number (`person_id`)**: The number that the tracker gives to a person. One person can get many numbers in a game.
- **VAD**: Voice activity detection. It is 1 when a microphone hears a voice.
- **Loudness**: The openSMILE value `Loudness_sma3` of a microphone.
- **Microphone (mic)**: One of six microphones of a team. Microphone N is near player N.
- **Player-count classifier**: A future method that finds how many players play, who joins and who leaves.

## Corpus size

| Item | Value |
|---|---|
| Date range | 2026-07-08 to 2026-11-21 (ledger ends 2026-11-20) |
| Game folders on disk | 4,926. Ledger: 4,907 rows; 4,905 games are in both. |
| Team-games (one row per game per side) | 9,856 catalog rows, including 4 rows for ledger-only games |
| Total size of `recordings/games` | 200.1 GB |
| Gameplay telemetry only (haptic, robot, controller, weight, state) | 40.0 GB (~8.1 MB per game, both teams) |

### Bytes by file type

| File | GB | Share of total |
|---|---|---|
| `*.mp4` raw video (176 games) | 88.3 | 44.1% |
| `opensmile_lld.parquet` (audio features) | 56.6 | 28.3% |
| `haptic.parquet` | 17.4 | 8.7% |
| `robot_actual.parquet` | 13.5 | 6.7% |
| `skeleton.parquet` | 9.7 | 4.8% |
| `game_controller.parquet` | 8.1 | 4.0% |
| `*.flac` raw audio (176 games) | 2.6 | 1.3% |
| `vad.parquet` | 2.5 | 1.2% |
| `weight.parquet` | 0.57 | 0.3% |
| `state_global.parquet` | 0.48 | 0.2% |
| `frames.parquet` | 0.43 | 0.2% |
| other | 0.007 | <0.1% |

Raw video and audio-feature files are 72% of the corpus. Neither is needed for the telemetry plots.
Raw video and raw audio were kept only for the 176 games where `raw_video`/`raw_audio` = 1 in `external_media_index.csv`
(consent does not cover releasing them).

## External media coverage (`external_media_index.csv`)

- 3,019 games from 2026-08-17 to 2026-11-21, about 61% of game folders. Earlier games have no skeleton or audio.
- Skeleton status: `ok` 3,014, `failed` 5.
- Audio status: `ok` 817, `partial` 2,171, `failed` 31.
- Games with no missing device: 823.
- Missing-device counts (games), by Pi and microphone:

| Device (mic) | Team | Missing in games |
|---|---|---|
| rpi5-13 MIC1 | a (player a5) | 677 |
| rpi5-11 MIC2 | a (a2) | 523 |
| rpi5-14 MIC2 | b (b2) | 522 |
| rpi5-15 MIC1 | b (b3) | 521 |
| rpi5-12 MIC1 | a (a3) | 403 |
| rpi5-11 MIC1 | a (a1) | 370 |
| rpi5-16 MIC2 | b (b6) | 360 |
| rpi5-13 MIC2 | a (a6) | 357 |
| rpi5-16 MIC1 | b (b5) | 352 |
| rpi5-14 MIC1 | b (b1) | 326 |
| rpi5-15 MIC2 | b (b4) | 318 |
| rpi5-12 MIC2 | a (a4) | 307 |
| jetson | both | 5 |

Mic to player mapping is stored per game in `external_media_manifest.json` (`rpi5-11..13` = team a players 1-6, `rpi5-14..16` = team b).
A missing mic affects only its own team, so availability must be counted per side, not per game.

## Sampling rates (sample game; confirm across games)

| Stream | Median dt | Approx. rate | Rows in sample game |
|---|---|---|---|
| `state_global`, `game_controller` | 66 ms | ~15 Hz | 4,767 |
| `haptic` (6 dials) | 10 ms | ~100 Hz | 30,349 |
| `robot_actual` (RTDE) | 15 ms | ~65 Hz | 19,081 |
| `weight` | 55 ms | ~18 Hz | 5,453 |
| skeleton `frames` | ~57 ms | ~17 fps | 4,486 |
| audio `opensmile_lld` | 10 ms | 100 Hz | 14,112 |
| audio `vad` | 10 ms | 100 Hz | 22,910 |

The recorded rates are lower than the configured loop rates in `config/runtime.yaml`, so analysis should resample onto a common time grid
and not assume uniform sampling. Skeleton rows exist only for frames with at least one detection (2,545 skeleton rows vs 4,486 frames).
All gameplay streams share the `ts_wall_ns` clock. Skeleton uses `ts_unix_ms`; audio uses relative `time_ms`.

## Schemas

- `state_global`: `ts_wall_ns`, `stage` (`tutorial`, `play`, `reset`, ...), `paused` (global bool), `countdown_s`.
- `<team>/game_controller`: `in_collision`, `first_hit_detail`, `q_target_rad`, `v_cmd_rad_s`, `v_out_rad_s`, `clamp_path`, `clamp_prox`, `clamp_final`, `practice_player` (0 or 1..6), `prox_zones`.
- `<team>/haptic`: `dial_pos_rad`, `dial_vel_rad_s`, `torque_ma`, `dial_robot_deg` (all 6 joints).
- `<team>/robot_actual`: `q_rad`, `qd_rad_s`, `fault_active` (per team), `fault_reason`.
- `<team>/weight`: `bucket_1_g`, `bucket_2_g`, `bucket_3_g`. The names are wrong: side a holds load cells 11 and 12 and 0, side b holds 0. See "Known data fault: weight".
- `skeleton/<team>/skeleton`: `frame_id`, `ts_unix_ms`, `person_id`, `kp_x`, `kp_y`, `kp_score` (17 keypoints, pixel coordinates).
- `skeleton/<team>/frames`: `frame_id`, `ts_unix_ms`, `people_count`.
- `audio/<team><n>/opensmile_lld`: `time_ms` plus 25 low-level descriptors (e.g. `Loudness_sma3`, MFCCs, F0, formants). `audio/.../vad`: `time_ms`, `vad`.
- The recording window runs from tutorial entry to the end of play. Practice is a sub-state inside play (`practice_player`), not a separate stage.

## Game timing

- Configured: 90 s tutorial plus 300 s play (390 s) in `two_teams`, `two_teams_slower_10-04` and `two_teams_longer_duration` (the last has a comment hinting 600 s; the ledger shows some ~790 s games).
- Ledger profile names seen: `two_teams`, `two_teams_slower1`, `two_teams_slower_10-04`, `two_teams_longer_duration`. The `slower` profiles reduced speed and acceleration to cut protective stops.
- Robot limits per profile file (`tuning.robot` in `config/profiles/*.yaml`; joints J1..J6; `two_teams_slower1` has no profile file, so its values are unknown):

| Profile | `max_velocity_deg_s` | `max_acceleration_deg_s2` |
|---|---|---|
| `two_teams` | 15, 16, 20, 40, 50, 50 | 35, 50, 50, 80, 80, 90 |
| `two_teams_slower_10-04` | 12, 12, 16, 40, 50, 50 | 35, 30, 40, 80, 80, 90 |
| `two_teams_longer_duration` | 12, 12, 16, 40, 50, 50 | 35, 30, 40, 80, 80, 90 |
| `two_teams_record_session` (not in the ledger) | 15, 18, 25, 40, 50, 50 | 35, 75, 75, 105, 110, 110 |

  All of them use `gear_ratio` -0.1 for every joint, `prox_floor` 0.6 and `forward_timeout_ms` 40.
- `total_game_time_s` in the ledger includes pause time. Actual play time should be computed from `state_global` (play rows that are not paused) and compared with the configured length.

## Known data fault: weight

The game recorder wrote the `weight` files with the wrong load-cell numbers. The game period is over, so the fault stays.

- **Cause:** The recorder (`src/apps/gameplay_recorder/__main__.py`) looks up the keys "11", "12", "13" (team a) and "21", "22", "23" (team b). These are bucket numbers. The sensor publishes load cells with the keys "1" to "12".
- **Wiring** (`config/device_ports_and_addr.yaml`): A1 = cells 1, 2. A2 = cells 3, 4. A3 = cells 5, 6. B1 = cells 7, 8. B2 = cells 9, 10. B3 = cells 11, 12.
- **Result for side a:** `bucket_1_g` is load cell 11. `bucket_2_g` is load cell 12. Cells 11 and 12 belong to bucket B3 of team b. `bucket_3_g` is always 0, because cell 13 does not exist.
- **Result for side b:** All three columns are always 0.
- **Check:** All 4,907 games with a side a weight file were checked in Layer 1. In every game, `bucket_3_g` of side a is 0 in 100% of rows, and the side b file is all 0. The fault is in all dates.
- **What can be used:** The side a columns `bucket_1_g` and `bucket_2_g` are real tared grams of bucket B3 (team b). Layer 1 keeps them as `weight_b3`. The final B3 weight and the ledger score of team b have a correlation of 0.49 (Spearman 0.35, 4,905 games). Most final values are 0. The values show negative drift and large impact values (about -1,775 g to +1,721 g in September).
- **What is lost:** Load cells 1 to 10 (buckets A1, A2, A3, B1, B2) are not recorded in any file. No score over time exists for any team. The recorder keeps the score only as the last value for the ledger.
- **Only valid score:** The final `score_a` and `score_b` in `games_index.csv`.
- **More detail:** `missing_weight_data.md`. Effect on plots and the plan: `dev.md`.

## Open checks before trusting derived columns

1. Relation between `paused` and `countdown_s` during pauses. Answered: the countdown does not run during a pause (99.996% of paused rows).
2. Clock offset between skeleton `ts_unix_ms` and gameplay `ts_wall_ns`. Open. The first skeleton frame is within -2.3 s to +2.4 s of t0 in 38 pilot team-games.
3. Audio `time_ms` origin. Open. The `vad` and `opensmile_lld` files have the same duration in the checked games.
4. How final bucket weights map to the integer ledger scores. Answered: they cannot be mapped. The recorder wrote the wrong load cells (see "Known data fault: weight"). The data has no score over time.
5. Reconcile ledger rows with game folders on disk. Answered: 4,907 ledger rows, 4,926 folders. 4,905 are in both. 2 ledger rows have no folder. 21 folders have no ledger row.

## Environment

`numpy` 2.4.6, `scipy` 1.17.1, `matplotlib` 3.10.9 and `pyarrow` 24.0.0 are installed in the `game` env.
The later Layer 1 build uses `pandas` 3.1.2 and `duckdb` 2.0.1 in the same environment.
See `dev.md` for the current environment and analysis status.

## GitHub free-tier limits (from GitHub docs)

Files over 50 MiB warn and files over 100 MiB are blocked. Repositories should be under 1 GB (strongly under 5 GB). Published Pages sites are limited to 1 GB.
Free Git LFS gives 10 GiB storage and 10 GiB/month bandwidth. Release assets have no total limit but each file must stay under the LFS per-file limit.
