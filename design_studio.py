"""一体化三维设计台：基于 QMainWindow 停靠架构，三维主视口自动铺满可用空间，
其余所有栏目（结论KPI、集中式数据输入、智能助手与实时曲线）均支持折叠、隐藏、弹出为独立窗体及钉挂。
"""
import json
import math
import os

from PyQt5.QtCore import QByteArray, QEvent, QObject, QPoint, QRect, QSettings, QSize, Qt, QTimer
from PyQt5.QtGui import QColor, QKeySequence, QPainter, QPen
from PyQt5.QtWidgets import (QApplication, QComboBox, QDialog, QDockWidget, QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout,
                             QLineEdit, QMainWindow, QMenu, QPushButton, QScrollArea, QShortcut, QSizePolicy,
                             QStackedWidget, QTabWidget, QTextBrowser, QToolButton, QVBoxLayout, QWidget)

import calc_controller
import guidance
import page_state
import project_files
import scheme_compare
import workflow
from aerostat_3d import Aerostat3DWidget
from aerostat_audio import AerostatAudioEngine
from aerostat_physics import kn_to_kg
from check_matrix import build_matrix
from credibility_panel import CredibilityPanel
from diagrams import BudgetCanvas, MooringCanvas, TetherCanvas, VolumeCanvas, WindCanvas
from i18n import tr
from intelligent_assistant import AssistantPanel, WindSensitivityCanvas, analyze_design
from matrix_panel import MatrixPanel

LAYOUT_VERSION = 2  # 默认布局变化时递增：旧的停靠状态不再恢复


class FlowLayout(QLayout):
    """自适应流式布局：宽屏时单行排列，窄屏/多窗口并排时自动折行，绝不撑宽窗口或裁切按钮。"""

    def __init__(self, parent=None, margin=6, h_spacing=6, v_spacing=4):
        super().__init__(parent)
        self._items = []
        self._h_space = h_spacing
        self._v_space = v_spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect, test_only):
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line_h = eff.x(), eff.y(), 0
        for item in self._items:
            hint = item.sizeHint()
            next_x = x + hint.width() + self._h_space
            if next_x - self._h_space > eff.right() and line_h > 0:
                x = eff.x()
                y += line_h + self._v_space
                next_x = x + hint.width() + self._h_space
                line_h = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = next_x
            line_h = max(line_h, hint.height())
        return y + line_h - rect.y() + m.bottom()


class _CollapsibleDock(QDockWidget):
    """支持一键折叠、隐藏、弹出独立窗体与钉挂的停靠面板。"""

    def __init__(self, title, content_widget, parent=None):
        super().__init__(title, parent)
        self.setObjectName(f"Dock_{title}")
        self.setFeatures(QDockWidget.DockWidgetClosable | QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable)
        self.setAllowedAreas(Qt.AllDockWidgetAreas)

        self._content = content_widget
        self._collapsed = False

        bar = QWidget(self)
        hl = QHBoxLayout(bar)
        hl.setContentsMargins(8, 3, 6, 3)
        hl.setSpacing(4)

        self._lbl = QLabel(title, bar)
        self._lbl.setStyleSheet("font-weight: bold; font-size: 9pt;")
        hl.addWidget(self._lbl, 1)

        self._btn_collapse = QToolButton(bar)
        self._btn_collapse.setText("▾")
        self._btn_collapse.setToolTip("折叠 / 展开面板内容")
        self._btn_collapse.setFixedSize(22, 20)
        self._btn_collapse.clicked.connect(self.toggle_collapse)

        self._btn_float = QToolButton(bar)
        self._btn_float.setText("⤢")
        self._btn_float.setToolTip("弹出为独立窗体 / 钉挂回主界面")
        self._btn_float.setFixedSize(22, 20)
        self._btn_float.clicked.connect(self.toggle_floating)

        self._btn_close = QToolButton(bar)
        self._btn_close.setText("✕")
        self._btn_close.setToolTip("隐藏面板（可从顶部工作区栏恢复）")
        self._btn_close.setFixedSize(22, 20)
        self._btn_close.clicked.connect(self.hide)

        for b in (self._btn_collapse, self._btn_float, self._btn_close):
            b.setCursor(Qt.PointingHandCursor)
            b.setAutoRaise(True)
            hl.addWidget(b)

        self.setTitleBarWidget(bar)
        self.setWidget(content_widget)
        self.topLevelChanged.connect(self._on_float_changed)

    def toggle_collapse(self):
        self._collapsed = not self._collapsed
        self._content.setVisible(not self._collapsed)
        self._btn_collapse.setText("▸" if self._collapsed else "▾")
        if self._collapsed:
            self.setMaximumHeight(32)
        else:
            self.setMaximumHeight(16777215)

    def toggle_floating(self):
        self.setFloating(not self.isFloating())

    def _on_float_changed(self, floating):
        self._btn_float.setText("📌" if floating else "⤢")
        self._btn_float.setToolTip("钉挂回主界面" if floating else "弹出为独立窗体")


# 默认高频输入字段（当用户尚未积累足够编辑记录时作为初始推荐）
_DEFAULT_FREQ = {
    "Sphere": ["CustomerLoad", "Diameter", "TargetHeight", "WindPressure", "SurvivalWind", "Altitude"],
    "AirShip": ["CustomerLoad", "Length", "TargetHeight", "WindPressure", "SurvivalWind", "AoA"],
}
_FIELD_LABELS = {
    "CustomerLoad": ("客户负载", "kg"),
    "Diameter": ("球体直径", "m"),
    "Length": ("飞艇长度", "m"),
    "DLRatio": ("径长比", ""),
    "TargetHeight": ("目标高度", "m"),
    "WindPressure": ("工作风速", "m/s"),
    "SurvivalWind": ("生存风速", "m/s"),
    "Altitude": ("场地海拔", "m"),
    "AoA": ("配平攻角", "°"),
    "GroundTemperature": ("场地温度", "℃"),
    "FillFraction": ("充盈度", ""),
    "OverPressure": ("内部超压", "Pa"),
    "FilmUnitWeight": ("膜材克重", "kg/m²"),
    "CableUnitWeight": ("缆绳米重", "kg/m"),
    "StayDays": ("滞空天数", "天"),
    "OtherWeight": ("其他重量", "kg"),
}


class _TranslucentHUD(QFrame):
    """主三维视口角落的半透明悬浮卡片基类，支持背景透明度调节（文字始终100%不透明）、一键折叠与日/夜主题自适应。"""

    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setObjectName("QuickHUD")
        self.setFrameShape(QFrame.NoFrame)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._collapsed = False
        self._dark = False
        self._bg_alpha = 195
        self._root = QVBoxLayout(self)
        self._root.setContentsMargins(10, 7, 10, 8)
        self._root.setSpacing(5)

        hdr = QHBoxLayout()
        hdr.setSpacing(6)
        self._title_lbl = QLabel(title, self)
        self._title_lbl.setStyleSheet("font-weight: bold; font-size: 9pt; background: transparent;")
        hdr.addWidget(self._title_lbl, 1)

        self._btn_col = QToolButton(self)
        self._btn_col.setText("▾")
        self._btn_col.setFixedSize(20, 18)
        self._btn_col.setAutoRaise(True)
        self._btn_col.setCursor(Qt.PointingHandCursor)
        self._btn_col.clicked.connect(self.toggle_collapse)
        hdr.addWidget(self._btn_col)
        self._root.addLayout(hdr)

        self._body = QWidget(self)
        self._body.setStyleSheet("background: transparent;")
        self._body_lay = QGridLayout(self._body)
        self._body_lay.setContentsMargins(0, 2, 0, 0)
        self._body_lay.setSpacing(4)
        self._root.addWidget(self._body)
        self.set_dark(False)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        a = self._bg_alpha
        bd_a = int(round(a * 0.72))
        bg = QColor(15, 23, 42, a) if self._dark else QColor(255, 255, 255, a)
        bd = QColor(100, 116, 139, bd_a) if self._dark else QColor(148, 163, 184, bd_a)
        p.setPen(QPen(bd, 1.0) if bd_a > 5 else Qt.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 8, 8)
        p.end()

    def toggle_collapse(self):
        self._collapsed = not self._collapsed
        self._body.setVisible(not self._collapsed)
        self._btn_col.setText("▸" if self._collapsed else "▾")
        self.adjustSize()
        if self.parent() and hasattr(self.parent(), "_on_resize_cb") and self.parent()._on_resize_cb:
            self.parent()._on_resize_cb()

    def set_opacity(self, pct):
        self._bg_alpha = max(0, min(255, int(round(pct * 255 / 100.0))))
        self._apply_style()
        self.update()

    def set_dark(self, flag):
        self._dark = bool(flag)
        self._apply_style()
        self.update()

    def _apply_style(self):
        a = self._bg_alpha
        bd_a = int(round(a * 0.72))
        ed_a = max(40, min(245, a + 25)) if a > 0 else 0
        if self._dark:
            self.setStyleSheet(f"""
                QFrame#QuickHUD {{ background: transparent; border: none; }}
                QLabel {{ color: #e2e8f0; background: transparent; font-size: 8.5pt; min-height: 0px; max-height: 200px; }}
                QLineEdit {{
                    background-color: rgba(30, 41, 59, {ed_a});
                    color: #f8fafc;
                    border: 1px solid rgba(71, 85, 105, {max(80, bd_a)});
                    border-radius: 4px;
                    padding: 2px 5px;
                    min-height: 20px;
                    max-height: 22px;
                    font-size: 8.5pt;
                }}
                QLineEdit:focus {{ border: 1px solid #38bdf8; }}
            """)
        else:
            self.setStyleSheet(f"""
                QFrame#QuickHUD {{ background: transparent; border: none; }}
                QLabel {{ color: #1e293b; background: transparent; font-size: 8.5pt; min-height: 0px; max-height: 200px; }}
                QLineEdit {{
                    background-color: rgba(255, 255, 255, {ed_a});
                    color: #0f172a;
                    border: 1px solid rgba(203, 213, 225, {max(90, bd_a)});
                    border-radius: 4px;
                    padding: 2px 5px;
                    min-height: 20px;
                    max-height: 22px;
                    font-size: 8.5pt;
                }}
                QLineEdit:focus {{ border: 1px solid #0284c7; }}
            """)


