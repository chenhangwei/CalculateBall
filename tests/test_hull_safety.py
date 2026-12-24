"""排气阀、压力系统故障、裂口容限、雨雪冰与湿度。"""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import check_matrix  # noqa: E402
import guidance  # noqa: E402
import hull_safety  # noqa: E402
from aerostat_model import analyze, overall_status  # noqa: E402
from test_model import sphere_inputs  # noqa: E402
from weather_loads import WeatherInputs, hull_loads, vapour_density_deficit  # noqa: E402


def cell(inp, res, row, case):
    rows = {key: by_case for key, _, by_case in check_matrix.build_matrix(inp, res)["rows"]}
    return rows[row][case]


class ExhaustValveTests(unittest.TestCase):
    def test_valve_of_the_suggested_size_passes_and_a_smaller_one_fails_the_design(self):
        inp = sphere_inputs(overpressure_kpa=0.8, auto_superheat=True)
        need = analyze(inp)["valve"]["required_diameter_m"]
        inp.valve_diameter_m = need
        self.assertTrue(analyze(inp)["valve"]["ok"])
        inp.valve_diameter_m = need * 0.9
        res = analyze(inp)
        self.assertEqual(overall_status(res)["state"], "fail")
        self.assertEqual(cell(inp, res, "valve", "work").state, "fail")
        self.assertTrue(any(a["row"] == "valve" and a["steps"]
                            for a in guidance.next_actions(check_matrix.build_matrix(inp, res), inp, res)))

    def test_runaway_fan_can_govern_the_valve(self):
        base = dict(volume_m3=500.0, altitude_m=0.0, target_height_m=100.0, operating_kpa=0.8, climb_speed=0.5)
        calm = hull_safety.exhaust_valve(**base)
        fan = hull_safety.exhaust_valve(fan_q_m3_h=5000.0, **base)
        self.assertEqual(fan["q_req_m3_h"], 5000.0)
        self.assertGreater(fan["required_diameter_m"], calm["required_diameter_m"])


class PressureFaultTests(unittest.TestCase):
    FILM = {"operating_kpa": 0.8, "hydrostatic_head_kpa": 0.0, "top_sf": 4.0}

    def test_margins_follow_hydrostatics(self):
        faults = hull_safety.pressure_faults(0.0, 15.0, 100.0, self.FILM, 0.3)
        # 海平面每米约 12.01 Pa；800 → 300 Pa 可下降约 41.6 m，800 → 3200 Pa 可上升约 200 m
        self.assertAlmostEqual(faults["descent_margin_m"], 500.0 / 12.013, delta=0.1)
        self.assertAlmostEqual(faults["climb_margin_m"], 2400.0 / 12.013, delta=0.3)
        self.assertEqual(faults["warnings"], [])

    def test_warns_when_stuck_valves_or_runaway_fan_can_burst_the_hull(self):
        faults = hull_safety.pressure_faults(0.0, 15.0, 500.0, self.FILM, 0.3, fan_p_max_kpa=2.0)
        self.assertEqual(len(faults["warnings"]), 2)
        self.assertAlmostEqual(faults["fan_burst_sf"], 1.6)


class SlitTests(unittest.TestCase):
    def test_hedgepeth_known_values(self):
        self.assertAlmostEqual(hull_safety.hedgepeth_factor(1), 4.0 / 3.0)
        self.assertAlmostEqual(hull_safety.hedgepeth_factor(2), 1.6)

    def test_critical_slit_is_where_stress_concentration_reaches_base_fabric_margin(self):
        tear = hull_safety.slit_tolerance(4.0, 0.8, 10.0)
        broken = round(tear["critical_mm"])   # 10 根/cm → 1 根/mm
        self.assertLessEqual(hull_safety.hedgepeth_factor(broken), 5.0)
        self.assertGreater(hull_safety.hedgepeth_factor(broken + 1), 5.0)


class WeatherTests(unittest.TestCase):
    def test_hull_loads_scale_with_area(self):
        area = math.pi * 100.0
        loads = hull_loads(WeatherInputs("aloft", 0.2, 2.0, 150.0, 1.0), "sphere", area)
        self.assertAlmostEqual(loads["rain"], area / 2 * 0.2)
        self.assertAlmostEqual(loads["snow"], math.pi * 25.0 * 0.75 * 0.02 * 150.0)
        self.assertAlmostEqual(loads["ice"], area / 2 * 0.001 * 900.0)

    def test_snow_beyond_net_lift_fails_and_allowed_depth_is_the_boundary(self):
        res = analyze(sphere_inputs(weather=WeatherInputs("ground")))
        self.assertEqual(res["weather"]["failures"], [])
        allowed = res["weather"]["ground"]["allowed_snow_cm"]
        inp = sphere_inputs(weather=WeatherInputs("ground", snow_depth_cm=allowed * 1.01))
        res = analyze(inp)
        self.assertEqual(overall_status(res)["state"], "fail")
        self.assertEqual(cell(inp, res, "weather", "mooring").state, "fail")

    def test_icing_aloft_grounds_the_tether_but_moored_only_use_is_not_judged_on_it(self):
        ice = dict(rain_film_mm=0.0, snow_depth_cm=0.0, ice_mm=3.0)
        inp = sphere_inputs(fixed_mass=250.0, weather=WeatherInputs("aloft", **ice))
        res = analyze(inp)
        self.assertTrue(any("升空覆冰" in text for text in res["weather"]["failures"]))
        self.assertEqual(cell(inp, res, "weather", "work").state, "fail")
        res = analyze(sphere_inputs(fixed_mass=250.0, weather=WeatherInputs("ground", **ice)))
        self.assertFalse(any("升空" in text for text in res["weather"]["failures"]))

    def test_undeclared_use_is_flagged_without_blocking(self):
        inp = sphere_inputs(weather=WeatherInputs())
        res = analyze(inp)
        self.assertEqual(cell(inp, res, "weather", "work").state, "warn")
        self.assertFalse(any("雨雪冰" in text for text in overall_status(res)["failures"]))


class HumidityTests(unittest.TestCase):
    def test_saturated_air_deficit_matches_reference(self):
        # 30 ℃ 饱和水汽压 4.24 kPa（气象用表），海平面
        self.assertAlmostEqual(vapour_density_deficit(30.0, 100.0, 101.325), 0.378 * 4.243 / 101.325, places=4)

    def test_humidity_lowers_design_lift_and_keeps_the_breakdown_closed(self):
        dry, wet = (analyze(sphere_inputs(humidity_pct=h))["gas"] for h in (0.0, 90.0))
        self.assertLess(wet["lift_governing_kg"], dry["lift_governing_kg"])
        self.assertEqual(wet["lift_max_kg"], dry["lift_max_kg"])
        total = wet["field_total_lift_kg"] + sum(delta for _, _, delta in wet["lift_steps"])
        self.assertAlmostEqual(total, wet["lift_governing_kg"], places=6)


if __name__ == "__main__":
    unittest.main()
