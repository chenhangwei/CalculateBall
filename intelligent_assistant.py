"""智能设计助手与风速敏感性趋势图：实时诊断瓶颈、评分并支持一键优化。"""
import math

from PyQt5.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PyQt5.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
                             QVBoxLayout, QWidget)

from aerostat_model import BOTTOM_ANGLE_WARNING_DEG, _evaluate_case, overall_status
from aerostat_physics import KGF_PER_KN, kn_to_kg
from aerostat_wind import WindField, beaufort_level
from diagrams import Canvas, _color, _dashed, _nice_step, _text, _theme
from i18n import tr


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def analyze_design(prefix, inp, res, geometry):
    """对当前计算结果进行 5 维健康度评分与工程瓶颈诊断，输出可执行的一键优化建议。"""
    work, surv, gas, req = res["work"], res["survival"], res["gas"], inp.requirements
    w_mean = work["mean"]
    film = work["film"]
    max_wind = res["max_wind"]

    # 1. 浮力裕度 (0-100)
    net_kg = kn_to_kg(w_mean["net_buoyancy"]) if w_mean["flyable"] else 0.0
    end_lift_kg = max(float(gas["lift_governing_kg"]), 1.0)
    if not w_mean["flyable"]:
        s_buoy = 10
    else:
        ratio = net_kg / end_lift_kg
        s_buoy = int(_clamp(45 + ratio * 150, 20, 100))

    # 2. 抗风与缆绳安全 (0-100)
    w_sf = work.get("cable_sf")
    s_sf = surv.get("cable_sf")
    if not w_mean["flyable"]:
        s_wind = 15
    elif w_sf is None:
        s_wind = 72
    else:
        r_w = w_sf / max(req.cable_sf, 0.1)
        r_s = (s_sf / max(req.survival_sf, 0.1)) if s_sf is not None else r_w
        s_wind = int(_clamp(min(r_w, r_s) * 75, 10, 100))

    # 3. 膜材与超压安全 (0-100)
    f_sf = film.get("sf")
    req_kpa = film.get("required_kpa") or 0.0
    op_kpa = film.get("operating_kpa")
    op_ok = True if op_kpa is None else (op_kpa + 1e-12 >= req_kpa)
    if f_sf is None:
        s_film = 78 if op_ok else 45
    else:
        s_film = int(_clamp((f_sf / max(req.film_sf, 0.1)) * 75, 15, 100))
        if not op_ok:
            s_film = min(s_film, 55)
    bending = work.get("bending")
    if bending is not None and bending.get("wrinkle_sf") is not None:
        if bending["wrinkle_sf"] < 1.0:
            s_film = min(s_film, 35)
        elif bending["wrinkle_sf"] < 1.5:
            s_film = min(s_film, 65)

    # 4. 副气囊与充盈度 (0-100)
    fan = res.get("ballonet_fan")
    if gas["alarms"]:
        s_aux = 15
    elif fan is not None and fan.get("fan_ok") is False:
        s_aux = 40
    elif gas["warnings"]:
        s_aux = 68
    else:
        s_aux = 95

    # 5. 姿态与稳定性 (0-100)
    ang = w_mean["angle_deg"] if w_mean["flyable"] else 0.0
    if not w_mean["flyable"]:
        s_att = 10
    elif ang < BOTTOM_ANGLE_WARNING_DEG:
        s_att = 55
    else:
        s_att = int(_clamp(65 + (ang - BOTTOM_ANGLE_WARNING_DEG) * 1.2, 60, 100))

    axes = [
        ("浮力裕度", s_buoy),
        ("抗风缆绳", s_wind),
        ("膜材超压", s_film),
        ("副气囊匹配", s_aux),
        ("姿态稳定", s_att),
    ]
    score = int(round(sum(s for _, s in axes) / len(axes)))

    insights = []
    # 诊断条目：(level, title, detail, action_id, action_label)
    if gas["alarms"]:
        for al in gas["alarms"]:
            insights.append(("critical", "气体/副气囊报警", al, "expand_aux_margin", "智能调整副气囊/充盈度"))

    if not w_mean["flyable"]:
        insights.append(("critical", "工作风无法升空（净浮力不足或被吹落）",
                         "当前尺寸在工作风与缆绳自重下无法起飞或被风压至地面。建议点击一键初选推荐尺寸或增大囊体。",
                         "apply_recommended_size", "一键应用推荐尺寸"))

    if w_sf is not None and w_sf < req.cable_sf:
        insights.append(("critical", f"工作风缆绳安全系数偏低 ({w_sf:.2f} < {req.cable_sf:.1f})",
                         "建议在“多尺寸选型”中自动匹配更强更轻的缆绳，或增大尺寸提高净浮力裕度。",
                         "open_sizing_dialog", "打开多尺寸与缆绳选型"))
    elif s_sf is not None and s_sf < req.survival_sf:
        insights.append(("critical", f"生存风缆绳安全系数不足 ({s_sf:.2f} < {req.survival_sf:.1f})",
                         "生存工况下阵风峰值拉力过高，建议匹配高强缆绳或优化外形减阻。",
                         "open_sizing_dialog", "多尺寸/缆绳选型"))

    if not op_ok:
        req_pa = req_kpa * 1000.0
        cur_pa = (op_kpa or 0.0) * 1000.0
        insights.append(("warning", f"运行超压不足 ({cur_pa:.0f} Pa < 所需 {req_pa:.0f} Pa)",
                         "阵风冲击下迎风面存在凹陷失稳风险。可留空“内部恒定压强”以启用自动 k×q_gust 匹配。",
                         "auto_overpressure", "一键设为自动最优超压"))

    if w_mean["flyable"] and ang < BOTTOM_ANGLE_WARNING_DEG:
        insights.append(("warning", f"锚点悬链角偏低 ({ang:.1f}° < {BOTTOM_ANGLE_WARNING_DEG:.0f}°)",
                         "大风下缆绳贴近地面，存在拖地摩擦风险，建议增大推荐尺寸提升净浮力。",
                         "apply_recommended_size", "一键初选更大尺寸"))

    # 囊顶气体静水压头附加膜应力提示
    head_kpa = film.get("hydrostatic_head_kpa") or 0.0
    top_sf = film.get("top_sf")
    if top_sf is not None and f_sf is not None and f_sf >= req.film_sf and top_sf < req.film_sf:
        insights.append(("warning", f"囊顶静水压头使顶部膜材安全系数降至 {top_sf:.2f} (< {req.film_sf:g})",
                         f"轻质气体自底至顶产生 +{head_kpa * 1000:.0f} Pa 静水压头，建议选用更高强度膜材或适当降低底部恒定超压。",
                         "open_sizing_dialog", "查看膜材选型"))

    # 飞艇囊体纵向弯矩起皱屈曲校核
    if bending is not None and bending.get("wrinkle_sf") is not None:
        w_bs = bending["wrinkle_sf"]
        if w_bs < 1.0:
            insights.append(("critical", f"囊体纵向弯矩起皱失效 (SF={w_bs:.2f} < 1.0)",
                             f"最大纵向弯矩 {bending['m_max_knm']:.1f} kN·m 超过临界抗弯能力 {bending['m_crit_knm']:.1f} kN·m，需提高工作内压或增大径长比。",
                             "auto_overpressure", "调整内压/尺寸"))
        elif w_bs < 1.5:
            insights.append(("warning", f"囊体纵向起皱安全系数偏低 (SF={w_bs:.2f} < 1.5)",
                             f"最大纵向弯矩 {bending['m_max_knm']:.1f} kN·m，临界抗弯 {bending['m_crit_knm']:.1f} kN·m，建议适度提高运行内压。",
                             "auto_overpressure", "优化运行超压"))

    # 强风下前吊索松弛与后吊索过载提示
    bridle_asym = work.get("bridle_asym")
    if bridle_asym is not None and bridle_asym.get("fore_slack"):
        insights.append(("warning", f"强风下前吊索松弛卸载（后吊索过载 {bridle_asym['asymmetry_ratio']:.2f}×）",
                         f"后吊索独自承担主缆拉力 {bridle_asym['aft_total_kn']:.2f} kN，建议加大后吊索夹角或加强后拉点与支绳规格。",
                         "open_sizing_dialog", "检查吊索与拉点"))

    # 副气囊风机 P-Q 补气能力校核
    if fan is not None and fan.get("fan_ok") is False:
        max_v = fan.get("max_safe_descent_m_s") or 0.0
        insights.append(("critical", f"副气囊风机补气不足（最大安全下降速度仅 {max_v:.2f} m/s）",
                         f"下降速度 {inp.climb_speed:g} m/s 并遇过云骤冷时需补气 {fan['q_req_m3_h']:.0f} m³/h，建议选配 Q_max≥{fan['recommended_q_max_m3_h']:.0f} m³/h、P_max≥{fan['recommended_p_max_kpa']*1000:.0f} Pa 的鼓风机。",
                         "open_sizing_dialog", "校核风机与下降速度"))

    if prefix == "AirShip":
        fin_layout = geometry["shape"].get("layout", geometry["shape"].get("fin_layout", ""))
        if "十字" in fin_layout:
            insights.append(("tip", "尾翼布置优化提示",
                             "当前为十字型(+)尾翼；若关注地面净空或下缆绳避让，可切换为 X 型(×) 尾翼（单翼弯矩降低约 29%）。",
                             "switch_x_tail", "一键切换 X 型尾翼"))

    status = overall_status(res)
    if f_sf is not None and f_sf < req.film_sf:
        insights.append(("critical", f"膜材安全系数不足 ({f_sf:.2f} < {req.film_sf:g})",
                         "选用更高强度膜材、提高接缝效率，或在满足超压要求的前提下降低运行超压。",
                         "open_sizing_dialog", "查看膜材选型"))
    mooring = res.get("mooring")
    if mooring is not None and mooring["failures"]:
        insights.append(("critical", "锚泊工况不合格", "；".join(mooring["failures"]), None, ""))
    if status["state"] == "fail":
        score = min(score, 49)
        if not any(item[0] == "critical" for item in insights):
            insights.insert(0, ("critical", "存在不合格项", "；".join(status["failures"]), None, ""))
    if status["unchecked"]:
        score = min(score, 79)
        insights.append(("warning", "结论待完善", "；".join(status["unchecked"]), None, ""))

    if not insights:
        mw_txt = (f"最大允许 10m 风速 {max_wind['speed_10']:.1f} m/s（{beaufort_level(max_wind['speed_10'])}级），"
                  if max_wind else "")
        insights.append(("ok", "当前方案各项校核均衡良好",
                         f"{mw_txt}可通过“多尺寸选型”进一步探索最经济尺寸。",
                         "open_sizing_dialog", "探索多尺寸选型包络"))

    # 重量占比统计
    colors = ("#3b82f6", "#8b5cf6", "#f59e0b", "#ec4899", "#0ea5e9")
    items = [(name, float(kg), colors[i % len(colors)]) for i, (name, kg) in enumerate(geometry.get("budget", [])) if kg > 1e-9]
    items.append(("副气囊", float(gas.get("aux_mass", 0.0)), "#06b6d4"))
    if w_mean["flyable"]:
        items.append(("缆绳", float(w_mean["cable_weight"]), "#64748b"))
    items.append(("净余浮力", max(net_kg, 0.0), "#10b981"))
    return {"score": score, "status": status["state"], "axes": axes, "insights": insights, "weight_items": items}


