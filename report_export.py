"""Word 报告导出：导出页界面、从计算页收集数据、渲染图表并调用 report_docx 生成 .docx。"""
import logging
import os
import re

from PyQt5.QtCore import QSettings, Qt, QUrl
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                             QGridLayout, QGroupBox, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton,
                             QRadioButton, QTextBrowser, QTextEdit, QVBoxLayout, QWidget)

import calc_controller
import diagrams
from aerostat_model import sensitivity_speeds, wind_sweep

# (键, 标签, 提示)
INFO_FIELDS = (("project", "项目名称 *", "必填：用于区分不同项目或方案（保存/导出自动写入文件名与封面）"),
               ("description", "项目描述 *", "必填：简要说明作业场景、载荷任务或方案差异"),
               ("title", "报告标题", "留空则按“项目名称 + 尺寸 + 类型 + 设计计算报告”自动生成"),
               ("number", "报告编号", ""), ("version", "版本", "默认 V1.0"), ("organization", "编制单位", ""),
               ("author", "编制", ""), ("reviewer", "审核", ""), ("approver", "批准", ""))
OPTIONS = (("figures", "包含图表（外形、风廓线、浮力瀑布图、受力姿态、锚泊受力）", True),
           ("sensitivity", "包含风速敏感性分析", True),
           ("appendix", "包含附录（全部输入与结果参数清单、假设与符号）", True),
           ("open_after", "导出完成后自动打开文件", True))
GROUPS = {"Sphere": ("Banner", "Geometry", "Material", "Load", "Cable", "Ground", "Result1", "Result2", "Result3"),
          "AirShip": ("Banner", "Geometry", "TailAero", "Material", "Load", "Cable", "Ground", "Result1", "Result2",
                      "Result3")}
PAGES = {"Sphere": "SpherePage", "AirShip": "AirshipPage"}
FIGURE_SIZES = {"shape": (980, 470), "wind": (960, 480), "budget": (1000, 460), "tether": (1000, 520),
                "mooring": (1000, 560), "volume": (1000, 460), "sensitivity": (1000, 580), "sweep": (1000, 700),
                "tail": (1000, 620)}
AIRSHIP_SHAPE_SIZE = (800, 440)   # 飞艇外形图的数据面板在报告里由参数表代替，故可更窄
FIGURE_FONT_PT = 11.0


class ReportError(Exception):
    """可直接显示给用户的导出失败原因。"""


def _selected_prefix(ui):
    return "Sphere" if ui.radioButton_PrintSphere.isChecked() else "AirShip"


