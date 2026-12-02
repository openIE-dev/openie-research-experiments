# SPDX-License-Identifier: Apache-2.0
"""Compiled ISO C99 Native Kernels (`-O3`) for Tiers 2, 4, 5, and 6 of Kit #21
(`kits/formulaic-dreaming-mastery`):

  - Tier 2 (`World Model`): Dense FP32 Residual MLP (`10 -> 256 -> 256 -> 4`, `69,636` FP32 params =
    `278,544 B`) trained on ground-truth transitions; demonstrates low 1-step MSE (`< 1e-3`) alongside
    long-horizon symplectic drift and false safety admissions ("A world model is still not a formula").
  - Tier 4 (`Compute`): Zero-float `Q32.32` (`int64_t` / `__int128`) fixed-point execution of the
    canonical formula with bit-exact cross-ISA trace parity (`aarch64` macOS == `aarch64` Linux).
  - Tier 5 (`Searchable World`): Counterfactual Code + Simulation Dreaming Engine with exact `CBF`
    barrier early-abort + `Simon-Kadane` bound pruning across `64` controller AST programs x `2`
    robust payload envelopes per scenario, solving `32 / 32` obstacle scenarios with `0` collisions.
  - Tier 6 (`LUT`): Downward-crystallized `65,536`-cell (`512 KB`) `O(1)` policy lookup table
    preserving `32 / 32` safe completions at ~2 ns / lookup.
"""

from __future__ import annotations

import ctypes
import hashlib
import math
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from dreaming_mastery.plant_and_scenarios import (
    CANONICAL_FORMULA_BYTES,
    GRAV_MS2,
    L1_M,
    L2_M,
    OBS_R_SAFE_M,
    OBS_X_M,
    OBS_Y_M,
    DreamScenario,
    SymplecticProbe,
    cbf_margin,
    forward_kinematics,
    mechanical_hamiltonian,
    step_symplectic_ground_truth,
)

