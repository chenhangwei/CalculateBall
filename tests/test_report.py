import io
import os
import sys
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from test_model import sphere_inputs  # noqa: E402
from aerostat_model import analyze, sensitivity_speeds, wind_sweep  # noqa: E402
from aerostat_drag import sphere_design  # noqa: E402

try:
    import docx
    import report_docx
except ImportError:  # python-docx 未安装时跳过报告测试
    docx = None

try:
    import pptx
    import report_pptx
except ImportError:
    pptx = None


class SensitivityTests(unittest.TestCase):
    def setUp(self):
        self.inp = sphere_inputs(overpressure_kpa=0.8, film_strength_n5cm=4000.0)
        self.res = analyze(self.inp)

    def test_speeds_cover_work_and_max_wind(self):
        speeds = sensitivity_speeds(self.res)
        self.assertEqual(speeds[0], 0.0)
        self.assertGreater(speeds[-1], self.res["work"]["wind"]["speed_10"])
        self.assertGreaterEqual(speeds[-1], self.res["max_wind"]["speed_10"])
        self.assertEqual(speeds, sorted(speeds))

    def test_sweep_reproduces_the_base_case_and_is_monotonic(self):
        work_v10 = self.res["work"]["wind"]["speed_10"]
        rows = wind_sweep(self.inp, self.res, [work_v10])
        self.assertAlmostEqual(rows[0]["tension"], self.res["work"]["mean"]["tension"], delta=2e-3 * rows[0]["tension"])
        self.assertAlmostEqual(rows[0]["peak_tension"], self.res["work"]["peak_tension"], delta=2e-3 * rows[0]["peak_tension"])
        rows = wind_sweep(self.inp, self.res, [2.0, 6.0, 10.0])
        flying = [r for r in rows if r["flyable"]]
        self.assertGreaterEqual(len(flying), 2)
        self.assertEqual([r["peak_tension"] for r in flying], sorted(r["peak_tension"] for r in flying))

    def test_ok_flag_matches_max_wind(self):
        limit = self.res["max_wind"]["speed_10"]
        below, above = wind_sweep(self.inp, self.res, [0.9 * limit, 1.2 * limit])
        self.assertTrue(below["ok"])
        self.assertFalse(above["ok"])


def make_ctx(kind="Sphere", **overrides):
    inp = sphere_inputs(**overrides)
    if kind == "AirShip":
        inp.shape = "airship"
    res = analyze(inp)
    sphere_shape = {"kind": "sphere", "a": 5.0, "b": 5.0, "divide": 32}
    airship_shape = {"kind": "airship", "a1": 9.6, "a2": 22.4, "b": 4.0, "fin_count": 4, "span": 2.0, "chord": 3.0,
                     "planform": 24.0, "thickness": 0.15}
    geometry = {"volume": inp.volume, "surface": inp.surface_area, "windward": 78.5, "sew": 40.0, "film_mass": 30.0,
                "budget": [("球体膜材", 30.0), ("帆", 0.0), ("附件设备", 12.0), ("客户负载", 18.0)],
                "shape": sphere_shape if kind == "Sphere" else airship_shape}
    drag = sphere_design(10.0, 8.0, 1.2, 15.0)
    ctx = {"kind": kind, "inp": inp, "res": res, "geometry": geometry,
           "drag": {"result": drag, "used": drag.cd, "manual": None, "speed": 8.0, "density": 1.2, "temp": 15.0},
           "info": {"project": "测试项目", "number": "T-001", "author": "张三"},
           "ui": {"SphereFilmUnitWeightLineEdit": "0.2", "SphereSewWidthComboBox": "40"},
           "sensitivity": wind_sweep(inp, res, sensitivity_speeds(res)),
           "input_groups": [("① 外形与材料", [("###SUBTITLE###", "外形", ""), ("气球直径", "10", "m")])],
           "options": {"appendix": True, "sensitivity": True}}
    return ctx


