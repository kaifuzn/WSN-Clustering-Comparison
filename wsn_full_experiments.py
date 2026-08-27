#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
WSN clustering experiments for a journal manuscript
===================================================

Сравниваем три метода выбора кластерных голов (Cluster Heads, CH):
1) LEACH (классический вероятностный выбор CH),
2) K-Means (кластеризация координат + реальный узел, ближайший к центроиду),
3) Fuzzy C-Means / FCM (нечёткая кластеризация + реальный узел, ближайший к центру).

Код реализует:
- first-order radio energy model;
- сценарии S0-S6 из каркаса статьи;
- общие топологии и парные seeds для честного сравнения алгоритмов;
- Monte-Carlo повторы;
- FND / HND / LND;
- total/mean residual energy, delivered packets, energy per delivered packet;
- равномерность CH: Jain fairness index, CV, Gini;
- cluster-size CV и среднее расстояние node->CH;
- Friedman + pairwise Wilcoxon + Holm correction + rank-biserial effect size;
- bootstrap 95% CI;
- CSV/NPZ выгрузки;
- publication-ready PNG/PDF figures;
- автоматический Markdown-отчёт с текстовыми комментариями на русском.

ВАЖНО ДЛЯ СТАТЬИ
-----------------
Это controlled benchmark. Стандартные K-Means/FCM здесь НЕ являются energy-aware:
они используют геометрию и выбирают физический узел, ближайший к центроиду.
Поэтому в статической сети один и тот же узел может оставаться CH до исчерпания
энергии. Это не ошибка кода, а характеристика выбранного baseline.

Control/setup overhead по умолчанию не учитывается, потому что корректное
сопоставление distributed LEACH и centralized K-Means/FCM требует отдельной
модели служебного обмена. Это следует явно указать в Limitations статьи.

Примеры запуска
---------------
# Полный эксперимент статьи (по умолчанию 30 повторов):
python wsn_full_experiments.py --preset paper --output results/reproduced --jobs 4

# Быстрая проверка всей логики:
python wsn_full_experiments.py --preset smoke --scenarios S0 --replications 1 \
    --max-rounds 50 --output results/generated/smoke

# Только sensitivity по плотности и расположению BS:
python wsn_full_experiments.py --preset paper --scenarios S1 S4 --jobs 4

Зависимости:
    numpy, pandas, matplotlib, scipy, scikit-learn
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import time
import warnings
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats
from scipy.stats import rankdata
from sklearn.cluster import KMeans


# -----------------------------------------------------------------------------
# 1. Конфигурация
# -----------------------------------------------------------------------------

ALGORITHMS = ("LEACH", "K-Means", "FCM")


@dataclass(frozen=True)
class RadioModel:
    """First-order radio model, values in SI units."""

    e_elec: float = 50e-9       # J/bit
    eps_fs: float = 10e-12      # J/bit/m^2
    eps_mp: float = 0.0013e-12  # J/bit/m^4
    e_da: float = 5e-9          # J/bit/signal

    @property
    def d0(self) -> float:
        return math.sqrt(self.eps_fs / self.eps_mp)

    def tx(self, bits: int, distance: np.ndarray | float) -> np.ndarray | float:
        d = np.asarray(distance, dtype=float)
        amp = np.where(
            d < self.d0,
            self.eps_fs * np.square(d),
            self.eps_mp * np.power(d, 4),
        )
        result = bits * (self.e_elec + amp)
        return float(result) if result.ndim == 0 else result

    def rx(self, bits: int) -> float:
        return bits * self.e_elec

    def aggregate(self, bits: int, packets: int = 1) -> float:
        return bits * self.e_da * packets


@dataclass(frozen=True)
class SimulationConfig:
    # Baseline из рукописи
    n_nodes: int = 100
    area_side_m: float = 100.0
    initial_energy_j: float = 0.5
    p_ch: float = 0.05
    bs_x: float = 50.0
    bs_y: float = 150.0
    data_packet_bits: int = 4000
    control_packet_bits: int = 200
    max_rounds: int = 5000

    # Monte-Carlo / algorithm settings
    replications: int = 30
    base_seed: int = 20260825
    kmeans_n_init: int = 10
    fcm_m: float = 2.0
    fcm_max_iter: int = 150
    fcm_tol: float = 1e-5

    # Bootstrap CI
    bootstrap_resamples: int = 2000

    # Служебный overhead отключён в controlled baseline
    model_control_overhead: bool = False

    @property
    def bs(self) -> np.ndarray:
        return np.array([self.bs_x, self.bs_y], dtype=float)

    @property
    def k_clusters(self) -> int:
        return max(1, int(round(self.p_ch * self.n_nodes)))


@dataclass(frozen=True)
class ExperimentCase:
    scenario: str
    level: str
    factor_name: str
    factor_numeric: Optional[float]
    config: SimulationConfig


# -----------------------------------------------------------------------------
# 2. Воспроизводимые seeds и сценарии S0-S6
# -----------------------------------------------------------------------------


def stable_seed(*parts: object, modulus: int = 2**32 - 1) -> int:
    """Stable cross-platform seed: Python hash() intentionally not used."""
    raw = "|".join(map(str, parts)).encode("utf-8")
    digest = hashlib.sha256(raw).digest()
    return int.from_bytes(digest[:8], "little") % modulus


def build_cases(base: SimulationConfig, scenarios: Sequence[str]) -> List[ExperimentCase]:
    cases: List[ExperimentCase] = []

    def add(scenario: str, level: str, factor: str, numeric: Optional[float], cfg: SimulationConfig):
        if scenario in scenarios:
            cases.append(ExperimentCase(scenario, level, factor, numeric, cfg))

    # S0 Baseline
    add("S0", "baseline", "Baseline", None, base)

    # S1 Density: N = 50,100,200,500; area fixed 100x100
    for n in (50, 100, 200, 500):
        cfg = replace(base, n_nodes=n)
        add("S1", f"N={n}", "Number of nodes", float(n), cfg)

    # S2 Area: density changes, N=100, BS follows relative outside rule
    for side in (50.0, 100.0, 200.0, 300.0):
        cfg = replace(base, area_side_m=side, bs_x=side / 2, bs_y=1.5 * side)
        add("S2", f"{int(side)}x{int(side)} m", "Area side (m)", side, cfg)

    # S3 CH fraction
    for p in (0.03, 0.05, 0.07, 0.10):
        cfg = replace(base, p_ch=p)
        add("S3", f"p={p:.2f}", "CH fraction p", p, cfg)

    # S4 BS location
    side = base.area_side_m
    bs_locations = {
        "center": (side / 2, side / 2),
        "edge": (side / 2, side),
        "outside": (side / 2, 1.5 * side),
    }
    for name, (x, y) in bs_locations.items():
        cfg = replace(base, bs_x=x, bs_y=y)
        add("S4", name, "BS location", None, cfg)

    # S5 Initial energy
    for e0 in (0.25, 0.5, 1.0):
        cfg = replace(base, initial_energy_j=e0)
        add("S5", f"E0={e0:g} J", "Initial energy (J)", e0, cfg)

    # S6 Density-preserving scaling.
    # Baseline density = 100 / 100^2 = 0.01 nodes/m².
    density = base.n_nodes / (base.area_side_m**2)
    for n in (50, 100, 200, 400):
        side = math.sqrt(n / density)
        cfg = replace(
            base,
            n_nodes=n,
            area_side_m=side,
            bs_x=side / 2,
            bs_y=1.5 * side,
        )
        add("S6", f"N={n}; side={side:.1f}m", "N at constant density", float(n), cfg)

    return cases


