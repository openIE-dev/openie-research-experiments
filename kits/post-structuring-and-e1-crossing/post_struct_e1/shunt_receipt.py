# SPDX-License-Identifier: Apache-2.0
"""Standalone BLAKE3, RFC-8032 Ed25519 receipts, 3-Rail Physical DC Shunt (`measured_j` on
NVIDIA Jetson AGX Thor `TI INA238` `VIN_CARRIER` + `TI INA3221` `VDD_GPU` & `VDD_CPU_SOC_MSS`),
Linux `RAPL` (`reported_j`), Wilson/McNemar/Clopper-Pearson statistics, and path/IP sanitization.

Provenance tier: `Signed Provenance · Self-Checked` (never self-labeled `Verified`).
Energy classes (`measured_j ⊥ reported_j ⊥ est_j ⊥ unmetered`) are strictly orthogonal and never mixed.
"""

from __future__ import annotations

import math
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

# Reuse verified pure-Python BLAKE3, Ed25519, and sanitization primitives from Kit #19
_KIT19 = Path(__file__).resolve().parents[2] / "brownfield-pr-coverage"
if str(_KIT19) not in sys.path:
    sys.path.insert(0, str(_KIT19))

from brownfield_e4.crypto_receipt import (  # noqa: E402
    assert_sanitized,
    blake3_derive_key_hex,
    blake3_hex,
    clopper_pearson_upper,
    iqr_stats,
    sanitized_host_info,
    seal_signed_receipt,
    verify_signed_receipt,
)
from brownfield_e4.stats import SplitMix64, wilson_ci95  # noqa: E402


def mcnemar_exact_two_sided_p(b_zero_to_one: int, c_one_to_zero: int) -> float:
    """Exact two-sided binomial McNemar p-value on discordant pairs `(b, c)`.

    `b_zero_to_one`: tasks failing Arm 0 (`C_struct = 0`) and passing Arm 1 (`C_struct > 0`).
    `c_one_to_zero`: tasks passing Arm 0 and failing Arm 1.
    """
    n = b_zero_to_one + c_one_to_zero
    if n == 0:
        return 1.0
    k = min(b_zero_to_one, c_one_to_zero)
    tail = 0.0
    for i in range(k + 1):
        tail += math.comb(n, i) * (0.5 ** n)
    return min(1.0, 2.0 * tail)