class AssistantPanel(QWidget):
    """“智能设计助手”面板：总结论、重量分配、诊断建议与一键优化按钮。"""

    actionRequested = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        root = QHBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(10)

        # 左列：总结论与重量分配（逐项数值见“校核矩阵”）
        left = QFrame(self)
        left.setFrameShape(QFrame.StyledPanel)
        left.setFixedWidth(240)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(10, 8, 10, 8)
        ll.setSpacing(5)

        self.status_label = QLabel("结论：--", left)
        self.status_label.setStyleSheet("font-size: 13pt; font-weight: bold; color: #0284c7;")
        ll.addWidget(self.status_label)

        self.weight_summary = QLabel("重量分配：--", left)
        self.weight_summary.setWordWrap(True)
        self.weight_summary.setStyleSheet("font-size: 8.5pt; color: #64748b; margin-top: 4px;")
        ll.addWidget(self.weight_summary)
        ll.addStretch(1)
        root.addWidget(left)

        # 右列：可滚动诊断建议卡片
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        self._cards_host = QWidget()
        self._cards_layout = QVBoxLayout(self._cards_host)
        self._cards_layout.setContentsMargins(2, 2, 2, 2)
        self._cards_layout.setSpacing(6)
        self._cards_layout.addStretch(1)
        scroll.setWidget(self._cards_host)
        root.addWidget(scroll, 1)

    def update_analysis(self, data):
        if not data:
            return
        text, color = {"ok": ("全部校核合格", "#16a34a"), "pending": ("待完善", "#ea580c"),
                       "fail": ("不合格", "#dc2626")}[data["status"]]
        self.status_label.setText(f"{tr('结论：', 'Status: ')}{tr(text)}")
        self.status_label.setStyleSheet(f"font-size: 13pt; font-weight: bold; color: {color};")

        total_w = sum(v for _, v, _ in data["weight_items"]) or 1.0
        parts = [f"{tr(n)} {v:.0f}kg({v / total_w * 100:.0f}%)" for n, v, _ in data["weight_items"] if v > 0.1]
        self.weight_summary.setText(tr("升力分配：", "Lift Budget: ") + " · ".join(parts))

        # 清空旧卡片
        while self._cards_layout.count() > 1:
            item = self._cards_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        badge_map = {
            "critical": ("严重", "#dc2626"),
            "warning": ("注意", "#ea580c"),
            "tip": ("建议", "#0284c7"),
            "ok": ("优良", "#16a34a"),
        }
        for level, title, detail, act_id, act_label in data["insights"]:
            card = QFrame(self._cards_host)
            card.setFrameShape(QFrame.StyledPanel)
            cl = QHBoxLayout(card)
            cl.setContentsMargins(10, 6, 10, 6)
            cl.setSpacing(8)

            tag_txt, tag_col = badge_map.get(level, ("提示", "#0284c7"))
            tag = QLabel(tr(tag_txt), card)
            tag.setProperty("_zh_text", tag_txt)
            tag.setFixedWidth(48)
            tag.setAlignment(Qt.AlignCenter)
            tag.setStyleSheet(
                f"background-color: {tag_col}; color: white; border-radius: 4px; font-weight: bold; padding: 2px;"
            )
            cl.addWidget(tag)

            txt_col = QVBoxLayout()
            txt_col.setSpacing(2)
            t_lbl = QLabel(tr(title), card)
            t_lbl.setProperty("_zh_text", title)
            t_lbl.setStyleSheet("font-weight: bold;")
            d_lbl = QLabel(tr(detail), card)
            d_lbl.setProperty("_zh_text", detail)
            d_lbl.setWordWrap(True)
            txt_col.addWidget(t_lbl)
            txt_col.addWidget(d_lbl)
            cl.addLayout(txt_col, 1)

            if act_id:
                btn = QPushButton(tr(act_label), card)
                btn.setProperty("_zh_text", act_label)
                btn.setFixedHeight(28)
                btn.setCursor(Qt.PointingHandCursor)
                btn.clicked.connect(lambda _=False, a=act_id: self.actionRequested.emit(a))
                cl.addWidget(btn)

            self._cards_layout.insertWidget(self._cards_layout.count() - 1, card)