# ---------------------------------------------------------------- 界面
def setup_report_page(ui):
    """把“打印/导出”页改造成 Word 报告导出页：数据源、报告信息、内容选项、操作按钮与报告摘要预览。"""
    ui.tabWidget.setTabText(ui.tabWidget.indexOf(ui.PrintPage), "导出报告")
    layout = ui.PrintPage.layout()
    for index in range(layout.count() - 1, -1, -1):
        if layout.itemAt(index).spacerItem() is not None:
            layout.removeItem(layout.itemAt(index))
    ui.groupBox_PrintSource.setTitle("选择数据源（使用该计算页当前的输入与结果）")
    ui.groupBox_PrintActions.setTitle("操作")
    ui.pushButton_PrintPreview.setText("刷新预览")
    ppt_index = ui.horizontalLayout_PrintActions.indexOf(ui.pushButton_ExportPDF)
    ui.pushButton_ExportPPT = QPushButton("导出 PPT 报告…", ui.groupBox_PrintActions)
    ui.pushButton_ExportPPT.setObjectName("pushButton_ExportPPT")
    ui.pushButton_ExportPPT.setToolTip("生成包含动态流体/风场/系留/呼吸仿真图、原生统计图表与核心数据表的专业 PPT 报告（.pptx）")
    ui.horizontalLayout_PrintActions.insertWidget(ppt_index, ui.pushButton_ExportPPT)
    ui.pushButton_ExportPDF.setText("导出 Word 报告…")
    ui.pushButton_ExportPDF.setToolTip("生成包含摘要、设计输入、计算方法、结果图表、校核结论与附录的 Word 研究报告（.docx）")
    ui.pushButton_Print.setVisible(False)

    info_box = QGroupBox("报告信息", ui.PrintPage)
    info_box.setObjectName("groupBox_ReportInfo")
    grid = QGridLayout(info_box)
    ui.reportInfoEdits = {}
    for index, (key, label, tip) in enumerate(INFO_FIELDS):
        row, column = divmod(index, 2)
        grid.addWidget(QLabel(label + "：", info_box), row, column * 2)
        edit = QLineEdit(info_box)
        edit.setObjectName(f"ReportInfo_{key}")
        if tip:
            edit.setToolTip(tip)
            edit.setPlaceholderText(tip)
        grid.addWidget(edit, row, column * 2 + 1)
        ui.reportInfoEdits[key] = edit
    grid.setColumnStretch(1, 1)
    grid.setColumnStretch(3, 1)

    option_box = QGroupBox("报告内容", ui.PrintPage)
    option_box.setObjectName("groupBox_ReportOptions")
    option_layout = QGridLayout(option_box)
    ui.reportOptionBoxes = {}
    for index, (key, label, default) in enumerate(OPTIONS):
        box = QCheckBox(label, option_box)
        box.setObjectName(f"ReportOption_{key}")
        box.setChecked(default)
        option_layout.addWidget(box, index // 2, index % 2)
        ui.reportOptionBoxes[key] = box

    ui.reportPreview = QTextBrowser(ui.PrintPage)
    ui.reportPreview.setObjectName("ReportPreview")
    ui.reportPreview.setOpenLinks(False)
    position = layout.indexOf(ui.groupBox_PrintActions)
    layout.insertWidget(position, option_box)
    layout.insertWidget(position, info_box)
    layout.addWidget(ui.reportPreview, 1)

    settings = QSettings("CalculateApp", "Report")
    for key, edit in ui.reportInfoEdits.items():
        if key in ("organization", "author", "reviewer", "approver"):
            edit.setText(settings.value(f"info/{key}", "", str))

    refresh = lambda *_: refresh_preview(ui)  # noqa: E731
    ui.pushButton_PrintPreview.clicked.connect(refresh)
    ui.radioButton_PrintSphere.toggled.connect(refresh)
    ui.pushButton_ExportPPT.clicked.connect(lambda: export_ppt_dialog(ui))
    ui.pushButton_ExportPDF.clicked.connect(lambda: export_dialog(ui))
    if not hasattr(ui, "pushButton_ExportDXF"):
        ui.pushButton_ExportDXF = QPushButton("导出 1:1 CAD 图纸 (DXF)", ui.groupBox_PrintActions)
        ui.pushButton_ExportDXF.setObjectName("pushButton_ExportDXF")
        ui.pushButton_ExportDXF.setToolTip("导出 1:1 比例（单位 mm）飞艇/气球轮廓、副气囊、尾翼平面下料图与翼型剖面 CAD 图纸 (.dxf)")
        actions_layout = ui.groupBox_PrintActions.layout()
        if actions_layout is not None:
            actions_layout.addWidget(ui.pushButton_ExportDXF)
        ui.pushButton_ExportDXF.clicked.connect(lambda: export_dxf_dialog(ui))
    ui.tabWidget.currentChanged.connect(lambda index: refresh_preview(ui) if ui.tabWidget.widget(index) is ui.PrintPage else None)


def get_info(ui):
    edits = getattr(ui, "reportInfoEdits", None) or {}
    return {key: edit.text().strip() for key, edit in edits.items()}


def set_info(ui, info):
    edits = getattr(ui, "reportInfoEdits", None) or {}
    for key, edit in edits.items():
        if key in info:
            edit.setText(str(info[key]))


def ensure_project_metadata(ui, parent=None, action="保存/导出"):
    """确保“项目名称”和“项目描述”均已填写；若缺失则弹出必填对话框补填。

    返回 (project, description)；用户取消返回 None。
    """
    info = get_info(ui)
    project = info.get("project", "").strip()
    desc = info.get("description", "").strip()
    if project and desc:
        return project, desc

    dlg = QDialog(parent or getattr(ui, "PrintPage", None))
    dlg.setWindowTitle(f"填写项目信息 — {action}")
    dlg.setMinimumWidth(440)
    vbox = QVBoxLayout(dlg)
    tip = QLabel(f"在{action}前，请必须填写「项目名称」与「项目描述」，以便后续区分不同项目与方案：", dlg)
    tip.setWordWrap(True)
    vbox.addWidget(tip)

    form = QFormLayout()
    proj_edit = QLineEdit(project, dlg)
    proj_edit.setPlaceholderText("例如：某边防哨所 500m 通信系留气球方案 A")
    desc_edit = QPlainTextEdit(desc, dlg)
    desc_edit.setPlaceholderText("例如：海拔 1200m，载荷 50kg，抗 8 级工作风 / 10 级生存风，双副气囊方案")
    desc_edit.setFixedHeight(84)
    form.addRow("项目名称 *：", proj_edit)
    form.addRow("项目描述 *：", desc_edit)
    vbox.addLayout(form)

    err_lbl = QLabel("", dlg)
    err_lbl.setStyleSheet("color: #c62828; font-weight: bold;")
    err_lbl.setVisible(False)
    vbox.addWidget(err_lbl)

    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, dlg)
    buttons.button(QDialogButtonBox.Ok).setText("确认并继续")
    buttons.button(QDialogButtonBox.Cancel).setText("取消")
    vbox.addWidget(buttons)

    def _on_accept():
        p_val = proj_edit.text().strip()
        d_val = desc_edit.toPlainText().strip()
        if not p_val or not d_val:
            missing = []
            if not p_val:
                missing.append("项目名称")
            if not d_val:
                missing.append("项目描述")
            err_lbl.setText(f"请填写必填项：{'、'.join(missing)}")
            err_lbl.setVisible(True)
            (proj_edit if not p_val else desc_edit).setFocus()
            return
        dlg.accept()

    buttons.accepted.connect(_on_accept)
    buttons.rejected.connect(dlg.reject)
    if not project:
        proj_edit.setFocus()
    else:
        desc_edit.setFocus()

    if dlg.exec_() != QDialog.Accepted:
        return None
    project = proj_edit.text().strip()
    desc = desc_edit.toPlainText().strip()
    set_info(ui, {"project": project, "description": desc})
    return project, desc


