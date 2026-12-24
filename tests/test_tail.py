import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import aerostat_tail as tail  # noqa: E402
import aerostat_wind as aw  # noqa: E402


def design(**overrides):
    length, diameter = 32.0, 8.0
    volume = math.pi / 6.0 * diameter * diameter * length
    params = dict(volume=volume, length=length, diameter=diameter, hull_surface=650.0, tail_wetted_area=200.0,
                  fin_count=4, aspect_ratio=1.0, thickness_ratio=0.15, speed=10.0, density=1.2, temp_c=15.0,
                  hull_axial_area=3.0, aoa_deg=5.0)
    params.update(overrides)
    return tail.design_tail(**params)


class MunkTests(unittest.TestCase):
    def test_sphere_limit_and_reference_values(self):
        k1, k2 = tail.munk_factors(1.05)
        self.assertAlmostEqual(k1, 0.5, delta=0.04)
        self.assertAlmostEqual(k2, 0.5, delta=0.04)
        k1, k2 = tail.munk_factors(4.0)
        self.assertAlmostEqual(k1, 0.082, delta=0.005)
        self.assertAlmostEqual(k2, 0.86, delta=0.01)

    def test_slender_body_limits(self):
        k1, k2 = tail.munk_factors(20.0)
        self.assertLess(k1, 0.02)
        self.assertGreater(k2, 0.95)


class FinTests(unittest.TestCase):
    def test_lift_slope_increases_with_aspect_ratio_and_stays_below_two_pi(self):
        values = [tail.fin_lift_slope(ar) for ar in (0.5, 1.0, 1.5, 2.0, 4.0)]
        self.assertEqual(values, sorted(values))
        self.assertLess(values[-1], 2 * math.pi)
        self.assertAlmostEqual(tail.fin_lift_slope(1.0), 2.60, delta=0.02)

    def test_profile_drag_matches_the_usual_order_of_magnitude(self):
        self.assertGreater(tail.fin_profile_cd(3e6, 0.15), 0.008)
        self.assertLess(tail.fin_profile_cd(3e6, 0.15), 0.015)
        self.assertGreater(tail.fin_profile_cd(3e6, 0.25), tail.fin_profile_cd(3e6, 0.10))

    def test_geometry_is_consistent(self):
        result = design()
        self.assertAlmostEqual(result["planform"], 100.0, places=9)
        self.assertAlmostEqual(result["span"] * result["chord"] * 4, result["planform"], places=9)
        self.assertAlmostEqual(result["span"] ** 2 / (result["planform"] / 4), 1.0, places=9)


