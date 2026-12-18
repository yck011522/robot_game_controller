# Missing weight data

This file explains the weight-data fault. It tells you what the raw files hold, what is lost and what you can use.
Related files: `01_intermediates/DATASETS.md` (section 4.6), `summary.md`, `dev.md`.

## 1. Summary

- The game recorder wrote the wrong load cells to `weight.parquet`.
- Only the two load cells of one bucket (B3, team b) are in the files. They are in the wrong file and have the wrong column names.
- Load cells 1 to 10 are not in any file.
- No score over time exists for any team.
- The only valid score is the final `score_a` and `score_b` in `recordings/games_index.csv`.
- The game period is over. The fault stays in the production code and in all raw files.

## 2. How the sensor is wired

The system has 12 load cells. Each bucket has two load cells. Source: `config/device_ports_and_addr.yaml`.

| Bucket | Team | Load cells |
|---|---|---|
| A1 | a | 1, 2 |
| A2 | a | 3, 4 |
| A3 | a | 5, 6 |
| B1 | b | 7, 8 |
| B2 | b | 9, 10 |
| B3 | b | 11, 12 |

The sensor process publishes the message `telem.weight`. It has the field `cells_g`. The keys of `cells_g` are the load-cell numbers "1" to "12". The values are tared grams.

## 3. What went wrong

The recorder is `src/apps/gameplay_recorder/__main__.py`. It splits one `telem.weight` message into one row per team.
It uses this table (`_TEAM_BUCKET_CELL_IDS`):

| Team | Keys that the recorder looks up |
|---|---|
| a | "11", "12", "13" |
| b | "21", "22", "23" |

These numbers are the bucket identifiers of the game controller (`TEAM_BUCKET_IDS`). They are not load-cell numbers.
The recorder reads each value with `cells_g.get(key, 0.0)`. A key that does not exist gives 0.0 and no error.

| Raw file | Column | What it holds |
|---|---|---|
| side a | `bucket_1_g` | Load cell 11 (bucket B3, team b) |
| side a | `bucket_2_g` | Load cell 12 (bucket B3, team b) |
| side a | `bucket_3_g` | Always 0 (load cell 13 does not exist) |
| side b | `bucket_1_g`, `bucket_2_g`, `bucket_3_g` | Always 0 (load cells 21, 22 and 23 do not exist) |

The recorder does not write the `score` or the bucket values of `state.full` into `game_controller.parquet`. It keeps only the last score for the ledger.
So no other raw file has the load cells or the score over time.

## 4. What is lost and what stays

| Data | State |
|---|---|
| Load cells 1 to 10 (buckets A1, A2, A3, B1, B2) | Lost. Not in any file |
| Score over time, any team | Lost |
| Load cells 11 and 12 (bucket B3, team b) | Kept in the side a file. Not checked against the ledger |
| Final score of each team | Kept in the ledger (`score_a`, `score_b`) |

Other places that were checked and have no weight or score over time:

- `recordings/index.jsonl` and `bus.jsonl` do not exist (`docs/architecture/LOGGING.md` describes a plan that was not built).
- `logs/trace/bus_trace_latest.jsonl` is only the latest trace.
- `logs/display_broadcast_recording/` has four files from June 2026. The games start on 2026-07-08.
- The 176 `.mp4` files were not searched for a visible scoreboard.

## 5. How this was checked

1. The recorder code and the wiring file were read (sections 2 and 3).
2. All 2,628 files of September 2026 (17.5 million rows) were read:
   - Side a: `bucket_3_g` is 0 in 100% of the rows.
   - Side b: all three columns are 0 in 100% of the rows (one distinct value).
3. The `weight_b3` build repeated this check for every game (4,907 games with a side a weight file, all dates). Each output file has the stats `a_b3_zero_frac` and `b_file_all_zero`. Result: `a_b3_zero_frac` is 1.0 in all games, and `b_file_all_zero` is true in all games. The fault is in every game.

The first reading of the data was wrong. It looked like a raw load cell with drift and with zeros in many games.
The correlation of -0.21 between the final weight and the ledger score came from load cells 11 and 12, which do not decide the team score alone.

## 6. What Layer 1 does now

| Item | Before | Now |
|---|---|---|
| Dataset | `weight` (one file per team-game) | `weight_b3` (one file per game) |
| Source | Side a and side b files | Side a file only. The side b file is read only for the check |
| Columns | `bucket_1_g`, `bucket_2_g`, `bucket_3_g` | `cell11_g`, `cell12_g`, `b3_g` |
| Meaning | Wrong names | Load cells 11 and 12 and the bucket B3 sum of team b |

`b3_g = max(0, cell11_g) + max(0, cell12_g)`. This is the rule of the game controller for the bucket sum. The game controller also sets the sum to 0 when it is below `score_min_increment_g`. The dataset does not apply that limit.
Details of the columns are in `01_intermediates/DATASETS.md`, section 4.6. The builder is `build_weight` in `01_intermediates/l1_other.py`.

## 7. Rules for use

1. Use the ledger score for every score plot and every Layer 2 column.
2. Do not call `weight_b3` a team score. It is one bucket of one team.
3. Before you use `weight_b3`, know its quality. The final `b3_g` and the ledger score of team b have a correlation of 0.49 (Spearman 0.35, 4,905 games). Most final values are 0 (75% of the games have 2 g or less). B3 is only one of three buckets, so a weak link does not prove a fault. The data is real but partial.
4. Do not publish the raw `weight.parquet` files as bucket weights. If you publish them, add this fault note.
5. Say in the paper that the weight logging failed. Do not use words such as "bucket weight" or "weight over time" for the other five buckets.

How to check the fault again for every game:

```python
import duckdb, json
con = duckdb.connect()
m = con.execute("""
    SELECT stats FROM read_parquet('recording_analysis/01_intermediates/data/manifest.parquet')
    WHERE dataset = 'weight_b3' AND status <> 'no_input'
""").fetchdf()
s = m.stats.map(json.loads)
print(s.map(lambda d: d.get('a_b3_zero_frac')).min())     # must be 1.0
print(s.map(lambda d: d.get('b_file_all_zero')).all())    # must be True
```