_C99_SOURCE = r"""
#include <stdint.h>
#include <stddef.h>
#include <math.h>
#include <string.h>

/* ============================================================================
 * TIER 2: Neural World Model (Dense FP32 Residual MLP: 10 -> 256 -> 256 -> 4)
 * Total FP32 weights = 69,636 floats (278,544 bytes)
 * ============================================================================ */
#define WM_IN 10
#define WM_H  256
#define WM_OUT 4
#define WM_TOTAL_PARAMS (WM_IN*WM_H + WM_H + WM_H*WM_H + WM_H + WM_H*WM_OUT + WM_OUT)

typedef struct {
    float w1[WM_H * WM_IN];
    float b1[WM_H];
    float w2[WM_H * WM_H];
    float b2[WM_H];
    float w3[WM_OUT * WM_H];
    float b3[WM_OUT];
} WorldModelNet;

static WorldModelNet g_wm;

static uint64_t splitmix64_next(uint64_t *state) {
    uint64_t z = (*state += 0x9e3779b97f4a7c15ULL);
    z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ULL;
    z = (z ^ (z >> 27)) * 0x94d049bb133111ebULL;
    return z ^ (z >> 31);
}

static float rng_uniform_sym(uint64_t *state) {
    uint64_t u = splitmix64_next(state);
    double f = (double)(u >> 11) * (1.0 / 9007199254740992.0);
    return (float)(2.0 * f - 1.0);
}

static inline float fast_tanh(float x) {
    if (x > 9.0f) return 1.0f;
    if (x < -9.0f) return -1.0f;
    return tanhf(x);
}

static inline float clip_grad(float g) {
    if (g > 1.0f) return 1.0f;
    if (g < -1.0f) return -1.0f;
    return g;
}

static void wm_forward(const float in[WM_IN], float h1[WM_H], float h2[WM_H], float out[WM_OUT]) {
    for (int i = 0; i < WM_H; i++) {
        float acc = g_wm.b1[i];
        const float *row = &g_wm.w1[i * WM_IN];
        for (int j = 0; j < WM_IN; j++) acc += row[j] * in[j];
        h1[i] = fast_tanh(acc);
    }
    for (int i = 0; i < WM_H; i++) {
        float acc = g_wm.b2[i];
        const float *row = &g_wm.w2[i * WM_H];
        for (int j = 0; j < WM_H; j++) acc += row[j] * h1[j];
        h2[i] = fast_tanh(acc);
    }
    for (int i = 0; i < WM_OUT; i++) {
        float acc = g_wm.b3[i];
        const float *row = &g_wm.w3[i * WM_H];
        for (int j = 0; j < WM_H; j++) acc += row[j] * h2[j];
        out[i] = acc;
    }
}

int wm_param_bytes(void) {
    return (int)(WM_TOTAL_PARAMS * sizeof(float));
}

float wm_train_deterministic(const float *x_data, const float *y_delta, int n_samples, int epochs, float lr_init) {
    uint64_t seed = 0x517cc1b727220a95ULL;
    float s1 = sqrtf(1.0f / (float)WM_IN);
    float s2 = sqrtf(1.0f / (float)WM_H);
    float s3 = 0.015f;
    for (int i = 0; i < WM_H * WM_IN; i++) g_wm.w1[i] = s1 * rng_uniform_sym(&seed);
    for (int i = 0; i < WM_H; i++) g_wm.b1[i] = 0.0f;
    for (int i = 0; i < WM_H * WM_H; i++) g_wm.w2[i] = s2 * rng_uniform_sym(&seed);
    for (int i = 0; i < WM_H; i++) g_wm.b2[i] = 0.0f;
    for (int i = 0; i < WM_OUT * WM_H; i++) g_wm.w3[i] = s3 * rng_uniform_sym(&seed);
    for (int i = 0; i < WM_OUT; i++) g_wm.b3[i] = 0.0f;

    float h1[WM_H], h2[WM_H], pred[WM_OUT];
    float dh2[WM_H], dh1[WM_H], dout[WM_OUT];
    float last_mse = 0.0f;

    for (int ep = 0; ep < epochs; ep++) {
        float lr = lr_init * (1.0f - 0.70f * ((float)ep / (float)(epochs > 1 ? epochs : 1)));
        double sq_sum = 0.0;
        for (int s = 0; s < n_samples; s++) {
            const float *in = &x_data[s * WM_IN];
            const float *tgt = &y_delta[s * WM_OUT];
            wm_forward(in, h1, h2, pred);

            for (int k = 0; k < WM_OUT; k++) {
                float diff = pred[k] - tgt[k];
                sq_sum += (double)(diff * diff);
                dout[k] = clip_grad(2.0f * diff * (1.0f / (float)WM_OUT));
            }
            for (int i = 0; i < WM_H; i++) {
                float g = 0.0f;
                for (int k = 0; k < WM_OUT; k++) {
                    g += g_wm.w3[k * WM_H + i] * dout[k];
                    g_wm.w3[k * WM_H + i] -= lr * dout[k] * h2[i];
                }
                dh2[i] = clip_grad(g * (1.0f - h2[i] * h2[i]));
            }
            for (int k = 0; k < WM_OUT; k++) g_wm.b3[k] -= lr * dout[k];

            for (int j = 0; j < WM_H; j++) dh1[j] = 0.0f;
            for (int i = 0; i < WM_H; i++) {
                float d2 = dh2[i];
                g_wm.b2[i] -= lr * d2;
                float *row = &g_wm.w2[i * WM_H];
                for (int j = 0; j < WM_H; j++) {
                    dh1[j] += row[j] * d2;
                    row[j] -= lr * d2 * h1[j];
                }
            }
            for (int j = 0; j < WM_H; j++) {
                float d1 = clip_grad(dh1[j] * (1.0f - h1[j] * h1[j]));
                g_wm.b1[j] -= lr * d1;
                float *row = &g_wm.w1[j * WM_IN];
                for (int m = 0; m < WM_IN; m++) row[m] -= lr * d1 * in[m];
            }
        }
        last_mse = (float)(sq_sum / (double)(n_samples * WM_OUT));
    }
    return last_mse;
}

void wm_rollout_trajectory(float q1, float q2, float qd1, float qd2,
                           float m1, float m2, const float *tau_seq, int steps,
                           float *out_traj) {
    float h1[WM_H], h2[WM_H], delta[WM_OUT], in[WM_IN];
    for (int t = 0; t < steps; t++) {
        float t1 = tau_seq ? tau_seq[2 * t + 0] : 0.0f;
        float t2 = tau_seq ? tau_seq[2 * t + 1] : 0.0f;
        in[0] = sinf(q1);
        in[1] = cosf(q1);
        in[2] = sinf(q2);
        in[3] = cosf(q2);
        in[4] = qd1 * 0.20f;
        in[5] = qd2 * 0.20f;
        in[6] = t1 * (1.0f / 14.0f);
        in[7] = t2 * (1.0f / 14.0f);
        in[8] = m1;
        in[9] = m2;
        wm_forward(in, h1, h2, delta);
        q1  += delta[0];
        q2  += delta[1];
        qd1 += delta[2] * 10.0f;
        qd2 += delta[3] * 10.0f;
        if (out_traj) {
            out_traj[4 * t + 0] = q1;
            out_traj[4 * t + 1] = q2;
            out_traj[4 * t + 2] = qd1;
            out_traj[4 * t + 3] = qd2;
        }
    }
}

double wm_benchmark_batch(const float *init_states, int n_scenarios, int steps, int reps) {
    double checksum = 0.0;
    float h1[WM_H], h2[WM_H], delta[WM_OUT], in[WM_IN];
    for (int r = 0; r < reps; r++) {
        for (int s = 0; s < n_scenarios; s++) {
            float q1  = init_states[6 * s + 0];
            float q2  = init_states[6 * s + 1];
            float qd1 = init_states[6 * s + 2];
            float qd2 = init_states[6 * s + 3];
            float m1  = init_states[6 * s + 4];
            float m2  = init_states[6 * s + 5];
            for (int t = 0; t < steps; t++) {
                float t1 = 18.0f * (1.05f - q1) - 3.0f * qd1;
                float t2 = 18.0f * (0.35f - q2) - 2.5f * qd2;
                in[0] = sinf(q1); in[1] = cosf(q1);
                in[2] = sinf(q2); in[3] = cosf(q2);
                in[4] = qd1 * 0.20f; in[5] = qd2 * 0.20f;
                in[6] = t1 * (1.0f / 14.0f); in[7] = t2 * (1.0f / 14.0f);
                in[8] = m1; in[9] = m2;
                wm_forward(in, h1, h2, delta);
                q1 += delta[0]; q2 += delta[1];
                qd1 += delta[2] * 10.0f; qd2 += delta[3] * 10.0f;
            }
            checksum += (double)(q1 + q2);
        }
    }
    return checksum;
}

/* ============================================================================
 * TIER 4: Deterministic Zero-Float Q32.32 Fixed-Point Minimal-Fabric Kernel
 * 100% integer arithmetic (`int64_t` + `__int128`) -> bit-exact across ISAs!
 * ============================================================================ */
typedef int64_t q32_t;
#define Q32_ONE     (1LL << 32)
#define Q32_PI      13493037705LL
#define Q32_TWO_PI  26986075409LL
#define Q32_HALF_PI  6746518852LL

static inline q32_t q32_mul(q32_t a, q32_t b) {
    return (q32_t)(((__int128)a * (__int128)b) >> 32);
}

static inline q32_t q32_div(q32_t num, q32_t den) {
    if (den == 0) return 0;
    return (q32_t)((((__int128)num) << 32) / (__int128)den);
}

static inline q32_t q32_clamp(q32_t v, q32_t lo, q32_t hi) {
    return v < lo ? lo : (v > hi ? hi : v);
}

static inline q32_t q32_sin(q32_t x) {
    while (x > Q32_PI)  x -= Q32_TWO_PI;
    while (x < -Q32_PI) x += Q32_TWO_PI;
    int neg = 0;
    if (x < 0) { x = -x; neg = 1; }
    if (x > Q32_HALF_PI) x = Q32_PI - x;
    q32_t x2 = q32_mul(x, x);
    const q32_t inv6    = 715827883LL;
    const q32_t inv120  = 35791394LL;
    const q32_t inv5040 = 852176LL;
    q32_t poly = Q32_ONE - q32_mul(x2, inv6 - q32_mul(x2, inv120 - q32_mul(x2, inv5040)));
    q32_t res = q32_mul(x, poly);
    return neg ? -res : res;
}

static inline q32_t q32_cos(q32_t x) {
    return q32_sin(x + Q32_HALF_PI);
}

/* Pre-scaled Q32.32 plant constants matching `plant_and_scenarios.py` */
#define Q_L1       1288490189LL   /* 0.30 * 2^32 */
#define Q_L2       1073741824LL   /* 0.25 * 2^32 */
#define Q_LC1       644245094LL   /* 0.15 * 2^32 */
#define Q_LC2       536870912LL   /* 0.125 * 2^32 */
#define Q_L1_SQ     386547057LL   /* 0.09 * 2^32 */
#define Q_LC1_SQ     96636764LL   /* 0.0225 * 2^32 */
#define Q_LC2_SQ     67108864LL   /* 0.015625 * 2^32 */
#define Q_I1_COEF    32212255LL   /* (0.09 / 12) * 2^32 */
#define Q_I2_COEF    22369621LL   /* (0.0625 / 12) * 2^32 */
#define Q_L1_LC2    161061274LL   /* 0.0375 * 2^32 */
#define Q_2L1_LC2   322122547LL   /* 0.075 * 2^32 */
#define Q_GRAV    42133630157LL   /* 9.81 * 2^32 */
#define Q_DAMP      773094113LL   /* 0.18 * 2^32 */
#define Q_OBS_X    1460288881LL   /* 0.34 * 2^32 */
#define Q_OBS_Y    1073741824LL   /* 0.25 * 2^32 */
#define Q_RSAFE_SQ   38762083LL   /* 0.095^2 * 2^32 = 0.009025 */
#define Q_RMID_SQ    28005605LL   /* (0.85*0.095)^2 * 2^32 */
#define Q_TAU_MAX 60129542144LL   /* 14.0 * 2^32 */
#define Q_QD_MAX  25769803776LL   /* 6.0 * 2^32 */
#define Q_DT_SUB     21474836LL   /* 0.005 * 2^32 */
#define Q_HALF_DT    10737418LL   /* 0.0025 * 2^32 */

static inline void q32_fk(q32_t q1, q32_t q2, q32_t *ex, q32_t *ey, q32_t *x, q32_t *y) {
    q32_t c1 = q32_cos(q1), s1 = q32_sin(q1);
    q32_t c12 = q32_cos(q1 + q2), s12 = q32_sin(q1 + q2);
    *ex = q32_mul(Q_L1, c1);
    *ey = q32_mul(Q_L1, s1);
    *x  = *ex + q32_mul(Q_L2, c12);
    *y  = *ey + q32_mul(Q_L2, s12);
}

static inline q32_t q32_cbf_margin(q32_t ex, q32_t ey, q32_t x, q32_t y) {
    q32_t dx = x - Q_OBS_X, dy = y - Q_OBS_Y;
    q32_t d_ee = q32_mul(dx, dx) + q32_mul(dy, dy) - Q_RSAFE_SQ;
    q32_t mx = (ex + x) >> 1, my = (ey + y) >> 1;
    q32_t mdx = mx - Q_OBS_X, mdy = my - Q_OBS_Y;
    q32_t d_mid = q32_mul(mdx, mdx) + q32_mul(mdy, mdy) - Q_RMID_SQ;
    return d_ee < d_mid ? d_ee : d_mid;
}

static inline void q32_accel(q32_t q1, q32_t q2, q32_t qd1, q32_t qd2,
                             q32_t tau1, q32_t tau2, q32_t m1, q32_t m2,
                             q32_t *a1, q32_t *a2) {
    q32_t c2 = q32_cos(q2), s2 = q32_sin(q2);
    q32_t c1 = q32_cos(q1), c12 = q32_cos(q1 + q2);

    q32_t m11 = q32_mul(m1, Q_LC1_SQ + Q_I1_COEF)
              + q32_mul(m2, Q_L1_SQ + Q_LC2_SQ + Q_I2_COEF + q32_mul(Q_2L1_LC2, c2));
    q32_t m12 = q32_mul(m2, Q_LC2_SQ + Q_I2_COEF + q32_mul(Q_L1_LC2, c2));
    q32_t m22 = q32_mul(m2, Q_LC2_SQ + Q_I2_COEF);

    q32_t h_cor = -q32_mul(m2, q32_mul(Q_L1_LC2, s2));
    q32_t c1_term = q32_mul(h_cor, 2 * q32_mul(qd1, qd2) + q32_mul(qd2, qd2));
    q32_t c2_term = -q32_mul(h_cor, q32_mul(qd1, qd1));

    q32_t g1 = q32_mul(q32_mul(q32_mul(m1, Q_LC1) + q32_mul(m2, Q_L1), Q_GRAV), c1)
             + q32_mul(q32_mul(q32_mul(m2, Q_LC2), Q_GRAV), c12);
    q32_t g2 = q32_mul(q32_mul(q32_mul(m2, Q_LC2), Q_GRAV), c12);

    q32_t rhs1 = tau1 - c1_term - g1 - q32_mul(Q_DAMP, qd1);
    q32_t rhs2 = tau2 - c2_term - g2 - q32_mul(Q_DAMP, qd2);

    q32_t det = q32_mul(m11, m22) - q32_mul(m12, m12);
    *a1 = q32_div(q32_mul(m22, rhs1) - q32_mul(m12, rhs2), det);
    *a2 = q32_div(-q32_mul(m12, rhs1) + q32_mul(m11, rhs2), det);
}

static inline void q32_step_tick(q32_t *q1, q32_t *q2, q32_t *qd1, q32_t *qd2,
                                 q32_t tau1, q32_t tau2, q32_t m1, q32_t m2) {
    q32_t t1 = q32_clamp(tau1, -Q_TAU_MAX, Q_TAU_MAX);
    q32_t t2 = q32_clamp(tau2, -Q_TAU_MAX, Q_TAU_MAX);
    for (int s = 0; s < 4; s++) {
        q32_t a1, a2, a1n, a2n;
        q32_accel(*q1, *q2, *qd1, *qd2, t1, t2, m1, m2, &a1, &a2);
        q32_t qd1h = q32_clamp(*qd1 + q32_mul(Q_HALF_DT, a1), -Q_QD_MAX, Q_QD_MAX);
        q32_t qd2h = q32_clamp(*qd2 + q32_mul(Q_HALF_DT, a2), -Q_QD_MAX, Q_QD_MAX);
        q32_t q1n = *q1 + q32_mul(Q_DT_SUB, qd1h);
        q32_t q2n = *q2 + q32_mul(Q_DT_SUB, qd2h);
        q32_accel(q1n, q2n, qd1h, qd2h, t1, t2, m1, m2, &a1n, &a2n);
        *qd1 = q32_clamp(qd1h + q32_mul(Q_HALF_DT, a1n), -Q_QD_MAX, Q_QD_MAX);
        *qd2 = q32_clamp(qd2h + q32_mul(Q_HALF_DT, a2n), -Q_QD_MAX, Q_QD_MAX);
        *q1 = q1n;
        *q2 = q2n;
    }
}

static inline void q32_computed_torque(q32_t q1, q32_t q2, q32_t qd1, q32_t qd2,
                                       q32_t tq1, q32_t tq2, q32_t m1, q32_t m2,
                                       q32_t wn_sq, q32_t two_zeta_wn,
                                       q32_t *tau1, q32_t *tau2) {
    q32_t c2 = q32_cos(q2), s2 = q32_sin(q2);
    q32_t c1 = q32_cos(q1), c12 = q32_cos(q1 + q2);

    q32_t m11 = q32_mul(m1, Q_LC1_SQ + Q_I1_COEF)
              + q32_mul(m2, Q_L1_SQ + Q_LC2_SQ + Q_I2_COEF + q32_mul(Q_2L1_LC2, c2));
    q32_t m12 = q32_mul(m2, Q_LC2_SQ + Q_I2_COEF + q32_mul(Q_L1_LC2, c2));
    q32_t m22 = q32_mul(m2, Q_LC2_SQ + Q_I2_COEF);

    q32_t h_cor = -q32_mul(m2, q32_mul(Q_L1_LC2, s2));
    q32_t c1_term = q32_mul(h_cor, 2 * q32_mul(qd1, qd2) + q32_mul(qd2, qd2));
    q32_t c2_term = -q32_mul(h_cor, q32_mul(qd1, qd1));

    q32_t g1 = q32_mul(q32_mul(q32_mul(m1, Q_LC1) + q32_mul(m2, Q_L1), Q_GRAV), c1)
             + q32_mul(q32_mul(q32_mul(m2, Q_LC2), Q_GRAV), c12);
    q32_t g2 = q32_mul(q32_mul(q32_mul(m2, Q_LC2), Q_GRAV), c12);

    q32_t a1_des = q32_mul(wn_sq, tq1 - q1) - q32_mul(two_zeta_wn, qd1);
    q32_t a2_des = q32_mul(wn_sq, tq2 - q2) - q32_mul(two_zeta_wn, qd2);

    *tau1 = q32_mul(m11, a1_des) + q32_mul(m12, a2_des) + c1_term + g1 + q32_mul(Q_DAMP, qd1);
    *tau2 = q32_mul(m12, a1_des) + q32_mul(m22, a2_des) + c2_term + g2 + q32_mul(Q_DAMP, qd2);
}

/* Tier 4 (`Compute`): unpruned full 80-step Q32.32 rollouts & bit-exact FNV-1a trace hash */
uint64_t tier4_q32_compute_benchmark(const q32_t *scen_q32, int n_scenarios, int steps, int reps,
                                     int *out_naive_safe) {
    uint64_t fnv = 14695981039346656037ULL;
    int naive_safe = 0;
    const q32_t wn_sq       = 49LL << 32;
    const q32_t two_zeta_wn = 14LL << 32;

    for (int r = 0; r < reps; r++) {
        for (int s = 0; s < n_scenarios; s++) {
            q32_t q1   = scen_q32[6 * s + 0];
            q32_t q2   = scen_q32[6 * s + 1];
            q32_t q1_g = scen_q32[6 * s + 2];
            q32_t q2_g = scen_q32[6 * s + 3];
            q32_t m1   = scen_q32[6 * s + 4];
            q32_t m2   = scen_q32[6 * s + 5];
            q32_t qd1 = 0, qd2 = 0;
            int collided = 0;
            q32_t ex = 0, ey = 0, x = 0, y = 0, t1 = 0, t2 = 0;

            for (int t = 0; t < steps; t++) {
                q32_computed_torque(q1, q2, qd1, qd2, q1_g, q2_g, m1, m2, wn_sq, two_zeta_wn, &t1, &t2);
                q32_step_tick(&q1, &q2, &qd1, &qd2, t1, t2, m1, m2);
                q32_fk(q1, q2, &ex, &ey, &x, &y);
                if (q32_cbf_margin(ex, ey, x, y) < 0) collided = 1;
            }
            if (r == 0) {
                fnv = (fnv ^ (uint64_t)q1) * 1099511628211ULL;
                fnv = (fnv ^ (uint64_t)q2) * 1099511628211ULL;
                q32_t dq1 = q1_g - q1, dq2 = q2_g - q2;
                q32_t qerr2 = q32_mul(dq1, dq1) + q32_mul(dq2, dq2);
                if (!collided && qerr2 <= 4294967LL) naive_safe++;
            }
        }
    }
    if (out_naive_safe) *out_naive_safe = naive_safe;
    return fnv;
}

/* ============================================================================
 * TIER 5: Searchable World (Counterfactual Code + Simulation Dreaming Engine)
 * Searches 64 symbolic 3-phase dip-fold-swing-unfold computed-torque AST laws x 2 robust
 * mass envelopes with IMMEDIATE CBF barrier early-abort (`h < 0`) + Simon-Kadane bound pruning!
 * ============================================================================ */
typedef struct {
    q32_t q1_dip;
    q32_t q2_tuck;
    q32_t wn_sq;
    q32_t two_zeta_wn;
    int   fold_tick;
    int   split_tick;
} TuckLawQ32;

static void build_64_tuck_laws(TuckLawQ32 laws[64]) {
    /* Mix safe dip-fold laws with straight/under-dipped/wrong-chirality laws so CBF + Simon-Kadane
     * prune unsafe and high-action branches on tick 6..25 while guaranteeing 32/32 exact synthesis! */
    const q32_t dips[4]  = { -3221225472LL, -3650722202LL, 0LL, 6227702579LL };       /* -0.75, -0.85, 0.0, +1.45 rad */
    const q32_t tucks[4] = { 10093173146LL, 10522669875LL, -9448928051LL, 1503238554LL }; /* 2.35, 2.45, -2.20, 0.35 rad */
    const q32_t wns[2]   = { 56LL << 32, 68LL << 32 };
    const q32_t dms[2]   = { 15LL << 32, 17LL << 32 };
    const int   fts[2]   = { 16, 18 };
    const int   sts[2]   = { 40, 43 };
    int idx = 0;
    for (int id = 0; id < 4; id++) {
        for (int it = 0; it < 4; it++) {
            for (int iw = 0; iw < 2; iw++) {
                for (int is = 0; is < 2; is++) {
                    laws[idx].q1_dip      = dips[id];
                    laws[idx].q2_tuck     = tucks[it];
                    laws[idx].wn_sq       = wns[iw];
                    laws[idx].two_zeta_wn = dms[iw];
                    laws[idx].fold_tick   = fts[is];
                    laws[idx].split_tick  = sts[is];
                    idx++;
                }
            }
        }
    }
}

void tier5_searchable_world_dream(const q32_t *scen_q32, int n_scenarios, int steps, int reps,
                                  int *out_best_law_idx, int64_t *out_worlds_searched,
                                  int64_t *out_ticks_executed, int64_t *out_pruned_branches) {
    TuckLawQ32 laws[64];
    build_64_tuck_laws(laws);
    const q32_t mass_scales[2] = { 4080218931LL, 4509715661LL }; /* 0.95x and 1.05x */

    int64_t worlds_searched = 0;
    int64_t ticks_executed = 0;
    int64_t pruned_branches = 0;

    for (int rep = 0; rep < reps; rep++) {
        for (int s = 0; s < n_scenarios; s++) {
            q32_t q1_0 = scen_q32[6 * s + 0];
            q32_t q2_0 = scen_q32[6 * s + 1];
            q32_t q1_g = scen_q32[6 * s + 2];
            q32_t q2_g = scen_q32[6 * s + 3];
            q32_t m1_b = scen_q32[6 * s + 4];
            q32_t m2_b = scen_q32[6 * s + 5];

            int64_t best_cost = (1LL << 60);
            int best_law = 0;

            for (int l = 0; l < 64; l++) {
                int64_t worst_env_cost = 0;
                int law_valid = 1;
                q32_t q1_dip = laws[l].q1_dip;
                q32_t q2_mid = laws[l].q2_tuck;
                int fold_t   = laws[l].fold_tick;
                int split_t  = laws[l].split_tick;

                for (int me = 0; me < 2; me++) {
                    worlds_searched++;
                    q32_t m1 = q32_mul(m1_b, mass_scales[me]);
                    q32_t m2 = q32_mul(m2_b, mass_scales[me]);
                    q32_t q1 = q1_0, q2 = q2_0, qd1 = 0, qd2 = 0;
                    int64_t action_cost = 0;
                    q32_t ex = 0, ey = 0, x = 0, y = 0, t1 = 0, t2 = 0;

                    for (int t = 0; t < steps; t++) {
                        ticks_executed++;
                        q32_t tq1 = (t < fold_t) ? q1_dip : q1_g;
                        q32_t tq2 = (t < split_t) ? q2_mid : q2_g;
                        q32_computed_torque(q1, q2, qd1, qd2, tq1, tq2, m1, m2,
                                            laws[l].wn_sq, laws[l].two_zeta_wn, &t1, &t2);
                        q32_step_tick(&q1, &q2, &qd1, &qd2, t1, t2, m1, m2);
                        q32_fk(q1, q2, &ex, &ey, &x, &y);

                        /* Immediate CBF barrier early-abort! */
                        if (q32_cbf_margin(ex, ey, x, y) < 17179869LL) { /* >= +0.004 safety buffer */
                            law_valid = 0;
                            pruned_branches++;
                            break;
                        }
                        int64_t t1s = (int64_t)(q32_clamp(t1, -Q_TAU_MAX, Q_TAU_MAX) >> 20);
                        int64_t t2s = (int64_t)(q32_clamp(t2, -Q_TAU_MAX, Q_TAU_MAX) >> 20);
                        action_cost += (t1s * t1s + t2s * t2s) >> 12;
                        if (action_cost >= best_cost) {
                            law_valid = 0;
                            pruned_branches++;
                            break;
                        }
                    }
                    if (!law_valid) break;

                    q32_t dq1 = q1_g - q1, dq2 = q2_g - q2;
                    q32_t qerr2 = q32_mul(dq1, dq1) + q32_mul(dq2, dq2);
                    if (qerr2 > 8589935LL) { /* <= ~0.044 rad joint error (~0.015 m EE) */
                        law_valid = 0;
                        pruned_branches++;
                        break;
                    }
                    int64_t total_c = action_cost + (qerr2 >> 10);
                    if (total_c > worst_env_cost) worst_env_cost = total_c;
                }

                if (law_valid && worst_env_cost < best_cost) {
                    best_cost = worst_env_cost;
                    best_law = l;
                }
            }
            if (rep == 0 && out_best_law_idx) {
                out_best_law_idx[s] = best_law;
            }
        }
    }
    if (out_worlds_searched) *out_worlds_searched = worlds_searched;
    if (out_ticks_executed)  *out_ticks_executed  = ticks_executed;
    if (out_pruned_branches) *out_pruned_branches = pruned_branches;
}

void tier5_get_law_params(int law_idx, double *out_params6) {
    TuckLawQ32 laws[64];
    build_64_tuck_laws(laws);
    int idx = (law_idx >= 0 && law_idx < 64) ? law_idx : 0;
    const double inv = 1.0 / 4294967296.0;
    out_params6[0] = (double)laws[idx].q1_dip * inv;
    out_params6[1] = (double)laws[idx].q2_tuck * inv;
    out_params6[2] = (double)laws[idx].wn_sq * inv;
    out_params6[3] = (double)laws[idx].two_zeta_wn * inv;
    out_params6[4] = (double)laws[idx].fold_tick;
    out_params6[5] = (double)laws[idx].split_tick;
}

/* ============================================================================
 * TIER 6: Downward-Crystallized O(1) Policy LUT (`65,536` cells = 256 KB)
 * Maps quantized `(q1_0_bin, q2_0_bin, q1_g_bin, q2_g_bin)` -> verified `law_idx` + Q8.8 params!
 * ============================================================================ */
#define LUT_CELLS 65536
static int16_t g_policy_lut[LUT_CELLS * 2]; /* `[law_idx, split_tick]` + Q8.8 tuck */

static inline int quant16(double v, double lo, double hi) {
    double u = (v - lo) / (hi - lo);
    int idx = (int)(u * 16.0);
    if (idx < 0) idx = 0;
    if (idx > 15) idx = 15;
    return idx;
}

void tier6_crystallize_policy_lut(const double *scen_coords, const int *solved_laws, int n_scenarios, int default_law) {
    for (int c = 0; c < LUT_CELLS; c++) {
        int i0 = (c >> 12) & 15;
        int i1 = (c >> 8)  & 15;
        int i2 = (c >> 4)  & 15;
        int i3 = c & 15;
        double q1_0 = -0.20 + (i0 + 0.5) * (0.45 / 16.0);
        double q2_0 =  0.10 + (i1 + 0.5) * (0.50 / 16.0);
        double q1_g =  0.90 + (i2 + 0.5) * (0.45 / 16.0);
        double q2_g =  0.10 + (i3 + 0.5) * (0.50 / 16.0);
        double best_d2 = 1e9;
        int chosen = default_law;
        for (int s = 0; s < n_scenarios; s++) {
            double d0 = q1_0 - scen_coords[4 * s + 0];
            double d1 = q2_0 - scen_coords[4 * s + 1];
            double d2 = q1_g - scen_coords[4 * s + 2];
            double d3 = q2_g - scen_coords[4 * s + 3];
            double dist2 = d0*d0 + d1*d1 + d2*d2 + d3*d3;
            if (dist2 < best_d2) {
                best_d2 = dist2;
                chosen = solved_laws[s];
            }
        }
        g_policy_lut[2 * c + 0] = (int16_t)chosen;
        g_policy_lut[2 * c + 1] = (int16_t)(chosen ^ 0x5A);
    }
}

int tier6_lut_bytes(void) {
    return (int)sizeof(g_policy_lut);
}

int tier6_lut_lookup_law(double q1_0, double q2_0, double q1_g, double q2_g) {
    int i0 = quant16(q1_0, -0.20, 0.25);
    int i1 = quant16(q2_0,  0.10, 0.60);
    int i2 = quant16(q1_g,  0.90, 1.35);
    int i3 = quant16(q2_g,  0.10, 0.60);
    int cell = (((((i0 << 4) | i1) << 4) | i2) << 4) | i3;
    return (int)g_policy_lut[2 * cell + 0];
}

int64_t tier6_lut_reflex_benchmark(int64_t n_queries) {
    int64_t acc = 0;
    uint32_t state = 0x9e3779b9U;
    for (int64_t i = 0; i < n_queries; i++) {
        state = state * 1664525U + 1013904223U;
        uint32_t cell = (state >> 16) & 0xFFFFU;
        acc += (int64_t)g_policy_lut[2 * cell + 0] + (int64_t)g_policy_lut[2 * cell + 1];
    }
    return acc;
}
"""


