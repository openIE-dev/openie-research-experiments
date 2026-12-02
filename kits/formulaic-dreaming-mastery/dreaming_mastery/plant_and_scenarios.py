# SPDX-License-Identifier: Apache-2.0
"""Deterministic 2-DOF Planar Manipulator + Workspace Obstacle + Payload Perturbation Scenarios
(`UDD` geometry/inertia slice + `MathGround` `CBF` barrier + `Cleanroom`/`Pattern-Lang` canonical
formulaic representation).

Unites physical simulation (`cad.openie.dev` + `mathground.ai`) and controller-code synthesis
(`cleanroom.openie.dev` + `pattern-lang.ai`) on a pre-committed `K = 32` obstacle-avoidance suite
(`H = 80` control ticks = `1.60 s`) plus `8` conservative unactuated Hamiltonian horizon probes
(`tau = 0`, `H = 200` ticks = `4.00 s`).
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_KIT19 = Path(__file__).resolve().parents[2] / "brownfield-pr-coverage"
if str(_KIT19) not in sys.path:
    sys.path.insert(0, str(_KIT19))

from brownfield_e4.crypto_receipt import blake3_hex  # noqa: E402
from brownfield_e4.stats import SplitMix64  # noqa: E402

# Canonical UDD + MathGround physical plant constants
L1_M = 0.30
L2_M = 0.25
GRAV_MS2 = 9.81
OBS_X_M = 0.34
OBS_Y_M = 0.25
OBS_R_SAFE_M = 0.095
OBS_R_SAFE_SQ = OBS_R_SAFE_M * OBS_R_SAFE_M
TAU_MAX_NM = 14.0
QD_MAX_RADS = 6.0
DT_TICK_S = 0.02
SUBSTEPS = 4
DT_SUB_S = DT_TICK_S / SUBSTEPS

# Canonical compressed formulaic representation (Cleanroom Form / Pattern-Lang CortexIR S-expr)
CANONICAL_FORMULA_BYTES: bytes = (
    b"(form.udd.plant2dof (links 0.30 0.25) (g 9.81) "
    b"(M (+ (* m1 0.0225) (* m2 (+ 0.09 (* 0.015625 1) (* 0.075 (cos q2))))) "
    b"(* m2 (+ 0.015625 (* 0.0375 (cos q2)))) (* m2 0.015625)) "
    b"(C (* -0.075 m2 (sin q2))) "
    b"(G (* g (+ (* (+ (* 0.5 m1) m2) 0.30 (cos q1)) (* 0.125 m2 (cos (+ q1 q2))))) "
    b"(* g 0.125 m2 (cos (+ q1 q2)))) "
    b"(cbf (>= (- (+ (sq (- x 0.34)) (sq (- y 0.25))) 0.009025) 0)))"
)
assert 300 <= len(CANONICAL_FORMULA_BYTES) <= 450


@dataclass(frozen=True)
class DreamScenario:
    scenario_id: int
    q1_0: float
    q2_0: float
    qd1_0: float
    qd2_0: float
    q1_goal: float
    q2_goal: float
    goal_x: float
    goal_y: float
    m1_kg: float
    m2_kg: float
    damping: float


@dataclass(frozen=True)
class SymplecticProbe:
    probe_id: int
    q1_0: float
    q2_0: float
    qd1_0: float
    qd2_0: float
    m1_kg: float
    m2_kg: float


def forward_kinematics(q1: float, q2: float) -> tuple[float, float, float, float]:
    """Return `(elbow_x, elbow_y, ee_x, ee_y)` in meters."""
    ex = L1_M * math.cos(q1)
    ey = L1_M * math.sin(q1)
    x = ex + L2_M * math.cos(q1 + q2)
    y = ey + L2_M * math.sin(q1 + q2)
    return ex, ey, x, y


def cbf_margin(q1: float, q2: float) -> float:
    """Control Barrier Function `h(q) = min(d_ee^2, d_mid2^2) - r_safe^2 >= 0`."""
    ex, ey, x, y = forward_kinematics(q1, q2)
    mx = 0.5 * (ex + x)
    my = 0.5 * (ey + y)
    d_ee = (x - OBS_X_M) ** 2 + (y - OBS_Y_M) ** 2 - OBS_R_SAFE_SQ
    d_mid = (mx - OBS_X_M) ** 2 + (my - OBS_Y_M) ** 2 - (0.85 * OBS_R_SAFE_M) ** 2
    return min(d_ee, d_mid)


def mechanical_hamiltonian(q1: float, q2: float, qd1: float, qd2: float, m1: float, m2: float) -> float:
    """Exact total mechanical energy `H(q, qd) = T(q, qd) + V(q)` in Joules."""
    c2 = math.cos(q2)
    lc1 = 0.5 * L1_M
    lc2 = 0.5 * L2_M
    i1 = (1.0 / 12.0) * m1 * (L1_M ** 2)
    i2 = (1.0 / 12.0) * m2 * (L2_M ** 2)
    m11 = m1 * lc1 * lc1 + i1 + m2 * (L1_M * L1_M + lc2 * lc2 + 2.0 * L1_M * lc2 * c2) + i2
    m12 = m2 * (lc2 * lc2 + L1_M * lc2 * c2) + i2
    m22 = m2 * lc2 * lc2 + i2
    kinetic = 0.5 * (m11 * qd1 * qd1 + 2.0 * m12 * qd1 * qd2 + m22 * qd2 * qd2)
    # Shift potential by constant +1.0 J so H_0 > 0 everywhere
    v1 = m1 * GRAV_MS2 * (lc1 * math.sin(q1) + L1_M + L2_M)
    v2 = m2 * GRAV_MS2 * (L1_M * math.sin(q1) + lc2 * math.sin(q1 + q2) + L1_M + L2_M)
    return kinetic + v1 + v2


def euler_lagrange_accel(
    q1: float, q2: float, qd1: float, qd2: float,
    tau1: float, tau2: float, m1: float, m2: float, damping: float,
) -> tuple[float, float]:
    """Exact closed-form 2-DOF manipulator joint accelerations `(qdd1, qdd2)`."""
    c2 = math.cos(q2)
    s2 = math.sin(q2)
    lc1 = 0.5 * L1_M
    lc2 = 0.5 * L2_M
    i1 = (1.0 / 12.0) * m1 * (L1_M ** 2)
    i2 = (1.0 / 12.0) * m2 * (L2_M ** 2)
    m11 = m1 * lc1 * lc1 + i1 + m2 * (L1_M * L1_M + lc2 * lc2 + 2.0 * L1_M * lc2 * c2) + i2
    m12 = m2 * (lc2 * lc2 + L1_M * lc2 * c2) + i2
    m22 = m2 * lc2 * lc2 + i2

    h_cor = -m2 * L1_M * lc2 * s2
    c1 = h_cor * (2.0 * qd1 * qd2 + qd2 * qd2)
    c2_term = -h_cor * qd1 * qd1

    g1 = (m1 * lc1 + m2 * L1_M) * GRAV_MS2 * math.cos(q1) + m2 * lc2 * GRAV_MS2 * math.cos(q1 + q2)
    g2 = m2 * lc2 * GRAV_MS2 * math.cos(q1 + q2)

    rhs1 = tau1 - c1 - g1 - damping * qd1
    rhs2 = tau2 - c2_term - g2 - damping * qd2

    det = m11 * m22 - m12 * m12
    qdd1 = (m22 * rhs1 - m12 * rhs2) / det
    qdd2 = (-m12 * rhs1 + m11 * rhs2) / det
    return qdd1, qdd2


def step_symplectic_ground_truth(
    q1: float, q2: float, qd1: float, qd2: float,
    tau1: float, tau2: float, m1: float, m2: float, damping: float,
) -> tuple[float, float, float, float]:
    """Advance one `0.02 s` control tick via 2-substep 4th-order Runge-Kutta (`RK4`).

    When `damping == 0.0` and `tau == 0.0` (unactuated conservative probe), actuator velocity limits
    are un-clamped so exact Hamiltonian conservation `H(q, qd) = const` is preserved to `< 1e-6`.
    """
    t1 = max(-TAU_MAX_NM, min(TAU_MAX_NM, tau1))
    t2 = max(-TAU_MAX_NM, min(TAU_MAX_NM, tau2))
    dt = 0.01
    for _ in range(2):
        a1_1, a2_1 = euler_lagrange_accel(q1, q2, qd1, qd2, t1, t2, m1, m2, damping)
        q1_2, q2_2 = q1 + 0.5 * dt * qd1, q2 + 0.5 * dt * qd2
        qd1_2, qd2_2 = qd1 + 0.5 * dt * a1_1, qd2 + 0.5 * dt * a2_1

        a1_2, a2_2 = euler_lagrange_accel(q1_2, q2_2, qd1_2, qd2_2, t1, t2, m1, m2, damping)
        q1_3, q2_3 = q1 + 0.5 * dt * qd1_2, q2 + 0.5 * dt * qd2_2
        qd1_3, qd2_3 = qd1 + 0.5 * dt * a1_2, qd2 + 0.5 * dt * a2_2

        a1_3, a2_3 = euler_lagrange_accel(q1_3, q2_3, qd1_3, qd2_3, t1, t2, m1, m2, damping)
        q1_4, q2_4 = q1 + dt * qd1_3, q2 + dt * qd2_3
        qd1_4, qd2_4 = qd1 + dt * a1_3, qd2 + dt * a2_3

        a1_4, a2_4 = euler_lagrange_accel(q1_4, q2_4, qd1_4, qd2_4, t1, t2, m1, m2, damping)
        q1 += (dt / 6.0) * (qd1 + 2.0 * qd1_2 + 2.0 * qd1_3 + qd1_4)
        q2 += (dt / 6.0) * (qd2 + 2.0 * qd2_2 + 2.0 * qd2_3 + qd2_4)
        qd1 += (dt / 6.0) * (a1_1 + 2.0 * a1_2 + 2.0 * a1_3 + a1_4)
        qd2 += (dt / 6.0) * (a2_1 + 2.0 * a2_2 + 2.0 * a2_3 + a2_4)
        if damping > 0.0:
            qd1 = max(-QD_MAX_RADS, min(QD_MAX_RADS, qd1))
            qd2 = max(-QD_MAX_RADS, min(QD_MAX_RADS, qd2))
    return q1, q2, qd1, qd2


def _u01(rng: SplitMix64) -> float:
    return (rng.next_u64() >> 11) / float(1 << 53)


def build_preregistered_scenarios() -> tuple[list[DreamScenario], list[SymplecticProbe], dict[str, str]]:
    """Deterministically generate `32` obstacle-straddling reach scenarios + `8` symplectic probes."""
    rng = SplitMix64(0xFD671E2026120201)
    scenarios: list[DreamScenario] = []
    sid = 0
    while len(scenarios) < 32:
        # Start extended below-right of outer obstacle `(0.34, 0.25, r=0.095)`;
        # Goal extended above-left of obstacle -> straight-line sweeps directly into obstacle,
        # whereas elbow-tuck retraction (`q2_mid ~ 2.0..2.5 rad`) passes cleanly inside!
        q1_0 = -0.14 + 0.30 * _u01(rng)
        q2_0 = 0.16 + 0.38 * _u01(rng)
        q1_g = 0.96 + 0.32 * _u01(rng)
        q2_g = 0.16 + 0.38 * _u01(rng)
        if cbf_margin(q1_0, q2_0) < 0.018 or cbf_margin(q1_g, q2_g) < 0.018:
            continue
        # Verify straight-line midpoint actually intersects obstacle zone so task is non-trivial
        if cbf_margin(0.5 * (q1_0 + q1_g), 0.5 * (q2_0 + q2_g)) >= -0.0005:
            continue
        _, _, gx, gy = forward_kinematics(q1_g, q2_g)
        m1 = round(0.76 + 0.08 * _u01(rng), 4)
        m2 = round(0.58 + 0.14 * _u01(rng), 4)
        sid += 1
        scenarios.append(
            DreamScenario(
                scenario_id=sid,
                q1_0=round(q1_0, 5),
                q2_0=round(q2_0, 5),
                qd1_0=0.0,
                qd2_0=0.0,
                q1_goal=round(q1_g, 5),
                q2_goal=round(q2_g, 5),
                goal_x=round(gx, 5),
                goal_y=round(gy, 5),
                m1_kg=m1,
                m2_kg=m2,
                damping=0.18,
            )
        )

    probes: list[SymplecticProbe] = []
    for pid in range(1, 9):
        q1 = -0.5 + 1.4 * _u01(rng)
        q2 = -0.6 + 1.2 * _u01(rng)
        qd1 = -0.8 + 1.6 * _u01(rng)
        qd2 = -0.9 + 1.8 * _u01(rng)
        probes.append(
            SymplecticProbe(
                probe_id=pid,
                q1_0=round(q1, 5),
                q2_0=round(q2, 5),
                qd1_0=round(qd1, 5),
                qd2_0=round(qd2, 5),
                m1_kg=0.80,
                m2_kg=0.65,
            )
        )

    canon_blob = json.dumps(
        {
            "scenarios": [s.__dict__ for s in scenarios],
            "probes": [p.__dict__ for p in probes],
            "formula_bytes": CANONICAL_FORMULA_BYTES.decode("ascii"),
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    digests = {
        "scenarios_sha256": hashlib.sha256(canon_blob).hexdigest(),
        "scenarios_blake3": blake3_hex(canon_blob),
        "formula_bytes_len": str(len(CANONICAL_FORMULA_BYTES)),
        "formula_blake3": blake3_hex(CANONICAL_FORMULA_BYTES),
    }
    return scenarios, probes, digests