class AeroTests(unittest.TestCase):
    def test_zero_angle_gives_no_lift_and_no_extra_drag(self):
        result = design(aoa_deg=0.0)
        self.assertEqual(result["lift_area"], 0.0)
        self.assertEqual(result["drag_extra_area"], 0.0)

    def test_lift_grows_with_angle_and_extra_drag_is_positive(self):
        low, high = design(aoa_deg=3.0), design(aoa_deg=10.0)
        self.assertGreater(high["lift_area"], low["lift_area"])
        self.assertGreater(low["lift_area"], 0.0)
        self.assertGreater(high["drag_extra_area"], 0.0)

    def test_force_decomposition(self):
        result = design(aoa_deg=8.0)
        alpha = math.radians(8.0)
        axial = 3.0 + result["profile_area"]
        self.assertAlmostEqual(result["lift_area"], result["normal_area"] * math.cos(alpha) - axial * math.sin(alpha), places=9)
        self.assertAlmostEqual(result["drag_extra_area"],
                               axial * (math.cos(alpha) - 1.0) + result["normal_area"] * math.sin(alpha), places=9)

    def test_fins_dominate_at_small_angle_and_hull_terms_scale_correctly(self):
        small = design(aoa_deg=4.0)
        self.assertGreater(small["fin_normal_area"], small["hull_normal_area"])
        self.assertGreater(small["hull_potential_area"], 0.0)
        self.assertAlmostEqual(small["hull_normal_area"], small["hull_potential_area"] + small["hull_crossflow_area"], places=9)
        double = design(aoa_deg=8.0)
        # 横流项 ∝ sin²α（约 4 倍），势流项 ∝ sin2α·cos(α/2)（约 2 倍）
        self.assertAlmostEqual(double["hull_crossflow_area"] / small["hull_crossflow_area"], 4.0, delta=0.15)
        self.assertAlmostEqual(double["hull_potential_area"] / small["hull_potential_area"], 2.0, delta=0.1)

    def test_bigger_fins_give_more_lift_and_drag(self):
        small, big = design(tail_wetted_area=100.0), design(tail_wetted_area=300.0)
        self.assertGreater(big["lift_area"], small["lift_area"])
        self.assertGreater(big["profile_area"], small["profile_area"])

    def test_manual_tail_drag_overrides_the_model(self):
        auto = design()
        manual = design(manual_tail_cd=0.02)
        self.assertEqual(manual["cd_tail"], 0.02)
        self.assertAlmostEqual(manual["profile_area"], 0.02 * auto["planform"], places=9)
        self.assertEqual(manual["cd_tail_auto"], auto["cd_tail_auto"])

    def test_stability_moment_ratio_increases_with_fin_area(self):
        self.assertGreater(design(tail_wetted_area=400.0)["moment_ratio"], design(tail_wetted_area=100.0)["moment_ratio"])

    def test_tethered_stability_uses_tether_pivot_and_sm(self):
        free_r = tail.design_tail_v23(
            volume=1500.0, length=35.0, diameter=9.8, hull_surface=700.0, area_ratio_v23=0.42,
            fin_count=4, aspect_ratio=1.0, thickness_ratio=0.15, speed=15.0, density=1.225,
            temp_c=20.0, hull_axial_area=3.0, aoa_deg=5.0, taper_ratio=0.55, sweep_deg=42.0,
            fin_pos_ratio=0.80,
        )
        tether_ok = tail.design_tail_v23(
            volume=1500.0, length=35.0, diameter=9.8, hull_surface=700.0, area_ratio_v23=0.42,
            fin_count=4, aspect_ratio=1.0, thickness_ratio=0.15, speed=15.0, density=1.225,
            temp_c=20.0, hull_axial_area=3.0, aoa_deg=5.0, taper_ratio=0.55, sweep_deg=42.0,
            fin_pos_ratio=0.80, tether_pos_ratio=0.40,
        )
        self.assertGreater(tether_ok["moment_ratio"], free_r["moment_ratio"])
        self.assertEqual(free_r["level"], "bad")

        big_fins = tail.design_tail_v23(
            volume=1500.0, length=35.0, diameter=9.8, hull_surface=700.0, area_ratio_v23=0.8,
            fin_count=4, aspect_ratio=1.0, thickness_ratio=0.15, speed=15.0, density=1.225,
            temp_c=20.0, hull_axial_area=3.0, aoa_deg=5.0, taper_ratio=0.55, sweep_deg=42.0,
            fin_pos_ratio=0.80, tether_pos_ratio=0.40,
        )
        self.assertEqual(big_fins["level"], "ok")
        # 中性点裕度与力矩比出自同一组力矩，正负必须一致
        for r in (free_r, tether_ok, big_fins):
            self.assertEqual(r["sm_ratio"] > 0.0, r["moment_ratio"] > 1.0)

        tether_bad_aft = tail.design_tail_v23(
            volume=1500.0, length=35.0, diameter=9.8, hull_surface=700.0, area_ratio_v23=0.42,
            fin_count=4, aspect_ratio=1.0, thickness_ratio=0.15, speed=15.0, density=1.225,
            temp_c=20.0, hull_axial_area=3.0, aoa_deg=5.0, taper_ratio=0.55, sweep_deg=42.0,
            fin_pos_ratio=0.80, tether_pos_ratio=0.58,
        )
        self.assertEqual(tether_bad_aft["level"], "bad")
        self.assertEqual(tether_bad_aft["grade"], "静不稳定")

    def test_taper_sweep_airfoil_and_stability_grade(self):
        r = tail.design_tail(
            volume=1500.0, length=35.0, diameter=9.0, hull_surface=700.0, tail_wetted_area=200.0,
            fin_count=4, aspect_ratio=1.0, thickness_ratio=0.18, speed=14.0, density=1.2,
            temp_c=15.0, hull_axial_area=3.0, aoa_deg=6.0, taper_ratio=0.5, sweep_deg=25.0, airfoil="NACA 0018",
        )
        self.assertAlmostEqual(r["tip_chord"] / r["root_chord"], 0.5, places=9)
        self.assertAlmostEqual(0.5 * (r["root_chord"] + r["tip_chord"]), r["chord"], places=9)
        self.assertGreater(r["mac"], r["chord"])
        self.assertIn(r["grade"], ("静不稳定", "临界偏弱", "稳定良好", "裕度充裕"))
        self.assertGreater(r["x_np_ratio"], 0.45)

        pts = tail.naca00xx_profile(0.18, 41)
        self.assertEqual(len(pts), 41)
        self.assertAlmostEqual(pts[0][0], 0.0, places=9)
        self.assertAlmostEqual(pts[-1][0], 1.0, places=9)
        max_yt = max(y for _, y in pts)
        self.assertAlmostEqual(max_yt, 0.09, delta=0.002)

        polar = tail.tail_polar(
            volume=1500.0, length=35.0, diameter=9.0, hull_surface=700.0, tail_wetted_area=200.0,
            fin_count=4, aspect_ratio=1.0, thickness_ratio=0.18, speed=14.0, density=1.2,
            temp_c=15.0, hull_axial_area=3.0, taper_ratio=0.5, sweep_deg=25.0, airfoil="NACA 0018",
        )
        self.assertEqual(len(polar), 13)
        zero_row = next(row for row in polar if row["aoa"] == 0.0)
        pos_row = next(row for row in polar if row["aoa"] == 6.0)
        self.assertAlmostEqual(zero_row["cl"], 0.0, places=6)
        self.assertGreater(pos_row["cl"], 0.0)
        self.assertGreater(pos_row["ld"], 0.0)

    def test_v23_auto_sizing_and_wetted_area_estimation(self):
        auto_r = tail.design_tail_v23(
            volume=1500.0, length=35.0, diameter=9.0, hull_surface=700.0, area_ratio_v23=None,
            fin_count=4, aspect_ratio=1.0, thickness_ratio=0.15, speed=14.0, density=1.2,
            temp_c=15.0, hull_axial_area=3.0, aoa_deg=5.0, taper_ratio=0.5, sweep_deg=25.0, airfoil="NACA 0015",
        )
        self.assertTrue(auto_r["auto_sized"])
        self.assertLessEqual(auto_r["span_to_diameter"], 0.55)
        self.assertGreaterEqual(auto_r["span_to_diameter"], 0.25)
        self.assertGreater(auto_r["wetted_area"], 2.0 * auto_r["planform"])
        self.assertGreater(auto_r["volume_geo"], 0.0)

        manual_r = tail.design_tail_v23(
            volume=1500.0, length=35.0, diameter=9.0, hull_surface=700.0, area_ratio_v23=0.25,
            fin_count=4, aspect_ratio=1.0, thickness_ratio=0.15, speed=14.0, density=1.2,
            temp_c=15.0, hull_axial_area=3.0, aoa_deg=5.0,
        )
        self.assertFalse(manual_r["auto_sized"])
        self.assertAlmostEqual(manual_r["area_ratio"], 0.25, places=9)
        self.assertAlmostEqual(manual_r["planform"], 0.25 * (1500.0 ** (2.0 / 3.0)), places=9)

    def test_x_layout_and_structure_mass_buoyancy_trim(self):
        tubes = tail.load_tail_tubes()
        self.assertTrue(tubes)
        r_plus = tail.design_tail_v23(
            1500.0, 35.0, 9.0, 700.0, 1.2, 4, 1.0, 0.15, 14.0, 1.2, 15.0, 3.0, 5.0, layout="十字型 (+)",
        )
        r_x = tail.design_tail_v23(
            1500.0, 35.0, 9.0, 700.0, 1.2, 4, 1.0, 0.15, 14.0, 1.2, 15.0, 3.0, 5.0, layout="X 型 (×)",
        )
        r_y = tail.design_tail_v23(
            1500.0, 35.0, 9.0, 700.0, 1.2, 3, 1.0, 0.15, 14.0, 1.2, 15.0, 3.0, 5.0, layout="倒 Y 型 (3片120°)",
        )
        # X型避开上下尾流有效升力斜率 +6%，倒Y型受下吊舱/缆绳局部干扰略降 4%
        self.assertGreater(r_x["cl_fin"], r_plus["cl_fin"])
        self.assertGreater(r_plus["cl_fin"], r_y["cl_fin"])
        self.assertGreater(r_x["lift_area"], r_plus["lift_area"])
        self.assertGreater(r_plus["lift_area"], r_y["lift_area"])
        self.assertGreater(r_x["stall_deg"], r_plus["stall_deg"])
        self.assertAlmostEqual(r_x["single_fin_load_factor"], 0.7071, places=4)
        self.assertAlmostEqual(r_y["single_fin_load_factor"], 1.1547, places=4)

        a1, a2 = 10.5, 24.5
        tm_he = tail.tail_mass_and_trim(r_x, a1, a2, 0.25, "气囊式（充氦气）", 0.073, "前部配重（计入总重）", 0.10, 1.0)
        tm_air = tail.tail_mass_and_trim(r_x, a1, a2, 0.25, "气囊式（充空气）", 0.073, "前部配重（计入总重）", 0.10, 1.0)
        tm_frm = tail.tail_mass_and_trim(r_x, a1, a2, 0.25, "框架式（骨架+蒙皮）", 0.073, "前部配重（计入总重）", 0.10, 1.0)
        tm_shift = tail.tail_mass_and_trim(r_x, a1, a2, 0.25, "气囊式（充空气）", 0.073, "设备前移配平（不加死重）", 0.10, 1.0)
        tm_ideal = tail.tail_mass_and_trim(r_x, a1, a2, 0.25, "理想抵消（不计入总重）")

        self.assertGreater(tm_he["helium_lift_kg"], 0.0)
        self.assertEqual(tm_air["helium_lift_kg"], 0.0)
        self.assertEqual(tm_frm["helium_lift_kg"], 0.0)
        self.assertGreater(tm_frm["frame_mass"], 0.0)
        # 充空气比充氦气需要更多配重，总增重更大
        self.assertGreater(tm_air["ballast_mass"], tm_he["ballast_mass"])
        self.assertGreater(tm_air["total_added_mass"], tm_he["total_added_mass"])
        # 设备前移配平不增加死重，但提供参考配重
        self.assertEqual(tm_shift["ballast_mass"], 0.0)
        self.assertGreater(tm_shift["ref_ballast_mass"], 0.0)
        self.assertEqual(tm_ideal["total_added_mass"], 0.0)

        # 加入头锥后，头锥低头力矩显著抵消尾翼抬头力矩，所需配重与设备前移距离均明显减小
        tm_with_nose = tail.tail_mass_and_trim(
            r_x, a1, a2, 0.25, "气囊式（充空气）", 0.073, "前部配重（计入总重）", 0.10, 1.0,
            nose_cone_mass=20.0, movable_payload_mass=120.0,
        )
        self.assertGreater(tm_with_nose["nose_moment_kgm"], 0.0)
        self.assertLess(tm_with_nose["ballast_mass"], tm_air["ballast_mass"])

    def test_realtime_trim_aoa_pendulum_and_dynamic_pressure_coupling(self):
        r = design(aoa_deg=5.0)
        vol, length, diam = math.pi / 6.0 * 8.0 * 8.0 * 32.0, 32.0, 8.0
        x_cb = 13.5
        # 加入重力摆恢复力矩后，正抬头攻角应小于无重力摆情形
        aoa_no_pend = tail.solve_trim_aoa(
            vol, length, diam, x_cb, 14.5, 4.0, 0.08, 0.3,
            r["cl_fin"] * r["effective_area"], r["lever"], 2.0 * (r["k2"] - r["k1"]) * vol,
            total_weight_kn=0.0,
        )
        aoa_with_pend = tail.solve_trim_aoa(
            vol, length, diam, x_cb, 14.5, 4.0, 0.08, 0.3,
            r["cl_fin"] * r["effective_area"], r["lever"], 2.0 * (r["k2"] - r["k1"]) * vol,
            total_weight_kn=6.0,
        )
        self.assertLess(aoa_with_pend, aoa_no_pend)

        # 实时气动回调应随动压变化更新攻角与升阻力
        cb = tail.make_airship_aero_callback(
            vol, length, diam, x_cb, 14.5, 3.0, r, total_weight_kn=6.0, manual_aoa_deg=None,
        )
        d_low, l_low, a_low = cb(0.05, 4.0)
        d_high, l_high, a_high = cb(0.40, 4.0)
        self.assertNotAlmostEqual(a_low, a_high, places=2)
        self.assertGreater(d_low, 0.0)
        self.assertGreater(d_high, 0.0)

    def test_helium_tail_participates_in_airship_balance(self):
        r = design(aoa_deg=5.0)
        a1, a2 = 10.5, 24.5
        length = a1 + a2
        # 1. 充氦尾翼浮力 > 自重时，保留负净尾重与低头力矩，设备后移配平（payload_shift_m < 0）
        tm_buoyant = tail.tail_mass_and_trim(
            r, a1, a2, 0.12, "气囊式（充氦气）", 0.073, "设备前移配平（不加死重）", 0.10, 1.05,
            nose_cone_mass=0.0, movable_payload_mass=100.0,
        )
        self.assertLess(tm_buoyant["net_tail_mass_kg"], 0.0)
        self.assertLess(tm_buoyant["tail_moment_kgm"], 0.0)
        self.assertLess(tm_buoyant["payload_shift_m"], 0.0)
        self.assertGreater(tm_buoyant["payload_pos_ratio"], tm_buoyant["x_cb"] / length)

        # 2. 充氦尾翼使全艇合成浮心后移，并减小系留拉点偏移带来的抬头配平攻角
        x_cb_hull = 15.0
        x_cb_comb = tail.combined_buoyancy_center(1200.0, x_cb_hull, tm_buoyant["helium_vol"], tm_buoyant["x_tail"])
        self.assertGreater(x_cb_comb, x_cb_hull)
        aoa_hull_cb = tail.solve_trim_aoa(
            1200.0, length, 8.0, x_cb_hull, 16.0, 5.0, 0.08, 0.3,
            r["cl_fin"] * r["effective_area"], r["lever"], 2.0 * (r["k2"] - r["k1"]) * 1200.0,
        )
        aoa_comb_cb = tail.solve_trim_aoa(
            1200.0, length, 8.0, x_cb_comb, 16.0, 5.0, 0.08, 0.3,
            r["cl_fin"] * r["effective_area"], r["lever"], 2.0 * (r["k2"] - r["k1"]) * 1200.0,
        )
        self.assertLess(aoa_comb_cb, aoa_hull_cb)

        # 3. 纵向弯矩平衡：计入充氦尾翼向上集中浮力后，参与全艇剪力与弯矩静力平衡（结果随尾翼浮力变化）
        b_no_lift = tail.hull_bending_moment_analysis(
            length, 4.0, 0.6, 5.0, 6.0, payload_weight_kn=2.0, tail_weight_kn=0.8, nose_weight_kn=0.2, tail_lift_kn=0.0,
        )
        b_he_lift = tail.hull_bending_moment_analysis(
            length, 4.0, 0.6, 5.0, 6.0, payload_weight_kn=2.0, tail_weight_kn=0.8, nose_weight_kn=0.2, tail_lift_kn=0.6,
        )
        self.assertNotAlmostEqual(b_he_lift["m_max_knm"], b_no_lift["m_max_knm"], places=3)
        # 尾翼浮力恰好抵消尾翼自重时，与无尾翼重量工况完全一致
        b_zero_tail = tail.hull_bending_moment_analysis(
            length, 4.0, 0.6, 5.0, 6.0, payload_weight_kn=2.0, tail_weight_kn=0.0, nose_weight_kn=0.2, tail_lift_kn=0.0,
        )
        b_balanced_tail = tail.hull_bending_moment_analysis(
            length, 4.0, 0.6, 5.0, 6.0, payload_weight_kn=2.0, tail_weight_kn=0.8, nose_weight_kn=0.2, tail_lift_kn=0.8,
        )
        self.assertAlmostEqual(b_balanced_tail["m_max_knm"], b_zero_tail["m_max_knm"], places=9)

    def test_inflatable_tail_includes_internal_baffle_and_reinforcement_mass(self):
        thin = design(thickness_ratio=0.15)
        thick = design(thickness_ratio=0.24)
        a1, a2 = 10.5, 24.5
        tm_he_thin = tail.tail_mass_and_trim(thin, a1, a2, 0.25, "气囊式（充氦气）")
        tm_he_thick = tail.tail_mass_and_trim(thick, a1, a2, 0.25, "气囊式（充氦气）")
        tm_air_thin = tail.tail_mass_and_trim(thin, a1, a2, 0.25, "气囊式（充空气）")
        tm_frm = tail.tail_mass_and_trim(thin, a1, a2, 0.25, "框架式（骨架+蒙皮）")

        self.assertGreater(tm_he_thin["baffle_area"], 0.0)
        self.assertGreater(tm_he_thin["baffle_mass"], 0.0)
        self.assertGreater(tm_he_thin["reinforce_mass"], 0.0)
        self.assertAlmostEqual(
            tm_he_thin["struct_mass"],
            tm_he_thin["skin_mass"] + tm_he_thin["baffle_mass"] + tm_he_thin["reinforce_mass"],
            places=9,
        )
        # 充氦尾翼含独立根部气密底膜，拉筋/隔膜重高于同尺寸充空气尾翼
        self.assertGreater(tm_he_thin["baffle_mass"], tm_air_thin["baffle_mass"])
        self.assertGreater(tm_he_thin["struct_mass"], tm_air_thin["struct_mass"])
        # 更厚翼型的端面封口与外蒙皮更大，总结构重随之增加
        self.assertGreater(tm_he_thick["baffle_area"], tm_he_thin["baffle_area"])
        self.assertGreater(tm_he_thick["struct_mass"], tm_he_thin["struct_mass"])
        # 框架式不含气囊内拉筋
        self.assertEqual(tm_frm["baffle_mass"], 0.0)
        self.assertEqual(tm_frm["reinforce_mass"], 0.0)