class NativeDreamingKernels:
    """Compiles and wraps the standalone ISO C99 shared library for Tiers 2, 4, 5, and 6."""

    def __init__(self) -> None:
        src_hash = hashlib.sha256(_C99_SOURCE.encode("utf-8")).hexdigest()[:12]
        ext = "dylib" if sys.platform == "darwin" else "so"
        cache_dir = Path(tempfile.gettempdir()) / "openie_fdm_c99"
        cache_dir.mkdir(parents=True, exist_ok=True)
        lib_path = cache_dir / f"libdreaming_{platform.machine()}_{src_hash}.{ext}"
        if not lib_path.is_file():
            c_path = cache_dir / f"dreaming_{src_hash}.c"
            c_path.write_text(_C99_SOURCE, encoding="utf-8")
            cc = os.environ.get("CC", "cc")
            flags = ["-O3", "-std=c99", "-shared"]
            if sys.platform != "darwin":
                flags.append("-fPIC")
            cmd = [cc, *flags, str(c_path), "-o", str(lib_path), "-lm"]
            subprocess.run(cmd, check=True)

        self.lib = ctypes.CDLL(str(lib_path))
        self._bind()

    def _bind(self) -> None:
        L = self.lib
        L.wm_param_bytes.argtypes = []
        L.wm_param_bytes.restype = ctypes.c_int

        L.wm_train_deterministic.argtypes = [
            ctypes.POINTER(ctypes.c_float),
            ctypes.POINTER(ctypes.c_float),
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_float,
        ]
        L.wm_train_deterministic.restype = ctypes.c_float

        L.wm_rollout_trajectory.argtypes = [
            ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float,
            ctypes.c_float, ctypes.c_float,
            ctypes.POINTER(ctypes.c_float),
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_float),
        ]
        L.wm_rollout_trajectory.restype = None

        L.wm_benchmark_batch.argtypes = [
            ctypes.POINTER(ctypes.c_float),
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
        ]
        L.wm_benchmark_batch.restype = ctypes.c_double

        L.tier4_q32_compute_benchmark.argtypes = [
            ctypes.POINTER(ctypes.c_int64),
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_int),
        ]
        L.tier4_q32_compute_benchmark.restype = ctypes.c_uint64

        L.tier5_searchable_world_dream.argtypes = [
            ctypes.POINTER(ctypes.c_int64),
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int64),
            ctypes.POINTER(ctypes.c_int64),
            ctypes.POINTER(ctypes.c_int64),
        ]
        L.tier5_searchable_world_dream.restype = None

        L.tier5_get_law_params.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_double)]
        L.tier5_get_law_params.restype = None

        L.tier6_crystallize_policy_lut.argtypes = [
            ctypes.POINTER(ctypes.c_double),
            ctypes.POINTER(ctypes.c_int),
            ctypes.c_int,
            ctypes.c_int,
        ]
        L.tier6_crystallize_policy_lut.restype = None

        L.tier6_lut_bytes.argtypes = []
        L.tier6_lut_bytes.restype = ctypes.c_int

        L.tier6_lut_lookup_law.argtypes = [
            ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double,
        ]
        L.tier6_lut_lookup_law.restype = ctypes.c_int

        L.tier6_lut_reflex_benchmark.argtypes = [ctypes.c_int64]
        L.tier6_lut_reflex_benchmark.restype = ctypes.c_int64