def get_options(ui):
    return {key: box.isChecked() for key, box in ui.reportOptionBoxes.items()}


def refresh_preview(ui):
    prefix = _selected_prefix(ui)
    try:
        if not calc_controller.calculate_now(prefix):
            ui.reportPreview.setHtml("<p>该计算页的输入尚不完整或有误，无法生成报告。请先在计算页填写必要输入。</p>")
            return
        ctx = collect_context(ui, prefix, full=False)
        ui.reportPreview.setHtml(preview_html(ctx))
    except Exception as error:  # noqa: BLE001  预览失败不能影响其他功能
        logging.exception(error)
        ui.reportPreview.setHtml(f"<p>预览生成失败：{error}</p>")


VERDICT_HTML_COLORS = {"合格": "#2e7d32", "不合格": "#c62828", "—": "#999999"}


def preview_html(ctx):
    import report_docx
    report = report_docx.Report(ctx)
    state, text = report.overall()
    color = {"ok": "#2e7d32", "pending": "#ef6c00", "fail": "#c62828"}[state]
    rows = ""
    for name, value, requirement, verdict in report.key_indicators():
        verdict_color = VERDICT_HTML_COLORS.get(verdict, "#ef6c00")
        rows += (f"<tr><td>{name}</td><td align='center'>{value}</td><td align='center'>{requirement}</td>"
                 f"<td align='center'><b><font color='{verdict_color}'>{verdict}</font></b></td></tr>")
    options = ctx["options"]
    results = "4 计算结果与分析（外形、气体与浮力、重量平衡、风环境、气动力、系留受力、强度校核、最大允许风速、校核矩阵、压力系统与雨雪冰、地面系统"
    results += "、风速敏感性）" if options.get("sensitivity") else "）"
    chapters = ["摘要与主要设计指标", "1 概述", "2 设计输入与设计条件", "3 计算方法与模型", results, "5 结论与建议"]
    if options.get("appendix"):
        chapters.append("附录 A 参数清单 / B 假设 / C 符号")
    outline = "".join(f"<li>{item}</li>" for item in chapters)
    return (f"<h2>{report.title}</h2><p><b><font color='{color}'>综合结论：{text}</font></b></p>"
            "<table border='1' cellspacing='0' cellpadding='4' width='100%'>"
            "<tr bgcolor='#e8eef6'><th>指标</th><th>计算值</th><th>要求</th><th>判定</th></tr>" + rows + "</table>"
            f"<h3>报告章节</h3><ol>{outline}</ol>"
            "<p><font color='#666666'>点击“导出 PPT 报告…”生成含动态流体/风场/系留图与统计图表的 .pptx 演示文稿，或点击“导出 Word 报告…”生成完整 .docx 文档。此处仅显示摘要预览。</font></p>")


