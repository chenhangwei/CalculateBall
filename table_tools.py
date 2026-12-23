"""材料库表格工具：关键字筛选、缺失数据显示为“—”、记录数据来源与可信度。"""
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QBoxLayout, QComboBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
                             QStyledItemDelegate, QStyleOptionViewItem, QWidget)

import material_db
import ui_layout


class MissingDataDelegate(QStyledItemDelegate):
    """空值显示为“—”；只改显示，不改模型数据。"""

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        value = index.data(Qt.DisplayRole)
        if value is None or value == "":
            option.text = "—"
            option.features |= QStyleOptionViewItem.HasDisplay


def filter_rows(view, text):
    """隐藏不含全部关键字（空格分隔）的行；行号与模型一致，选中处理不受影响。"""
    model = view.model()
    if model is None:
        return
    terms = text.lower().split()
    for row in range(model.rowCount()):
        content = " ".join(str(model.data(model.index(row, column), Qt.DisplayRole) or "")
                           for column in range(model.columnCount())).lower()
        view.setRowHidden(row, not all(term in content for term in terms))


def _layout_position(view):
    parent = view.parentWidget()
    found = ui_layout.find_item(parent.layout(), view) if parent is not None else None
    if not found or not isinstance(found[0], QBoxLayout):
        return None
    return found


def attach(view, layout=None, index=None):
    """在表格上方加筛选框；之后每次 setModel 都会重新套用筛选。返回筛选框。"""
    if layout is None:
        position = _layout_position(view)
        if position is None:
            return None
        layout, index = position
    box = QLineEdit()
    box.setObjectName(f"filter_{view.objectName()}")
    box.setPlaceholderText("输入关键字筛选（可用空格分隔多个词，如：Vectran 12）")
    box.setClearButtonEnabled(True)
    layout.insertWidget(index, box)
    view.setItemDelegate(MissingDataDelegate(view))
    box.textChanged.connect(lambda _text: filter_rows(view, box.text()))
    set_model = view.setModel

    def set_model_and_refresh(model):
        set_model(model)
        filter_rows(view, box.text())

    view.setModel = set_model_and_refresh
    filter_rows(view, box.text())
    return box


class ProvenanceBar(QWidget):
    """编辑所选记录的数据来源、可信度、日期与备注。"""

    def __init__(self, view, conn, table, refresh, parent=None):
        super().__init__(parent)
        self.view, self.conn, self.table, self.refresh = view, conn, table, refresh
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel("所选记录的出处："))
        self.source = QLineEdit()
        self.source.setPlaceholderText("数据来源（报告编号、厂家样本…）")
        row.addWidget(self.source, 2)
        self.confidence = QComboBox()
        self.confidence.addItems(material_db.CONFIDENCE_LEVELS)
        row.addWidget(self.confidence)
        self.date = QLineEdit()
        self.date.setPlaceholderText("日期")
        self.date.setFixedWidth(100)
        row.addWidget(self.date)
        self.note = QLineEdit()
        self.note.setPlaceholderText("备注")
        row.addWidget(self.note, 2)
        save = QPushButton("保存出处")
        save.clicked.connect(lambda _=False: self.save())
        row.addWidget(save)
        view.clicked.connect(self.load)
        self._row_id = None

    def load(self, index):
        model = self.view.model()
        columns = model.columnCount()

        def value(column):
            return model.data(model.index(index.row(), column), Qt.DisplayRole) or ""

        self._row_id = model.data(model.index(index.row(), 0), Qt.DisplayRole)
        self.source.setText(str(value(columns - 4)))
        self.confidence.setCurrentText(str(value(columns - 3)) or material_db.CONFIDENCE_LEVELS[0])
        self.date.setText(str(value(columns - 2)))
        self.note.setText(str(value(columns - 1)))

    def save(self):
        if self._row_id is None:
            QMessageBox.information(self, "保存出处", "请先在表格中点选一条记录")
            return False
        try:
            material_db.set_provenance(self.conn, self.table, self._row_id, self.source.text(),
                                       self.confidence.currentText(), self.date.text(), self.note.text())
        except Exception as error:
            QMessageBox.warning(self, "保存出处失败", str(error))
            return False
        self._row_id = None
        self.refresh()
        return True


def attach_provenance(view, conn, table, refresh):
    position = _layout_position(view)
    if position is None:
        return None
    layout, index = position
    bar = ProvenanceBar(view, conn, table, refresh)
    bar.setObjectName(f"provenance_{table}")
    layout.insertWidget(index + 1, bar)
    return bar
