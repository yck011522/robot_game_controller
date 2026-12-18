# Activity filter explorer

Double-click **start.cmd** to open http://127.0.0.1:4319. Keep the launcher window open; Ctrl+C stops its server and reader.

The viewer reads `01_intermediates` directly. It exposes every available haptic side (currently 9,815), with the six historical quiet/active examples pinned. Search by date, side or profile. These example groups do not classify or filter the corpus.

## Runtime setup

On Windows x64, the launcher reuses compatible installed Node 22+ and Python 3.11+ with numpy/pyarrow. VS Code's embedded Node and the repository's existing `game` environment are supported. If tools are missing, the launcher automatically downloads an official Node 24 LTS ZIP or signed Python 3.13 installer and creates a private Python environment under `.tools/`. Packages install only in that private environment; existing Python environments are not changed. No system PATH change, npm installation or administrator account is needed. Internet access is needed only when installing missing tools. Downloads/installations are announced in the launcher window.

[Node archives](https://nodejs.org/download/release/latest-v24.x/) are checked against the official SHA256 manifest. [Python installers](https://docs.python.org/3.13/using/windows.html#installing-without-ui) are checked with Windows Authenticode and the Python Software Foundation publisher. Failed installations stop visibly; there is no silent fallback to another download source. A per-user Python installer can register its own installation with Windows; it does not add file associations or shortcuts.

```powershell
# Normal startup; missing tools are installed locally when needed.
powershell -NoProfile -ExecutionPolicy Bypass -File recording_analysis/01_activity_filter_explorer/start.ps1
# Offline readiness check using tools already installed; opens no browser.
powershell -NoProfile -ExecutionPolicy Bypass -File recording_analysis/01_activity_filter_explorer/start.ps1 -Port 4321 -Check -NoInstall
# Use explicit existing runtimes or another port.
powershell -NoProfile -ExecutionPolicy Bypass -File recording_analysis/01_activity_filter_explorer/start.ps1 -Port 4320 -NodePath C:/node/node.exe -PythonPath C:/Python313/python.exe
```

`-NoBrowser` leaves the local server running without opening a tab. The launcher never stops an unrelated listener. If an older explorer still occupies port 4319, close its launcher or use another port.

## Data needed on another machine

Copy this explorer folder and the following producer files, preserving this relative layout. Runtime installation does not download recording data.

```text
recording_analysis/
  01_activity_filter_explorer/       # source files; .tools and data/ QA output need not be copied
  01_intermediates/
    intermediates.ini
    data/
      manifest.parquet
      haptic_20hz/
      robot_20hz/
      controller/
      state_intervals/
  00_catalog/data/catalog.parquet   # optional profile and final-score context
```

Other Layer 1 datasets and original `recordings/` are unnecessary. With no catalog, profiles/scores remain unavailable rather than being inferred. The Layer 1 source files are read-only. New runtime files and disposable QA output stay inside this app folder.

## Signals and controls

Five vertically stacked plots retain linked zoom/hover and consistent colours for all six axes:

1. Mapped dial position: `haptic_20hz.dial_deg_*`, **robot degrees**.
2. Absolute dial speed: `abs(dialv_mean_dps_*)`, **physical dial degrees/s**.
3. Absolute lead: `abs(dial_deg_* - q_deg_*)`, **robot degrees**, matched by game/side/bin without wrapping.
4. Measured robot position: `robot_20hz.q_deg_*`, **robot degrees**.
5. Absolute robot speed: `abs(qd_dps_*)`, **robot degrees/s**.

Speed is already computed by Layer 1 using a 500 ms quadratic SG derivative and stored as signed 20 Hz bin means. This viewer takes magnitude after the bin mean; it neither fits nor regenerates speed. There is no adjustable window. Acquisition gaps above 50 ms and stage changes break producer fits; pauses do not. See `../01_intermediates/DATASETS.md` for the producer definition.

Plots 2, 3 and 5 have independent thresholds and shading. Any of all six axes strictly above the threshold counts, including hidden traces and values above a display cap. Threshold statistics use every full-resolution bin in the visible range; drawing envelopes are only a display optimisation. Missing support is unknown, never zero activity. Thresholds remain exploratory; nothing is saved as an exclusion rule.

The three linked bars use exact `state_intervals` and this side's native controller `practice_player`. P1-P6 indicate practice stages, not people. Controller observations are held at most 250 ms; stale gaps stay unknown. Code 0 means free play only during the play stage.

Time zero is play entry. The initial view starts after one second, exposing up to the first five minutes of play. This is a display choice, not an exclusion rule. All play and Whole recording expose other time periods. Detailed views are limited to **30 minutes at once**: a longer preset explicitly opens its first 30 minutes. The full-recording overview, navigator slider and time fields let you inspect any later interval, including the longest recording (about 16 hours). No trace downsampling is used to calculate activity. Threshold fractions describe the visible detail interval, not the entire recording.

## Implementation and performance

`server.mjs` serves the canvas UI and owns one persistent `reader.py` process. The Python reader projects only required Parquet columns and requested bin ranges. It reads no raw recording files and has no plotting/scientific-filter dependency. Node maintains a source-fingerprinted LRU of compressed responses, bounded to 12 entries and 48 MiB; the browser retains only its current detail slice. Source timestamps/sizes are checked before reusing responses. Reload the page after rebuilding Layer 1 to refresh its corpus list.

Local measurements on this machine: six pinned side loads took approximately 35-180 ms to fetch/parse/attach with the server running; an uncached additional side took 171 ms including decoding, versus 36 ms cached. The longest recording loaded a bounded initial view in 219 ms. These are measurements, not guarantees for another disk or machine; cold startup also includes Python imports and reading the small index. Responses expose `Server-Timing` and `X-Explorer-Cache` for inspection.

## Checks

```powershell
python recording_analysis/01_activity_filter_explorer/tests/test_reader.py
# From this explorer folder with Node:
node --test tests/signal.test.mjs
# Actual browser checks; see the test header for a dedicated Chrome/Edge debugger.
node tests/browser_smoke.mjs --port 4323 --debug-port 9225
```

Reader checks compare plotted values exactly to the stored corpus, including missing data, bin alignment, practice gaps, invalid keys and bounded views in the longest side. Browser checks cover all six pins, corpus search, real pointer zoom/hover, thresholds, long paused recordings, stale responses, mobile layout and read-only routes. The offline launcher check has been exercised with existing tools. The download/install fallback has not been end-to-end tested on a clean Windows machine.
