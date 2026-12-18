"""Run: python recording_analysis/01_activity_filter_explorer/tests/test_reader.py

Standalone checks run without generated data. Corpus checks skip when their data/fixtures are absent; no source files are changed.
"""
import sys
import unittest
from pathlib import Path

import numpy as np
import pyarrow as pa

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import reader


class ReaderUnitTests(unittest.TestCase):
    """Pure signal/export checks that do not require any generated recording data."""

    def test_practice_gaps_and_pauses(self):
        """Compressing controller observations cannot fill stale gaps, mistake tutorial for free play, or use IDs as counts."""
        controller = pa.table({"t_rel_us": [0,100000,100000,200000,1000000], "practice_player": [1,1,6,0,0]})
        phases = [{"start": 0, "end": .15, "stage": "play", "paused": False},
                  {"start": .15, "end": 2, "stage": "play", "paused": True}]
        intervals = reader.practice_intervals(controller, phases, 0)
        self.assertEqual([r["player"] for r in intervals], [1,0,0])
        self.assertAlmostEqual(intervals[0]["end"], .2)
        self.assertAlmostEqual(intervals[1]["end"], .45)
        self.assertEqual(intervals[2]["start"], 1)
        self.assertEqual(reader.practice_intervals(controller,[{"start":0,"end":2,"stage":"tutorial"}],0), [])

    def test_unknown_samples_and_invalid_ranges(self):
        """Missing values serialize as null and invalid keys/oversized views never become file accesses."""
        self.assertIsNone(reader.channels(np.array([[np.nan]]))[0][0])
        self.assertTrue(np.isnan(reader.matrix(None,"q_deg",np.arange(3))).all())
        for key in ["../manifest", "2026-08-09_14-47-00_c"]:
            with self.assertRaises(ValueError):
                reader.side_payload(key,{"sides": []})


class ReaderCorpusTests(unittest.TestCase):
    """Optional integration checks against generated Layer 1 recordings."""

    @classmethod
    def setUpClass(cls):
        """Load the optional manifest once; a source-only checkout skips only corpus checks."""
        if not (reader.DATA / "manifest.parquet").exists():
            raise unittest.SkipTest("Generated Layer 1 data is absent; build/copy it to enable corpus checks")
        cls.index = reader.library()  # malformed existing data must still fail rather than silently skip

    def require_side(self, key, robot_required=True):
        """Require fixture files; robot_required=False also exercises the viewer's supported missing-robot case."""
        if not any(row["key"] == key for row in self.index["sides"]):
            self.skipTest(f"Recording fixture is absent from the manifest: {key}")
        game, side = key.rsplit("_", 1)  # validated literal test key, never a user-supplied filesystem path
        date, clock = game.split("_")
        required = [reader.DATA / dataset / f"date={date}" / f"{clock}_{side}.parquet"
                    for dataset in (("haptic_20hz", "robot_20hz") if robot_required else ("haptic_20hz",))]
        required.append(reader.DATA / "state_intervals" / f"date={date}" / f"{clock}.parquet")
        if any(not path.exists() for path in required):
            self.skipTest(f"Recording fixture files are absent: {key}")

    def test_index_and_pins(self):
        """Every available haptic side can be selected; all six historical presets remain pinned."""
        manifest = reader.read(reader.DATA / "manifest.parquet", ["dataset", "status", "game_id", "side"])
        available = {f"{row['game_id']}_{row['side']}" for row in manifest.to_pylist()
                     if row["dataset"] == "haptic_20hz" and row["status"] in ("built", "skipped")}
        self.assertEqual({row["key"] for row in self.index["sides"]}, available)
        self.assertEqual(sum(row["group"] != "custom" for row in self.index["sides"]), len(available.intersection(reader.PINNED)))
        self.assertEqual(self.index["dt"], .05)

    def test_exact_values(self):
        """Displayed speeds and mapped dial positions equal the stored float values, with exact bin alignment."""
        self.require_side("2026-08-09_14-47-00_a")
        payload = reader.side_payload("2026-08-09_14-47-00_a", self.index, 60, 90)
        haptic = reader.read(reader.DATA / "haptic_20hz/date=2026-08-09/14-47-00_a.parquet")
        robot = reader.read(reader.DATA / "robot_20hz/date=2026-08-09/14-47-00_a.parquet")
        state = reader.read(reader.DATA / "state_intervals/date=2026-08-09/14-47-00.parquet").to_pylist()
        play_start = min(r["t_start_us"] for r in state if r["stage"] == "play") / 1e6
        first_bin = round((payload["start"]+play_start)/payload["dt"])
        bins = np.arange(first_bin, first_bin+payload["count"])
        hi = np.searchsorted(haptic["bin"].to_numpy(), bins)
        ri = np.searchsorted(robot["bin"].to_numpy(), bins)
        for j in range(1, 7):
            hp = haptic[f"dial_deg_j{j}"].to_numpy()[hi]
            rp = robot[f"q_deg_j{j}"].to_numpy()[ri]
            expected = {"dialPosition": hp, "robotPosition": rp, "lead": np.abs(hp-rp),
                        "dialSpeed": np.abs(haptic[f"dialv_mean_dps_j{j}"].to_numpy()[hi]),
                        "robotSpeed": np.abs(robot[f"qd_dps_j{j}"].to_numpy()[ri])}
            for name, values in expected.items():
                # Lead is calculated after promotion to double, preserving both original stored positions.
                if name == "lead":
                    values = np.abs(hp.astype(float)-rp.astype(float))
                np.testing.assert_allclose(np.asarray(payload["signals"][name][j-1], dtype=float), values, rtol=0, atol=0, equal_nan=True)

    def test_longest_recording(self):
        """The largest corpus side loads bounded detail at both ends, with full context retained."""
        manifest = reader.read(reader.DATA/"manifest.parquet",["dataset","game_id","side","n_rows"])
        candidates = [r for r in manifest.to_pylist() if r["dataset"] == "haptic_20hz" and r["n_rows"] > 720000]
        if not candidates:
            self.skipTest("A recording longer than ten hours is absent from this corpus subset")
        largest = max(candidates, key=lambda row: row["n_rows"])
        key = f"{largest['game_id']}_{largest['side']}"
        self.require_side(key, robot_required=False)
        first = reader.side_payload(key,self.index)
        self.assertGreater(first["bounds"][1]-first["bounds"][0], 36000)
        self.assertLessEqual(first["count"], 6002)
        right = first["bounds"][1]-1
        last = reader.side_payload(key,self.index,right-60,right)
        self.assertLessEqual(last["count"],1202)
        self.assertAlmostEqual(last["start"],right-60,delta=self.index["dt"])
        self.assertEqual(last["phases"],first["phases"])

    def test_oversized_range(self):
        """A valid recording cannot request an unbounded detail response."""
        self.require_side("2026-08-09_14-47-00_a")
        with self.assertRaises(ValueError):
            reader.side_payload("2026-08-09_14-47-00_a", self.index, 0, 3600)


if __name__ == "__main__":
    unittest.main()
