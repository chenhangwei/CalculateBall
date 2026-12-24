"""可信度面板：设定各输入的误差范围，计算关键结果的 90% 区间、不合格概率与主要误差来源。"""
from html import escape

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QApplication, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLabel, QProgressDialog,
                             QPushButton, QTextBrowser, QVBoxLayout, QWidget)

import calc_controller
import credibility


class _Cancelled(Exception):
    pass


def result_html(result):
    if result is None:
        return ("<p>还没有计算。设定左侧各项误差范围后点“计算误差范围”（约需半分钟）。</p>"
                "<p>输入改变后需要重新计算。默认范围是工程假设，有厂家或实测数据时请改小。</p>")
    rows = "".join(
        f"<tr><td>{escape(row['label'])}</td><td align='center'>{row['nominal']:.{row['digits']}f}</td>"
        f"<td align='center'><b>{row['p5']:.{row['digits']}f} ～ {row['p95']:.{row['digits']}f}</b></td></tr>"
        for row in result["outputs"])
    names = {key: label for key, label, _ in credibility.OUTPUTS}
    effects = ""
    for effect in result["effects"]:
        changes = sorted(effect["changes"].items(), key=lambda item: -max(abs(v) for v in item[1]))
        shown = [f"{names[key]} {pair[0]:+.0f}% / {pair[1]:+.0f}%" for key, pair in changes[:2]
                 if max(abs(v) for v in pair) >= 0.5]
        effects += (f"<li>{escape(effect['label'])} ±{effect['range']:g}%："
                    + (escape("；".join(shown)) if shown else "影响很小") + "</li>")
    return (f"<p><b>不合格概率：</b>工作风 {result['work_fail']:.0%}，生存风 {result['survival_fail']:.0%}"
            f"（{result['samples']} 次抽样，只统计已填强度的项目）</p>"
            "<table border='1' cellspacing='0' cellpadding='3'><tr><th>结果</th><th>设计值</th><th>90% 区间</th></tr>"
            f"{rows}</table><p><b>影响从大到小</b>（取误差范围下限 / 上限时的变化）</p><ol>{effects}</ol>"
            "<p>只反映所列输入误差，不包括模型未考虑的因素。</p>")


class CredibilityPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.prefix = "Sphere"
        root = QHBoxLayout(self)
        root.setContentsMargins(6, 4, 6, 4)
        left = QVBoxLayout()
        grid = QGridLayout()
        grid.setVerticalSpacing(2)
        self.spins = {}
        for row, (key, label, default, basis) in enumerate(credibility.PARAMETERS):
            spin = QDoubleSpinBox(self)
            spin.setObjectName(f"credibility_{key}")
            spin.setRange(0.0, 50.0)
            spin.setDecimals(1)
            spin.setPrefix("± ")
            spin.setSuffix(" %")
            spin.setValue(default)
            name = QLabel(label, self)
            for widget in (spin, name):
                widget.setToolTip(basis)
            grid.addWidget(name, row, 0)
            grid.addWidget(spin, row, 1)
            self.spins[key] = spin
        left.addLayout(grid)
        self.button = QPushButton("计算误差范围", self)
        self.button.setStyleSheet("background-color: #1976d2; color: white; border-radius: 4px;")
        self.button.clicked.connect(lambda _=False: self.run())
        left.addWidget(self.button)
        left.addStretch(1)
        root.addLayout(left)
        self.view = QTextBrowser(self)
        root.addWidget(self.view, 1)
        self.refresh(self.prefix)

    def refresh(self, prefix):
        self.prefix = prefix
        self.view.setHtml(result_html((calc_controller.last(prefix) or {}).get("uncertainty")))

    def run(self):
        calc_controller.flush_pending()
        state = calc_controller.last(self.prefix)
        if not state:
            return
        dialog = QProgressDialog("正在按误差范围重复计算…", "取消", 0, 100, self)
        dialog.setWindowTitle("可信度分析")
        dialog.setWindowModality(Qt.ApplicationModal)
        dialog.setMinimumDuration(0)

        def progress(done, total):
            dialog.setValue(int(100 * done / total))
            QApplication.processEvents()
            if dialog.wasCanceled():
                raise _Cancelled

        try:
            state["uncertainty"] = credibility.uncertainty(
                state["inp"], state["res"], {key: spin.value() for key, spin in self.spins.items()}, progress=progress)
        except _Cancelled:
            pass
        finally:
            dialog.close()
        self.refresh(self.prefix)
