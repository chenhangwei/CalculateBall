"""方案对比：保存当前设计的快照，并排比较、导出 CSV、载回任一方案。"""
import csv

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QBrush, QColor
from PyQt5.QtWidgets import (QAbstractItemView, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QMessageBox,
                             QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

import calc_controller
import page_state
from aerostat_physics import KGF_PER_KN
from aerostat_wind import beaufort_level
from check_matrix import build_matrix, controlling_text

_STATE = {"ok": "合格", "pending": "待完善", "fail": "不合格"}


def _num(value, digits=1, scale=1.0):
    return "—" if value is None else f"{value * scale:.{digits}f}"


def snapshot(ui, prefix, name):
    """当前计算页的快照；尚无计算结果时返回 None。"""
    state = calc_controller.last(prefix)
    if not state:
        return None
    inp, res, geometry = state["inp"], state["res"], state["geometry"]
    shape = geometry["shape"]
    tail = geometry.get("tail_panel", {}).get("tail")
    matrix = build_matrix(inp, res, tail)
    work, survival = res["work"], res["survival"]
    size = 2 * shape["b"] if prefix == "Sphere" else shape["a1"] + shape["a2"]
    metrics = [
        ("机型", "系留气球" if prefix == "Sphere" else "系留飞艇"),
        ("总结论", _STATE[matrix["status"]["state"]]),
        ("控制项", controlling_text(matrix).replace("控制项：", "")),
        ("直径 / 长度 m", _num(size, 2)),
        ("容积 m³", _num(geometry["volume"])),
        ("目标高度 m", _num(inp.target_height, 0)),
        ("系统总重 kg", _num(res["mass_total_kg"])),
        ("静净浮力 kgf", _num(res["static_net_kg"])),
        ("工作风峰值拉力 kgf", _num(work["peak_tension"], 0, KGF_PER_KN)),
        ("生存风峰值拉力 kgf", _num(survival["peak_tension"], 0, KGF_PER_KN)),
        ("缆绳安全系数·工作", _num(work["cable_sf"], 2)),
        ("缆绳安全系数·生存", _num(survival["cable_sf"], 2)),
        ("膜材安全系数·工作", _num(work["film"]["sf"], 2)),
        ("最大允许风速 m/s（10 m）",
         f"{res['max_wind']['speed_10']:.1f}（{beaufort_level(res['max_wind']['speed_10'])}级）"
         if res["max_wind"]["scale"] > 0 else "0.0（0级）"),
        ("锚点悬链角 °", _num(work["mean"]["angle_deg"]) if work["mean"]["flyable"] else "拖地"),
        ("水平漂移 m", _num(work["mean"]["drift"], 0) if work["mean"]["flyable"] else "—"),
        ("配平攻角 °", _num(work["trim_aoa_deg"]) if prefix == "AirShip" else "—"),
        ("尾翼面积比 S/V^(2/3)", _num(tail["area_ratio"], 2) if tail else "—"),
    ]
    return {"name": name, "prefix": prefix, "metrics": metrics, "payload": page_state.build_payload(ui, prefix)}


def write_csv(path, schemes):
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["指标"] + [s["name"] for s in schemes])
        for index, (label, _) in enumerate(schemes[0]["metrics"]):
            writer.writerow([label] + [s["metrics"][index][1] for s in schemes])


class CompareDialog(QDialog):
    """schemes 为 snapshot() 列表（原地增删）；on_load(scheme) 把方案载回计算页。"""

    def __init__(self, schemes, on_load, parent=None):
        super().__init__(parent)
        self.schemes, self.on_load = schemes, on_load
        self.setWindowTitle("方案对比")
        self.resize(900, 620)
        root = QVBoxLayout(self)
        self.table = QTableWidget(self)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectColumns)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setStyleSheet("QTableWidget { selection-background-color: #fef9c3; selection-color: #111827; }")
        root.addWidget(self.table)
        buttons = QHBoxLayout()
        root.addLayout(buttons)
        for text, slot in (("载入所选方案", self._load), ("删除所选方案", self._remove),
                           ("清空全部", self._clear), ("导出 CSV…", self._export)):
            button = QPushButton(text, self)
            button.clicked.connect(slot)
            buttons.addWidget(button)
        buttons.addStretch(1)
        close = QPushButton("关闭", self)
        close.clicked.connect(self.accept)
        buttons.addWidget(close)
        self._fill()

    def _fill(self):
        labels = [label for label, _ in self.schemes[0]["metrics"]] if self.schemes else []
        self.table.clear()
        self.table.setRowCount(len(labels))
        self.table.setColumnCount(len(self.schemes))
        self.table.setVerticalHeaderLabels(labels)
        self.table.setHorizontalHeaderLabels([s["name"] for s in self.schemes])
        for column, scheme in enumerate(self.schemes):
            for row, (_, text) in enumerate(scheme["metrics"]):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignCenter)
                item.setToolTip(text)
                # 与第一个方案不同的值加粗加色，选中列时仍能看出差异
                if column and text != self.schemes[0]["metrics"][row][1]:
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                    item.setBackground(QBrush(QColor("#dbeafe")))
                    item.setForeground(QBrush(QColor("#1e3a8a")))
                self.table.setItem(row, column, item)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        if self.schemes:
            self.table.selectColumn(len(self.schemes) - 1)

    def _current(self):
        column = self.table.currentColumn()
        return column if 0 <= column < len(self.schemes) else None

    def _load(self):
        column = self._current()
        if column is not None:
            self.on_load(self.schemes[column])
            self.accept()

    def _remove(self):
        column = self._current()
        if column is not None:
            del self.schemes[column]
            self._fill()

    def _clear(self):
        if not self.schemes:
            return
        answer = QMessageBox.question(
            self, "清空对比方案", f"确定要清空全部 {len(self.schemes)} 个对比方案吗？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer == QMessageBox.Yes:
            self.schemes.clear()
            self._fill()

    def _export(self):
        if not self.schemes:
            return
        path, _ = QFileDialog.getSaveFileName(self, "导出方案对比", "方案对比.csv", "CSV (*.csv)")
        if not path:
            return
        try:
            write_csv(path, self.schemes)
        except OSError as error:
            QMessageBox.critical(self, "导出失败", f"无法写入文件：\n{path}\n\n{error}")
