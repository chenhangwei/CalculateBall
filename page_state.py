"""计算页的保存 / 打开：采集页面全部输入控件，写入或读回 datafile 定义的文本数据文件。"""
import os

from PyQt5.QtCore import QSettings
from PyQt5.QtWidgets import (QAbstractSpinBox, QCheckBox, QComboBox, QFileDialog, QLineEdit, QMessageBox,
                             QRadioButton)

import calc_controller
import datafile

PAGES = {"Sphere": "SpherePage", "AirShip": "AirshipPage"}
FILE_FILTER = "计算数据文件 (*.txt);;全部文件 (*)"
# 页面顶部结论条中供人阅读的关键结果：(summary 里的名称, 控件键)
SUMMARY_FIELDS = (("工作风结论", "Conclusion"), ("生存风结论", "SurvConclusion"), ("静净浮力 kgf", "StaticNet"),
                  ("扣缆绳净浮力 kgf", "NetBuoyancy"), ("最大允许风速", "MaxWindSpeed"),
                  ("缆绳安全系数·工作", "SafetyFactor"), ("缆绳安全系数·生存", "SurvSafetyFactor"),
                  ("膜材安全系数", "FilmSF"), ("锚点悬链角 °", "IncludedAngle"))
# 与数据文件一起保存/恢复的“报告信息”读写入口，由主程序在报告页建好后挂上
hooks = {"get_info": None, "set_info": None}


def _page(ui, prefix):
    return getattr(ui, PAGES[prefix])


def _is_input(widget):
    name = widget.objectName()
    if not name or name.startswith("qt_"):
        return False
    if isinstance(widget, QLineEdit):
        return not widget.isReadOnly() and not isinstance(widget.parent(), (QAbstractSpinBox, QComboBox))
    return isinstance(widget, (QComboBox, QCheckBox, QRadioButton))


def input_widgets(ui, prefix):
    """页面内全部输入控件：{对象名: 控件}。"""
    found = {}
    for widget in _page(ui, prefix).findChildren(QLineEdit) + _page(ui, prefix).findChildren(QComboBox) \
            + _page(ui, prefix).findChildren(QCheckBox) + _page(ui, prefix).findChildren(QRadioButton):
        if _is_input(widget):
            found.setdefault(widget.objectName(), widget)
    return found


def _value_of(widget):
    if isinstance(widget, QLineEdit):
        return widget.text()
    if isinstance(widget, QComboBox):
        import i18n
        return i18n.to_zh(widget.currentText())
    return widget.isChecked()


def collect_inputs(ui, prefix):
    return {name: _value_of(widget) for name, widget in sorted(input_widgets(ui, prefix).items())}


def collect_summary(ui, prefix):
    summary = {}
    for title, key in SUMMARY_FIELDS:
        widget = getattr(ui, f"{prefix}{key}LineEdit", None)
        if widget is not None and widget.text().strip():
            summary[title] = widget.text().strip()
    return summary


def build_payload(ui, prefix):
    info = hooks["get_info"]() if hooks["get_info"] else {}
    return datafile.build_payload(
        prefix,
        collect_inputs(ui, prefix),
        {"aux_ratio_manual": calc_controller.aux_manual(prefix),
         "size_manual": calc_controller.size_manual(prefix)},
        collect_summary(ui, prefix),
        info,
    )


def apply_payload(ui, payload):
    """把数据文件内容回填到对应页面并触发重新计算；返回 (未找到的控件名, 无法匹配的下拉项)。"""
    prefix = payload["kind"]
    widgets = input_widgets(ui, prefix)
    missing, unmatched = [], []
    for name, value in sorted(payload["inputs"].items(), key=lambda item: item[0].endswith("SourceLineEdit")):
        # 出处最后回填：改膜材/缆绳参数时会清空出处
        widget = widgets.get(name)
        if widget is None:
            missing.append(name)
        elif isinstance(widget, QLineEdit):
            widget.setText(str(value))
        elif isinstance(widget, QComboBox):
            index = widget.findText(str(value))
            if index < 0:
                unmatched.append(f"{name} = {value}")
            else:
                widget.setCurrentIndex(index)
        elif value is True:
            widget.setChecked(True)
        elif value is False and not isinstance(widget, QRadioButton):
            widget.setChecked(False)
    size_key = "SphereDiameterLineEdit" if prefix == "Sphere" else "AirShipLengthLineEdit"
    has_saved_size = bool(str(payload["inputs"].get(size_key, "")).strip())
    calc_controller.set_size_manual(prefix, bool(payload["state"].get("size_manual", has_saved_size)))
    calc_controller.set_aux_manual(prefix, bool(payload["state"].get("aux_ratio_manual", False)))
    if hooks["set_info"] and payload.get("report_info"):
        hooks["set_info"](payload["report_info"])
    calc_controller.calculate_now(prefix)
    return missing, unmatched


