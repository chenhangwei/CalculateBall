"""误差传播、实测反推，以及与公开型号的量级对照。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import credibility  # noqa: E402
from aerostat_model import CableSpec, _evaluate_case, analyze  # noqa: E402
from aerostat_physics import KGF_PER_KN, calculate_buoyant_lift  # noqa: E402
from aerostat_wind import WindField  # noqa: E402
from Airship import Airship  # noqa: E402
from test_model import sphere_inputs  # noqa: E402

CABLE = CableSpec(diameter_m=0.008, unit_weight_kg_m=0.04, breaking_force_kn=60.0)


class UncertaintyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inp = sphere_inputs(cable=CABLE, film_strength_n5cm=3000.0, overpressure_kpa=0.8)
        cls.res = analyze(cls.inp)
        cls.result = credibility.uncertainty(cls.inp, cls.res, samples=60)

    def test_nominal_matches_the_design_calculation_and_lies_inside_the_band(self):
        rows = {row["key"]: row for row in self.result["outputs"]}
        self.assertAlmostEqual(rows["work_cable_sf"]["nominal"], self.res["work"]["cable_sf"], delta=0.02)
        self.assertAlmostEqual(rows["surv_cable_sf"]["nominal"], self.res["survival"]["cable_sf"], delta=0.02)
        for row in rows.values():
            self.assertLess(row["p5"], row["nominal"])
            self.assertGreater(row["p95"], row["nominal"])

    def test_wind_is_felt_twice_as_strongly_as_drag_per_percent(self):
        effects = {e["key"]: e["changes"]["work_peak"][1] / e["range"] for e in self.result["effects"]}
        self.assertGreater(effects["wind"], 1.5 * effects["drag"])

    def test_zero_ranges_collapse_to_the_nominal_design(self):
        flat = credibility.uncertainty(self.inp, self.res, {key: 0.0 for key, *_ in credibility.PARAMETERS}, samples=5)
        for row in flat["outputs"]:
            self.assertAlmostEqual(row["p5"], row["p95"])
        # 该算例生存风缆绳安全系数 2.16 < 2.5：标称即不合格
        self.assertEqual((flat["work_fail"], flat["survival_fail"]), (0.0, 1.0))


class CalibrationTests(unittest.TestCase):
    def synthetic(self, drag_factor, speed=10.0):
        """用已知阻力倍数的模型生成“实测”锚点拉力与角度。"""
        inp = sphere_inputs(cable=CABLE)
        res = analyze(inp, compute_max_wind=False)
        truth = sphere_inputs(cable=CABLE, drag_area=inp.drag_area * drag_factor)
        field = WindField(inp.work_wind, inp.altitude, inp.field_temp_c, inp.terrain)
        field = field.scaled(speed / field.profile.speed(10.0))
        mean = _evaluate_case(truth, res["static_net_kn"], field, 4.0, True)["mean"]
        return inp, res, mean["anchor_tension"] * KGF_PER_KN, mean["angle_deg"]

    def test_recovers_a_known_drag_error_and_leaves_lift_alone(self):
        inp, res, tension, angle = self.synthetic(1.3)
        fit = credibility.calibrate(inp, res, 10.0, tension, angle)
        self.assertAlmostEqual(fit["drag_ratio"], 1.3, delta=0.01)
        self.assertAlmostEqual(fit["lift_error_kgf"], 0.0, delta=1.0)

    def test_impossible_measurements_give_no_answer(self):
        inp, res, _, _ = self.synthetic(1.0)
        self.assertIsNone(credibility.calibrate(inp, res, 10.0, 1.0, 2.0))
        self.assertIsNone(credibility.calibrate(inp, res, 0.0, 300.0, 50.0))


class PublicDataScaleTests(unittest.TestCase):
    """公开资料只有概略指标，仅检查量级，不能证明精度。"""

    def test_tars_420k_can_lift_its_published_payload_to_its_published_height(self):
        # 维基百科 TARS 条目：载荷 1000 kg，升空最高 4600 m，缆长 7600 m；420K 指容积 42 万 ft³
        volume = 420000 * 0.0283168
        gross = calculate_buoyant_lift(volume, 4600.0, "氦气", purity_percent=97.0)
        surface = Airship(63.0, 0.30, 0.30, 24, 40.0, profile="TCOM 系留泪滴型").calculate_surface_area()
        left_for_structure_and_tether = gross - 1000.0 - 0.35 * surface   # 蒙皮按 0.35 kg/m²
        self.assertGreater(left_for_structure_and_tether, 0.0)
        # 余量若超过毛浮力的 80%，说明浮力模型明显偏大
        self.assertLess(left_for_structure_and_tether, 0.8 * gross)


if __name__ == "__main__":
    unittest.main()