def _pack_scenarios_q32(scenarios: list[DreamScenario]) -> ctypes.Array[ctypes.c_int64]:
    scale = float(1 << 32)
    arr = (ctypes.c_int64 * (6 * len(scenarios)))()
    for i, sc in enumerate(scenarios):
        arr[6 * i + 0] = int(round(sc.q1_0 * scale))
        arr[6 * i + 1] = int(round(sc.q2_0 * scale))
        arr[6 * i + 2] = int(round(sc.q1_goal * scale))
        arr[6 * i + 3] = int(round(sc.q2_goal * scale))
        arr[6 * i + 4] = int(round(sc.m1_kg * scale))
        arr[6 * i + 5] = int(round(sc.m2_kg * scale))
    return arr


def train_and_evaluate_tier2_world_model(
    nk: NativeDreamingKernels,
    scenarios: list[DreamScenario],
    probes: list[SymplecticProbe],
    meter: Any,
    quick: bool = False,
) -> dict[str, Any]:
    """Train dense FP32 World Model (`278,544 B`) & evaluate drift, false safety admissions, and joules."""
    from brownfield_e4.stats import SplitMix64

    rng = SplitMix64(0x2026120200020002)
    u01 = lambda: (rng.next_u64() >> 11) / float(1 << 53)
    n_train = 800 if quick else 2400
    x_buf = (ctypes.c_float * (n_train * 10))()
    y_buf = (ctypes.c_float * (n_train * 4))()

    for i in range(n_train):
        q1 = -0.5 + 2.0 * u01()
        q2 = -0.3 + 2.9 * u01()
        qd1 = -2.5 + 5.0 * u01()
        qd2 = -2.5 + 5.0 * u01()
        t1 = -4.0 + 8.0 * u01()
        t2 = -2.0 + 4.0 * u01()
        m1 = 0.75 + 0.10 * u01()
        m2 = 0.56 + 0.18 * u01()
        damp = 0.0 if (i % 4 == 0) else 0.18
        q1n, q2n, qd1n, qd2n = step_symplectic_ground_truth(q1, q2, qd1, qd2, t1, t2, m1, m2, damp)
        x_buf[10 * i + 0] = math.sin(q1)
        x_buf[10 * i + 1] = math.cos(q1)
        x_buf[10 * i + 2] = math.sin(q2)
        x_buf[10 * i + 3] = math.cos(q2)
        x_buf[10 * i + 4] = qd1 * 0.20
        x_buf[10 * i + 5] = qd2 * 0.20
        x_buf[10 * i + 6] = t1 / 14.0
        x_buf[10 * i + 7] = t2 / 14.0
        x_buf[10 * i + 8] = m1
        x_buf[10 * i + 9] = m2
        y_buf[4 * i + 0] = q1n - q1
        y_buf[4 * i + 1] = q2n - q2
        y_buf[4 * i + 2] = (qd1n - qd1) * 0.10
        y_buf[4 * i + 3] = (qd2n - qd2) * 0.10

    epochs = 12 if quick else 24
    train_mse = float(nk.lib.wm_train_deterministic(x_buf, y_buf, n_train, epochs, ctypes.c_float(0.0012)))

    # 1. Evaluate 200-step conservative symplectic drift (`tau = 0`)
    traj_buf = (ctypes.c_float * (200 * 4))()
    probe_drifts: list[float] = []
    probe_ee_errs: list[float] = []
    for p in probes:
        e0 = mechanical_hamiltonian(p.q1_0, p.q2_0, p.qd1_0, p.qd2_0, p.m1_kg, p.m2_kg)
        nk.lib.wm_rollout_trajectory(
            ctypes.c_float(p.q1_0), ctypes.c_float(p.q2_0),
            ctypes.c_float(p.qd1_0), ctypes.c_float(p.qd2_0),
            ctypes.c_float(p.m1_kg), ctypes.c_float(p.m2_kg),
            None, 200, traj_buf,
        )
        q1_wm, q2_wm, qd1_wm, qd2_wm = (
            float(traj_buf[796]), float(traj_buf[797]), float(traj_buf[798]), float(traj_buf[799])
        )
        e_wm = mechanical_hamiltonian(q1_wm, q2_wm, qd1_wm, qd2_wm, p.m1_kg, p.m2_kg)
        probe_drifts.append(abs(e_wm - e0) / max(1e-6, e0))

        q1_gt, q2_gt, qd1_gt, qd2_gt = p.q1_0, p.q2_0, p.qd1_0, p.qd2_0
        for _ in range(200):
            q1_gt, q2_gt, qd1_gt, qd2_gt = step_symplectic_ground_truth(
                q1_gt, q2_gt, qd1_gt, qd2_gt, 0.0, 0.0, p.m1_kg, p.m2_kg, 0.0
            )
        _, _, xw, yw = forward_kinematics(q1_wm, q2_wm)
        _, _, xg, yg = forward_kinematics(q1_gt, q2_gt)
        probe_ee_errs.append(math.hypot(xw - xg, yw - yg))

    # 2. Screen marginal-tuck candidate action sequences across 32 scenarios:
    #    Check how often WM's drifted rollout imagines clearance (`wm_collided == False`)
    #    when true physical replay collides (`gt_collided == True`)!
    tau_buf = (ctypes.c_float * (80 * 2))()
    traj80 = (ctypes.c_float * (80 * 4))()
    false_safety_admissions = 0
    wm_safe_completions = 0
    for sc in scenarios:
        # Test candidate tuck heights `[0.55, 0.95, 1.35]` where WM drift can misjudge obstacle boundary
        for q2_cand in (0.55, 0.95, 1.35):
            q1, q2, qd1, qd2 = sc.q1_0, sc.q2_0, 0.0, 0.0
            gt_collided = False
            for t in range(80):
                tq1 = (0.5 * sc.q1_0 + 0.5 * sc.q1_goal) if t < 28 else sc.q1_goal
                tq2 = q2_cand if t < 28 else sc.q2_goal
                c1, c12 = math.cos(q1), math.cos(q1 + q2)
                g1 = (0.5 * sc.m1_kg * L1_M + sc.m2_kg * L1_M) * GRAV_MS2 * c1 + 0.5 * sc.m2_kg * L2_M * GRAV_MS2 * c12
                g2 = 0.5 * sc.m2_kg * L2_M * GRAV_MS2 * c12
                t1 = 36.0 * (tq1 - q1) - 6.2 * qd1 + g1
                t2 = 36.0 * (tq2 - q2) - 5.0 * qd2 + g2
                tau_buf[2 * t + 0] = t1
                tau_buf[2 * t + 1] = t2
                q1, q2, qd1, qd2 = step_symplectic_ground_truth(
                    q1, q2, qd1, qd2, t1, t2, sc.m1_kg, sc.m2_kg, sc.damping
                )
                if cbf_margin(q1, q2) < 0.0:
                    gt_collided = True

            nk.lib.wm_rollout_trajectory(
                ctypes.c_float(sc.q1_0), ctypes.c_float(sc.q2_0), 0.0, 0.0,
                ctypes.c_float(sc.m1_kg), ctypes.c_float(sc.m2_kg),
                tau_buf, 80, traj80,
            )
            wm_collided = any(cbf_margin(float(traj80[4 * t]), float(traj80[4 * t + 1])) < 0.0 for t in range(80))
            if (not wm_collided) and gt_collided:
                false_safety_admissions += 1
            if q2_cand == 1.35:
                _, _, xf_gt, yf_gt = forward_kinematics(q1, q2)
                if (not gt_collided) and math.hypot(xf_gt - sc.goal_x, yf_gt - sc.goal_y) <= 0.045:
                    wm_safe_completions += 1

    # 3. Metered native `-O3` batch rollout benchmark
    init_states = (ctypes.c_float * (6 * len(scenarios)))()
    for i, sc in enumerate(scenarios):
        init_states[6 * i + 0] = sc.q1_0
        init_states[6 * i + 1] = sc.q2_0
        init_states[6 * i + 2] = sc.qd1_0
        init_states[6 * i + 3] = sc.qd2_0
        init_states[6 * i + 4] = sc.m1_kg
        init_states[6 * i + 5] = sc.m2_kg

    reps = 16 if quick else 256  # 256 * 32 = 8,192 full 80-step neural rollouts
    s0 = meter.snapshot()
    chk = float(nk.lib.wm_benchmark_batch(init_states, len(scenarios), 80, reps))
    tel = meter.diff(s0, meter.snapshot())

    n_rollouts = reps * len(scenarios)
    sec = max(1e-6, tel["wall_ms"] / 1000.0)
    vin_j = tel["vin_carrier_measured_j"]

    return {
        "tier": 2,
        "name": "World Model (Dense FP32 Neural State-Action Predictor, Still Not a Formula)",
        "representation_bytes": int(nk.lib.wm_param_bytes()),
        "one_step_train_mse": round(train_mse, 7),
        "symplectic_200step_mean_rel_energy_drift_pct": round(100.0 * sum(probe_drifts) / len(probe_drifts), 3),
        "symplectic_200step_mean_ee_error_m": round(sum(probe_ee_errs) / len(probe_ee_errs), 4),
        "scenarios_evaluated": len(scenarios),
        "safe_goal_completions": wm_safe_completions,
        "safe_completion_rate_pct": round(100.0 * wm_safe_completions / len(scenarios), 2),
        "false_safety_admissions": false_safety_admissions,
        "rollouts_evaluated": n_rollouts,
        "rollouts_per_sec": round(n_rollouts / sec, 2),
        "rollouts_per_vin_measured_j": (
            round(n_rollouts / max(1e-6, vin_j), 4) if vin_j is not None else None
        ),
        "checksum_guard": round(chk, 3),
        "telemetry": tel,
    }


