import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from Airship import Airship  # noqa: E402
from Sphere import Sphere, simpson  # noqa: E402

PI = math.pi


class SphereGeometryTests(unittest.TestCase):
    def test_volume_area_windward(self):
        s = Sphere(10, 1, 32, 40)
        self.assertAlmostEqual(s.Calculate_volume(), 4 / 3 * PI * 125, places=9)
        self.assertAlmostEqual(s.Calculate_surface_area(), 4 * PI * 25, places=6)
        self.assertAlmostEqual(s.Calculate_windwardArea(), PI * 25, places=9)

    def test_aux_cap_volume_equals_ratio_times_total_volume(self):
        for ratio_axis in (1.0, 0.7, 1.3):
            s = Sphere(10, ratio_axis, 32, 40)
            for r in (0.05, 0.08, 0.3, 0.6):
                _, h = s.auxiliary_geometry(r)
                self.assertAlmostEqual(s._cap_volume(h), r * s.Calculate_volume(), places=7)

    def test_sphere_cap_area_is_2_pi_R_h(self):
        s = Sphere(10, 1, 32, 40)
        area, h = s.auxiliary_geometry(0.08)
        self.assertAlmostEqual(area, 2 * PI * 5 * h, places=3)
        self.assertAlmostEqual(h, 1.74, delta=0.01)
        self.assertAlmostEqual(area, 54.6, delta=0.1)

    def test_cap_area_of_full_ellipsoid_is_surface_area(self):
        s = Sphere(10, 0.7, 32, 40)
        self.assertAlmostEqual(s._cap_lateral_area(2 * s.a), s.Calculate_surface_area(), delta=0.01 * s.Calculate_surface_area())

    def test_meridian_length_of_oblate_ellipsoid(self):
        s = Sphere(10, 0.7, 32, 40)
        self.assertAlmostEqual(s.meridian_length(), 13.46, delta=0.01)
        self.assertAlmostEqual(Sphere(10, 1, 32, 40).meridian_length(), PI * 5, places=9)