@unittest.skipIf(docx is None, "需要 python-docx")
class ReportDocxTests(unittest.TestCase):
    def build(self, ctx):
        stream = io.BytesIO()
        report_docx.generate(stream, ctx)
        stream.seek(0)
        return docx.Document(stream), stream.getvalue()

    def texts(self, document):
        parts = [p.text for p in document.paragraphs]
        for table in document.tables:
            for row in table.rows:
                parts.extend(cell.text for cell in row.cells)
        return "\n".join(parts)

    def test_sphere_report_has_all_chapters_and_data(self):
        document, raw = self.build(make_ctx("Sphere"))
        headings = [p.text for p in document.paragraphs if p.style.name.startswith("Heading")]
        for expected in ("摘  要", "1  概述", "2  设计输入与设计条件", "3  计算方法与模型", "4  计算结果与分析", "5  结论与建议",
                         "附录 A  输入与结果参数清单"):
            self.assertIn(expected, headings)
        text = self.texts(document)
        self.assertIn("测试项目", text)
        self.assertIn("缆绳安全系数", text)
        self.assertIn("风速敏感性", text)
        self.assertTrue(zipfile.is_zipfile(io.BytesIO(raw)))

    def test_airship_report_includes_tail_section(self):
        document, _ = self.build(make_ctx("AirShip"))
        text = self.texts(document)
        self.assertIn("尾翼", text)
        self.assertIn("系留飞艇", text)

    def test_failing_design_reports_failure_and_advice(self):
        ctx = make_ctx("Sphere", fixed_mass=2000.0)
        document, _ = self.build(ctx)
        text = self.texts(document)
        self.assertIn("不合格", text)
        self.assertIn("减轻重量", text)

    def test_options_can_drop_appendix_and_sensitivity(self):
        ctx = make_ctx("Sphere")
        ctx["options"] = {"appendix": False, "sensitivity": False}
        document, _ = self.build(ctx)
        text = self.texts(document)
        headings = [p.text for p in document.paragraphs if p.style.name.startswith("Heading")]
        self.assertNotIn("附录 A  输入与结果参数清单", headings)
        self.assertNotIn("风速敏感性数据", text)

    def test_images_are_embedded(self):
        from base64 import b64decode
        png = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")
        ctx = make_ctx("Sphere")
        ctx["images"] = {"shape": png, "wind": png}
        document, _ = self.build(ctx)
        self.assertEqual(len(document.inline_shapes), 2)

    def test_staged_ropes_and_mooring_are_reported(self):
        document, _ = self.build(rope_ctx())
        text = self.texts(document)
        for expected in ("系留支绳1", "锚泊工况受力", "锚泊绳组与锚泊拉点校核", "锚泊拉点", "迎风侧绳张紧"):
            self.assertIn(expected, text)


def rope_ctx():
    import aerostat_wind as aw
    from aerostat_model import MooringSpec, RopeStage
    tether = [RopeStage("TetherRope3", "系留支绳3", 8, 10.0), RopeStage("TetherRope2", "系留支绳2", 16, 10.0),
              RopeStage("TetherRope1", "系留支绳1", 32, 10.0)]
    stages = [RopeStage("MoorMainRope", "锚泊主绳", 8, 50.0), RopeStage("MoorRope1", "锚泊支绳1", 32, 0.05),
              RopeStage("MoorPullPoint", "锚泊拉点", 64, 50.0, True)]
    spec = MooringSpec(wind=aw.WindProfile(aw.MODE_REF10, aw.TERRAIN_OPTIONS[1], 100.0, speed=25.0), mode="sphere", height=10.0, stages=stages)
    return make_ctx("Sphere", tether_stages=tether, mooring=spec, pull_points=64)


