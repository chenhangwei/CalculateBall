import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import aerostat_physics as ap  # noqa: E402


class AtmosphereTests(unittest.TestCase):
    def test_sea_level_density(self):
        self.assertAlmostEqual(ap.calculate_air_density(0), 1.2256, delta=0.003)

    def test_unit_conversion(self):
        self.assertAlmostEqual(ap.kg_to_kn(100.0), 0.980665, places=9)
        self.assertAlmostEqual(ap.kn_to_kg(ap.kg_to_kn(37.0)), 37.0, places=9)

    def test_field_temperature_is_used_as_measured(self):
        rho = ap.calculate_corrected_air_density(2000, 2000, 20.0)
        expected = ap.calculate_air_pressure(2000) / (ap.R_AIR_KPA * (20.0 + ap.KELVIN))
        self.assertAlmostEqual(rho, expected, places=9)
        self.assertAlmostEqual(ap.actual_temperature(2100, 2000, 20.0), 20.0 - 0.65, places=9)
        # ISO 2533 海平面基准精确校核
        self.assertAlmostEqual(ap.calculate_air_pressure(0), 101.325, places=6)
        self.assertAlmostEqual(ap.calculate_temperature(0), 15.0, places=6)
        self.assertAlmostEqual(ap.calculate_air_density(0), 1.2250, delta=0.0002)


class BuoyancyTests(unittest.TestCase):
    def test_lift_decreases_with_altitude(self):
        low = ap.calculate_buoyant_lift(1000, 0, "氦气", 15.0)
        high = ap.calculate_buoyant_lift(1000, 3000, "氦气", 15.0)
        self.assertGreater(low, high)
        self.assertAlmostEqual(low, 1000 * 1.2252 * 0.99 * (1 - 4.0026 / 28.964), delta=2)

    def test_superheat_reduces_lift_by_ambient_temperature_ratio(self):
        cold = ap.calculate_buoyant_lift(1000, 500, "氦气", 15.0, 0.0, 100.0)
        hot = ap.calculate_buoyant_lift(1000, 500, "氦气", 15.0, 20.0, 100.0)
        t = 15.0 + ap.KELVIN
        rho_air = ap.calculate_air_pressure(500) / (ap.R_AIR_KPA * t)
        expected = 1000 * rho_air * (1 - (4.0026 / 28.964) * t / (t + 20.0))
        self.assertAlmostEqual(hot, expected, delta=1e-6 * expected + 1e-6)
        # 同一体积下气体越热越轻，毛浮力略增（设计中不计此增益）
        self.assertGreater(hot, cold)

    def test_purity_reduces_lift(self):
        pure = ap.calculate_buoyant_lift(1000, 0, "氦气", 15.0, 0.0, 100.0)
        dirty = ap.calculate_buoyant_lift(1000, 0, "氦气", 15.0, 0.0, 95.0)
        self.assertAlmostEqual(dirty, pure * 0.95, delta=1e-6 * pure)