class _QuickInputHUD(_TranslucentHUD):
    """左下角半透明常用输入浮窗：动态展示用户最高频修改的 6 个参数并双向同步。"""

    def __init__(self, parent=None, on_edit_cb=None):
        super().__init__("⚡ 常用参数（记忆高频）", parent)
        self.setFixedWidth(252)
        self._on_edit_cb = on_edit_cb
        self._rows = []
        self._syncing = False

    def rebuild(self, ui, prefix, keys):
        while self._body_lay.count():
            item = self._body_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._rows = []
        for r, key in enumerate(keys[:6]):
            src = getattr(ui, f"{prefix}{key}LineEdit", None)
            if src is None:
                continue
            cn_name, unit = _FIELD_LABELS.get(key, (key, ""))
            lbl = QLabel(f"{cn_name}:", self._body)
            ed = QLineEdit(src.text(), self._body)
            ed.setFixedWidth(84)
            u_lbl = QLabel(unit, self._body)
            u_lbl.setStyleSheet("color: #64748b; font-size: 8pt;")
            if key in workflow.WIND_KEYS:
                disp, tip = workflow.wind_level_label(src.text(), unit)
                u_lbl.setText(disp)
                u_lbl.setToolTip(tip)

            def _to_src(txt, k=key, p=prefix, ul=u_lbl, u=unit):
                if k in workflow.WIND_KEYS:
                    disp, tip = workflow.wind_level_label(txt, u)
                    ul.setText(disp)
                    ul.setToolTip(tip)
                if self._syncing:
                    return
                self._syncing = True
                try:
                    workflow.push_to_source(ui, p, k, txt)
                    if self._on_edit_cb:
                        self._on_edit_cb(p, k, resort=False)
                finally:
                    self._syncing = False

            ed.textEdited.connect(_to_src)
            ed.editingFinished.connect(lambda k=key, p=prefix: workflow.finish_size_edit(p, k))
            self._body_lay.addWidget(lbl, r, 0)
            self._body_lay.addWidget(ed, r, 1)
            self._body_lay.addWidget(u_lbl, r, 2)
            self._rows.append((key, src, ed, u_lbl, unit))
        self.adjustSize()

    def sync_values(self):
        if self._syncing:
            return
        self._syncing = True
        try:
            for key, src, ed, u_lbl, unit in self._rows:
                if not ed.hasFocus() and ed.text() != src.text():
                    ed.setText(src.text())
                if key in workflow.WIND_KEYS:
                    disp, tip = workflow.wind_level_label(ed.text() or src.text(), unit)
                    u_lbl.setText(disp)
                    u_lbl.setToolTip(tip)
        finally:
            self._syncing = False


class _QuickOutputHUD(_TranslucentHUD):
    """右侧半透明「实时结论与关键指标」浮窗（含全部 10 项指标，内容过长时自动滚动，与其他浮窗统一控制）。"""

    def __init__(self, parent=None):
        super().__init__("📊 实时结论与关键指标", parent)
        self.setFixedWidth(292)
        self._labels = {}
        self._scroll = QScrollArea(self._body)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        self._inner = QWidget()
        self._inner_lay = QGridLayout(self._inner)
        self._inner_lay.setContentsMargins(0, 0, 2, 0)
        self._inner_lay.setHorizontalSpacing(6)
        self._inner_lay.setVerticalSpacing(4)
        specs = [
            ("Conclusion", "工作风："),
            ("SurvConclusion", "生存风："),
            ("MoorConclusion", "锚泊："),
            ("MaxWindSpeed", "最大允许风速："),
            ("StaticNet", "静净浮力："),
            ("NetBuoyancy", "扣缆净浮力："),
            ("SafetyFactor", "工作缆绳SF："),
            ("SurvSafetyFactor", "生存缆绳SF："),
            ("FilmSF", "膜材SF："),
            ("IncludedAngle", "悬链角："),
        ]
        for r, (key, title) in enumerate(specs):
            tl = QLabel(title, self._inner)
            tl.setAlignment(Qt.AlignTop | Qt.AlignLeft)
            tl.setStyleSheet("color: #64748b; font-size: 8pt; min-height: 0px; max-height: 40px;")
            vl = QLabel("--", self._inner)
            vl.setWordWrap(True)
            vl.setAlignment(Qt.AlignTop | Qt.AlignLeft)
            vl.setStyleSheet("font-weight: bold; font-size: 8.5pt; min-height: 0px; max-height: 220px;")
            self._inner_lay.addWidget(tl, r, 0)
            self._inner_lay.addWidget(vl, r, 1)
            self._labels[key] = vl
        self._inner_lay.setColumnStretch(1, 1)
        self._scroll.setWidget(self._inner)
        self._body_lay.addWidget(self._scroll, 0, 0)
        self.fit_height(460)

    def fit_height(self, max_total_h):
        if self._collapsed:
            self.adjustSize()
            return
        self._inner.adjustSize()
        content_h = self._inner.sizeHint().height() + 8
        avail_body = max(120, int(max_total_h) - 44)
        self._scroll.setFixedHeight(min(content_h, avail_body))
        self._body.updateGeometry()
        if self.layout():
            self.layout().activate()
        self.adjustSize()

    def sync_from_ui(self, ui, prefix):
        for key, lbl in self._labels.items():
            src = getattr(ui, f"{prefix}{key}LineEdit", None)
            if src is not None:
                txt = src.text().strip() if hasattr(src, "text") else src.toPlainText().strip()
                lbl.setText(txt or "--")
                lbl.setToolTip(txt)
                if "不合格" in txt:
                    lbl.setStyleSheet("font-weight: bold; font-size: 8.5pt; color: #dc2626; min-height: 0px; max-height: 220px;")
                elif "注意" in txt or "待完善" in txt:
                    lbl.setStyleSheet("font-weight: bold; font-size: 8.5pt; color: #ea580c; min-height: 0px; max-height: 220px;")
                elif "合格" in txt:
                    lbl.setStyleSheet("font-weight: bold; font-size: 8.5pt; color: #16a34a; min-height: 0px; max-height: 220px;")
                else:
                    lbl.setStyleSheet("font-weight: bold; font-size: 8.5pt; min-height: 0px; max-height: 220px;")
        parent = self.parentWidget()
        max_h = (parent.height() - 36) if parent is not None and parent.height() > 160 else 460
        self.fit_height(max_h)


