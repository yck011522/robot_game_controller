"""Layer-1 datasets: weight_b3 (change-only), skeleton (frames + detections), audio_10hz, fault_windows.

weight_b3 keeps a row only when bucket B3 changed (or as a heartbeat); skeleton and audio stay in their
own device clocks (the clock offset to the gameplay clock is applied later, at query time);
fault_windows stores native-rate haptic/robot/controller samples around each fault start.
"""
from __future__ import annotations

from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from l1_core import JOINTS, Context, Unit, assemble, joint_columns, load_state, out_path, stats_dt
from ra_common import grid, rawio

RAD2DEG = 180.0 / np.pi
NUM_MICS = 6  # microphones per team


# ------------------------------------------------------------------ weight_b3
# The recorder looked up load-cell keys "11"/"12"/"13" (a) and "21"/"22"/"23" (b). Only "11" and "12"
# exist: they are the two load cells of bucket B3 (team b). So the SIDE A file holds cell 11 in
# `bucket_1_g`, cell 12 in `bucket_2_g` and 0 in `bucket_3_g`; the side b file is all 0.
# See recording_analysis/missing_weight_data.md. Cells 1..10 were never recorded.


def weight_inputs(unit: Unit, ctx: Context) -> list:
    """Raw files `weight_b3` depends on (the side b file is read only to verify that it is all 0)."""
    return [unit.folder / "state_global.parquet", unit.folder / "a" / "weight.parquet",
            unit.folder / "b" / "weight.parquet"]


