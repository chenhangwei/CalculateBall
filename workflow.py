"""设计步骤导航、分步提示、“任务需求”汇总步骤，以及从校核矩阵定位到输入项。"""
from html import escape

from PyQt5.QtCore import QSize, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt5.QtWidgets import (QComboBox, QGridLayout, QLabel, QLineEdit, QListWidget, QPushButton, QScrollArea,
                             QToolButton, QVBoxLayout, QWidget)

import calc_controller
import ui_layout
from aerostat_wind import beaufort_level, beaufort_name, beaufort_text
from i18n import tr

# 任务需求步骤里镜像的输入项：(键, 名称, 单位)；尺寸键随机型不同
_MISSION_COMMON = (
    ("TargetHeight", "目标高度", "m"),
    ("CustomerLoad", "客户负载", "kg"),
    ("StayDays", "滞空天数", "天"),
    ("WindPressure", "工作风速", "m/s"),
    ("SurvivalWind", "生存风速", "m/s"),
    ("MoorWind", "锚泊风速", "m/s"),
    ("WindTerrain", "地貌类别", ""),
    ("Altitude", "场地海拔", "m"),
    ("GroundTemperature", "场地温度", "℃"),
    ("TempDiff", "昼夜温差", "℃"),
    ("GasType", "举升气体", ""),
)
MISSION_FIELDS = {
    "Sphere": (("Diameter", "球体直径", "m"),) + _MISSION_COMMON,
    "AirShip": (("Length", "飞艇长度", "m"), ("DLRatio", "径长比", "")) + _MISSION_COMMON,
}
SIZE_KEYS = ("Diameter", "Length")
WIND_KEYS = ("WindPressure", "SurvivalWind", "MoorWind")
BADGE_COLORS = {"fail": "#dc2626", "unchecked": "#ea580c", "warn": "#ca8a04", "ok": "#16a34a"}


def wind_level_label(text, unit="m/s"):
    """返回风速右侧显示的单位与蒲福风级文本，以及完整风级悬停说明。"""
    try:
        speed = float(str(text).strip())
    except (TypeError, ValueError):
        return unit, ""
    if speed < 0:
        return unit, ""
    level = beaufort_level(speed)
    return f"{unit} · {level}级 {beaufort_name(level)}", f"离地 10 m 对应：{beaufort_text(speed)}"


