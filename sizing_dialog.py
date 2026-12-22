"""智能协同选型向导弹窗：按缆绳大类协同寻优尺寸/径长比/缆绳/膜材，并支持一键回填主界面。"""
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from aerostat_physics import KGF_PER_KN
from aerostat_sizing import list_cable_categories
from aerostat_wind import beaufort_level


class SizingDialog(QDialog):
    def __init__(self, prefix, mission_summary, runner_fn, apply_fn, default_category=None, parent=None):
        super().__init__(parent)
        self.prefix = prefix
        self.is_sphere = prefix == "Sphere"
        self.runner_fn = runner_fn
        self.apply_fn = apply_fn
        self._candidates = []
        self._schemes = []

        kind_cn = "球体" if self.is_sphere else "飞艇"
        self.setWindowTitle(f"智能协同选型推荐 — {kind_cn}")
        self.resize(1040, 760)

        root = QVBoxLayout(self)
        root.setSpacing(10)

        # 1. 顶部任务条件摘要
        banner = QLabel(f"当前锁定任务条件：{mission_summary}")
        banner.setWordWrap(True)
        banner.setStyleSheet(
            "padding: 8px 12px; border-radius: 6px; "
            "background: rgba(25, 118, 210, 0.10); border: 1px solid rgba(25, 118, 210, 0.25); font-weight: 600;"
        )
        root.addWidget(banner)

        # 2. 参数与大类选择栏
        ctrl = QHBoxLayout()
        ctrl.addWidget(QLabel("缆绳大类："))
        self.cat_combo = QComboBox()
        cats = list_cable_categories()
        self.cat_combo.addItems(cats)
        if default_category and default_category in cats:
            self.cat_combo.setCurrentText(default_category)
        self.cat_combo.setMinimumWidth(220)
        ctrl.addWidget(self.cat_combo)

        self.auto_film_chk = QCheckBox("同时自动匹配合格膜材")
        self.auto_film_chk.setToolTip("勾选后将从膜材库中按面密度由轻到重自动匹配满足强度要求的膜材；不勾选则保持当前膜材不变")
        ctrl.addWidget(self.auto_film_chk)

        self.sweep_dl_chk = QCheckBox("同时寻优径长比（0.25~0.35）")
        self.sweep_dl_chk.setChecked(True)
        self.sweep_dl_chk.setVisible(not self.is_sphere)
        self.sweep_dl_chk.setToolTip("勾选后同时扫描飞艇长度与径长比；不勾选则固定当前径长比")
        ctrl.addWidget(self.sweep_dl_chk)

        ctrl.addStretch(1)
        self.run_btn = QPushButton("开始协同寻优")
        self.run_btn.setMinimumWidth(130)
        self.run_btn.setStyleSheet(
            "QPushButton { background: #1976d2; color: white; font-weight: bold; padding: 6px 14px; border-radius: 5px; }"
            "QPushButton:hover { background: #1565c0; }"
            "QPushButton:disabled { background: #90a4ae; }"
        )
        self.run_btn.clicked.connect(self._run_search)
        ctrl.addWidget(self.run_btn)
        root.addLayout(ctrl)

        self.progress = QProgressBar()
        self.progress.setMaximumHeight(12)
        self.progress.setTextVisible(False)
        self.progress.setVisible(False)
        root.addWidget(self.progress)

        self.advice_lbl = QLabel("请选择缆绳大类并点击「开始协同寻优」，程序将在当前载荷、高度和风速下自动迭代匹配尺寸与最轻合格缆绳。")
        self.advice_lbl.setWordWrap(True)
        root.addWidget(self.advice_lbl)

        # 3. 三套推荐方案卡片区
        self.cards_row = QHBoxLayout()
        self.cards_row.setSpacing(10)
        root.addLayout(self.cards_row)

        # 4. 全部候选对比表
        tbl_title = QLabel("全部候选方案明细（按体积由小到大排列，双击或选中后点击下方按钮可一键应用）：")
        tbl_title.setStyleSheet("font-weight: 600; margin-top: 4px;")
        root.addWidget(tbl_title)

        headers = (
            ["直径 (m)", "体积 (m³)", "匹配缆绳", "缆绳单重 (kg/m)", "缆绳破断 (kgf)",
             "最大允许风速 (m/s)", "工作/生存缆绳SF", "扣缆净浮力 (kgf)", "漂移 / 锚点角", "状态"]
            if self.is_sphere else
            ["长度 (m)", "径长比", "体积 (m³)", "匹配缆绳", "缆绳单重 (kg/m)", "缆绳破断 (kgf)",
             "最大允许风速 (m/s)", "工作/生存缆绳SF", "扣缆净浮力 (kgf)", "漂移 / 锚点角", "状态"]
        )
        self.table = QTableWidget(0, len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemDoubleClicked.connect(lambda *_: self._apply_selected_row())
        root.addWidget(self.table, 1)

        # 5. 底部操作条
        footer = QHBoxLayout()
        self.apply_row_btn = QPushButton("应用表格选中方案")
        self.apply_row_btn.setEnabled(False)
        self.apply_row_btn.clicked.connect(self._apply_selected_row)
        footer.addWidget(self.apply_row_btn)
        footer.addStretch(1)
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.reject)
        footer.addWidget(close_btn)
        root.addLayout(footer)

        self.table.itemSelectionChanged.connect(
            lambda: self.apply_row_btn.setEnabled(self.table.currentRow() >= 0 and self.table.currentRow() < len(self._candidates))
        )

    def _clear_cards(self):
        while self.cards_row.count():
            item = self.cards_row.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _make_card(self, rec, accent):
        frame = QFrame()
        frame.setFrameShape(QFrame.StyledPanel)
        frame.setStyleSheet(
            f"QFrame {{ border: 1.5px solid {accent}; border-radius: 8px; padding: 6px; "
            f"background: rgba(127, 127, 127, 0.05); }}"
        )
        lay = QVBoxLayout(frame)
        lay.setSpacing(5)

        title = QLabel(rec["tag"])
        title.setStyleSheet(f"font-size: 13px; font-weight: bold; color: {accent}; border: none; background: transparent; min-height: 0px; max-height: 40px;")
        lay.addWidget(title)

        sub = QLabel(rec["subtitle"])
        sub.setWordWrap(True)
        sub.setStyleSheet("font-size: 11px; color: gray; border: none; background: transparent; min-height: 0px; max-height: 60px;")
        lay.addWidget(sub)

        if self.is_sphere:
            size_line = f"<b>直径 {rec['size']:.2g} m</b> · 体积 {rec['volume']:.0f} m³"
        else:
            size_line = f"<b>长度 {rec['size']:.2g} m · 径长比 {rec['dl_ratio']:.2f}</b> · 体积 {rec['volume']:.0f} m³"
        cable = rec["cable"]
        cable_line = (
            f"缆绳：{cable.label}（{cable.unit_weight_kg_m:g} kg/m，破断 {cable.breaking_force_kn * KGF_PER_KN:.0f} kgf）"
            if cable else "缆绳：保持当前"
        )
        film = rec["film"]
        film_line = f"膜材：{film.label}" if film else "膜材：保持当前"
        mw = rec["max_wind_10"]
        margin_pct = (rec["wind_scale"] - 1.0) * 100.0
        wind_line = f"最大允许风速：<b>{mw:.1f} m/s（{beaufort_level(mw)}级）</b> · 裕度 {margin_pct:+.0f}%"
        w_sf = f"{rec['work_cable_sf']:.2f}" if rec["work_cable_sf"] is not None else "—"
        s_sf = f"{rec['surv_cable_sf']:.2f}" if rec["surv_cable_sf"] is not None else "—"
        net_txt = f"{rec['net_buoyancy_kg']:.0f} kgf" if rec["net_buoyancy_kg"] is not None else "拖地"
        drift_txt = f"{rec['work_drift']:.0f} m / {rec['work_angle']:.1f}°" if rec["work_drift"] is not None else "—"

        body = QLabel(
            f"{size_line}<br>{cable_line}<br>{film_line}<br>"
            f"{wind_line}<br>缆绳安全系数：工作 {w_sf} / 生存 {s_sf}<br>"
            f"扣缆净浮力：{net_txt} · 漂移/角：{drift_txt}"
        )
        body.setWordWrap(True)
        body.setStyleSheet("font-size: 11.5px; line-height: 1.45; border: none; background: transparent; min-height: 0px; max-height: 500px;")
        lay.addWidget(body, 1)

        btn = QPushButton("一键应用此方案")
        btn.setStyleSheet(
            f"QPushButton {{ background: {accent}; color: white; font-weight: bold; padding: 5px 10px; border-radius: 4px; }}"
        )
        btn.clicked.connect(lambda _=False, r=rec: self._apply_record(r))
        lay.addWidget(btn)
        return frame

    def _run_search(self):
        self.run_btn.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.advice_lbl.setText("正在协同迭代尺寸与最轻合格缆绳，请稍候…")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        QApplication.processEvents()

        def _prog(cur, total):
            self.progress.setMaximum(max(total, 1))
            self.progress.setValue(cur)
            QApplication.processEvents()

        try:
            result = self.runner_fn(
                self.cat_combo.currentText(),
                self.auto_film_chk.isChecked(),
                self.sweep_dl_chk.isChecked() if not self.is_sphere else False,
                _prog,
            )
        except Exception as err:
            QMessageBox.warning(self, "寻优失败", str(err))
            return
        finally:
            QApplication.restoreOverrideCursor()
            self.run_btn.setEnabled(True)
            self.progress.setVisible(False)

        self._schemes = result["schemes"]
        self._candidates = result["candidates"]
        self.advice_lbl.setText(result["advice"])
        if result["feasible_count"] > 0:
            self.advice_lbl.setStyleSheet("color: #2e7d32; font-weight: 600;")
        else:
            self.advice_lbl.setStyleSheet("color: #c62828; font-weight: 600;")

        self._clear_cards()
        accents = ("#1976d2", "#2e7d32", "#ef6c00")
        for rec, acc in zip(self._schemes, accents):
            self.cards_row.addWidget(self._make_card(rec, acc), 1)

        self._fill_table(self._candidates)

    def _fill_table(self, records):
        self.table.setRowCount(len(records))
        for row, rec in enumerate(records):
            cable = rec["cable"]
            w_sf = f"{rec['work_cable_sf']:.2f}" if rec["work_cable_sf"] is not None else "—"
            s_sf = f"{rec['surv_cable_sf']:.2f}" if rec["surv_cable_sf"] is not None else "—"
            net_txt = f"{rec['net_buoyancy_kg']:.0f}" if rec["net_buoyancy_kg"] is not None else "拖地"
            drift_txt = f"{rec['work_drift']:.0f} m / {rec['work_angle']:.1f}°" if rec["work_drift"] is not None else "—"
            status = "全部合格" if rec["verdict"] == "ok" else ("；".join(rec["failures"][:2]) or "不合格")
            mw = f"{rec['max_wind_10']:.1f} ({beaufort_level(rec['max_wind_10'])}级)" if rec["max_wind_10"] > 0 else "0"

            cols = [f"{rec['size']:.2g}"]
            if not self.is_sphere:
                cols.append(f"{rec['dl_ratio']:.2f}")
            cols += [
                f"{rec['volume']:.0f}",
                cable.label if cable else "当前",
                f"{cable.unit_weight_kg_m:g}" if cable else "—",
                f"{cable.breaking_force_kn * KGF_PER_KN:.0f}" if cable else "—",
                mw,
                f"{w_sf} / {s_sf}",
                net_txt,
                drift_txt,
                status,
            ]
            for col, val in enumerate(cols):
                item = QTableWidgetItem(val)
                item.setTextAlignment(Qt.AlignCenter if col != len(cols) - 1 else (Qt.AlignLeft | Qt.AlignVCenter))
                self.table.setItem(row, col, item)

    def _apply_selected_row(self):
        row = self.table.currentRow()
        if 0 <= row < len(self._candidates):
            self._apply_record(self._candidates[row])

    def _apply_record(self, rec):
        self.apply_fn(rec)
        self.accept()