class AirshipGeometryTests(unittest.TestCase):
    def setUp(self):
        self.ship = Airship(32, 0.25, 0.3, 24, 40)

    def test_volume_and_surface_area(self):
        v = 2 / 3 * PI * 4 ** 2 * 32
        self.assertAlmostEqual(self.ship.calculate_volume(), v, places=9)
        # 与数值积分对照：绕长轴旋转体表面积
        def surface(a, b):
            return 2 * simpson(lambda x: 2 * PI * b * math.sqrt(max(1 - x * x / (a * a), 0)) *
                               math.sqrt(1 + (b * x / (a * a)) ** 2 / max(1 - x * x / (a * a), 1e-12)), 0, a * (1 - 1e-9), 20000) / 2
        numeric = surface(self.ship.a1, 4) + surface(self.ship.a2, 4)
        self.assertAlmostEqual(self.ship.calculate_surface_area(), numeric / 1.0, delta=0.01 * numeric)

    def test_aux_cap_volume_equals_ratio_times_total_volume(self):
        for r in (0.05, 0.08, 0.3, 0.6):
            _, h = self.ship.auxiliary_geometry(r)
            self.assertAlmostEqual(self.ship._cap_volume(h), r * self.ship.calculate_volume(), places=7)

    def test_cap_area_of_full_height_is_surface_area(self):
        s = self.ship
        full = s._half_spheroid_cap_area(s.a1, s.b, 2 * s.b) + s._half_spheroid_cap_area(s.a2, s.b, 2 * s.b)
        self.assertAlmostEqual(full, s.calculate_surface_area(), delta=0.005 * full)

    def test_sphere_limit_of_airship_cap_area(self):
        # a1 = a2 = b 时退化为球：帽面积 2πRh
        ship = Airship(8, 1.0, 0.5, 24, 40)
        _, h = ship.auxiliary_geometry(0.1)
        area = ship._half_spheroid_cap_area(4, 4, h) * 2
        self.assertAlmostEqual(area, 2 * PI * 4 * h, delta=0.002 * area)

    def test_aux_values_for_reference_airship(self):
        area, h = self.ship.auxiliary_geometry(0.08)
        self.assertGreater(h, 0)
        self.assertAlmostEqual(self.ship._cap_volume(h), 0.08 * self.ship.calculate_volume(), places=7)
        self.assertGreater(area, 0)

    def test_zero_ratio(self):
        self.assertEqual(self.ship.auxiliary_geometry(0), (0.0, 0.0))
        self.assertEqual(Sphere(10, 1, 32, 40).auxiliary_geometry(0), (0.0, 0.0))

    def test_non_ellipsoid_profiles_aux_volume_and_membrane_stress(self):
        from aerostat_model import revolution_membrane_stress
        for prof in ("TCOM 系留泪滴型（适合系留飞艇）", "NPL 经典低阻型（适合飞行飞艇）", "GNVR 工业组合型（适合大载重系留/运输）"):
            sh = Airship(30, 0.30, 0.35, 32, 40, profile=prof)
            area, h = sh.auxiliary_geometry(0.20)
            self.assertGreater(area, 0.0)
            self.assertGreater(h, 0.0)
            self.assertAlmostEqual(sh._cap_volume(h), 0.20 * sh.calculate_volume(), delta=0.005 * sh.calculate_volume())
        # GNVR 含圆柱段，圆柱段环向膜应力应精确等于 p·R
        gnvr = Airship(30, 0.30, 0.40, 32, 40, profile="GNVR 工业组合型（适合大载重系留/运输）")
        p_kpa = 0.5
        ms = revolution_membrane_stress(gnvr.radius_at, -gnvr.a1, gnvr.a2, p_kpa)
        self.assertAlmostEqual(ms["max"], p_kpa * gnvr.b, delta=0.01 * p_kpa * gnvr.b)

    def test_sphere_diaphragm_ballonet_and_airship_dual_ballonet_spec(self):
        # 球体共壳对称翻折隔膜：2 * V_cap(h_s) == ratio * V，顶高 2*h_s，接缝周长 2*pi*r_s
        sph = Sphere(10.0, 1.0, 32, 40)
        spec = sph.diaphragm_ballonet_spec(0.25)
        self.assertAlmostEqual(spec["volume_m3"], 0.25 * sph.Calculate_volume(), delta=1e-2)
        self.assertAlmostEqual(spec["crown_height_m"], 2.0 * spec["seam_height_m"], places=5)
        self.assertAlmostEqual(spec["seam_perimeter_m"], 2.0 * PI * spec["seam_radius_m"], places=5)
        self.assertGreater(spec["diaphragm_area_m2"], 0.0)
        self.assertEqual(sph.diaphragm_ballonet_spec(0.0)["volume_m3"], 0.0)

        # 飞艇单囊 vs 前后双囊
        ship = Airship(30.0, 0.30, 0.35, 32, 40)
        s_single = ship.ballonet_layout_spec(0.25, layout="single", unit_lift_kg_m3=1.02)
        s_dual = ship.ballonet_layout_spec(0.25, layout="dual", unit_lift_kg_m3=1.02)
        self.assertEqual(s_single["trim_moment_knm"], 0.0)
        self.assertEqual(s_single["area_factor"], 1.0)
        self.assertGreater(s_dual["trim_moment_knm"], 0.0)
        self.assertGreater(s_dual["area_factor"], 1.0)
        self.assertAlmostEqual(s_dual["fore_vol_m3"] + s_dual["aft_vol_m3"], s_dual["volume_m3"], places=5)
        self.assertGreater(s_dual["diaphragm_area_m2"], s_single["diaphragm_area_m2"])

    def test_sphere_inverted_melon_net_bag_spec(self):
        # 10 m 球体，默认 24 开片，菱形网格边长 0.8 m，缆绳米重 0.015 kg/m、直径 4 mm
        sph = Sphere(10.0, 1.0, 24, 40)
        ns = sph.net_bag_spec(rope_unit_weight_kg_m=0.015, rope_diameter_mm=4.0)
        self.assertEqual(ns["gores"], 24)
        self.assertEqual(ns["ring_knots"], 24)
        self.assertAlmostEqual(ns["mesh_side_m"], 0.8, places=6)
        self.assertTrue(ns["cover_ok"])
        self.assertGreater(ns["cover_height_ratio"], 2.0 / 3.0)
        self.assertGreater(ns["cover_arc_ratio"], 2.0 / 3.0)
        self.assertGreater(ns["total_length_m"], 200.0)
        self.assertAlmostEqual(ns["total_weight_kg"], ns["total_length_m"] * 0.015, places=6)

        # 手动指定过小纵向结（如 4 结）应判定包覆不足 2/3
        short_ns = sph.net_bag_spec(gores=16, mesh_side_m=0.8, axial_knots=4, rope_unit_weight_kg_m=0.015)
        self.assertEqual(short_ns["ring_knots"], 16)
        self.assertFalse(short_ns["cover_ok"])


if __name__ == "__main__":
    unittest.main()
