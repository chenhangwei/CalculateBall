"""弹性缆绳冲击、横摆—偏航动稳定与张力疲劳。"""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import advanced_dynamics as dyn  # noqa: E402
from aerostat_model import CableSpec, analyze  # noqa: E402
from ground_system import GroundInputs  # noqa: E402
from gust_dynamics import gust_response  # noqa: E402
from test_model import sphere_inputs  # noqa: E402


class ElasticCableTests(unittest.TestCase):
    def test_downforce_design_is_checked_against_its_calm_wind_tension(self):
        inp = sphere_inputs(lift_area=-20.0, drag_area=5.0, cable=CableSpec(0.008, 0.04, breaking_force_kn=60.0))
        res = analyze(inp, compute_max_wind=False)
        calm = res["static_net_kn"] + res["max_extra_kn"]
        self.assertLess(res["work"]["peak"]["tension"], calm)
        self.assertAlmostEqual(res["work"]["peak_tension"], calm)

    ARGS = dict(mass=800.0, chord=100.0, lift=3000.0, cda=15.0, cla=0.0, rho=1.2, mean_speed=8.0)

    def test_steady_wind_holds_the_static_tension(self):
        out = dyn.elastic_gust_response(gust_factor=1.0, stiffness_n=2.0e6, **self.ARGS)
        self.assertAlmostEqual(out["factor"], 1.0, delta=0.01)
        self.assertFalse(out["slack"])

    def test_axial_period_follows_spring_mass_formula(self):
        out = dyn.elastic_gust_response(gust_factor=1.5, stiffness_n=2.0e6, **self.ARGS)
        self.assertAlmostEqual(out["axial_period_s"], 2 * math.pi * math.sqrt(800.0 * 100.0 / 2.0e6), delta=0.01)

    def test_downward_force_is_reported_as_touchdown_not_as_huge_tension(self):
        out = dyn.elastic_gust_response(800.0, 30.0, 1500.0, 15.0, -25.0, 1.2, 8.0, 2.5, 2.0e6)
        self.assertTrue(out["touchdown"])

    def test_survival_swing_uses_the_real_chord_not_the_lowered_height(self):
        cable = CableSpec(diameter_m=0.008, unit_weight_kg_m=0.04, breaking_force_kn=60.0)
        res = analyze(sphere_inputs(fixed_mass=330.0, cable=cable, ground=GroundInputs()))
        survival, response = res["survival"], res["dynamics"]["survival"]
        self.assertTrue(survival["blown_down"])
        self.assertAlmostEqual(response["chord_m"], math.hypot(survival["mean"]["drift"], survival["height"]))
        self.assertGreater(response["chord_m"], 2.0 * survival["height"])


class LateralModeTests(unittest.TestCase):
    BASE = dict(speed=15.0, q=135.0, mass=300.0, inertia=8000.0, fin_area=25.0, hull_area=5.0, lever=6.0,
                munk_moment=100.0, forward=1.5, tension=1500.0, pull_forward=800.0, chord=120.0)

    def test_quartic_solver(self):
        roots = sorted(r.real for r in dyn.quartic_roots((2.0, -20.0, 70.0, -100.0, 48.0)))
        for got, expected in zip(roots, (1.0, 2.0, 3.0, 4.0)):
            self.assertAlmostEqual(got, expected, places=6)

    def test_without_aerodynamics_it_is_a_pendulum(self):
        out = dyn.lateral_modes(**dict(self.BASE, q=1e-9, forward=0.0, pull_forward=0.0))
        self.assertAlmostEqual(out["damping_ratio"], 0.0, places=4)

    def test_big_fins_are_stable_and_missing_fins_diverge(self):
        self.assertTrue(dyn.lateral_modes(**self.BASE)["stable"])
        self.assertFalse(dyn.lateral_modes(**dict(self.BASE, fin_area=1.0, munk_moment=250.0))["stable"])

    def test_added_inertia_vanishes_for_a_sphere_and_approaches_displaced_mass_for_a_needle(self):
        self.assertLess(dyn.ellipsoid_yaw_inertia_factor(1.05), 0.01)
        # Munk 1924 表：长径比 3.99 → k′ = 0.608
        self.assertAlmostEqual(dyn.ellipsoid_yaw_inertia_factor(3.99), 0.608, delta=0.005)


class FatigueTests(unittest.TestCase):
    def test_damage_scales_with_range_to_the_curve_slope(self):
        base = dyn.fatigue_damage(10.0, 1.0, 100.0, 1e6)
        self.assertAlmostEqual(dyn.fatigue_damage(10.0, 2.0, 100.0, 1e6) / base, 2.0 ** dyn.FATIGUE_SLOPE)
        self.assertGreater(dyn.fatigue_damage(20.0, 1.0, 100.0, 1e6), base)

    def test_stronger_cable_lasts_longer_and_needs_wind_data(self):
        def life(breaking, wind=6.0):
            cable = CableSpec(diameter_m=0.008, unit_weight_kg_m=0.04, breaking_force_kn=breaking)
            return analyze(sphere_inputs(cable=cable, ground=GroundInputs(mean_wind_10=wind)))["fatigue"]

        self.assertGreater(life(80.0)["life_years"], life(40.0)["life_years"])
        self.assertIsNone(life(40.0, None))


class RigidReferenceTests(unittest.TestCase):
    def test_stiff_cable_and_rigid_pendulum_agree_in_order_of_magnitude(self):
        args = dict(cda=15.0, cla=0.0, rho=1.2, mean_speed=8.0, gust_factor=1.6)
        rigid = gust_response(800.0, 100.0, 3000.0, **args)["factor"]
        elastic = dyn.elastic_gust_response(800.0, 100.0, 3000.0, stiffness_n=5.0e6, **args)["factor"]
        self.assertAlmostEqual(elastic / rigid, 1.0, delta=0.35)


if __name__ == "__main__":
    unittest.main()
