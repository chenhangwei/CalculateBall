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
        vp.resize(520, 400)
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

    def test_assistant_does_not_rate_a_failed_design_as_balanced(self):
        inp = sphere_inputs(film_strength_n5cm=100.0, overpressure_kpa=0.8)
        res = analyze(inp)
        geom = {"volume": inp.volume, "surface": inp.surface_area, "budget": [("膜材", 30.0)],
                "shape": {"kind": "sphere", "a": 5.0, "b": 5.0}}
        out = intelligent_assistant.analyze_design("Sphere", inp, res, geom)
        self.assertLess(out["score"], 50)
        self.assertTrue(any("膜材安全系数不足" in item[1] for item in out["insights"]))
        self.assertFalse(any(item[0] == "ok" for item in out["insights"]))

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
        # 退出启动默认黑洞待机后再验证正常设计态工具栏分组与展开/收起
        studio.view3d.exit_blackhole(instant=True)

        # 验证所有类别标签齐全
        label_texts = {lbl.text() for lbl in studio.findChildren(QLabel)}
        for tag in ("机型", "数据", "设计分析", "项目文件", "面板布局", "渲染模式", "相机视角", "显示图层", "浮窗与音效"):
            self.assertIn(tag, label_texts)

        # 收起状态：球形气球、流线飞艇、数据输入与第一行渲染模式常驻显示；智能初选、折叠工具区与三维辅助子栏整栏隐藏（不占两行）
        studio.toggle_extra_tools(False)
        self.assertTrue(studio.btn_sphere.isVisibleTo(studio))
        self.assertTrue(studio.btn_airship.isVisibleTo(studio))
        self.assertTrue(studio.btn_inputs.isVisibleTo(studio))
        self.assertTrue(studio.view3d._grp_mode.isVisibleTo(studio))
        self.assertFalse(studio._grp_extra.isVisibleTo(studio))
        self.assertFalse(studio.btn_smart_size.isVisibleTo(studio))
        self.assertFalse(studio.view3d._bar_frame.isVisibleTo(studio))
        self.assertIn("展开", studio.btn_more_tools.text())

        # 展开状态：智能初选、全部工程工具分组与三维辅助子栏均显示
        studio.toggle_extra_tools(True)
        self.assertTrue(studio.btn_sphere.isVisibleTo(studio))
        self.assertTrue(studio.btn_airship.isVisibleTo(studio))
        self.assertTrue(studio.btn_inputs.isVisibleTo(studio))
        self.assertTrue(studio.view3d._grp_mode.isVisibleTo(studio))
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

    def test_dynamic_lighting_changes_with_rotation(self):
        import numpy as np
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt5.QtWidgets import QApplication
        _ = QApplication.instance() or QApplication([])

        # 构造球面外法线样本，验证旋转不同相机角度时光照高光与轮廓反光明显变化
        u = np.linspace(0.0, 2.0 * np.pi, 24, endpoint=False)
        normals = np.stack([np.cos(u), np.sin(u), np.full_like(u, 0.35)], axis=1)
        normals /= np.linalg.norm(normals, axis=1, keepdims=True)
        opt = aerostat_3d.resolve_material_optics("镀铝复合（白昼）", 0.30, 8.0)

        c = aerostat_3d._Canvas3D()
        c.azim, c.elev = -35.0, 20.0
        _, spec_a = c._compute_lighting(normals, c._rot_matrix(), mat_opt=opt)
        c.azim, c.elev = 115.0, -15.0
        _, spec_b = c._compute_lighting(normals, c._rot_matrix(), mat_opt=opt)
        self.assertGreater(float(np.max(np.abs(spec_a - spec_b))), 15.0)

    def test_material_optics_and_thermal_color_shift(self):
        white = aerostat_3d.resolve_material_optics("白色反光膜（白昼）", 0.22, 6.0)
        alum = aerostat_3d.resolve_material_optics("镀铝复合（白昼）", 0.30, 8.0)
        dark = aerostat_3d.resolve_material_optics("深色吸热膜（白昼）", 0.65, 22.0)
        # 白色最亮、深色吸热膜最暗，镀铝复合镜面高光更强
        self.assertGreater(sum(white["rgb"]), sum(dark["rgb"]) + 150)
        self.assertGreater(alum["spec"], white["spec"])
        # 同材质超温越高，红-蓝差值越大
        cool = aerostat_3d.resolve_material_optics("白色反光膜（白昼）", 0.22, 0.0)
        hot = aerostat_3d.resolve_material_optics("白色反光膜（白昼）", 0.22, 24.0)
        self.assertGreater((hot["rgb"][0] - hot["rgb"][2]), (cool["rgb"][0] - cool["rgb"][2]) + 8.0)

    def test_particle_mode_blackhole_and_shape_morph_rendering(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt5.QtWidgets import QApplication
        _ = QApplication.instance() or QApplication([])

        vp = aerostat_3d.Aerostat3DWidget()
        vp.resize(520, 380)
        vp.show()
        sph_small = {
            "title": "球形小尺寸", "shape": {"kind": "sphere", "a": 4.0, "b": 4.0, "divide_n": 24},
            "char_len": 8.0, "half_h": 4.0, "aoa_deg": 0.0, "aux_ratio": 0.18, "volume": 268.0,
            "material_name": "白色反光膜（白昼）", "film_alpha_solar": 0.22, "superheat_k": 5.0,
            "fill_used": 0.8, "fill_max": 0.82, "fill_height": 0.9,
            "drag_kn": 0.8, "net_kn": 1.2, "tether_tension_kn": 1.6, "tether_angle_deg": 55.0,
            "overpressure_pa": 350.0, "stress_kn_m": 0.8, "allowable_kn_m": 5.0, "stress_ratio": 0.16,
            "film_sf": 6.2, "has_film_strength": True, "wind_speed": 10.0,
            "wind_surv": 18.0, "tether_len": 200.0, "target_alt": 200.0, "tether_sag_deg": 52.0,
        }
        sph_big = dict(sph_small)
        sph_big["shape"] = {"kind": "sphere", "a": 7.0, "b": 7.0, "divide_n": 24}
        sph_big["aux_ratio"] = 0.34
        sph_big["material_name"] = "深色吸热膜（白昼）"
        sph_big["film_alpha_solar"] = 0.65
        sph_big["superheat_k"] = 20.0

        # 验证形态与副气囊平滑插值
        mid = aerostat_3d._interp_shape_payload(sph_small, sph_big, 0.5)
        self.assertAlmostEqual(mid["shape"]["a"], 5.5, places=3)
        self.assertAlmostEqual(mid["aux_ratio"], 0.26, places=3)
        self.assertGreater(mid["superheat_k"], sph_small["superheat_k"])
        self.assertLess(mid["superheat_k"], sph_big["superheat_k"])

        # 验证已彻底移除粒子态、粒子质感控件与黑洞待机按钮，保持圆润工程曲面
        self.assertNotIn("particle", vp._mode_buttons)
        self.assertFalse(hasattr(vp, "cb_particles"))
        self.assertFalse(hasattr(vp, "btn_blackhole"))

        # 工程圆润模型渲染
        vp.set_data(sph_small)
        vp.canvas.set_mode("engineering")
        img_p = vp.canvas.grab().toImage()
        self.assertGreater(img_p.width(), 300)

        # 黑客帝国纵向代码雨待机渲染与唤醒过渡
        vp.enter_blackhole(instant=True)
        self.assertTrue(vp.canvas.in_blackhole)
        img_bh = vp.canvas.grab().toImage()
        # 1) 待机画面整体呈深黑绿底色，且存在显著绿色磷光代码雨高亮（绿通道远高于红/蓝）
        green_dom_hits = 0
        max_green = 0
        for y in range(10, img_bh.height() - 10, 6):
            for x in range(10, img_bh.width() - 10, 8):
                px = img_bh.pixelColor(x, y)
                max_green = max(max_green, px.green())
                if px.green() > 35 and px.green() > px.red() + 15:
                    green_dom_hits += 1
        self.assertGreater(max_green, 40)
        self.assertGreater(green_dom_hits, 20)

        # 退出待机时触发平滑叠化过渡并成功渲染
        vp.exit_blackhole(instant=False)
        self.assertFalse(vp.canvas.in_blackhole)
        vp.canvas._bh_blend = 0.45
        img_tr = vp.canvas.grab().toImage()
        self.assertGreater(img_tr.height(), 200)
        vp.close()

    def test_procedural_audio_scenes_volume_darkening_and_sfx(self):
        import numpy as np
        import aerostat_audio

        def _spectral_centroid(samples, sr=aerostat_audio.SAMPLE_RATE):
            x = np.asarray(samples, dtype=np.float64)
            win = np.hanning(len(x))
            power = np.abs(np.fft.rfft(x * win)) ** 2 + 1e-18
            freqs = np.fft.rfftfreq(len(x), d=1.0 / sr)
            return float(np.sum(freqs * power) / np.sum(power)), float(np.sqrt(np.mean(x ** 2)))

        # 1. 轻快“哒”声 & 翻开书本/合拢书本声
        click = aerostat_audio.synthesize_click()
        book_open = aerostat_audio.synthesize_book_flip(opening=True)
        book_close = aerostat_audio.synthesize_book_flip(opening=False)
        self.assertGreater(float(np.max(np.abs(click))), 0.15)
        self.assertGreater(len(book_open), len(click) * 3)
        c_open, rms_open = _spectral_centroid(book_open)
        c_close, rms_close = _spectral_centroid(book_close)
        self.assertGreater(rms_open, 0.02)
        self.assertGreater(rms_close, 0.02)
        # 翻开书本（清脆纸页上扫刷响）频谱质心应显著高于合拢书本（厚实拍合低频闷响）
        self.assertGreater(c_open, c_close * 1.6)

        # 2. 黑洞声景应显著低沉
        synth = aerostat_audio._ProceduralSynth()
        synth.target_scene = "blackhole"
        synth.weights = {"blackhole": 1.0, "sphere": 0.0, "airship": 0.0}
        bh_pcm = synth.render_chunk(16384)
        bh_c, bh_rms = _spectral_centroid(bh_pcm)
        self.assertGreater(bh_rms, 0.01)
        self.assertLess(bh_c, 350.0)

        # 3. 气球与飞艇模式已去除背景音，应保持静默（仅保留交互音效）
        for scene in ("sphere", "airship"):
            s = aerostat_audio._ProceduralSynth()
            s.target_scene = scene
            s.weights = {k: (1.0 if k == scene else 0.0) for k in s.weights}
            pcm = s.render_chunk(16384)
            self.assertEqual(float(np.max(np.abs(pcm))), 0.0)

    def test_studio_starts_in_blackhole_wakes_and_has_20s_idle_timer(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt5.QtCore import QSettings
        from PyQt5.QtWidgets import QApplication, QWidget
        import ui_form, calc_controller
        from design_studio import DesignStudioWidget

        _ = QApplication.instance() or QApplication([])
        def setting():
            return QSettings("CalculateApp", "WorkspaceLayout")

        previous = setting().value("standby_enabled")
        self.addCleanup(lambda: setting().remove("standby_enabled") if previous is None
                        else setting().setValue("standby_enabled", previous))

        # 默认关闭待机动画：启动直接进入设计界面
        setting().setValue("standby_enabled", False)
        plain_host = QWidget()
        plain_ui = ui_form.Ui_Widget()
        plain_ui.setupUi(plain_host)
        calc_controller.bind(plain_ui)
        plain = DesignStudioWidget(plain_ui, plain_host, open_drag_fn=lambda _p: None)
        self.assertFalse(plain.view3d.canvas.in_blackhole)
        self.assertFalse(plain._idle_timer.isActive())
        plain.close()

        setting().setValue("standby_enabled", True)
        host = QWidget()
        ui = ui_form.Ui_Widget()
        ui.setupUi(host)
        calc_controller.bind(ui)
        studio = DesignStudioWidget(ui, host, open_drag_fn=lambda _p: None)
        studio.resize(1280, 760)
        studio.show()

        # 启动即进入黑洞待机模式，空闲定时器为 20 秒，声景为 blackhole，且隐藏界面上其他全部元素
        self.assertTrue(studio.view3d.canvas.in_blackhole)
        self.assertEqual(studio._idle_timeout_ms, 20_000)
        self.assertEqual(studio.audio.synth.target_scene, "blackhole")
        self.assertFalse(studio._cmd_bar.isVisibleTo(studio))
        self.assertFalse(studio.view3d._bar_frame.isVisibleTo(studio))
        self.assertFalse(studio.quick_input_hud.isVisibleTo(studio))
        self.assertFalse(studio.quick_output_hud.isVisibleTo(studio))
        self.assertFalse(studio.dock_inputs.isVisibleTo(studio))
        self.assertFalse(studio.dock_analytics.isVisibleTo(studio))

        # 切换到流线飞艇后自动退出黑洞并恢复顶部命令栏（含第一行渲染模式）
        studio.switch_type("AirShip")
        self.assertFalse(studio.view3d.canvas.in_blackhole)
        self.assertEqual(studio.audio.synth.target_scene, "airship")
        self.assertTrue(studio._cmd_bar.isVisibleTo(studio))
        self.assertTrue(studio.view3d._grp_mode.isVisibleTo(studio))

        # 空闲超时回调触发重新进入黑洞，界面其他内容再次隐藏
        studio._on_idle_timeout()
        self.assertTrue(studio.view3d.canvas.in_blackhole)
        self.assertEqual(studio.audio.synth.target_scene, "blackhole")
        self.assertFalse(studio._cmd_bar.isVisibleTo(studio))
        self.assertFalse(studio.view3d._bar_frame.isVisibleTo(studio))

        # 单击三维窗口画布自动退出待机模式并恢复全部界面
        from PyQt5.QtCore import QPointF, Qt
        from PyQt5.QtGui import QMouseEvent
        click_ev = QMouseEvent(
            QMouseEvent.MouseButtonPress,
            QPointF(120.0, 120.0),
            Qt.LeftButton,
            Qt.LeftButton,
            Qt.NoModifier,
        )
        studio.view3d.canvas.mousePressEvent(click_ev)
        self.assertFalse(studio.view3d.canvas.in_blackhole)
        self.assertEqual(studio.audio.synth.target_scene, "airship")
        self.assertTrue(studio._cmd_bar.isVisibleTo(studio))
        self.assertTrue(studio.view3d._grp_mode.isVisibleTo(studio))

        studio.close()
        host.close()

    def test_size_change_visibly_scales_projected_model(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt5.QtWidgets import QApplication
        _ = QApplication.instance() or QApplication([])

        # 验证球径变化时，投影图像中球体像素覆盖面积单调增大（不再被等比例归一化吞掉）
        vp = aerostat_3d.Aerostat3DWidget()
        vp.resize(480, 320)
        vp.canvas.in_blackhole = False
        vp.canvas._bh_blend = 0.0
        vp.canvas.show_ground = False
        vp.canvas.show_forces = False
        vp.canvas.show_ballonet = False

        def _hull_coverage(diameter):
            r = diameter / 2.0
            d = {
                "shape": {"kind": "sphere", "a": r, "b": r, "divide_n": 24},
                "char_len": diameter, "half_h": r,
                "aux_ratio": 0.25, "tether_pos": 0.4,
                "lift_kn": 6.0, "drag_kn": 1.2, "tension_kn": 6.1, "pitch_deg": 0.0,
                "cable_sf": 4.0, "req_cable_sf": 4.0, "film_sf": 6.0, "has_film_strength": True,
                "wind_speed": 8.0, "wind_surv": 16.0, "tether_len": 100.0, "target_alt": 100.0,
                "tether_sag_deg": 70.0,
            }
            vp.canvas.set_data(d)
            vp.canvas._morph_t = 1.0
            vp.canvas._morph_from = None
            vp.canvas._disp_data = dict(d)
            img = vp.canvas.grab().toImage()
            w, h = img.width(), img.height()
            bg = img.pixelColor(w - 10, 10)
            br, bg_g, bb = bg.red(), bg.green(), bg.blue()
            hits = 0
            for y in range(20, h - 20, 4):
                for x in range(20, w - 20, 4):
                    c = img.pixelColor(x, y)
                    if max(abs(c.red() - br), abs(c.green() - bg_g), abs(c.blue() - bb)) > 26:
                        hits += 1
            return hits

        cov_small = _hull_coverage(4.0)
        cov_mid = _hull_coverage(8.0)
        cov_large = _hull_coverage(14.0)
        self.assertLess(cov_small, cov_mid)
        self.assertLess(cov_mid, cov_large)
        vp.close()

    def test_matrix_rain_standby_renders_parallax_waterfall_and_advances(self):
        import numpy as np
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt5.QtWidgets import QApplication
        from PyQt5.QtGui import QImage, QPainter
        _ = QApplication.instance() or QApplication([])

        sim = aerostat_3d._MatrixRainSim()
        img = QImage(560, 315, QImage.Format_RGB32)
        img.fill(0)
        p = QPainter(img)
        sim.render(p, 560, 315, np.eye(3), zoom=1.0, alpha_mult=1.0, show_prompt=False)
        p.end()

        # 三层景深瀑布流均已构建，且 step() 驱动雨头向下坠落
        self.assertEqual(len(sim._streams), 3)
        mid_cols = sim._streams[1]["cols"]
        self.assertGreater(len(mid_cols), 20)
        before_heads = [st["head"] for st in mid_cols[:8]]
        sim.step(0.05)
        after_heads = [st["head"] for st in mid_cols[:8]]
        self.assertTrue(any(a > b for a, b in zip(after_heads, before_heads)))

        # 画面含绿色磷光通道主导像素（即使在 offscreen 无字体环境下，雨头磷光晕染也应清晰呈现）
        green_hits = 0
        for y in range(8, 307, 6):
            for x in range(8, 552, 8):
                px = img.pixelColor(x, y)
                if px.green() > 35 and px.green() > px.red() + 15:
                    green_hits += 1
        self.assertGreater(green_hits, 20)

    def test_i18n_roundtrip_and_combobox_translation(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt5.QtWidgets import QApplication, QWidget, QVBoxLayout, QLabel, QComboBox
        import i18n

        _ = QApplication.instance() or QApplication([])
        prev = i18n.get_lang()
        try:
            host = QWidget()
            lay = QVBoxLayout(host)
            lbl = QLabel("  高温膨胀排气：", host)
            combo = QComboBox(host)
            combo.addItems(["气囊式（充氦气）", "框架式（骨架+蒙皮）", "铝合金6061-T6 Ø30×2.0 (0.475 kg/m)"])
            lay.addWidget(lbl)
            lay.addWidget(combo)

            i18n.set_lang("en")
            i18n.apply_language_to_tree(host)
            self.assertEqual(lbl.text(), "  High-Temp Venting:")
            self.assertEqual(combo.itemText(0), "Inflatable (Helium-Filled)")
            self.assertTrue(combo.itemText(2).startswith("Al 6061-T6 "))
            # to_zh 反向还原为规范中文键供物理引擎使用
            self.assertEqual(i18n.to_zh(combo.itemText(0)), "气囊式（充氦气）")
            self.assertEqual(i18n.to_zh(combo.itemText(2)), "铝合金6061-T6 Ø30×2.0 (0.475 kg/m)")

            # 切回中文应完整无损还原
            i18n.set_lang("zh")
            i18n.apply_language_to_tree(host)
            self.assertEqual(lbl.text(), "  高温膨胀排气：")
            self.assertEqual(combo.itemText(0), "气囊式（充氦气）")
            host.close()
        finally:
            i18n.set_lang(prev)


if __name__ == "__main__":
    unittest.main()
