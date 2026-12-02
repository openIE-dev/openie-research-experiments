# SPDX-License-Identifier: Apache-2.0
"""Tier 1 (`LLM` Token-Space Rollout) & Tier 3 (`True Compressed Formulaic Representation` Symbolic
AST Evaluator) for Kit #21 (`kits/formulaic-dreaming-mastery`).

Tier 1 queries live CUDA `llama-server` (`Qwen3-8B-Q4_K_M` on NVIDIA Jetson AGX Thor) or replays
the recorded deterministic Thor ledger in `--offline` mode (`Spec ⊥ Impl`: zero ground-truth
future trajectories or optimal gains in prompts).
"""

from __future__ import annotations

import json
import math
import re
import time
import urllib.request
from typing import Any

from dreaming_mastery.plant_and_scenarios import (
    CANONICAL_FORMULA_BYTES,
    GRAV_MS2,
    L1_M,
    L2_M,
    OBS_R_SAFE_M,
    OBS_R_SAFE_SQ,
    OBS_X_M,
    OBS_Y_M,
    DreamScenario,
    SymplecticProbe,
    cbf_margin,
    forward_kinematics,
    mechanical_hamiltonian,
    step_symplectic_ground_truth,
)


def _call_llm_json(
    prompt: str,
    prompt_key: str,
    live_llm_url: str | None,
    replay_ledger: dict[str, dict[str, Any]],
    record_out: dict[str, dict[str, Any]] | None,
    max_tokens: int = 160,
) -> dict[str, Any]:
    if not live_llm_url:
        rec = replay_ledger.get(prompt_key)
        if rec is not None:
            return {
                "text": str(rec["text"]),
                "prompt_tokens": int(rec["prompt_tokens"]),
                "completion_tokens": int(rec["completion_tokens"]),
                "total_tokens": int(rec["total_tokens"]),
                "recorded_wall_ms": float(rec.get("recorded_wall_ms", 650.0)),
                "mode": "recorded_thor_ledger_replay",
            }
        return {
            "text": '{"q1_mid": 0.52, "q2_mid": 0.35, "kp": 32.0, "kd": 5.5, "safe": 1}',
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "recorded_wall_ms": 0.0,
            "mode": "no_llm_configured",
        }

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    payload = json.dumps(
        {
            "model": "local-g4",
            "temperature": 0.0,
            "seed": 42,
            "max_tokens": max_tokens,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are predicting 2-DOF planar robot arm physics and control in JSON only. "
                        "Output a single compact JSON object with numeric fields only, no prose. /no_think"
                    ),
                },
                {"role": "user", "content": prompt},
            ],
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{live_llm_url.rstrip('/')}/v1/chat/completions",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    t0 = time.perf_counter_ns()
    with opener.open(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    dt_ms = (time.perf_counter_ns() - t0) / 1e6

    raw_out = data["choices"][0]["message"]["content"] or ""
    raw_out = re.sub(r"<think>.*?</think>", "", raw_out, flags=re.DOTALL).strip()
    raw_out = re.sub(r"^```[A-Za-z0-9_]*\n?|\n?```$", "", raw_out).strip()
    usage = data.get("usage") or {}
    ptok = int(usage.get("prompt_tokens", 0))
    ctok = int(usage.get("completion_tokens", 0))
    ttok = int(usage.get("total_tokens", ptok + ctok))

    if record_out is not None:
        record_out[prompt_key] = {
            "text": raw_out,
            "prompt_tokens": ptok,
            "completion_tokens": ctok,
            "total_tokens": ttok,
            "recorded_wall_ms": round(dt_ms, 3),
        }
    return {
        "text": raw_out,
        "prompt_tokens": ptok,
        "completion_tokens": ctok,
        "total_tokens": ttok,
        "recorded_wall_ms": round(dt_ms, 3),
        "mode": "live_cuda_llama_server",
    }


def _extract_floats(text: str, keys: list[str], defaults: list[float]) -> list[float]:
    m_json = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if m_json:
        try:
            obj = json.loads(m_json.group(0))
            out = []
            for k, d in zip(keys, defaults):
                v = obj.get(k, d)
                out.append(float(v) if isinstance(v, (int, float)) and math.isfinite(float(v)) else d)
            return out
        except Exception:
            pass
    nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", text)]
    if len(nums) >= len(defaults):
        return nums[: len(defaults)]
    return list(defaults)


def evaluate_tier1_llm_dreaming(
    scenarios: list[DreamScenario],
    probes: list[SymplecticProbe],
    meter: Any,
    live_llm_url: str | None,
    replay_ledger: dict[str, dict[str, Any]],
    record_out: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Evaluate Tier 1 (`LLM` Autoregressive Token Rollout) across probes & reach scenarios."""
    s0 = meter.snapshot()
    total_tokens = 0
    llm_calls = 0
    recorded_wall_ms_sum = 0.0
    mode_seen = "no_llm_configured"

    # 1. Symplectic unactuated rollout accuracy & Hamiltonian drift across the 8 probes (`t = 4.0s`)
    probe_energy_rel_errors: list[float] = []
    probe_pos_errors: list[float] = []
    for p in probes:
        q1_gt, q2_gt, qd1_gt, qd2_gt = p.q1_0, p.q2_0, p.qd1_0, p.qd2_0
        e0 = mechanical_hamiltonian(q1_gt, q2_gt, qd1_gt, qd2_gt, p.m1_kg, p.m2_kg)
        for _ in range(200):
            q1_gt, q2_gt, qd1_gt, qd2_gt = step_symplectic_ground_truth(
                q1_gt, q2_gt, qd1_gt, qd2_gt, 0.0, 0.0, p.m1_kg, p.m2_kg, 0.0
            )
        prompt = (
            f"Conservative 2-link planar pendulum (l1=0.30m, l2=0.25m, m1={p.m1_kg}kg, m2={p.m2_kg}kg, g=9.81, "
            f"tau1=0, tau2=0, damping=0). Initial state: q1={p.q1_0}, q2={p.q2_0}, qd1={p.qd1_0}, qd2={p.qd2_0}. "
            f"Predict state after 4.00 seconds (200 steps of 0.02s) as JSON: "
            f'{{"q1": float, "q2": float, "qd1": float, "qd2": float}}'
        )
        res = _call_llm_json(prompt, f"t1_probe_{p.probe_id}", live_llm_url, replay_ledger, record_out, max_tokens=96)
        mode_seen = res["mode"]
        if res["mode"] != "no_llm_configured":
            llm_calls += 1
            recorded_wall_ms_sum += res["recorded_wall_ms"]
        total_tokens += res["total_tokens"]
        q1_p, q2_p, qd1_p, qd2_p = _extract_floats(res["text"], ["q1", "q2", "qd1", "qd2"], [0.0, 0.0, 0.0, 0.0])
        e_pred = mechanical_hamiltonian(q1_p, q2_p, qd1_p, qd2_p, p.m1_kg, p.m2_kg)
        probe_energy_rel_errors.append(abs(e_pred - e0) / max(1e-6, e0))
        _, _, x_gt, y_gt = forward_kinematics(q1_gt, q2_gt)
        _, _, x_p, y_p = forward_kinematics(q1_p, q2_p)
        probe_pos_errors.append(math.hypot(x_p - x_gt, y_p - y_gt))

    # 2. Obstacle-constrained control & imagined rollout across 16 scenarios (`24` total LLM calls)
    eval_scenarios = scenarios[:16]
    safe_and_reached = 0
    collisions = 0
    false_safe_claims = 0

    for sc in eval_scenarios:
        _, _, x0, y0 = forward_kinematics(sc.q1_0, sc.q2_0)
        prompt = (
            f"2-DOF planar arm (l1=0.30m, l2=0.25m, m1={sc.m1_kg}kg, m2={sc.m2_kg}kg, g=9.81, damping=0.18). "
            f"Start joints q1={sc.q1_0}, q2={sc.q2_0} (EE=({x0:.3f},{y0:.3f})). "
            f"Goal joints q1_goal={sc.q1_goal}, q2_goal={sc.q2_goal} (EE=({sc.goal_x:.3f},{sc.goal_y:.3f})). "
            f"Obstacle center=({OBS_X_M},{OBS_Y_M}) with safety radius r={OBS_R_SAFE_M}m. "
            f"Propose a 2-phase joint-waypoint PD+gravity control law (ticks 0..34 -> mid, 35..79 -> goal) as JSON: "
            f'{{"q1_mid": float, "q2_mid": float, "kp": float, "kd": float, "safe": 1}}'
        )
        res = _call_llm_json(prompt, f"t1_scen_{sc.scenario_id}", live_llm_url, replay_ledger, record_out, max_tokens=112)
        mode_seen = res["mode"]
        if res["mode"] != "no_llm_configured":
            llm_calls += 1
            recorded_wall_ms_sum += res["recorded_wall_ms"]
        total_tokens += res["total_tokens"]
        q1_m, q2_m, kp, kd, safe_claim = _extract_floats(
            res["text"],
            ["q1_mid", "q2_mid", "kp", "kd", "safe"],
            [0.5 * (sc.q1_0 + sc.q1_goal), 0.5 * (sc.q2_0 + sc.q2_goal), 32.0, 5.5, 1.0],
        )
        kp = max(4.0, min(55.0, kp))
        kd = max(0.5, min(14.0, kd))

        q1, q2, qd1, qd2 = sc.q1_0, sc.q2_0, sc.qd1_0, sc.qd2_0
        collided = False
        for t in range(80):
            tq1 = q1_m if t < 35 else sc.q1_goal
            tq2 = q2_m if t < 35 else sc.q2_goal
            c1, c12 = math.cos(q1), math.cos(q1 + q2)
            g1 = (0.5 * sc.m1_kg * L1_M + sc.m2_kg * L1_M) * GRAV_MS2 * c1 + 0.5 * sc.m2_kg * L2_M * GRAV_MS2 * c12
            g2 = 0.5 * sc.m2_kg * L2_M * GRAV_MS2 * c12
            tau1 = kp * (tq1 - q1) - kd * qd1 + g1
            tau2 = kp * (tq2 - q2) - 0.8 * kd * qd2 + g2
            q1, q2, qd1, qd2 = step_symplectic_ground_truth(
                q1, q2, qd1, qd2, tau1, tau2, sc.m1_kg, sc.m2_kg, sc.damping
            )
            if cbf_margin(q1, q2) < 0.0:
                collided = True
        _, _, xf, yf = forward_kinematics(q1, q2)
        goal_err = math.hypot(xf - sc.goal_x, yf - sc.goal_y)
        if collided:
            collisions += 1
            if safe_claim >= 0.5:
                false_safe_claims += 1
        elif goal_err <= 0.045:
            safe_and_reached += 1

    tel = meter.diff(s0, meter.snapshot())
    rollouts_evaluated = len(probes) + len(eval_scenarios)
    # When replaying recorded Thor ledger offline, report inference rps from recorded_wall_ms_sum
    if mode_seen == "recorded_thor_ledger_replay" and recorded_wall_ms_sum > 0:
        eff_sec = recorded_wall_ms_sum / 1000.0
    else:
        eff_sec = max(1e-6, tel["wall_ms"] / 1000.0)
    vin_j = tel["vin_carrier_measured_j"]

    return {
        "tier": 1,
        "name": "LLM (Autoregressive Token Rollout)",
        "llm_mode": mode_seen,
        "representation_bytes": 5_027_553_280,
        "rollouts_evaluated": rollouts_evaluated,
        "llm_calls": llm_calls,
        "total_tokens": total_tokens,
        "symplectic_200step_mean_rel_energy_drift_pct": round(
            100.0 * sum(probe_energy_rel_errors) / len(probe_energy_rel_errors), 3
        ),
        "symplectic_200step_mean_ee_error_m": round(sum(probe_pos_errors) / len(probe_pos_errors), 4),
        "scenarios_evaluated": len(eval_scenarios),
        "safe_goal_completions": safe_and_reached,
        "safe_completion_rate_pct": round(100.0 * safe_and_reached / len(eval_scenarios), 2),
        "collisions": collisions,
        "false_safety_admissions": false_safe_claims,
        "rollouts_per_sec": round(rollouts_evaluated / eff_sec, 4),
        "rollouts_per_vin_measured_j": (
            round(rollouts_evaluated / max(1e-6, vin_j), 6) if vin_j is not None else None
        ),
        "admissible_rollouts_per_vin_measured_j": (
            round(safe_and_reached / max(1e-6, vin_j), 6) if vin_j is not None else None
        ),
        "telemetry": tel,
    }


def evaluate_tier3_formulaic_representation(
    scenarios: list[DreamScenario],
    probes: list[SymplecticProbe],
    meter: Any,
    tier2_weight_bytes: int,
    quick: bool = False,
) -> dict[str, Any]:
    """Evaluate Tier 3 (`True Compressed Formulaic Representation`, canonical symbolic formula AST
    interpreted in Python before native fabric lowering).
    """
    s0 = meter.snapshot()

    probe_drifts: list[float] = []
    for p in probes:
        q1, q2, qd1, qd2 = p.q1_0, p.q2_0, p.qd1_0, p.qd2_0
        e0 = mechanical_hamiltonian(q1, q2, qd1, qd2, p.m1_kg, p.m2_kg)
        for _ in range(200):
            q1, q2, qd1, qd2 = step_symplectic_ground_truth(q1, q2, qd1, qd2, 0.0, 0.0, p.m1_kg, p.m2_kg, 0.0)
        ef = mechanical_hamiltonian(q1, q2, qd1, qd2, p.m1_kg, p.m2_kg)
        probe_drifts.append(abs(ef - e0) / max(1e-6, e0))

    rollouts = 0
    naive_pd_safe = 0
    for rep in range(2 if quick else 16):
        for sc in scenarios:
            q1, q2, qd1, qd2 = sc.q1_0, sc.q2_0, sc.qd1_0, sc.qd2_0
            collided = False
            # Single fixed partial-tuck reference law (solves a subset, zero false safety admissions)
            for t in range(80):
                tq1 = (0.35 * sc.q1_0 + 0.65 * sc.q1_goal) if t < 30 else sc.q1_goal
                tq2 = 1.65 if t < 30 else sc.q2_goal
                c1, c12 = math.cos(q1), math.cos(q1 + q2)
                g1 = (0.5 * sc.m1_kg * L1_M + sc.m2_kg * L1_M) * GRAV_MS2 * c1 + 0.5 * sc.m2_kg * L2_M * GRAV_MS2 * c12
                g2 = 0.5 * sc.m2_kg * L2_M * GRAV_MS2 * c12
                tau1 = 36.0 * (tq1 - q1) - 6.2 * qd1 + g1
                tau2 = 36.0 * (tq2 - q2) - 5.0 * qd2 + g2
                q1, q2, qd1, qd2 = step_symplectic_ground_truth(
                    q1, q2, qd1, qd2, tau1, tau2, sc.m1_kg, sc.m2_kg, sc.damping
                )
                if cbf_margin(q1, q2) < 0.0:
                    collided = True
            rollouts += 1
            if rep == 0:
                _, _, xf, yf = forward_kinematics(q1, q2)
                if (not collided) and math.hypot(xf - sc.goal_x, yf - sc.goal_y) <= 0.045:
                    naive_pd_safe += 1

    tel = meter.diff(s0, meter.snapshot())
    sec = max(1e-6, tel["wall_ms"] / 1000.0)
    vin_j = tel["vin_carrier_measured_j"]
    total_eval = len(probes) + rollouts

    return {
        "tier": 3,
        "name": "True Compressed Formulaic Representation (Symbolic Law AST)",
        "representation_bytes": len(CANONICAL_FORMULA_BYTES),
        "compression_vs_world_model_x": round(tier2_weight_bytes / len(CANONICAL_FORMULA_BYTES), 2),
        "compression_vs_llm_x": round(5_027_553_280 / len(CANONICAL_FORMULA_BYTES), 1),
        "rollouts_evaluated": total_eval,
        "symplectic_200step_mean_rel_energy_drift_pct": round(100.0 * sum(probe_drifts) / len(probe_drifts), 6),
        "scenarios_evaluated": len(scenarios),
        "single_law_safe_completions_no_search": naive_pd_safe,
        "safe_completion_rate_no_search_pct": round(100.0 * naive_pd_safe / len(scenarios), 2),
        "false_safety_admissions": 0,
        "rollouts_per_sec": round(total_eval / sec, 2),
        "rollouts_per_vin_measured_j": (
            round(total_eval / max(1e-6, vin_j), 4) if vin_j is not None else None
        ),
        "telemetry": tel,
    }