# -----------------------------------------------------------------------------
# 3. Кластеризация
# -----------------------------------------------------------------------------


def pairwise_distance(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Euclidean distance matrix: shape (len(a), len(b))."""
    return np.linalg.norm(a[:, None, :] - b[None, :, :], axis=2)


def select_leach(
    positions: np.ndarray,
    alive: np.ndarray,
    round_index: int,
    p: float,
    last_ch_round: np.ndarray,
    rng: np.random.Generator,
) -> Tuple[np.ndarray, np.ndarray]:
    """Classical LEACH threshold with a robust one-CH fallback."""
    alive_idx = np.flatnonzero(alive)
    n_alive = len(alive_idx)
    labels_global = np.full(len(alive), -1, dtype=int)
    if n_alive == 0:
        return labels_global, np.array([], dtype=int)

    epoch = max(1, int(round(1.0 / p)))
    r0 = round_index - 1  # zero-based for threshold formula
    since = r0 - last_ch_round[alive_idx]
    eligible_mask = since >= epoch
    eligible = alive_idx[eligible_mask]
    if len(eligible) == 0:
        eligible = alive_idx

    denom = 1.0 - p * (r0 % epoch)
    threshold = min(1.0, p / max(denom, 1e-12))
    chosen = eligible[rng.random(len(eligible)) < threshold]

    # In a finite network it is possible that nobody passes the threshold.
    # A round without any CH cannot deliver data, so we use a documented fallback.
    if len(chosen) == 0:
        chosen = np.array([rng.choice(alive_idx)], dtype=int)

    last_ch_round[chosen] = r0

    d = pairwise_distance(positions[alive_idx], positions[chosen])
    local_labels = np.argmin(d, axis=1)
    labels_global[alive_idx] = local_labels
    return labels_global, chosen


def select_kmeans(
    positions: np.ndarray,
    alive: np.ndarray,
    k_target: int,
    seed: int,
    n_init: int,
) -> Tuple[np.ndarray, np.ndarray]:
    """K-Means geometry + nearest real node to each centroid as CH."""
    alive_idx = np.flatnonzero(alive)
    labels_global = np.full(len(alive), -1, dtype=int)
    if len(alive_idx) == 0:
        return labels_global, np.array([], dtype=int)

    k = min(k_target, len(alive_idx))
    x = positions[alive_idx]
    km = KMeans(n_clusters=k, n_init=n_init, random_state=seed)
    local_labels = km.fit_predict(x)
    centers = km.cluster_centers_

    heads: List[int] = []
    for c in range(k):
        members_local = np.flatnonzero(local_labels == c)
        if len(members_local) == 0:
            continue
        distances = np.linalg.norm(x[members_local] - centers[c], axis=1)
        heads.append(int(alive_idx[members_local[np.argmin(distances)]]))

    heads_arr = np.array(heads, dtype=int)
    labels_global[alive_idx] = local_labels
    return labels_global, heads_arr


def fuzzy_c_means(
    x: np.ndarray,
    k: int,
    m: float,
    max_iter: int,
    tol: float,
    seed: int,
) -> Tuple[np.ndarray, np.ndarray, int]:
    """
    Standard Fuzzy C-Means implementation.

    Returns:
        centers: (k, features)
        U: memberships (k, n_samples), columns sum to 1
        iterations
    """
    if m <= 1.0:
        raise ValueError("FCM fuzziness m must be > 1")
    rng = np.random.default_rng(seed)
    n = len(x)
    U = rng.random((k, n))
    U /= U.sum(axis=0, keepdims=True)
    exponent = 2.0 / (m - 1.0)

    for iteration in range(1, max_iter + 1):
        U_old = U.copy()
        Um = np.power(U, m)
        denom = Um.sum(axis=1, keepdims=True)
        centers = (Um @ x) / np.maximum(denom, 1e-15)

        dist = pairwise_distance(centers, x)  # (k, n)
        dist = np.maximum(dist, 1e-12)
        inv = np.power(dist, -exponent)
        U = inv / inv.sum(axis=0, keepdims=True)

        if np.max(np.abs(U - U_old)) < tol:
            break

    return centers, U, iteration


def select_fcm(
    positions: np.ndarray,
    alive: np.ndarray,
    k_target: int,
    seed: int,
    m: float,
    max_iter: int,
    tol: float,
) -> Tuple[np.ndarray, np.ndarray, int]:
    """FCM + hard membership for communication + nearest real node as CH."""
    alive_idx = np.flatnonzero(alive)
    labels_global = np.full(len(alive), -1, dtype=int)
    if len(alive_idx) == 0:
        return labels_global, np.array([], dtype=int), 0

    k = min(k_target, len(alive_idx))
    x = positions[alive_idx]
    centers, U, iterations = fuzzy_c_means(x, k, m, max_iter, tol, seed)
    local_labels = np.argmax(U, axis=0)

    # Pick a real node close to each fuzzy center. Avoid duplicate heads.
    used: set[int] = set()
    heads: List[int] = []
    for c in range(k):
        members_local = np.flatnonzero(local_labels == c)
        if len(members_local) == 0:
            # Rare but possible after hardening memberships.
            candidate_order = np.argsort(np.linalg.norm(x - centers[c], axis=1))
        else:
            candidate_order = members_local[np.argsort(
                np.linalg.norm(x[members_local] - centers[c], axis=1)
            )]

        selected_local = None
        for loc in candidate_order:
            g = int(alive_idx[int(loc)])
            if g not in used:
                selected_local = int(loc)
                used.add(g)
                break
        if selected_local is None:
            for loc in range(len(alive_idx)):
                g = int(alive_idx[loc])
                if g not in used:
                    selected_local = loc
                    used.add(g)
                    break
        if selected_local is None:
            continue
        global_head = int(alive_idx[selected_local])
        heads.append(global_head)
        # Guarantee that the selected CH belongs to its own communication cluster.
        local_labels[selected_local] = c

    labels_global[alive_idx] = local_labels
    return labels_global, np.array(heads, dtype=int), iterations


# -----------------------------------------------------------------------------
# 4. Метрики fairness
# -----------------------------------------------------------------------------


def jain_fairness(x: np.ndarray) -> float:
    x = np.asarray(x, dtype=float)
    denom = len(x) * np.sum(np.square(x))
    if denom <= 0:
        return float("nan")
    return float(np.square(np.sum(x)) / denom)


def coefficient_of_variation(x: np.ndarray) -> float:
    x = np.asarray(x, dtype=float)
    mean = np.mean(x)
    if mean == 0:
        return float("nan")
    return float(np.std(x, ddof=0) / mean)


def gini_coefficient(x: np.ndarray) -> float:
    x = np.asarray(x, dtype=float)
    if np.allclose(x, 0):
        return float("nan")
    x = np.sort(np.maximum(x, 0))
    n = len(x)
    index = np.arange(1, n + 1)
    return float((2 * np.sum(index * x) / (n * np.sum(x))) - (n + 1) / n)


# -----------------------------------------------------------------------------
# 5. Один раунд energy model
# -----------------------------------------------------------------------------


def execute_communication_round(
    positions: np.ndarray,
    bs: np.ndarray,
    energy: np.ndarray,
    alive: np.ndarray,
    labels: np.ndarray,
    heads: np.ndarray,
    radio: RadioModel,
    packet_bits: int,
) -> Dict[str, float]:
    """
    Deduct one data round.

    Model:
    - each non-CH alive node sends one L-bit packet to its CH;
    - CH receives successful member packets;
    - CH aggregates received packets + own reading;
    - CH sends one aggregated L-bit packet to BS;
    - if a node cannot afford its required transmission, its energy becomes zero;
    - if CH cannot afford RX+aggregation+BS transmission, that cluster delivers 0
      source readings to BS for that round.
    """
    energy_before = energy.copy()
    packets_delivered = 0
    member_tx_success = 0
    cluster_sizes: List[int] = []
    intra_distances: List[float] = []

    for cluster_id, head in enumerate(heads):
        if not alive[head] or energy[head] <= 0:
            continue

        members = np.flatnonzero(alive & (labels == cluster_id))
        members = members[members != head]
        cluster_sizes.append(int(len(members) + 1))

        successful_members: List[int] = []
        if len(members):
            d_to_head = np.linalg.norm(positions[members] - positions[head], axis=1)
            tx_costs = radio.tx(packet_bits, d_to_head)
            intra_distances.extend(d_to_head.tolist())

            enough = energy[members] >= tx_costs
            if np.any(enough):
                ok_members = members[enough]
                energy[ok_members] -= tx_costs[enough]
                successful_members = ok_members.tolist()
                member_tx_success += len(ok_members)
            # Unsuccessful senders spend their remaining energy and die.
            if np.any(~enough):
                energy[members[~enough]] = 0.0

        n_received = len(successful_members)
        ch_required = (
            n_received * radio.rx(packet_bits)
            + radio.aggregate(packet_bits, n_received + 1)
            + radio.tx(packet_bits, np.linalg.norm(positions[head] - bs))
        )

        if energy[head] >= ch_required:
            energy[head] -= ch_required
            packets_delivered += n_received + 1
        else:
            # The CH expends what remains but cannot complete the BS transmission.
            energy[head] = 0.0

    energy[:] = np.maximum(energy, 0.0)
    alive[:] = energy > 0.0

    consumed = float(np.sum(energy_before - energy))
    if len(cluster_sizes) > 1 and np.mean(cluster_sizes) > 0:
        cluster_size_cv = float(np.std(cluster_sizes) / np.mean(cluster_sizes))
    elif len(cluster_sizes) == 1:
        cluster_size_cv = 0.0
    else:
        cluster_size_cv = float("nan")

    return {
        "energy_consumed_round_j": consumed,
        "packets_delivered_round": float(packets_delivered),
        "member_tx_success_round": float(member_tx_success),
        "cluster_size_cv_round": cluster_size_cv,
        "mean_intra_cluster_distance_m": (
            float(np.mean(intra_distances)) if intra_distances else 0.0
        ),
    }


# -----------------------------------------------------------------------------
# 6. Полная симуляция одного algorithm x topology
# -----------------------------------------------------------------------------


def simulate_network(
    algorithm: str,
    cfg: SimulationConfig,
    positions: np.ndarray,
    radio: RadioModel,
    algorithm_seed: int,
    store_rounds: bool,
    capture_sample: bool,
) -> Tuple[Dict[str, float], List[Dict[str, float]], np.ndarray, Optional[Dict[str, np.ndarray]]]:
    t0 = time.perf_counter()
    rng = np.random.default_rng(algorithm_seed)
    n = cfg.n_nodes
    energy = np.full(n, cfg.initial_energy_j, dtype=float)
    alive = np.ones(n, dtype=bool)
    ch_counts = np.zeros(n, dtype=int)
    last_ch_round = np.full(n, -10**9, dtype=int)

    fnd = hnd = lnd = None
    total_delivered = 0
    total_consumed = 0.0
    total_fcm_iterations = 0
    cluster_cv_values: List[float] = []
    intra_distance_values: List[float] = []
    ch_per_round: List[int] = []
    round_records: List[Dict[str, float]] = []
    sample: Optional[Dict[str, np.ndarray]] = None

    # Cache deterministic geometric clustering while alive mask is unchanged.
    deterministic_cache: Dict[bytes, Tuple[np.ndarray, np.ndarray, int]] = {}

    if store_rounds:
        round_records.append({
            "round": 0,
            "alive_nodes": n,
            "residual_energy_j": float(np.sum(energy)),
            "mean_node_energy_j": float(np.mean(energy)),
            "ch_count": 0,
            "packets_delivered_round": 0,
            "energy_consumed_round_j": 0.0,
            "cluster_size_cv_round": np.nan,
            "mean_intra_cluster_distance_m": np.nan,
        })

    rounds_executed = 0
    for r in range(1, cfg.max_rounds + 1):
        rounds_executed = r
        if not np.any(alive):
            break

        if algorithm == "LEACH":
            labels, heads = select_leach(
                positions, alive, r, cfg.p_ch, last_ch_round, rng
            )
            fcm_iter = 0
        elif algorithm in ("K-Means", "FCM"):
            key = alive.tobytes()
            cached = deterministic_cache.get(key)
            if cached is not None:
                labels, heads, fcm_iter = cached
            else:
                round_seed = stable_seed(algorithm_seed, r, key.hex()[:64])
                if algorithm == "K-Means":
                    labels, heads = select_kmeans(
                        positions, alive, cfg.k_clusters, round_seed, cfg.kmeans_n_init
                    )
                    fcm_iter = 0
                else:
                    labels, heads, fcm_iter = select_fcm(
                        positions,
                        alive,
                        cfg.k_clusters,
                        round_seed,
                        cfg.fcm_m,
                        cfg.fcm_max_iter,
                        cfg.fcm_tol,
                    )
                deterministic_cache[key] = (labels.copy(), heads.copy(), fcm_iter)
        else:
            raise ValueError(f"Unknown algorithm: {algorithm}")

        total_fcm_iterations += fcm_iter
        ch_counts[heads] += 1
        ch_per_round.append(len(heads))

        if capture_sample and sample is None:
            sample = {
                "positions": positions.copy(),
                "labels": labels.copy(),
                "heads": heads.copy(),
                "bs": cfg.bs.copy(),
            }

        round_stat = execute_communication_round(
            positions=positions,
            bs=cfg.bs,
            energy=energy,
            alive=alive,
            labels=labels,
            heads=heads,
            radio=radio,
            packet_bits=cfg.data_packet_bits,
        )
        total_delivered += int(round_stat["packets_delivered_round"])
        total_consumed += float(round_stat["energy_consumed_round_j"])
        if np.isfinite(round_stat["cluster_size_cv_round"]):
            cluster_cv_values.append(float(round_stat["cluster_size_cv_round"]))
        if np.isfinite(round_stat["mean_intra_cluster_distance_m"]):
            intra_distance_values.append(float(round_stat["mean_intra_cluster_distance_m"]))

        alive_count = int(np.sum(alive))
        if fnd is None and alive_count < n:
            fnd = r
        if hnd is None and alive_count <= n / 2:
            hnd = r
        if lnd is None and alive_count == 0:
            lnd = r

        if store_rounds:
            round_records.append({
                "round": r,
                "alive_nodes": alive_count,
                "residual_energy_j": float(np.sum(energy)),
                "mean_node_energy_j": float(np.mean(energy)),
                "ch_count": int(len(heads)),
                "packets_delivered_round": int(round_stat["packets_delivered_round"]),
                "energy_consumed_round_j": float(round_stat["energy_consumed_round_j"]),
                "cluster_size_cv_round": float(round_stat["cluster_size_cv_round"]),
                "mean_intra_cluster_distance_m": float(round_stat["mean_intra_cluster_distance_m"]),
            })

        if alive_count == 0:
            # For baseline curves, pad zeros to max_rounds to avoid survivor bias.
            if store_rounds and r < cfg.max_rounds:
                for rr in range(r + 1, cfg.max_rounds + 1):
                    round_records.append({
                        "round": rr,
                        "alive_nodes": 0,
                        "residual_energy_j": 0.0,
                        "mean_node_energy_j": 0.0,
                        "ch_count": 0,
                        "packets_delivered_round": 0,
                        "energy_consumed_round_j": 0.0,
                        "cluster_size_cv_round": np.nan,
                        "mean_intra_cluster_distance_m": np.nan,
                    })
            break

    runtime = time.perf_counter() - t0
    initial_total_energy = cfg.initial_energy_j * n
    residual = float(np.sum(energy))
    total_consumed_exact = initial_total_energy - residual

    metrics = {
        "rounds_executed": rounds_executed,
        "fnd": float(fnd) if fnd is not None else np.nan,
        "hnd": float(hnd) if hnd is not None else np.nan,
        "lnd": float(lnd) if lnd is not None else np.nan,
        "censored_fnd": int(fnd is None),
        "censored_hnd": int(hnd is None),
        "censored_lnd": int(lnd is None),
        "initial_total_energy_j": initial_total_energy,
        "final_residual_energy_j": residual,
        "total_energy_consumed_j": total_consumed_exact,
        "delivered_packets": int(total_delivered),
        "energy_per_delivered_packet_j": (
            total_consumed_exact / total_delivered if total_delivered > 0 else np.nan
        ),
        "jain_ch_fairness": jain_fairness(ch_counts),
        "ch_cv": coefficient_of_variation(ch_counts),
        "ch_gini": gini_coefficient(ch_counts),
        "mean_ch_per_round": float(np.mean(ch_per_round)) if ch_per_round else 0.0,
        "mean_cluster_size_cv": (
            float(np.mean(cluster_cv_values)) if cluster_cv_values else np.nan
        ),
        "mean_intra_cluster_distance_m": (
            float(np.mean(intra_distance_values)) if intra_distance_values else np.nan
        ),
        "fcm_iterations_total": int(total_fcm_iterations),
        "runtime_s": runtime,
    }
    return metrics, round_records, ch_counts, sample


# -----------------------------------------------------------------------------
# 7. Один Monte-Carlo unit: общая topology для всех algorithms
# -----------------------------------------------------------------------------


def run_unit(task: Tuple[ExperimentCase, int, RadioModel, Sequence[str], bool]) -> Dict[str, object]:
    case, replication, radio, algorithms, store_rounds = task
    cfg = case.config
    topology_seed = stable_seed(cfg.base_seed, case.scenario, case.level, replication, "topology")
    rng = np.random.default_rng(topology_seed)
    positions = rng.uniform(0.0, cfg.area_side_m, size=(cfg.n_nodes, 2))

    results = []
    rounds_all = []
    ch_rows = []
    samples: Dict[str, Dict[str, np.ndarray]] = {}
    seed_rows = []

    for algorithm in algorithms:
        algo_seed = stable_seed(cfg.base_seed, case.scenario, case.level, replication, algorithm)
        capture_sample = case.scenario == "S0" and replication == 0
        metrics, round_records, ch_counts, sample = simulate_network(
            algorithm,
            cfg,
            positions,
            radio,
            algo_seed,
            store_rounds=store_rounds,
            capture_sample=capture_sample,
        )
        row = {
            "scenario": case.scenario,
            "level": case.level,
            "factor_name": case.factor_name,
            "factor_numeric": case.factor_numeric,
            "replication": replication,
            "algorithm": algorithm,
            "n_nodes": cfg.n_nodes,
            "area_side_m": cfg.area_side_m,
            "initial_energy_j": cfg.initial_energy_j,
            "p_ch": cfg.p_ch,
            "k_target": cfg.k_clusters,
            "bs_x": cfg.bs_x,
            "bs_y": cfg.bs_y,
            **metrics,
        }
        results.append(row)

        for rec in round_records:
            rounds_all.append({
                "scenario": case.scenario,
                "level": case.level,
                "replication": replication,
                "algorithm": algorithm,
                **rec,
            })

        for node_id, count in enumerate(ch_counts):
            ch_rows.append({
                "scenario": case.scenario,
                "level": case.level,
                "replication": replication,
                "algorithm": algorithm,
                "node_id": node_id,
                "ch_count": int(count),
            })

        seed_rows.append({
            "scenario": case.scenario,
            "level": case.level,
            "replication": replication,
            "algorithm": algorithm,
            "topology_seed": topology_seed,
            "algorithm_seed": algo_seed,
        })
        if sample is not None:
            samples[algorithm] = sample

    return {
        "run_metrics": results,
        "round_metrics": rounds_all,
        "ch_counts": ch_rows,
        "seeds": seed_rows,
        "samples": samples,
    }


# -----------------------------------------------------------------------------
# 8. Статистика
# -----------------------------------------------------------------------------


def bootstrap_mean_ci(values: np.ndarray, resamples: int, seed: int, alpha: float = 0.05) -> Tuple[float, float]:
    values = np.asarray(values, dtype=float)
    values = values[np.isfinite(values)]
    if len(values) == 0:
        return np.nan, np.nan
    if len(values) == 1:
        return float(values[0]), float(values[0])
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(values), size=(resamples, len(values)))
    means = values[idx].mean(axis=1)
    lo, hi = np.quantile(means, [alpha / 2, 1 - alpha / 2])
    return float(lo), float(hi)


def bootstrap_paired_difference_ci(
    a: np.ndarray,
    b: np.ndarray,
    resamples: int,
    seed: int,
    alpha: float = 0.05,
) -> Tuple[float, float]:
    mask = np.isfinite(a) & np.isfinite(b)
    d = np.asarray(a[mask] - b[mask], dtype=float)
    if len(d) == 0:
        return np.nan, np.nan
    if len(d) == 1:
        return float(d[0]), float(d[0])
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(d), size=(resamples, len(d)))
    means = d[idx].mean(axis=1)
    lo, hi = np.quantile(means, [alpha / 2, 1 - alpha / 2])
    return float(lo), float(hi)


def rank_biserial_paired(a: np.ndarray, b: np.ndarray) -> float:
    """Rank-biserial correlation for paired differences a-b."""
    d = np.asarray(a, dtype=float) - np.asarray(b, dtype=float)
    d = d[np.isfinite(d) & (d != 0)]
    if len(d) == 0:
        return 0.0
    ranks = rankdata(np.abs(d), method="average")
    w_pos = float(np.sum(ranks[d > 0]))
    w_neg = float(np.sum(ranks[d < 0]))
    denom = w_pos + w_neg
    return (w_pos - w_neg) / denom if denom else 0.0


def holm_adjust(pvals: Sequence[float]) -> List[float]:
    p = np.asarray(pvals, dtype=float)
    result = np.full(len(p), np.nan)
    finite_idx = np.flatnonzero(np.isfinite(p))
    if len(finite_idx) == 0:
        return result.tolist()
    order_local = np.argsort(p[finite_idx])
    ordered_idx = finite_idx[order_local]
    m = len(ordered_idx)
    running = 0.0
    for rank, original_idx in enumerate(ordered_idx):
        adjusted = (m - rank) * p[original_idx]
        running = max(running, adjusted)
        result[original_idx] = min(1.0, running)
    return result.tolist()


def descriptive_summary(run_df: pd.DataFrame, cfg: SimulationConfig) -> pd.DataFrame:
    metrics = [
        "fnd", "hnd", "lnd",
        "total_energy_consumed_j",
        "delivered_packets",
        "energy_per_delivered_packet_j",
        "jain_ch_fairness", "ch_cv", "ch_gini",
        "mean_ch_per_round", "mean_cluster_size_cv",
        "mean_intra_cluster_distance_m", "runtime_s",
    ]
    rows = []
    grouped = run_df.groupby(["scenario", "level", "factor_name", "factor_numeric", "algorithm"], dropna=False)
    for keys, g in grouped:
        scenario, level, factor_name, factor_numeric, algorithm = keys
        for metric in metrics:
            vals = pd.to_numeric(g[metric], errors="coerce").to_numpy(dtype=float)
            vals = vals[np.isfinite(vals)]
            if len(vals) == 0:
                continue
            lo, hi = bootstrap_mean_ci(
                vals,
                cfg.bootstrap_resamples,
                stable_seed(cfg.base_seed, "summary", scenario, level, algorithm, metric),
            )
            rows.append({
                "scenario": scenario,
                "level": level,
                "factor_name": factor_name,
                "factor_numeric": factor_numeric,
                "algorithm": algorithm,
                "metric": metric,
                "n": len(vals),
                "mean": float(np.mean(vals)),
                "sd": float(np.std(vals, ddof=1)) if len(vals) > 1 else 0.0,
                "median": float(np.median(vals)),
                "q1": float(np.quantile(vals, 0.25)),
                "q3": float(np.quantile(vals, 0.75)),
                "ci95_low": lo,
                "ci95_high": hi,
            })
    return pd.DataFrame(rows)


def inferential_statistics(run_df: pd.DataFrame, cfg: SimulationConfig) -> pd.DataFrame:
    metrics = [
        "fnd", "hnd", "lnd",
        "energy_per_delivered_packet_j",
        "jain_ch_fairness", "ch_cv", "ch_gini",
        "mean_cluster_size_cv", "mean_intra_cluster_distance_m",
        "runtime_s",
    ]
    rows = []

    for (scenario, level), group in run_df.groupby(["scenario", "level"], dropna=False):
        for metric in metrics:
            pivot = group.pivot_table(index="replication", columns="algorithm", values=metric, aggfunc="first")
            available = [a for a in ALGORITHMS if a in pivot.columns]

            # Friedman omnibus for the three paired methods when complete data exist.
            if len(available) == 3:
                complete = pivot[available].dropna()
                if len(complete) >= 3:
                    try:
                        stat, p = stats.friedmanchisquare(*(complete[a].to_numpy() for a in available))
                    except ValueError:
                        stat, p = np.nan, np.nan
                    rows.append({
                        "scenario": scenario,
                        "level": level,
                        "metric": metric,
                        "test": "Friedman",
                        "algorithm_a": "ALL",
                        "algorithm_b": "ALL",
                        "n_pairs": len(complete),
                        "statistic": stat,
                        "p_raw": p,
                        "p_holm": np.nan,
                        "effect_rank_biserial": np.nan,
                        "mean_difference_a_minus_b": np.nan,
                        "diff_ci95_low": np.nan,
                        "diff_ci95_high": np.nan,
                    })

            pair_rows = []
            for i in range(len(available)):
                for j in range(i + 1, len(available)):
                    a_name, b_name = available[i], available[j]
                    pair = pivot[[a_name, b_name]].dropna()
                    if len(pair) < 2:
                        continue
                    a = pair[a_name].to_numpy(dtype=float)
                    b = pair[b_name].to_numpy(dtype=float)
                    d = a - b
                    if np.allclose(d, 0):
                        w_stat, p = 0.0, 1.0
                    else:
                        try:
                            w_stat, p = stats.wilcoxon(a, b, zero_method="wilcox", alternative="two-sided", method="auto")
                        except ValueError:
                            w_stat, p = np.nan, np.nan
                    ci_lo, ci_hi = bootstrap_paired_difference_ci(
                        a,
                        b,
                        cfg.bootstrap_resamples,
                        stable_seed(cfg.base_seed, "pair", scenario, level, metric, a_name, b_name),
                    )
                    pair_rows.append({
                        "scenario": scenario,
                        "level": level,
                        "metric": metric,
                        "test": "Wilcoxon paired",
                        "algorithm_a": a_name,
                        "algorithm_b": b_name,
                        "n_pairs": len(pair),
                        "statistic": w_stat,
                        "p_raw": p,
                        "p_holm": np.nan,
                        "effect_rank_biserial": rank_biserial_paired(a, b),
                        "mean_difference_a_minus_b": float(np.mean(d)),
                        "diff_ci95_low": ci_lo,
                        "diff_ci95_high": ci_hi,
                    })

            if pair_rows:
                adj = holm_adjust([r["p_raw"] for r in pair_rows])
                for r, p_adj in zip(pair_rows, adj):
                    r["p_holm"] = p_adj
                rows.extend(pair_rows)

    columns = [
        "scenario", "level", "metric", "test", "algorithm_a", "algorithm_b",
        "n_pairs", "statistic", "p_raw", "p_holm", "effect_rank_biserial",
        "mean_difference_a_minus_b", "diff_ci95_low", "diff_ci95_high",
    ]
    return pd.DataFrame(rows, columns=columns)


# -----------------------------------------------------------------------------
# 9. Графики
# -----------------------------------------------------------------------------


def save_figure(fig: plt.Figure, path_stem: Path, make_pdf: bool = True) -> None:
    path_stem.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path_stem.with_suffix(".png"), dpi=300, bbox_inches="tight")
    if make_pdf:
        fig.savefig(path_stem.with_suffix(".pdf"), bbox_inches="tight")
    plt.close(fig)


def mean_ci_from_group(g: pd.DataFrame, value: str) -> Tuple[pd.Series, pd.Series, pd.Series]:
    grouped = g.groupby("round")[value]
    mean = grouped.mean()
    count = grouped.count().clip(lower=1)
    sd = grouped.std().fillna(0)
    half = 1.96 * sd / np.sqrt(count)
    return mean, mean - half, mean + half


def plot_baseline_curves(round_df: pd.DataFrame, figures: Path, make_pdf: bool) -> None:
    base = round_df[(round_df["scenario"] == "S0") & (round_df["level"] == "baseline")]
    if base.empty:
        return

    for value, ylabel, filename, title in [
        ("alive_nodes", "Alive nodes", "fig_alive_nodes", "Network survival over rounds"),
        ("residual_energy_j", "Residual network energy (J)", "fig_residual_energy", "Residual energy over rounds"),
    ]:
        fig, ax = plt.subplots(figsize=(7.2, 4.5))
        for algorithm in ALGORITHMS:
            g = base[base["algorithm"] == algorithm]
            if g.empty:
                continue
            mean, lo, hi = mean_ci_from_group(g, value)
            ax.plot(mean.index, mean.values, label=algorithm)
            ax.fill_between(mean.index, lo.values, hi.values, alpha=0.16)
        ax.set_xlabel("Round")
        ax.set_ylabel(ylabel)
        ax.set_title(title)
        ax.grid(True, alpha=0.25)
        ax.legend()
        save_figure(fig, figures / filename, make_pdf)


def plot_baseline_metric_bars(summary_df: pd.DataFrame, figures: Path, make_pdf: bool) -> None:
    base = summary_df[(summary_df["scenario"] == "S0") & (summary_df["level"] == "baseline")]
    plots = [
        (["fnd", "hnd", "lnd"], "Round", "fig_lifetime_metrics", "Network lifetime metrics"),
        (["jain_ch_fairness", "ch_cv", "ch_gini"], "Value", "fig_ch_fairness", "Cluster-head fairness metrics"),
        (["runtime_s"], "Runtime (s)", "fig_runtime", "Simulation runtime per run"),
    ]
    for metrics, ylabel, filename, title in plots:
        sub = base[base["metric"].isin(metrics)]
        if sub.empty:
            continue
        labels = []
        means = []
        errors = []
        for metric in metrics:
            for alg in ALGORITHMS:
                row = sub[(sub["metric"] == metric) & (sub["algorithm"] == alg)]
                if row.empty:
                    continue
                r = row.iloc[0]
                labels.append(f"{alg}\n{metric}")
                means.append(r["mean"])
                errors.append([[r["mean"] - r["ci95_low"]], [r["ci95_high"] - r["mean"]]])
        fig, ax = plt.subplots(figsize=(max(7.2, len(labels) * 0.75), 4.8))
        x = np.arange(len(labels))
        yerr = np.array(errors).reshape(len(errors), 2).T if errors else None
        ax.bar(x, means, yerr=yerr, capsize=3)
        ax.set_xticks(x)
        ax.set_xticklabels(labels, rotation=35, ha="right")
        ax.set_ylabel(ylabel)
        ax.set_title(title)
        ax.grid(True, axis="y", alpha=0.25)
        save_figure(fig, figures / filename, make_pdf)


def plot_ch_counts(ch_df: pd.DataFrame, figures: Path, make_pdf: bool) -> None:
    base = ch_df[(ch_df["scenario"] == "S0") & (ch_df["level"] == "baseline") & (ch_df["replication"] == 0)]
    if base.empty:
        return
    for algorithm in ALGORITHMS:
        g = base[base["algorithm"] == algorithm].sort_values("node_id")
        if g.empty:
            continue
        fig, ax = plt.subplots(figsize=(8.0, 4.2))
        ax.bar(g["node_id"], g["ch_count"])
        ax.set_xlabel("Node ID")
        ax.set_ylabel("Number of CH selections")
        ax.set_title(f"CH selection frequency: {algorithm} (baseline replication 0)")
        ax.grid(True, axis="y", alpha=0.25)
        save_figure(fig, figures / f"fig_ch_counts_{algorithm.lower().replace('-', '_')}", make_pdf)


def plot_sample_topologies(sample_dir: Path, figures: Path, make_pdf: bool) -> None:
    for algorithm in ALGORITHMS:
        file = sample_dir / f"baseline_{algorithm.lower().replace('-', '_')}.npz"
        if not file.exists():
            continue
        data = np.load(file)
        positions = data["positions"]
        labels = data["labels"]
        heads = data["heads"]
        bs = data["bs"]
        fig, ax = plt.subplots(figsize=(6.0, 5.4))
        valid = labels >= 0
        ax.scatter(positions[valid, 0], positions[valid, 1], c=labels[valid], s=24, alpha=0.75)
        ax.scatter(positions[heads, 0], positions[heads, 1], marker="X", s=100, label="Cluster heads")
        ax.scatter([bs[0]], [bs[1]], marker="*", s=160, label="Base station")
        ax.set_xlabel("x (m)")
        ax.set_ylabel("y (m)")
        ax.set_title(f"Initial clustering: {algorithm}")
        ax.legend()
        ax.grid(True, alpha=0.2)
        save_figure(fig, figures / f"fig_topology_{algorithm.lower().replace('-', '_')}", make_pdf)


def plot_sensitivity(summary_df: pd.DataFrame, figures: Path, make_pdf: bool) -> None:
    # HND is used as the primary lifetime sensitivity metric. FND/LND remain in CSV.
    for scenario in ("S1", "S2", "S3", "S4", "S5", "S6"):
        sub = summary_df[(summary_df["scenario"] == scenario) & (summary_df["metric"] == "hnd")].copy()
        if sub.empty:
            continue

        fig, ax = plt.subplots(figsize=(7.2, 4.5))
        if scenario == "S4":
            levels = list(dict.fromkeys(sub["level"].tolist()))
            x = np.arange(len(levels))
            width = 0.24
            for i, alg in enumerate(ALGORITHMS):
                g = sub[sub["algorithm"] == alg].set_index("level").reindex(levels)
                ax.bar(x + (i - 1) * width, g["mean"], width=width, label=alg)
            ax.set_xticks(x)
            ax.set_xticklabels(levels)
            ax.set_xlabel("Base-station location")
        else:
            # factor_numeric is numeric for S1,S2,S3,S5,S6
            for alg in ALGORITHMS:
                g = sub[sub["algorithm"] == alg].sort_values("factor_numeric")
                if g.empty:
                    continue
                yerr = np.vstack([
                    g["mean"].to_numpy() - g["ci95_low"].to_numpy(),
                    g["ci95_high"].to_numpy() - g["mean"].to_numpy(),
                ])
                ax.errorbar(g["factor_numeric"], g["mean"], yerr=yerr, marker="o", capsize=3, label=alg)
            ax.set_xlabel(str(sub.iloc[0]["factor_name"]))

        ax.set_ylabel("HND (round)")
        ax.set_title(f"Sensitivity scenario {scenario}: HND")
        ax.grid(True, alpha=0.25)
        ax.legend()
        save_figure(fig, figures / f"fig_{scenario.lower()}_hnd", make_pdf)


def make_all_plots(
    round_df: pd.DataFrame,
    run_df: pd.DataFrame,
    ch_df: pd.DataFrame,
    summary_df: pd.DataFrame,
    sample_dir: Path,
    figures: Path,
    make_pdf: bool,
) -> None:
    plot_baseline_curves(round_df, figures, make_pdf)
    plot_baseline_metric_bars(summary_df, figures, make_pdf)
    plot_ch_counts(ch_df, figures, make_pdf)
    plot_sample_topologies(sample_dir, figures, make_pdf)
    plot_sensitivity(summary_df, figures, make_pdf)


# -----------------------------------------------------------------------------
# 10. Автоматические комментарии
# -----------------------------------------------------------------------------


METRIC_DIRECTION = {
    "fnd": "max",
    "hnd": "max",
    "lnd": "max",
    "jain_ch_fairness": "max",
    "delivered_packets": "max",
    "total_energy_consumed_j": "min",  # interpret with care when lifetime differs
    "energy_per_delivered_packet_j": "min",
    "ch_cv": "min",
    "ch_gini": "min",
    "mean_cluster_size_cv": "min",
    "mean_intra_cluster_distance_m": "min",
    "runtime_s": "min",
}

METRIC_RU = {
    "fnd": "FND",
    "hnd": "HND",
    "lnd": "LND",
    "jain_ch_fairness": "Jain fairness для выбора CH",
    "ch_cv": "CV частоты выбора CH",
    "ch_gini": "Gini частоты выбора CH",
    "energy_per_delivered_packet_j": "энергия на доставленный пакет",
    "total_energy_consumed_j": "суммарная потреблённая энергия",
    "runtime_s": "вычислительное время",
    "mean_intra_cluster_distance_m": "средняя внутрикластерная дистанция",
}


def format_num(x: float) -> str:
    if not np.isfinite(x):
        return "NA"
    if abs(x) >= 1000:
        return f"{x:,.1f}".replace(",", " ")
    if abs(x) >= 10:
        return f"{x:.2f}"
    if abs(x) >= 0.01:
        return f"{x:.4f}"
    return f"{x:.3e}"


def best_algorithm_for_metric(base_summary: pd.DataFrame, metric: str) -> Optional[pd.Series]:
    sub = base_summary[base_summary["metric"] == metric]
    if sub.empty:
        return None
    direction = METRIC_DIRECTION.get(metric, "max")
    idx = sub["mean"].idxmax() if direction == "max" else sub["mean"].idxmin()
    return sub.loc[idx]


def percent_change(value: float, baseline: float) -> float:
    if not np.isfinite(value) or not np.isfinite(baseline) or baseline == 0:
        return np.nan
    return 100.0 * (value - baseline) / baseline


def write_report(
    output: Path,
    cfg: SimulationConfig,
    run_df: pd.DataFrame,
    summary_df: pd.DataFrame,
    stats_df: pd.DataFrame,
    selected_scenarios: Sequence[str],
) -> None:
    base = summary_df[(summary_df["scenario"] == "S0") & (summary_df["level"] == "baseline")]
    lines: List[str] = []
    lines.append("# Автоматический отчёт по экспериментам WSN\n")
    lines.append("## 1. Конфигурация\n")
    lines.append(
        f"Baseline: N={cfg.n_nodes}, поле {cfg.area_side_m:g}×{cfg.area_side_m:g} м, "
        f"E0={cfg.initial_energy_j:g} J, p={cfg.p_ch:g}, BS=({cfg.bs_x:g},{cfg.bs_y:g}), "
        f"L={cfg.data_packet_bits} bit, max_rounds={cfg.max_rounds}, "
        f"Monte-Carlo repetitions={cfg.replications}.\n"
    )
    lines.append(
        "Сравнение является controlled benchmark: топология узлов одинакова для всех трёх "
        "алгоритмов внутри каждой replication. K-Means и FCM используют геометрию, а не "
        "остаточную энергию. Control/setup overhead отключён и должен быть указан как limitation.\n"
    )

    if not base.empty:
        lines.append("## 2. Baseline: основные численные результаты\n")
        table_metrics = ["fnd", "hnd", "lnd", "jain_ch_fairness", "ch_cv", "ch_gini", "energy_per_delivered_packet_j", "runtime_s"]
        lines.append("| Метрика | LEACH | K-Means | FCM |\n|---|---:|---:|---:|\n")
        for metric in table_metrics:
            vals = []
            for alg in ALGORITHMS:
                row = base[(base["metric"] == metric) & (base["algorithm"] == alg)]
                if row.empty:
                    vals.append("NA")
                else:
                    r = row.iloc[0]
                    vals.append(f"{format_num(r['mean'])} [{format_num(r['ci95_low'])}; {format_num(r['ci95_high'])}]")
            lines.append(f"| {METRIC_RU.get(metric, metric)} | " + " | ".join(vals) + " |\n")

        lines.append("\n## 3. Автоматическая интерпретация baseline\n")
        for metric in ["fnd", "hnd", "lnd", "jain_ch_fairness", "ch_cv", "energy_per_delivered_packet_j", "runtime_s"]:
            best = best_algorithm_for_metric(base, metric)
            if best is None:
                continue
            leach = base[(base["metric"] == metric) & (base["algorithm"] == "LEACH")]
            pct_text = ""
            if not leach.empty and best["algorithm"] != "LEACH":
                pct = percent_change(float(best["mean"]), float(leach.iloc[0]["mean"]))
                if np.isfinite(pct):
                    pct_text = f"; изменение относительно LEACH: {pct:+.2f}%"
            lines.append(
                f"- По метрике **{METRIC_RU.get(metric, metric)}** лучший средний результат: "
                f"**{best['algorithm']}** = {format_num(float(best['mean']))} "
                f"(95% CI {format_num(float(best['ci95_low']))}–{format_num(float(best['ci95_high']))}){pct_text}.\n"
            )

    # Significant baseline pairwise tests
    lines.append("\n## 4. Статистическая значимость baseline\n")
    sig = stats_df[
        (stats_df["scenario"] == "S0")
        & (stats_df["level"] == "baseline")
        & (stats_df["test"] == "Wilcoxon paired")
        & (stats_df["p_holm"] < 0.05)
    ]
    if sig.empty:
        lines.append(
            "При выбранном числе повторов после Holm correction значимых pairwise различий "
            "на уровне 0.05 не обнаружено либо данных недостаточно. Это не доказывает "
            "эквивалентность методов; увеличьте число repetitions при широких CI.\n"
        )
    else:
        for _, r in sig.iterrows():
            lines.append(
                f"- {r['metric']}: {r['algorithm_a']} vs {r['algorithm_b']}, "
                f"p_Holm={r['p_holm']:.4g}, rank-biserial={r['effect_rank_biserial']:.3f}, "
                f"mean paired difference={format_num(r['mean_difference_a_minus_b'])}.\n"
            )

    lines.append("\n## 5. Sensitivity analysis\n")
    for scenario in [s for s in ("S1", "S2", "S3", "S4", "S5", "S6") if s in selected_scenarios]:
        sub = summary_df[(summary_df["scenario"] == scenario) & (summary_df["metric"] == "hnd")]
        if sub.empty:
            continue
        lines.append(f"### {scenario}\n")
        for level, g in sub.groupby("level", sort=False):
            direction = "max"
            idx = g["mean"].idxmax() if direction == "max" else g["mean"].idxmin()
            b = g.loc[idx]
            lines.append(
                f"- {level}: максимальный средний HND у **{b['algorithm']}** "
                f"({format_num(b['mean'])}, 95% CI {format_num(b['ci95_low'])}–{format_num(b['ci95_high'])}).\n"
            )

    censored = run_df[["censored_fnd", "censored_hnd", "censored_lnd"]].sum()
    lines.append("\n## 6. Контроль качества и ограничения\n")
    lines.append(
        f"- Censored runs: FND={int(censored['censored_fnd'])}, "
        f"HND={int(censored['censored_hnd'])}, LND={int(censored['censored_lnd'])}. "
        "Если censoring заметный, увеличьте `--max-rounds`; иначе LND нельзя честно сравнивать как наблюдённую величину.\n"
    )
    lines.append(
        "- Низкая fairness K-Means/FCM в данном baseline может быть закономерной: при статической "
        "геометрии один и тот же узел остаётся ближайшим к центроиду. Для Q1/Q2 это естественная "
        "точка перехода к собственному Energy-Aware варианту с residual-energy term и/или ротацией CH.\n"
    )
    lines.append(
        "- `total_energy_consumed_j` нельзя интерпретировать отдельно от lifetime: алгоритм, который "
        "раньше уничтожил сеть, может формально потребить меньше энергии к моменту остановки. Для "
        "сравнения эффективности используйте также `energy_per_delivered_packet_j` и residual-energy curves.\n"
    )
    lines.append(
        "- Для финальной рукописи рекомендуется 30–100 paired Monte-Carlo repetitions и reporting: "
        "mean±SD, median[IQR], bootstrap 95% CI, Friedman, pairwise Wilcoxon-Holm и effect size.\n"
    )

    report = "".join(lines)
    (output / "report.md").write_text(report, encoding="utf-8")
    (output / "comments.txt").write_text(report.replace("#", ""), encoding="utf-8")

    print("\n" + "=" * 78)
    print("КРАТКИЙ АВТОМАТИЧЕСКИЙ КОММЕНТАРИЙ")
    print("=" * 78)
    if not base.empty:
        for metric in ("hnd", "lnd", "jain_ch_fairness", "energy_per_delivered_packet_j"):
            best = best_algorithm_for_metric(base, metric)
            if best is not None:
                print(f"{METRIC_RU.get(metric, metric)}: {best['algorithm']} ({format_num(best['mean'])})")
    print(f"Полный комментарий: {output / 'report.md'}")


# -----------------------------------------------------------------------------
# 11. Главный pipeline
# -----------------------------------------------------------------------------


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Full WSN LEACH/K-Means/FCM experiment pipeline")
    p.add_argument("--preset", choices=["paper", "smoke"], default="paper")
    p.add_argument("--output", default="wsn_results", help="Output directory")
    p.add_argument("--scenarios", nargs="+", default=["S0", "S1", "S2", "S3", "S4", "S5", "S6"],
                   choices=["S0", "S1", "S2", "S3", "S4", "S5", "S6"])
    p.add_argument("--algorithms", nargs="+", default=list(ALGORITHMS), choices=list(ALGORITHMS))
    p.add_argument("--replications", type=int, default=None)
    p.add_argument("--max-rounds", type=int, default=None)
    p.add_argument("--base-seed", type=int, default=20260825)
    p.add_argument("--jobs", type=int, default=1, help="Parallel Monte-Carlo units; use 1 for deterministic debugging")
    p.add_argument("--no-pdf", action="store_true", help="Save only PNG figures")
    p.add_argument("--save-all-rounds", action="store_true",
                   help="Store round metrics for every scenario (large files). Default: only S0.")
    p.add_argument("--bootstrap-resamples", type=int, default=None)
    return p.parse_args()


def main() -> int:
    args = parse_args()
    output = Path(args.output).resolve()
    figures = output / "figures"
    sample_dir = output / "samples"
    output.mkdir(parents=True, exist_ok=True)
    figures.mkdir(parents=True, exist_ok=True)
    sample_dir.mkdir(parents=True, exist_ok=True)

    if args.preset == "paper":
        cfg = SimulationConfig(base_seed=args.base_seed)
    else:
        # Smoke mode preserves baseline physics but is intentionally short.
        cfg = SimulationConfig(
            replications=2,
            max_rounds=150,
            bootstrap_resamples=300,
            base_seed=args.base_seed,
        )

    if args.replications is not None:
        cfg = replace(cfg, replications=args.replications)
    if args.max_rounds is not None:
        cfg = replace(cfg, max_rounds=args.max_rounds)
    if args.bootstrap_resamples is not None:
        cfg = replace(cfg, bootstrap_resamples=args.bootstrap_resamples)

    if cfg.replications < 1 or cfg.max_rounds < 1:
        raise ValueError("replications and max_rounds must be >= 1")

    radio = RadioModel()
    cases = build_cases(cfg, args.scenarios)
    if not cases:
        raise RuntimeError("No experiment cases selected")

    config_dump = {
        "simulation": asdict(cfg),
        "radio": asdict(radio),
        "radio_d0_m": radio.d0,
        "scenarios": args.scenarios,
        "algorithms": args.algorithms,
        "notes": {
            "control_overhead": "disabled in controlled baseline",
            "kmeans_fcm": "geometry-only baselines; CH is nearest physical node to centroid",
            "round_metrics_default": "stored only for S0 unless --save-all-rounds is used",
        },
    }
    (output / "config.json").write_text(json.dumps(config_dump, indent=2, ensure_ascii=False), encoding="utf-8")

    tasks = []
    for case in cases:
        for rep in range(cfg.replications):
            store_rounds = args.save_all_rounds or case.scenario == "S0"
            tasks.append((case, rep, radio, tuple(args.algorithms), store_rounds))

    print(f"Output: {output}")
    print(f"Cases: {len(cases)}, replications/case: {cfg.replications}, units: {len(tasks)}")
    print(f"Algorithms: {', '.join(args.algorithms)}")
    print(f"Max rounds: {cfg.max_rounds}; jobs: {args.jobs}")
    print(f"Radio d0 = {radio.d0:.3f} m")

    all_runs: List[Dict[str, object]] = []
    all_rounds: List[Dict[str, object]] = []
    all_ch: List[Dict[str, object]] = []
    all_seeds: List[Dict[str, object]] = []

    def collect(unit_result: Dict[str, object]) -> None:
        all_runs.extend(unit_result["run_metrics"])  # type: ignore[arg-type]
        all_rounds.extend(unit_result["round_metrics"])  # type: ignore[arg-type]
        all_ch.extend(unit_result["ch_counts"])  # type: ignore[arg-type]
        all_seeds.extend(unit_result["seeds"])  # type: ignore[arg-type]
        samples = unit_result["samples"]  # type: ignore[assignment]
        for alg, sample in samples.items():  # type: ignore[union-attr]
            out = sample_dir / f"baseline_{alg.lower().replace('-', '_')}.npz"
            np.savez_compressed(out, **sample)

    start = time.perf_counter()
    if args.jobs <= 1:
        for i, task in enumerate(tasks, start=1):
            result = run_unit(task)
            collect(result)
            if i == 1 or i % max(1, len(tasks) // 20) == 0 or i == len(tasks):
                elapsed = time.perf_counter() - start
                print(f"[{i:>4}/{len(tasks)}] completed; elapsed {elapsed:.1f}s")
    else:
        workers = max(1, args.jobs)
        with ProcessPoolExecutor(max_workers=workers) as ex:
            futures = [ex.submit(run_unit, t) for t in tasks]
            for i, fut in enumerate(as_completed(futures), start=1):
                collect(fut.result())
                if i == 1 or i % max(1, len(tasks) // 20) == 0 or i == len(tasks):
                    elapsed = time.perf_counter() - start
                    print(f"[{i:>4}/{len(tasks)}] completed; elapsed {elapsed:.1f}s")

    run_df = pd.DataFrame(all_runs).sort_values(["scenario", "level", "replication", "algorithm"])
    round_df = pd.DataFrame(all_rounds)
    if not round_df.empty:
        round_df = round_df.sort_values(["scenario", "level", "replication", "algorithm", "round"])
    ch_df = pd.DataFrame(all_ch).sort_values(["scenario", "level", "replication", "algorithm", "node_id"])
    seeds_df = pd.DataFrame(all_seeds).sort_values(["scenario", "level", "replication", "algorithm"])

    # Raw outputs
    run_df.to_csv(output / "run_metrics.csv", index=False)
    ch_df.to_csv(output / "ch_counts.csv.gz", index=False, compression="gzip")
    seeds_df.to_csv(output / "seeds.csv", index=False)
    if not round_df.empty:
        round_df.to_csv(output / "round_metrics.csv.gz", index=False, compression="gzip")

    # Statistics
    summary_df = descriptive_summary(run_df, cfg)
    stats_df = inferential_statistics(run_df, cfg)
    summary_df.to_csv(output / "summary.csv", index=False)
    stats_df.to_csv(output / "statistics.csv", index=False)

    # Figures
    make_all_plots(
        round_df=round_df,
        run_df=run_df,
        ch_df=ch_df,
        summary_df=summary_df,
        sample_dir=sample_dir,
        figures=figures,
        make_pdf=not args.no_pdf,
    )

    # Automated interpretation
    write_report(output, cfg, run_df, summary_df, stats_df, args.scenarios)

    elapsed = time.perf_counter() - start
    print("\nГотово.")
    print(f"Total wall time: {elapsed:.1f} s")
    print(f"Run metrics: {output / 'run_metrics.csv'}")
    print(f"Statistics:  {output / 'statistics.csv'}")
    print(f"Figures:     {figures}")
    print(f"Report:      {output / 'report.md'}")
    return 0


if __name__ == "__main__":
    # sklearn/scipy can emit benign warnings for degenerate tiny smoke tests.
    warnings.filterwarnings("once")
    sys.exit(main())