def default_filename(ui, prefix):
    import re
    size_key, label = ("Diameter", "直径") if prefix == "Sphere" else ("Length", "长度")
    widget = getattr(ui, f"{prefix}{size_key}LineEdit", None)
    size = widget.text().strip() if widget is not None else ""
    safe = "".join(c for c in size if c.isdigit() or c == ".")
    base = f"{datafile.KIND_NAMES[prefix]}设计数据" + (f"_{label}{safe}m" if safe else "")
    info = hooks["get_info"]() if hooks["get_info"] else {}
    project = re.sub(r'[<>:"/\\|?*]', "", str(info.get("project", ""))).strip()
    return (f"{project}_{base}" if project else base) + ".txt"


def _last_data_dir():
    folder = QSettings("CalculateApp", "Paths").value("data_dir", "", str)
    return folder if folder and os.path.isdir(folder) else ""


def _remember_data_dir(path):
    folder = os.path.dirname(os.path.abspath(path))
    if folder and os.path.isdir(folder):
        QSettings("CalculateApp", "Paths").setValue("data_dir", folder)


def save_page(ui, prefix, parent=None, path=None, make_payload=None):
    """写数据文件；未给 path 时弹出保存对话框。返回保存路径，取消或失败返回 None。"""
    import report_export
    parent = parent or _page(ui, prefix)
    if report_export.ensure_project_metadata(ui, parent, action="保存计算数据") is None:
        return None
    if not path:
        last_dir = _last_data_dir()
        initial = os.path.join(last_dir, default_filename(ui, prefix)) if last_dir else default_filename(ui, prefix)
        path, _ = QFileDialog.getSaveFileName(parent, "保存计算数据", initial, FILE_FILTER)
    if not path:
        return None
    if not os.path.splitext(path)[1]:
        path += ".txt"
    try:
        datafile.write_file(path, make_payload(prefix) if make_payload else build_payload(ui, prefix))
    except OSError as error:
        QMessageBox.critical(parent, "保存失败", f"无法写入文件：\n{path}\n\n{error}")
        return None
    _remember_data_dir(path)
    return path


def choose_file(parent):
    return QFileDialog.getOpenFileName(parent, "打开计算数据", _last_data_dir(), FILE_FILTER)[0]


def load_path(ui, path, parent=None, remember=True):
    """读取并回填；数据属于另一页时自动切换到该页。返回打开的路径，失败返回 None。"""
    parent = parent or ui.SpherePage
    try:
        payload = datafile.read_file(path)
    except (OSError, datafile.DataFileError) as error:
        QMessageBox.critical(parent, "打开失败", f"{os.path.basename(path)}\n\n{error}")
        return None
    if remember:
        _remember_data_dir(path)
    prefix = payload["kind"]
    if hasattr(ui, "DesignStudioPage"):
        if hasattr(ui, "tabWidget"):
            ui.tabWidget.setCurrentWidget(ui.DesignStudioPage)
        ui.DesignStudioPage.switch_type(prefix)
    elif hasattr(ui, "tabWidget"):
        ui.tabWidget.setCurrentWidget(_page(ui, prefix))
    missing, unmatched = apply_payload(ui, payload)
    if missing or unmatched:
        lines = [f"已载入 {os.path.basename(path)}，但部分项目未能恢复："]
        if unmatched:
            lines.append("下拉选项在当前程序中不存在：\n  " + "\n  ".join(unmatched))
        if missing:
            lines.append("当前程序没有这些输入项（可能来自其他版本）：\n  " + "\n  ".join(missing[:20])
                         + ("\n  ……" if len(missing) > 20 else ""))
        QMessageBox.warning(parent, "部分恢复", "\n".join(lines))
    return path
