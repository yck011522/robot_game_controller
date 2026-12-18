# Valid side-games explorer

Double-click **start.cmd** to open **http://127.0.0.1:4320**. Keep its launcher window open; Ctrl+C stops the owned Node server and Python reader. This port is separate from the activity signal viewer at 4319.

The viewer classifies **one team-game side per point**. Movement, timing and activity data come from `../01_intermediates`. Final per-side scores are optional metadata from `../00_catalog/data/catalog.parquet`; raw recordings and weight-derived scores are not used. Current preparation covers 9,852 indexed sides, including 37 with unavailable haptic travel. Missing streams remain visible in counts and the searchable list; missing X/Y values cannot be drawn and are counted explicitly.

## Explore the rules

Each rule has an independent checkbox. **Any enabled matching rule excludes a side (OR).** Green means passes the enabled rules, red means excluded, and grey means an enabled rule cannot be resolved from available data. A known exclusion still excludes when another rule is unknown. The page opens with the rule choices saved in `valid_games.ini`.

| Rule | Exclusion condition |
|---|---|
| Never entered free play | No confirmed free-play entry after the observed practice sequence; optionally less than the chosen minimum observed unpaused free-play duration. The minimum defaults to 0, meaning entry alone is enough. |
| Short duration | Configured play duration minus unpaused play duration is **strictly greater than** the selected shortfall, initially 5 s. |
| Low dial travel | Whole-recording total dial-position travel is **below** the threshold in mapped robot degrees. The initial 0 is unset: choose a meaningful positive value before enabling it. |
| Low active-input share | Active duration divided by valid unpaused-play speed duration is **below** the chosen percentage. Initial exploratory values: 3 physical dial deg/s and 10%. |

Rule match counts are shown even for disabled rules. Sole-reason counts include only enabled exclusions; a side matching two enabled rules is counted once in the union total. Unknown required values never become zero. Coverage axes and selected-side details make partial observation visible; there is no additional hidden coverage rejection rule.

Changing controls does not automatically save. **Save settings** writes `valid_games.ini`; **Reload saved** discards the current unsaved settings. **Export classifications** downloads one CSV row per indexed side with the classifications, reasons, metric values, enabled rules and thresholds used. Layer 1 files are never written.

## Scatter axes and interaction

Matching **X axis** and **Y axis** radio columns offer 29 metrics, grouped into movement, timing, and coverage/faults:

- **Total score**: the selected side's final ledger score, in points (not the sum of both teams).
- Total dial travel, J1-J6 travel, largest dial travel share, active-input share and duration.
- **P95/P98 dial speed** and **P95/P98 absolute lead**, plus whole-recording robot-joint travel.
- Unpaused/configured play duration, duration shortfall, practice/free-play duration, time until free play, paused duration/count and recording duration.
- Valid position/speed/controller coverage and fault count.

The default is total dial travel against active-input share. Each axis supports linear or signed `log(1+abs(value))` scaling, retaining both zeros and negative duration shortfalls. Axis scaling never changes a rule. Hover a point for its values and reasons, click to select its complete metrics, drag a rectangle to zoom, Ctrl+wheel to zoom, and double-click or Reset zoom to reset. Overlapping points are not jittered; the searchable side list can select an exact identifier.

## Metric definitions

**Position-based travel:** for each dial, sum `abs(dial_deg[i]-dial_deg[i-1])` across consecutive 20 Hz rows whose positions are finite and whose game stage is unchanged. Do not bridge missing bins, missing positions, unknown state or stage changes. Pause transitions retain the same stage. Sum across all six dials for the total. The period is the **whole recording**, including tutorial and paused periods. `dial_deg` is already in mapped **robot degrees**; no gear conversion or speed integration is involved. Stored-position jitter and coordinate resets within a stage can contribute. At 20 Hz, this is observed resampled travel, not native-rate physical path length.

**Input activity:** use `abs(dialv_mean_dps)` already stored by Layer 1 (500 ms SG derivatives, signed bin means, in **physical dial degrees/s**). A bin is active if **any** of all six dials is strictly above the threshold. All six speed values must be finite for the activity denominator. Add each bin's actual overlap with **unpaused play, including practice**. The union is counted once, not summed over dials. The denominator is the valid observed speed duration; gaps are reported in coverage, never filled as inactivity. No SG computation happens here.

**Speed percentiles:** take the per-bin maximum absolute dial SG speed across six axes, requiring all six finite, during unpaused play. **Lead percentiles:** align mapped dial position and measured robot position by bin, take the maximum absolute difference across six axes with all six finite, without wrapping. Both are duration-weighted empirical P95/P98, including partial edge-bin overlaps. Speed uses physical dial deg/s; lead uses robot degrees. Percentiles are independent of the chosen activity threshold.

**Practice/free play:** native `controller.practice_player` codes 1-6 are practice stages, not people. Observations are held until the next timestamp, at most 250 ms; gaps remain unknown. Code 0 is free play only in the play stage and after the last recorded positive practice code. Initial zero codes before practice are ignored for entry; sides with no positive practice observations may enter on a valid code-0 play interval. Entry can occur during a pause; reported practice/free durations and time until entry count only unpaused play. A missing controller stream leaves entry unknown. If the shared state confirms play was never entered, free play was also never entered.