def build_weight(unit: Unit, ctx: Context) -> dict[str, tuple[pa.Table, dict[str, Any]]] | None:
    """Build the `weight_b3` stream of one game: load cells 11 and 12 (bucket B3, team b).

    Reads the SIDE A raw file (`bucket_1_g` = cell 11, `bucket_2_g` = cell 12) and keeps a row when it
    is the first/last row, when a cell moved by >= `delta_g` since the last kept row (`keep_reason` 1)
    or when `heartbeat_s` passed since the last kept row (2); 0 = first, 3 = last. Query as a step
    function. Columns: `t_rel_us`, `bin`, `cell11_g`, `cell12_g`, `b3_g`, `keep_reason`, where
    `b3_g = max(0, cell11_g) + max(0, cell12_g)` is the bucket sum as the game controller computes it
    (without its `min_increment_g` deadband). Stats record the checks of the fault assumption:
    `a_b3_zero_frac` (share of side a `bucket_3_g` rows equal to 0) and `b_file_all_zero`.
    Called by the runner as `build_weight(Unit(game_id, None, folder), ctx)`.
    """
    st = load_state(unit.folder)
    path = unit.folder / "a" / "weight.parquet"
    if st is None or not path.exists():
        return None
    d = rawio.read_columns(path, ["ts_wall_ns", "bucket_1_g", "bucket_2_g", "bucket_3_g"])
    order = np.argsort(d["ts_wall_ns"], kind="stable")
    ts = d["ts_wall_ns"].astype(np.int64)[order]
    if len(ts) == 0:
        return None
    w = np.stack([d[f"bucket_{b}_g"].astype(np.float64)[order] for b in (1, 2)], axis=1)  # cells 11, 12
    delta = ctx.cfg.getfloat("weight_b3", "delta_g")  # grams
    hb_ns = ctx.cfg.getfloat("weight_b3", "heartbeat_s") * 1e9  # ns between forced rows
    wl, tl = w.tolist(), ts.tolist()
    keep, why = [0], [0]
    last, last_t = wl[0], tl[0]
    for i in range(1, len(tl) - 1):
        row = wl[i]
        if abs(row[0] - last[0]) >= delta or abs(row[1] - last[1]) >= delta:
            keep.append(i); why.append(1)
        elif tl[i] - last_t >= hb_ns:
            keep.append(i); why.append(2)
        else:
            continue
        last, last_t = row, tl[i]
    if len(tl) > 1:
        keep.append(len(tl) - 1); why.append(3)
    idx = np.asarray(keep)
    t0 = int(st["t0"])
    b3 = np.maximum(w[:, 0], 0.0) + np.maximum(w[:, 1], 0.0)
    cols: dict[str, Any] = {
        "t_rel_us": ((ts[idx] - t0) // 1000).astype(np.int64),
        "bin": grid.bin_index(ts[idx], t0, ctx.bin_ns).astype(np.int32),
        "cell11_g": w[idx, 0].astype(np.float32),
        "cell12_g": w[idx, 1].astype(np.float32),
        "b3_g": b3[idx].astype(np.float32),
        "keep_reason": np.asarray(why, dtype=np.int8),
    }
    stats: dict[str, Any] = stats_dt(ts)
    stats["n_kept"] = int(len(idx))
    stats["a_b3_zero_frac"] = float((d["bucket_3_g"] == 0).mean())  # fault check: must be 1.0
    path_b = unit.folder / "b" / "weight.parquet"
    if path_b.exists():
        wb = rawio.read_columns(path_b, ["bucket_1_g", "bucket_2_g", "bucket_3_g"])
        stats["b_file_all_zero"] = bool(all((wb[k] == 0).all() for k in wb))  # fault check: must be True
    if len(ts) > 1:
        dabs = np.abs(np.diff(w, axis=0))  # raw consecutive-row changes (noise floor evidence)
        stats["frac_zero_diff"] = float((dabs.max(axis=1) == 0).mean())
        for b, name in enumerate(("c11", "c12")):
            stats[f"dabs_p50_g_{name}"] = float(np.percentile(dabs[:, b], 50))
            stats[f"dabs_p99_g_{name}"] = float(np.percentile(dabs[:, b], 99))
    stats["final_b3_g"] = float(b3[-1])
    stats["max_b3_g"] = float(b3.max())
    return {"weight_b3": (assemble(unit, cols), stats)}


# ------------------------------------------------------------------ skeleton
def skeleton_inputs(unit: Unit, ctx: Context) -> list:
    """Raw files `skeleton` depends on."""
    sk = unit.folder / "skeleton" / unit.side
    return [sk / "frames.parquet", sk / "skeleton.parquet"]


def build_skeleton(unit: Unit, ctx: Context) -> dict[str, tuple[pa.Table, dict[str, Any]]] | None:
    """Reduce one team's Jetson skeleton output to two compact native-rate tables.

    `skeleton_frames`: `frame_id`, `ts_unix_ms`, `people_count` (one row per camera frame).
    `skeleton_detections`: one row per detected person per frame with `person_id`, `score_mean`,
    score-weighted keypoint centroid `cx/cy` (pixels), keypoint bounding box `bbox_w/bbox_h` and
    `n_kp_conf` (keypoints with score >= [skeleton] kp_conf_min). Raw keypoints are NOT kept
    (the player-count classifier in 04_players reads them from recordings/ when needed).
    Times stay in the Jetson clock (`ts_unix_ms`).
    """
    sk = unit.folder / "skeleton" / unit.side
    out: dict[str, tuple[pa.Table, dict[str, Any]]] = {}
    frames_p, det_p = sk / "frames.parquet", sk / "skeleton.parquet"
    if frames_p.exists():
        f = rawio.read_columns(frames_p, ["frame_id", "ts_unix_ms", "people_count"])
        o = np.argsort(f["frame_id"], kind="stable")
        cols = {"frame_id": f["frame_id"][o].astype(np.int64),
                "ts_unix_ms": f["ts_unix_ms"][o].astype(np.int64),
                "people_count": f["people_count"][o].astype(np.int16)}
        stats: dict[str, Any] = {"n_rows": int(len(o))}
        if len(o) > 1:
            stats["median_dt_ms"] = float(np.median(np.diff(cols["ts_unix_ms"])))
            stats["first_ts_unix_ms"] = int(cols["ts_unix_ms"][0])
            stats["last_ts_unix_ms"] = int(cols["ts_unix_ms"][-1])
        out["skeleton_frames"] = (assemble(unit, cols), stats)
    if det_p.exists():
        d = rawio.read_columns(det_p, ["frame_id", "ts_unix_ms", "person_id", "kp_x", "kp_y", "kp_score"])
        o = np.lexsort((d["person_id"], d["frame_id"])) if len(d["frame_id"]) else np.array([], int)
        if len(o) == 0:  # a camera with no detections still gets a (typed, empty) table
            cols = {"frame_id": np.empty(0, np.int64), "ts_unix_ms": np.empty(0, np.int64),
                    "person_id": np.empty(0, np.int32), "score_mean": np.empty(0, np.float32),
                    "cx": np.empty(0, np.float32), "cy": np.empty(0, np.float32),
                    "bbox_w": np.empty(0, np.float32), "bbox_h": np.empty(0, np.float32),
                    "n_kp_conf": np.empty(0, np.int8)}
            out["skeleton_detections"] = (assemble(unit, cols), {"n_rows": 0, "n_person_ids": 0})
            return out or None
        kx, ky, ks = d["kp_x"][o], d["kp_y"][o], d["kp_score"][o]
        thr = ctx.cfg.getfloat("skeleton", "kp_conf_min")  # keypoint confidence floor for the bbox
        wsum = ks.sum(axis=1)
        safe = np.where(wsum > 0, wsum, 1.0)
        cx = np.where(wsum > 0, (kx * ks).sum(axis=1) / safe, kx.mean(axis=1))
        cy = np.where(wsum > 0, (ky * ks).sum(axis=1) / safe, ky.mean(axis=1))
        conf = ks >= thr
        has = conf.sum(axis=1) >= 2
        mask = np.where(has[:, None], conf, True)  # fall back to all keypoints
        big = 1e12
        w = np.where(mask, kx, -big).max(axis=1) - np.where(mask, kx, big).min(axis=1)
        h = np.where(mask, ky, -big).max(axis=1) - np.where(mask, ky, big).min(axis=1)
        cols = {"frame_id": d["frame_id"][o].astype(np.int64),
                "ts_unix_ms": d["ts_unix_ms"][o].astype(np.int64),
                "person_id": d["person_id"][o].astype(np.int32),
                "score_mean": ks.mean(axis=1).astype(np.float32),
                "cx": cx.astype(np.float32), "cy": cy.astype(np.float32),
                "bbox_w": w.astype(np.float32), "bbox_h": h.astype(np.float32),
                "n_kp_conf": conf.sum(axis=1).astype(np.int8)}
        out["skeleton_detections"] = (assemble(unit, cols), {
            "n_rows": int(len(o)), "n_person_ids": int(len(np.unique(cols["person_id"])))})
    return out or None


# ------------------------------------------------------------------ audio_10hz
def audio_inputs(unit: Unit, ctx: Context) -> list:
    """Raw feature files `audio_10hz` depends on (vad + opensmile of all six mics)."""
    files = []
    for n in range(1, NUM_MICS + 1):
        mic = unit.folder / "audio" / f"{unit.side}{n}"
        files += [mic / "vad.parquet", mic / "opensmile_lld.parquet"]
    return files


def build_audio(unit: Unit, ctx: Context) -> dict[str, tuple[pa.Table, dict[str, Any]]] | None:
    """Aggregate each microphone's VAD and loudness to `[audio_10hz] bin_ms` bins (own audio clock).

    Columns: `bin` (= time_ms // bin_ms, relative to that mic's file origin) and per mic m1..m6
    `vad_frac_mN` (fraction of VAD frames on), `loud_mean_mN`, `loud_max_mN` (openSMILE
    `Loudness_sma3`); NaN for bins/mics without data. Mic-to-player: mN is player N of this team.
    """
    bin_ms = ctx.cfg.getint("audio_10hz", "bin_ms")  # ms per audio bin
    per_mic: dict[int, dict[str, np.ndarray]] = {}
    stats: dict[str, Any] = {}
    for n in range(1, NUM_MICS + 1):
        mic = unit.folder / "audio" / f"{unit.side}{n}"
        vad_p, lld_p = mic / "vad.parquet", mic / "opensmile_lld.parquet"
        rec: dict[str, np.ndarray] = {}
        if vad_p.exists():
            v = rawio.read_columns(vad_p, ["time_ms", "vad"])
            b = (v["time_ms"] // bin_ms).astype(np.int64)
            if len(b):
                cnt = np.bincount(b)
                on = np.bincount(b, weights=(v["vad"] > 0).astype(float))
                rec["vad_frac"] = np.where(cnt > 0, on / np.maximum(cnt, 1), np.nan)
                stats[f"vad_rows_m{n}"] = int(len(b))
                stats[f"vad_max_ms_m{n}"] = int(v["time_ms"].max())
        if lld_p.exists():
            lv = rawio.read_columns(lld_p, ["time_ms", "Loudness_sma3"])
            b = (lv["time_ms"] // bin_ms).astype(np.int64)
            if len(b):
                o = np.argsort(b, kind="stable")
                b, x = b[o], lv["Loudness_sma3"][o].astype(np.float64)
                u, start, cnt = np.unique(b, return_index=True, return_counts=True)
                mean = np.full(u.max() + 1, np.nan)
                mx = np.full(u.max() + 1, np.nan)
                mean[u] = np.add.reduceat(x, start) / cnt
                mx[u] = np.maximum.reduceat(x, start)
                rec["loud_mean"], rec["loud_max"] = mean, mx
                stats[f"lld_rows_m{n}"] = int(len(b))
                stats[f"lld_max_ms_m{n}"] = int(lv["time_ms"].max())
        if rec:
            per_mic[n] = rec
    if not per_mic:
        return None
    nb = max(len(a) for rec in per_mic.values() for a in rec.values())
    cols: dict[str, Any] = {"bin": np.arange(nb, dtype=np.int32)}
    for n in range(1, NUM_MICS + 1):
        for key, name in (("vad_frac", "vad_frac"), ("loud_mean", "loud_mean"), ("loud_max", "loud_max")):
            a = np.full(nb, np.nan, dtype=np.float32)
            src = per_mic.get(n, {}).get(key)
            if src is not None:
                a[: len(src)] = src
            cols[f"{name}_m{n}"] = a
    stats["n_mics"] = len(per_mic)
    stats["n_rows"] = nb
    return {"audio_10hz": (assemble(unit, cols), stats)}


# ------------------------------------------------------------------ fault_windows
def fault_windows_inputs(unit: Unit, ctx: Context) -> list:
    """Upstream fault_events file plus the three raw streams `fault_windows` slices."""
    return [out_path(ctx.out_root, "fault_events", unit), unit.side_dir / "haptic.parquet",
            unit.side_dir / "robot_actual.parquet", unit.side_dir / "game_controller.parquet"]


def _window_rows(ts: np.ndarray, starts_ns: np.ndarray, pre: float, post: float):
    """Yield `(event_idx, row indices, t_rel_ms)` of raw rows inside each event's window."""
    for i, s in enumerate(starts_ns):
        lo = np.searchsorted(ts, s - int(pre * 1e9), side="left")
        hi = np.searchsorted(ts, s + int(post * 1e9), side="right")
        if hi > lo:
            idx = np.arange(lo, hi)
            yield i, idx, ((ts[idx] - s) / 1e6).astype(np.float32)


def build_fault_windows(unit: Unit, ctx: Context) -> dict[str, tuple[pa.Table, dict[str, Any]]] | None:
    """Slice native-rate samples around every fault start listed in this team's `fault_events`.

    Outputs `fault_win_robot` (q_deg, qd_dps, fault flag), `fault_win_haptic` (dial_deg,
    dialv_dps, torque_ma) and `fault_win_controller` (clamps, collision, q_target/v_cmd/v_out),
    each with `event_idx` and `t_rel_ms` (0 = fault start, window = [fault_windows] pre_s/post_s).
    Returns None when the team has no `fault_events` file.
    """
    ev_path = out_path(ctx.out_root, "fault_events", unit)
    if not ev_path.exists():
        return None
    ev = pq.read_table(ev_path, columns=["t0_ns", "start_us"]).to_pydict()
    starts_ns = np.asarray(ev["t0_ns"], dtype=np.int64) + np.asarray(ev["start_us"], dtype=np.int64) * 1000
    pre = ctx.cfg.getfloat("fault_windows", "pre_s")  # s before the fault start
    post = ctx.cfg.getfloat("fault_windows", "post_s")  # s after the fault start
    out: dict[str, tuple[pa.Table, dict[str, Any]]] = {}

    def table(path, columns, make):
        d = rawio.read_columns(path, columns)
        order = np.argsort(d["ts_wall_ns"], kind="stable")
        ts = d["ts_wall_ns"].astype(np.int64)[order]
        parts = {"event_idx": [], "t_rel_ms": []}
        fields: dict[str, list] = {}
        for i, idx, trel in _window_rows(ts, starts_ns, pre, post):
            parts["event_idx"].append(np.full(len(idx), i, dtype=np.int32))
            parts["t_rel_ms"].append(trel)
            for k, v in make(d, order[idx]).items():
                fields.setdefault(k, []).append(v)
        if not parts["event_idx"]:
            return None
        cols = {k: np.concatenate(v) for k, v in parts.items()}
        cols.update({k: np.concatenate(v) for k, v in fields.items()})
        return assemble(unit, cols)

    def robot(d, ix):
        c = joint_columns("q_deg", d["q_rad"][ix] * RAD2DEG)
        c.update(joint_columns("qd_dps", d["qd_rad_s"][ix] * RAD2DEG))
        c["fault_active"] = d["fault_active"].astype(bool)[ix]
        return c

    def haptic(d, ix):
        c = joint_columns("dial_deg", d["dial_robot_deg"][ix])
        c.update(joint_columns("dialv_dps", d["dial_vel_rad_s"][ix] * RAD2DEG))
        c.update(joint_columns("torque_ma", d["torque_ma"][ix]))
        return c

    def controller(d, ix):
        c = {k: d[k][ix].astype(np.float32) for k in ("clamp_path", "clamp_prox", "clamp_final")}
        c["in_collision"] = d["in_collision"].astype(bool)[ix]
        c.update(joint_columns("q_target_deg", d["q_target_rad"][ix] * RAD2DEG))
        c.update(joint_columns("v_cmd_dps", d["v_cmd_rad_s"][ix] * RAD2DEG))
        c.update(joint_columns("v_out_dps", d["v_out_rad_s"][ix] * RAD2DEG))
        return c

    jobs = (
        ("fault_win_robot", unit.side_dir / "robot_actual.parquet",
         ["ts_wall_ns", "q_rad", "qd_rad_s", "fault_active"], robot),
        ("fault_win_haptic", unit.side_dir / "haptic.parquet",
         ["ts_wall_ns", "dial_robot_deg", "dial_vel_rad_s", "torque_ma"], haptic),
        ("fault_win_controller", unit.side_dir / "game_controller.parquet",
         ["ts_wall_ns", "in_collision", "q_target_rad", "v_cmd_rad_s", "v_out_rad_s",
          "clamp_path", "clamp_prox", "clamp_final"], controller),
    )
    for name, path, columns, make in jobs:
        if path.exists():
            t = table(path, columns, make)
            if t is not None:
                out[name] = (t, {"n_rows": t.num_rows, "n_events": len(starts_ns)})
    return out or None