class TotalsTests(unittest.TestCase):
    def test_area_ratio_is_the_total_of_all_fins(self):
        three, four = design(fin_count=3), design(fin_count=4)
        self.assertEqual(three["planform"], four["planform"])
        self.assertAlmostEqual(three["span"] ** 2 / (three["planform"] / 3), 1.0, places=9)
        self.assertAlmostEqual(four["span"] ** 2 / (four["planform"] / 4), 1.0, places=9)

    def test_geometric_volume_is_a_reference_value(self):
        result = design()
        expected = result["planform"] * 0.685 * 0.15 * result["chord"]
        self.assertAlmostEqual(result["volume_geo"], expected, places=9)


    def test_trim_follows_tether_line_and_reports_instability(self):
        # 只有缆绳水平拉力时，拉点—浮心连线应顺着拉力：拉点在浮心前 8 m、下方 1 m，即抬头 atan(1/8)
        aoa, ok = tail.find_trim_aoa(2.0, 10.0, 2.0, 0.0, 0.1, 1.0, 0.0, 0.0, 0.0)
        self.assertTrue(ok)
        self.assertAlmostEqual(aoa, math.degrees(math.atan(1.0 / 8.0)), places=3)
        # 只有 Munk 失稳力矩、没有尾翼：不存在稳定平衡点
        self.assertFalse(tail.find_trim_aoa(2.0, 10.0, 10.0, 0.0, 0.5, 0.0, 0.0, 0.0, 500.0)[1])

    def test_lower_confluence_point_changes_trim(self):
        # 同样的受力下，汇交点越低，缆绳水平拉力的抬头力矩越大
        shallow = tail.find_trim_aoa(2.0, 10.0, 2.0, 0.0, 0.1, 1.0, 0.0, 0.0, 0.0, z_tether=1.0)[0]
        deep = tail.find_trim_aoa(2.0, 10.0, 2.0, 0.0, 0.1, 1.0, 0.0, 0.0, 0.0, z_tether=2.0)[0]
        self.assertGreater(deep, shallow)

    def test_auto_fin_size_is_statically_stable(self):
        r = tail.design_tail_v23(
            volume=104.0, length=14.7, diameter=3.675, hull_surface=137.0, area_ratio_v23=None,
            fin_count=4, aspect_ratio=0.75, thickness_ratio=0.15, speed=14.0, density=1.2,
            temp_c=15.0, hull_axial_area=0.6, aoa_deg=5.0, taper_ratio=0.55, sweep_deg=42.0, tether_pos_ratio=0.40,
        )
        self.assertGreater(r["moment_ratio"], 1.1)
        self.assertLessEqual(r["span_to_diameter"], 0.55 + 1e-9)


class BeaufortTests(unittest.TestCase):
    def test_names_cover_every_level(self):
        for level in range(0, 18):
            self.assertTrue(aw.beaufort_name(level))
        self.assertEqual(aw.beaufort_name(aw.beaufort_level(10.7)), "清劲风")
        self.assertEqual(aw.beaufort_name(aw.beaufort_level(18.3)), "大风")


if __name__ == "__main__":
    unittest.main()

