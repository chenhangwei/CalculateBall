"""项目文件管理：未保存判断、对比方案随文件保存、自动保存与异常退出恢复。"""
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt5.QtCore import QCoreApplication, Qt  # noqa: E402
from PyQt5.QtGui import QCloseEvent  # noqa: E402
from PyQt5.QtWidgets import QApplication, QMessageBox, QWidget  # noqa: E402

import datafile  # noqa: E402
import page_state  # noqa: E402
import project_files  # noqa: E402
import scheme_compare  # noqa: E402

QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts)   # 其他测试随后会导入 QtWebEngine
app = QApplication.instance() or QApplication([])


class ProjectFilesTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.inputs = {"Sphere": {"SphereDiameterLineEdit": "10"}, "AirShip": {"AirShipLengthLineEdit": "20"}}
        self.recent = {}
        for target in (patch.object(page_state, "build_payload",
                                    lambda ui, kind: datafile.build_payload(kind, self.inputs[kind])),
                       patch.object(page_state, "load_path", self._load),
                       patch.object(page_state, "save_page", self._save),
                       patch.object(project_files, "remember_recent", lambda path: None)):
            target.start()
            self.addCleanup(target.stop)
        self.schemes = []
        self.manager = self.make_manager()

    def make_manager(self):
        self.window = QWidget()
        manager = project_files.ProjectManager(object(), self.window, self.schemes, self.folder.name)
        self.addCleanup(manager.finish)
        return manager

    def _load(self, ui, path, parent=None, remember=True):
        payload = datafile.read_file(path)
        self.inputs[payload["kind"]] = payload["inputs"]
        return path

    def _save(self, ui, prefix, parent=None, path=None, make_payload=None):
        path = path or os.path.join(self.folder.name, f"{prefix}_saved.txt")
        datafile.write_file(path, make_payload(prefix))
        return path

    def scheme(self, prefix="Sphere", name="方案1", size="10"):
        key = "SphereDiameterLineEdit" if prefix == "Sphere" else "AirShipLengthLineEdit"
        return {"name": name, "prefix": prefix, "metrics": [("直径", size)],
                "payload": datafile.build_payload(prefix, {key: size})}

    def test_dirty_tracks_inputs_per_page_without_schemes(self):
        self.assertEqual(self.manager.dirty_pages(), [])
        self.inputs["AirShip"]["AirShipLengthLineEdit"] = "21"
        self.assertEqual(self.manager.dirty_pages(), ["AirShip"])
        self.manager.save("AirShip")
        self.schemes.append(self.scheme())
        self.assertEqual(self.manager.dirty_pages(), [])

    def test_schemes_are_saved_and_restored_with_the_file(self):
        self.schemes += [self.scheme(), self.scheme("AirShip")]
        path = self.manager.save("Sphere")
        self.schemes[:] = [self.schemes[1]]
        self.manager.mark_saved("Sphere")
        self.manager.open(path)
        self.assertEqual(sorted(s["prefix"] for s in self.schemes), ["AirShip", "Sphere"])
        self.assertEqual(self.schemes[-1]["metrics"], [("直径", "10")])
        self.assertFalse(self.manager.is_dirty("Sphere"))
        # 再次打开同一个文件不应重复添加已有方案
        self.manager.open(path)
        self.assertEqual(len(self.schemes), 2)

    def test_opening_another_same_kind_file_preserves_existing_schemes(self):
        airship_a = self.scheme("AirShip", name="方案1 · 飞艇A", size="20")
        self.schemes.append(airship_a)
        path_b = os.path.join(self.folder.name, "airship_b.txt")
        datafile.write_file(path_b, datafile.build_payload("AirShip", {"AirShipLengthLineEdit": "30"}))
        with patch.object(QMessageBox, "question") as ask:
            opened = self.manager.open(path_b)
        self.assertEqual(opened, path_b)
        ask.assert_not_called()
        self.assertEqual([s["name"] for s in self.schemes], ["方案1 · 飞艇A"])
        self.schemes.append(self.scheme("AirShip", name="方案2 · airship_b", size="30"))
        self.assertEqual([s["name"] for s in self.schemes], ["方案1 · 飞艇A", "方案2 · airship_b"])

    def test_compare_dialog_clear_all(self):
        schemes = [self.scheme("AirShip", name="方案1", size="20"), self.scheme("AirShip", name="方案2", size="30")]
        dialog = scheme_compare.CompareDialog(schemes, lambda s: None)
        self.addCleanup(dialog.close)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            dialog._clear()
        self.assertEqual(len(schemes), 2)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            dialog._clear()
        self.assertEqual(schemes, [])
        self.assertEqual(dialog.table.columnCount(), 0)

    def test_add_scheme_uses_filename_and_monotonic_sequence(self):
        import types
        import design_studio

        stub = types.SimpleNamespace(
            ui=object(),
            active_prefix="AirShip",
            _schemes=[],
            _scheme_seq=0,
            project=types.SimpleNamespace(paths={"Sphere": None, "AirShip": None}),
            _show_toast=lambda msg: None,
        )
        with patch.object(scheme_compare, "snapshot", side_effect=lambda ui, prefix, name: {"name": name, "prefix": prefix}):
            design_studio.DesignStudioWidget.add_scheme(stub)
            stub.project.paths["AirShip"] = os.path.join(self.folder.name, "飞艇A.txt")
            design_studio.DesignStudioWidget.add_scheme(stub)
            del stub._schemes[0]
            stub.project.paths["AirShip"] = os.path.join(self.folder.name, "飞艇B.txt")
            design_studio.DesignStudioWidget.add_scheme(stub)
        self.assertEqual([s["name"] for s in stub._schemes], ["方案2 · 飞艇A", "方案3 · 飞艇B"])
        with patch.object(scheme_compare, "snapshot", return_value=None):
            design_studio.DesignStudioWidget.add_scheme(stub)
        self.assertEqual(stub._scheme_seq, 3)

    def test_close_asks_and_cancel_keeps_the_window(self):
        self.inputs["Sphere"]["SphereDiameterLineEdit"] = "11"
        for answer, accepted in ((QMessageBox.Cancel, False), (QMessageBox.Discard, True)):
            event = QCloseEvent()
            with patch.object(QMessageBox, "question", return_value=answer):
                QApplication.sendEvent(self.window, event)
            self.assertEqual(event.isAccepted(), accepted)

    def _crash(self):
        """模拟异常退出：留下恢复文件，进程号换成别的且没有存活的锁。"""
        self.inputs["Sphere"]["SphereDiameterLineEdit"] = "12"
        self.manager.autosave()
        source = self.manager._autosave_path("Sphere")
        target = os.path.join(self.folder.name, "999999_Sphere.txt")
        os.replace(source, target)
        self.inputs["Sphere"]["SphereDiameterLineEdit"] = "10"
        return target

    def test_recovery_restores_unsaved_work_and_leaves_it_unsaved(self):
        left = self._crash()
        manager = self.make_manager()
        self.assertEqual(manager.recoverable(), [left])
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            manager.offer_recovery()
        self.assertEqual(self.inputs["Sphere"]["SphereDiameterLineEdit"], "12")
        self.assertTrue(manager.is_dirty("Sphere"))
        self.assertFalse(os.path.exists(left))

    def test_own_running_session_is_not_offered_and_normal_exit_leaves_nothing(self):
        self.inputs["Sphere"]["SphereDiameterLineEdit"] = "12"
        self.manager.autosave()
        self.assertEqual(self.manager.recoverable(), [])
        self.manager.finish()
        self.assertEqual([f for f in os.listdir(self.folder.name) if f.endswith(".txt")], [])

    def test_bad_scheme_section_is_rejected(self):
        payload = datafile.build_payload("Sphere", {})
        payload["schemes"] = [{"name": "x"}]
        with self.assertRaises(datafile.DataFileError):
            datafile.loads(json.dumps(payload))


if __name__ == "__main__":
    unittest.main()