class GasExpansionTests(unittest.TestCase):
    def test_expansion_is_one_at_field_without_temperature_swing(self):
        self.assertAlmostEqual(ap.gas_expansion_ratio(500, 0.0, 20.0, 0.0, 0.0), 1.0, places=9)

    def test_temperature_swing_and_superheat_increase_expansion(self):
        base = ap.gas_expansion_ratio(500, 800, 20.0, 0.0, 0.0)
        swing = ap.gas_expansion_ratio(500, 800, 20.0, 15.0, 0.0)
        heated = ap.gas_expansion_ratio(500, 800, 20.0, 15.0, 10.0)
        self.assertLess(base, swing)
        self.assertLess(swing, heated)

    def test_recommended_ratio_matches_pressure_height(self):
        for dt, sh in ((0.0, 0.0), (15.0, 0.0), (15.0, 10.0)):
            ratio = ap.recommend_auxiliary_ratio(500, 800, 15.0, dt, sh)
            x_min = ap.fill_contraction_ratio(15.0, dt)
            free = 1.0 - (1.0 - ratio) / x_min
            self.assertAlmostEqual(ap.calculate_pressure_height(500, 15.0, dt, sh, free), 800, delta=0.5)

    def test_warm_fill_recommendation_covers_cold_night(self):
        dt, sh, fill_t = 15.0, 5.0, 25.0
        ratio = ap.recommend_auxiliary_ratio(500, 800, 15.0, dt, sh, fill_t)
        x = ap.gas_expansion_ratio(500, 800, 15.0, dt, sh, fill_t)
        x_min = ap.fill_contraction_ratio(15.0, dt, fill_t)
        self.assertLess(x_min, 1.0)
        self.assertAlmostEqual(ratio, 1.0 - x_min / x, places=12)
        self.assertAlmostEqual(ratio, ap.recommend_auxiliary_ratio(500, 800, 15.0, dt, sh), places=12)
        free = 1.0 - (1.0 - ratio) / x_min
        self.assertAlmostEqual(ap.calculate_pressure_height(500, 15.0, dt, sh, free, fill_temp_c=fill_t), 800, delta=0.5)

    def test_cold_air_column_drops_pressure_faster_and_expands_more_with_height(self):
        p_cold = ap.calculate_actual_air_pressure(1000.0, 0.0, -20.0)
        p_hot = ap.calculate_actual_air_pressure(1000.0, 0.0, 40.0)
        self.assertLess(p_cold, p_hot)
        exp_cold = ap.gas_expansion_ratio(0.0, 1000.0, -20.0, 0.0, 0.0)
        exp_hot = ap.gas_expansion_ratio(0.0, 1000.0, 40.0, 0.0, 0.0)
        self.assertGreater(exp_cold, exp_hot)

    def test_temperature_effect_and_hot_air_lift(self):
        isa_t = ap.calculate_temperature(500.0)
        self.assertAlmostEqual(ap.calculate_temperature_effect(500.0, 500.0, "氦气", isa_t), 0.0, delta=0.15)
        self.assertGreater(ap.calculate_temperature_effect(500.0, 500.0, "氦气", -10.0), 0.0)
        self.assertLess(ap.calculate_temperature_effect(500.0, 500.0, "氦气", 35.0), 0.0)
        cell_cold = ap.gas_cell_lift(500.0, 500.0, 1.0, 100.0, 0.0, 200.0, 0.0, 80.0, "热空气", field_temp_c=0.0)
        cell_hot = ap.gas_cell_lift(500.0, 500.0, 1.0, 100.0, 35.0, 200.0, 35.0, 80.0, "热空气", field_temp_c=35.0)
        self.assertGreater(cell_cold["lift_kg"], cell_hot["lift_kg"])
        self.assertGreater(cell_hot["lift_kg"], 0.0)


class AuxRatioFromFillTests(unittest.TestCase):
    def test_ratio_is_one_minus_fill_plus_margin_and_clamped(self):
        self.assertAlmostEqual(ap.aux_ratio_from_fill(0.7, 0.05), 0.35, places=12)
        self.assertAlmostEqual(ap.aux_ratio_from_fill(0.9, 0.5), 0.6, places=12)
        self.assertEqual(ap.aux_ratio_from_fill(1.0, 0.0), 0.0)
        self.assertEqual(ap.aux_ratio_from_fill(0.01, 0.5), 0.95)
        self.assertGreater(ap.aux_ratio_from_fill(0.8, 0.05), 1.0 - 0.8)


class TetherTests(unittest.TestCase):
    def test_no_wind_on_cable_matches_catenary(self):
        drag, lift, w, height = 0.58, 4.9, 0.005, 300.0
        r = ap.solve_tether_equilibrium(lift, drag, 0.0, 0.005, w, height)
        tz_bottom = math.sqrt((math.hypot(drag, lift) - w * height) ** 2 - drag ** 2)
        self.assertAlmostEqual(r["net_buoyancy"], tz_bottom, delta=1e-6)
        self.assertAlmostEqual(r["cable_length"], (lift - tz_bottom) / w, delta=1e-5)
        x_exact = drag / w * (math.asinh(lift / drag) - math.asinh(tz_bottom / drag))
        self.assertAlmostEqual(r["drift"], x_exact, delta=1e-3)

    def test_force_balance_with_wind(self):
        r = ap.solve_tether_equilibrium(5.0, 0.58, lambda z: 0.14 + 0.0002 * z, 0.005, 0.00025, 100.0)
        self.assertAlmostEqual(r["horizontal"], 0.58 + r["cable_drag_h"], places=9)
        self.assertAlmostEqual(5.0, r["net_buoyancy"] + r["cable_weight"] + r["cable_drag_v"], places=6)

    def test_overweight_is_not_flyable(self):
        self.assertFalse(ap.solve_tether_equilibrium(-0.01, 0.1, 0.05, 0.005, 0.0002, 100.0)["flyable"])

    def test_cable_too_heavy_grounds(self):
        r = ap.solve_tether_equilibrium(0.3, 0.2, 0.1, 0.006, 0.003, 100.0)
        self.assertFalse(r["flyable"])