# ---------------------------------------------------------------- 数据收集
def ui_values(page):
    """页面内全部控件的当前值：{对象名: 文本 / 勾选状态}，含只读结果。"""
    values = {}
    for widget in page.findChildren(QWidget):
        name = widget.objectName()
        if not name or name.startswith("qt_"):
            continue
        if isinstance(widget, QLineEdit):
            values[name] = widget.text()
        elif isinstance(widget, QComboBox):
            values[name] = widget.currentText()
        elif isinstance(widget, QTextEdit):
            values[name] = widget.toPlainText()
        elif isinstance(widget, (QCheckBox, QRadioButton)):
            values[name] = widget.isChecked()
    return values


def input_groups(ui, prefix):
    groups = []
    for name in GROUPS[prefix]:
        box = getattr(ui, f"groupBox_{prefix}{name}", None)
        if box is None:
            continue
        items = extract_data_from_groupbox(box)
        if items:
            groups.append((box.title() or box.property("_title") or "", items))
    return groups


def collect_context(ui, prefix, full=True):
    """汇总生成报告所需的全部数据；full=False 时跳过敏感性分析与作图（预览、取文件名用）。"""
    last = calc_controller.last(prefix)
    if last is None:
        raise ReportError("该计算页还没有计算结果，请先在计算页填写输入。")
    options, info = get_options(ui), get_info(ui)
    page = getattr(ui, PAGES[prefix])
    ctx = {"kind": prefix, "inp": last["inp"], "res": last["res"], "geometry": last["geometry"],
           "drag": calc_controller.drag_report(prefix), "info": info, "options": options, "ui": ui_values(page),
           "input_groups": input_groups(ui, prefix) if full and options.get("appendix") else [], "images": {},
           "sensitivity": None, "uncertainty": last.get("uncertainty")}
    if full and options.get("sensitivity"):
        try:
            ctx["sensitivity"] = wind_sweep(last["inp"], last["res"], sensitivity_speeds(last["res"]))
        except Exception as error:  # noqa: BLE001  敏感性分析失败只影响该章节
            logging.exception(error)
    if full and options.get("figures"):
        ctx["images"] = render_figures(ui, prefix, ctx)
    return ctx


def render_figures(ui, prefix, ctx):
    """用与界面相同的画布离屏渲染浅色主题 PNG；某张图失败只缺该图。"""
    panel = getattr(ui, f"{prefix}Diagrams")
    last = calc_controller.last(prefix)
    res, req = last["res"], last["inp"].requirements
    images = {}
    sources = {"shape": (diagrams.ShapeCanvas, panel.shape.data), "wind": (diagrams.WindCanvas, panel.wind.data),
               "budget": (diagrams.BudgetCanvas, panel.budget.data), "tether": (diagrams.TetherCanvas, panel.tether.data),
               "mooring": (diagrams.MooringCanvas, getattr(panel, "mooring", None).data if getattr(panel, "mooring", None) else None),
               "volume": (diagrams.VolumeCanvas, panel.volume.data),
               "sweep": (diagrams.SweepCanvas, panel.sweep.data)}
    if getattr(panel, "tail", None) is not None and panel.tail.data:
        sources["tail"] = (diagrams.TailCanvas, panel.tail.data)
    rows = ctx.get("sensitivity")
    if ctx["options"].get("sensitivity") and rows:
        wind = res["work"]["wind"]
        sources["sensitivity"] = (diagrams.SensitivityCanvas, {
            "rows": rows, "work_v10": wind["speed_10"], "max_v10": res["max_wind"]["speed_10"] if res["max_wind"]["scale"] > 0 else None,
            "req_cable_sf": req.cable_sf, "req_film_sf": req.film_sf,
            "ratio_target": wind["speed_target"] / wind["speed_10"] if wind["speed_10"] > 0 else 1.0})
    for key, (canvas_class, data) in sources.items():
        if not data:
            continue
        if key == "shape" and prefix == "AirShip":
            data = dict(data, info=[])
        try:
            canvas = canvas_class()
            canvas.set_data(data)
            width, height = AIRSHIP_SHAPE_SIZE if key == "shape" and prefix == "AirShip" else FIGURE_SIZES[key]
            images[key] = diagrams.render_png(canvas, width, height, 2, FIGURE_FONT_PT)
        except Exception as error:  # noqa: BLE001
            logging.exception(error)
    return images


