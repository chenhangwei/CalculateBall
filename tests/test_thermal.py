"""Phase 3 太阳辐射热平衡与副气囊风机 P-Q 特性单元测试。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import aerostat_thermal as thermal  # noqa: E402
from aerostat_model import analyze, evaluate_ballonet_fan  # noqa: E402
from test_model import sphere_inputs  # noqa: E402


class ThermalAndFanTests(unittest.TestCase):
    def test_daytime_superheat_night_supercooling_and_wind_cooling(self):
        # 晴天静风白天应产生明显正过热度，强风对流使过热度显著下降
        day_calm = thermal.estimate_superheat_k(314.0, 10.0, 25.0, wind_speed_m_s=0.5, daytime=True)
        day_windy = thermal.estimate_superheat_k(314.0, 10.0, 25.0, wind_speed_m_s=10.0, daytime=True)
        night = thermal.estimate_superheat_k(314.0, 10.0, 25.0, wind_speed_m_s=1.0, daytime=False)
        self.assertGreater(day_calm["superheat_k"], 5.0)
        self.assertLess(day_windy["superheat_k"], day_calm["superheat_k"])
        self.assertLess(night["superheat_k"], 0.0)

        # 深色膜材（高太阳吸收率）过热度显著高于白色膜材
        dark = thermal.estimate_superheat_k(314.0, 10.0, 25.0, wind_speed_m_s=1.0, alpha_solar=0.60, daytime=True)
        white = thermal.estimate_superheat_k(314.0, 10.0, 25.0, wind_speed_m_s=1.0, alpha_solar=0.22, daytime=True)
        self.assertGreater(dark["superheat_k"], white["superheat_k"])

    def test_auto_superheat_integrates_into_analyze(self):
        res_auto = analyze(sphere_inputs(auto_superheat=True, film_alpha_solar=0.45, solar_irradiance_w_m2=1000.0))
        res_zero = analyze(sphere_inputs(auto_superheat=False, superheat_k=0.0))
        self.assertIsNotNone(res_auto["thermal"])
        self.assertGreater(res_auto["thermal"]["superheat_k"], 0.0)
        self.assertLess(res_auto["thermal"]["night_supercool_k"], 0.0)
        self.assertGreater(res_auto["gas"]["expansion_ratio"], res_zero["gas"]["expansion_ratio"])
        self.assertGreater(res_auto["gas"]["night_supercool_lift_loss_kg"], 0.0)
        self.assertGreater(res_auto["gas"]["aux_air_cold"], res_zero["gas"]["aux_air_cold"])

    def test_two_zone_energy_balance_transmittance_albedo_and_shape(self):
        # 双区双节点：白天向阳面温度 > 氦气平均温度 > 背阴面温度，且满足稳态能量守恒
        r = thermal.estimate_superheat_k(314.0, 10.0, 25.0, wind_speed_m_s=0.8, daytime=True,
                                         alpha_solar=0.22, emissivity_ir=0.85, transmittance_solar=0.08)
        self.assertGreater(r["film_top_temp_c"], r["gas_temp_c"])
        self.assertGreater(r["gas_temp_c"], r["film_bot_temp_c"])
        self.assertAlmostEqual(r["q_conv_w"] + r["q_ir_w"], r["q_solar_w"], delta=max(1e-2 * r["q_solar_w"], 5.0))

        # 透射率温室效应与地表反照率敏感性
        opaque = thermal.estimate_superheat_k(314.0, 10.0, 25.0, 0.8, alpha_solar=0.22, transmittance_solar=0.0)
        self.assertGreater(r["superheat_k"], opaque["superheat_k"])
        sea = thermal.estimate_superheat_k(314.0, 10.0, 25.0, 0.8, albedo=0.06)
        snow = thermal.estimate_superheat_k(314.0, 10.0, 25.0, 0.8, albedo=0.70)
        self.assertGreater(snow["superheat_k"], sea["superheat_k"])

        # 飞艇高太阳高度角投影面积大于球体，微风白天超温更高
        sph = thermal.estimate_superheat_k(314.0, 10.0, 25.0, 0.8, shape="sphere")
        ship = thermal.estimate_superheat_k(314.0, 10.0, 25.0, 0.8, shape="airship")
        self.assertGreater(ship["q_solar_w"], sph["q_solar_w"])

    def test_thermal_wind_decoupled_from_high_work_wind_and_cloud_cooling(self):
        # 最不利超温由微风 thermal_wind_m_s 决定，不应因提高工作风速而被低估
        from aerostat_wind import MODE_REF10, WindProfile
        low_w = analyze(sphere_inputs(
            auto_superheat=True, thermal_wind_m_s=0.8,
            work_wind=WindProfile(MODE_REF10, "开阔平坦", 100.0, speed=8.0),
        ))
        high_w = analyze(sphere_inputs(
            auto_superheat=True, thermal_wind_m_s=0.8,
            work_wind=WindProfile(MODE_REF10, "开阔平坦", 100.0, speed=18.0),
        ))
        self.assertAlmostEqual(low_w["thermal"]["day_superheat_k"], high_w["thermal"]["day_superheat_k"], places=4)
        self.assertGreater(low_w["thermal"]["cloud_cooling_q_m3_h"], 0.0)
        self.assertAlmostEqual(low_w["ballonet_fan"]["q_req_cooling_m3_h"],
                               low_w["thermal"]["cloud_cooling_q_m3_h"], places=3)

        # 边过云边回收：下降与骤冷补气相加，骤冷占去的风量不能再用于下降
        fan = evaluate_ballonet_fan(500.0, 100.0, 500.0, 0.6, 0.5, 600.0, 1.2, cloud_cooling_q_m3_h=320.0)
        self.assertAlmostEqual(fan["q_req_m3_h"], fan["q_req_descent_m3_h"] + 320.0)
        self.assertAlmostEqual(fan["max_safe_descent_m_s"],
                               0.5 * (fan["q_avail_m3_h"] - 320.0) / fan["q_req_descent_m3_h"])

    def test_ballonet_fan_pq_curve_and_max_safe_descent_speed(self):
        # 500 m³ 气球，工作超压 0.6 kPa，下降速度 1.0 m/s 时需补气约 200 m³/h
        rec = evaluate_ballonet_fan(500.0, 100.0, 500.0, 0.6, descent_speed_m_s=1.0)
        self.assertGreater(rec["q_req_m3_h"], 150.0)
        self.assertLess(rec["q_req_m3_h"], 300.0)
        self.assertGreater(rec["recommended_q_max_m3_h"], rec["q_req_m3_h"])

        # 选配足够风机应校核通过；风机静压不足或风量偏小应判不通过
        ok_fan = evaluate_ballonet_fan(500.0, 100.0, 500.0, 0.6, descent_speed_m_s=1.0,
                                       fan_q_max_m3_h=500.0, fan_p_max_kpa=1.2, fan_count=1)
        weak_p = evaluate_ballonet_fan(500.0, 100.0, 500.0, 0.6, descent_speed_m_s=1.0,
                                       fan_q_max_m3_h=500.0, fan_p_max_kpa=0.5, fan_count=1)
        self.assertTrue(ok_fan["fan_ok"])
        self.assertGreater(ok_fan["max_safe_descent_m_s"], 1.0)
        self.assertFalse(weak_p["fan_ok"])
        self.assertEqual(weak_p["q_avail_m3_h"], 0.0)


if __name__ == "__main__":
    unittest.main()