class MultiRailEnergyMeter:
    """Simultaneous physical DC shunt meter (`measured_j`), Linux RAPL (`reported_j`), or `unmetered`.

    On NVIDIA Jetson AGX Thor (`TI INA238` + `TI INA3221`), integrates three independent named
    physical DC rails via background trapezoidal integration (`~200 Hz`) without cross-class mixing:
      - `vin_carrier` (`TI INA238`, whole-board carrier DC input)
      - `vdd_gpu` (`TI INA3221` ch1, Blackwell GPU rail)
      - `vdd_cpu_soc` (`TI INA3221` ch2, 14-core ARMv9 CPU + SoC + MSS rail)
    """

    def __init__(self, poll_interval_s: float = 0.004) -> None:
        self.poll_interval_s = poll_interval_s
        self.evidence_class = "unmetered"
        self.substrate_id = "unmetered_host"
        self.board_metered = False
        self._stop = False
        self._lock = threading.Lock()
        self._cum_j: dict[str, float] = {"vin_carrier": 0.0, "vdd_gpu": 0.0, "vdd_cpu_soc": 0.0}
        self._last_w: dict[str, float] = {"vin_carrier": 0.0, "vdd_gpu": 0.0, "vdd_cpu_soc": 0.0}
        self._samples = 0
        self._rapl_path: Path | None = None
        self._rapl_max: int = 0
        self._thread: threading.Thread | None = None
        self._detect_hardware()

    def _detect_hardware(self) -> None:
        hw5_p = Path("/sys/class/hwmon/hwmon5/power1_input")
        hw6_v1 = Path("/sys/class/hwmon/hwmon6/in1_input")
        hw6_c1 = Path("/sys/class/hwmon/hwmon6/curr1_input")
        hw6_v2 = Path("/sys/class/hwmon/hwmon6/in2_input")
        hw6_c2 = Path("/sys/class/hwmon/hwmon6/curr2_input")
        if all(p.is_file() and os.access(p, os.R_OK) for p in (hw5_p, hw6_v1, hw6_c1, hw6_v2, hw6_c2)):
            self.evidence_class = "measured_j"
            self.substrate_id = "jetson_agx_thor_3rail_shunt"
            self.board_metered = True
            self._paths = (hw5_p, hw6_v1, hw6_c1, hw6_v2, hw6_c2)
            self._thread = threading.Thread(target=self._poll_thor, daemon=True)
            self._thread.start()
            time.sleep(0.02)
            return

        rapl = Path("/sys/class/powercap/intel-rapl:0/energy_uj")
        rapl_max = Path("/sys/class/powercap/intel-rapl:0/max_energy_range_uj")
        if rapl.is_file() and os.access(rapl, os.R_OK):
            self.evidence_class = "reported_j"
            self.substrate_id = "linux_rapl_pkg"
            self._rapl_path = rapl
            self._rapl_max = int(rapl_max.read_text().strip()) if rapl_max.is_file() else (1 << 32)

    def _read_thor_watts(self) -> dict[str, float]:
        hw5_p, hw6_v1, hw6_c1, hw6_v2, hw6_c2 = self._paths
        vin_w = int(hw5_p.read_text().strip()) / 1e6
        gpu_w = (int(hw6_v1.read_text().strip()) * int(hw6_c1.read_text().strip())) / 1e6
        cpu_w = (int(hw6_v2.read_text().strip()) * int(hw6_c2.read_text().strip())) / 1e6
        return {"vin_carrier": vin_w, "vdd_gpu": gpu_w, "vdd_cpu_soc": cpu_w}

    def _poll_thor(self) -> None:
        t_prev = time.perf_counter()
        w_prev = self._read_thor_watts()
        with self._lock:
            self._last_w = dict(w_prev)
        while not self._stop:
            time.sleep(self.poll_interval_s)
            t_now = time.perf_counter()
            dt_s = max(0.0, t_now - t_prev)
            try:
                w_now = self._read_thor_watts()
            except Exception:
                continue
            with self._lock:
                for k in ("vin_carrier", "vdd_gpu", "vdd_cpu_soc"):
                    self._cum_j[k] += 0.5 * (w_prev[k] + w_now[k]) * dt_s
                    self._last_w[k] = w_now[k]
                self._samples += 1
            t_prev = t_now
            w_prev = w_now

    def snapshot(self) -> dict[str, Any]:
        wall_ns = time.perf_counter_ns()
        if self.board_metered:
            with self._lock:
                return {
                    "wall_ns": wall_ns,
                    "cum_j": dict(self._cum_j),
                    "samples": self._samples,
                    "rapl_uj": None,
                }
        if self._rapl_path is not None:
            return {
                "wall_ns": wall_ns,
                "cum_j": None,
                "samples": 0,
                "rapl_uj": int(self._rapl_path.read_text().strip()),
            }
        return {"wall_ns": wall_ns, "cum_j": None, "samples": 0, "rapl_uj": None}

    def diff(self, s0: dict[str, Any], s1: dict[str, Any]) -> dict[str, Any]:
        wall_ms = (s1["wall_ns"] - s0["wall_ns"]) / 1e6
        if self.board_metered and s0["cum_j"] is not None and s1["cum_j"] is not None:
            return {
                "wall_ms": round(wall_ms, 4),
                "evidence_class": "measured_j",
                "vin_carrier_measured_j": round(max(0.0, s1["cum_j"]["vin_carrier"] - s0["cum_j"]["vin_carrier"]), 6),
                "vdd_gpu_measured_j": round(max(0.0, s1["cum_j"]["vdd_gpu"] - s0["cum_j"]["vdd_gpu"]), 6),
                "vdd_cpu_soc_measured_j": round(max(0.0, s1["cum_j"]["vdd_cpu_soc"] - s0["cum_j"]["vdd_cpu_soc"]), 6),
                "shunt_samples": int(s1["samples"] - s0["samples"]),
                "pkg_reported_j": None,
            }
        if self._rapl_path is not None and s0["rapl_uj"] is not None and s1["rapl_uj"] is not None:
            duj = s1["rapl_uj"] - s0["rapl_uj"]
            if duj < 0:
                duj += self._rapl_max
            return {
                "wall_ms": round(wall_ms, 4),
                "evidence_class": "reported_j",
                "vin_carrier_measured_j": None,
                "vdd_gpu_measured_j": None,
                "vdd_cpu_soc_measured_j": None,
                "shunt_samples": 0,
                "pkg_reported_j": round(duj / 1e6, 6),
            }
        return {
            "wall_ms": round(wall_ms, 4),
            "evidence_class": "unmetered",
            "vin_carrier_measured_j": None,
            "vdd_gpu_measured_j": None,
            "vdd_cpu_soc_measured_j": None,
            "shunt_samples": 0,
            "pkg_reported_j": None,
        }

    def sample_idle_window(self, window_s: float = 1.0) -> dict[str, Any]:
        s0 = self.snapshot()
        time.sleep(window_s)
        s1 = self.snapshot()
        d = self.diff(s0, s1)
        sec = max(1e-6, d["wall_ms"] / 1000.0)
        if not self.board_metered:
            return {"board_metered": False, "window_s": round(sec, 3), "mean_w": None}
        return {
            "board_metered": True,
            "window_s": round(sec, 3),
            "shunt_samples": d["shunt_samples"],
            "sample_rate_hz": round(d["shunt_samples"] / sec, 1),
            "mean_w": {
                "vin_carrier": round(d["vin_carrier_measured_j"] / sec, 4),
                "vdd_gpu": round(d["vdd_gpu_measured_j"] / sec, 4),
                "vdd_cpu_soc": round(d["vdd_cpu_soc_measured_j"] / sec, 4),
            },
        }

    def drift_audit(self, pre: dict[str, Any], post: dict[str, Any]) -> dict[str, Any]:
        if not (pre.get("board_metered") and post.get("board_metered")):
            return {
                "evidence_class": self.evidence_class,
                "board_metered": False,
                "substrate_id": self.substrate_id,
                "rails_drift_pct": None,
                "falsifier_6_pass_by_rail": None,
            }
        drifts: dict[str, float] = {}
        passes: dict[str, bool] = {}
        mean_idle_w: dict[str, float] = {}
        for r in ("vin_carrier", "vdd_gpu", "vdd_cpu_soc"):
            w1 = float(pre["mean_w"][r])
            w2 = float(post["mean_w"][r])
            m = 0.5 * (w1 + w2)
            mean_idle_w[r] = round(m, 4)
            pct = (abs(w2 - w1) / max(0.25, m)) * 100.0
            drifts[r] = round(pct, 2)
            passes[r] = pct <= 5.0
        return {
            "evidence_class": "measured_j",
            "board_metered": True,
            "substrate_id": self.substrate_id,
            "sensors": {
                "vin_carrier": "TI INA238 (/sys/class/hwmon/hwmon5/power1_input)",
                "vdd_gpu": "TI INA3221 ch1 (/sys/class/hwmon/hwmon6/in1_input * curr1_input)",
                "vdd_cpu_soc": "TI INA3221 ch2 (/sys/class/hwmon/hwmon6/in2_input * curr2_input)",
            },
            "idle_pre": pre,
            "idle_post": post,
            "mean_idle_w": mean_idle_w,
            "rails_drift_pct": drifts,
            "falsifier_6_threshold_pct": 5.0,
            "falsifier_6_pass_by_rail": passes,
        }

    def close(self) -> None:
        self._stop = True
        if self._thread is not None:
            self._thread.join(timeout=0.5)


__all__ = [
    "MultiRailEnergyMeter",
    "SplitMix64",
    "assert_sanitized",
    "blake3_derive_key_hex",
    "blake3_hex",
    "clopper_pearson_upper",
    "iqr_stats",
    "mcnemar_exact_two_sided_p",
    "sanitized_host_info",
    "seal_signed_receipt",
    "verify_signed_receipt",
    "wilson_ci95",
]