# ---------------------------------------------------------------- 导出
def default_filename(ui, prefix):
    try:
        import report_docx
    except ModuleNotFoundError as error:
        raise ReportError(f"缺少导出 Word 所需的依赖库（{error.name}），请运行 pip install python-docx 安装。") from error
    ctx = collect_context(ui, prefix, full=False)
    title = report_docx.Report(ctx).title
    project = ctx["info"].get("project", "").strip()
    raw = title if (not project or project in title) else f"{project}_{title}"
    return re.sub(r'[<>:"/\\|?*]', "", raw).strip() or "设计计算报告"


def export_report(ui, prefix, path):
    """重新计算并生成报告到 path；失败抛 ReportError。"""
    try:
        import report_docx
    except ModuleNotFoundError as error:
        raise ReportError(f"缺少导出 Word 所需的依赖库（{error.name}），请运行 pip install python-docx 安装。") from error
    QApplication.setOverrideCursor(Qt.WaitCursor)
    try:
        if not calc_controller.calculate_now(prefix):
            raise ReportError("当前输入不完整或有误，无法计算。请先在计算页填写必要输入。")
        ctx = collect_context(ui, prefix)
        try:
            report_docx.generate(path, ctx)
        except PermissionError as error:
            raise ReportError(f"无法写入文件，可能已在 Word 中打开：\n{path}") from error
    finally:
        QApplication.restoreOverrideCursor()
    settings = QSettings("CalculateApp", "Report")
    for key in ("organization", "author", "reviewer", "approver"):
        settings.setValue(f"info/{key}", ctx["info"].get(key, ""))
    return path


def _last_export_dir():
    settings = QSettings("CalculateApp", "Paths")
    for key in ("export_dir", "data_dir"):
        folder = settings.value(key, "", str)
        if folder and os.path.isdir(folder):
            return folder
    return ""


def _remember_export_dir(path):
    folder = os.path.dirname(os.path.abspath(path))
    if folder and os.path.isdir(folder):
        QSettings("CalculateApp", "Paths").setValue("export_dir", folder)


def export_dialog(ui):
    if ensure_project_metadata(ui, ui.PrintPage, action="导出 Word 报告") is None:
        return None
    prefix = _selected_prefix(ui)
    try:
        name = default_filename(ui, prefix)
    except ReportError as error:
        QMessageBox.warning(ui.PrintPage, "无法导出", str(error))
        return None
    last_dir = _last_export_dir()
    initial = os.path.join(last_dir, f"{name}.docx") if last_dir else f"{name}.docx"
    path, _ = QFileDialog.getSaveFileName(ui.PrintPage, "导出 Word 报告", initial, "Word 文档 (*.docx)")
    if not path:
        return None
    if not path.lower().endswith(".docx"):
        path += ".docx"
    try:
        export_report(ui, prefix, path)
    except ReportError as error:
        QMessageBox.warning(ui.PrintPage, "导出失败", str(error))
        return None
    except Exception as error:  # noqa: BLE001
        logging.exception(error)
        QMessageBox.critical(ui.PrintPage, "导出失败", f"生成报告时出错：\n{error}")
        return None
    _remember_export_dir(path)
    if get_options(ui).get("open_after"):
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(path)))
    else:
        QMessageBox.information(ui.PrintPage, "导出成功", f"报告已保存至：\n{path}")
    return path


def export_ppt_report(ui, prefix, path):
    """重新计算并生成 PPT 报告到 path；失败抛 ReportError。"""
    try:
        import report_pptx
    except ModuleNotFoundError as error:
        raise ReportError(f"缺少导出 PPT 所需的依赖库（{error.name}），请运行 pip install python-pptx Pillow 安装。") from error
    QApplication.setOverrideCursor(Qt.WaitCursor)
    try:
        if not calc_controller.calculate_now(prefix):
            raise ReportError("当前输入不完整或有误，无法计算。请先在计算页填写必要输入。")
        ctx = collect_context(ui, prefix)
        try:
            report_pptx.generate(path, ctx)
        except PermissionError as error:
            raise ReportError(f"无法写入文件，可能已在 PowerPoint 中打开：\n{path}") from error
    finally:
        QApplication.restoreOverrideCursor()
    settings = QSettings("CalculateApp", "Report")
    for key in ("organization", "author", "reviewer", "approver"):
        settings.setValue(f"info/{key}", ctx["info"].get(key, ""))
    return path


