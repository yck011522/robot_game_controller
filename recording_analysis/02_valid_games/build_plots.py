"""Generate the Layer 1 figures for sides passing the saved validity rules.

Run from the repository root (use the existing game Python environment):
    python recording_analysis/02_valid_games/build_plots.py
    python recording_analysis/02_valid_games/build_plots.py --only C3,C13,H8 --formats png,pdf
    python recording_analysis/02_valid_games/build_plots.py --recompute
"""
from __future__ import annotations

import argparse
from csv import DictWriter
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import tempfile

from metrics import CACHE, HERE, Explorer, settings

PLOT_SOURCE = HERE.parent / "01_intermediates" / "plots"  # original plot scripts and presentation settings


def classify_saved(saved: dict) -> dict:
    """Evaluate the saved settings using exactly the same rules module as the browser."""
    node = shutil.which("node")
    env = os.environ.copy()
    if not node:
        portable = HERE.parent / "01_activity_filter_explorer" / ".tools"
        candidates = sorted(portable.glob("node-v*-win-x64/node.exe"), reverse=True)
        for variable, parts in (("LOCALAPPDATA", ("Programs", "Microsoft VS Code", "Code.exe")),
                                ("ProgramFiles", ("Microsoft VS Code", "Code.exe"))):
            if os.environ.get(variable):
                candidates.append(Path(os.environ[variable]).joinpath(*parts))
        node = next((str(path) for path in candidates if path.is_file()), None)
    if not node:
        raise RuntimeError("Node is required to run the explorer's rules. Run the explorer launcher to set up its runtime.")
    if Path(node).name.lower() == "code.exe":
        env["ELECTRON_RUN_AS_NODE"] = "1"
    data = Explorer().data(saved["low_interval"]["speed_dps"])
    # Transfer only inputs used by the rules and side identifiers, even when more scatter metrics exist.
    columns = ("game_id", "side", "entered_free", "free_play_s", "duration_shortfall_s",
               "total_dial_travel_deg", "active_share_pct")
    payload = {"settings": saved, "rows": [{key: row[key] for key in columns} for row in data["rows"]]}
    script = """
        import {readFileSync} from 'node:fs';
        import {classify} from './public/rules.mjs';
        const {rows, settings} = JSON.parse(readFileSync(0, 'utf8'));
        const result = classify(rows, settings);
        result.rows = result.rows.map(({game_id, side, classification: {status, reasons, unknown}}) =>
            ({game_id, side, classification: status, reasons: reasons.join('|'), unknown_rules: unknown.join('|')}));
        process.stdout.write(JSON.stringify(result));
    """
    result = subprocess.run([node, "--input-type=module", "-e", script], cwd=HERE, env=env,
                            input=json.dumps(payload).encode(), stdout=subprocess.PIPE, check=True)
    return json.loads(result.stdout)


def main() -> None:
    """Snapshot the cohort, run the original plot scripts, and publish the completed figure set."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", default="", help="comma-separated plot IDs, e.g. C3,C13,H8")
    parser.add_argument("--formats", default="", help="comma-separated image formats (default from Layer 1 plots.ini)")
    parser.add_argument("--recompute", action="store_true", help="refresh the filtered aggregate cache")
    args = parser.parse_args()
    CACHE.mkdir(exist_ok=True)
    saved = settings()
    cohort = classify_saved(saved)
    print(f"Saved validity rules: {cohort['counts']}", flush=True)
    if not cohort["counts"]["retained"]:
        parser.exit(1, "No sides pass the saved rules. No figures were published.\n")
    scripts = sorted(PLOT_SOURCE.glob("p[0-9][0-9]_*.py"))
    output = HERE / ("plots_subset" if args.only else "plots")  # publish next to the source; keep partial runs separate
    with tempfile.TemporaryDirectory(prefix="plot_build_", dir=CACHE) as staging:
        workspace = Path(staging).resolve()
        assert workspace.is_relative_to(CACHE.resolve())
        # The plotting cache is shared across runs and keyed by the cohort snapshot.
        cohort_path = workspace / "classifications.csv"
        with cohort_path.open("w", newline="", encoding="utf-8") as stream:
            writer = DictWriter(stream, fieldnames=list(cohort["rows"][0]))
            writer.writeheader()
            writer.writerows(cohort["rows"])
        for script in scripts:
            print(f"Running {script.name}", flush=True)
            command = [sys.executable, str(script), "--cohort", str(cohort_path), "--output-dir", str(workspace)]
            if args.only:
                command.extend(["--only", args.only])
            if args.formats:
                command.extend(["--formats", args.formats])
            if args.recompute:
                command.append("--recompute")
            subprocess.run(command, check=True)
        figures = sorted(p for p in workspace.iterdir() if p.is_file() and p != cohort_path)
        if not figures:
            parser.exit(1, "No plots matched the requested IDs.\n")
        (workspace / "cohort.json").write_text(json.dumps({
            "settings": saved, "counts": cohort["counts"], "rule_matches": cohort["matches"],
            "sole_enabled_matches": cohort["unique"], "figures": [path.name for path in figures],
        }, indent=2), encoding="utf-8")
        output.mkdir(exist_ok=True)
        for path in [*figures, cohort_path, workspace / "cohort.json"]:
            os.replace(path, output / path.name)
    print(f"Published {len(figures)} figures to {output}", flush=True)


if __name__ == "__main__":
    main()
