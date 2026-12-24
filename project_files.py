"""项目文件管理：当前文件、未保存提醒、自动保存与异常退出后的恢复、最近文件。

气球页与飞艇页各自对应一个数据文件；对比方案随所保存的页面一起写入文件。
"""
import json
import logging
import os

from PyQt5.QtCore import QEvent, QLockFile, QObject, QSettings, QStandardPaths, QTimer
from PyQt5.QtWidgets import QMessageBox

import datafile
import page_state

AUTOSAVE_MS = 60_000
MAX_RECENT = 8


def autosave_dir():
    base = os.environ.get("CALCULATEAPP_DATA_DIR") or os.path.join(
        QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation), "CalculateApp")
    return os.path.join(base, "autosave")


def recent_files():
    raw = QSettings("CalculateApp", "Paths").value("recent", "[]", str)
    try:
        paths = json.loads(raw)
    except ValueError:
        return []
    return [p for p in paths if isinstance(p, str) and os.path.isfile(p)]


def remember_recent(path):
    path = os.path.abspath(path)
    others = [p for p in recent_files() if os.path.normcase(p) != os.path.normcase(path)]
    QSettings("CalculateApp", "Paths").setValue("recent", json.dumps(([path] + others)[:MAX_RECENT], ensure_ascii=False))