def export_ppt_dialog(ui):
    if ensure_project_metadata(ui, ui.PrintPage, action="导出 PPT 报告") is None:
        return None
    prefix = _selected_prefix(ui)
    try:
        name = default_filename(ui, prefix)
    except ReportError as error:
        QMessageBox.warning(ui.PrintPage, "无法导出", str(error))
        return None
    last_dir = _last_export_dir()
    initial = os.path.join(last_dir, f"{name}.pptx") if last_dir else f"{name}.pptx"
    path, _ = QFileDialog.getSaveFileName(ui.PrintPage, "导出 PPT 报告", initial, "PowerPoint 演示文稿 (*.pptx)")
    if not path:
        return None
    if not path.lower().endswith(".pptx"):
        path += ".pptx"
    try:
        export_ppt_report(ui, prefix, path)
    except ReportError as error:
        QMessageBox.warning(ui.PrintPage, "导出失败", str(error))
        return None
    except Exception as error:  # noqa: BLE001
        logging.exception(error)
        QMessageBox.critical(ui.PrintPage, "导出失败", f"生成 PPT 报告时出错：\n{error}")
        return None
    _remember_export_dir(path)
    if get_options(ui).get("open_after"):
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(path)))
    else:
        QMessageBox.information(ui.PrintPage, "导出成功", f"PPT 报告已保存至：\n{path}")
    return path


def export_dxf(ui, prefix, path):
    """生成 1:1 工程轮廓与尾翼 CAD 图纸 (.dxf)。"""
    import dxf_export
    if not calc_controller.calculate_now(prefix):
        raise ReportError("当前输入不完整或有误，无法计算。请先在计算页填写必要输入。")
    ctx = collect_context(ui, prefix, full=False)
    shape = dict(ctx["geometry"]["shape"])
    panel = getattr(ui, f"{prefix}Diagrams", None)
    if panel is not None and getattr(panel, "shape", None) is not None and panel.shape.data:
        shape.setdefault("aux_h", panel.shape.data.get("aux_h", 0.0))
    project = ctx["info"].get("project", "").strip()
    desc = ctx["info"].get("description", "").strip()
    base_title = ctx["info"].get("title") or default_filename(ui, prefix)
    title = base_title if (not project or project in base_title) else f"{project} - {base_title}"
    if desc:
        short_desc = desc.replace("\n", " ")[:48]
        title = f"{title} ({short_desc})"
    content = (
        dxf_export.build_sphere_dxf(shape, title=title)
        if prefix == "Sphere"
        else dxf_export.build_airship_dxf(shape, title=title)
    )
    # 与 DXF HEADER 中的 $DWGCODEPAGE = ANSI_936 严格一致，确保 AutoCAD/中望/浩辰中文无乱码
    with open(path, "w", encoding="gb18030", errors="replace") as fp:
        fp.write(content)
    return path


def export_dxf_dialog(ui):
    if ensure_project_metadata(ui, ui.PrintPage, action="导出 1:1 CAD 图纸 (DXF)") is None:
        return None
    prefix = _selected_prefix(ui)
    try:
        name = default_filename(ui, prefix)
    except ReportError as error:
        QMessageBox.warning(ui.PrintPage, "无法导出", str(error))
        return None
    last_dir = _last_export_dir()
    suffix = "1比1轮廓图纸" if prefix == "Sphere" else "1比1轮廓与尾翼图纸"
    initial = os.path.join(last_dir, f"{name}_{suffix}.dxf") if last_dir else f"{name}_{suffix}.dxf"
    path, _ = QFileDialog.getSaveFileName(ui.PrintPage, "导出 1:1 CAD 图纸 (DXF)", initial, "AutoCAD DXF 图纸 (*.dxf)")
    if not path:
        return None
    if not path.lower().endswith(".dxf"):
        path += ".dxf"
    try:
        export_dxf(ui, prefix, path)
    except ReportError as error:
        QMessageBox.warning(ui.PrintPage, "导出失败", str(error))
        return None
    except Exception as error:  # noqa: BLE001
        logging.exception(error)
        QMessageBox.critical(ui.PrintPage, "导出失败", f"生成 DXF 图纸时出错：\n{error}")
        return None
    _remember_export_dir(path)
    QMessageBox.information(ui.PrintPage, "导出成功", f"1:1 CAD 图纸（单位 mm）已保存至：\n{path}")
    return path