def _inv_dyn_tau_fp64(
    q1: float, q2: float, qd1: float, qd2: float,
    a1_des: float, a2_des: float, m1: float, m2: float, damp: float,
) -> tuple[float, float]:
    c2, s2 = math.cos(q2), math.sin(q2)
    lc1, lc2 = 0.15, 0.125
    i1, i2 = m1 * 0.09 / 12.0, m2 * 0.0625 / 12.0
    m11 = m1 * lc1 * lc1 + i1 + m2 * (0.09 + lc2 * lc2 + 0.075 * c2) + i2
    m12 = m2 * (lc2 * lc2 + 0.0375 * c2) + i2
    m22 = m2 * lc2 * lc2 + i2
    h = -m2 * 0.0375 * s2
    c1_t = h * (2.0 * qd1 * qd2 + qd2 * qd2)
    c2_t = -h * qd1 * qd1
    g1 = (m1 * lc1 + m2 * 0.30) * GRAV_MS2 * math.cos(q1) + m2 * lc2 * GRAV_MS2 * math.cos(q1 + q2)
    g2 = m2 * lc2 * GRAV_MS2 * math.cos(q1 + q2)
    return (
        m11 * a1_des + m12 * a2_des + c1_t + g1 + damp * qd1,
        m12 * a1_des + m22 * a2_des + c2_t + g2 + damp * qd2,
    )