def _attach_mirror_select_button(source, editor, on_after):
    """若原输入框带有“…”数据库选取按钮，则在镜像输入框右侧挂接同名内嵌按钮。"""
    src_btn = next((b for b in source.findChildren(QToolButton) if b.text() == "…"), None)
    if src_btn is None:
        return None
    button = QToolButton(editor)
    button.setText("…")
    button.setToolTip(src_btn.toolTip())
    button.setCursor(Qt.PointingHandCursor)
    button.setStyleSheet(
        "QToolButton { border: none; background: transparent; font-size: 14px; font-weight: bold; padding: 0px 2px; }"
        "QToolButton:hover { background-color: rgba(66, 165, 245, 0.18); border-radius: 3px; }"
    )
    button.setFixedSize(QSize(18, 18))
    editor.setTextMargins(0, 0, 22, 0)

    def _reposition():
        button.move(editor.width() - button.width() - 3, (editor.height() - button.height()) // 2)

    orig_resize = editor.resizeEvent

    def _on_resize(event):
        if orig_resize:
            orig_resize(event)
        _reposition()

    editor.resizeEvent = _on_resize

    def _on_click():
        src_btn.click()
        on_after()

    button.clicked.connect(_on_click)
    QTimer.singleShot(0, _reposition)
    return button


def field_widget(ui, prefix, key):
    for suffix in ("LineEdit", "ComboBox"):
        widget = getattr(ui, f"{prefix}{key}{suffix}", None)
        if widget is not None:
            return widget
    return None


def push_to_source(ui, prefix, key, text):
    """把镜像输入框的内容写回原输入框；尺寸项同时标记为手动尺寸，避免被智能初选覆盖。"""
    source = getattr(ui, f"{prefix}{key}LineEdit", None)
    if source is None or source.text() == text:
        return
    source.setText(text)
    if key in SIZE_KEYS:
        (calc_controller.SphereSizeManualEdit if prefix == "Sphere" else calc_controller.AirShipSizeManualEdit)()


def finish_size_edit(prefix, key):
    if key in SIZE_KEYS:
        (calc_controller.SphereSizeEditingFinished if prefix == "Sphere"
         else calc_controller.AirShipSizeEditingFinished)()


class MissionPage(QWidget):
    """第一步：任务需求。这里的输入与各步骤中的原输入框双向同步。"""

    def __init__(self, ui, prefix, on_smart_size, parent=None):
        super().__init__(parent)
        self.ui, self.prefix = ui, prefix
        self._editors = []
        self._wind_labels = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)
        outer.addLayout(grid)
        row = 0
        for key, label, unit in MISSION_FIELDS[prefix]:
            source = field_widget(ui, prefix, key)
            if source is None:
                continue
            unit_lbl = QLabel(unit, self)
            if isinstance(source, QComboBox):
                editor = QComboBox(self)
                editor.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
                editor.setMinimumContentsLength(10)
                editor.activated.connect(lambda index, s=source: s.setCurrentIndex(index))
            else:
                editor = QLineEdit(self)
                editor.textEdited.connect(lambda text, k=key: push_to_source(ui, prefix, k, text))
                editor.editingFinished.connect(lambda k=key: finish_size_edit(prefix, k))
                if key in WIND_KEYS:
                    unit_lbl.setStyleSheet("color: #475569;")
                    self._wind_labels.append((source, editor, unit_lbl, unit))
                    editor.textChanged.connect(
                        lambda text, lbl=unit_lbl, u=unit: self._update_wind_badge(lbl, text, u)
                    )

                def _sync_from_source(text, ed=editor, s=source):
                    if not ed.hasFocus() and ed.text() != text:
                        ed.setText(text)

                source.textChanged.connect(_sync_from_source)

                def _after_pick(ed=editor, s=source):
                    if ed.text() != s.text():
                        ed.setText(s.text())

                _attach_mirror_select_button(source, editor, _after_pick)
            editor.setStyleSheet("min-width: 60px;")
            editor.setProperty("missionKey", key)
            if source.toolTip():
                editor.setToolTip(source.toolTip())
            name = QLabel(tr(label), self)
            name.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            grid.addWidget(name, row, 0)
            grid.addWidget(editor, row, 1)
            grid.addWidget(unit_lbl, row, 2)
            self._editors.append((source, editor))
            row += 1
            if key in SIZE_KEYS:
                button = QPushButton("按任务智能初选尺寸", self)
                button.clicked.connect(lambda _=False: on_smart_size())
                grid.addWidget(button, row, 1)
                row += 1
        grid.setColumnStretch(1, 1)
        outer.addStretch(1)
        self.sync()

    @staticmethod
    def _update_wind_badge(label, text, unit):
        display, tip = wind_level_label(text, unit)
        label.setText(display)
        label.setToolTip(tip)

    def sync(self):
        for source, editor in self._editors:
            if isinstance(source, QComboBox):
                items = [source.itemText(i) for i in range(source.count())]
                if items != [editor.itemText(i) for i in range(editor.count())]:
                    editor.clear()
                    editor.addItems(items)
                editor.setCurrentIndex(source.currentIndex())
            elif not editor.hasFocus() and editor.text() != source.text():
                editor.setText(source.text())
            if source.toolTip() and editor.toolTip() != source.toolTip():
                editor.setToolTip(source.toolTip())
        for source, editor, unit_lbl, unit in self._wind_labels:
            self._update_wind_badge(unit_lbl, editor.text() or source.text(), unit)


def _badge(state):
    pixmap = QPixmap(12, 12)
    pixmap.fill(Qt.transparent)
    if state in BADGE_COLORS:
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(BADGE_COLORS[state]))
        painter.drawEllipse(1, 1, 10, 10)
        painter.end()
    return QIcon(pixmap)