# ---------------------------------------------------------------- 把参数从分组框里抽成 (名称, 值, 单位)
def extract_data_from_groupbox(groupbox):
    """从 GroupBox 中提取 (名称, 值, 单位)；子标题以 ("###SUBTITLE###", 标题, "") 表示。"""
    results = []

    def traverse_layout(layout):
        if not layout:
            return
        for i in range(layout.count()):
            item = layout.itemAt(i)
            if item.layout():
                sub_layout = item.layout()
                process_row_layout(sub_layout)
                traverse_layout(sub_layout)
            elif item.widget():
                widget = item.widget()
                # 隐藏的控件（如无帆时的兜帆/翼帆参数）不提取；折叠的节正文仍提取
                if widget.isHidden() and not widget.property("sectionBody"):
                    continue
                if isinstance(widget, QGroupBox):
                    if widget.title():
                        results.append(("###SUBTITLE###", widget.title(), ""))
                    traverse_layout(widget.layout())
                elif isinstance(widget, QWidget) and widget.layout():
                    traverse_layout(widget.layout())

    def process_row_layout(layout):
        widgets = []
        has_unchecked_checkbox = False
        for i in range(layout.count()):
            w = layout.itemAt(i).widget()
            if w and not w.isHidden():
                widgets.append(w)
                if isinstance(w, QCheckBox) and not w.isChecked():
                    has_unchecked_checkbox = True
        if not widgets or has_unchecked_checkbox:
            return

        has_input = any(isinstance(w, (QLineEdit, QTextEdit, QComboBox, QRadioButton, QCheckBox)) for w in widgets)
        if not has_input:
            text = " ".join([w.text().strip().lstrip("▾▸ ").strip() for w in widgets if isinstance(w, QLabel) and w.text().strip()])
            if text:
                results.append(("###SUBTITLE###", text, ""))
            return

        radio_buttons = [w for w in widgets if isinstance(w, QRadioButton)]
        if radio_buttons:
            label_text = ""
            for w in widgets:
                if isinstance(w, QLabel):
                    label_text = w.text().strip().replace(":", "").replace("：", "")
                    break
            checked_text = next((rb.text() for rb in radio_buttons if rb.isChecked()), "")
            if label_text and checked_text and not any(r[0] == label_text for r in results):
                results.append((label_text, checked_text, ""))
            return

        for idx, w in enumerate(widgets):
            if not isinstance(w, (QLineEdit, QTextEdit, QComboBox)):
                continue
            value = w.text() if isinstance(w, QLineEdit) else (w.toPlainText() if isinstance(w, QTextEdit) else w.currentText())
            name, unit = "", ""
            for k in range(idx - 1, -1, -1):
                prev_w = widgets[k]
                if isinstance(prev_w, QLabel):
                    # 前一个控件是输入框时，这个标签是它的单位，不是当前控件的名称
                    if k > 0 and isinstance(widgets[k - 1], (QLineEdit, QComboBox)):
                        continue
                    text = prev_w.text().strip().replace(":", "").replace("：", "")
                    if text:
                        name = text
                        break
                elif isinstance(prev_w, QCheckBox):
                    if prev_w.text():
                        name = prev_w.text()
                        break
                elif isinstance(prev_w, (QLineEdit, QComboBox)):
                    break
            if not name and idx > 0 and (w.width() < 60 or "Quantity" in w.objectName()):
                name = "数量"
            if idx + 1 < len(widgets) and isinstance(widgets[idx + 1], QLabel):
                unit = widgets[idx + 1].text().strip()
            if not name:
                continue
            if name == "数量" and results and "数量" not in results[-1][0]:
                name = f"{results[-1][0]} (数量)"
            if not any(r[0] == name for r in results):
                results.append((name, value, unit))

    traverse_layout(groupbox.layout())
    return results