@unittest.skipIf(pptx is None, "需要 python-pptx")
class ReportPptxTests(unittest.TestCase):
    def setUp(self):
        from PyQt5.QtWidgets import QApplication
        self._app = QApplication.instance() or QApplication([])

    def build(self, ctx):
        stream = io.BytesIO()
        report_pptx.generate(stream, ctx)
        raw = stream.getvalue()
        stream.seek(0)
        return pptx.Presentation(stream), raw

    def test_sphere_pptx_has_slides_charts_tables_and_gifs(self):
        prs, raw = self.build(make_ctx("Sphere"))
        self.assertGreaterEqual(len(prs.slides), 11)
        self.assertTrue(zipfile.is_zipfile(io.BytesIO(raw)))
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            names = zf.namelist()
            gifs = [n for n in names if n.startswith("ppt/media/") and n.endswith(".gif")]
            charts = [n for n in names if n.startswith("ppt/charts/chart")]
            self.assertEqual(len(gifs), 4)
            self.assertGreaterEqual(len(charts), 3)
        all_text = "\n".join(shape.text for slide in prs.slides for shape in slide.shapes if shape.has_text_frame)
        self.assertIn("目录导航", all_text)
        self.assertGreaterEqual(all_text.count("▶ 动图说明"), 4)

    def test_airship_pptx_with_sweep_and_images(self):
        from base64 import b64decode
        png = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")
        ctx = make_ctx("AirShip")
        ctx["images"] = {"shape": png, "wind": png, "budget": png, "tether": png, "sweep": png}
        prs, _ = self.build(ctx)
        self.assertEqual(len(prs.slides), 12)

    def test_pptx_lists_weakest_mooring_stage(self):
        prs, raw = self.build(rope_ctx())
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            gifs = [n for n in zf.namelist() if n.startswith("ppt/media/") and n.endswith(".gif")]
            self.assertEqual(len(gifs), 5)
        all_text = "\n".join(shape.text for slide in prs.slides for shape in slide.shapes if shape.has_text_frame)
        self.assertIn("08 锚泊校核", all_text)
        self.assertGreaterEqual(all_text.count("▶ 动图说明"), 5)
        cells = [cell.text for slide in prs.slides for shape in slide.shapes if shape.has_table
                 for row in shape.table.rows for cell in row.cells]
        self.assertIn("锚泊 · 锚泊支绳1", cells)
        self.assertIn("生存 · 系留支绳3安全系数", cells)
    def test_export_dialogs_return_path_without_error(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        import report_export

        class _Check:
            def __init__(self, val):
                self._v = val

            def isChecked(self):
                return self._v

        class _Edit:
            def __init__(self, val):
                self._v = val

            def text(self):
                return self._v

            def setText(self, val):
                self._v = val

        fake_ui = SimpleNamespace(
            PrintPage=None,
            radioButton_PrintSphere=_Check(True),
            reportOptionBoxes={"open_after": _Check(True)},
            reportInfoEdits={"project": _Edit("示范项目"), "description": _Edit("500m 通信系留方案")},
        )
        with patch.object(report_export, "default_filename", return_value="测试报告"), \
             patch.object(report_export, "export_ppt_report", return_value="a.pptx"), \
             patch.object(report_export, "export_report", return_value="a.docx"), \
             patch.object(report_export.QDesktopServices, "openUrl") as open_mock, \
             patch.object(report_export.QMessageBox, "information") as info_mock:
            with patch.object(report_export.QFileDialog, "getSaveFileName", return_value=("a.pptx", "")):
                self.assertEqual(report_export.export_ppt_dialog(fake_ui), "a.pptx")
            fake_ui.reportOptionBoxes["open_after"] = _Check(False)
            with patch.object(report_export.QFileDialog, "getSaveFileName", return_value=("a.pptx", "")):
                self.assertEqual(report_export.export_ppt_dialog(fake_ui), "a.pptx")
            with patch.object(report_export.QFileDialog, "getSaveFileName", return_value=("a.docx", "")):
                self.assertEqual(report_export.export_dialog(fake_ui), "a.docx")
            self.assertEqual(open_mock.call_count, 1)
            self.assertEqual(info_mock.call_count, 2)

    def test_dialog_remembers_last_directories(self):
        import tempfile
        from types import SimpleNamespace
        from unittest.mock import patch
        import page_state
        import report_export

        class _Check:
            def __init__(self, val):
                self._v = val

            def isChecked(self):
                return self._v

        class _Edit:
            def __init__(self, val):
                self._v = val

            def text(self):
                return self._v

            def setText(self, val):
                self._v = val

        fake_ui = SimpleNamespace(
            PrintPage=None,
            SpherePage=None,
            radioButton_PrintSphere=_Check(True),
            reportOptionBoxes={"open_after": _Check(False)},
            reportInfoEdits={"project": _Edit("示范项目"), "description": _Edit("500m 通信系留方案")},
        )
        with tempfile.TemporaryDirectory() as d1, tempfile.TemporaryDirectory() as d2:
            from PyQt5.QtCore import QSettings
            s = QSettings("CalculateApp", "Paths")
            old_data, old_export = s.value("data_dir", "", str), s.value("export_dir", "", str)
            try:
                data_file = os.path.join(d1, "demo.txt")
                export_file = os.path.join(d2, "demo.pptx")
                page_state._remember_data_dir(data_file)
                self.assertEqual(page_state._last_data_dir(), d1)
                report_export._remember_export_dir(export_file)
                self.assertEqual(report_export._last_export_dir(), d2)
                with patch.object(report_export, "default_filename", return_value="测试"), \
                     patch.object(report_export, "export_ppt_report", return_value=export_file), \
                     patch.object(report_export.QMessageBox, "information"), \
                     patch.object(report_export.QFileDialog, "getSaveFileName", return_value=(export_file, "")) as dlg:
                    report_export.export_ppt_dialog(fake_ui)
                    self.assertEqual(dlg.call_args[0][2], os.path.join(d2, "测试.pptx"))
            finally:
                s.setValue("data_dir", old_data)
                s.setValue("export_dir", old_export)

    def test_save_and_export_require_project_name_and_description(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        import page_state
        import report_export

        class _Check:
            def __init__(self, val):
                self._v = val

            def isChecked(self):
                return self._v

        class _Edit:
            def __init__(self, val=""):
                self._v = val

            def text(self):
                return self._v

            def setText(self, val):
                self._v = val

        fake_ui = SimpleNamespace(
            PrintPage=None,
            SpherePage=None,
            SphereDiameterLineEdit=_Edit("15"),
            radioButton_PrintSphere=_Check(True),
            reportOptionBoxes={"open_after": _Check(False)},
            reportInfoEdits={"project": _Edit(""), "description": _Edit("")},
        )
        # Missing project/description + user cancels modal -> abort without opening QFileDialog
        with patch.object(report_export, "ensure_project_metadata", return_value=None), \
             patch.object(report_export.QFileDialog, "getSaveFileName") as exp_dlg, \
             patch.object(page_state.QFileDialog, "getSaveFileName") as save_dlg:
            self.assertIsNone(page_state.save_page(fake_ui, "Sphere"))
            self.assertIsNone(report_export.export_dialog(fake_ui))
            self.assertIsNone(report_export.export_ppt_dialog(fake_ui))
            self.assertIsNone(report_export.export_dxf_dialog(fake_ui))
            self.assertEqual(exp_dlg.call_count, 0)
            self.assertEqual(save_dlg.call_count, 0)

        # Filled project & description -> ensure_project_metadata passes without prompting and filename carries project
        fake_ui.reportInfoEdits["project"].setText("高空通信方案A")
        fake_ui.reportInfoEdits["description"].setText("海拔1200m，50kg载荷")
        self.assertEqual(
            report_export.ensure_project_metadata(fake_ui),
            ("高空通信方案A", "海拔1200m，50kg载荷"),
        )
        old_hook = page_state.hooks["get_info"]
        page_state.hooks["get_info"] = lambda: report_export.get_info(fake_ui)
        try:
            self.assertTrue(page_state.default_filename(fake_ui, "Sphere").startswith("高空通信方案A_"))
        finally:
            page_state.hooks["get_info"] = old_hook


if __name__ == "__main__":
    unittest.main()
