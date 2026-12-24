"""校核矩阵面板：校核项 × 工况，右侧为下一步清单或所选格的说明、处理办法与计算依据。"""
from html import escape

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QTextBrowser, QVBoxLayout,
                             QWidget)

import guidance
from check_matrix import CASES, ROW_LABELS, STATE_TEXT, controlling_text
from i18n import tr

STATE_STYLE = {"ok": ("#dcfce7", "#14532d", "✔"), "warn": ("#fef9c3", "#713f12", "!"),
               "unchecked": ("#ffedd5", "#9a3412", "○"), "fail": ("#fee2e2", "#991b1b", "✖"),
               "na": ("transparent", "#94a3b8", "")}
_STATUS_HEAD = {"ok": ("#15803d", "✔ 全部校核合格"), "pending": ("#c2410c", "○ 待完善"), "fail": ("#b91c1c", "✖ 不合格")}
_TAG_COLOR = {"fail": "#dc2626", "unchecked": "#ea580c", "warn": "#ca8a04"}


class MatrixPanel(QWidget):
    locateRequested = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cells = {}
        self._selected = None
        self._context = None
        self.actions = []
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 4, 6, 4)
        root.setSpacing(4)
        self.header = QLabel(self)
        self.header.setTextFormat(Qt.RichText)
        self.header.setWordWrap(True)
        root.addWidget(self.header)

        body = QHBoxLayout()
        root.addLayout(body, 1)
        host = QWidget()
        grid = QGridLayout(host)
        grid.setContentsMargins(0, 0, 4, 0)
        grid.setHorizontalSpacing(4)
        grid.setVerticalSpacing(1)
        for column, title in enumerate(("校核项",) + tuple(name for _, name in CASES)):
            label = QLabel(tr(title), host)
            label.setStyleSheet("font-weight: bold;")
            grid.addWidget(label, 0, column)
        self._labels = {}
        self._buttons = {}
        for row, (key, title) in enumerate(ROW_LABELS.items(), 1):
            label = QLabel(tr(title), host)
            grid.addWidget(label, row, 0)
            self._labels[key] = label
            for column, (case, _) in enumerate(CASES, 1):
                button = QPushButton(host)
                button.setObjectName(f"cell_{key}_{case}")
                button.setCursor(Qt.PointingHandCursor)
                button.setMinimumWidth(120)
                button.setFixedHeight(22)
                button.clicked.connect(lambda _=False, k=key, c=case: self._clicked(k, c))
                grid.addWidget(button, row, column)
                self._buttons[key, case] = button
        for column in range(1, len(CASES) + 1):
            grid.setColumnStretch(column, 1)
        grid.setRowStretch(len(ROW_LABELS) + 1, 1)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setWidget(host)
        body.addWidget(scroll, 3)

        side = QVBoxLayout()
        body.addLayout(side, 2)
        self.detail = QTextBrowser(self)
        self.detail.setOpenLinks(False)
        self.detail.anchorClicked.connect(lambda url: self._follow(url.toString()))
        side.addWidget(self.detail, 1)
        self.locate_button = QPushButton("定位到对应输入项", self)
        self.locate_button.setToolTip("也可以再点一次已选中的格子")
        self.locate_button.clicked.connect(self._locate)
        side.addWidget(self.locate_button)

    def update_matrix(self, matrix, inp, res):
        self._cells = {(key, case): cell for key, _, by_case in matrix["rows"] for case, cell in by_case.items()}
        self._context = (inp, res, guidance.required_strengths(inp, res))
        self.actions = guidance.next_actions(matrix, inp, res)
        shown = {key for key, _, _ in matrix["rows"]}
        for key, label in self._labels.items():
            label.setVisible(key in shown)
            for case, _ in CASES:
                self._buttons[key, case].setVisible(key in shown)
        color, head = _STATUS_HEAD[matrix["status"]["state"]]
        counts = {state: sum(1 for c in self._cells.values() if c.state == state) for state in ("fail", "unchecked", "warn")}
        summary = "，".join(f"{tr(STATE_TEXT[state])} {n} 格" for state, n in counts.items() if n)
        self.header.setText(f"<span style='color:{color}; font-size:12pt; font-weight:bold'>{tr(head)}</span>"
                            f"&nbsp;&nbsp;{summary}&nbsp;&nbsp;｜&nbsp;&nbsp;<b>{controlling_text(matrix)}</b>")
        if self._selected not in self._cells or self._selected[0] not in shown:
            self._selected = None
        self._refresh_styles()
        self._show_detail()

    def _refresh_styles(self):
        for key, button in self._buttons.items():
            cell = self._cells.get(key)
            if cell is None:
                continue
            background, foreground, icon = STATE_STYLE[cell.state]
            button.setText(f"{icon} {cell.text}".strip())
            button.setToolTip(tr(STATE_TEXT[cell.state]) + ("\n" + "\n".join(cell.detail) if cell.detail else ""))
            border = "2px solid #0284c7" if key == self._selected else "1px solid transparent"
            button.setStyleSheet(f"QPushButton {{ background: {background}; color: {foreground}; border: {border};"
                                 " border-radius: 4px; padding: 0px 6px; text-align: left; min-height: 0px; }")

    def _clicked(self, key, case):
        again = self._selected == (key, case)
        self._selected = (key, case)
        self._refresh_styles()
        self._show_detail()
        if again:
            self._locate()

    def _show_detail(self):
        cell = self._cells.get(self._selected) if self._selected else None
        self.locate_button.setVisible(cell is not None and bool(cell.field_key))
        if cell is None:
            self.detail.setHtml(self._todo_html())
            return
        key, case = self._selected
        inp, res, need = self._context
        margin = "" if cell.margin is None else f"（裕度 {cell.margin * 100:+.0f}%）"
        html = [f"<p><a href='list'>← 返回下一步清单</a></p>",
                f"<h4>{dict(CASES)[case]} · {ROW_LABELS[key]}：{STATE_TEXT[cell.state]}</h4>",
                f"<p><b>这项查什么：</b>{escape(guidance.ROW_HELP[key])}</p>",
                f"<p><b>当前：</b>{escape(cell.text)}{margin}</p>"]
        steps = guidance.how_to_fix(key, case, cell, inp, res, need)
        if steps:
            html.append("<p><b>怎么做：</b></p><ul>" + "".join(f"<li>{escape(s)}</li>" for s in steps) + "</ul>")
        if cell.detail:
            html.append("<p><b>依据：</b></p><ul>" + "".join(f"<li>{escape(s)}</li>" for s in cell.detail) + "</ul>")
        self.detail.setHtml("".join(html))

    def _todo_html(self):
        if not self.actions:
            return ("<h4>✔ 全部校核合格</h4><p>接下来可以：点“加入对比”保存本方案，试算其他尺寸做比较，"
                    "最后导出报告。定型前请用实测或风洞数据复核阻力与稳定性。</p>")
        required = sum(1 for a in self.actions if a["state"] != "warn")
        notes = len(self.actions) - required
        if required:
            html = [f"<h4>下一步清单（必须处理 {required} 项，提示 {notes} 条，按优先级）</h4>"]
        else:
            html = [f"<h4>✔ 没有必须处理的项</h4><p>下面 {notes} 条提示不影响总结论，看过后可按需处理。</p>"]
        for number, action in enumerate(self.actions, 1):
            link = f"&nbsp;&nbsp;<a href='go:{action['field_key']}'>去处理 →</a>" if action["field_key"] else ""
            steps = "".join(f"<li>{escape(s)}</li>" for s in action["steps"])
            html.append(f"<p><b>{number}. <span style='color:{_TAG_COLOR[action['state']]}'>"
                        f"[{guidance.STATE_TAG[action['state']]}]</span> {escape(action['title'])}</b>{link}</p>"
                        f"<ul>{steps}</ul>")
        return "".join(html)

    def _follow(self, link):
        if link == "list":
            self._selected = None
            self._refresh_styles()
            self._show_detail()
        elif link.startswith("go:"):
            self.locateRequested.emit(link[3:])

    def _locate(self):
        cell = self._cells.get(self._selected) if self._selected else None
        if cell is not None and cell.field_key:
            self.locateRequested.emit(cell.field_key)
