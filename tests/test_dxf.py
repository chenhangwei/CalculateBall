import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import aerostat_tail as tail  # noqa: E402
import dxf_export  # noqa: E402
from Airship import Airship, HULL_PROFILE_OPTIONS  # noqa: E402


class HullProfilesAndDxfTests(unittest.TestCase):
    def test_four_hull_profiles_ordering(self):
        vols = {}
        cps = {}
        for prof in HULL_PROFILE_OPTIONS:
            ship = Airship(20.0, 0.30, 0.30, 24, 0.02, profile=prof)
            vols[prof] = ship.calculate_volume()
            cps[prof] = ship.prismatic_coeff()
            self.assertGreater(ship.calculate_surface_area(), 0.0)
            self.assertGreater(ship.meridian_length(), 20.0)
            self.assertTrue(0.35 * 20.0 < ship.buoyancy_center() < 0.55 * 20.0)
            self.assertEqual(len(ship.profile_points(161)), 161)

        # 饱满度：TCOM / GNVR > 半椭球 > NPL
        p_ell, p_tcom, p_npl, p_gnvr = HULL_PROFILE_OPTIONS
        self.assertGreater(cps[p_tcom], cps[p_ell])
        self.assertGreater(cps[p_gnvr], cps[p_ell])
        self.assertGreater(cps[p_ell], cps[p_npl])

    def test_trim_aoa_solver_and_bending_capacity(self):
        # 拉点越靠后（x_tether > x_cb），尾部被下拉产生更大抬头力矩，平衡配平攻角越大
        aoa_front = tail.solve_trim_aoa(
            1500.0, 35.0, 9.0, x_cb=15.0, x_tether=14.0,
            net_lift_kn=4.0, q_kpa=0.25, drag_kn=5.0,
            fin_cl_eff_area=220.0, lever=13.0, munk_vol_factor=800.0,
        )
        aoa_back = tail.solve_trim_aoa(
            1500.0, 35.0, 9.0, x_cb=15.0, x_tether=16.5,
            net_lift_kn=4.0, q_kpa=0.25, drag_kn=5.0,
            fin_cl_eff_area=220.0, lever=13.0, munk_vol_factor=800.0,
        )
        self.assertGreater(aoa_back, aoa_front)
        self.assertGreater(tail.hull_bending_capacity(1.0, 2.0), 7.0 * tail.hull_bending_capacity(1.0, 1.0))

    def test_dxf_export_airship_and_sphere(self):
        ship = Airship(16.0, 0.30, 0.30, 24, 0.02, profile="TCOM 系留泪滴型")
        shape = {
            "kind": "airship", "a1": ship.a1, "a2": ship.a2, "b": ship.b,
            "fin_count": 3, "span": 2.4, "chord": 2.2, "planform": 15.8,
            "root_chord": 2.93, "tip_chord": 1.47, "mac": 2.28,
            "taper_ratio": 0.50, "sweep_deg": 25.0, "airfoil": "NACA 0015",
            "layout": "倒 Y 型 (3片120°)", "thickness": 0.15, "aux_h": 0.8,
            "hull_profile": ship.profile, "hull_pts": ship.profile_points(161),
            "cp": ship.prismatic_coeff(), "x_cb": ship.buoyancy_center(), "x_tether": 6.4,
        }
        dxf_str = dxf_export.build_airship_dxf(shape, title="测试飞艇")
        self.assertIn("$ACADVER\n1\nAC1009", dxf_str)
        self.assertIn("$DWGCODEPAGE\n3\nANSI_936", dxf_str)
        self.assertIn("gbcbig.shx", dxf_str)
        self.assertIn("$INSUNITS\n70\n4", dxf_str)
        # 确保可按 gb18030 无损编码写入供 AutoCAD/中望/浩辰正确显示中文
        self.assertEqual(dxf_str.encode("gb18030").decode("gb18030"), dxf_str)
        for layer in ("HULL_PROFILE", "AUX_AIRBAG", "FIN_SIDE", "FIN_PLANFORM", "AIRFOIL_SECTION",
                      "GORE_PATTERN", "GORE_CUT_LINE", "CENTERLINE", "DIMENSIONS_TEXT"):
            self.assertIn(layer, dxf_str)
        self.assertIn("16000.000", dxf_str)  # 1:1 毫米全长坐标
        self.assertTrue(dxf_str.strip().endswith("EOF"))

        sph_dxf = dxf_export.build_sphere_dxf({"a": 5.0, "b": 5.0, "aux_h": 1.2, "divide_n": 24}, title="测试气球")
        self.assertIn("HULL_PROFILE", sph_dxf)
        self.assertIn("AUX_AIRBAG", sph_dxf)
        self.assertIn("GORE_PATTERN", sph_dxf)
        self.assertIn("GORE_CUT_LINE", sph_dxf)
        self.assertIn("5000.000", sph_dxf)
        self.assertTrue(sph_dxf.strip().endswith("EOF"))

        # 飞艇前后双副气囊在 AUX_AIRBAG 图层应输出 2 段拱形隔膜
        dual_dxf = dxf_export.build_airship_dxf({**shape, "ballonet_layout": "dual"}, title="双副气囊飞艇")
        self.assertEqual(dual_dxf.count("0\nPOLYLINE\n8\nAUX_AIRBAG\n"), 2)


if __name__ == "__main__":
    unittest.main()