class DesignStudioWidget(QWidget):
    """一体化三维主界面：顶部精简控制条 + 内部 QMainWindow（中心三维自动铺满，其余全部可折叠/隐藏/弹出/钉挂）。"""

    def __init__(self, ui, main_window, open_drag_fn, parent=None):
        super().__init__(parent)
        self.ui = ui
        self.main_window = main_window
        self.open_drag_fn = open_drag_fn
        self.active_prefix = "Sphere"
        self._trend_key = None
        self._zen_mode = False
        self._schemes = []
        self._scheme_seq = 0
        self.project = None   # 主程序在初始计算完成后挂上 ProjectManager
        self._mission_pages = {}
        self._step_tabs = {}
        self._step_states = {}
        self._step_keys = {}
        self._hints_collapsed = QSettings("CalculateApp", "WorkspaceLayout").value("hints_collapsed", False, type=bool)
        self.standby_enabled = QSettings("CalculateApp", "WorkspaceLayout").value("standby_enabled", False, type=bool)

        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(4)

        # ------------------------------------------------ 1. 顶部层次化分组控制栏（常驻主栏 + 可折叠分类工具区）
        cmd_bar = QFrame(self)
        cmd_bar.setObjectName("StudioCmdBar")
        self._cmd_bar = cmd_bar
        cmd_outer = QVBoxLayout(cmd_bar)
        cmd_outer.setContentsMargins(6, 4, 6, 4)
        cmd_outer.setSpacing(4)

        def _make_group(parent_widget, tag_text, tag_kind):
            grp = QFrame(parent_widget)
            grp.setProperty("class", "ToolGroup")
            outer = QVBoxLayout(grp)
            outer.setContentsMargins(4, 2, 4, 3)
            outer.setSpacing(2)
            tag = QLabel(tag_text, grp)
            tag.setProperty("class", f"CatTag_{tag_kind}")
            tag.setFixedHeight(15)
            tag.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            outer.addWidget(tag, 0, Qt.AlignLeft)
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(3)
            outer.addLayout(row)
            return grp, row

        # ── 第 1 行：常驻主栏（始终显示：机型切换 + 数据输入 + 展开/收起切换）──
        primary_row = QHBoxLayout()
        primary_row.setContentsMargins(0, 0, 0, 0)
        primary_row.setSpacing(6)

        grp_type, gt_lay = _make_group(cmd_bar, "机型", "model")
        self.btn_sphere = QPushButton("球形气球", grp_type)
        self.btn_airship = QPushButton("流线飞艇", grp_type)
        for btn, pfx in ((self.btn_sphere, "Sphere"), (self.btn_airship, "AirShip")):
            btn.setProperty("class", "SegBtn")
            btn.setCheckable(True)
            btn.setFixedHeight(24)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, p=pfx: self.switch_type(p))
            gt_lay.addWidget(btn)
        self.btn_sphere.setChecked(True)
        primary_row.addWidget(grp_type)

        grp_data, gd_lay = _make_group(cmd_bar, "数据", "data")
        self.btn_inputs = QPushButton("📥 数据输入", grp_data)
        self.btn_inputs.setProperty("class", "DockChip")
        self.btn_inputs.setCheckable(True)
        self.btn_inputs.setChecked(False)
        self.btn_inputs.setFixedHeight(24)
        self.btn_inputs.setCursor(Qt.PointingHandCursor)
        self.btn_inputs.setToolTip("显示/隐藏左侧集中式数据输入与校核明细面板")
        gd_lay.addWidget(self.btn_inputs)
        primary_row.addWidget(grp_data)

        # 项目文件与方案对比常驻主栏
        grp_file, gfile_lay = _make_group(cmd_bar, "项目文件", "file")
        for text, slot in (
            ("💾 保存", self.save_project),
            ("📂 打开", self.open_project),
            ("📄 报告", lambda: self.ui.tabWidget.setCurrentWidget(self.ui.PrintPage)),
            ("➕ 加入对比", self.add_scheme),
            ("⚖ 方案对比", self.show_comparison),
        ):
            b = QPushButton(text, grp_file)
            b.setProperty("class", "GhostBtn")
            b.setFixedHeight(24)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, f=slot: f())
            gfile_lay.addWidget(b)
            if slot == self.open_project:
                more = QPushButton("最近", grp_file)
                more.setProperty("class", "GhostBtn")
                more.setFixedHeight(24)
                more.setCursor(Qt.PointingHandCursor)
                more.setToolTip("另存为、最近打开的文件")
                self._file_menu = QMenu(more)
                self._file_menu.aboutToShow.connect(self._fill_file_menu)
                more.setMenu(self._file_menu)
                gfile_lay.addWidget(more)
        QShortcut(QKeySequence.Save, self, activated=self.save_project)
        QShortcut(QKeySequence.Open, self, activated=self.open_project)
        primary_row.addWidget(grp_file)

        grp_render, gr_lay = _make_group(cmd_bar, "渲染模式", "render")
        self._grp_render = grp_render
        self._render_mode_buttons = {}
        for key, text in (("engineering", "工程透视"), ("stress", "应力云图"), ("tether", "全缆场景")):
            btn = QPushButton(text, grp_render)
            btn.setProperty("class", "SegBtn")
            btn.setCheckable(True)
            btn.setChecked(key == "engineering")
            btn.setFixedHeight(24)
            btn.setCursor(Qt.PointingHandCursor)
            self._render_mode_buttons[key] = btn
            gr_lay.addWidget(btn)
        primary_row.addWidget(grp_render)

        primary_row.addStretch(1)

        self.btn_help = QPushButton("❓ 使用说明", cmd_bar)
        self.btn_help.setProperty("class", "GhostBtn")
        self.btn_help.setFixedHeight(26)
        self.btn_help.setCursor(Qt.PointingHandCursor)
        self.btn_help.clicked.connect(lambda _=False: self.show_help())
        primary_row.addWidget(self.btn_help)

        self.btn_more_tools = QPushButton("▾ 展开工具", cmd_bar)
        self.btn_more_tools.setProperty("class", "GhostBtn")
        self.btn_more_tools.setCheckable(True)
        self.btn_more_tools.setChecked(False)
        self.btn_more_tools.setFixedHeight(26)
        self.btn_more_tools.setCursor(Qt.PointingHandCursor)
        self.btn_more_tools.setToolTip("展开/收起：设计分析（智能初选/选型/风阻）、项目文件、面板布局与三维辅助工具（渲染模式常驻显示）")
        self.btn_more_tools.clicked.connect(self.toggle_extra_tools)
        primary_row.addWidget(self.btn_more_tools)

        cmd_outer.addLayout(primary_row)

        # ── 第 2 行：可折叠工程工具区（收起隐藏 / 展开显示，按类别标签分组）──
        extra_wrap = QWidget(cmd_bar)
        extra_flow = FlowLayout(extra_wrap, margin=0, h_spacing=6, v_spacing=4)

        # 分组 A：设计分析（智能初选默认隐藏在此折叠组内）
        grp_design, gdes_lay = _make_group(extra_wrap, "设计分析", "design")
        self.btn_smart_size = QPushButton("✨ 智能初选", grp_design)
        self.btn_smart_size.setProperty("class", "PrimaryAct")
        self.btn_smart_size.setFixedHeight(24)
        self.btn_smart_size.setCursor(Qt.PointingHandCursor)
        self.btn_smart_size.setToolTip("按当前负载、海拔与风速自动推荐最小可行囊体尺寸")
        self.btn_smart_size.clicked.connect(self._apply_smart_size)
        gdes_lay.addWidget(self.btn_smart_size)
        for text, slot in (
            ("📈 选型", self._open_sweep),
            ("💨 风阻", lambda: self.open_drag_fn(self.active_prefix)),
        ):
            b = QPushButton(text, grp_design)
            b.setProperty("class", "GhostBtn")
            b.setFixedHeight(24)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(slot)
            gdes_lay.addWidget(b)
        extra_flow.addWidget(grp_design)

        # 分组 C：面板布局
        grp_ws, gws_lay = _make_group(extra_wrap, "面板布局", "panel")
        self._dock_toggles = {}
        self.btn_analytics = QPushButton("🧠 曲线", grp_ws)
        self.btn_analytics.setProperty("class", "DockChip")
        self.btn_analytics.setCheckable(True)
        self.btn_analytics.setChecked(False)
        self.btn_analytics.setFixedHeight(24)
        self.btn_analytics.setCursor(Qt.PointingHandCursor)
        self.btn_analytics.setToolTip("显示/隐藏底部智能设计助手与实时趋势曲线面板")

        self.btn_hud = QPushButton("⚡ 浮窗", grp_ws)
        self.btn_hud.setProperty("class", "DockChip")
        self.btn_hud.setCheckable(True)
        self.btn_hud.setChecked(False)
        self.btn_hud.setFixedHeight(24)
        self.btn_hud.setCursor(Qt.PointingHandCursor)
        self.btn_hud.setToolTip("显示/隐藏三维视口左下角「常用参数」与右侧「实时结论与关键指标」半透明浮窗")
        self.btn_hud.clicked.connect(self.toggle_quick_huds)

        self.btn_zen = QPushButton("纯3D", grp_ws)
        self.btn_zen.setProperty("class", "GhostBtn")
        self.btn_zen.setCheckable(True)
        self.btn_zen.setFixedHeight(24)
        self.btn_zen.setCursor(Qt.PointingHandCursor)
        self.btn_zen.setToolTip("一键隐藏所有周围工具窗口，仅保留主三维图形窗口")
        self.btn_zen.clicked.connect(self.toggle_zen_mode)

        self.btn_standby = QPushButton("待机动画", grp_ws)
        self.btn_standby.setProperty("class", "DockChip")
        self.btn_standby.setCheckable(True)
        self.btn_standby.setChecked(self.standby_enabled)
        self.btn_standby.setFixedHeight(24)
        self.btn_standby.setCursor(Qt.PointingHandCursor)
        self.btn_standby.setToolTip("开启后，启动时和闲置 20 秒进入代码雨待机画面（默认关闭）")
        self.btn_standby.clicked.connect(self.set_standby_enabled)

        gws_lay.addWidget(self.btn_analytics)
        gws_lay.addWidget(self.btn_hud)
        gws_lay.addWidget(self.btn_zen)
        gws_lay.addWidget(self.btn_standby)
        extra_flow.addWidget(grp_ws)

        self._grp_extra = extra_wrap
        self._grp_extra.setVisible(False)
        cmd_outer.addWidget(extra_wrap)

        self._apply_cmd_bar_style(False)
        root.addWidget(cmd_bar)

        # ------------------------------------------------ 2. QMainWindow 停靠工作区（中心为 3D）
        self.dock_host = QMainWindow(self)
        self.dock_host.setWindowFlags(Qt.Widget)
        self.dock_host.setDockOptions(
            QMainWindow.AnimatedDocks | QMainWindow.AllowNestedDocks | QMainWindow.AllowTabbedDocks
        )

        self.view3d = Aerostat3DWidget(self.dock_host, include_mode_group=False)
        self.view3d._grp_mode = self._grp_render
        self.view3d._mode_buttons = self._render_mode_buttons
        for key, btn in self._render_mode_buttons.items():
            btn.clicked.connect(lambda _=False, k=key: self.view3d._select_mode(k))
        self.dock_host.setCentralWidget(self.view3d)

        # 左下角半透明常用输入浮窗 & 右下角半透明核心输出浮窗
        self._freq_counts = self._load_freq_counts()
        self.quick_input_hud = _QuickInputHUD(self.view3d.canvas, on_edit_cb=self._record_edit)
        self.quick_output_hud = _QuickOutputHUD(self.view3d.canvas)
        self._toast_lbl = QLabel(self.view3d.canvas)
        self._toast_lbl.hide()
        self._toast_lbl.setAlignment(Qt.AlignCenter)
        self._toast_lbl.setStyleSheet(
            "background-color: rgba(2, 132, 199, 230); color: white; font-weight: bold; "
            "border-radius: 6px; padding: 6px 14px; font-size: 9pt;"
        )
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self._toast_lbl.hide)
        self.view3d.opacityChanged.connect(self._on_hud_opacity_changed)
        self.view3d.canvas._on_resize_cb = self.position_overlays
        self._bind_freq_tracking()

        # 实时结论与关键指标已整合为右侧半透明浮窗 quick_output_hud，保留 _kpi_labels 兼容引用
        self._kpi_labels = self.quick_output_hud._labels

        # Dock 1：左侧分步设计输入（步骤导航 + 当前步骤内容）
        left_panel = QWidget()
        left_panel.setMinimumWidth(440)
        left_layout = QHBoxLayout(left_panel)
        left_layout.setContentsMargins(2, 2, 2, 2)
        self.navigator = workflow.StepNavigator(left_panel)
        left_layout.addWidget(self.navigator)
        self.input_stack = QStackedWidget(left_panel)
        self._compact_page(ui.SpherePage, "Sphere")
        self._compact_page(ui.AirshipPage, "AirShip")
        self.input_stack.addWidget(ui.SpherePage)
        self.input_stack.addWidget(ui.AirshipPage)
        column = QVBoxLayout()
        column.setSpacing(3)
        self.step_guide = workflow.StepGuide(left_panel)
        self.step_guide.linkRequested.connect(self._follow_guide)
        column.addWidget(self.step_guide)
        column.addWidget(self.input_stack, 1)
        left_layout.addLayout(column, 1)
        self.navigator.currentRowChanged.connect(self._go_to_step)
        self.dock_inputs = _CollapsibleDock("设计步骤", left_panel, self.dock_host)

        # Dock 3：底部校核矩阵、智能助手与实时趋势曲线
        self.analytics_tabs = QTabWidget()
        self.matrix_panel = MatrixPanel(self.analytics_tabs)
        self.matrix_panel.locateRequested.connect(self.locate_field)
        self.assistant_panel = AssistantPanel(self.analytics_tabs)
        self.assistant_panel.actionRequested.connect(self._handle_assistant_action)
        self.wind_trend = WindSensitivityCanvas()
        self.tether_2d = TetherCanvas(200)
        self.wind_2d = WindCanvas(200)
        self.lift_2d = BudgetCanvas(200)
        self.volume_2d = VolumeCanvas(200)
        self.moor_2d = MooringCanvas(200)

        self.analytics_tabs.addTab(self.matrix_panel, "校核矩阵")
        self.analytics_tabs.addTab(self.assistant_panel, "智能设计助手")
        self.analytics_tabs.addTab(self.wind_trend, "风速敏感性趋势")
        self.analytics_tabs.addTab(self.tether_2d, "受力与姿态(2D)")
        self.analytics_tabs.addTab(self.wind_2d, "风廓线")
        self.analytics_tabs.addTab(self.lift_2d, "浮力与重量瀑布")
        self.analytics_tabs.addTab(self.volume_2d, "氦气与副气囊")
        self.analytics_tabs.addTab(self.moor_2d, "锚泊受力")
        self.credibility_panel = CredibilityPanel(self.analytics_tabs)
        self.analytics_tabs.addTab(self.credibility_panel, "可信度")
        self.analytics_tabs.currentChanged.connect(lambda _i: self.refresh_from_controller(self.active_prefix))
        self.dock_analytics = _CollapsibleDock("校核与分析", self.analytics_tabs, self.dock_host)

        for dock, tb in ((self.dock_inputs, self.btn_inputs), (self.dock_analytics, self.btn_analytics)):
            tb.clicked.connect(lambda checked, d=dock: (
                d.setVisible(checked),
                self.audio.play_book_flip(opening=checked) if hasattr(self, "audio") else None,
            ))
            dock.visibilityChanged.connect(lambda vis, b=tb: b.setChecked(vis))
            self._dock_toggles[dock] = tb

        self._initializing = True
        self._standby_saved = None
        self.audio = AerostatAudioEngine(self, enabled=True)
        self.view3d.audioToggled.connect(self.audio.set_enabled)
        self.view3d.blackholeChanged.connect(self._on_blackhole_changed)
        self.view3d.canvas.userActivity.connect(self._reset_idle_timer)

        self.restore_workspace_state()
        self.quick_input_hud.rebuild(self.ui, self.active_prefix, self._top_freq_keys(self.active_prefix))
        self.position_overlays()
        self._bind_button_sounds()

        # 待机动画默认关闭；开启后启动即待机，并在闲置 20 秒后再次进入
        self._idle_timeout_ms = 20_000
        self._idle_timer = QTimer(self)
        self._idle_timer.setSingleShot(True)
        self._idle_timer.setInterval(self._idle_timeout_ms)
        self._idle_timer.timeout.connect(self._on_idle_timeout)

        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
            app.aboutToQuit.connect(self.save_workspace_state)
            app.aboutToQuit.connect(self._cleanup_audio_and_filter)

        self._initializing = False
        if self.standby_enabled:
            self.view3d.enter_blackhole(instant=True)
            self.audio.set_scene("blackhole")
            self._idle_timer.start()
        root.addWidget(self.dock_host, 1)

    def _cleanup_audio_and_filter(self):
        app = QApplication.instance()
        if app is not None:
            try:
                app.removeEventFilter(self)
            except Exception:
                pass
        if hasattr(self, "_idle_timer"):
            self._idle_timer.stop()
        if hasattr(self, "audio"):
            self.audio.shutdown()

    def closeEvent(self, event):
        self._cleanup_audio_and_filter()
        super().closeEvent(event)

    def eventFilter(self, obj, event):
        etype = event.type()
        if etype in (QEvent.MouseButtonPress, QEvent.Wheel, QEvent.KeyPress):
            self._reset_idle_timer()
            # 点击工具栏/面板控件或键盘输入时自动从黑洞平滑唤醒当前浮空器
            if self.view3d.canvas.in_blackhole and obj is not self.view3d.canvas:
                if etype == QEvent.KeyPress or isinstance(obj, (QPushButton, QToolButton, QLineEdit)):
                    self.view3d.exit_blackhole(instant=False)
        return super().eventFilter(obj, event)

    def _reset_idle_timer(self):
        if self.standby_enabled and hasattr(self, "_idle_timer"):
            self._idle_timer.start(self._idle_timeout_ms)

    def set_standby_enabled(self, enabled):
        self.standby_enabled = bool(enabled)
        self.btn_standby.setChecked(self.standby_enabled)
        QSettings("CalculateApp", "WorkspaceLayout").setValue("standby_enabled", self.standby_enabled)
        if self.standby_enabled:
            self._reset_idle_timer()
        else:
            self._idle_timer.stop()

    # ------------------------------------------------ 步骤导航与定位
    def _go_to_step(self, index):
        tabs = self._step_tabs.get(self.active_prefix)
        if tabs is not None and 0 <= index < tabs.count():
            tabs.setCurrentIndex(index)

    def refresh_navigation(self):
        tabs = self._step_tabs.get(self.active_prefix)
        if tabs is None or not hasattr(self, "step_guide"):
            return
        titles = [tabs.tabText(i) for i in range(tabs.count())]
        self.navigator.set_steps(titles, self._step_states.get(self.active_prefix, {}), tabs.currentIndex())
        self._refresh_guide()

    def _refresh_guide(self):
        prefix = self.active_prefix
        tabs = self._step_tabs[prefix]
        index = tabs.currentIndex()
        key = self._step_keys[prefix][index]
        actions = self.matrix_panel.actions
        if index:
            widgets = [(a, workflow.field_widget(self.ui, prefix, a["field_key"])) for a in actions]
            shown = [a for a, w in widgets if w is not None and workflow.step_of(tabs, w) == index]
        else:
            shown = actions
        self.step_guide.set_content(tabs.tabText(index), tr(guidance.STEP_HELP[key]), shown, actions,
                                    self._hints_collapsed)

    def _follow_guide(self, link):
        if link == "toggle":
            self._hints_collapsed = not self._hints_collapsed
            QSettings("CalculateApp", "WorkspaceLayout").setValue("hints_collapsed", self._hints_collapsed)
            self.refresh_navigation()
        elif link.startswith("go:"):
            self.locate_field(link[3:])

    def show_help(self):
        dialog = QDialog(self.main_window)
        dialog.setWindowTitle("使用说明")
        dialog.resize(640, 560)
        layout = QVBoxLayout(dialog)
        browser = QTextBrowser(dialog)
        browser.setHtml(guidance.HELP_HTML)
        layout.addWidget(browser)
        close = QPushButton("知道了", dialog)
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        dialog.exec_()

    def locate_field(self, key):
        self.dock_inputs.setVisible(True)
        if self.dock_inputs._collapsed:
            self.dock_inputs.toggle_collapse()
        tabs = self._step_tabs.get(self.active_prefix)
        if tabs is not None:
            workflow.locate(self.ui, self.active_prefix, tabs, key)
            self.refresh_navigation()

    def _update_step_states(self, prefix, matrix):
        severity = {"warn": 1, "unchecked": 2, "fail": 3}
        states = {}
        tabs = self._step_tabs.get(prefix)
        if tabs is None:
            return
        for _, _, by_case in matrix["rows"]:
            for cell in by_case.values():
                if cell.state not in severity or not cell.field_key:
                    continue
                widget = workflow.field_widget(self.ui, prefix, cell.field_key)
                index = workflow.step_of(tabs, widget) if widget is not None else None
                if index is not None and severity[cell.state] > severity.get(states.get(index), 0):
                    states[index] = cell.state
        self._step_states[prefix] = states

    # ------------------------------------------------ 项目文件与方案对比
    def save_project(self, save_as=False):
        path = self.project.save(self.active_prefix, save_as)
        if path:
            self._show_toast(f"已保存 {os.path.basename(path)}")

    def open_project(self, path=None):
        self.project.open(path)

    def _fill_file_menu(self):
        self._file_menu.clear()
        self._file_menu.addAction("另存为…", lambda: self.save_project(True))
        self._file_menu.addSeparator()
        paths = project_files.recent_files()
        for path in paths:
            action = self._file_menu.addAction(os.path.basename(path), lambda p=path: self.open_project(p))
            action.setToolTip(path)
        if not paths:
            self._file_menu.addAction("（没有最近文件）").setEnabled(False)
        self._file_menu.setToolTipsVisible(True)

    def add_scheme(self):
        number = max(self._scheme_seq, len(self._schemes)) + 1
        path = self.project.paths.get(self.active_prefix) if self.project else None
        label = os.path.splitext(os.path.basename(path))[0] if path else (
            "气球" if self.active_prefix == "Sphere" else "飞艇"
        )
        scheme = scheme_compare.snapshot(self.ui, self.active_prefix, f"方案{number} · {label}")
        if scheme is None:
            self._show_toast("尚无计算结果，无法加入对比")
            return
        self._scheme_seq = number
        self._schemes.append(scheme)
        self._show_toast(f"已加入{scheme['name']}（共 {len(self._schemes)} 个方案）")

    def show_comparison(self):
        if not self._schemes:
            self._show_toast("请先点击“加入对比”保存当前方案")
            return
        scheme_compare.CompareDialog(self._schemes, self.load_scheme, self.main_window).exec_()

    def load_scheme(self, scheme):
        page_state.apply_payload(self.ui, scheme["payload"])
        self.switch_type(scheme["prefix"])
        self._show_toast(f"已载入{scheme['name']}")

    def _on_idle_timeout(self):
        if self.isVisible() and not self.view3d.canvas.in_blackhole:
            self.view3d.enter_blackhole(instant=False)

    def _apply_standby_chrome(self, standby):
        """待机状态隐藏全部其他界面元素（仅保留黑洞画布与顶部“等待中...”），退出待机时完整恢复。"""
        if standby:
            if self._standby_saved is None:
                self._standby_saved = {
                    "inputs": self.btn_inputs.isChecked(),
                    "analytics": self.btn_analytics.isChecked(),
                    "hud": self.btn_hud.isChecked(),
                }
            self._cmd_bar.setVisible(False)
            self.view3d._bar_frame.setVisible(False)
            for dock in (self.dock_inputs, self.dock_analytics):
                dock.blockSignals(True)
                dock.setVisible(False)
                dock.blockSignals(False)
            self.quick_input_hud.setVisible(False)
            self.quick_output_hud.setVisible(False)
        else:
            saved = self._standby_saved
            self._standby_saved = None
            self._cmd_bar.setVisible(True)
            self.view3d.set_toolbar_visible(self.btn_more_tools.isChecked())
            if saved is not None:
                for dock, btn, key in (
                    (self.dock_inputs, self.btn_inputs, "inputs"),
                    (self.dock_analytics, self.btn_analytics, "analytics"),
                ):
                    vis = bool(saved.get(key, False))
                    dock.blockSignals(True)
                    dock.setVisible(vis)
                    dock.blockSignals(False)
                    btn.setChecked(vis)
                hud_vis = bool(saved.get("hud", True))
                self.quick_input_hud.setVisible(hud_vis)
                self.quick_output_hud.setVisible(hud_vis)
                self.btn_hud.setChecked(hud_vis)
            self.position_overlays()

    def _on_blackhole_changed(self, active):
        self._apply_standby_chrome(bool(active))
        if not hasattr(self, "audio"):
            return
        if active:
            self.audio.set_scene("blackhole")
        else:
            scene = "sphere" if self.active_prefix == "Sphere" else "airship"
            state = calc_controller._last.get(self.active_prefix)
            vol = state["geometry"]["volume"] if state else None
            self.audio.set_scene(scene, vol)
            self._reset_idle_timer()

    def _bind_button_sounds(self):
        """给工作台所有普通按钮绑定轻快“哒”声（展开/收起按钮单独使用低沉石块摩擦声）。"""
        stone_btns = {self.btn_more_tools, self.btn_inputs, self.btn_analytics, self.btn_hud}
        for btn in self.findChildren(QPushButton):
            if btn in stone_btns:
                continue
            btn.clicked.connect(lambda _=False: self.audio.play_click())

    def _load_freq_counts(self):
        s = QSettings("CalculateApp", "WorkspaceLayout")
        out = {}
        for pfx in ("Sphere", "AirShip"):
            raw = s.value(f"freq_inputs_{pfx}", "{}", type=str)
            try:
                data = json.loads(raw) if raw else {}
            except Exception:
                data = {}
            out[pfx] = data if isinstance(data, dict) else {}
        return out

    def _top_freq_keys(self, prefix):
        counts = self._freq_counts.get(prefix, {})
        defaults = _DEFAULT_FREQ.get(prefix, [])
        # 优先按编辑次数降序，次数相同的保留默认推荐顺序
        ranked = sorted(
            set(list(counts.keys()) + defaults),
            key=lambda k: (-int(counts.get(k, 0)), defaults.index(k) if k in defaults else 999),
        )
        return [k for k in ranked if getattr(self.ui, f"{prefix}{k}LineEdit", None) is not None][:6]

    def _record_edit(self, prefix, key, resort=True):
        counts = self._freq_counts.setdefault(prefix, {})
        counts[key] = int(counts.get(key, 0)) + 1
        QSettings("CalculateApp", "WorkspaceLayout").setValue(f"freq_inputs_{prefix}", json.dumps(counts))
        if resort and prefix == self.active_prefix:
            self.quick_input_hud.rebuild(self.ui, prefix, self._top_freq_keys(prefix))
            self.position_overlays()

    def _bind_freq_tracking(self):
        for pfx, page in (("Sphere", self.ui.SpherePage), ("AirShip", self.ui.AirshipPage)):
            for ed in page.findChildren(QLineEdit):
                name = ed.objectName()
                if ed.isReadOnly() or not name.startswith(pfx) or not name.endswith("LineEdit"):
                    continue
                key = name[len(pfx):-len("LineEdit")]
                if key in _FIELD_LABELS:
                    ed.textEdited.connect(lambda _txt, p=pfx, k=key: self._record_edit(p, k, resort=True))

    def position_overlays(self):
        c = self.view3d.canvas
        cw, ch = c.width(), c.height()
        if cw < 200 or ch < 160:
            return
        # 窄窗口（半屏/多窗口并排）自动收窄或避免两角浮窗碰撞
        w_in = min(252, max(175, cw // 2 - 18))
        w_out = min(296, max(195, cw // 2 - 18))
        self.quick_input_hud.setFixedWidth(w_in)
        self.quick_output_hud.setFixedWidth(w_out)
        self.quick_input_hud.adjustSize()
        self.quick_output_hud.fit_height(ch - 36)
        self.quick_input_hud.move(10, max(10, ch - self.quick_input_hud.height() - 26))
        self.quick_output_hud.move(max(10, cw - self.quick_output_hud.width() - 10),
                                   max(10, ch - self.quick_output_hud.height() - 26))
        if self._toast_lbl.isVisible():
            self._toast_lbl.adjustSize()
            self._toast_lbl.move(max(10, (cw - self._toast_lbl.width()) // 2), 14)

    def _show_toast(self, text, ms=3200):
        self._toast_lbl.setText(text)
        self._toast_lbl.adjustSize()
        cw = self.view3d.canvas.width()
        self._toast_lbl.move(max(10, (cw - self._toast_lbl.width()) // 2), 14)
        self._toast_lbl.show()
        self._toast_lbl.raise_()
        self._toast_timer.start(ms)

    def _apply_smart_size(self):
        pfx = self.active_prefix
        key = "Diameter" if pfx == "Sphere" else "Length"
        name = "球体直径" if pfx == "Sphere" else "飞艇长度"
        field = getattr(self.ui, f"{pfx}{key}LineEdit", None)
        old_val = field.text().strip() if field is not None else ""
        calc_controller.apply_recommended_size(pfx)
        new_val = field.text().strip() if field is not None else ""
        if new_val and new_val != old_val:
            self._show_toast(f"✨ 智能初选已更新{name}：{old_val or '空'} → {new_val} m（按当前负载/海拔/风速自动计算）")
        elif new_val:
            self._show_toast(f"✨ 当前{name} {new_val} m 已是当前负载与环境条件下的推荐最小可行尺寸")

    def toggle_extra_tools(self, visible):
        import i18n
        vis = bool(visible)
        self._grp_extra.setVisible(vis)
        self.view3d.set_toolbar_visible(vis)
        self.btn_more_tools.setChecked(vis)
        self.btn_more_tools.setText(i18n.tr("▴ 收起工具") if vis else i18n.tr("▾ 展开工具"))
        if not getattr(self, "_initializing", False) and hasattr(self, "audio"):
            self.audio.play_book_flip(opening=vis)
        self.position_overlays()

    def _on_hud_opacity_changed(self, pct):
        self.quick_input_hud.set_opacity(pct)
        self.quick_output_hud.set_opacity(pct)

    def toggle_quick_huds(self, visible):
        self.quick_input_hud.setVisible(bool(visible))
        self.quick_output_hud.setVisible(bool(visible))
        if not getattr(self, "_initializing", False) and hasattr(self, "audio"):
            self.audio.play_book_flip(opening=bool(visible))
        if visible:
            self.position_overlays()
        self.view3d.canvas.update()

    def save_workspace_state(self):
        """保存主窗口几何、停靠/浮动工具窗口位置与显隐、折叠状态及三维视图模式。"""
        if getattr(self, "_standby_saved", None) is not None:
            self._apply_standby_chrome(False)
        s = QSettings("CalculateApp", "WorkspaceLayout")
        if self.main_window is not None:
            s.setValue("main_geometry", self.main_window.saveGeometry())
        s.setValue("dock_state", self.dock_host.saveState())
        s.setValue("active_prefix", self.active_prefix)
        s.setValue("view3d_mode", self.view3d.canvas.mode)
        s.setValue("hud_opacity", self.view3d.alpha_slider.value())
        s.setValue("toolbar_expanded", self.btn_more_tools.isChecked())
        s.setValue("layout_version", LAYOUT_VERSION)
        s.setValue("hud_visible", self.btn_hud.isChecked())
        for key, dock in (("inputs", self.dock_inputs), ("analytics", self.dock_analytics)):
            s.setValue(f"collapsed_{key}", dock._collapsed)
        for key, cb in (("labels", self.view3d.cb_labels), ("forces", self.view3d.cb_forces),
                        ("ballonet", self.view3d.cb_ballonet), ("survival", self.view3d.cb_survival)):
            s.setValue(f"layer_{key}", cb.isChecked())
        s.sync()

    def restore_workspace_state(self):
        """恢复上次关闭时的窗口与工具栏布局；首次启动或布局版本更新时用默认布局（步骤输入 + 三维 + 校核矩阵）。"""
        s = QSettings("CalculateApp", "WorkspaceLayout")
        geom = s.value("main_geometry")
        if isinstance(geom, QByteArray) and not geom.isEmpty() and self.main_window is not None:
            self.main_window.restoreGeometry(geom)

        dock_state = s.value("dock_state")
        current_layout = s.value("layout_version", 0, type=int) >= LAYOUT_VERSION
        if current_layout and isinstance(dock_state, QByteArray) and not dock_state.isEmpty():
            # 先加入默认区域再 restoreState，确保所有 objectName 匹配
            self.reset_dock_layout(show_docks=False)
            self.dock_host.restoreState(dock_state)
            for key, dock in (("inputs", self.dock_inputs), ("analytics", self.dock_analytics)):
                want_col = s.value(f"collapsed_{key}", False, type=bool)
                if want_col != dock._collapsed:
                    dock.toggle_collapse()
            any_vis = any(d.isVisible() for d in (self.dock_inputs, self.dock_analytics))
            self._zen_mode = not any_vis
            self.btn_zen.setChecked(self._zen_mode)
        else:
            self.reset_dock_layout(show_docks=True)

        if getattr(self, "_standby_saved", None) is None:
            show_hud = current_layout and s.value("hud_visible", False, type=bool)
            self.btn_hud.setChecked(show_hud)
            self.quick_input_hud.setVisible(show_hud)
            self.quick_output_hud.setVisible(show_hud)

        mode = s.value("view3d_mode", "engineering", type=str)
        if mode in self.view3d._mode_buttons:
            self.view3d._select_mode(mode)
        hud_pct = s.value("hud_opacity", 76, type=int)
        self.view3d.alpha_slider.setValue(max(0, min(100, int(hud_pct))))
        self._on_hud_opacity_changed(self.view3d.alpha_slider.value())
        tb_exp = s.value("toolbar_expanded", False, type=bool)
        self.toggle_extra_tools(tb_exp)
        for key, cb in (("labels", self.view3d.cb_labels), ("forces", self.view3d.cb_forces),
                        ("ballonet", self.view3d.cb_ballonet), ("survival", self.view3d.cb_survival)):
            val = s.value(f"layer_{key}", True, type=bool)
            cb.setChecked(val)
        pfx = s.value("active_prefix", "Sphere", type=str)
        if pfx in ("Sphere", "AirShip"):
            self.switch_type(pfx)

    def reset_dock_layout(self, show_docks=True):
        """恢复默认 CAD 停靠布局（左输入、底曲线）；默认启动时隐藏工具窗口，仅保留主三维图形窗口。"""
        self._zen_mode = not show_docks
        self.btn_zen.setChecked(self._zen_mode)
        for dock, area in (
            (self.dock_inputs, Qt.LeftDockWidgetArea),
            (self.dock_analytics, Qt.BottomDockWidgetArea),
        ):
            dock.setFloating(False)
            if dock._collapsed:
                dock.toggle_collapse()
            self.dock_host.addDockWidget(area, dock)
            dock.setVisible(bool(show_docks))
        if show_docks:
            self.dock_host.resizeDocks([self.dock_inputs], [600], Qt.Horizontal)
            screen = QApplication.primaryScreen()
            tall = screen is None or screen.availableGeometry().height() >= 950
            self.dock_host.resizeDocks([self.dock_analytics], [390 if tall else 270], Qt.Vertical)

    def toggle_zen_mode(self):
        self._zen_mode = not self._zen_mode
        self.btn_zen.setChecked(self._zen_mode)
        for dock in (self.dock_inputs, self.dock_analytics):
            dock.setVisible(not self._zen_mode)

    def _compact_page(self, page, prefix):
        """将原四列输入+校核结果重组为左侧单列子选项卡，保持所有控件对象名与父子关系不变。"""
        # 隐藏原页面顶部冗余结论条与旧示意图组（已由统一顶部KPI与右侧3D/分析区接管）
        banner = getattr(self.ui, f"groupBox_{prefix}Banner", None)
        if banner is not None:
            banner.hide()
        diag_box = getattr(self.ui, f"groupBox_{prefix}Diagrams", None)
        if diag_box is not None:
            diag_box.hide()

        scroll = page.findChild(QScrollArea, f"scrollArea_{prefix}Body")
        if scroll is None or scroll.widget() is None:
            return
        body = scroll.widget()
        body_layout = body.layout()

        sub_tabs = QTabWidget(page)
        sub_tabs.setObjectName(f"subTabs_{prefix}")

        if prefix == "Sphere":
            col_names = [
                ("groupBox_SphereGeometry", "② 外形·膜材"),
                ("groupBox_SphereMaterial", "③ 环境·浮力"),
                ("groupBox_SphereLoad", "④ 副气囊"),
                ("groupBox_SpherePayload", "⑤ 载荷·设备"),
                ("groupBox_SphereRopes", "⑥ 拉点·绳组"),
                ("groupBox_SphereCable", "⑦ 风场·系留"),
                ("groupBox_SphereGround", "⑧ 地面系统"),
            ]
        else:
            self._split_airship_tail_group(page)
            col_names = [
                ("groupBox_AirShipGeometry", "② 艇身·膜材"),
                ("groupBox_AirShipTailAero", "③ 尾翼·气动"),
                ("groupBox_AirShipMaterial", "④ 环境·浮力"),
                ("groupBox_AirShipLoad", "⑤ 副气囊"),
                ("groupBox_AirShipPayload", "⑥ 载荷·设备"),
                ("groupBox_AirShipRopes", "⑦ 拉点·绳组"),
                ("groupBox_AirShipCable", "⑧ 风场·系留"),
                ("groupBox_AirShipGround", "⑨ 地面系统"),
            ]

        mission = workflow.MissionPage(self.ui, prefix, self._apply_smart_size, sub_tabs)
        self._mission_pages[prefix] = mission
        mission_scroll = QScrollArea(sub_tabs)
        mission_scroll.setWidgetResizable(True)
        mission_scroll.setFrameShape(QFrame.NoFrame)
        mission_scroll.setWidget(mission)
        sub_tabs.addTab(mission_scroll, "① 任务需求")

        for obj_name, tab_title in col_names:
            gb = getattr(self.ui, obj_name, None)
            if gb is None:
                continue
            gb.setProperty("_title", gb.title())  # 页签已显示标题，组框标题清空后仍供报告附录使用
            gb.setTitle("")
            gb.setFlat(True)
            for combo in gb.findChildren(QComboBox):
                # 下拉框不按最长选项撑宽页面；展开的列表仍完整显示
                combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
                combo.setMinimumContentsLength(6)
                combo.view().setMinimumWidth(combo.view().sizeHintForColumn(0) + 24)
            sc = QScrollArea(sub_tabs)
            sc.setWidgetResizable(True)
            sc.setFrameShape(QFrame.NoFrame)
            gb.setParent(sc)
            sc.setWidget(gb)
            sub_tabs.addTab(sc, tab_title)

        # ⑤/⑥ 校核明细：采用 4 个独立工况子页签（工作风·受力 / 工作风·结构 / 生存风校核 / 地面或头锥锚泊）
        res_tabs = QTabWidget(sub_tabs)
        res_tabs.setObjectName(f"resultTabs_{prefix}")
        res_tabs.setProperty("subTabs", True)
        res_tabs.tabBar().setProperty("subTabs", True)
        res_tabs.tabBar().setExpanding(False)
        res_tabs.setDocumentMode(False)
        res_titles = (
            "工作风·受力",
            "工作风·结构",
            "生存风校核",
            "地面锚泊" if prefix == "Sphere" else "头锥锚泊",
        )
        for idx, r_title in enumerate(res_titles, 1):
            rbox = getattr(self.ui, f"groupBox_{prefix}Result{idx}", None)
            if rbox is None:
                continue
            rbox.setProperty("_title", rbox.title())
            rbox.setTitle("")
            rbox.setFlat(True)
            r_sc = QScrollArea(res_tabs)
            r_sc.setWidgetResizable(True)
            r_sc.setFrameShape(QFrame.NoFrame)
            rbox.setParent(r_sc)
            r_sc.setWidget(rbox)
            res_tabs.addTab(r_sc, r_title)
        res_container = QWidget(sub_tabs)
        res_lay = QVBoxLayout(res_container)
        res_lay.setContentsMargins(6, 8, 6, 4)
        res_lay.setSpacing(0)
        res_lay.addWidget(res_tabs, 1)
        sub_tabs.addTab(res_container, "⑨ 校核明细" if prefix == "Sphere" else "⑩ 校核明细")
        sub_tabs.tabBar().hide()  # 由左侧步骤导航切换
        sub_tabs.setDocumentMode(True)
        sub_tabs.currentChanged.connect(
            lambda _i, p=prefix: self.refresh_navigation() if p == self.active_prefix else None)
        self._step_tabs[prefix] = sub_tabs
        self._step_keys[prefix] = ["任务需求"] + [title.split(" ", 1)[1] for _, title in col_names
                                               if getattr(self.ui, _, None) is not None] + ["校核明细"]

        # 清空原 body_layout 中的空壳并放入 sub_tabs
        while body_layout.count():
            item = body_layout.takeAt(0)
            if item.widget() is not None and item.widget() is not sub_tabs:
                item.widget().hide()
        body_layout.addWidget(sub_tabs, 1)

    def _split_airship_tail_group(self, page):
        """将飞艇 ① 艇身与膜材 中的 #尾翼选型与结构配平 与 #气动特性与静稳定性 拆分为独立输入列 groupBox_AirShipTailAero。"""
        from PyQt5.QtWidgets import QGroupBox
        geom_gb = getattr(self.ui, "groupBox_AirShipGeometry", None)
        if geom_gb is None or geom_gb.layout() is None:
            return
        lay = geom_gb.layout()
        tail_idx = None
        for i in range(lay.count()):
            item = lay.itemAt(i)
            sub = item.layout()
            if sub is not None and sub.count() > 0:
                w0 = sub.itemAt(0).widget()
                if w0 is not None and w0.objectName() == "SectionLabel_尾翼选型与结构配平":
                    tail_idx = i
                    break
        if tail_idx is None:
            return

        tail_gb = QGroupBox("尾翼与气动稳定性", page)
        tail_gb.setObjectName("groupBox_AirShipTailAero")
        tail_lay = QVBoxLayout(tail_gb)
        tail_lay.setContentsMargins(8, 10, 8, 8)
        tail_lay.setSpacing(4)

        while lay.count() > tail_idx:
            it = lay.takeAt(tail_idx)
            if it.layout() is not None:
                it.layout().setParent(None)
                tail_lay.addLayout(it.layout())
            elif it.widget() is not None:
                it.widget().setParent(tail_gb)
                tail_lay.addWidget(it.widget())
            elif it.spacerItem() is not None:
                tail_lay.addItem(it.spacerItem())
        lay.addStretch(1)
        setattr(self.ui, "groupBox_AirShipTailAero", tail_gb)

    def switch_type(self, prefix):
        self.active_prefix = prefix
        self.btn_sphere.setChecked(prefix == "Sphere")
        self.btn_airship.setChecked(prefix == "AirShip")
        self.input_stack.setCurrentIndex(0 if prefix == "Sphere" else 1)
        self.quick_input_hud.rebuild(self.ui, prefix, self._top_freq_keys(prefix))
        self.position_overlays()
        if not getattr(self, "_initializing", False) and self.view3d.canvas.in_blackhole:
            self.view3d.exit_blackhole(instant=False)
        self.refresh_navigation()
        self.refresh_from_controller(prefix)

    def _open_sweep(self):
        panel = getattr(self.ui, f"{self.active_prefix}Diagrams", None)
        if panel is not None and hasattr(panel, "button"):
            from PyQt5.QtWidgets import QDialog, QVBoxLayout as _VBox
            dlg = QDialog(self.main_window)
            dlg.setWindowTitle(f"{'球形气球' if self.active_prefix == 'Sphere' else '流线飞艇'} - 多尺寸选型与缆绳匹配曲线")
            dlg.resize(1020, 680)
            lay = _VBox(dlg)
            status_lbl = QLabel("正在扫描多尺寸包络并校核工作风 / 生存风，请稍候...", dlg)
            status_lbl.setStyleSheet("color: #0284c7; font-weight: bold; padding: 2px 4px;")
            lay.addWidget(status_lbl)
            sweep_page = panel.sweep.parentWidget()
            tab_idx = panel.tabs.indexOf(sweep_page)
            lay.addWidget(sweep_page, 1)
            sweep_page.show()

            def _start():
                QApplication.processEvents()
                panel.button.click()
                status_lbl.setText("选型包络计算完成：点击下方「智能协同选型」可自动匹配最轻缆绳与膜材。")

            QTimer.singleShot(30, _start)
            dlg.exec_()
            if tab_idx >= 0:
                panel.tabs.insertTab(tab_idx, sweep_page, "选型曲线")
            else:
                panel.tabs.addTab(sweep_page, "选型曲线")

    def _handle_assistant_action(self, action_id):
        pfx = self.active_prefix
        if action_id == "apply_recommended_size":
            calc_controller.apply_recommended_size(pfx)
        elif action_id == "auto_overpressure":
            w = getattr(self.ui, f"{pfx}OverPressureLineEdit", None)
            if w is not None:
                w.setText("")
        elif action_id == "expand_aux_margin":
            w = getattr(self.ui, f"{pfx}AuxMarginLineEdit", None)
            if w is not None:
                try:
                    cur = float(w.text().strip() or "0.05")
                except ValueError:
                    cur = 0.05
                w.setText(f"{min(cur + 0.05, 0.25):.2f}")
            calc_controller.ResetSphereAuxRatioMode() if pfx == "Sphere" else calc_controller.ResetAirShipAuxRatioMode()
            calc_controller.calculate_now(pfx)
        elif action_id == "switch_x_tail" and pfx == "AirShip":
            cb = getattr(self.ui, "AirShipFinLayoutComboBox", None)
            if cb is not None:
                idx = cb.findText("X 型", Qt.MatchContains)
                if idx >= 0:
                    cb.setCurrentIndex(idx)
        elif action_id == "open_sizing_dialog":
            self._open_sweep()
        elif action_id == "open_drag_dialog":
            self.open_drag_fn(pfx)

    def _apply_cmd_bar_style(self, flag):
        if flag:
            self._cmd_bar.setStyleSheet("""
                QFrame#StudioCmdBar { background-color: #1e293b; border: 1px solid #334155; border-radius: 8px; }
                QFrame.ToolGroup { background-color: #0f172a; border: 1px solid #334155; border-radius: 6px; }
                QLabel.CatTag_model  { background-color: #0c4a6e; color: #7dd3fc; border-radius: 3px; padding: 0px 5px; font-size: 7.5pt; font-weight: bold; }
                QLabel.CatTag_data   { background-color: #14532d; color: #86efac; border-radius: 3px; padding: 0px 5px; font-size: 7.5pt; font-weight: bold; }
                QLabel.CatTag_render { background-color: #164e63; color: #67e8f9; border-radius: 3px; padding: 0px 5px; font-size: 7.5pt; font-weight: bold; }
                QLabel.CatTag_design { background-color: #312e81; color: #a5b4fc; border-radius: 3px; padding: 0px 5px; font-size: 7.5pt; font-weight: bold; }
                QLabel.CatTag_file   { background-color: #78350f; color: #fcd34d; border-radius: 3px; padding: 0px 5px; font-size: 7.5pt; font-weight: bold; }
                QLabel.CatTag_panel  { background-color: #581c87; color: #d8b4fe; border-radius: 3px; padding: 0px 5px; font-size: 7.5pt; font-weight: bold; }
                QPushButton.SegBtn { background-color: transparent; color: #94a3b8; border: none; border-radius: 4px; padding: 3px 10px; font-weight: 600; }
                QPushButton.SegBtn:hover { background-color: #334155; color: #f8fafc; }
                QPushButton.SegBtn:checked { background-color: #0284c7; color: #ffffff; }
                QPushButton.PrimaryAct { background-color: #0c4a6e; color: #7dd3fc; border: 1px solid #0284c7; border-radius: 5px; padding: 3px 10px; font-weight: bold; }
                QPushButton.PrimaryAct:hover { background-color: #0369a1; color: #ffffff; }
                QPushButton.GhostBtn { background-color: #1e293b; color: #cbd5e1; border: 1px solid #475569; border-radius: 5px; padding: 3px 9px; }
                QPushButton.GhostBtn:hover { background-color: #334155; }
                QPushButton.DockChip { background-color: #1e293b; color: #94a3b8; border: 1px solid #475569; border-radius: 5px; padding: 3px 9px; }
                QPushButton.DockChip:checked { background-color: #064e3b; color: #6ee7b7; border: 1px solid #10b981; font-weight: bold; }
            """)
        else:
            self._cmd_bar.setStyleSheet("""
                QFrame#StudioCmdBar { background-color: rgba(248, 250, 252, 235); border: 1px solid #cbd5e1; border-radius: 8px; }
                QFrame.ToolGroup { background-color: #f1f5f9; border: 1px solid #cbd5e1; border-radius: 6px; }
                QLabel.CatTag_model  { background-color: #e0f2fe; color: #0369a1; border-radius: 3px; padding: 0px 5px; font-size: 7.5pt; font-weight: bold; }
                QLabel.CatTag_data   { background-color: #dcfce7; color: #15803d; border-radius: 3px; padding: 0px 5px; font-size: 7.5pt; font-weight: bold; }
                QLabel.CatTag_render { background-color: #cffafe; color: #0e7490; border-radius: 3px; padding: 0px 5px; font-size: 7.5pt; font-weight: bold; }
                QLabel.CatTag_design { background-color: #e0e7ff; color: #3730a3; border-radius: 3px; padding: 0px 5px; font-size: 7.5pt; font-weight: bold; }
                QLabel.CatTag_file   { background-color: #fef3c7; color: #b45309; border-radius: 3px; padding: 0px 5px; font-size: 7.5pt; font-weight: bold; }
                QLabel.CatTag_panel  { background-color: #f3e8ff; color: #7e22ce; border-radius: 3px; padding: 0px 5px; font-size: 7.5pt; font-weight: bold; }
                QPushButton.SegBtn { background-color: transparent; color: #475569; border: none; border-radius: 4px; padding: 3px 10px; font-weight: 600; }
                QPushButton.SegBtn:hover { background-color: #e2e8f0; color: #0f172a; }
                QPushButton.SegBtn:checked { background-color: #0284c7; color: #ffffff; }
                QPushButton.PrimaryAct { background-color: #e0f2fe; color: #0369a1; border: 1px solid #7dd3fc; border-radius: 5px; padding: 3px 10px; font-weight: bold; }
                QPushButton.PrimaryAct:hover { background-color: #bae6fd; }
                QPushButton.GhostBtn { background-color: #ffffff; color: #334155; border: 1px solid #cbd5e1; border-radius: 5px; padding: 3px 9px; }
                QPushButton.GhostBtn:hover { background-color: #f8fafc; border-color: #94a3b8; }
                QPushButton.DockChip { background-color: #ffffff; color: #475569; border: 1px solid #cbd5e1; border-radius: 5px; padding: 3px 9px; }
                QPushButton.DockChip:hover { background-color: #f1f5f9; }
                QPushButton.DockChip:checked { background-color: #ecfdf5; color: #047857; border: 1px solid #34d399; font-weight: bold; }
            """)

    def set_dark(self, flag):
        self.view3d.set_dark(flag)
        self.quick_input_hud.set_dark(flag)
        self.quick_output_hud.set_dark(flag)
        self._apply_cmd_bar_style(flag)
        calc_controller.set_dark(flag)
        self.matrix_panel.detail.document().setDefaultStyleSheet("a { color: %s; }" % ("#90caf9" if flag else "#1d4ed8"))
        self.refresh_from_controller(self.active_prefix)

    def refresh_from_controller(self, prefix):
        if prefix != self.active_prefix:
            return
        self.quick_input_hud.sync_values()
        self.quick_output_hud.sync_from_ui(self.ui, prefix)
        self.position_overlays()
        if prefix in self._mission_pages:
            self._mission_pages[prefix].sync()

        # 2. 推送校核矩阵、三维模型、智能助手与实时趋势数据
        state = calc_controller._last.get(prefix)
        if not state:
            return
        inp, res, geometry = state["inp"], state["res"], state["geometry"]
        matrix = build_matrix(inp, res, geometry.get("tail_panel", {}).get("tail"))
        self.matrix_panel.update_matrix(matrix, inp, res)
        self.credibility_panel.refresh(prefix)
        self._update_step_states(prefix, matrix)
        self.refresh_navigation()
        analysis = analyze_design(prefix, inp, res, geometry)
        self.assistant_panel.update_analysis(analysis)

        work, surv, gas = res["work"], res["survival"], res["gas"]
        w_mean = work["mean"]
        s_mean = surv["mean"]
        shape = dict(geometry["shape"])
        if shape["kind"] == "sphere":
            char_len = 2.0 * max(shape["a"], shape["b"])
            half_h = shape["a"]
            title = f"{tr('球形系留气球', 'Sphere Aerostat')}  D={2 * shape['b']:.2f}m"
            aoa_deg = 0.0
        else:
            char_len = shape["a1"] + shape["a2"]
            half_h = shape["b"]
            title = f"{tr('流线形系留飞艇', 'Streamlined Airship')}  L={char_len:.2f}m"
            aoa_deg = geometry.get("tail_panel", {}).get("aoa", shape.get("aoa_deg", 5.0))

        verdict_level = {"fail": "bad", "pending": "warn", "ok": "ok"}[matrix["status"]["state"]]
        verdict_short = {
            "ok": tr("全工况合格", "All Checks Pass"),
            "warn": tr("待完善·有未校核项", "Pending · Unchecked Items"),
            "bad": tr("存在不合格项", "Check Failed"),
        }[verdict_level]
        controlling = matrix["controlling"]
        margin = controlling[2].margin if controlling else None
        margin_text = "" if margin is None else f"{tr('控制项裕度', 'Margin')} {margin * 100:+.0f}%"
        film = work["film"]
        film_stress_kn_m = float(film.get("stress") or 0.0)
        film_sf = film.get("sf")
        film_sf_req = max(float(inp.requirements.film_sf or 4.0), 1e-6)
        has_film_strength = bool(film.get("strength")) and film_sf is not None
        if has_film_strength:
            allowable_kn_m = float(film["strength"]) / film_sf_req
            stress_ratio = film_stress_kn_m / max(allowable_kn_m, 1e-9)
        else:
            # 未选膜材抗拉强度时，按常见轻型膜材参考许用膜应力 4.0 kN/m (200 N/5cm) 标定，确保随内压实时变化
            allowable_kn_m = 4.0
            stress_ratio = film_stress_kn_m / allowable_kn_m

        sh_w = getattr(self.ui, f"{prefix}AutoSuperheatComboBox", None)
        import i18n
        material_name = i18n.to_zh(sh_w.currentText()) if sh_w is not None else ""
        thermal_info = gas.get("thermal") or {}
        eff_superheat = float(thermal_info.get("superheat_k", inp.superheat_k or 0.0))

        self.view3d.set_data({
            "title": title,
            "shape": shape,
            "char_len": char_len,
            "half_h": half_h,
            "aoa_deg": aoa_deg,
            "aux_ratio": inp.aux_ratio,
            "volume": geometry["volume"],
            "material_name": material_name,
            "film_alpha_solar": getattr(inp, "film_alpha_solar", 0.22),
            "superheat_k": eff_superheat,
            "fill_used": gas.get("fill_fraction", gas["initial_gas_volume"] / max(geometry["volume"], 1e-9)),
            "overpressure_pa": (film.get("operating_kpa") or 0.0) * 1000.0,
            "hydrostatic_head_pa": (film.get("hydrostatic_head_kpa") or 0.0) * 1000.0,
            "film_stress_kn_m": film_stress_kn_m,
            "film_allowable_kn_m": allowable_kn_m,
            "film_sf": film_sf,
            "film_sf_req": film_sf_req,
            "has_film_strength": has_film_strength,
            "stress_ratio": stress_ratio,
            "verdict_level": verdict_level,
            "verdict_short": verdict_short,
            "margin_text": margin_text,
            "net_buoyancy_kgf": kn_to_kg(w_mean["net_buoyancy"]) if w_mean["flyable"] else 0.0,
            "drag_kgf": (w_mean["tension"] * math.cos(math.radians(w_mean["top_angle_deg"])) * 101.97) if w_mean["flyable"] else 0.0,
            "aero_lift_kgf": kn_to_kg(work["aero_lift"]),
            "tension_kgf": (w_mean["tension"] * 101.97) if w_mean["flyable"] else 0.0,
            "top_angle_deg": w_mean["top_angle_deg"] if w_mean["flyable"] else 0.0,
            "anchor_angle_deg": w_mean["angle_deg"] if w_mean["flyable"] else 0.0,
            "max_wind_10": res["max_wind"]["speed_10"] if res["max_wind"]["scale"] > 0 else 0.0,
            "target_height": inp.target_height,
            "work_state": {
                "path": w_mean.get("path"),
                "height": work["height"],
                "drift": w_mean["drift"],
                "flyable": w_mean["flyable"],
            },
            "surv_state": {
                "path": s_mean.get("path"),
                "height": surv["height"],
                "drift": s_mean["drift"],
                "flyable": s_mean["flyable"],
            },
        })

        # 同步声景体积（气球水泡声 / 飞艇轻引擎声随体积增大逐渐低沉）
        if hasattr(self, "audio"):
            if self.view3d.canvas.in_blackhole:
                self.audio.set_volume_m3(geometry["volume"])
            else:
                self.audio.set_scene("sphere" if prefix == "Sphere" else "airship", geometry["volume"])

        # 3. 同步 2D 图表与风速敏感性趋势（仅在数据序号变化时重算敏感性曲线）
        panel = getattr(self.ui, f"{prefix}Diagrams", None)
        if panel is not None:
            self.tether_2d.set_data(panel.tether.data)
            self.wind_2d.set_data(panel.wind.data)
            self.lift_2d.set_data(panel.budget.data)
            self.volume_2d.set_data(panel.volume.data)
            self.moor_2d.set_data(panel.mooring.data)

        key = (prefix, state.get("seq", 0))
        if self._trend_key != key and self.analytics_tabs.currentWidget() is self.wind_trend:
            # 敏感性曲线计算较慢，仅在该页签可见时更新
            self._trend_key = key
            self.wind_trend.build_from_inputs(inp, res)


def setup_design_studio(ui, main_window, open_drag_fn):
    """创建一体化三维设计台并挂载到 tabWidget 首页，同时让 tabWidget 与三维视口自动铺满主界面全宽。"""
    from PyQt5.QtWidgets import QSizePolicy
    if hasattr(ui, "horizontalLayout_5"):
        hl5 = ui.horizontalLayout_5
        hl5.setContentsMargins(2, 2, 2, 2)
        if hl5.count() >= 3:
            for idx in (0, 2):
                item = hl5.itemAt(idx)
                if item and item.spacerItem():
                    item.spacerItem().changeSize(0, 0, QSizePolicy.Fixed, QSizePolicy.Minimum)
            hl5.setStretch(0, 0)
            hl5.setStretch(1, 1)
            hl5.setStretch(2, 0)
    if hasattr(ui, "verticalLayout"):
        ui.verticalLayout.setContentsMargins(2, 2, 2, 2)
    if hasattr(ui, "scrollArea"):
        ui.scrollArea.setMinimumSize(400, 300)
    if hasattr(ui, "textBrowser_About"):
        ui.textBrowser_About.setMinimumHeight(120)
    ui.tabWidget.setUsesScrollButtons(True)
    for ti in range(ui.tabWidget.count()):
        tw = ui.tabWidget.widget(ti)
        if tw is not None:
            tw.setMinimumSize(0, 0)
    ui.tabWidget.setMinimumSize(0, 0)
    ui.tabWidget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    studio = DesignStudioWidget(ui, main_window, open_drag_fn, ui.tabWidget)
    studio.setMinimumSize(0, 0)
    ui.DesignStudioPage = studio

    # 移除独立的 SpherePage / AirshipPage 页签（它们已作为输入堆栈托管在 studio 左侧）
    for page in (ui.SpherePage, ui.AirshipPage):
        idx = ui.tabWidget.indexOf(page)
        if idx >= 0:
            ui.tabWidget.removeTab(idx)

    ui.tabWidget.insertTab(0, studio, "一体化三维设计台")
    ui.tabWidget.setCurrentIndex(0)

    if hasattr(ui, "scrollArea"):
        class _StudioViewportSync(QObject):
            def eventFilter(self, obj, ev):
                if ev.type() == QEvent.Resize and ui.tabWidget.currentWidget() is studio:
                    vp = ui.scrollArea.viewport().size()
                    ui.scrollAreaWidgetContents_2.setMaximumSize(vp)
                return False

        _vp_sync = _StudioViewportSync(ui.scrollArea)
        ui.scrollArea.viewport().installEventFilter(_vp_sync)
        ui._studio_vp_sync = _vp_sync

        def _sync_outer_scroll(idx):
            is_studio = (ui.tabWidget.widget(idx) is studio)
            pol = Qt.ScrollBarAlwaysOff if is_studio else Qt.ScrollBarAsNeeded
            ui.scrollArea.setVerticalScrollBarPolicy(pol)
            ui.scrollArea.setHorizontalScrollBarPolicy(pol)
            if is_studio:
                ui.scrollAreaWidgetContents_2.setMaximumSize(ui.scrollArea.viewport().size())
                ui.scrollArea.verticalScrollBar().setValue(0)
                ui.scrollArea.horizontalScrollBar().setValue(0)
            else:
                ui.scrollAreaWidgetContents_2.setMaximumSize(QSize(16777215, 16777215))

        ui.tabWidget.currentChanged.connect(_sync_outer_scroll)
        _sync_outer_scroll(0)
    return studio
