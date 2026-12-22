"""三维视口网格、智能设计助手与一体化三维设计台测试。"""
import os
import unittest

import aerostat_3d
import intelligent_assistant
from test_model import sphere_inputs
from aerostat_model import analyze


class Studio3DCoreTests(unittest.TestCase):
    def test_sphere_mesh_and_ballonet(self):
        shape = {"kind": "sphere", "a": 5.0, "b": 5.0}
        verts, faces, axial_t = aerostat_3d._build_revolved_mesh(shape, n_axial=12, n_circ=12, cutaway=True)
        self.assertGreater(len(verts), 50)
        self.assertGreater(len(faces), 50)
        self.assertEqual(len(faces), len(axial_t))
        bv, bf = aerostat_3d._build_ballonet_mesh(shape, 0.25)
        self.assertGreater(len(bv), 20)
        self.assertGreater(len(bf), 20)

    def test_airship_profiles_and_fins(self):
        for prof in ("两段半椭球", "TCOM", "NPL", "GNVR"):
            shape = {
                "kind": "airship", "a1": 7.5, "a2": 17.5, "b": 3.5, "hull_profile": prof,
                "fin_count": 4, "layout": "X 型 (×)", "span": 2.4, "root_chord": 6.0, "tip_chord": 3.3,
                "sweep_deg": 42.0, "thickness": 0.15,
            }
            verts, faces, _ = aerostat_3d._build_revolved_mesh(shape, n_axial=16, n_circ=12, pitch_rad=0.08)
            self.assertGreater(len(verts), 50)
            fins = aerostat_3d._build_fin_meshes(shape, pitch_rad=0.08)
            self.assertEqual(len(fins), 4)

    def test_airship_single_and_dual_ballonet_meshes(self):
        base = {"kind": "airship", "a1": 7.5, "a2": 17.5, "b": 3.5, "hull_profile": "TCOM"}
        single_meshes = aerostat_3d._build_ballonet_meshes({**base, "ballonet_layout": "single"}, 0.25)
        dual_meshes = aerostat_3d._build_ballonet_meshes({**base, "ballonet_layout": "dual"}, 0.25)
        self.assertEqual(len(single_meshes), 1)
        self.assertEqual(len(dual_meshes), 2)
        for verts, faces, _role in dual_meshes:
            self.assertGreater(len(verts), 30)
            self.assertGreater(len(faces), 30)

    def test_stress_contour_responds_to_overpressure_change(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt5.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        vp = aerostat_3d.Aerostat3DWidget()
        vp.resize(480, 320)
        vp.canvas.set_mode("stress")
        shape = {"kind": "airship", "a1": 4.0, "a2": 9.6, "b": 1.7, "hull_profile": "TCOM"}

        def _render_mean_rgb(overpressure_pa):
            stress_kn_m = (overpressure_pa / 1000.0) * shape["b"]
            allow = 4.0
            vp.set_data({
                "shape": shape, "char_len": 13.6, "half_h": 1.7, "aux_ratio": 0.2,
                "overpressure_pa": overpressure_pa, "hydrostatic_head_pa": 35.0,
                "film_stress_kn_m": stress_kn_m, "film_allowable_kn_m": allow,
                "film_sf": None, "has_film_strength": False,
                "stress_ratio": stress_kn_m / allow,
            })
            img = vp.canvas.grab().toImage()
            r_sum = g_sum = b_sum = 0
            n = 0
            # 只采样非背景的囊体着色像素（饱和度较高）
            for y in range(20, img.height() - 20, 3):
                for x in range(20, img.width() - 60, 3):
                    c = img.pixelColor(x, y)
                    if max(c.red(), c.green(), c.blue()) - min(c.red(), c.green(), c.blue()) > 25:
                        r_sum += c.red()
                        g_sum += c.green()
                        b_sum += c.blue()
                        n += 1
            self.assertGreater(n, 50)
            return r_sum / n, g_sum / n, b_sum / n

        vp.canvas.resize(480, 320)
        rgb_low = _render_mean_rgb(200.0)
        rgb_high = _render_mean_rgb(2200.0)
        # 高内压时囊体由冷色（蓝/青）显著转向暖色（橙/红）
        self.assertGreater(rgb_high[0], rgb_low[0] + 40.0)
        self.assertLess(rgb_high[2], rgb_low[2] - 40.0)

    def test_gore_seam_lines_and_toggle(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt5.QtWidgets import QApplication
        _ = QApplication.instance() or QApplication([])

        sph = {"kind": "sphere", "a": 5.0, "b": 5.0, "divide_n": 24}
        ship = {"kind": "airship", "a1": 4.0, "a2": 9.6, "b": 1.7, "hull_profile": "TCOM", "divide_n": 16}
        self.assertEqual(len(aerostat_3d._build_gore_seam_lines(sph, 24, cutaway=False)), 24)
        self.assertLess(len(aerostat_3d._build_gore_seam_lines(sph, 24, cutaway=True)), 24)
        self.assertEqual(len(aerostat_3d._build_gore_seam_lines(ship, 16, cutaway=False, pitch_rad=0.08)), 16)

        vp = aerostat_3d.Aerostat3DWidget()
        vp.resize(480, 320)
        vp.canvas.resize(480, 320)
        for shape, cl, hh in ((sph, 10.0, 5.0), (ship, 13.6, 1.7)):
            vp.set_data({"shape": shape, "char_len": cl, "half_h": hh, "aux_ratio": 0.25})
            for mode in ("engineering", "stress"):
                vp.canvas.set_mode(mode)
                vp.cb_gores.setChecked(True)
                self.assertFalse(vp.canvas.grab().isNull())
                vp.cb_gores.setChecked(False)
                self.assertFalse(vp.canvas.grab().isNull())

    def test_assistant_analysis_produces_valid_score_and_axes(self):
        inp = sphere_inputs()
        res = analyze(inp)
        geom = {"volume": inp.volume, "surface": inp.surface_area, "budget": [("膜材", 30.0), ("客户负载", 50.0)],
                "shape": {"kind": "sphere", "a": 5.0, "b": 5.0}}
        out = intelligent_assistant.analyze_design("Sphere", inp, res, geom)
        self.assertTrue(0 <= out["score"] <= 100)
        self.assertEqual(len(out["axes"]), 5)
        self.assertGreaterEqual(len(out["insights"]), 1)

        ainp = sphere_inputs(shape="airship", volume=280.0, surface_area=260.0, max_radius=3.0)
        ares = analyze(ainp)
        ageom = {"volume": ainp.volume, "surface": ainp.surface_area, "budget": [("膜材", 120.0)],
                 "shape": {"kind": "airship", "a1": 6.0, "a2": 14.0, "b": 3.0, "layout": "十字型 (+)"}}
        aout = intelligent_assistant.analyze_design("AirShip", ainp, ares, ageom)
        self.assertTrue(any(ins[3] == "switch_x_tail" for ins in aout["insights"]))

    def test_studio_toolbar_grouping_and_collapse_expand(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt5.QtWidgets import QApplication, QLabel, QWidget
        import ui_form
        import calc_controller
        from design_studio import DesignStudioWidget

        _ = QApplication.instance() or QApplication([])
        host = QWidget()
        ui = ui_form.Ui_Widget()
        ui.setupUi(host)
        calc_controller.bind(ui)
        studio = DesignStudioWidget(ui, host, open_drag_fn=lambda _p: None)
        studio.resize(1280, 760)
        studio.show()

        # 验证所有类别标签齐全
        label_texts = {lbl.text() for lbl in studio.findChildren(QLabel)}
        for tag in ("机型", "数据", "设计分析", "项目文件", "面板布局", "渲染模式", "相机视角", "显示图层", "浮窗透明"):
            self.assertIn(tag, label_texts)

        # 收起状态：球形气球、流线飞艇、数据输入常驻显示；智能初选及折叠工具区与三维子栏隐藏
        studio.toggle_extra_tools(False)
        self.assertTrue(studio.btn_sphere.isVisibleTo(studio))
        self.assertTrue(studio.btn_airship.isVisibleTo(studio))
        self.assertTrue(studio.btn_inputs.isVisibleTo(studio))
        self.assertFalse(studio._grp_extra.isVisibleTo(studio))
        self.assertFalse(studio.btn_smart_size.isVisibleTo(studio))
        self.assertFalse(studio.view3d._bar_frame.isVisibleTo(studio))
        self.assertIn("展开", studio.btn_more_tools.text())

        # 展开状态：智能初选、全部工程工具分组与三维子栏均显示
        studio.toggle_extra_tools(True)
        self.assertTrue(studio.btn_sphere.isVisibleTo(studio))
        self.assertTrue(studio.btn_airship.isVisibleTo(studio))
        self.assertTrue(studio.btn_inputs.isVisibleTo(studio))
        self.assertTrue(studio._grp_extra.isVisibleTo(studio))
        self.assertTrue(studio.btn_smart_size.isVisibleTo(studio))
        self.assertTrue(studio.view3d._bar_frame.isVisibleTo(studio))
        self.assertIn("收起", studio.btn_more_tools.text())

        # 亮暗主题切换正常
        studio.set_dark(True)
        studio.set_dark(False)
        studio.close()
        host.close()

    def test_3d_hull_profile_matches_airship_model_and_closes_ends(self):
        import numpy as np
        from Airship import Airship, HULL_PROFILE_OPTIONS
        t = np.linspace(0.0, 1.0, 41)
        for prof in HULL_PROFILE_OPTIONS:
            ship = Airship(32.0, 0.34, 0.30, 24, 0.04, profile=prof)
            shape = {
                "kind": "airship", "a1": ship.a1, "a2": ship.a2, "b": ship.b,
                "hull_profile": prof, "hull_pts": ship.profile_points(161),
            }
            _, r_3d = aerostat_3d._hull_profile_r(shape, t)
            self.assertAlmostEqual(float(r_3d[0]), 0.0, places=6)
            self.assertAlmostEqual(float(r_3d[-1]), 0.0, places=6)
            for ti, ri in zip(t, r_3d):
                x_rel = float(ti) * ship.length - ship.a1
                self.assertAlmostEqual(float(ri), ship.radius_at(x_rel), delta=0.02)

    def test_sensitivity_canvas_renders_and_identifies_bottleneck(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt5.QtWidgets import QApplication
        import diagrams
        from aerostat_model import sensitivity_speeds, wind_sweep

        _ = QApplication.instance() or QApplication([])
        inp = sphere_inputs()
        res = analyze(inp)
        rows = wind_sweep(inp, res, sensitivity_speeds(res))
        canvas = diagrams.SensitivityCanvas()
        wind = res["work"]["wind"]
        req = inp.requirements
        canvas.set_data({
            "rows": rows,
            "work_v10": wind["speed_10"],
            "max_v10": res["max_wind"]["speed_10"] if res["max_wind"]["scale"] > 0 else None,
            "ratio_target": wind["speed_target"] / wind["speed_10"] if wind["speed_10"] > 0 else 1.0,
            "req_cable_sf": req.cable_sf,
            "req_film_sf": req.film_sf,
        })
        png = diagrams.render_png(canvas, 1000, 580, scale=1)
        self.assertGreater(len(png), 5000)
        bn = diagrams.SensitivityCanvas._first_bottleneck(rows, req.cable_sf, req.film_sf)
        self.assertTrue(isinstance(bn, str) and len(bn) > 0)

    def test_sweep_canvas_groups_runs_and_renders_all_states(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt5.QtWidgets import QApplication
        import diagrams

        _ = QApplication.instance() or QApplication([])
        runs = diagrams.SweepCanvas._group_verdict_runs(
            ["fail", "fail", "survival", "ok", "ok", "ok"],
            ["浮力不足", "浮力不足", "生存风缆绳超载", "", "", ""],
        )
        self.assertEqual(runs, [
            (0, 1, "fail", "浮力不足"),
            (2, 2, "survival", "生存风缆绳超载"),
            (3, 5, "ok", "全部合格"),
        ])
        self.assertEqual(diagrams.SweepCanvas._ok_intervals([6, 8, 10, 12, 14, 16], ["fail", "fail", "survival", "ok", "ok", "ok"]), [(3, 5)])

        canvas = diagrams.SweepCanvas()
        base_data = {
            "xs": [6.0, 7.0, 8.0, 9.0, 10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0],
            "current": 10.0, "xlabel": "直径 m", "unit": "m",
            "max_wind": [0.0, 0.0, 6.5, 11.2, 15.0, 18.2, 21.0, 23.4, 25.0, 26.1, 27.0],
            "work_v10": 15.0,
            "verdict": ["fail", "fail", "fail", "fail", "survival", "survival", "ok", "ok", "ok", "ok", "ok"],
            "reason": ["浮力不足", "浮力不足", "缆绳超载", "缆绳超载", "生存风超载", "生存风超载", "", "", "", "", ""],
            "recommended": 6, "recommended_kind": "ok",
            "sf_work": [0.5, 0.8, 1.3, 1.9, 2.6, 3.0, 3.4, 3.8, 4.1, 4.3, 4.5],
            "sf_surv": [0.3, 0.5, 0.8, 1.1, 1.3, 1.4, 1.6, 1.8, 2.0, 2.1, 2.2],
            "req_work": 2.5, "req_surv": 1.5,
            "static_net": [-80, -20, 40, 120, 220, 340, 480, 640, 820, 1020, 1250],
            "net": [None, None, -10, 60, 150, 260, 390, 540, 710, 900, 1120],
            "matched_cables": [{"label": f"绳{i}", "short": "D6" if i < 6 else "D8", "wt": 0.12} for i in range(11)],
        }
        for dark in (False, True):
            diagrams.set_dark(dark)
            canvas.set_data(base_data)
            png = diagrams.render_png(canvas, 1000, 700, scale=1)
            self.assertGreater(len(png), 5000)
        diagrams.set_dark(False)


if __name__ == "__main__":
    unittest.main()