class StepNavigator(QListWidget):
    """竖排设计步骤；每步前的圆点表示该步骤内输入项对应的最严重校核状态。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("StepNavigator")
        self.setFixedWidth(132)
        self.setIconSize(QSize(12, 12))
        self.setStyleSheet("QListWidget#StepNavigator::item { padding: 2px; }"
                           "QListWidget#StepNavigator::item:selected { background: #0284c7; color: white; }")

    def set_steps(self, titles, states, current):
        self.blockSignals(True)
        if self.count() != len(titles):
            self.clear()
            self.addItems(titles)
        for index, title in enumerate(titles):
            item = self.item(index)
            item.setText(title)
            item.setIcon(_badge(states.get(index)))
        # 随最长标题加宽（英文标题更长）
        self.setFixedWidth(max(132, self.sizeHintForColumn(0) + 2 * self.frameWidth() + 4))
        self.setCurrentRow(current)
        self.blockSignals(False)


class StepGuide(QLabel):
    """输入区顶部的分步提示：本步填什么、还差什么；链接直达输入项。"""

    linkRequested = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("StepGuide")
        self.setTextFormat(Qt.RichText)
        self.setWordWrap(True)
        self.setStyleSheet("QLabel#StepGuide { background: #eff6ff; color: #1e3a8a; border: 1px solid #bfdbfe;"
                           " border-radius: 6px; padding: 5px 8px; }")
        self.linkActivated.connect(self.linkRequested.emit)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        # 换行标签在嵌套布局里不会自动按宽度取高，这里固定为实际换行后的高度
        height = self.heightForWidth(self.width())
        if height > 0 and height != self.maximumHeight():
            self.setFixedHeight(height)

    def set_content(self, title, text, actions, all_actions, collapsed):
        """actions 为本步骤（任务需求页为全部）的清单项，all_actions 为全部清单项。

        “注意”级只是提示，不影响总结论，与必须处理的项分开显示。
        """
        total = sum(1 for a in all_actions if a["state"] != "warn")
        notes = len(all_actions) - total
        head = f"<b>{escape(title)}</b>"
        toggle = f"<a href='toggle'>{'展开提示' if collapsed else '收起提示'}</a>"
        if collapsed:
            self.setText(f"{head} · 必须处理 {total} 项，提示 {notes} 条　{toggle}")
            self._fit()
            return
        def link(action):
            title = escape(action["title"])
            return f"<a href='go:{action['field_key']}'>{title}</a>" if action["field_key"] else title

        lines = [f"{head}　{toggle}", escape(text)]
        required = [a for a in actions if a["state"] != "warn"]
        optional = [a for a in actions if a["state"] == "warn"]
        if required and title.endswith(("任务需求", "Mission")):
            first = required[0]
            hint = f"：{escape(first['steps'][0])}" if first["steps"] else ""
            lines.append(f"<b>下一步</b> {link(first)}{hint}")
            lines.append(f"共 {total} 项必须处理，完整清单在下方校核矩阵右侧。")
        else:
            if required:
                lines.append(f"<b>本步待处理：</b>{'、'.join(link(a) for a in required)}")
            elif total:
                lines.append(f"本步没有必须处理的项；其他步骤还有 {total} 项。")
            else:
                lines.append("<b>没有必须处理的项。</b>")
            if optional:
                lines.append(f"提示（不影响总结论，可按需处理）：{'、'.join(link(a) for a in optional)}")
        self.setText("<br>".join(lines))
        self._fit()


def step_of(sub_tabs, widget):
    """widget 所在步骤页的下标；找不到返回 None。"""
    for index in range(sub_tabs.count()):
        page = sub_tabs.widget(index)
        if page is widget or page.isAncestorOf(widget):
            return index
    return None


def locate(ui, prefix, sub_tabs, key):
    """切到输入项所在步骤，展开所属分节、滚动到可见并短暂高亮。"""
    widget = field_widget(ui, prefix, key)
    if widget is None:
        return False
    index = step_of(sub_tabs, widget)
    if index is None:
        return False
    sub_tabs.setCurrentIndex(index)
    for label, body in ui_layout._SECTIONS.get(prefix, []):
        if body.isAncestorOf(widget):
            ui_layout._set_section(label, body, True)
    page = sub_tabs.widget(index)
    scroll = page if isinstance(page, QScrollArea) else page.findChild(QScrollArea)

    def reveal():
        if scroll is not None:
            scroll.ensureWidgetVisible(widget, 40, 60)
        widget.setFocus(Qt.OtherFocusReason)

    QTimer.singleShot(0, reveal)
    if widget.property("_flash_style") is None:
        widget.setProperty("_flash_style", widget.styleSheet())
        widget.setStyleSheet("border: 2px solid #dc2626; background-color: #fff7ed; color: #111827;")

        def restore():
            widget.setStyleSheet(widget.property("_flash_style"))
            widget.setProperty("_flash_style", None)

        QTimer.singleShot(2000, restore)
    return True
