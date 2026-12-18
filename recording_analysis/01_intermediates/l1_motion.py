"""Layer-1 datasets built from the motion streams of one team: haptic_20hz, robot_20hz (+fault_events), controller.

haptic_20hz / robot_20hz are resampled to the shared 20 Hz bin grid (positions interpolated at the
bin start; position-derived SG speed and raw torque/acceleration reduced per bin). `controller` keeps
its native ~15 Hz rows (the nested `prox_zones` column is dropped, which is most of its raw size).
All angles are degrees, speeds deg/s; dial speeds are in dial space (what the player's hand does),
dial angles are in robot space (`dial_robot_deg`, gear ratio already applied).
"""
from __future__ import annotations

from typing import Any

import numpy as np
import pyarrow as pa
from scipy.ndimage import uniform_filter1d

from l1_speed import speed_bins
from l1_core import JOINTS, Context, Unit, assemble, joint_columns, load_state, stats_dt
from ra_common import grid, rawio

RAD2DEG = 180.0 / np.pi
# fault_reason string -> integer code stored per bin (0 = no fault, 99 = fault with unknown/empty reason)
FAULT_CODES = {
    "protective_stop": 1, "rtde_control_error": 2, "emergency_stop": 3,
    "safety_stop": 4, "program_not_running": 5, "rtde_receive_error": 6,
}