class WindSensitivityCanvas(Canvas):
    """风速敏感性实时趋势图：横轴为 10m 风速（含风级），纵轴展示缆绳安全系数与高度/漂移变化趋势。"""

    def __init__(self):
        super().__init__(268, "输入参数后自动生成风速敏感性趋势曲线")

    def build_from_inputs(self, inp, res):
        """基于当前 DesignInputs 快速扫描 11 个风速点生成趋势数据。"""
        if inp is None or res is None:
            self.set_data(None)
            return
        w_speed10 = res["work"]["wind"]["speed_10"]
        s_speed10 = res["survival"]["wind"]["speed_10"]
        max_w10 = res["max_wind"]["speed_10"] if res["max_wind"]["scale"] > 0 else max(s_speed10, 20.0)
        v_max = max(30.0, s_speed10 * 1.2, max_w10 * 1.15)
        speeds = [2.0 + (v_max - 2.0) * i / 10.0 for i in range(11)]

        # 与主计算同一风场（原风廓线类型、夜间最低气温）；缆长固定为工作风缆长，超出后浮空器被压低
        work_field = WindField(inp.work_wind, inp.altitude, inp.field_temp_c - inp.temp_diff_c / 2.0, inp.terrain,
                               inp.gust_override, inp.free_turbulence)
        reference = work_field.profile.speed(10.0) or work_field.profile.speed(inp.target_height)
        mean = res["work"]["mean"]
        cable_length = mean["cable_length"] if mean["flyable"] else None
        sfs, heights, drifts = [], [], []
        for v in speeds:
            wk = _evaluate_case(inp, res["static_net_kn"], work_field.scaled(v / reference if reference > 0 else 1.0),
                                inp.requirements.cable_sf, True, segments=80, compute_deficit=False,
                                fixed_length=cable_length, max_extra_kn=res["max_extra_kn"])
            flyable = wk["mean"]["flyable"]
            sfs.append(wk["cable_sf"])
            heights.append(wk["height"] if flyable else 0.0)
            drifts.append(wk["mean"]["drift"] if flyable else 0.0)

        w_mean, s_mean = res["work"]["mean"], res["survival"]["mean"]
        self.set_data({
            "speeds": speeds,
            "sfs": sfs,
            "heights": heights,
            "drifts": drifts,
            "work_v": w_speed10,
            "surv_v": s_speed10,
            "max_v": max_w10,
            "work_sf": res["work"].get("cable_sf"),
            "surv_sf": res["survival"].get("cable_sf"),
            "work_h": res["work"]["height"] if w_mean["flyable"] else 0.0,
            "work_drift": w_mean["drift"] if w_mean["flyable"] else 0.0,
            "surv_h": res["survival"]["height"] if s_mean["flyable"] else 0.0,
            "surv_drift": s_mean["drift"] if s_mean["flyable"] else 0.0,
            "req_work": inp.requirements.cable_sf,
            "req_surv": inp.requirements.survival_sf,
            "target_h": inp.target_height,
        })

    def draw(self, p, t, w, h):
        d = self.data
        speeds = d["speeds"]
        if len(speeds) < 2:
            return
        gap = 52
        ml, mr, mt, mb = 58, 28, 44, 44
        pw = (w - ml - mr - gap) / 2.0
        ah = h - mt - mb
        if pw < 80 or ah < 50:
            return

        v_lo, v_hi = speeds[0], speeds[-1]

        def X(left, v):
            return left + (v - v_lo) / max(v_hi - v_lo, 1e-6) * pw

        def _dot(cx, cy, col):
            p.setBrush(_color(col))
            p.setPen(QPen(_color(t["bg"]), 1.2))
            p.drawEllipse(QPointF(cx, cy), 3.6, 3.6)

        # 左图：缆绳安全系数随风速衰减曲线
        known = [(v, sf) for v, sf in zip(speeds, d["sfs"]) if sf is not None]
        sf_cap = max([d["req_work"] * 1.8, d["req_surv"] * 1.8] + [min(sf, 12.0) for _, sf in known])
        sf_cap = max(sf_cap, 2.0)

        def Y1(val):
            return mt + ah - min(val, sf_cap) / sf_cap * ah

        _text(p, ml, mt - 26, "缆绳安全系数 SF vs 10m风速", t["fg"], bold=True)
        _text(p, ml, mt - 11, "绿线为安全系数（越高越安全，虚线为规范下限）", t["muted"], size=8)
        step = _nice_step(sf_cap, 4)
        yv = 0.0
        while yv <= sf_cap + 1e-9:
            _dashed(p, ml, Y1(yv), ml + pw, Y1(yv), t["grid"], 0.8)
            _text(p, ml - 6, Y1(yv), f"{yv:g}", t["muted"], "r")
            yv += step
        _dashed(p, ml, Y1(d["req_work"]), ml + pw, Y1(d["req_work"]), t["work"], 1.4)
        _text(p, ml + pw - 2, Y1(d["req_work"]) - 8, f"工作要求 {d['req_work']:g}", t["work"], "r", size=8)
        _dashed(p, ml, Y1(d["req_surv"]), ml + pw, Y1(d["req_surv"]), t["surv"], 1.4)
        _text(p, ml + pw - 2, Y1(d["req_surv"]) + 9, f"生存要求 {d['req_surv']:g}", t["surv"], "r", size=8)

        path1 = QPainterPath()
        for i, (v, sf) in enumerate(known):
            pt = QPointF(X(ml, v), Y1(sf))
            path1.moveTo(pt) if i == 0 else path1.lineTo(pt)
        p.setPen(QPen(_color(t["ok"]), 2.2))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path1)
        if not known:
            _text(p, ml + pw / 2.0, mt + ah / 2.0, "未输入缆绳破断力，安全系数未校核", t["warn"], "c", bold=True)
        else:
            for v, sf, col in ((d["work_v"], d.get("work_sf"), t["work"]), (d["surv_v"], d.get("surv_sf"), t["surv"])):
                if sf is not None and v_lo <= v <= v_hi:
                    cx, cy = X(ml, v), Y1(sf)
                    _dot(cx, cy, col)
                    dy = -10 if cy > mt + 24 else 12
                    _text(p, cx + 4, cy + dy, f"SF={sf:.2f}", col, "l", bold=True, size=8)

        # 右图：实际高度与水平漂移随风速变化
        ml2 = ml + pw + gap
        z_cap = max([d["target_h"] * 1.28] + d["heights"] + d["drifts"] + [10.0])

        def Y2(val):
            return mt + ah - min(val, z_cap) / z_cap * ah

        _text(p, ml2, mt - 26, "实际高度(蓝) & 水平漂移(橙) [单位: m]", t["fg"], bold=True)
        min_h = min(d["heights"]) if d["heights"] else d["target_h"]
        if min_h >= d["target_h"] * 0.99:
            status_hint = f"缆长锁定工作风 · 全程稳在 {d['target_h']:.0f}m，未被压低"
        else:
            status_hint = f"缆长锁定工作风 · 生存风压低至 {d.get('surv_h', min_h):.0f}m（目标 {d['target_h']:.0f}m）"
        _text(p, ml2, mt - 11, status_hint, t["muted"], size=8)

        step2 = _nice_step(z_cap, 4)
        yv = 0.0
        while yv <= z_cap + 1e-9:
            _dashed(p, ml2, Y2(yv), ml2 + pw, Y2(yv), t["grid"], 0.8)
            _text(p, ml2 - 6, Y2(yv), f"{yv:g}m", t["muted"], "r")
            yv += step2

        for arr, col in ((d["heights"], t["work"]), (d["drifts"], t["warn"])):
            path2 = QPainterPath()
            for i, (v, val) in enumerate(zip(speeds, arr)):
                pt = QPointF(X(ml2, v), Y2(val))
                path2.moveTo(pt) if i == 0 else path2.lineTo(pt)
            p.setPen(QPen(_color(col), 2.2))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path2)

        # 在工作风、生存风交点标注实际高度与漂移数值
        for v, hv, dv, col in (
            (d["work_v"], d.get("work_h"), d.get("work_drift"), t["work"]),
            (d["surv_v"], d.get("surv_h"), d.get("surv_drift"), t["surv"]),
        ):
            if v_lo <= v <= v_hi:
                cx = X(ml2, v)
                if hv is not None:
                    cy_h = Y2(hv)
                    _dot(cx, cy_h, t["work"])
                    dy_h = -10 if cy_h > mt + 24 else 12
                    _text(p, cx + 4, cy_h + dy_h, f"高{hv:.0f}m", t["work"], "l", bold=True, size=8)
                if dv is not None:
                    cy_d = Y2(dv)
                    _dot(cx, cy_d, t["warn"])
                    dy_d = -10 if cy_d > mt + 24 else 12
                    if hv is not None and abs((cy_d + dy_d) - (Y2(hv) + (-10 if Y2(hv) > mt + 24 else 12))) < 12:
                        dy_d = 12 if dy_d < 0 else -10
                    _text(p, cx + 4, cy_d + dy_d, f"漂{dv:.0f}m", t["warn"], "l", bold=True, size=8)

        # 标记工作风、生存风竖线（含风速与风级）+ X 轴刻度（含风级）
        for left in (ml, ml2):
            wx = X(left, d["work_v"]) if v_lo <= d["work_v"] <= v_hi else None
            sx = X(left, d["surv_v"]) if v_lo <= d["surv_v"] <= v_hi else None
            close = wx is not None and sx is not None and abs(sx - wx) < 88
            for v, col, lbl, row_idx in (
                (d["work_v"], t["work"], "工作", 0),
                (d["surv_v"], t["surv"], "生存", 1 if close else 0),
            ):
                if v_lo <= v <= v_hi:
                    xx = X(left, v)
                    _dashed(p, xx, mt, xx, mt + ah, col, 1.1)
                    tag = f"{lbl} {v:.0f}m/s({beaufort_level(v)}级)"
                    align = "l" if xx - left < 45 else ("r" if left + pw - xx < 45 else "c")
                    _text(p, xx, mt + 8 + row_idx * 12, tag, col, align, size=8)
            p.setPen(QPen(_color(t["fg"]), 1.2))
            p.drawLine(QPointF(left, mt + ah), QPointF(left + pw, mt + ah))
            for k in range(5):
                vv = v_lo + (v_hi - v_lo) * k / 4.0
                xx = X(left, vv)
                _text(p, xx, mt + ah + 14, f"{vv:.0f}m/s", t["muted"], "c", size=8)
                _text(p, xx, mt + ah + 27, f"{beaufort_level(vv)}级", t["muted"], "c", size=7.5)
