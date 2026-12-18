"""Run: python recording_analysis/02_valid_games/tests/test_metrics.py -v

Standalone metric checks need numpy/pyarrow only. Cached-corpus equality checks skip in a source-only checkout.
"""
import copy
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pyarrow as pa

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import metrics


class MetricTests(unittest.TestCase):
    """Protect travel continuity, exact overlap, practice semantics and configuration validation."""

    def test_score_lookup_preserves_zero_and_unknown(self):
        """Scores belong to the selected side; zero is a valid result and absent metadata stays unknown."""
        table=pa.table({"game_id":["game","game","other"],"side":["a","b","a"],
                        "score_side_ledger":[0.,123.,float('nan')]})
        with patch.object(metrics,'read',return_value=table):
            self.assertEqual(metrics.final_scores(),{'game_a':0.,'game_b':123.,'other_a':None})
        with patch.object(metrics,'read',return_value=None):
            self.assertEqual(metrics.final_scores(),{})

    def test_position_travel_gaps_and_stages(self):
        """A large stage reset and a skipped bin must not become input travel."""
        bins=np.array([0,1,2,4,5,6])  # missing bin 3 blocks the 100 -> 101 jump
        positions=np.repeat(np.array([0.,1.,100.,101.,102.,103.])[:,None],6,axis=1)
        stages=np.array([0,0,1,1,1,1])  # stage boundary blocks the 1 -> 100 jump
        np.testing.assert_array_equal(metrics.position_travel(bins,positions,stages),np.full(6,3.))
        positions[:,0]=np.nan
        self.assertTrue(np.isnan(metrics.position_travel(bins,positions,stages)[0]))

    def test_partial_bin_overlap(self):
        """Boundary bins contribute their actual unpaused duration, not an entire 50 ms bin."""
        np.testing.assert_allclose(metrics.overlap_weights(np.array([0,.05,.1]),.05,[(.025,.125)]),[.025,.05,.025])

    def test_controller_entry_after_practice(self):
        """Early zero codes do not count as completion; paused time is excluded only from durations."""
        table=pa.table({"t_rel_us":[0,100000,200000,300000,400000,500000],"practice_player":[0,0,1,1,0,0]})
        result=metrics.controller_metrics(table,[(0,1)],[(0,.45),(.55,1)])
        self.assertTrue(result['entered_free'])
        self.assertAlmostEqual(result['practice_s'],.2)
        self.assertAlmostEqual(result['free_play_s'],.25)
        self.assertAlmostEqual(result['time_to_free_s'],.4)
        self.assertIsNone(metrics.controller_metrics(None,[(0,1)],[(0,1)])['entered_free'])
        self.assertFalse(metrics.controller_metrics(None,[],[])['entered_free'])

    def test_duration_weighted_percentiles(self):
        """P98 exposes a brief high tail that P95 need not contain."""
        self.assertEqual(metrics.quantiles(np.array([0.,100.]),np.array([.96,.04])),(0.,100.))
        self.assertEqual(metrics.quantiles(np.array([np.nan]),np.array([1.])),(None,None))

    def test_settings_validation_and_explicit_save(self):
        """Saving rejects invalid thresholds/fields and touches only the specified temporary INI."""
        original=metrics.INI.read_text(encoding='utf-8')  # preserve real exploratory settings
        with tempfile.TemporaryDirectory(prefix='valid_games_settings_',dir=metrics.HERE) as temporary:
            root=Path(temporary).resolve()
            self.assertTrue(root.is_relative_to(metrics.HERE.resolve()))
            target=root/'valid_games.ini'
            target.write_text(original,encoding='utf-8')
            with patch.object(metrics,'INI',target):
                settings=metrics.settings()
                changed=copy.deepcopy(settings);changed['low_interval']['speed_dps']=4.2
                self.assertEqual(metrics.settings(changed)['low_interval']['speed_dps'],4.2)
                saved=target.read_bytes()
                invalid=copy.deepcopy(changed);invalid['low_interval']['min_percent']=101
                with self.assertRaises(ValueError):metrics.settings(invalid)
                self.assertEqual(target.read_bytes(),saved)
                invalid=copy.deepcopy(changed);invalid['low_travel']['min_robot_deg']=float('nan')
                with self.assertRaises(ValueError):metrics.settings(invalid)
        self.assertEqual(metrics.INI.read_text(encoding='utf-8'),original)


class CachedCorpusTests(unittest.TestCase):
    """Optional equality checks against real Layer 1, independent of the cached speed-search calculation."""

    @classmethod
    def setUpClass(cls):
        """Skip integration checks if generated data/cache is absent; never trigger a corpus rebuild in tests."""
        if not all(p.exists() for p in [metrics.DATA/'manifest.parquet',metrics.CACHE/'stamp.json']):
            raise unittest.SkipTest('Generated Layer 1 data/cache is absent')
        cls.explorer=metrics.Explorer()

    def test_cached_activity_equals_direct_weighted_bins(self):
        """Binary-search activity at arbitrary strict cutoffs equals an independent time-series calculation."""
        haptic=metrics.read(metrics.DATA/'haptic_20hz/date=2026-08-09/14-47-00_a.parquet')
        state=metrics.state_rows('2026-08-09_14-47-00')
        if haptic is None or not state:self.skipTest('Recording fixture is absent')
        dt=metrics.producer_dt()
        starts=haptic['bin'].to_numpy()*dt
        weights=np.zeros(len(starts))
        for interval in state:
            if interval['stage']=='play' and not interval['paused']:
                weights+=np.maximum(0,np.minimum(starts+dt,interval['t_end_us']/1e6)-np.maximum(starts,interval['t_start_us']/1e6))
        speeds=np.column_stack([haptic[f'dialv_mean_dps_j{j}'].to_numpy() for j in range(1,7)])
        valid=np.isfinite(speeds).all(axis=1)
        for cutoff in [0,3,4.37,15]:
            expected=weights[valid & (np.abs(speeds)>cutoff).any(axis=1)].sum()
            data=self.explorer.data(cutoff)
            row=next(r for r in data['rows'] if r['key']=='2026-08-09_14-47-00_a')
            self.assertAlmostEqual(row['active_s'],expected,places=7)
            self.assertAlmostEqual(row['active_share_pct'],expected/weights[valid].sum()*100,places=7)

    def test_score_overlay_does_not_rebuild_speed_cache(self):
        """Actual final side scores match the catalog, and missing scores do not rewrite the large cache."""
        if not metrics.CATALOG.exists():
            self.skipTest('Optional score catalog is absent')
        speed_path=metrics.CACHE/'speeds.f32'
        before=(speed_path.stat().st_mtime_ns,speed_path.stat().st_size)
        expected=metrics.final_scores()
        data=self.explorer.data(3)
        for row in data['rows']:
            self.assertEqual(row['total_score'],expected.get(row['key']))
        with patch.object(metrics,'CATALOG',metrics.HERE/'absent_score_catalog.parquet'):
            self.assertTrue(all(row['total_score'] is None for row in self.explorer.data(3)['rows']))
        self.assertEqual((speed_path.stat().st_mtime_ns,speed_path.stat().st_size),before)


if __name__=='__main__':
    unittest.main()
