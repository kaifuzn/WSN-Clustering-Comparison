"""Fast deterministic checks for the WSN experiment core."""

from __future__ import annotations

import unittest

import numpy as np

from wsn_full_experiments import (
    RadioModel,
    SimulationConfig,
    build_cases,
    fuzzy_c_means,
    stable_seed,
)


class CoreModelTests(unittest.TestCase):
    def test_paper_design_contains_23_configurations(self) -> None:
        scenarios = [f"S{i}" for i in range(7)]
        cases = build_cases(SimulationConfig(), scenarios)

        self.assertEqual(len(cases), 23)
        self.assertEqual({case.scenario for case in cases}, set(scenarios))

    def test_seed_is_stable_and_algorithm_specific(self) -> None:
        first = stable_seed(20260825, "S0", "baseline", 0, "LEACH")
        second = stable_seed(20260825, "S0", "baseline", 0, "LEACH")
        other = stable_seed(20260825, "S0", "baseline", 0, "FCM")

        self.assertEqual(first, second)
        self.assertNotEqual(first, other)
        self.assertGreaterEqual(first, 0)
        self.assertLess(first, 2**32 - 1)

    def test_radio_model_uses_expected_threshold(self) -> None:
        radio = RadioModel()

        self.assertAlmostEqual(radio.d0, 87.70580193070292)
        self.assertAlmostEqual(radio.rx(4000), 0.0002)
        self.assertGreater(radio.tx(4000, 100.0), radio.tx(4000, 10.0))

    def test_fcm_memberships_are_normalized_and_reproducible(self) -> None:
        points = np.array([[0.0, 0.0], [0.0, 1.0], [9.0, 9.0], [10.0, 9.0]])
        centers_a, memberships_a, iterations_a = fuzzy_c_means(
            points, k=2, m=2.0, max_iter=100, tol=1e-8, seed=42
        )
        centers_b, memberships_b, iterations_b = fuzzy_c_means(
            points, k=2, m=2.0, max_iter=100, tol=1e-8, seed=42
        )

        np.testing.assert_allclose(memberships_a.sum(axis=0), 1.0)
        np.testing.assert_allclose(centers_a, centers_b)
        np.testing.assert_allclose(memberships_a, memberships_b)
        self.assertEqual(iterations_a, iterations_b)


if __name__ == "__main__":
    unittest.main()