class TetherPathTests(unittest.TestCase):
    def test_path_runs_from_balloon_to_anchor(self):
        from aerostat_physics import solve_tether_equilibrium
        result = solve_tether_equilibrium(1.0, 2.0, 0.05, 0.006, 0.0003, 100.0, 1.2, 400)
        self.assertTrue(result["flyable"])
        path = result["path"]
        self.assertEqual(path[0], (0.0, 100.0))
        self.assertAlmostEqual(path[-1][1], 0.0, places=9)
        self.assertAlmostEqual(path[-1][0], result["drift"], places=9)
        heights = [z for _, z in path]
        self.assertEqual(heights, sorted(heights, reverse=True))
        self.assertLess(len(path), 400)


class HeliumPrechargeTests(unittest.TestCase):
    def test_high_pressure_helium_compressibility_z(self):
        z_14mpa = ap.helium_compressibility_z(14101.325, 20.0, "氦气")
        self.assertGreater(z_14mpa, 1.06)
        self.assertLess(z_14mpa, 1.08)
        z_low = ap.helium_compressibility_z(101.325, 20.0, "氦气")
        self.assertAlmostEqual(z_low, 1.0, places=3)

    def test_altitude_and_temperature_effects_on_40l_bottles(self):
        sea_20 = ap.calculate_initial_helium_charge(
            500.0, field_altitude_m=0.0, fill_temp_c=20.0, fill_overpressure_kpa=0.6,
            bottle_pressure_mpa=14.0, residual_pressure_mpa=0.5, loss_margin_pct=5.0,
        )
        # 海平面 40L 14 MPa（留 0.5 MPa 残压）单瓶约 4.6～4.8 Nm³，500 m³（含 5% 损耗）约需 100～110 瓶
        self.assertGreater(sea_20["bottle_usable_nm3"], 4.5)
        self.assertLess(sea_20["bottle_usable_nm3"], 4.9)
        self.assertEqual(sea_20["bottles_required"], math.ceil(sea_20["bottles_exact"]))

        # 高海拔（3000 m）气压显著降低：同几何体积所需标方与 40L 气瓶数显著减少，单瓶现场产出显著增大
        high_20 = ap.calculate_initial_helium_charge(
            500.0, field_altitude_m=3000.0, fill_temp_c=20.0, fill_overpressure_kpa=0.6,
            bottle_pressure_mpa=14.0, residual_pressure_mpa=0.5, loss_margin_pct=5.0,
        )
        self.assertGreater(high_20["bottle_usable_site_m3"], sea_20["bottle_usable_site_m3"] * 1.35)
        self.assertLess(high_20["bottles_required"], sea_20["bottles_required"])

        # 低温充气（-10 ℃）囊内气体更密，所需 40L 气瓶数多于 20 ℃
        sea_cold = ap.calculate_initial_helium_charge(
            500.0, field_altitude_m=0.0, fill_temp_c=-10.0, fill_overpressure_kpa=0.6,
            bottle_pressure_mpa=14.0, residual_pressure_mpa=0.5, loss_margin_pct=5.0,
        )
        self.assertGreater(sea_cold["bottles_exact"], sea_20["bottles_exact"] * 1.08)

        # 充氦尾翼与滞空逸出补气
        with_tail_leak = ap.calculate_initial_helium_charge(
            500.0, field_altitude_m=0.0, fill_temp_c=20.0, extra_gas_volume_m3=30.0, leak_volume_m3=25.0,
        )
        self.assertGreater(with_tail_leak["bottles_required"], sea_20["bottles_required"])
        self.assertGreater(with_tail_leak["makeup_bottles"], 0)
        self.assertIsNone(ap.calculate_initial_helium_charge(500.0, 0.0, 20.0, gas_type="热空气"))


if __name__ == "__main__":
    unittest.main()
