"""Numerical and support checks for the shared SG velocity builder.

Run from the repository root:
    & C:\\Users\\yck01\\miniconda3\\envs\\game\\python.exe recording_analysis/01_intermediates/test_l1_speed.py
"""
import configparser
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from l1_speed import speed_bins


class SpeedTests(unittest.TestCase):
    """Exercise physical derivatives and validity boundaries independently of raw recordings."""

    def setUp(self):
        """Create four seconds of six quadratic position curves at 100 Hz."""
        self.cfg = configparser.ConfigParser()  # deterministic test parameters, matching production defaults
        self.cfg.read_dict({"sg_speed": {"step_ms": "10", "window_ms": "500", "polyorder": "2"},
                            "grid": {"max_interp_gap_s": "0.05"}})
        self.ts = np.arange(401, dtype=np.int64) * 10_000_000  # nanosecond timestamps
        self.pos = (self.ts[:, None] / 1e9)**2 * np.arange(1, 7)  # known derivatives 2*j*t
        self.state = {"t0": 0, "ts": self.ts, "stage": np.full(401, "play", dtype=object),
                      "paused": self.ts >= 2_000_000_000}  # pause deliberately lies inside valid support
        self.bins = np.arange(81, dtype=np.int64)  # 50 ms output grid

    def result(self, keep=None):
        """Call the production reducer, optionally removing raw samples to simulate acquisition loss."""
        keep = np.ones(len(self.ts), dtype=bool) if keep is None else keep
        return speed_bins(self.ts[keep], self.pos[keep], self.state, self.bins, 50_000_000, self.cfg)

    def test_derivative_and_pause(self):
        """Quadratic derivatives and bin means remain exact through a controller pause."""
        result = self.result()
        expected = 2 * (self.bins[:, None] * .05 + .02) * np.arange(1, 7)
        np.testing.assert_allclose(result["mean"][6:74], expected[6:74], atol=1e-10)
        self.assertTrue(np.isfinite(result["mean"][40]).all())
        self.assertTrue(np.isnan(result["mean"][0]).all())

    def test_stage_boundary(self):
        """A stage change invalidates windows crossing it even with complete telemetry."""
        self.state["stage"][200:] = "conclusion"
        self.assertTrue(np.isnan(self.result()["mean"][40]).all())

    def test_gap_and_missing_position(self):
        """Neither an acquisition gap nor an unobserved coordinate can become zero activity."""
        keep = (self.ts < 2_000_000_000) | (self.ts > 2_100_000_000)
        self.assertTrue(np.isnan(self.result(keep)["mean"][40]).all())
        self.pos[200, 0] = np.nan
        self.assertTrue(np.isnan(self.result()["mean"][40]).all())

    def test_signed_motion(self):
        """Negative motion retains its sign until the plotting or Layer 2 consumer takes magnitude."""
        self.pos *= -1
        result = self.result()
        self.assertTrue((result["mean"][40] < 0).all())
        np.testing.assert_allclose(result["min"][40], -2 * 2.04 * np.arange(1, 7), atol=1e-10)


if __name__ == "__main__":
    unittest.main()