class ProjectManager(QObject):
    """schemes 为方案对比列表（与界面共用同一个对象）。"""

    def __init__(self, ui, window, schemes, folder=None):
        super().__init__(window)
        self.ui, self.window, self.schemes = ui, window, schemes
        self.paths = {"Sphere": None, "AirShip": None}
        self._title = window.windowTitle()
        self._folder = folder or autosave_dir()
        self._session = os.path.join(self._folder, str(os.getpid()))
        self._lock = None
        self._saved = {}
        self._autosaved = {}
        for prefix in self.paths:
            self.mark_saved(prefix)
        window.installEventFilter(self)
        self._timer = QTimer(self)
        self._timer.setInterval(AUTOSAVE_MS)
        self._timer.timeout.connect(self.autosave)
        self._timer.start()

    # ---- 状态
    def _content(self, prefix):
        payload = page_state.build_payload(self.ui, prefix)
        inputs, state = payload["inputs"], payload["state"]
        # 自动模式下尺寸与副气囊比例由程序推算，不算用户修改
        size_key = "SphereDiameterLineEdit" if prefix == "Sphere" else "AirShipLengthLineEdit"
        for flag, key in (("size_manual", size_key), ("aux_ratio_manual", f"{prefix}AuxiliaryAirbagRatioLineEdit")):
            if state.get(flag) is False:
                inputs.pop(key, None)
        return json.dumps([inputs, state], ensure_ascii=False, sort_keys=True)

    def mark_saved(self, prefix, path=None):
        self._saved[prefix] = self._content(prefix)
        if path:
            self.paths[prefix] = path
        self._discard_autosave(prefix)
        self.refresh_title()

    def is_dirty(self, prefix):
        return self._content(prefix) != self._saved[prefix]

    def dirty_pages(self):
        return [prefix for prefix in self.paths if self.is_dirty(prefix)]

    def refresh_title(self):
        names = [os.path.basename(path) for path in self.paths.values() if path]
        self.window.setWindowTitle(self._title + (" — " + "，".join(names) if names else ""))

    # ---- 保存 / 打开
    def _full_payload(self, prefix):
        payload = page_state.build_payload(self.ui, prefix)
        payload["schemes"] = [s for s in self.schemes if s["prefix"] == prefix]
        return payload

    def save(self, prefix, save_as=False):
        """已有文件时直接覆盖，否则（或另存为）弹出对话框；成功返回路径。"""
        path = page_state.save_page(self.ui, prefix, self.window, None if save_as else self.paths[prefix],
                                    self._full_payload)
        if path:
            self.mark_saved(prefix, path)
            remember_recent(path)
        return path

    def open(self, path=None):
        path = path or page_state.choose_file(self.window)
        if not path:
            return None
        try:
            payload = datafile.read_file(path)
        except (OSError, datafile.DataFileError):
            payload = None   # 由 load_path 给出错误提示
        if payload is not None and not self._confirm([payload["kind"]], "打开新文件"):
            return None
        if page_state.load_path(self.ui, path, self.window) is None:
            return None
        self._adopt(payload)
        self.mark_saved(payload["kind"], path)
        remember_recent(path)
        return path

    @staticmethod
    def _scheme_key(scheme):
        return json.dumps(scheme, ensure_ascii=False, sort_keys=True)

    def _adopt(self, payload):
        seen = {self._scheme_key(s) for s in self.schemes}
        for scheme in payload.get("schemes", []):
            key = self._scheme_key(scheme)
            if key not in seen:
                self.schemes.append(scheme)
                seen.add(key)

    def _confirm(self, prefixes, action):
        """有未保存修改时询问；返回 False 表示用户取消。"""
        for prefix in prefixes:
            if not self.is_dirty(prefix):
                continue
            answer = QMessageBox.question(
                self.window, "尚未保存", f"{datafile.KIND_NAMES[prefix]}的修改还没有保存。{action}前要保存吗？",
                QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
            if answer == QMessageBox.Cancel or (answer == QMessageBox.Save and not self.save(prefix)):
                return False
        return True

    def eventFilter(self, obj, event):
        if obj is self.window and event.type() == QEvent.Close:
            if not self._confirm(self.dirty_pages(), "退出"):
                event.ignore()
                return True
            self.finish()
        return super().eventFilter(obj, event)

    # ---- 自动保存
    def _autosave_path(self, prefix):
        return f"{self._session}_{prefix}.txt"

    def autosave(self):
        """有未保存修改且内容变化时写入恢复文件；失败只记日志，不打断设计。"""
        for prefix in self.dirty_pages():
            content = self._content(prefix)
            if self._autosaved.get(prefix) == content:
                continue
            try:
                os.makedirs(self._folder, exist_ok=True)
                if self._lock is None:
                    self._lock = QLockFile(self._session + ".lock")
                    self._lock.setStaleLockTime(0)
                    self._lock.tryLock(0)
                payload = self._full_payload(prefix)
                payload["original_path"] = self.paths[prefix] or ""
                datafile.write_file(self._autosave_path(prefix), payload)
                self._autosaved[prefix] = content
            except OSError as error:
                logging.warning("自动保存失败：%s", error)

    def _discard_autosave(self, prefix):
        self._autosaved.pop(prefix, None)
        try:
            os.remove(self._autosave_path(prefix))
        except OSError:
            pass

    def finish(self):
        """正常退出：停止自动保存并清除本次的恢复文件。"""
        self._timer.stop()
        for prefix in self.paths:
            self._discard_autosave(prefix)
        if self._lock is not None:
            self._lock.unlock()
            self._lock = None

    def recoverable(self):
        """上次异常退出留下的恢复文件；仍在运行的其他窗口的文件不算。"""
        if not os.path.isdir(self._folder):
            return []
        found = []
        for name in sorted(os.listdir(self._folder)):
            session, _, rest = name.partition("_")
            if not rest.endswith(".txt") or session == str(os.getpid()):
                continue
            lock = QLockFile(os.path.join(self._folder, session + ".lock"))
            lock.setStaleLockTime(0)
            if lock.tryLock(0):
                lock.unlock()
                found.append(os.path.join(self._folder, name))
        return found

    def offer_recovery(self):
        for path in self.recoverable():
            try:
                payload = datafile.read_file(path)
            except (OSError, datafile.DataFileError) as error:
                logging.warning("恢复文件无法读取：%s（%s）", path, error)
                continue
            answer = QMessageBox.question(
                self.window, "恢复未保存的设计",
                f"上次没有正常退出，留有{payload['kind_name']}的自动保存内容（{payload['saved_at']}）。要恢复吗？\n"
                "选“否”将删除这份内容。", QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
            if answer == QMessageBox.Yes:
                if page_state.load_path(self.ui, path, self.window, remember=False) is None:
                    continue
                self._adopt(payload)
                original = payload.get("original_path")
                self.paths[payload["kind"]] = original if original and os.path.isfile(original) else None
                self._saved[payload["kind"]] = ""   # 恢复的内容仍算未保存
                self.autosave()
                self.refresh_title()
            try:
                os.remove(path)
            except OSError as error:
                logging.warning("恢复文件无法删除：%s", error)
