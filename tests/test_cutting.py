"""智能缝制与开片计算单元测试。"""
import unittest

import aerostat_cutting


class CuttingTests(unittest.TestCase):
    def test_recommend_divide_respects_roll_width_and_even(self):
        # D = 10 m, pi*D = 31.416 m; roll = 1.50 m, sew = 40 mm, trim = 0.02 m -> usable = 1.44 m
        # ceil(31.416 / 1.44) = 22 -> aligns to 24
        n = aerostat_cutting.recommend_divide_by_roll_width(10.0, 1.50, 40.0)
        self.assertEqual(n % 2, 0)
        plan = aerostat_cutting.calculate_cutting_plan(10.0, 15.7, 314.16, 15.0, n, 40.0, roll_width_m=1.50)
        self.assertTrue(plan["fits_roll"])
        self.assertLessEqual(plan["blank_gore_width_m"], 1.50)

    def test_narrow_roll_increases_divide_number(self):
        n_wide = aerostat_cutting.recommend_divide_by_roll_width(10.0, 2.20, 40.0)
        n_narrow = aerostat_cutting.recommend_divide_by_roll_width(10.0, 1.35, 40.0)
        self.assertGreater(n_narrow, n_wide)

    def test_over_width_detected_when_divide_too_small(self):
        plan = aerostat_cutting.calculate_cutting_plan(10.0, 15.7, 314.16, 10.0, 12, 40.0, roll_width_m=1.50)
        self.assertFalse(plan["fits_roll"])
        self.assertGreater(plan["blank_gore_width_m"], 1.50)

    def test_generate_gore_pattern_accuracy_and_biaxial_preshrink(self):
        import math
        r = 5.0
        pts = [(-r * math.cos(math.pi * i / 120.0), r * math.sin(math.pi * i / 120.0)) for i in range(121)]
        gore0 = aerostat_cutting.generate_gore_pattern(pts, divide_n=16, sew_width_mm=40.0)
        # 球体子午线长 = πR，16 瓣总净面积 ≈ 4πR²
        self.assertAlmostEqual(gore0["meridian_inflated_m"], math.pi * r, delta=0.02)
        self.assertAlmostEqual(gore0["net_area_m2"] * 16.0, 4.0 * math.pi * r * r, delta=0.5)
        self.assertAlmostEqual(gore0["max_net_width_m"], 2.0 * math.pi * r / 16.0, places=4)
        self.assertAlmostEqual(gore0["max_cut_width_m"] - gore0["max_net_width_m"], 0.04, places=6)

        # 双轴预缩补偿后，裁剪长度与净瓣宽均应按 1/(1+ε) 严格缩小
        gore_comp = aerostat_cutting.generate_gore_pattern(pts, divide_n=16, sew_width_mm=40.0,
                                                           warp_strain=0.01, weft_strain=0.02)
        self.assertAlmostEqual(gore_comp["meridian_cut_m"], gore0["meridian_inflated_m"] / 1.01, places=5)
        self.assertAlmostEqual(gore_comp["max_net_width_m"], gore0["max_net_width_m"] / 1.02, places=5)


if __name__ == "__main__":
    unittest.main()
