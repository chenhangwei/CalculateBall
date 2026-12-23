"""任务步骤镜像输入、材料表筛选与缺数据显示、语言切换。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import (QApplication, QListWidget, QStyleOptionViewItem, QTableView, QVBoxLayout,  # noqa: E402
                             QWidget)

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


if __name__ == "__main__":
    unittest.main()