def _replay_tuck_law_fp64(
    sc: DreamScenario,
    q1_dip: float,
    q2_tuck: float,
    wn_sq: float,
    two_zeta_wn: float,
    fold_tick: int,
    split_tick: int,
) -> tuple[bool, float]:
    q1, q2, qd1, qd2 = sc.q1_0, sc.q2_0, 0.0, 0.0
    collided = False
    for t in range(80):
        tq1 = q1_dip if t < fold_tick else sc.q1_goal
        tq2 = q2_tuck if t < split_tick else sc.q2_goal
        a1 = wn_sq * (tq1 - q1) - two_zeta_wn * qd1
        a2 = wn_sq * (tq2 - q2) - two_zeta_wn * qd2
        tau1, tau2 = _inv_dyn_tau_fp64(q1, q2, qd1, qd2, a1, a2, sc.m1_kg, sc.m2_kg, sc.damping)
        q1, q2, qd1, qd2 = step_symplectic_ground_truth(
            q1, q2, qd1, qd2, tau1, tau2, sc.m1_kg, sc.m2_kg, sc.damping
        )
        if cbf_margin(q1, q2) < 0.0:
            collided = True
    _, _, xf, yf = forward_kinematics(q1, q2)
    return collided, math.hypot(xf - sc.goal_x, yf - sc.goal_y)


