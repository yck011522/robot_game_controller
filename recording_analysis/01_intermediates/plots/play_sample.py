"""Shared sampled table of 20 Hz play bins used by the activity, concurrency and control plots.

`get_play_sample(env)` returns one row per sampled haptic bin that lies inside a NOT-paused play
segment. Columns: game_id, side, bin, phase ('practice' while the practice sub-state is running,
else 'free'), dialv_mean_dps_j1..j6 (signed dial speed, dial space), lead_deg_j1..j6
(dial angle minus robot angle, robot degrees; NaN where the robot angle is missing).
The sample is a Bernoulli sample of haptic bins ([sample] percent/seed in plots.ini).
"""
from __future__ import annotations

import pandas as pd

from plot_common import PlotEnv

J = range(1, 7)


def get_play_sample(env: PlotEnv) -> pd.DataFrame:
    """Build (or load from the cache) the sampled play-bin table described in the module docstring."""
    pct, seed = env.opt("sample", "percent"), env.opt("sample", "seed")
    v = ", ".join(f"hs.dialv_mean_dps_j{j}" for j in J)
    d = ", ".join(f"hs.dial_deg_j{j}" for j in J)
    lead = ", ".join(f"(hp.dial_deg_j{j} - r.q_deg_j{j}) AS lead_deg_j{j}" for j in J)
    vv = ", ".join(f"hp.dialv_mean_dps_j{j}" for j in J)
    prep = [
        "CREATE OR REPLACE TEMP TABLE prac AS SELECT game_id, side, "
        "max(bin) FILTER (WHERE practice_player > 0) AS practice_end_bin FROM controller GROUP BY 1, 2",
        f"CREATE OR REPLACE TEMP TABLE hs AS SELECT game_id, side, bin, {v.replace('hs.', '')}, "
        f"{d.replace('hs.', '')} FROM haptic USING SAMPLE {pct} PERCENT (bernoulli, {seed})",
        f"CREATE OR REPLACE TEMP TABLE hp AS SELECT hs.* FROM hs JOIN state s ON s.game_id = hs.game_id "
        f"AND hs.bin >= s.bin_start AND hs.bin < s.bin_end AND s.stage = 'play' AND NOT s.paused",
    ]
    sql = (
        f"SELECT hp.game_id, hp.side, hp.bin, "
        f"CASE WHEN p.practice_end_bin IS NOT NULL AND hp.bin <= p.practice_end_bin THEN 'practice' ELSE 'free' END AS phase, "
        f"{vv}, {lead} "
        f"FROM hp LEFT JOIN robot r ON r.game_id = hp.game_id AND r.side = hp.side AND r.bin = hp.bin "
        f"LEFT JOIN prac p ON p.game_id = hp.game_id AND p.side = hp.side "
        "WHERE " + " AND ".join(f"isfinite(hp.dialv_mean_dps_j{j})" for j in J)
    )
    return env.cached("play_sample", sql, (pct, seed), prep=prep)


def get_controller_sample(env: PlotEnv) -> pd.DataFrame:
    """Sampled native-rate controller rows inside NOT-paused play segments.

    Columns: game_id, side, phase, clamp_path, clamp_prox, clamp_final, in_collision.
    ([sample] controller_percent/seed in plots.ini.)
    """
    pct, seed = env.opt("sample", "controller_percent"), env.opt("sample", "seed")
    prep = [
        "CREATE OR REPLACE TEMP TABLE prac AS SELECT game_id, side, "
        "max(bin) FILTER (WHERE practice_player > 0) AS practice_end_bin FROM controller GROUP BY 1, 2",
        f"CREATE OR REPLACE TEMP TABLE cs AS SELECT game_id, side, bin, clamp_path, clamp_prox, clamp_final, "
        f"in_collision FROM controller USING SAMPLE {pct} PERCENT (bernoulli, {seed})",
    ]
    sql = (
        "SELECT cs.game_id, cs.side, "
        "CASE WHEN p.practice_end_bin IS NOT NULL AND cs.bin <= p.practice_end_bin THEN 'practice' ELSE 'free' END AS phase, "
        "cs.clamp_path, cs.clamp_prox, cs.clamp_final, cs.in_collision "
        "FROM cs JOIN state s ON s.game_id = cs.game_id AND cs.bin >= s.bin_start AND cs.bin < s.bin_end "
        "AND s.stage = 'play' AND NOT s.paused LEFT JOIN prac p ON p.game_id = cs.game_id AND p.side = cs.side"
    )
    return env.cached("controller_sample", sql, (pct, seed), prep=prep)