def _sorted(d: dict[str, np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    """Return (stable time order, sorted int64 timestamps) for a raw table dict with `ts_wall_ns`."""
    order = np.argsort(d["ts_wall_ns"], kind="stable")
    return order, d["ts_wall_ns"].astype(np.int64)[order]


# ------------------------------------------------------------------ haptic_20hz
def haptic_inputs(unit: Unit, ctx: Context) -> list:
    """Raw files `haptic_20hz` depends on."""
    return [unit.folder / "state_global.parquet", unit.side_dir / "haptic.parquet"]


def build_haptic(unit: Unit, ctx: Context) -> dict[str, tuple[pa.Table, dict[str, Any]]] | None:
    """Resample one team's `haptic.parquet` (~100 Hz) to 20 Hz bins.

    Columns per joint j1..j6: `dial_deg` (interpolated dial_robot_deg), `dialv_mean_dps`,
    `dialv_peak_dps` (signed sample of largest magnitude in the bin), `torque_mean_ma`,
    `torque_peak_ma`; plus `bin` and `n_src` (raw samples in the bin).
    Called by the runner as `build_haptic(Unit(game_id, side, folder), ctx)`.
    """
    st = load_state(unit.folder)
    path = unit.side_dir / "haptic.parquet"
    if st is None or not path.exists():
        return None
    d = rawio.read_columns(path, ["ts_wall_ns", "dial_robot_deg", "dial_pos_rad", "torque_ma"])
    order, ts = _sorted(d)
    if len(ts) < 2:
        return None
    t0, bin_ns = int(st["t0"]), ctx.bin_ns
    x = d["dial_robot_deg"][order]
    position = d["dial_pos_rad"][order] * RAD2DEG  # physical dial degrees; no robot gear conversion
    tq = d["torque_ma"][order]
    bins = grid.grid_bins(ts[0], ts[-1], t0, bin_ns)
    sb = grid.bin_index(ts, t0, bin_ns)
    dial = grid.interp_to_grid(ts - t0, x, bins, bin_ns, ctx.max_gap_s)
    rv = speed_bins(ts, position, st, bins, bin_ns, ctx.cfg)  # signed position-derived SG speed
    rt = grid.reduce_by_bin(sb, tq, bins)
    cols: dict[str, np.ndarray] = {"bin": bins.astype(np.int32), "n_src": rt["count"].astype(np.int16)}
    cols.update(joint_columns("dial_deg", dial))
    cols.update(joint_columns("dialv_mean_dps", rv["mean"]))
    cols.update(joint_columns("dialv_peak_dps", grid.signed_peak(rv["max"], rv["min"])))
    cols.update(joint_columns("torque_mean_ma", rt["mean"]))
    cols.update(joint_columns("torque_peak_ma", grid.signed_peak(rt["max"], rt["min"])))

    thr = ctx.cfg.getfloat("haptic_20hz", "spike_deg")  # single-sample excursion size counted as a spike
    stats: dict[str, Any] = stats_dt(ts)
    d0, d1 = np.abs(x[1:-1] - x[:-2]), np.abs(x[1:-1] - x[2:])
    spikes = (d0 > thr) & (d1 > thr) & (np.abs(x[2:] - x[:-2]) < thr / 2)
    for j in range(JOINTS):
        stats[f"dial_spike_n_j{j + 1}"] = int(spikes[:, j].sum())
    return {"haptic_20hz": (assemble(unit, cols), stats)}


# ------------------------------------------------------------------ robot_20hz + fault_events
def robot_inputs(unit: Unit, ctx: Context) -> list:
    """Raw files `robot_20hz` (and `fault_events`) depend on."""
    return [unit.folder / "state_global.parquet", unit.side_dir / "robot_actual.parquet"]


def _runs(mask: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return start and (exclusive) end indices of each True-run in a boolean array."""
    edges = np.flatnonzero(np.diff(np.concatenate(([0], mask.astype(np.int8), [0]))))
    return edges[0::2], edges[1::2]


def _fault_events(
    unit: Unit, ctx: Context, st: dict, ts: np.ndarray, fa: np.ndarray, reason: np.ndarray, t0: int
) -> pa.Table | None:
    """Build one row per fault episode (maximal run of `fault_active` True), or None if none.

    `end_us` is the time of the first sample after the run (when the fault cleared). The pause that
    belongs to a fault is the first paused interval starting within
    [fault_start - pause_match_before_s, fault_start + pause_match_after_s] ([fault_events] ini).
    """
    starts, ends = _runs(fa)
    if len(starts) == 0:
        return None
    before = ctx.cfg.getfloat("fault_events", "pause_match_before_s") * 1e9
    after = ctx.cfg.getfloat("fault_events", "pause_match_after_s") * 1e9
    sts, paused, stage, cd = st["ts"], st["paused"], st["stage"], st["countdown"]
    ps, pe = _runs(paused)  # paused runs in state rows
    pause_start = sts[ps]
    pause_end = np.array([sts[e] if e < len(sts) else sts[-1] for e in pe], dtype=np.int64)
    play_rows = np.flatnonzero(stage == "play")
    cd0 = float(cd[play_rows[0]]) if len(play_rows) else np.nan  # configured play length
    rows: dict[str, list] = {k: [] for k in (
        "start_us", "end_us", "dur_s", "first_reason", "reasons", "stage_at_start", "paused_at_start",
        "countdown_at_start_s", "play_elapsed_s", "pause_start_us", "pause_end_us", "pause_dur_s",
        "pause_tail_s", "pause_lead_ms")}
    for s, e in zip(starts, ends):
        t_s = int(ts[s])
        t_e = int(ts[e]) if e < len(ts) else int(ts[-1])
        seq: list[str] = []
        for r in reason[s:e]:
            r = r or "none"
            if not seq or seq[-1] != r:
                seq.append(r)
        k = max(int(np.searchsorted(sts, t_s, side="right")) - 1, 0)
        cand = np.flatnonzero((pause_start >= t_s - before) & (pause_start <= t_s + after))
        rows["start_us"].append((t_s - t0) // 1000)
        rows["end_us"].append((t_e - t0) // 1000)
        rows["dur_s"].append((t_e - t_s) / 1e9)
        rows["first_reason"].append(seq[0])
        rows["reasons"].append(">".join(seq))
        rows["stage_at_start"].append(str(stage[k]))
        rows["paused_at_start"].append(bool(paused[k]))
        rows["countdown_at_start_s"].append(float(cd[k]))
        rows["play_elapsed_s"].append(cd0 - float(cd[k]) if stage[k] == "play" else np.nan)
        if len(cand):
            c = cand[0]
            rows["pause_start_us"].append((int(pause_start[c]) - t0) // 1000)
            rows["pause_end_us"].append((int(pause_end[c]) - t0) // 1000)
            rows["pause_dur_s"].append((int(pause_end[c]) - int(pause_start[c])) / 1e9)
            rows["pause_tail_s"].append((int(pause_end[c]) - t_e) / 1e9)
            rows["pause_lead_ms"].append((int(pause_start[c]) - t_s) / 1e6)
        else:
            for k_ in ("pause_start_us", "pause_end_us"):
                rows[k_].append(-1)
            for k_ in ("pause_dur_s", "pause_tail_s", "pause_lead_ms"):
                rows[k_].append(np.nan)
    n = len(starts)
    bin_ns = ctx.bin_ns
    cols: dict[str, Any] = {
        "event_idx": np.arange(n, dtype=np.int32),
        "t0_ns": np.full(n, t0, dtype=np.int64),
        "start_us": np.asarray(rows["start_us"], dtype=np.int64),
        "end_us": np.asarray(rows["end_us"], dtype=np.int64),
        "start_bin": (np.asarray(rows["start_us"], dtype=np.int64) * 1000 // bin_ns).astype(np.int32),
        "dur_s": np.asarray(rows["dur_s"], dtype=np.float32),
        "first_reason": pa.array(rows["first_reason"], type=pa.string()).dictionary_encode(),
        "reasons": pa.array(rows["reasons"], type=pa.string()).dictionary_encode(),
        "stage_at_start": pa.array(rows["stage_at_start"], type=pa.string()).dictionary_encode(),
        "paused_at_start": np.asarray(rows["paused_at_start"], dtype=bool),
        "countdown_at_start_s": np.asarray(rows["countdown_at_start_s"], dtype=np.float32),
        "play_elapsed_s": np.asarray(rows["play_elapsed_s"], dtype=np.float32),
        "pause_start_us": np.asarray(rows["pause_start_us"], dtype=np.int64),  # -1 = no matching pause
        "pause_end_us": np.asarray(rows["pause_end_us"], dtype=np.int64),
        "pause_dur_s": np.asarray(rows["pause_dur_s"], dtype=np.float32),
        "pause_tail_s": np.asarray(rows["pause_tail_s"], dtype=np.float32),  # pause end minus fault end
        "pause_lead_ms": np.asarray(rows["pause_lead_ms"], dtype=np.float32),  # pause start minus fault start
    }
    return assemble(unit, cols)


def build_robot(unit: Unit, ctx: Context) -> dict[str, tuple[pa.Table, dict[str, Any]]] | None:
    """Resample one team's `robot_actual.parquet` (~65 Hz) to 20 Hz bins and extract fault episodes.

    `robot_20hz` columns per joint: `q_deg`, `qd_dps` (mean SG derivative), `acc_peak_dps2` (largest raw
    |d(qd)/dt| in the bin), `qd_hf_rms_dps` (RMS of velocity minus its moving average = jitter proxy);
    plus `bin`, `n_src` and `fault_code` (see FAULT_CODES; 0 none, max code in the bin, held across
    empty bins). Returns also `fault_events` when the team had any fault.
    Called by the runner as `build_robot(Unit(game_id, side, folder), ctx)`.
    """
    st = load_state(unit.folder)
    path = unit.side_dir / "robot_actual.parquet"
    if st is None or not path.exists():
        return None
    d = rawio.read_columns(path, ["ts_wall_ns", "q_rad", "qd_rad_s", "fault_active", "fault_reason"])
    order, ts = _sorted(d)
    if len(ts) < 2:
        return None
    t0, bin_ns = int(st["t0"]), ctx.bin_ns
    q_rad = d["q_rad"][order]
    q = q_rad * RAD2DEG
    qd = d["qd_rad_s"][order] * RAD2DEG
    fa = d["fault_active"].astype(bool)[order]
    reason = d["fault_reason"][order]

    bins = grid.grid_bins(ts[0], ts[-1], t0, bin_ns)
    sb = grid.bin_index(ts, t0, bin_ns)
    q_g = grid.interp_to_grid(ts - t0, q, bins, bin_ns, ctx.max_gap_s)
    qd_g = speed_bins(ts, q, st, bins, bin_ns, ctx.cfg)["mean"]  # bin mean of signed SG derivative

    dt = np.diff(ts) / 1e9
    ok = (dt > 0) & (dt <= ctx.cfg.getfloat("robot_20hz", "max_accel_dt_s"))
    acc = np.zeros_like(qd)  # raw |dqd/dt| attributed to the later sample; 0 where dt invalid
    acc[1:] = np.where(ok[:, None], np.abs(np.diff(qd, axis=0)) / np.where(ok, dt, 1.0)[:, None], 0.0)
    w = ctx.cfg.getint("robot_20hz", "jitter_window_samples")  # moving-average length (raw samples)
    hf = qd - uniform_filter1d(qd, size=w, axis=0, mode="nearest")
    r_acc = grid.reduce_by_bin(sb, acc, bins)
    r_hf = grid.reduce_by_bin(sb, hf * hf, bins)

    code = np.zeros(len(ts))
    for i in np.flatnonzero(fa):
        code[i] = FAULT_CODES.get(reason[i] or "", 99)
    r_code = grid.reduce_by_bin(sb, code[:, None], bins)["max"][:, 0]
    keep = np.where(~np.isnan(r_code), np.arange(len(r_code)), 0)
    r_code = r_code[np.maximum.accumulate(keep)]  # hold the last known code over empty bins
    r_code = np.nan_to_num(r_code, nan=0.0)

    cols: dict[str, np.ndarray] = {"bin": bins.astype(np.int32), "n_src": r_acc["count"].astype(np.int16),
                                   "fault_code": r_code.astype(np.int8)}
    cols.update(joint_columns("q_deg", q_g))
    cols.update(joint_columns("qd_dps", qd_g))
    cols.update(joint_columns("acc_peak_dps2", r_acc["max"]))
    cols.update(joint_columns("qd_hf_rms_dps", np.sqrt(r_hf["mean"])))

    stats: dict[str, Any] = stats_dt(ts)
    for j in range(JOINTS):  # ledger-comparable path length over the whole recording (radians)
        stats[f"travel_rad_j{j + 1}"] = float(np.abs(np.diff(q_rad[:, j])).sum())
    stats["n_fault_rows"] = int(fa.sum())
    stats["reasons_seen"] = sorted({r or "none" for r in reason[fa]})
    out = {"robot_20hz": (assemble(unit, cols), stats)}
    events = _fault_events(unit, ctx, st, ts, fa, reason, t0)
    if events is not None:
        stats["n_fault_episodes"] = events.num_rows
        out["fault_events"] = (events, {"n_events": events.num_rows})
    else:
        stats["n_fault_episodes"] = 0
    return out


# ------------------------------------------------------------------ controller (native rate)
def controller_inputs(unit: Unit, ctx: Context) -> list:
    """Raw files `controller` depends on."""
    return [unit.folder / "state_global.parquet", unit.side_dir / "game_controller.parquet"]


def build_controller(unit: Unit, ctx: Context) -> dict[str, tuple[pa.Table, dict[str, Any]]] | None:
    """Copy one team's `game_controller.parquet` at native rate without `prox_zones`.

    Columns: `t_rel_us`, `bin`, `in_collision`, `first_hit_detail`, `practice_player`,
    `clamp_path/prox/final`, and per joint `q_target_deg`, `v_cmd_dps`, `v_out_dps`.
    Called by the runner as `build_controller(Unit(game_id, side, folder), ctx)`.
    """
    st = load_state(unit.folder)
    path = unit.side_dir / "game_controller.parquet"
    if st is None or not path.exists():
        return None
    d = rawio.read_columns(path, [
        "ts_wall_ns", "in_collision", "first_hit_detail", "q_target_rad", "v_cmd_rad_s", "v_out_rad_s",
        "clamp_path", "clamp_prox", "clamp_final", "practice_player"])
    order, ts = _sorted(d)
    if len(ts) < 1:
        return None
    t0 = int(st["t0"])
    cols: dict[str, Any] = {
        "t_rel_us": ((ts - t0) // 1000).astype(np.int64),
        "bin": grid.bin_index(ts, t0, ctx.bin_ns).astype(np.int32),
        "in_collision": d["in_collision"].astype(bool)[order],
        "first_hit_detail": pa.array(list(d["first_hit_detail"][order]), type=pa.string()).dictionary_encode(),
        "practice_player": d["practice_player"][order].astype(np.int8),
        "clamp_path": d["clamp_path"][order].astype(np.float32),
        "clamp_prox": d["clamp_prox"][order].astype(np.float32),
        "clamp_final": d["clamp_final"][order].astype(np.float32),
    }
    cols.update(joint_columns("q_target_deg", d["q_target_rad"][order] * RAD2DEG))
    cols.update(joint_columns("v_cmd_dps", d["v_cmd_rad_s"][order] * RAD2DEG))
    cols.update(joint_columns("v_out_dps", d["v_out_rad_s"][order] * RAD2DEG))
    return {"controller": (assemble(unit, cols), stats_dt(ts))}