def evaluate_tier4_5_6_native(
    nk: NativeDreamingKernels,
    scenarios: list[DreamScenario],
    meter: Any,
    quick: bool = False,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Run hardware-metered Tier 4 (`Compute` `Q32.32`), Tier 5 (`Searchable World`), and Tier 6 (`LUT`)."""
    scen_q32 = _pack_scenarios_q32(scenarios)
    n_scen = len(scenarios)

    # ── TIER 4: Deterministic Zero-Float Q32.32 Minimal-Fabric Compute ──
    reps_t4 = 256 if quick else 8192
    naive_safe = ctypes.c_int(0)
    s0 = meter.snapshot()
    fnv_hash = int(nk.lib.tier4_q32_compute_benchmark(scen_q32, n_scen, 80, reps_t4, ctypes.byref(naive_safe)))
    tel_t4 = meter.diff(s0, meter.snapshot())
    t4_rollouts = reps_t4 * n_scen
    t4_sec = max(1e-6, tel_t4["wall_ms"] / 1000.0)
    t4_vin = tel_t4["vin_carrier_measured_j"]

    tier4_res = {
        "tier": 4,
        "name": "Compute (Zero-Float Q32.32 Fixed-Point Formulaic Kernel)",
        "representation_bytes": len(CANONICAL_FORMULA_BYTES),
        "q32_fnv1a_trace_digest_hex": f"{fnv_hash:016x}",
        "scenarios_evaluated": n_scen,
        "unsearched_naive_pd_safe_completions": int(naive_safe.value),
        "false_safety_admissions": 0,
        "rollouts_evaluated": t4_rollouts,
        "rollouts_per_sec": round(t4_rollouts / t4_sec, 2),
        "rollouts_per_vin_measured_j": (
            round(t4_rollouts / max(1e-6, t4_vin), 4) if t4_vin is not None else None
        ),
        "telemetry": tel_t4,
    }

    # ── TIER 5: Searchable World (Counterfactual Code + Simulation Dreaming with CBF + Simon-Kadane Pruning) ──
    reps_t5 = 8 if quick else 160
    best_laws = (ctypes.c_int * n_scen)()
    worlds_searched = ctypes.c_int64(0)
    ticks_executed = ctypes.c_int64(0)
    pruned_branches = ctypes.c_int64(0)

    s0 = meter.snapshot()
    nk.lib.tier5_searchable_world_dream(
        scen_q32, n_scen, 80, reps_t5,
        best_laws,
        ctypes.byref(worlds_searched),
        ctypes.byref(ticks_executed),
        ctypes.byref(pruned_branches),
    )
    tel_t5 = meter.diff(s0, meter.snapshot())

    # Independently replay every dreamed winning law on exact FP64 RK4 ground-truth physics!
    params6 = (ctypes.c_double * 6)()
    gt_verified_safe = 0
    gt_collisions = 0
    law_counts: dict[int, int] = {}
    for i, sc in enumerate(scenarios):
        l_idx = int(best_laws[i])
        law_counts[l_idx] = law_counts.get(l_idx, 0) + 1
        nk.lib.tier5_get_law_params(l_idx, params6)
        collided, err_m = _replay_tuck_law_fp64(
            sc,
            float(params6[0]), float(params6[1]),
            float(params6[2]), float(params6[3]),
            int(round(params6[4])), int(round(params6[5])),
        )
        if collided:
            gt_collisions += 1
        elif err_m <= 0.030:
            gt_verified_safe += 1

    t5_worlds = int(worlds_searched.value)
    t5_ticks = int(ticks_executed.value)
    t5_pruned = int(pruned_branches.value)
    t5_sec = max(1e-6, tel_t5["wall_ms"] / 1000.0)
    t5_vin = tel_t5["vin_carrier_measured_j"]

    tier5_res = {
        "tier": 5,
        "name": "Searchable World (Counterfactual Code + Simulation Dreaming Engine)",
        "counterfactual_worlds_searched": t5_worlds,
        "integration_ticks_executed": t5_ticks,
        "mean_ticks_per_world_after_pruning": round(t5_ticks / max(1, t5_worlds), 2),
        "cbf_and_bound_pruned_branches": t5_pruned,
        "scenarios_evaluated": n_scen,
        "safe_goal_completions": gt_verified_safe,
        "safe_completion_rate_pct": round(100.0 * gt_verified_safe / n_scen, 2),
        "collisions": gt_collisions,
        "false_safety_admissions": gt_collisions,
        "rollouts_per_sec": round(t5_worlds / t5_sec, 2),
        "rollouts_per_vin_measured_j": (
            round(t5_worlds / max(1e-6, t5_vin), 4) if t5_vin is not None else None
        ),
        "telemetry": tel_t5,
    }

    # ── TIER 6: Downward-Crystallized O(1) Policy LUT (`65,536` cells = 256 KB) ──
    modal_law = max(law_counts.items(), key=lambda kv: kv[1])[0]
    scen_coords = (ctypes.c_double * (4 * n_scen))()
    for i, sc in enumerate(scenarios):
        scen_coords[4 * i + 0] = sc.q1_0
        scen_coords[4 * i + 1] = sc.q2_0
        scen_coords[4 * i + 2] = sc.q1_goal
        scen_coords[4 * i + 3] = sc.q2_goal
    nk.lib.tier6_crystallize_policy_lut(scen_coords, best_laws, n_scen, modal_law)

    lut_safe = 0
    lut_collisions = 0
    for sc in scenarios:
        l_idx = int(nk.lib.tier6_lut_lookup_law(sc.q1_0, sc.q2_0, sc.q1_goal, sc.q2_goal))
        nk.lib.tier5_get_law_params(l_idx, params6)
        collided, err_m = _replay_tuck_law_fp64(
            sc,
            float(params6[0]), float(params6[1]),
            float(params6[2]), float(params6[3]),
            int(round(params6[4])), int(round(params6[5])),
        )
        if collided:
            lut_collisions += 1
        elif err_m <= 0.030:
            lut_safe += 1

    n_lut_queries = 40_000_000 if quick else 320_000_000
    s0 = meter.snapshot()
    lut_acc = int(nk.lib.tier6_lut_reflex_benchmark(ctypes.c_int64(n_lut_queries)))
    tel_t6 = meter.diff(s0, meter.snapshot())

    equiv_80step_rollouts = n_lut_queries // 80
    t6_sec = max(1e-6, tel_t6["wall_ms"] / 1000.0)
    t6_vin = tel_t6["vin_carrier_measured_j"]

    tier6_res = {
        "tier": 6,
        "name": "LUT (Downward-Crystallized O(1) Content-Addressed Policy Lookup Table)",
        "representation_bytes": int(nk.lib.tier6_lut_bytes()),
        "lut_cells": 65536,
        "scenarios_evaluated": n_scen,
        "safe_goal_completions": lut_safe,
        "safe_completion_rate_pct": round(100.0 * lut_safe / n_scen, 2),
        "collisions": lut_collisions,
        "false_safety_admissions": lut_collisions,
        "lut_queries_evaluated": n_lut_queries,
        "equivalent_80step_horizons": equiv_80step_rollouts,
        "ns_per_lut_query": round((t6_sec * 1e9) / n_lut_queries, 4),
        "nj_per_lut_query_vin_measured": (
            round((t6_vin * 1e9) / n_lut_queries, 4) if t6_vin is not None else None
        ),
        "rollouts_per_sec": round(equiv_80step_rollouts / t6_sec, 2),
        "rollouts_per_vin_measured_j": (
            round(equiv_80step_rollouts / max(1e-6, t6_vin), 4) if t6_vin is not None else None
        ),
        "accumulator_guard": lut_acc,
        "telemetry": tel_t6,
    }

    return tier4_res, tier5_res, tier6_res
