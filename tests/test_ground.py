"""地面系统选型、阵风动态响应与年可用天数。"""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from test_model import sphere_inputs  # noqa: E402
from aerostat_model import CableSpec, analyze, overall_status  # noqa: E402
import ground_system as ground  # noqa: E402
from gust_dynamics import gust_response, pendulum_response  # noqa: E402

STRONG = CableSpec(diameter_m=0.008, unit_weight_kg_m=0.04, breaking_force_kn=200.0)


class GroundSystemTests(unittest.TestCase):
    def test_deadweight_covers_sliding_and_uplift(self):
        kn = 9.80665 / 1000.0      # 1 kgf
        self.assertAlmostEqual(ground.deadweight_required_kg(0.0, 100 * kn, 0.5, 1.5, 1.5), 150.0)
        self.assertAlmostEqual(ground.deadweight_required_kg(100 * kn, 100 * kn, 0.5, 1.5, 1.5), 400.0)

    def test_winch_drum_holds_the_whole_cable(self):
        winch = ground.winch_sizing(ground.GroundInputs(), 5.0, 8.0, 0.008, 300.0)
        d, drum, width = 8.0, winch["drum_diameter_mm"], winch["drum_width_mm"]
        stored = sum(int(width // d) * math.pi * (drum + (2 * k - 1) * d) / 1000.0
                     for k in range(1, winch["layers"] + 1))
        self.assertGreaterEqual(stored, winch["rope_length_m"])
        self.assertAlmostEqual(winch["rope_length_m"], 330.0)
        self.assertAlmostEqual(winch["power_kw"], 5.0 / 0.7)

    def test_power_cable_meets_drop_limit_or_reports_infeasible(self):
        ok = ground.power_sizing(ground.GroundInputs(load_power_w=200.0, supply_voltage=220.0), 300.0)
        self.assertTrue(ok["ok"])
        self.assertLessEqual(ok["drop_pct"], 10.0 + 1e-6)
        current, resistance = ok["current_a"], 2 * 0.0175 * 330.0 / ok["section_mm2"]
        self.assertAlmostEqual((220.0 - current * resistance) * current, 200.0, places=6)
        self.assertFalse(ground.power_sizing(ground.GroundInputs(load_power_w=3000.0, supply_voltage=24.0), 300.0)["ok"])
        self.assertIsNone(ground.power_sizing(ground.GroundInputs(), 300.0))

    def test_availability_follows_weibull_distribution(self):
        data = ground.availability(ground.GroundInputs(mean_wind_10=5.0), 10.0, 17.0, 20.0, 25.0)
        self.assertAlmostEqual(data["fraction"], 1.0 - math.exp(-(10.0 / data["scale"]) ** 2))
        self.assertAlmostEqual(data["scale"], 5.0 / math.gamma(1.5))
        self.assertLess(data["hours_over_mooring"], data["hours_over_survival"])

    def test_chosen_equipment_that_is_too_small_fails_the_design(self):
        res = analyze(sphere_inputs(cable=STRONG, ground=ground.GroundInputs(chosen_winch_pull_kgf=1.0,
                                                                             chosen_deadweight_kg=1.0)))
        self.assertEqual(overall_status(res)["state"], "fail")
        self.assertEqual(len(res["ground"]["failures"]), 2)
        enough = ground.GroundInputs(chosen_winch_pull_kgf=res["ground"]["winch"]["rated_pull_kgf"] + 1,
                                     chosen_deadweight_kg=res["ground"]["anchor"]["deadweight_kg"] + 1)
        self.assertEqual(analyze(sphere_inputs(cable=STRONG, ground=enough))["ground"]["failures"], [])

    def test_cable_lighter_than_its_conductors_is_flagged(self):
        params = ground.GroundInputs(load_power_w=2000.0, supply_voltage=380.0)
        light = CableSpec(diameter_m=0.008, unit_weight_kg_m=0.004, breaking_force_kn=200.0)
        res = analyze(sphere_inputs(cable=light, ground=params))
        self.assertTrue(any("供电导体" in text for text in overall_status(res)["unchecked"]))


class GustDynamicsTests(unittest.TestCase):
    def test_long_gust_is_quasi_static_and_heavier_body_overshoots_less_on_short_gust(self):
        args = dict(length=100.0, lift=800.0, cda=15.0, cla=0.0, rho=1.2, mean_speed=8.0, gust_speed=12.0)
        static = math.hypot(0.5 * 1.2 * 144.0 * 15.0, 800.0)
        slow = pendulum_response(200.0, duration=400.0, **args)[0]
        self.assertAlmostEqual(slow / static, 1.0, delta=0.02)
        light = pendulum_response(200.0, duration=2.0, **args)[1]
        heavy = pendulum_response(5000.0, duration=2.0, **args)[1]
        self.assertLess(heavy, light)

    def test_response_reports_period_and_handles_no_lift(self):
        out = gust_response(200.0, 100.0, 800.0, 15.0, 0.0, 1.2, 8.0, 2.0)
        tension = math.hypot(0.5 * 1.2 * 64.0 * 15.0, 800.0)
        self.assertAlmostEqual(out["period_s"], 2 * math.pi * math.sqrt(200.0 * 100.0 / tension))
        self.assertGreater(out["factor"], 0.5)
        self.assertLess(out["factor"], 1.5)
        self.assertIsNone(gust_response(200.0, 100.0, -1.0, 15.0, 0.0, 1.2, 8.0, 2.0))


if __name__ == "__main__":
    unittest.main()
