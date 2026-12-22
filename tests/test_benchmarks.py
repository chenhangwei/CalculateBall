"""Phase 4 行业工程基准标定（Benchmark）验证测试集。

验证典型系留飞艇（TCOM-28M 级）、系留气球（10m 级）与高原系留飞艇（NPL 32m 级）
在全链路物理模型（ISO 2533、实时配平、静水压头、囊体弯矩起皱、热平衡、风机 P-Q、1:1 裁剪样板）
下的工程合理性与物理一致性。
"""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import aerostat_cutting as cutting  # noqa: E402
import aerostat_drag as drag  # noqa: E402
import aerostat_tail as tail  # noqa: E402
import aerostat_thermal as thermal  # noqa: E402
import aerostat_wind as aw  # noqa: E402
import dxf_export  # noqa: E402
from aerostat_model import (CableSpec, DesignInputs, MooringSpec, Requirements, RopeStage, analyze)  # noqa: E402
from aerostat_physics import kg_to_kn, recommend_auxiliary_ratio  # noqa: E402
from Airship import Airship  # noqa: E402
from Sphere import Sphere  # noqa: E402

B = aw.TERRAIN_OPTIONS[1]


class IndustryBenchmarkTests(unittest.TestCase):
    def test_tcom_28m_class_tethered_airship_full_pipeline(self):
        # TCOM-28M 级系留飞艇：L=28m, D/L=0.30 (D=8.4m), 泪滴线型, 倒Y型3尾翼, 升空500m
        ship = Airship(28.0, 0.30, 0.30, 24, 40.0, profile="TCOM 系留泪滴型")
        vol = ship.calculate_volume()
        surf = ship.calculate_surface_area()
        cp = ship.prismatic_coeff()
        self.assertTrue(950.0 < vol < 1250.0, f"TCOM-28M 体积异常: {vol:.1f} m³")
        self.assertTrue(0.66 < cp < 0.78, f"TCOM 棱柱系数异常: {cp:.3f}")

        work_wind = aw.WindProfile(aw.MODE_REF10, B, 500.0, speed=12.0)
        surv_wind = aw.WindProfile(aw.MODE_REF10, B, 500.0, speed=24.0)
        v_work = work_wind.speed(500.0)
        hull_cd = drag.airship_design(28.0, 8.4, surf, vol, v_work, 1.15, 15.0).cd
        windward = math.pi * (ship.b ** 2)

        t_res = tail.design_tail_v23(
            vol, 28.0, 8.4, surf, 0.65, 3, 1.35, 0.15, v_work, 1.15, 15.0,
            hull_cd * windward, 5.0, layout="倒 Y 型 (3片120°)",
        )
        self.assertGreater(t_res["moment_ratio"], 0.85)

        x_cb = ship.buoyancy_center()
        fixed_mass = 0.25 * (surf + ship.calculate_sewArea()) + 220.0 + 45.0
        aero_cb = tail.make_airship_aero_callback(
            vol, 28.0, 8.4, x_cb, 0.42 * 28.0, hull_cd * windward, t_res,
            total_weight_kn=kg_to_kn(fixed_mass),
        )
        aux_r = recommend_auxiliary_ratio(100.0, 500.0, 20.0, 15.0, 8.0, None, 0.02)
        inp = DesignInputs(
            shape="airship", volume=vol, surface_area=surf, max_radius=ship.b,
            aux_geometry=lambda r: ship.auxiliary_geometry(r, 80), aux_unit_weight=0.20,
            fixed_mass=fixed_mass, drag_area=hull_cd * windward + t_res["profile_area"],
            lift_area=t_res["lift_area"],
            altitude=100.0, target_height=500.0, field_temp_c=20.0, temp_diff_c=15.0,
            aux_ratio=min(aux_r + 0.03, 0.5), work_wind=work_wind, survival_wind=surv_wind,
            terrain=B, film_strength_n5cm=4500.0,
            cable=CableSpec(diameter_m=0.010, unit_weight_kg_m=0.065, breaking_force_kn=80.0, viv_mode="none"),
            requirements=Requirements(cable_sf=3.5, film_sf=4.0, survival_sf=2.0),
            membrane_profile=(ship.radius_at, -ship.a1, ship.a2),
            aero_at_q=aero_cb,
            hull_length=28.0, x_tether_ratio=0.42,
            payload_weight_kn=kg_to_kn(220.0), tail_weight_kn=kg_to_kn(45.0), nose_weight_kn=kg_to_kn(15.0),
            bridle_fore_angle_deg=28.0, bridle_aft_angle_deg=32.0, bridle_fore_legs=2, bridle_aft_legs=2,
            auto_superheat=True,
            fan_q_max_m3_h=800.0, fan_p_max_kpa=1.8, fan_count=1,
        )
        res = analyze(inp, compute_max_wind=False)
        self.assertTrue(res["work"]["mean"]["flyable"])
        self.assertIsNotNone(res["work"]["trim_aoa_deg"])
        self.assertTrue(-2.0 <= res["work"]["trim_aoa_deg"] <= 14.0)
        self.assertIsNotNone(res["work"]["bending"])
        self.assertGreater(res["work"]["bending"]["wrinkle_sf"], 1.0)
        self.assertIsNotNone(res["work"]["bridle_asym"])
        self.assertGreater(res["work"]["film"]["hydrostatic_head_kpa"], 0.05)
        self.assertIsNotNone(res["thermal"])
        self.assertTrue(res["ballonet_fan"]["fan_ok"])

        # 验证 1:1 裁剪样板与 DXF 输出
        gore = cutting.generate_gore_pattern(ship.profile_points(121), 24, 40.0, warp_strain=0.005, weft_strain=0.01)
        self.assertGreater(gore["meridian_cut_m"], 28.0)
        dxf = dxf_export.build_airship_dxf({
            "a1": ship.a1, "a2": ship.a2, "b": ship.b, "hull_pts": ship.profile_points(121),
            "divide_n": 24, "sew_width_mm": 40.0, "warp_strain": 0.005, "weft_strain": 0.01,
            "span": t_res["span"], "chord": t_res["chord"], "fin_count": 3,
        })
        self.assertIn("GORE_PATTERN", dxf)

        # 验证智能设计助手对新物理字段（弯矩起皱、静水压头、非对称吊索、风机 P-Q）的诊断输出
        from intelligent_assistant import analyze_design
        diag = analyze_design("AirShip", inp, res, {"budget": [("囊体", fixed_mass)], "shape": {"layout": "倒 Y 型 (3片120°)"}})
        self.assertTrue(0 <= diag["score"] <= 100)
        self.assertTrue(len(diag["insights"]) >= 1)

    def test_10m_sphere_with_mooring_thermal_and_cutting_plan(self):
        sp = Sphere(10.0, 1.0, 24, 40.0)
        vol, surf = sp.Calculate_volume(), sp.Calculate_surface_area()
        self.assertAlmostEqual(vol, 4.0 / 3.0 * math.pi * 125.0, delta=0.5)

        mooring = MooringSpec(
            wind=aw.WindProfile(aw.MODE_REF10, B, 10.0, speed=18.0),
            mode="sphere", height=8.0, rope_angle_deg=45.0,
            stages=[RopeStage("MoorMain", "锚泊主绳", 6, breaking_kn=60.0)],
        )
        inp = DesignInputs(
            shape="sphere", volume=vol, surface_area=surf, max_radius=5.0,
            aux_geometry=sp.auxiliary_geometry, aux_unit_weight=0.2, fixed_mass=150.0,
            drag_area=0.49 * sp.Calculate_windwardArea(),
            altitude=500.0, target_height=300.0, field_temp_c=20.0, temp_diff_c=15.0,
            aux_ratio=0.18, terrain=B,
            work_wind=aw.WindProfile(aw.MODE_REF10, B, 300.0, speed=10.0),
            cable=CableSpec(0.008, 0.035, 1.2, 40.0),
            requirements=Requirements(), mooring=mooring, auto_superheat=True,
        )
        res = analyze(inp, compute_max_wind=False)
        self.assertTrue(res["work"]["mean"]["flyable"])
        self.assertTrue(res["mooring"]["ok"])
        self.assertGreater(res["thermal"]["superheat_k"], 0.0)
        plan = cutting.calculate_cutting_plan(10.0, math.pi * 5.0, surf, sp.Calculate_sewArea(), 24, 40.0, 1.50)
        self.assertTrue(plan["fits_roll"])

    def test_plateau_2000m_npl_airship_aux_ratio_and_viv(self):
        # 高原 2000m + 升空 500m，副气囊需明显增大，且非椭球副气囊容积精确闭合
        ship = Airship(32.0, 0.25, 0.30, 24, 40.0, profile="NPL 低阻流线型")
        aux_ratio = recommend_auxiliary_ratio(2000.0, 500.0, 15.0, 20.0, 10.0, None, 0.03)
        self.assertGreater(aux_ratio, 0.16)
        aux_area, aux_h = ship.auxiliary_geometry(aux_ratio, 80)
        self.assertAlmostEqual(ship._cap_volume(aux_h) / ship.calculate_volume(), aux_ratio, delta=0.01)
        self.assertGreater(aux_area, 0.0)


if __name__ == "__main__":
    unittest.main()