**Other metrics:** configured duration comes from the first play interval; active/paused durations use exact `state_intervals`. Robot travel sums the raw whole-recording joint-travel statistics in the Layer 1 manifest and converts radians to degrees; it is distinct from dial travel. Fault count also comes from the robot builder's statistics. Shared game timing is the same for both sides; input/practice/robot metrics are side-specific.

**Total score:** `score_side_ledger` from the catalog, matched by game ID and side. It appears in both axis lists and first in the selected-side metrics. Zero stays zero; absent scores/catalog stay unknown and those points are counted as missing when using a score axis. Score metadata is loaded separately and refreshed when the catalog changes, without rebuilding the large speed cache.

## Preparation, performance and deployment

The first data request prepares ignored files under `data/`; progress is displayed in the browser. On this machine the full preparation took approximately **28 s**. It produced about 11 MiB of scalar metadata and 213 MiB of sorted maximum-speed samples. The latter is memory-mapped, so the browser never receives time-series arrays. An arbitrary speed cutoff uses binary searches per side, with small corrections for partial bins: no repeated Parquet scans and no quantized threshold histogram. A warm Python cutoff query measured about 88 ms; Node also caches eight compressed responses within a 24 MiB budget. Browser-only rule changes do not query the server.

Source manifest/timing changes invalidate generated caches. Complete a Layer 1 rebuild before using this viewer; reload after the producer build. Algorithm changes require incrementing `VERSION` in metrics.py. Do not run multiple forced preparations concurrently. Deleting `data/` is safe when the viewer is stopped; it will be rebuilt.

The launcher reuses `../01_activity_filter_explorer/setup-tools.ps1`, its existing runtime discovery and app-local dependency bootstrap. Both apps need only numpy/pyarrow for their Python readers and no npm packages. No new packages were needed on this machine. Preserve the sibling activity explorer bootstrap/requirements files when copying this viewer elsewhere; do not move an existing private virtual environment between machines. First-time bootstrap downloads still require internet if tools are absent; the activity explorer README documents that installer path and its clean-machine validation limit.

Required producer files: `01_intermediates/intermediates.ini`, `data/manifest.parquet`, and its `haptic_20hz`, `robot_20hz`, `controller`, `state_intervals` folders. Other Layer 1 files and recordings are unnecessary. Include `00_catalog/data/catalog.parquet` alongside the producer folders to enable the total-score metric; other metrics continue to work without it.

```powershell
# Normal startup, with the existing runtime discovery/bootstrap.
powershell -NoProfile -ExecutionPolicy Bypass -File recording_analysis/02_valid_games/start.ps1
# Offline readiness and real metric query; choose another port if needed.
powershell -NoProfile -ExecutionPolicy Bypass -File recording_analysis/02_valid_games/start.ps1 -Port 4325 -Check -NoInstall
# Optional explicit preparation/rebuild using the existing game Python environment.
& C:/Users/yck01/miniconda3/envs/game/python.exe recording_analysis/02_valid_games/metrics.py --build
& C:/Users/yck01/miniconda3/envs/game/python.exe recording_analysis/02_valid_games/metrics.py --build --force --workers 4
```

## Reproduce the Layer 1 figures with saved rules

To reproduce the Layer 1 figures for the saved rules, run this from the repository root in the existing `game` environment:

```powershell
python recording_analysis/02_valid_games/build_plots.py
python recording_analysis/02_valid_games/build_plots.py --only C3,C13,H8
```

The full set is published under `plots/`. Runs with `--only` publish under `plots_subset/`. Each run includes `classifications.csv` and `cohort.json` with the rule settings, counts and figure filenames for that run. The command reads `valid_games.ini` and uses the same rule logic as the browser. Only sides classified as retained contribute to side-level plots. Unknown classifications are omitted from these figures and reported separately in the snapshot. Plots that count shared games include each game once when at least one side passes. C3 and H8 require both sides to pass and have the measurements being plotted. K2 counts originally adjacent games when both are included. K3 counts included games within their original temporal runs, and K4 and K5 preserve original game positions. Layer 1's exploratory per-plot exclusion settings do not apply to this run.

## Explorer tests

```powershell
python recording_analysis/02_valid_games/tests/test_metrics.py -v
# From this explorer folder:
node --test tests/rules.test.mjs
node tests/browser_smoke.mjs --port 4326 --debug-port 9226
```

Eight Python checks cover travel continuity, exact overlaps, controller semantics, weighted percentiles, explicit INI validation cached activity equality against real Layer 1, and final-score matching without speed-cache regeneration. The corpus equality check skips when generated data/cache is absent. Five Node checks cover strict boundaries, OR counts, overlapping rules and unknown values. Actual-browser checks cover both radio columns/P98 choices, all rule controls, rapid speed changes, point picking, rectangle zoom, save/reload, CSV export, responsive layout and protected source/cache files. Browser checks restore the original INI bytes after testing persistence.
