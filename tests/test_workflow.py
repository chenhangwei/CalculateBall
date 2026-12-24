"""任务步骤镜像输入、材料表筛选与缺数据显示、语言切换。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import (QApplication, QLineEdit, QListWidget, QStyleOptionViewItem, QTableView, QToolButton,  # noqa: E402
                             QVBoxLayout, QWidget)

import calc_controller  # noqa: E402
import i18n  # noqa: E402
import table_tools  # noqa: E402
import ui_form  # noqa: E402
import workflow  # noqa: E402
from TableModel import TableModel  # noqa: E402


class WorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
    def test_size_typed_in_mission_step_is_kept_as_manual(self):
        host = QWidget()
        ui = ui_form.Ui_Widget()
        ui.setupUi(host)
        calc_controller.bind(ui)
        self.addCleanup(calc_controller.set_size_manual, "Sphere", False)
        calc_controller.set_size_manual("Sphere", False)
        workflow.push_to_source(ui, "Sphere", "Diameter", "8.5")
        self.assertEqual(ui.SphereDiameterLineEdit.text(), "8.5")
        self.assertTrue(calc_controller.size_manual("Sphere"))

    def test_table_filter_and_missing_marker_keep_model_data(self):
        host = QWidget()
        layout = QVBoxLayout(host)
        view = QTableView()
        layout.addWidget(view)
        box = table_tools.attach(view, layout, 0)
        rows = [[1, "Uretek", "3216LV", None], [2, "柏拉图", "PVC", 0.6]]
        view.setModel(TableModel(rows, [""] * 4))
        box.setText("uretek 3216")
        self.assertEqual([view.isRowHidden(r) for r in (0, 1)], [False, True])
        option = QStyleOptionViewItem()
        view.itemDelegate().initStyleOption(option, view.model().index(0, 3))
        self.assertEqual(option.text, "—")
        self.assertIsNone(view.model().data(view.model().index(0, 3)))

    def test_language_switch_survives_list_views(self):
        host = QWidget()
        QListWidget(host).addItem("项目")
        self.addCleanup(i18n._LANG.__setitem__, "code", i18n.get_lang())
        for code in ("en", "zh"):
            i18n._LANG["code"] = code
            i18n.apply_language_to_tree(host)

    def test_mission_page_mirrors_wind_db_picker_and_shows_beaufort_level(self):
        import types

        host = QWidget()
        work_src = QLineEdit("10.7", host)
        surv_src = QLineEdit("20.7", host)
        moor_src = QLineEdit("28.4", host)
        for src, picked in ((work_src, "13.8"), (surv_src, "24.4"), (moor_src, "32.6")):
            btn = QToolButton(src)
            btn.setText("…")
            btn.setToolTip("从风速数据库选择")
            btn.clicked.connect(lambda _=False, s=src, v=picked: s.setText(v))

        ui = types.SimpleNamespace(
            AirShipWindPressureLineEdit=work_src,
            AirShipSurvivalWindLineEdit=surv_src,
            AirShipMoorWindLineEdit=moor_src,
        )
        page = workflow.MissionPage(ui, "AirShip", lambda: None, host)
        by_key = {ed.property("missionKey"): (ed, lbl) for _, ed, lbl, _ in page._wind_labels}

        self.assertEqual(by_key["WindPressure"][1].text(), "m/s · 5级 清劲风")
        self.assertEqual(by_key["SurvivalWind"][1].text(), "m/s · 8级 大风")
        self.assertEqual(by_key["MoorWind"][1].text(), "m/s · 10级 狂风")

        # 点击镜像框内嵌的“…”按钮应触发原按钮的数据库选取并同步更新风速与风级
        for key, expected_v, expected_lvl in (
            ("WindPressure", "13.8", "6级 强风"),
            ("SurvivalWind", "24.4", "9级 烈风"),
            ("MoorWind", "32.6", "11级 暴风"),
        ):
            ed, lbl = by_key[key]
            mirror_btns = [b for b in ed.findChildren(QToolButton) if b.text() == "…"]
            self.assertEqual(len(mirror_btns), 1)
            mirror_btns[0].click()
            self.assertEqual(ed.text(), expected_v)
            self.assertIn(expected_lvl, lbl.text())

    def test_ui_layout_and_hud_show_beaufort_levels(self):
        import types
        from PyQt5.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QWidget
        import design_studio
        import ui_layout

        host = QWidget()
        rows = {}
        ui = types.SimpleNamespace()
        for key, val in (("WindPressure", "10.0"), ("SurvivalWind", "20.0"), ("SpeedTarget", "15.5")):
            row = QWidget(host)
            lay = QHBoxLayout(row)
            ed = QLineEdit(val, row)
            unit = QLabel("m/s", row)
            lay.addWidget(QLabel(key, row))
            lay.addWidget(ed)
            lay.addWidget(unit)
            rows[key] = lay
            setattr(ui, f"AirShip{key}LineEdit", ed)

        ui_layout._attach_wind_level_badges(ui, "AirShip", rows)
        self.assertEqual(ui_layout._unit_label(rows["WindPressure"], ui.AirShipWindPressureLineEdit).text(), "m/s · 5级 清劲风")
        self.assertEqual(ui_layout._unit_label(rows["SurvivalWind"], ui.AirShipSurvivalWindLineEdit).text(), "m/s · 8级 大风")
        self.assertEqual(ui_layout._unit_label(rows["SpeedTarget"], ui.AirShipSpeedTargetLineEdit).text(), "m/s · 7级 疾风")

        ui.AirShipSpeedTargetLineEdit.setText("25.0")
        self.assertEqual(ui_layout._unit_label(rows["SpeedTarget"], ui.AirShipSpeedTargetLineEdit).text(), "m/s · 10级 狂风")

        hud = design_studio._QuickInputHUD(host)
        hud.rebuild(ui, "AirShip", ["WindPressure", "SurvivalWind"])
        hud_units = {k: ul.text() for k, _, _, ul, _ in hud._rows}
        self.assertEqual(hud_units["WindPressure"], "m/s · 5级 清劲风")
        self.assertEqual(hud_units["SurvivalWind"], "m/s · 8级 大风")

    def test_wind_sensitivity_canvas_renders_cleanly(self):
        from PyQt5.QtGui import QPainter, QPixmap
        import intelligent_assistant as ia
        from diagrams import _theme

        canvas = ia.WindSensitivityCanvas()
        canvas.set_data({
            "speeds": [2.0, 9.0, 16.0, 23.0, 30.0],
            "sfs": [8.0, 5.2, 3.1, 2.2, 1.6],
            "heights": [50.0, 50.0, 50.0, 50.0, 50.0],
            "drifts": [2.0, 19.0, 24.0, 23.5, 23.0],
            "work_v": 10.7,
            "surv_v": 20.7,
            "max_v": 24.0,
            "work_sf": 4.5,
            "surv_sf": 2.4,
            "work_h": 50.0,
            "work_drift": 23.0,
            "surv_h": 50.0,
            "surv_drift": 23.5,
            "req_work": 3.0,
            "req_surv": 2.0,
            "target_h": 50.0,
        })
        pm = QPixmap(860, 268)
        painter = QPainter(pm)
        try:
            canvas.draw(painter, _theme(), 860, 268)
        finally:
            painter.end()
        self.assertFalse(pm.isNull())


if __name__ == "__main__":
    unittest.main()
