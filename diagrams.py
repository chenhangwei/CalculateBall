"""设计示意图：全部用 QPainter 绘制（无第三方依赖），数据由 calc_controller 在每次计算后推送。

五张图：受力与姿态（侧视，工作风/生存风）、外形示意、风廓线（含风级）、浮力与重量瀑布图、选型曲线。
"""
import logging
import math

from PyQt5.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen, QPolygonF
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                             QTabWidget, QVBoxLayout, QWidget)

from aerostat_model import BOTTOM_ANGLE_WARNING_DEG
from aerostat_physics import KGF_PER_KN
from aerostat_sizing import list_cable_categories
from aerostat_tail import naca00xx_profile
from aerostat_wind import BEAUFORT_UPPER, beaufort_level, beaufort_text

_DARK = {"on": False}


def set_dark(flag):
    _DARK["on"] = bool(flag)


def _theme():
    if _DARK["on"]:
        return dict(bg="#1f2a30", fg="#eceff1", muted="#90a4ae", grid="#37474f", band="#26343b", ground="#6d4c41",
                    work="#4fc3f7", surv="#ef5350", gas="#4db6ac", air="#64b5f6", fin="#ffb74d", warn="#ffb74d",
                    ok="#81c784", bad="#ef5350")
    return dict(bg="#ffffff", fg="#263238", muted="#78909c", grid="#dfe5e9", band="#f3f6f8", ground="#a1887f",
                work="#1976d2", surv="#d32f2f", gas="#80cbc4", air="#90caf9", fin="#ffb74d", warn="#ef6c00",
                ok="#2e7d32", bad="#d32f2f")


def _color(value, alpha=255):
    color = QColor(value)
    color.setAlpha(alpha)
    return color


def _nice_step(span, target=5):
    raw = max(span, 1e-9) / target
    magnitude = 10 ** math.floor(math.log10(raw))
    for factor in (1, 2, 2.5, 5, 10):
        if raw <= factor * magnitude:
            return factor * magnitude
    return 10 * magnitude


def _text(p, x, y, s, color, align="l", bold=False, size=None):
    """y 为文字垂直中心；align：l/c/r。返回文字宽度。"""
    p.save()
    font = QFont(p.font())
    font.setBold(bold)
    if size:
        font.setPointSizeF(size)
    p.setFont(font)
    metrics = QFontMetricsF(font)
    width = metrics.horizontalAdvance(s)
    left = x if align == "l" else (x - width / 2 if align == "c" else x - width)
    p.setPen(_color(color))
    p.drawText(QPointF(left, y + metrics.ascent() - metrics.height() / 2), s)
    p.restore()
    return width


def _arrow(p, x1, y1, x2, y2, color, width=2.0, head=8.0):
    p.save()
    p.setPen(QPen(_color(color), width))
    p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
    angle = math.atan2(y2 - y1, x2 - x1)
    tip = QPolygonF([QPointF(x2, y2),
                     QPointF(x2 - head * math.cos(angle - 0.4), y2 - head * math.sin(angle - 0.4)),
                     QPointF(x2 - head * math.cos(angle + 0.4), y2 - head * math.sin(angle + 0.4))])
    p.setBrush(_color(color))
    p.drawPolygon(tip)
    p.restore()


def _dim(p, x1, y1, x2, y2, label, color, above=True):
    """双向尺寸线 + 居中标注。"""
    _arrow(p, (x1 + x2) / 2, (y1 + y2) / 2, x1, y1, color, 1.2, 6)
    _arrow(p, (x1 + x2) / 2, (y1 + y2) / 2, x2, y2, color, 1.2, 6)
    _text(p, (x1 + x2) / 2, (y1 + y2) / 2 + (-9 if above else 10), label, color, "c")


def _dashed(p, x1, y1, x2, y2, color, width=1.0):
    p.save()
    pen = QPen(_color(color), width, Qt.DashLine)
    p.setPen(pen)
    p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
    p.restore()


class Canvas(QWidget):
    """画布基类：统一背景、空数据提示和异常保护。"""

    font_pt = 9.0

    def __init__(self, min_height=320, empty_text="输入参数后自动生成"):
        super().__init__()
        self.setMinimumHeight(min_height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.data = None
        self.empty_text = empty_text

    def set_data(self, data):
        self.data = data
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        theme = _theme()
        p.fillRect(self.rect(), _color(theme["bg"]))
        font = QFont(self.font())
        font.setPointSizeF(self.font_pt)
        p.setFont(font)
        if not self.data:
            _text(p, self.width() / 2, self.height() / 2, self.empty_text, theme["muted"], "c")
        else:
            try:
                self.draw(p, theme, self.width(), self.height())
            except Exception:  # noqa: BLE001  画图失败不能影响计算
                logging.exception("示意图绘制失败")
        p.end()

    def draw(self, p, t, w, h):
        raise NotImplementedError


# ---------------------------------------------------------------- 1. 受力与姿态
class TetherCanvas(Canvas):
    """侧视图：锚点、缆绳形状、浮空器位置、风、力与角度；工作风与生存风叠加。"""

    def draw(self, p, t, w, h):
        d = self.data
        states = d["states"]
        count = len(states)
        ml, mr, mt, mb = 100, 56, 18 * count + 86, 28 * count + 26
        aw, ah = w - ml - mr, h - mt - mb
        if aw < 100 or ah < 60:
            return
        drift_max = max([s["drift"] for s in states if s["flyable"]] + [0.5 * d["target"]])
        z_max = max([s["height"] for s in states] + [d["target"]]) * 1.06
        scale = min(aw / (drift_max * 1.18), ah / z_max)
        zoom = 1.0
        if z_max * scale < 0.45 * ah:
            zoom = min(3.0, 0.45 * ah / (z_max * scale))
        sz = scale * zoom
        y0 = mt + ah

        def X(x):
            return ml + x * scale

        def Y(z):
            return y0 - z * sz

        step = _nice_step(h and (ah / sz), 4)
        z = step
        while z * sz < ah + mt - 20:
            _dashed(p, ml - 6, Y(z), w - mr, Y(z), t["grid"])
            _text(p, w - mr + 4, Y(z), f"{z:g} m", t["muted"])
            z += step
        p.fillRect(QRectF(0, y0, w, 7), _color(t["ground"]))
        p.setPen(QPen(_color(t["ground"]), 1))
        for x in range(0, w, 9):
            p.drawLine(x, int(y0 + 7), x - 6, int(y0 + 13))
        # 风箭头（逐高度，长度 ∝ 风速）
        fns = [(fn, t[color]) for fn, color in d.get("wind_fns", [])]
        vmax = max([fn(d["target"]) for fn, _ in fns] + [0.1])
        _text(p, 8, y0 - d["target"] * sz - 16, "来风", t["muted"])
        for fraction in (0.25, 0.5, 0.75, 1.0):
            zz = d["target"] * fraction
            for index, (fn, color) in enumerate(fns):
                length = 68 * fn(zz) / vmax
                yy = Y(zz) + index * 5
                _arrow(p, ml - 14 - length, yy, ml - 14, yy, color, 1.6, 6)
        anchor = QPolygonF([QPointF(X(0), y0), QPointF(X(0) - 7, y0 + 10), QPointF(X(0) + 7, y0 + 10)])
        p.setBrush(_color(t["fg"]))
        p.setPen(Qt.NoPen)
        p.drawPolygon(anchor)
        p.setBrush(Qt.NoBrush)
        _text(p, X(0) - 10, y0 + 18, "锚点", t["muted"], "r")

        force_max = max([max(s["drag"], s["lift"]) for s in states] + [1e-9])
        arc_label_x = X(0) + 26 + 16 * count + 12

        def _draw_ground_drag(start_x, end_x, end_y, drag_col, label_text, label_y_offset=0, dashed_lift=True):
            """绘制真实贴地拖行形态：锚点起一段沿地面高亮拖行 + 贴地相切平滑抬升。"""
            span = max(end_x - start_x, 36.0)
            lift_x = start_x + span * 0.36
            ground_line_y = y0 - 2.0
            # 1) 底部贴地拖行高亮段（粗橙/红实线 + 地面警示垫色）
            p.setPen(QPen(_color(drag_col, 90), 7.0, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(start_x, ground_line_y), QPointF(lift_x, ground_line_y))
            p.setPen(QPen(_color(drag_col), 2.6, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(start_x, ground_line_y), QPointF(lift_x, ground_line_y))
            # 离地点小圆点
            p.setBrush(_color(drag_col))
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(lift_x, ground_line_y), 3.2, 3.2)
            # 2) 离地后与地面相切的平滑弧线抬升至浮空器
            curve = QPainterPath()
            curve.moveTo(lift_x, ground_line_y)
            ctrl_x = lift_x + (end_x - lift_x) * 0.55
            curve.quadTo(ctrl_x, ground_line_y, end_x, end_y)
            pen_style = Qt.DashLine if dashed_lift else Qt.SolidLine
            p.setPen(QPen(_color(drag_col), 2.0, pen_style))
            p.setBrush(Qt.NoBrush)
            p.drawPath(curve)
            # 3) 拖地警示标签（锚点右侧左对齐 + 浅色底衬，避免越界或压线）
            lx = start_x + 12
            ly = ground_line_y - 14 - label_y_offset
            fm_lbl = QFontMetricsF(p.font())
            tw = fm_lbl.horizontalAdvance(label_text) + 10
            p.fillRect(QRectF(lx - 4, ly - 8, tw, 16), _color(t["bg"], 225))
            _text(p, lx, ly, label_text, drag_col, "l")

        total_drag_labels = sum(1 for s in states if (not s["flyable"]) or (not s.get("peak_flyable", True)))
        gust_drag_drawn = 0
        for index in reversed(range(count)):
            s = states[index]
            color = t[s["color"]]
            path = s.get("path")
            if s["flyable"] and path:
                top_x = s["drift"]
                polyline = QPolygonF([QPointF(X(top_x - dist), Y(zz)) for dist, zz in path])
                p.setPen(QPen(_color(color), 2.4))
                p.setBrush(Qt.NoBrush)
                p.drawPolyline(polyline)
                # 平均风悬空但阵风下底部拖地：叠加橙/红贴地拖行示意线
                if not s.get("peak_flyable", True):
                    gx = min(X(top_x) + 14, w - mr - 16)
                    gy = min(Y(s["height"]) + max((y0 - Y(s["height"])) * 0.14, 10.0), y0 - 14)
                    drag_col = t["warn"] if s["color"] == "work" else t["surv"]
                    _draw_ground_drag(X(0), gx, gy, drag_col,
                                      f"⚠ {s['name']}阵风下底部拖地",
                                      label_y_offset=18 * gust_drag_drawn, dashed_lift=True)
                    gust_drag_drawn += 1
            else:
                top_x = max(0.45 * drift_max, (w - ml - mr) / max(scale, 1e-9) * (0.42 + 0.08 * index))
                _draw_ground_drag(X(0), X(top_x), Y(s["height"]), color,
                                  f"⚠ {s['name']}缆绳底部拖地（浮力不足）",
                                  label_y_offset=18 * gust_drag_drawn, dashed_lift=True)
                gust_drag_drawn += 1
            cx, cy = X(top_x), Y(s["height"])
            hw, hh = d.get("balloon", (3.0, 3.0))
            rx, ry = min(max(hw * scale, 8), 30), min(max(hh * sz, 8), 30)
            p.setPen(QPen(_color(color), 1.6))
            p.setBrush(_color(color, 70))
            p.drawEllipse(QPointF(cx, cy), rx, ry)
            p.setBrush(Qt.NoBrush)
            _dashed(p, cx, cy + ry, cx, y0, color)
            label = f"H = {s['height']:.0f} m"
            _text(p, cx + 6, (cy + y0) / 2 - 8 + 16 * index, label, color)
            if s["flyable"]:
                yy = y0 + 30 + 24 * index
                _dim(p, X(0), yy, cx, yy, f"漂移 {s['drift']:.0f} m", color, above=False)
                radius = 26 + 16 * index
                p.setPen(QPen(_color(color), 1.4))
                p.drawArc(QRectF(X(0) - radius, y0 - radius, 2 * radius, 2 * radius), 0, int(s["angle"] * 16))
                ang_txt = f"{s['name']}锚点角 {s['angle']:.1f}°"
                ang_y = y0 - 16 - 18 * (count - 1 - index) - 18 * total_drag_labels
                fm_ang = QFontMetricsF(p.font())
                aw_txt = fm_ang.horizontalAdvance(ang_txt) + 8
                p.fillRect(QRectF(arc_label_x - 3, ang_y - 8, aw_txt, 16), _color(t["bg"], 220))
                _text(p, arc_label_x, ang_y, ang_txt, color)
            drag_len = 52 * s["drag"] / force_max
            lift_len = 52 * s["lift"] / force_max
            _arrow(p, cx + rx, cy, cx + rx + max(drag_len, 4), cy, color, 2.0)
            _arrow(p, cx, cy - ry, cx, cy - ry - max(lift_len, 4), color, 2.0)
            if index == 0:
                _text(p, cx + rx + 4, cy - 11, f"风阻 {s['drag']:.0f} kgf", color)
                _text(p, cx + 8, cy - ry - max(lift_len, 4) - 4, f"净浮力 {s['lift']:.0f} kgf", color)

        metrics = QFontMetricsF(p.font())
        for index, s in enumerate(states):
            yy = 12 + 18 * index
            p.fillRect(QRectF(10, yy - 5, 12, 10), _color(t[s["color"]]))
            head = f"{s['name']}  离地10 m {s['speed10']:.1f} m/s（{beaufort_text(s['speed10'])}）"
            if s["flyable"]:
                parts = [head, f"浮空器 {s['height']:.0f} m{'（被压低）' if s['blown_down'] else ''}", f"缆长 {s['cable_length']:.0f} m",
                         f"漂移 {s['drift']:.0f} m", f"锚点角 {s['angle']:.1f}°",
                         f"风阻 {s['drag']:.0f} / 净浮力 {s['lift']:.0f} kgf", f"顶端拉力 {s['tension']:.0f} kgf"]
                if not s.get("peak_flyable", True):
                    parts.insert(1, "⚠ 阵风下底部拖地")
                # 放不下时从末尾整段舍去，避免字段被截断
                while len(parts) > 2 and metrics.horizontalAdvance("｜".join(parts)) > w - 40:
                    parts.pop()
                info = "｜".join(parts)
            else:
                info = f"{head}｜⚠ 缆绳底部拖地：浮力不足以将缆绳悬空"
            _text(p, 28, yy, metrics.elidedText(info, Qt.ElideRight, w - 40), t["fg"])
        note = "浮空器符号不按比例；"
        note += f"纵向放大 {zoom:.1f} 倍（角度以数值为准）" if zoom > 1.05 else "横纵比例一致"
        _text(p, w - 8, h - 10, note, t["muted"], "r")


# ---------------------------------------------------------------- 2. 外形示意
class ShapeCanvas(Canvas):
    def draw(self, p, t, w, h):
        if self.data["kind"] == "sphere":
            self._sphere(p, t, w, h)
        else:
            self._airship(p, t, w, h)

    @staticmethod
    def _info(p, t, x, y, items):
        for label, value in items:
            _text(p, x, y, label, t["muted"])
            _text(p, x + 118, y, value, t["fg"], bold=True)
            y += 20

    def _sphere(self, p, t, w, h):
        d = self.data
        a, b, aux_h = d["a"], d["b"], d["aux_h"]
        cx, cy = w * 0.32, h * 0.5 - 6
        s = min((w * 0.58 - 70) / (2 * b), (h - 110) / (2 * a))

        def X(x):
            return cx + x * s

        def Y(z):
            return cy - z * s

        body = QPainterPath()
        body.addEllipse(QRectF(X(-b), Y(a), 2 * b * s, 2 * a * s))
        p.save()
        p.setClipPath(body)
        p.fillRect(QRectF(0, 0, w, h), _color(t["gas"], 150))
        if aux_h > 0:
            seam_h = d.get("aux_seam_h") or (aux_h * 0.68)
            crown_h = d.get("aux_crown_h") or min(seam_h * 2.0, 2.0 * a * 0.92)
            edge_z = -a + seam_h
            crown_z = -a + crown_h
            xr_s = b * math.sqrt(max(1.0 - (edge_z / max(a, 1e-9)) ** 2, 0.0))
            arch = QPainterPath()
            arch.moveTo(X(-xr_s), Y(edge_z))
            n_arc = 40
            for i in range(1, n_arc + 1):
                u = i / n_arc
                xx = -xr_s + 2.0 * xr_s * u
                zz = edge_z + (crown_z - edge_z) * math.sin(math.pi * u)
                arch.lineTo(X(xx), Y(zz))
            arch_fill = QPainterPath(arch)
            arch_fill.lineTo(X(b * 1.05), Y(-a * 1.1))
            arch_fill.lineTo(X(-b * 1.05), Y(-a * 1.1))
            arch_fill.closeSubpath()
            p.fillPath(arch_fill, _color(t["air"], 190))
            p.setPen(QPen(_color(t["fg"], 170), 1.5, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawPath(arch)
        # 开片经线
        divide = max(int(d.get("divide", 0)), 0)
        p.setPen(QPen(_color(t["fg"], 70), 0.8))
        for k in range(1, divide // 2 + 1):
            p.drawEllipse(QPointF(cx, cy), b * abs(math.cos(2 * math.pi * k / divide)) * s, a * s)
        p.restore()
        p.setPen(QPen(_color(t["fg"]), 2))
        p.setBrush(Qt.NoBrush)
        p.drawPath(body)
        _text(p, cx, Y(a / 3), "氦气（主气囊）", t["fg"], "c", bold=True)
        if aux_h > 0:
            _text(p, cx, Y(-a + aux_h / 2), "副气囊（空气）", t["fg"], "c", bold=True)
        _dim(p, X(-b), Y(-a) + 24, X(b), Y(-a) + 24, f"D = {2 * b:.2f} m", t["work"], above=False)
        _dim(p, X(b) + 30, Y(a), X(b) + 30, Y(-a), "", t["work"])
        _text(p, X(b) + 38, cy, f"高 {2 * a:.2f} m", t["work"])
        if aux_h > 0:
            _dim(p, X(-b) - 30, Y(-a + aux_h), X(-b) - 30, Y(-a), "", t["warn"])
            _text(p, X(-b) - 36, Y(-a + aux_h / 2), f"副气囊高 {aux_h:.2f} m", t["warn"], "r")
        _arrow(p, X(-b) - 80, Y(a) + 14, X(-b) - 30, Y(a) + 14, t["muted"], 1.6, 7)
        _text(p, X(-b) - 80, Y(a) - 2, "来风", t["muted"])
        self._info(p, t, w * 0.64, 40, d["info"])

    def _airship(self, p, t, w, h):
        d = self.data
        a1, a2, b, aux_h = d["a1"], d["a2"], d["b"], d["aux_h"]
        length = a1 + a2
        span, chord, count = d["span"], d["chord"], int(d["fin_count"])
        zone = w * 0.60
        s = min((zone - 90) / (length + 0.1 * length), (h - 150) / (2 * (b + span)))
        cx, cy = 62 + a1 * s, h * 0.5 - 12

        def X(x):
            return cx + x * s

        def Y(z):
            return cy - z * s

        hull_pts = d.get("hull_pts")
        if hull_pts:
            def prof(x):
                # 线性插值真实线型母线
                if x <= hull_pts[0][0]:
                    return hull_pts[0][1]
                if x >= hull_pts[-1][0]:
                    return hull_pts[-1][1]
                pos = (x + a1) / max(length, 1e-9) * (len(hull_pts) - 1)
                idx = min(int(pos), len(hull_pts) - 2)
                frac = pos - idx
                return hull_pts[idx][1] * (1.0 - frac) + hull_pts[idx + 1][1] * frac
            samples = [pt[0] for pt in hull_pts]
        else:
            def prof(x):
                a = a1 if x < 0 else a2
                return b * math.sqrt(max(1 - (x / a) ** 2, 0.0))
            samples = [(-a1 + length * i / 160) for i in range(161)]
        hull = QPainterPath()
        hull.moveTo(X(samples[0]), Y(0))
        for x in samples:
            hull.lineTo(X(x), Y(prof(x)))
        for x in reversed(samples):
            hull.lineTo(X(x), Y(-prof(x)))
        hull.closeSubpath()

        # 尾翼（侧视）：按真实根弦、梢弦、后掠角、翼展与布置方式绘制
        is_x_layout = "X" in d.get("layout", "") and count == 4
        is_y_layout = ("Y" in d.get("layout", "") or "120" in d.get("layout", "")) and count == 3
        if span > 0 and chord > 0 and count >= 2:
            xt = a2
            rc = d.get("root_chord", chord * 1.33)
            tc = d.get("tip_chord", chord * 0.67)
            sw_deg = d.get("sweep_deg", 25.0)
            rr = xt - 0.12 * chord
            rf = rr - rc
            tf = rf + span * math.tan(math.radians(sw_deg))
            tr = tf + tc
            root_mid = prof(max(-a1 * 0.9, 0.5 * (rf + rr)))
            proj = 0.7071 if is_x_layout else 1.0
            for sign, factor, alpha in ((1, proj, 190), (-1, 0.5 if count == 3 else proj, 120 if count == 3 else 190)):
                tip_y = sign * (root_mid + span * factor)
                poly = QPolygonF([QPointF(X(rf), Y(sign * prof(rf))), QPointF(X(tf), Y(tip_y)),
                                  QPointF(X(tr), Y(tip_y)), QPointF(X(rr), Y(sign * prof(rr)))])
                p.setBrush(_color(t["fin"], alpha))
                p.setPen(QPen(_color(t["fg"]), 1.4))
                p.drawPolygon(poly)
        p.save()
        p.setClipPath(hull)
        p.fillRect(QRectF(0, 0, w, h), _color(t["gas"], 150))
        if aux_h > 0:
            is_dual = ("双" in str(d.get("ballonet_layout", ""))) or (d.get("ballonet_layout") == "dual")
            crown_z = min(-b + (d.get("aux_crown_h") or aux_h * 1.15), b * 0.55)
            lobes = [(-a1 + 0.14 * length, -a1 + 0.45 * length), (-a1 + 0.53 * length, -a1 + 0.84 * length)] if is_dual else [(-a1 + 0.16 * length, -a1 + 0.72 * length)]
            for x_left, x_right in lobes:
                arch = QPainterPath()
                arch.moveTo(X(x_left), Y(-prof(x_left)))
                n_arc = 36
                for i in range(1, n_arc + 1):
                    u = i / n_arc
                    xx = x_left + (x_right - x_left) * u
                    hull_bot = -prof(xx)
                    dome = math.sin(math.pi * u) ** 0.85
                    zz = min(hull_bot + (crown_z - hull_bot) * dome, prof(xx) * 0.88)
                    arch.lineTo(X(xx), Y(zz))
                arch_fill = QPainterPath(arch)
                arch_fill.lineTo(X(x_right), Y(-b * 1.2))
                arch_fill.lineTo(X(x_left), Y(-b * 1.2))
                arch_fill.closeSubpath()
                p.fillPath(arch_fill, _color(t["air"], 190))
                p.setPen(QPen(_color(t["fg"], 170), 1.5, Qt.DashLine))
                p.setBrush(Qt.NoBrush)
                p.drawPath(arch)
        p.restore()
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(_color(t["fg"]), 2))
        p.drawPath(hull)
        _text(p, X(-0.25 * a1), Y(b / 3), "氦气（主气囊）", t["fg"], "c", bold=True)
        if aux_h > 0:
            _text(p, X(0.05 * (a2 - a1)), Y(-b + min(aux_h * 0.55, b * 0.55)), "副气囊（空气）", t["fg"], "c", bold=True)
        if span > 0:
            airfoil_txt = f" · {d['airfoil']}" if d.get("airfoil") else ""
            layout_tag = "X型" if is_x_layout else ("倒Y型" if is_y_layout else "")
            proj_h = span * (0.7071 if is_x_layout else 1.0)
            tip_top_y = Y(prof(a2 - 0.8 * chord) + proj_h)
            _text(p, X(a2 - 0.7 * chord), tip_top_y - 22,
                  f"{layout_tag}尾翼 {count} 片{airfoil_txt}", t["fg"], "c", bold=True)
            if d.get("root_chord") and d.get("tip_chord"):
                _text(p, X(a2 - 0.7 * chord), tip_top_y - 9,
                      f"根弦 {d['root_chord']:.2f}m / 梢弦 {d['tip_chord']:.2f}m", t["muted"], "c", size=8.2)
        # 尺寸
        yb = Y(-b) + 26
        _dim(p, X(-a1), yb, X(0), yb, f"a1 = {a1:.2f} m", t["muted"], above=False)
        _dim(p, X(0), yb, X(a2), yb, f"a2 = {a2:.2f} m", t["muted"], above=False)
        _dim(p, X(-a1), yb + 22, X(a2), yb + 22, f"L = {length:.2f} m", t["work"], above=False)
        _dashed(p, X(0), Y(b) - 8, X(0), Y(-b) + 6, t["muted"])
        _dim(p, X(0) + 22, Y(b), X(0) + 22, Y(-b), "", t["work"])
        _text(p, X(0) + 28, Y(0.32 * b), f"D = {2 * b:.2f} m", t["work"])
        _arrow(p, X(-a1) - 56, Y(0), X(-a1) - 8, Y(0), t["muted"], 1.6, 7)
        _text(p, X(-a1) - 56, Y(0) - 12, "来风", t["muted"])
        if d.get("x_cb") is not None:
            xcb_rel = d["x_cb"] - a1
            p.setBrush(_color(t["ok"]))
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(X(xcb_rel), Y(0)), 4.0, 4.0)
            _text(p, X(xcb_rel) + 6, Y(0) + 12, "CB", t["ok"], "l", bold=True, size=8.0)
        if d.get("x_tether") is not None:
            xt_rel = d["x_tether"] - a1
            yt_rel = -prof(xt_rel)
            p.setBrush(_color(t["surv"]))
            p.setPen(Qt.NoPen)
            p.drawPolygon(QPolygonF([QPointF(X(xt_rel), Y(yt_rel)), QPointF(X(xt_rel) - 5, Y(yt_rel) + 9), QPointF(X(xt_rel) + 5, Y(yt_rel) + 9)]))
            _text(p, X(xt_rel) + 7, Y(yt_rel) + 11, "系留拉点", t["surv"], "l", size=8.0)
        # 尾视图
        ex, ey = w * 0.70, cy
        radius = b * s
        p.setPen(QPen(_color(t["fg"]), 2))
        p.setBrush(_color(t["gas"], 150))
        p.drawEllipse(QPointF(ex, ey), radius, radius)
        if aux_h > 0:
            p.setBrush(Qt.NoBrush)
        if is_x_layout:
            angles = (45, 135, 225, 315)
        else:
            angles = {2: (90, 270), 3: (90, 210, 330), 4: (90, 0, 180, 270)}.get(count) or tuple(90 + 360 * k / max(count, 1) for k in range(max(count, 1)))
        thick = max(3.0, d["thickness"] * chord * s)
        for angle in angles:
            rad = math.radians(angle)
            x1, y1 = ex + radius * math.cos(rad), ey - radius * math.sin(rad)
            x2, y2 = ex + (radius + span * s) * math.cos(rad), ey - (radius + span * s) * math.sin(rad)
            p.setPen(QPen(_color(t["fin"]), thick, Qt.SolidLine, Qt.FlatCap))
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
            p.setPen(QPen(_color(t["fg"]), 1.2))
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
        _text(p, ex, ey + radius + span * s + 16,
              f"尾视图（{'X型45°' if is_x_layout else ('倒Y型120°' if is_y_layout else '十字型')}）：{count} 片，单片翼展 {span:.2f} m（{span / max(2 * b, 1e-6):.2f}D）",
              t["fg"], "c")
        _text(p, ex, ey + radius + span * s + 34, f"平均弦长 {chord:.2f} m · 后掠 {d.get('sweep_deg', 25.0):g}°", t["muted"], "c")
        self._info(p, t, w * 0.80, 40, d["info"])


# ---------------------------------------------------------------- 3. 风廓线
class WindCanvas(Canvas):
    def draw(self, p, t, w, h):
        d = self.data
        ml, mr, mt, mb = 60, 24, 34, 44
        aw, ah = w - ml - mr, h - mt - mb
        z_max = d["z_max"]
        gust_curves = d.get("gust_curves") or []
        all_fns = [fn for _, _, fn, _ in d["curves"]] + [gfn for _, gfn in gust_curves]
        v_max = max(max(fn(z_max), fn(min(d.get("zg") or z_max, z_max)), fn(10.0)) for fn in all_fns) * 1.12
        v_max = max(v_max, 5.0)

        def X(v):
            return ml + v / v_max * aw

        def Y(z):
            return mt + ah - z / z_max * ah

        # 风级色带（风级按离地 10 m 定义）
        lower = 0.0
        for level, upper in enumerate(BEAUFORT_UPPER + [999.0]):
            if lower >= v_max:
                break
            hi = min(upper, v_max)
            if level % 2 == 0:
                p.fillRect(QRectF(X(lower), mt, X(hi) - X(lower), ah), _color(t["band"]))
            if X(hi) - X(lower) > 14:
                _text(p, (X(lower) + X(hi)) / 2, mt - 12, f"{level}", t["muted"], "c")
            lower = upper
        _text(p, ml - 4, mt - 12, "风级", t["muted"], "r")
        step_v, step_z = _nice_step(v_max, 6), _nice_step(z_max, 5)
        v = 0.0
        while v <= v_max + 1e-9:
            _dashed(p, X(v), mt, X(v), mt + ah, t["grid"], 0.8)
            _text(p, X(v), mt + ah + 14, f"{v:g}", t["muted"], "c")
            v += step_v
        z = 0.0
        while z <= z_max + 1e-9:
            _dashed(p, ml, Y(z), ml + aw, Y(z), t["grid"], 0.8)
            _text(p, ml - 6, Y(z), f"{z:g}", t["muted"], "r")
            z += step_z
        p.setPen(QPen(_color(t["fg"]), 1.4))
        p.drawLine(QPointF(ml, mt), QPointF(ml, mt + ah))
        p.drawLine(QPointF(ml, mt + ah), QPointF(ml + aw, mt + ah))
        axis_label = ("实线：平均风速 m/s ｜ 虚线：阵风峰值等效风速 m/s（上方为蒲福风级）"
                      if gust_curves else "平均风速 m/s（上方数字为蒲福风级，按离地 10 m 风速定义）")
        _text(p, ml + aw / 2, h - 12, axis_label, t["muted"], "c")
        p.save()
        p.translate(14, mt + ah / 2)
        p.rotate(-90)
        _text(p, 0, 0, "离地高度 m", t["muted"], "c")
        p.restore()
        # 10 m 基准线、梯度风高度线与目标高度线
        _dashed(p, ml, Y(10), ml + aw, Y(10), t["muted"], 1.0)
        _text(p, ml + aw - 4, Y(10) - 9, "10 m 风级基准高度", t["muted"], "r")
        zg = d.get("zg")
        if zg and 0 < zg < z_max * 0.96:
            shear = d.get("upper_shear") or 0.0
            _dashed(p, ml, Y(zg), ml + aw, Y(zg), t["warn"], 1.1)
            zg_note = (f"梯度风高度 {zg:.0f} m（以上按高空风切变 {shear:+.1f} m/s/km 变化）"
                       if abs(shear) > 1e-9 else f"梯度风高度 {zg:.0f} m（以上平均风速恒定，阵风随湍流衰减）")
            _text(p, ml + 6, Y(zg) - 9, zg_note, t["warn"], "l")
        _dashed(p, ml, Y(d["target"]), ml + aw, Y(d["target"]), t["muted"], 1.2)
        _text(p, ml + aw - 4, Y(d["target"]) - 9, f"目标高度 {d['target']:.0f} m", t["muted"], "r")

        # 阵风峰值风速虚线与阴影带
        gust_map = dict(gust_curves)
        for index, (name, color, fn, _) in enumerate(d["curves"]):
            gfn = gust_map.get(color)
            if gfn is None:
                continue
            mean_pts = [QPointF(X(fn(z_max * i / 80)), Y(z_max * i / 80)) for i in range(81)]
            gust_pts = [QPointF(X(gfn(z_max * i / 80)), Y(z_max * i / 80)) for i in range(81)]
            band = QPolygonF(mean_pts + list(reversed(gust_pts)))
            p.setBrush(_color(t[color], 26))
            p.setPen(Qt.NoPen)
            p.drawPolygon(band)
            p.save()
            pen = QPen(_color(t[color], 185), 1.6, Qt.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawPolyline(QPolygonF(gust_pts))
            p.restore()
            _text(p, X(gfn(z_max)) - 6, mt + 10 + 16 * index, f"{name}(阵风)", t[color], "r")

        for index, (name, color, fn, marks) in enumerate(d["curves"]):
            pts = [QPointF(X(fn(z_max * i / 80)), Y(z_max * i / 80)) for i in range(81)]
            p.setPen(QPen(_color(t[color]), 2.4))
            p.setBrush(Qt.NoBrush)
            p.drawPolyline(QPolygonF(pts))
            _text(p, X(fn(z_max)) - 6, mt + 10 + 16 * index, name, t[color], "r", bold=True)
            for z, label in marks:
                v = fn(z)
                txt = label.format(v=v, level=beaufort_level(v))
                tw = QFontMetricsF(p.font()).horizontalAdvance(txt)
                p.setBrush(_color(t[color]))
                p.setPen(QPen(_color(t["bg"]), 1.2))
                p.drawEllipse(QPointF(X(v), Y(z)), 4.5, 4.5)
                if z <= 0.08 * z_max:
                    # 近地面点标签统一放在上方，避免压到 x 轴刻度
                    if index == 0 or X(v) + 8 + tw > w - mr:
                        _text(p, X(v) - 8, Y(z) - 12, txt, t[color], "r")
                    else:
                        _text(p, X(v) + 8, Y(z) - 12, txt, t[color], "l")
                else:
                    dy = -11 if index == 0 else 12
                    if index == 0 or X(v) + 8 + tw > w - mr:
                        _text(p, X(v) - 8, Y(z) + dy, txt, t[color], "r")
                    else:
                        _text(p, X(v) + 8, Y(z) + dy, txt, t[color], "l")


# ---------------------------------------------------------------- 4. 浮力与重量
class BudgetCanvas(Canvas):
    def draw(self, p, t, w, h):
        items = self.data["items"]
        ml, mr, mt, mb = 56, 24, 30, 66
        aw, ah = w - ml - mr, h - mt - mb
        level, bars = 0.0, []
        for label, value, kind in items:
            if kind == "total":
                bars.append((label, 0.0, value, kind, value))
                level = value
            elif kind == "loss":
                bars.append((label, level - value, level, kind, -value))
                level -= value
            elif kind == "gain":
                bars.append((label, level, level + value, kind, value))
                level += value
        lo = min([0.0] + [min(b[1], b[2]) for b in bars])
        hi = max([1.0] + [max(b[1], b[2]) for b in bars])
        pad = (hi - lo) * 0.1
        lo, hi = lo - (pad if lo < 0 else 0), hi + pad

        def Y(value):
            return mt + ah - (value - lo) / (hi - lo) * ah

        step = _nice_step(hi - lo, 6)
        v = math.ceil(lo / step) * step
        while v <= hi:
            _dashed(p, ml, Y(v), ml + aw, Y(v), t["grid"], 0.8)
            _text(p, ml - 6, Y(v), f"{v:g}", t["muted"], "r")
            v += step
        _text(p, 8, mt - 14, "kgf", t["muted"])
        slot = aw / max(len(bars), 1)
        bar_w = min(slot * 0.62, 64)
        metrics = QFontMetricsF(p.font())
        stagger = slot < max(metrics.horizontalAdvance(bar[0]) for bar in bars) + 6 if bars else False
        prev_top = None
        for index, (label, b0, b1, kind, signed) in enumerate(bars):
            x = ml + slot * index + (slot - bar_w) / 2
            low, high = min(b0, b1), max(b0, b1)
            if kind == "total":
                color = t["bad"] if signed < 0 else t["work"]
            else:
                color = t["ok"] if kind == "gain" else t["warn"]
            if prev_top is not None:
                _dashed(p, x - (slot - bar_w), Y(prev_top), x, Y(prev_top), t["muted"], 0.9)
            p.setPen(QPen(_color(color), 1.2))
            p.setBrush(_color(color, 190))
            p.drawRect(QRectF(x, Y(high), bar_w, max(Y(low) - Y(high), 1.5)))
            prev_top = b0 if kind == "loss" else b1
            value_text = f"{signed:+.1f}" if kind in ("loss", "gain") else f"{signed:.1f}"
            _text(p, x + bar_w / 2, Y(high) - 10, value_text, t["fg"], "c", bold=kind == "total")
            _text(p, x + bar_w / 2, mt + ah + 16 + (16 if stagger and index % 2 else 0), label, t["fg"], "c")
        p.setPen(QPen(_color(t["fg"]), 1.4))
        p.drawLine(QPointF(ml, Y(0)), QPointF(ml + aw, Y(0)))
        _text(p, w - 8, h - 10, "毛浮力 = 场地总浮升力 + 充盈度/充装温度/排气/逸出修正；其后重量项逐项扣除，缆绳重取工作风下缆绳平衡时的缆长", t["muted"], "r")


# ---------------------------------------------------------------- 4b. 氦气与副气囊体积
class VolumeCanvas(Canvas):
    """各工况下囊体总容积（不变）被氦气与副气囊空气分割的情况；氦气低于虚线说明副气囊容纳不下。"""

    def draw(self, p, t, w, h):
        d = self.data
        states, volume, capacity = d["states"], d["volume"], d["capacity"]
        ml, mr, mt, mb = 60, 24, 36, 62
        aw, ah = w - ml - mr, h - mt - mb

        def Y(v):
            return mt + ah - v / volume * ah

        step = _nice_step(volume, 5)
        v = 0.0
        while v <= volume + 1e-9:
            _dashed(p, ml, Y(v), ml + aw, Y(v), t["grid"], 0.8)
            _text(p, ml - 6, Y(v), f"{v:g}", t["muted"], "r")
            v += step
        _text(p, 8, mt - 16, "m³", t["muted"])
        slot = aw / max(len(states), 1)
        bar_w = min(slot * 0.56, 90)
        metrics = QFontMetricsF(p.font())
        stagger = slot < max(metrics.horizontalAdvance(s["label"]) for s in states) + 6
        for index, s in enumerate(states):
            x = ml + slot * index + (slot - bar_w) / 2
            he_top = Y(s["helium"])
            p.setPen(QPen(_color(t["fg"], 160), 1.0))
            p.setBrush(_color(t["gas"], 200))
            p.drawRect(QRectF(x, he_top, bar_w, Y(0) - he_top))
            p.setBrush(_color(t["air"], 200))
            p.drawRect(QRectF(x, Y(volume), bar_w, he_top - Y(volume)))
            if not s["fits"]:
                p.setPen(QPen(_color(t["bad"]), 2.4))
                p.setBrush(Qt.NoBrush)
                p.drawRect(QRectF(x, Y(volume), bar_w, Y(0) - Y(volume)))
            cx = x + bar_w / 2
            if Y(0) - he_top > 34:
                _text(p, cx, (he_top + Y(0)) / 2 - 8, f"氦气 {s['helium']:.1f}", t["fg"], "c")
                _text(p, cx, (he_top + Y(0)) / 2 + 8, f"充盈度 {s['fill']:.3f}", t["fg"], "c", bold=True)
            if he_top - Y(volume) > 18:
                _text(p, cx, (he_top + Y(volume)) / 2, f"空气 {s['air']:.1f}", t["fg"], "c")
            elif s["air"] > 0:
                _text(p, cx, Y(volume) - 9, f"空气 {s['air']:.1f}", t["fg"], "c")
            _text(p, cx, mt + ah + 16 + (16 if stagger and index % 2 else 0), s["label"], t["fg"], "c")
        low = Y(volume - capacity)
        _dashed(p, ml, low, ml + aw, low, t["warn"], 1.6)
        _text(p, ml + aw - 2, low - 9, f"副气囊容积 {capacity:.1f} m³：氦气体积须不低于此线", t["warn"], "r")
        p.setPen(QPen(_color(t["fg"]), 1.4))
        p.drawLine(QPointF(ml, Y(0)), QPointF(ml + aw, Y(0)))
        _text(p, w - 8, h - 10, f"囊体总容积 {volume:.1f} m³ 不变；红框 = 副气囊容纳不下；绿 = 氦气，蓝 = 副气囊内空气", t["muted"], "r")


# ---------------------------------------------------------------- 5. 选型曲线
def _wrap(text, metrics, width):
    lines, line = [], ""
    for char in text:
        if metrics.horizontalAdvance(line + char) > width and line:
            lines.append(line)
            line = char
        else:
            line += char
    if line:
        lines.append(line)
    return lines


class SweepCanvas(Canvas):
    """选型曲线：顶层结论横幅 + 中层分档体检轴（合并原因防重叠）+ 底层 3 张独立卡片曲线。"""

    def __init__(self):
        super().__init__(540, "点击上方“计算选型曲线”：逐个尺寸完整计算，给出哪些尺寸合格、推荐多大")

    @staticmethod
    def _group_verdict_runs(verdicts, reasons):
        """将相邻相同 (verdict, reason) 合并为 (start_idx, end_idx, verdict, reason) 列表。"""
        runs = []
        for idx, (v, r) in enumerate(zip(verdicts, reasons)):
            label = "全部合格" if v == "ok" else (r or {"fail": "工作风不合格", "survival": "生存风不合格", "still": "静风不合格"}.get(v, "不合格"))
            if runs and runs[-1][2] == v and runs[-1][3] == label:
                s, _, vv, ll = runs[-1]
                runs[-1] = (s, idx, vv, ll)
            else:
                runs.append((idx, idx, v, label))
        return runs

    @staticmethod
    def _interp_at(xs, ys, target_x):
        if target_x is None or len(xs) < 2:
            return None
        for i in range(len(xs) - 1):
            x1, x2 = xs[i], xs[i + 1]
            if x1 <= target_x <= x2:
                y1, y2 = ys[i], ys[i + 1]
                if y1 is None and y2 is None:
                    return None
                if y1 is None:
                    return y2
                if y2 is None:
                    return y1
                u = (target_x - x1) / max(x2 - x1, 1e-9)
                return y1 + (y2 - y1) * u
        return None

    @staticmethod
    def _ok_intervals(xs, verdicts):
        """返回全部合格的连续索引区间 [(i0, i1), ...]。"""
        out = []
        start = None
        for i, v in enumerate(verdicts):
            if v == "ok":
                if start is None:
                    start = i
            elif start is not None:
                out.append((start, i - 1))
                start = None
        if start is not None:
            out.append((start, len(verdicts) - 1))
        return out

    @staticmethod
    def _draw_pill(p, cx, cy, text, bg_color, fg_color="#ffffff", size=7.8, bold=True, pad_x=6, pad_y=2.5, align="c"):
        p.save()
        font = QFont(p.font())
        font.setPointSizeF(size)
        font.setBold(bold)
        p.setFont(font)
        fm = QFontMetricsF(font)
        tw = fm.horizontalAdvance(text)
        th = fm.height()
        rw, rh = tw + pad_x * 2, th + pad_y * 2
        if align == "l":
            rx = cx
        elif align == "r":
            rx = cx - rw
        else:
            rx = cx - rw / 2
        ry = cy - rh / 2
        p.setPen(Qt.NoPen)
        p.setBrush(bg_color)
        p.drawRoundedRect(QRectF(rx, ry, rw, rh), rh / 2, rh / 2)
        p.setPen(_color(fg_color))
        p.drawText(QPointF(rx + pad_x, ry + pad_y + fm.ascent()), text)
        p.restore()
        return rw

    def draw(self, p, t, w, h):
        d = self.data
        xs = d["xs"]
        n = len(xs)
        if n < 2:
            return
        unit = d.get("unit", "m")
        verdicts = d["verdict"]
        reasons = d["reason"]
        matched = d.get("matched_cables")
        has_matched = bool(matched and any(matched))
        cur_x = d["current"]
        rec = d.get("recommended")
        kind = d.get("recommended_kind")
        colors = {"ok": t["ok"], "survival": t["warn"], "still": t["warn"], "fail": t["bad"]}
        pad_x = 12

        # ---------------- 1. 顶部：选型结论横幅卡片 ----------------
        banner_y, banner_h = 8, 56
        banner_rect = QRectF(pad_x, banner_y, w - 2 * pad_x, banner_h)
        status_key = "ok" if kind == "ok" else ("warn" if kind == "work" else "bad")
        status_col = t[status_key]
        p.save()
        p.setPen(QPen(_color(status_col, 110), 1.0))
        p.setBrush(_color(status_col, 20))
        p.drawRoundedRect(banner_rect, 7, 7)
        p.setPen(Qt.NoPen)
        p.setBrush(_color(status_col))
        p.drawRoundedRect(QRectF(pad_x, banner_y, 5, banner_h), 2.5, 2.5)
        p.restore()

        badge_text = {"ok": "✓ 有合格方案", "warn": "△ 仅工作风合格", "bad": "✕ 无合格尺寸"}[status_key]
        bw = self._draw_pill(p, pad_x + 14, banner_y + 18, badge_text, _color(status_col), "#ffffff",
                             size=8.3, bold=True, pad_x=8, pad_y=2.5, align="l")

        ok_intervals = self._ok_intervals(xs, verdicts)
        ok_count = sum(1 for v in verdicts if v == "ok")
        rec_cable = (f" · 配 {matched[rec]['short']}（{matched[rec]['wt']:g} kg/m）"
                     if (has_matched and rec is not None and matched[rec]) else "")
        if kind == "ok" and rec is not None:
            ok_range_txt = "、".join(
                f"{xs[a]:g}~{xs[b]:g}{unit}" if a != b else f"{xs[a]:g}{unit}"
                for a, b in ok_intervals
            )
            headline = f"推荐最小合格尺寸：{xs[rec]:g} {unit}{rec_cable}   |   合格区间：{ok_range_txt}（{ok_count}/{n} 档合格）"
        elif kind == "work" and rec is not None:
            headline = f"工作风合格最小尺寸：{xs[rec]:g} {unit}{rec_cable}（生存风或静风未过，需加强缆绳/减载/收缆）"
        else:
            headline = f"扫描范围 {xs[0]:g}~{xs[-1]:g} {unit} 内无合格尺寸（建议扩大上限、勾选“自动匹配最轻合格缆绳”或减载）"
        _text(p, pad_x + 22 + bw, banner_y + 18, headline, t["fg"], "l", bold=True, size=9.6)

        # 第二行：当前设计状态 + 紧凑图例
        near_i = min(range(n), key=lambda i: abs(xs[i] - cur_x))
        cur_v, cur_r = verdicts[near_i], reasons[near_i]
        cur_state_txt = (
            "全部合格 ✓" if cur_v == "ok" else
            f"仅工作风合格（{cur_r or '生存风/静风未过'}）" if cur_v in ("survival", "still") else
            f"不合格（{cur_r or '工作风未过'}）"
        )
        cur_info = f"当前设计 {cur_x:g} {unit}：{cur_state_txt}"
        if has_matched:
            cur_info += "   ·   各档已自动匹配最轻合格缆绳"
        _text(p, pad_x + 16, banner_y + 41, cur_info, colors[cur_v] if cur_v != "ok" else t["ok"], "l", bold=True, size=8.4)

        if w >= 740:
            legend_items = [
                ("● 合格", t["ok"]), ("● 仅工作风", t["warn"]), ("● 不合格", t["bad"]),
                ("┆ 当前", t["fg"]), ("★ 推荐", t["ok"]),
            ]
            lx = w - pad_x - 10
            for label, col in reversed(legend_items):
                lw = _text(p, lx, banner_y + 41, label, col, "r", bold=(label.startswith("★")), size=8.0)
                lx -= lw + 12

        # ---------------- 2. 中层：候选尺寸分档体检时间轴 ----------------
        strip_y = banner_y + banner_h + 8
        strip_h = 98 if has_matched else 84
        strip_rect = QRectF(pad_x, strip_y, w - 2 * pad_x, strip_h)
        p.save()
        p.setPen(QPen(_color(t["grid"]), 1.0))
        p.setBrush(_color(t["band"]))
        p.drawRoundedRect(strip_rect, 7, 7)
        p.restore()

        ml, mr = pad_x + 68, pad_x + 16
        pw = w - ml - mr
        cell = pw / n
        bar_y, bar_h = strip_y + 26, 24
        _text(p, ml - 8, bar_y + bar_h / 2, d["xlabel"], t["fg"], "r", bold=True, size=8.4)
        _text(p, ml - 8, bar_y + bar_h + 15, "分档结论", t["muted"], "r", size=7.8)
        if has_matched:
            _text(p, ml - 8, bar_y + bar_h + 31, "匹配缆绳", t["muted"], "r", size=7.8)

        # 绘制每个候选尺寸的简洁状态胶囊（绝不在窄格里硬塞长中文）
        wide_cell = cell >= 56
        for i, (x, verdict) in enumerate(zip(xs, verdicts)):
            rx = ml + i * cell + 2
            rw = max(cell - 4, 4)
            rect = QRectF(rx, bar_y, rw, bar_h)
            is_rec = (rec is not None and i == rec)
            p.save()
            p.setBrush(_color(colors[verdict], 220))
            p.setPen(QPen(_color(t["fg"]), 1.8) if is_rec else Qt.NoPen)
            p.drawRoundedRect(rect, 4, 4)
            p.restore()
            sym = {"ok": "✓", "survival": "△", "still": "△", "fail": "✕"}[verdict]
            cell_txt = f"{sym} {x:g}" if wide_cell else f"{x:g}"
            _text(p, rect.center().x(), rect.center().y(), cell_txt, "#ffffff", "c", bold=True,
                  size=8.2 if wide_cell else 7.6)

        # 顶部指针：当前尺寸 & 推荐尺寸（自动避让不重叠）
        markers = []
        if xs[0] <= cur_x <= xs[-1]:
            pos = (cur_x - xs[0]) / max(xs[-1] - xs[0], 1e-9) * (n - 1)
            cx = ml + cell * (pos + 0.5)
            markers.append((cx, f"当前 {cur_x:g}{unit}", t["fg"], "#ffffff" if not _DARK["on"] else "#1f2a30"))
        if rec is not None:
            rx = ml + cell * (rec + 0.5)
            markers.append((rx, f"★ 推荐 {xs[rec]:g}{unit}", t["ok"] if kind == "ok" else t["warn"], "#ffffff"))
        markers.sort(key=lambda m: m[0])
        prev_right = -1e9
        for mx, mtxt, mbg, mfg in markers:
            # 三角小箭头指向色条
            p.save()
            p.setBrush(_color(mbg))
            p.setPen(Qt.NoPen)
            p.drawPolygon(QPolygonF([QPointF(mx, bar_y - 1), QPointF(mx - 4.5, bar_y - 7), QPointF(mx + 4.5, bar_y - 7)]))
            p.restore()
            est_w = len(mtxt) * 7.2 + 14
            tx = max(mx, prev_right + est_w / 2 + 4)
            tx = min(tx, w - mr - est_w / 2)
            rw = self._draw_pill(p, tx, strip_y + 11, mtxt, _color(mbg), mfg, size=7.6, bold=True, pad_x=6, pad_y=1.5)
            prev_right = tx + rw / 2

        # 合并相邻相同原因 -> 绘制区间括号与简明原因文字（彻底消除重叠）
        runs = self._group_verdict_runs(verdicts, reasons)
        run_y = bar_y + bar_h + 15
        for s_idx, e_idx, v, lbl in runs:
            x_left = ml + s_idx * cell + 4
            x_right = ml + (e_idx + 1) * cell - 4
            span_w = x_right - x_left
            mid_x = (x_left + x_right) / 2
            col = colors[v]
            # 区间底线 + 端点小竖线
            p.save()
            p.setPen(QPen(_color(col, 150), 1.2))
            p.drawLine(QPointF(x_left, bar_y + bar_h + 4), QPointF(x_right, bar_y + bar_h + 4))
            p.drawLine(QPointF(x_left, bar_y + bar_h + 1), QPointF(x_left, bar_y + bar_h + 6))
            p.drawLine(QPointF(x_right, bar_y + bar_h + 1), QPointF(x_right, bar_y + bar_h + 6))
            p.restore()
            # 根据区间宽度裁剪文字避免溢出
            fm = QFontMetricsF(p.font())
            disp = lbl
            if fm.horizontalAdvance(disp) > span_w + 18 and span_w < 80:
                disp = {"ok": "合格", "survival": "生存风", "still": "静风", "fail": "不合格"}.get(v, lbl[:4])
            _text(p, mid_x, run_y, disp, col, "c", bold=(v == "ok"), size=7.9)

        # 自动匹配缆绳：同样按相邻相同型号合并，防止窄格重叠
        if has_matched:
            cable_y = bar_y + bar_h + 31
            c_runs = []
            for idx, m in enumerate(matched):
                short = m["short"] if m else "无合格绳"
                if c_runs and c_runs[-1][2] == short:
                    c_runs[-1] = (c_runs[-1][0], idx, short)
                else:
                    c_runs.append((idx, idx, short))
            for s_idx, e_idx, short in c_runs:
                mid_x = ml + (s_idx + e_idx + 1) * 0.5 * cell
                _text(p, mid_x, cable_y, short, t["muted"], "c", size=7.5)

        # ---------------- 3. 底层：3 张独立卡片曲线 ----------------
        cards_top = strip_y + strip_h + 10
        cards_bottom = h - 10
        cards_h = cards_bottom - cards_top
        if cards_h < 120:
            return
        card_gap = 12
        card_w = (w - 2 * pad_x - 2 * card_gap) / 3.0
        req_w, req_s = d["req_work"], d["req_surv"]
        sf_cap = 4.0 * max(req_w, req_s, 1.0)

        charts = [
            ("① 抗风能力 · 最大允许风速 (m/s)",
             f"越高越好 · 须高过工作风 {d['work_v10']:.1f} m/s",
             [("最大允许风速", "work", d["max_wind"])],
             [(d["work_v10"], "work", f"工作风 {d['work_v10']:.1f}")],
             "warn_below", d["work_v10"], "{:.1f}"),
            ("② 缆绳强度 · 安全系数",
             f"越高越好 · 工作≥{req_w:g} / 生存≥{req_s:g}",
             [("工作风", "work", d["sf_work"]), ("生存风", "surv", d["sf_surv"])],
             [(req_w, "work", f"工作≥{req_w:g}"), (req_s, "surv", f"生存≥{req_s:g}")],
             "warn_below", min(req_w, req_s), "{:.2f}"),
            ("③ 净浮力裕度 · 剩余浮力 (kgf)",
             "须 > 0 防拖地 · 越大抗风越稳",
             [("静净浮力", "ok", d["static_net"]), ("扣缆绳后", "work", d["net"])],
             [(0.0, "bad", "0 拖地红线")],
             "warn_below", 0.0, "{:.0f}"),
        ]

        for idx, (title, sub, series, refs, shade_mode, shade_level, num_fmt) in enumerate(charts):
            cx0 = pad_x + idx * (card_w + card_gap)
            card_rect = QRectF(cx0, cards_top, card_w, cards_h)
            header_h = 38

            # 卡片外框 & 标题底条
            p.save()
            p.setPen(QPen(_color(t["grid"]), 1.0))
            p.setBrush(_color(t["bg"]))
            p.drawRoundedRect(card_rect, 7, 7)
            p.setPen(Qt.NoPen)
            p.setBrush(_color(t["band"]))
            p.drawRoundedRect(QRectF(cx0 + 1, cards_top + 1, card_w - 2, header_h), 6, 6)
            p.setPen(QPen(_color(t["grid"]), 0.8))
            p.drawLine(QPointF(cx0 + 1, cards_top + header_h), QPointF(cx0 + card_w - 1, cards_top + header_h))
            p.restore()

            # 标题、口诀与图例（完全在顶栏内，永不压线）
            _text(p, cx0 + 10, cards_top + 13, title, t["fg"], "l", bold=True, size=9.0)
            _text(p, cx0 + 10, cards_top + 28, sub, t["muted"], "l", size=7.6)
            if len(series) > 1:
                leg_x = cx0 + card_w - 8
                for name, col_key, _ in reversed(series):
                    lw = _text(p, leg_x, cards_top + 28, f"━ {name}", t[col_key], "r", bold=True, size=7.5)
                    leg_x -= lw + 8

            # 绘图区坐标
            px0 = cx0 + 44
            px1 = cx0 + card_w - 12
            py0 = cards_top + header_h + 14
            py1 = cards_bottom - 30
            pw_c = max(px1 - px0, 20)
            ph_c = max(py1 - py0, 40)

            values = [v for _, _, ys in series for v in ys if v is not None]
            ref_values = [r[0] for r in refs]
            if not values and idx == 1:
                _text(p, px0 + pw_c / 2, py0 + ph_c / 2, "未输入缆绳破断力，无法计算安全系数", t["muted"], "c", size=8.4)
                continue
            y_lo = min(values + ref_values + [0.0])
            y_hi = max(values + ref_values + [1e-9])
            if idx == 1:
                y_hi = min(y_hi, sf_cap)
            pad_y = (y_hi - y_lo) * 0.14 or 1.0
            y_hi += pad_y
            y_lo = y_lo - pad_y * 0.6 if y_lo < 0 else 0.0

            def X(x):
                return px0 + (x - xs[0]) / max(xs[-1] - xs[0], 1e-9) * pw_c

            def Y(v):
                clamped = min(max(v, y_lo), y_hi)
                return py0 + ph_c - (clamped - y_lo) / max(y_hi - y_lo, 1e-9) * ph_c

            # 绘图区底色
            p.fillRect(QRectF(px0, py0, pw_c, ph_c), _color(t["band"], 130))

            # 1) 合格尺寸区间竖向绿带（直接与顶部同步，视线无需上下跳动）
            for a, b in ok_intervals:
                gx0 = X(xs[a]) if a == 0 else (X(xs[a]) + X(xs[a - 1])) / 2
                gx1 = X(xs[b]) if b == n - 1 else (X(xs[b]) + X(xs[b + 1])) / 2
                p.fillRect(QRectF(gx0, py0, max(gx1 - gx0, 2), ph_c), _color(t["ok"], 28))

            # 2) 红线以下警戒底色
            if shade_mode == "warn_below" and shade_level is not None and y_lo < shade_level < y_hi:
                sy_line = Y(shade_level)
                p.fillRect(QRectF(px0, sy_line, pw_c, py1 - sy_line), _color(t["bad"], 24))

            # 水平网格线 & Y 轴刻度
            step_y = _nice_step(y_hi - y_lo, 4)
            yv = math.ceil(y_lo / step_y) * step_y
            while yv <= y_hi + 1e-9:
                yy = Y(yv)
                _dashed(p, px0, yy, px1, yy, t["grid"], 0.8)
                _text(p, px0 - 5, yy, f"{yv:g}", t["muted"], "r", size=7.8)
                yv += step_y

            # 垂直网格线 & X 轴刻度
            step_x = _nice_step(xs[-1] - xs[0], 4)
            xv = math.ceil(xs[0] / step_x) * step_x
            while xv <= xs[-1] + 1e-9:
                xx = X(xv)
                _dashed(p, xx, py0, xx, py1, t["grid"], 0.6)
                _text(p, xx, py1 + 11, f"{xv:g}", t["muted"], "c", size=7.8)
                xv += step_x
            _text(p, px0 + pw_c / 2, py1 + 23, d["xlabel"], t["muted"], "c", size=7.8)

            # 水平达标参考虚线（多条参考线标签自动错开）
            used_ref_ys = []
            for value, col_key, label in refs:
                if not (y_lo <= value <= y_hi):
                    continue
                ry = Y(value)
                _dashed(p, px0, ry, px1, ry, t[col_key], 1.4)
                if label:
                    ly = ry - 8
                    if ly < py0 + 8:
                        ly = ry + 9
                    for prev_y in used_ref_ys:
                        if abs(ly - prev_y) < 13:
                            ly = prev_y + (13 if ly >= prev_y else -13)
                    used_ref_ys.append(ly)
                    _text(p, px1 - 2, ly, label, t[col_key], "r", bold=True, size=7.5)

            # 当前尺寸竖虚线 & 推荐尺寸竖实线
            if xs[0] <= cur_x <= xs[-1]:
                _dashed(p, X(cur_x), py0, X(cur_x), py1, t["fg"], 1.2)
            if rec is not None:
                rx_line = X(xs[rec])
                p.save()
                p.setPen(QPen(_color(t["ok"] if kind == "ok" else t["warn"], 190), 1.4, Qt.DashDotLine))
                p.drawLine(QPointF(rx_line, py0), QPointF(rx_line, py1))
                p.restore()
                _text(p, rx_line, py0 - 7, "★", t["ok"] if kind == "ok" else t["warn"], "c", bold=True, size=8.5)

            # 绘制折线（纯洁配色，不再用红绿杂点破坏曲线辨识度）
            for s_idx, (name, col_key, ys) in enumerate(series):
                col = t[col_key]
                pts = [(i, X(x), Y(v), v > y_hi) for i, (x, v) in enumerate(zip(xs, ys)) if v is not None]
                if len(pts) > 1:
                    p.save()
                    p.setPen(QPen(_color(col), 2.2))
                    p.setBrush(Qt.NoBrush)
                    p.drawPolyline(QPolygonF([QPointF(a, b) for _, a, b, _ in pts]))
                    p.restore()
                for i, a, b, clipped in pts:
                    is_rec_pt = (rec is not None and i == rec)
                    p.save()
                    if is_rec_pt:
                        p.setBrush(_color(t["ok"] if kind == "ok" else t["warn"]))
                        p.setPen(QPen(_color("#ffffff"), 1.6))
                        p.drawEllipse(QPointF(a, b), 4.6, 4.6)
                    else:
                        p.setBrush(_color(t["bg"]))
                        p.setPen(QPen(_color(col), 1.6))
                        p.drawEllipse(QPointF(a, b), 3.0, 3.0)
                    p.restore()
                    if clipped:
                        _text(p, a, b - 9, "▲", col, "c", size=7.5)

            # 关键点数值气泡：优先标注主曲线在「当前」与「推荐」处的值，自动防重叠
            main_series = series[0] if idx != 2 else (series[1] if any(v is not None for v in series[1][2]) else series[0])
            _, main_col_key, main_ys = main_series
            callouts = []
            if xs[0] <= cur_x <= xs[-1]:
                cur_val = self._interp_at(xs, main_ys, cur_x)
                if cur_val is not None:
                    callouts.append((X(cur_x), Y(cur_val), f"当前 {num_fmt.format(cur_val)}", t["fg"],
                                     "#ffffff" if not _DARK["on"] else "#1f2a30"))
            if rec is not None and main_ys[rec] is not None:
                rec_val = main_ys[rec]
                if not (xs[0] <= cur_x <= xs[-1] and abs(xs[rec] - cur_x) < 1e-6):
                    callouts.append((X(xs[rec]), Y(rec_val), f"推荐 {num_fmt.format(rec_val)}",
                                     t["ok"] if kind == "ok" else t["warn"], "#ffffff"))

            placed = []
            for bx, by, btxt, bbg, bfg in callouts:
                ty = by - 14 if by - 14 >= py0 + 10 else by + 14
                tx = min(max(bx, px0 + 30), px1 - 30)
                for px_old, py_old in placed:
                    if abs(tx - px_old) < 62 and abs(ty - py_old) < 16:
                        ty = by + 15 if ty < by else by - 15
                placed.append((tx, ty))
                self._draw_pill(p, tx, ty, btxt, _color(bbg, 230), bfg, size=7.3, bold=True, pad_x=5, pad_y=1.5)

            # 坐标轴外框底线与左线
            p.save()
            p.setPen(QPen(_color(t["muted"], 140), 1.0))
            p.drawLine(QPointF(px0, py0), QPointF(px0, py1))
            p.drawLine(QPointF(px0, py1), QPointF(px1, py1))
            p.restore()


# ---------------------------------------------------------------- 6. 风速敏感性（报告与导图用）
class SensitivityCanvas(Canvas):
    """风速敏感性分析（2×3 直观体检图：安全/超限分区 + 关键点数值标注 + 第 6 格一图读懂结论卡）。"""

    def __init__(self, min_height=320):
        super().__init__(min_height)

    @staticmethod
    def _interp(xs, ys, target_x):
        if target_x is None or len(xs) < 2:
            return None
        for i in range(len(xs) - 1):
            x1, x2 = xs[i], xs[i + 1]
            if x1 <= target_x <= x2:
                y1, y2 = ys[i], ys[i + 1]
                if y1 is None and y2 is None:
                    return None
                if y1 is None:
                    return y2
                if y2 is None:
                    return y1
                t = (target_x - x1) / max(x2 - x1, 1e-9)
                return y1 + (y2 - y1) * t
        return None

    @staticmethod
    def _first_bottleneck(rows, req_cable_sf, req_film_sf):
        for r in rows:
            v = r["speed_10"]
            if r.get("tension") is None:
                return f"缆绳拖地无解（>{v:.1f} m/s）"
            if r.get("net_buoyancy") is not None and r["net_buoyancy"] <= 0:
                return f"净浮力不足拖地（{v:.1f} m/s）"
            if r.get("cable_sf") is not None and r["cable_sf"] < req_cable_sf:
                return f"缆绳安全系数率先低于 {req_cable_sf:g}"
            if r.get("film_sf") is not None and r["film_sf"] < req_film_sf:
                return f"膜材安全系数率先低于 {req_film_sf:g}"
            if r.get("angle_deg") is not None and r["angle_deg"] < BOTTOM_ANGLE_WARNING_DEG:
                return f"锚点悬链角低于 {BOTTOM_ANGLE_WARNING_DEG:g}° 预警"
        return "全扫风区间均未触及红线"

    def draw(self, p, t, w, h):
        d = self.data
        rows = d["rows"]
        xs = [r["speed_10"] for r in rows]
        if len(xs) < 2:
            return
        kg = KGF_PER_KN
        work_v = d["work_v10"]
        max_v = d.get("max_v10")
        vlines = [(work_v, "work", f"工作{work_v:.1f}")]
        if max_v is not None and max_v > 0:
            vlines.append((max_v, "bad", f"极限{max_v:.1f}"))

        def column(key, factor=1.0):
            return [None if r[key] is None else r[key] * factor for r in rows]

        req_cable = d["req_cable_sf"]
        req_film = d["req_film_sf"]
        panels = [
            ("① 缆绳拉力 (kgf · 越小越轻松)",
             [("阵风峰值", "surv", column("peak_tension", kg)),
              ("顶端拉力", "work", column("tension", kg)),
              ("锚点拉力", "ok", column("anchor_tension", kg))],
             [], None, None, "{:.0f}", None),
            ("② 安全系数 (须在虚线上方才安全)",
             [("缆绳(阵风)", "work", column("cable_sf")),
              ("膜材", "ok", column("film_sf"))],
             [(req_cable, "work", f"缆绳≥{req_cable:g}"),
              (req_film, "ok", f"膜材≥{req_film:g}")],
             6.0 * max(req_cable, req_film, 1.0), min(req_cable, req_film), "{:.1f}", "bad"),
            ("③ 剩余净浮力 (kgf · >0 防拖地)",
             [("锚点净浮力", "work", column("net_buoyancy"))],
             [(0.0, "bad", "")], None, 0.0, "{:.0f}", "bad"),
            ("④ 下风水平漂移 (m · 偏离距离)",
             [("水平漂移", "work", column("drift"))],
             [], None, None, "{:.0f}m", None),
            ("⑤ 锚点悬链角 (° · 越大越稳)",
             [("锚点角", "work", column("angle_deg"))],
             [(BOTTOM_ANGLE_WARNING_DEG, "warn", f"{BOTTOM_ANGLE_WARNING_DEG:g}° 预警线")],
             None, BOTTOM_ANGLE_WARNING_DEG, "{:.0f}°", "warn"),
        ]
        cols, gap = 3, 12
        cw, ch = (w - gap * (cols + 1)) / cols, (h - gap * 3) / 2
        for index, (title, series, refs, cap, danger_below, fmt, danger_col) in enumerate(panels):
            r, c = divmod(index, cols)
            self._panel(p, t, QRectF(gap + c * (cw + gap), gap + r * (ch + gap), cw, ch),
                        title, xs, series, refs, vlines, cap,
                        max_v=max_v, danger_below=danger_below, danger_col=danger_col, val_fmt=fmt)

        # 第 6 格：一图读懂 · 抗风体检结论卡
        card = QRectF(gap + 2 * (cw + gap), gap + ch + gap + 4, cw, ch - 8)
        p.setPen(QPen(_color(t["grid"]), 1.2))
        p.setBrush(_color(t["band"]))
        p.drawRoundedRect(card, 8, 8)

        x0, y0, inner_w = card.left() + 10, card.top() + 10, card.width() - 20
        _text(p, x0, y0 + 6, "一图读懂 · 抗风体检结论", t["fg"], bold=True, size=9.2)

        safe_now = (max_v is not None and max_v >= work_v - 1e-6)
        status_col = t["ok"] if safe_now else t["bad"]
        banner = QRectF(x0, y0 + 20, inner_w, 28)
        p.setPen(QPen(_color(status_col, 140), 1.0))
        p.setBrush(_color(status_col, 26))
        p.drawRoundedRect(banner, 5, 5)
        work_bf = beaufort_text(work_v).split(" ", 1)[0]
        status_txt = (
            f"✓ 工作风 {work_v:.1f} m/s（{work_bf}）全项安全"
            if safe_now else
            f"✗ 工作风 {work_v:.1f} m/s（{work_bf}）已超安全限值"
        )
        _text(p, banner.left() + 8, banner.center().y(), status_txt, status_col, bold=True, size=8.6)

        metrics = QFontMetricsF(p.font())
        bottleneck = self._first_bottleneck(rows, req_cable, req_film)
        if max_v is not None and max_v > 0:
            max_bf = beaufort_text(max_v).split(" ", 1)[0]
            margin = max_v - work_v
            margin_str = f"余量 +{margin:.1f} m/s" if margin >= 0 else f"超出 {abs(margin):.1f} m/s"
            summary_lines = [
                ("最大可抗风：", f"{max_v:.1f} m/s（{max_bf}，{margin_str}）", status_col),
                ("最先受限项：", bottleneck, t["warn"]),
                ("高空风换算：", f"目标高度风速 ≈ 10m风速 × {d['ratio_target']:.2f}", t["muted"]),
            ]
        else:
            summary_lines = [
                ("最大可抗风：", "当前配置在低风下即有不满足项", t["bad"]),
                ("最先受限项：", bottleneck, t["bad"]),
                ("高空风换算：", f"目标高度风速 ≈ 10m风速 × {d['ratio_target']:.2f}", t["muted"]),
            ]

        yy = banner.bottom() + 14
        for head, body, col in summary_lines:
            hw = _text(p, x0, yy, head, t["fg"], bold=True, size=8.2)
            wrapped = _wrap(body, metrics, max(inner_w - hw - 4, 60))
            for li, line in enumerate(wrapped):
                _text(p, x0 + (hw if li == 0 else 8), yy, line, col, bold=(li == 0 and col != t["muted"]), size=8.2)
                yy += 15
            yy += 2

        # 底部色块图例（绿安全 / 红超限 / 蓝工作风 / 红极限风）
        leg_y = max(yy + 4, card.bottom() - 34)
        legend_items = [
            ("安全风区", t["ok"], 45),
            ("超限红区", t["bad"], 45),
            ("蓝点=工作风", t["work"], 220),
            ("红点=极限风", t["bad"], 220),
        ]
        lx = x0
        for idx, (label, col, alpha) in enumerate(legend_items):
            if idx == 2:
                lx = x0
                leg_y += 16
            p.setPen(Qt.NoPen)
            p.setBrush(_color(col, alpha))
            if alpha > 100:
                p.drawEllipse(QPointF(lx + 4, leg_y), 3.6, 3.6)
            else:
                p.drawRoundedRect(QRectF(lx, leg_y - 4.5, 10, 9), 2, 2)
            tw = _text(p, lx + 14, leg_y, label, t["muted"], size=7.8)
            lx += max(tw + 24, inner_w * 0.48)

    @classmethod
    def _panel(cls, p, t, rect, title, xs, series, refs, vlines, cap,
               max_v=None, danger_below=None, danger_col=None, val_fmt="{:.1f}"):
        ml, mr, mt, mb = 46, 10, 34, 28
        x0, y0 = rect.left() + ml, rect.top() + mt
        pw, ph = rect.width() - ml - mr, rect.height() - mt - mb
        if pw < 40 or ph < 40:
            return
        _text(p, rect.left() + 2, rect.top() + 8, title, t["fg"], bold=True, size=8.4)
        values = [v for _, _, ys in series for v in ys if v is not None] + [v for v, _, _ in refs]
        y_lo = min(values + [0.0])
        y_hi = max(values + [1e-9])
        if cap is not None:
            y_hi = min(y_hi, cap)
        pad = (y_hi - y_lo) * 0.14 or 1.0
        y_hi += pad
        y_lo = y_lo - pad if y_lo < 0 else 0.0
        x_lo, x_hi = xs[0], xs[-1]

        def X(x):
            return x0 + (x - x_lo) / (x_hi - x_lo) * pw

        def Y(v):
            return y0 + ph - (min(max(v, y_lo), y_hi) - y_lo) / (y_hi - y_lo) * ph

        # 1. 背景底色：按最大允许风速划分安全绿区 / 超限红区
        p.fillRect(QRectF(x0, y0, pw, ph), _color(t["band"]))
        if max_v is not None and x_lo < max_v < x_hi:
            xm = X(max_v)
            p.fillRect(QRectF(x0, y0, xm - x0, ph), _color(t["ok"], 20))
            p.fillRect(QRectF(xm, y0, x0 + pw - xm, ph), _color(t["bad"], 22))
        elif max_v is not None and max_v >= x_hi:
            p.fillRect(QRectF(x0, y0, pw, ph), _color(t["ok"], 20))

        # 2. 低于阈值的不达标/预警水平警戒带
        if danger_below is not None and danger_col:
            yd = Y(danger_below)
            if yd < y0 + ph:
                p.fillRect(QRectF(x0, yd, pw, y0 + ph - yd), _color(t[danger_col], 32))

        # 3. 网格与坐标轴刻度
        step = _nice_step(y_hi - y_lo, 4)
        v = math.ceil(y_lo / step) * step
        while v <= y_hi:
            _dashed(p, x0, Y(v), x0 + pw, Y(v), t["grid"], 0.8)
            _text(p, x0 - 4, Y(v), f"{v:g}", t["muted"], "r", size=7.8)
            v += step
        step_x = _nice_step(x_hi - x_lo, 5)
        xv = math.ceil(x_lo / step_x) * step_x
        while xv <= x_hi + 1e-9:
            _text(p, X(xv), y0 + ph + 11, f"{xv:g}", t["muted"], "c", size=7.8)
            xv += step_x
        _text(p, x0 + pw / 2, y0 + ph + 23, "离地 10 m 风速 (m/s)", t["muted"], "c", size=7.8)

        # 4. 竖向参考线（工作风 / 极限风）+ 顶部防重叠小标签
        used_vx = []
        for x, color, label in vlines:
            if x_lo <= x <= x_hi:
                xx = X(x)
                _dashed(p, xx, y0, xx, y0 + ph, t[color], 1.3)
                lx = max(x0 + 22, min(x0 + pw - 22, xx))
                for prev in used_vx:
                    if abs(lx - prev) < 46:
                        lx = min(x0 + pw - 22, prev + 48) if lx >= prev else max(x0 + 22, prev - 48)
                used_vx.append(lx)
                _text(p, lx, y0 - 7, label, t[color], "c", bold=True, size=7.4)

        # 5. 水平要求线 + 带白底防重叠标签
        placed_y = []
        for value, color, label in refs:
            yv = Y(value)
            _dashed(p, x0, yv, x0 + pw, yv, t[color], 1.3)
            if label:
                dy = 9 if any(abs(yv - oy) < 16 for oy in placed_y) else -8
                ty = max(y0 + 8, min(y0 + ph - 8, yv + dy))
                placed_y.append(ty)
                tw = QFontMetricsF(p.font()).horizontalAdvance(label) * 0.88 + 8
                p.fillRect(QRectF(x0 + pw - tw - 2, ty - 6.5, tw, 13), _color(t["bg"], 215))
                _text(p, x0 + pw - 4, ty, label, t[color], "r", bold=True, size=7.4)

        # 6. 曲线本体
        for name, color, ys in series:
            segment = []
            p.setPen(QPen(_color(t[color]), 2.1))
            p.setBrush(Qt.NoBrush)
            for x, value in list(zip(xs, ys)) + [(None, None)]:
                if value is None:
                    if len(segment) > 1:
                        p.drawPolyline(QPolygonF(segment))
                    segment = []
                    continue
                segment.append(QPointF(X(x), Y(value)))

        # 7. 主曲线上工作风 / 极限风交点圆点 + 数值气泡（一眼读数）
        primary_ys = series[0][2]
        dot_boxes = []
        for x, color, _ in vlines:
            if not (x_lo <= x <= x_hi):
                continue
            val = cls._interp(xs, primary_ys, x)
            if val is None:
                continue
            px, py = X(x), Y(val)
            p.setPen(QPen(_color(t["bg"]), 1.6))
            p.setBrush(_color(t[color]))
            p.drawEllipse(QPointF(px, py), 4.2, 4.2)
            lbl = val_fmt.format(val)
            bw = max(24.0, len(lbl) * 6.2 + 8.0)
            bx = max(x0 + 2, min(x0 + pw - bw - 2, px - bw / 2.0))
            by = py - 18.0 if py - 20.0 > y0 else py + 7.0
            for obx, oby in dot_boxes:
                if abs(bx - obx) < bw and abs(by - oby) < 15:
                    by = py + 7.0 if by < py else py - 18.0
            dot_boxes.append((bx, by))
            p.setPen(QPen(_color(t[color], 170), 0.9))
            p.setBrush(_color(t["bg"], 230))
            p.drawRoundedRect(QRectF(bx, by, bw, 13.5), 3, 3)
            _text(p, bx + bw / 2.0, by + 6.8, lbl, t[color], "c", bold=True, size=7.3)

        # 8. 多曲线图例
        if len(series) > 1:
            names = [f"━ {name}" for name, _, _ in series]
            box_w = max(QFontMetricsF(p.font()).horizontalAdvance(text) for text in names) * 0.9 + 10
            p.fillRect(QRectF(x0 + 2, y0 + 2, box_w, 14 * len(names) + 4), _color(t["bg"], 220))
            for line_index, (_, color, _) in enumerate(series):
                _text(p, x0 + 5, y0 + 10 + 14 * line_index, names[line_index], t[color], size=7.5)

        p.setPen(QPen(_color(t["fg"]), 1.2))
        p.drawLine(QPointF(x0, y0), QPointF(x0, y0 + ph))
        p.drawLine(QPointF(x0, y0 + ph), QPointF(x0 + pw, y0 + ph))


def render_png(canvas, width, height, scale=2, font_pt=None):
    """把画布离屏渲染成浅色主题的 PNG 字节（Word 报告用）；scale 为清晰度倍数。"""
    dark = _DARK["on"]
    _DARK["on"] = False
    try:
        if font_pt:
            canvas.font_pt = font_pt
        canvas.setFont(QFont("Microsoft YaHei"))
        canvas.resize(width, height)
        image = QImage(width * scale, height * scale, QImage.Format_ARGB32)
        image.setDevicePixelRatio(scale)
        image.fill(Qt.white)
        canvas.render(image)
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.WriteOnly)
        image.save(buffer, "PNG")
        return bytes(data)
    finally:
        _DARK["on"] = dark


# ---------------------------------------------------------------- 7. 锚泊受力示意
class MooringCanvas(Canvas):
    """锚泊状态受力结构示意：球体绘正视图（赤道圈锚泊拉点 + 下半球系留拉点）+ 俯视图（辐射主绳与迎风张紧/背风松弛）+ 结构与实时传力说明；飞艇绘头锥迎风锚泊侧视图 + 说明。"""

    def draw(self, p, t, w, h):
        d = self.data
        if not d or not d.get("moor"):
            _text(p, w / 2, h / 2, "暂无锚泊校核数据", t["muted"], "c")
            return
        if d["moor"]["mode"] == "sphere":
            self._draw_sphere(p, t, w, h, d)
        else:
            self._draw_airship(p, t, w, h, d)

    def _draw_sphere(self, p, t, w, h, d):
        moor = d["moor"]
        kg = KGF_PER_KN
        pad = 14
        # 三栏布局：左正视图(34%) + 中俯视图(34%) + 右结构与实时传力说明(32%)
        col1_w = max(210.0, (w - pad * 4) * 0.34)
        col2_w = max(210.0, (w - pad * 4) * 0.34)
        x1, x2, x3 = pad, pad * 2 + col1_w, pad * 3 + col1_w + col2_w
        col3_w = max(180.0, w - x3 - pad)

        # ---- 1. 左区：正视受力图（对应工程图纸正视图）----
        _text(p, x1 + col1_w / 2, 16, "正视图：双圈拉点与迎风受力", t["fg"], "c", bold=True, size=10.0)
        cx1 = x1 + col1_w * 0.50
        ground_y = h - 38.0
        r = min(col1_w * 0.25, (ground_y - 78.0) * 0.36)
        ratio = d.get("sphere_ratio", 1.0)
        ry = r * max(0.65, min(ratio, 1.15))
        cy1 = ground_y - ry - max(36.0, r * 0.95)

        # 地面线与地面阴影
        p.fillRect(QRectF(x1, ground_y, col1_w, 12), _color(t["ground"], 65))
        p.setPen(QPen(_color(t["ground"]), 1.8))
        p.drawLine(QPointF(x1, ground_y), QPointF(x1 + col1_w, ground_y))
        _text(p, x1 + col1_w - 4, ground_y + 20, "地面环锚", t["muted"], "r")

        # 球体轮廓 + 经线质感
        p.setPen(QPen(_color(t["fg"]), 1.6))
        p.setBrush(_color(t["gas"], 75))
        p.drawEllipse(QPointF(cx1, cy1), r, ry)
        p.setPen(QPen(_color(t["muted"], 90), 0.8))
        p.setBrush(Qt.NoBrush)
        for frac in (0.35, 0.70):
            p.drawEllipse(QPointF(cx1, cy1), r * frac, ry)

        # 赤道圈（锚泊拉点所在圈）与下半球圈（系留拉点所在圈）
        p.setPen(QPen(_color(t["surv"]), 1.5))
        p.drawLine(QPointF(cx1 - r, cy1), QPointF(cx1 + r, cy1))
        tether_y = cy1 + ry * 0.56
        tether_rx = r * math.sqrt(max(1.0 - 0.56 ** 2, 0.05))
        _dashed(p, cx1 - tether_rx, tether_y, cx1 + tether_rx, tether_y, t["work"], 1.2)

        # 赤道圈锚泊拉点（绿/红点）与下半球系留拉点（蓝点）
        p.setPen(Qt.NoPen)
        p.setBrush(_color(t["surv"]))
        for k in range(-4, 5):
            px = cx1 + r * math.sin(k * math.pi / 9.0)
            p.drawEllipse(QPointF(px, cy1), 2.5, 2.5)
        p.setBrush(_color(t["work"]))
        for k in range(-3, 4):
            px = cx1 + tether_rx * math.sin(k * math.pi / 7.0)
            p.drawEllipse(QPointF(px, tether_y), 2.2, 2.2)

        # 下半球系留绳网与中心旋转连接器（淡虚线示意，标明锚泊时非主承风）
        swivel_y = cy1 + ry + 14.0
        for frac in (-0.82, -0.35, 0.35, 0.82):
            _dashed(p, cx1 + tether_rx * frac, tether_y, cx1, swivel_y, t["work"], 0.9)
        p.setBrush(_color(t["work"]))
        p.drawEllipse(QPointF(cx1, swivel_y), 3.2, 3.2)
        _text(p, cx1, swivel_y + 13, "系留拉点 → 旋转连接器", t["work"], "c", size=8.0)

        # 左侧迎风侧锚泊绳组（张紧实线 + 二级 V 形树枝分叉）
        ang_deg = moor.get("rope_angle_deg", 45.0)
        ang = math.radians(max(15.0, min(ang_deg, 75.0)))
        span_x = (ground_y - cy1) / math.tan(ang)
        left_anchor_x = max(x1 + 10.0, cx1 - r - min(span_x, col1_w * 0.30))
        right_anchor_x = min(x1 + col1_w - 10.0, cx1 + r + min(span_x, col1_w * 0.30))

        # 迎风侧树枝状分叉（2级分叉：4拉点 → 2支绳1 → 1支绳2/主绳 → 地锚）
        p.setPen(QPen(_color(t["surv"]), 2.2))
        j_mid = QPointF((cx1 - r + left_anchor_x) * 0.5 + (cx1 - r - left_anchor_x) * 0.18,
                        cy1 + (ground_y - cy1) * 0.36)
        p.drawLine(j_mid, QPointF(left_anchor_x, ground_y))
        j1 = QPointF((cx1 - r * 0.97 + j_mid.x()) * 0.5, cy1 + (j_mid.y() - cy1) * 0.48)
        j2 = QPointF((cx1 - r * 0.78 + j_mid.x()) * 0.5, cy1 + (j_mid.y() - cy1) * 0.58)
        p.setPen(QPen(_color(t["surv"]), 1.6))
        p.drawLine(j_mid, j1)
        p.drawLine(j_mid, j2)
        p.setPen(QPen(_color(t["surv"]), 1.2))
        for pt_x, jpt in ((-0.99, j1), (-0.88, j1), (-0.78, j2), (-0.64, j2)):
            p.drawLine(QPointF(cx1 + r * pt_x, cy1), jpt)
        # 再画一根侧前迎风主绳增强立体感
        p.setPen(QPen(_color(t["warn"]), 1.5))
        p.drawLine(QPointF(cx1 - r * 0.45, cy1), QPointF(left_anchor_x + (cx1 - left_anchor_x) * 0.34, ground_y))
        p.setBrush(_color(t["surv"]))
        p.drawEllipse(QPointF(left_anchor_x, ground_y), 3.5, 3.5)
        _text(p, left_anchor_x + 2, ground_y - 14, f"θ={ang_deg:g}°", t["surv"], "l", bold=True, size=8.0)
        _text(p, (cx1 - r + left_anchor_x) * 0.5 - 4, (cy1 + ground_y) * 0.5 - 12, "迎风张紧", t["surv"], "r", bold=True, size=8.5)

        # 右侧背风侧锚泊绳（松弛下垂虚线，T=0）
        p.save()
        p.setPen(QPen(_color(t["muted"]), 1.3, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        slack = QPainterPath(QPointF(cx1 + r, cy1))
        slack.quadTo(QPointF((cx1 + r + right_anchor_x) * 0.5, (cy1 + ground_y) * 0.5 + 18.0),
                     QPointF(right_anchor_x, ground_y))
        p.drawPath(slack)
        slack2 = QPainterPath(QPointF(cx1 + r * 0.72, cy1))
        slack2.quadTo(QPointF((cx1 + r * 0.72 + right_anchor_x) * 0.5 - 8.0, (cy1 + ground_y) * 0.5 + 16.0),
                      QPointF(right_anchor_x - (right_anchor_x - cx1) * 0.28, ground_y))
        p.drawPath(slack2)
        p.restore()
        p.setBrush(_color(t["muted"]))
        p.drawEllipse(QPointF(right_anchor_x, ground_y), 3.0, 3.0)
        _text(p, (cx1 + r + right_anchor_x) * 0.5 + 6, (cy1 + ground_y) * 0.5 - 6, "背风松弛", t["muted"], "l", size=8.5)
        _text(p, (cx1 + r + right_anchor_x) * 0.5 + 6, (cy1 + ground_y) * 0.5 + 8, "(不受压 T=0)", t["muted"], "l", size=7.8)

        # 外力箭头：风向 / 风阻 / 净浮力
        wind_x = x1 + 6.0
        _arrow(p, wind_x, cy1 - ry * 0.45, wind_x + 36.0, cy1 - ry * 0.45, t["warn"], 2.2, 7.0)
        _text(p, wind_x, cy1 - ry * 0.45 - 12, f"来风 {moor['speed']:.1f}m/s", t["warn"], "l", bold=True, size=8.0)
        _arrow(p, cx1, cy1, cx1 + r * 0.85, cy1, t["warn"], 2.4, 8.0)
        _text(p, cx1 + r * 0.85, cy1 - 12, f"风阻 {moor['drag'] * kg:.0f} kgf", t["warn"], "r", bold=True, size=8.2)
        lift_total = max(moor["net_lift"], 0.0) + moor["aero_lift"]
        _arrow(p, cx1, cy1, cx1, max(36.0, cy1 - ry - 26.0), t["ok"], 2.4, 8.0)
        _text(p, cx1 + 6, max(40.0, cy1 - ry - 18.0), f"净浮力 {lift_total * kg:.0f} kgf", t["ok"], "l", bold=True, size=8.2)
        _text(p, cx1 - r - 4, cy1 - 12, f"赤道锚泊拉点({d.get('moor_pull_count', 0)}个)", t["surv"], "r", size=7.8)
        if moor.get("contact"):
            _arrow(p, cx1, ground_y, cx1, ground_y - 20.0, t["bad"], 2.0, 6.0)
            _text(p, cx1, ground_y + 18, "风阻过大：球体压地，需设防磨垫", t["bad"], "c", bold=True, size=8.0)

        # ---- 2. 中区：俯视辐射图（对应工程图纸俯/仰视图）----
        _text(p, x2 + col2_w / 2, 16, "俯视图：辐射锚泊绳网张力分布", t["fg"], "c", bold=True, size=10.0)
        cx2 = x2 + col2_w * 0.54
        cy2 = h * 0.52
        outer_r = min(col2_w * 0.40, (h - 76.0) * 0.44)
        ball_r = outer_r * 0.56
        branch_r = outer_r * 0.72

        # 来风箭头（放在中区左上方空白处，避开水平主绳与最不利标注）
        wind_y2 = cy2 - outer_r * 0.78
        _arrow(p, x2 + 6.0, wind_y2, x2 + 44.0, wind_y2, t["warn"], 2.2, 7.0)
        _text(p, x2 + 6.0, wind_y2 - 13, "风向", t["warn"], "l", bold=True, size=8.5)

        # 绘制 N 根辐射主绳 + 树枝状 V 形分叉（完全对照图 3）
        tensions = moor.get("tensions") or []
        n_main = len(tensions) or max(moor.get("main_count", 0), 0)
        top_t = max(tensions) if tensions else 0.0
        dir_deg = moor.get("direction_deg") or 0.0

        if n_main >= 3:
            half_spread = min(math.pi / n_main * 0.75, 0.24)
            worst_idx = max(range(n_main), key=lambda i: tensions[i]) if tensions else 0
            for i in range(n_main):
                # 与 anchor_line_tensions 方位角定义完全一致：风吹向 +x（右侧），迎风张紧绳落在左侧（phi ≈ π）
                phi = math.radians(dir_deg) + 2.0 * math.pi * i / n_main
                ti = tensions[i] if i < len(tensions) else 0.0
                taut = ti > 1e-6 * max(top_t, 1e-9)
                is_worst = (i == worst_idx) and taut
                if is_worst:
                    color, lw, style = t["bad"], 2.6, Qt.SolidLine
                elif taut:
                    ratio_t = ti / max(top_t, 1e-9)
                    color, lw, style = t["warn"], 1.1 + 1.3 * ratio_t, Qt.SolidLine
                else:
                    color, lw, style = t["muted"], 1.0, Qt.DashLine

                px_out = cx2 + outer_r * math.cos(phi)
                py_out = cy2 + outer_r * math.sin(phi)
                px_br = cx2 + branch_r * math.cos(phi)
                py_br = cy2 + branch_r * math.sin(phi)

                p.save()
                p.setPen(QPen(_color(color), lw, style))
                p.drawLine(QPointF(px_br, py_br), QPointF(px_out, py_out))
                # 树枝状 V 形分叉接入球体赤道圈（主绳 → 支绳2 → 支绳1 → 赤道拉点）
                p.setPen(QPen(_color(color), max(0.8, lw * 0.7), style))
                for side in (-1.0, 1.0):
                    a_mid = phi + side * half_spread * 0.55
                    r_mid = ball_r + (branch_r - ball_r) * 0.48
                    mx, my = cx2 + r_mid * math.cos(a_mid), cy2 + r_mid * math.sin(a_mid)
                    p.drawLine(QPointF(px_br, py_br), QPointF(mx, my))
                    for sub in (-0.42, 0.42):
                        a_pt = a_mid + sub * half_spread
                        p.drawLine(QPointF(mx, my), QPointF(cx2 + ball_r * math.cos(a_pt), cy2 + ball_r * math.sin(a_pt)))
                p.restore()
                if is_worst:
                    lx = max(x2 + 4.0, cx2 + outer_r * math.cos(phi))
                    ly = cy2 + outer_r * math.sin(phi) + 14.0
                    _text(p, lx, ly, f"最不利 {top_t * kg:.0f}kgf", t["bad"], "l", bold=True, size=8.0)

        # 球体俯视轮廓 + 内圈系留绳网与中心旋转连接器（呼应图 3）
        p.setPen(QPen(_color(t["fg"]), 1.6))
        p.setBrush(_color(t["gas"], 75))
        p.drawEllipse(QPointF(cx2, cy2), ball_r, ball_r)
        inner_r = ball_r * 0.74
        p.setPen(QPen(_color(t["work"], 130), 0.9, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(cx2, cy2), inner_r, inner_r)
        for k in range(12):
            a = 2.0 * math.pi * k / 12.0
            p.setPen(QPen(_color(t["work"], 90), 0.8))
            p.drawLine(QPointF(cx2, cy2), QPointF(cx2 + inner_r * math.cos(a), cy2 + inner_r * math.sin(a)))
        p.setPen(Qt.NoPen)
        p.setBrush(_color(t["fg"]))
        p.drawEllipse(QPointF(cx2, cy2), 3.2, 3.2)

        # 俯视图图例
        leg_y = h - 16.0
        _text(p, x2 + 6, leg_y, "━ 最不利迎风绳", t["bad"], "l", bold=True, size=8.0)
        _text(p, x2 + col2_w * 0.50, leg_y, "━ 迎风张紧", t["warn"], "c", size=8.0)
        _text(p, x2 + col2_w - 4, leg_y, "┄ 背风松弛", t["muted"], "r", size=8.0)

        # ---- 3. 右区：受力结构与实时逐级校核说明 ----
        self._draw_notes(p, t, x3, 12, col3_w, h - 20, d)

    def _draw_airship(self, p, t, w, h, d):
        moor = d["moor"]
        kg = KGF_PER_KN
        pad = 16
        left_w = max(260.0, (w - pad * 3) * 0.58)
        x1, x2 = pad, pad * 2 + left_w
        right_w = max(200.0, w - x2 - pad)

        _text(p, x1 + left_w / 2, 16, "侧视图：飞艇头锥迎风锚泊受力", t["fg"], "c", bold=True, size=10.0)
        ground_y = h - 38.0
        p.fillRect(QRectF(x1, ground_y, left_w, 12), _color(t["ground"], 65))
        p.setPen(QPen(_color(t["ground"]), 1.8))
        p.drawLine(QPointF(x1, ground_y), QPointF(x1 + left_w, ground_y))

        # 锚泊塔 + 头锥
        tower_x = x1 + left_w * 0.24
        cy = ground_y - (ground_y - 70.0) * 0.48
        hull_l = min(left_w * 0.62, 260.0)
        hull_r = hull_l * max(0.14, min(d.get("airship_dl", 0.30) * 0.5, 0.22))
        nose_x = tower_x + 14.0

        # 锚泊塔架
        p.setPen(QPen(_color(t["fg"]), 2.2))
        p.drawLine(QPointF(tower_x - 14, ground_y), QPointF(tower_x, cy))
        p.drawLine(QPointF(tower_x + 14, ground_y), QPointF(tower_x, cy))
        p.drawLine(QPointF(tower_x, cy), QPointF(nose_x, cy))
        _text(p, tower_x, ground_y + 18, "锚泊塔", t["muted"], "c", size=8.5)

        # 艇身椭圆 + 尾翼
        p.setPen(QPen(_color(t["fg"]), 1.6))
        p.setBrush(_color(t["gas"], 80))
        p.drawEllipse(QRectF(nose_x, cy - hull_r, hull_l, hull_r * 2))
        tail_x = nose_x + hull_l * 0.80
        p.setBrush(_color(t["fin"], 180))
        p.drawPolygon(QPolygonF([QPointF(tail_x, cy - hull_r * 0.7), QPointF(nose_x + hull_l * 0.96, cy - hull_r * 1.25),
                                 QPointF(nose_x + hull_l * 0.96, cy - hull_r * 0.3)]))
        p.drawPolygon(QPolygonF([QPointF(tail_x, cy + hull_r * 0.7), QPointF(nose_x + hull_l * 0.96, cy + hull_r * 1.25),
                                 QPointF(nose_x + hull_l * 0.96, cy + hull_r * 0.3)]))

        # 金属头锥 + 头锥拉绳（发散至头锥拉点）
        p.setBrush(_color(t["surv"]))
        p.setPen(QPen(_color(t["surv"]), 1.5))
        p.drawPolygon(QPolygonF([QPointF(nose_x - 6, cy), QPointF(nose_x + 12, cy - hull_r * 0.32),
                                 QPointF(nose_x + 12, cy + hull_r * 0.32)]))
        for frac in (-0.75, -0.38, 0.38, 0.75):
            pt_x = nose_x + hull_l * 0.14
            pt_y = cy + hull_r * frac
            p.drawLine(QPointF(nose_x + 8, cy), QPointF(pt_x, pt_y))
            p.drawEllipse(QPointF(pt_x, pt_y), 2.5, 2.5)
        _text(p, nose_x + 14, cy + hull_r + 16, "头锥 → 头锥拉绳 → 头锥拉点", t["surv"], "l", bold=True, size=8.5)

        # 腹下锚泊压舱绳（抵消向上净浮力 + 气动升力）
        hc = nose_x + hull_l * 0.45
        p.setPen(QPen(_color(t["work"]), 2.2))
        p.drawLine(QPointF(hc - hull_l * 0.08, cy + hull_r * 0.94), QPointF(hc - hull_l * 0.14, ground_y))
        p.drawLine(QPointF(hc + hull_l * 0.08, cy + hull_r * 0.94), QPointF(hc + hull_l * 0.14, ground_y))
        p.setBrush(_color(t["work"]))
        p.drawEllipse(QPointF(hc - hull_l * 0.14, ground_y), 3.2, 3.2)
        p.drawEllipse(QPointF(hc + hull_l * 0.14, ground_y), 3.2, 3.2)

        # 来风、风阻、向上合力、锚泊绳抵消力、头锥水平拉力箭头
        _arrow(p, x1 + 6, cy - hull_r * 0.8, tower_x - 16, cy - hull_r * 0.8, t["warn"], 2.2, 7.0)
        _text(p, x1 + 6, cy - hull_r * 0.8 - 12, f"迎风 {moor['speed']:.1f}m/s", t["warn"], "l", bold=True, size=8.2)
        _arrow(p, hc, cy, hc + hull_l * 0.32, cy, t["warn"], 2.4, 8.0)
        _text(p, hc + hull_l * 0.32, cy - 12, f"风阻 {moor['drag'] * kg:.0f} kgf", t["warn"], "r", bold=True, size=8.5)
        lift_total = max(moor["net_lift"], 0.0) + moor["aero_lift"]
        _arrow(p, hc, cy, hc, max(38.0, cy - hull_r - 32.0), t["ok"], 2.4, 8.0)
        _text(p, hc + 6, max(42.0, cy - hull_r - 22.0), f"净浮力+升力 {lift_total * kg:.0f} kgf", t["ok"], "l", bold=True, size=8.5)
        _arrow(p, hc, cy + hull_r * 0.95, hc, min(ground_y - 8.0, cy + hull_r + 36.0), t["work"], 2.4, 8.0)
        _text(p, hc + hull_l * 0.16, ground_y - 10, f"锚泊绳抵消 {lift_total * kg:.0f} kgf", t["work"], "l", bold=True, size=8.3)
        _arrow(p, nose_x, cy, tower_x - 24, cy, t["bad"], 2.6, 8.0)
        _text(p, tower_x - 26, cy + 20, f"头锥风载 {(moor['main_tension'] or 0.0) * kg:.0f} kgf", t["bad"], "r", bold=True, size=8.5)

        self._draw_notes(p, t, x2, 12, right_w, h - 20, d)

    def _draw_notes(self, p, t, x0, y0, width, height, d):
        moor = d["moor"]
        kg = KGF_PER_KN
        metrics = QFontMetricsF(p.font())
        p.fillRect(QRectF(x0, y0, width, height), _color(t["band"]))
        p.setPen(QPen(_color(t["grid"]), 1.0))
        p.setBrush(Qt.NoBrush)
        p.drawRect(QRectF(x0, y0, width, height))

        yy = y0 + 18
        mx = x0 + 10
        mw = width - 20
        _text(p, mx, yy, "锚泊受力结构与实时校核", t["fg"], "l", bold=True, size=9.8)
        yy += 20

        if moor["mode"] == "sphere":
            bullets = [
                f"1. 双圈分离：赤道圈 {d.get('moor_pull_count', 0)} 个锚泊拉点承受地面锚泊风与满充浮力；下半球系留拉点仅用于升空系留。",
                f"2. 单侧承力：来风侧 {moor['taut'] or 0}/{moor['main_count']} 根锚泊主绳张紧受力（T>0），背风侧松弛（T=0，只受拉不受压）。",
                f"3. 逐级传力：迎风最不利主绳 → 启用支绳逐级 V 形分叉（夹角 {d.get('v_angle', 30.0):g}°）→ 赤道锚泊拉点（不均系数 K={d.get('k_unbalance', 1.25):g}）。",
            ]
        else:
            bullets = [
                "1. 力系解耦：飞艇绕锚泊塔迎风锚泊，旋转头锥仅承受水平风阻载荷 D；向上的满充净浮力与气动升力（B+L）由腹下锚泊绳抵消。",
                f"2. 头锥传力：水平风阻 D → 头锥拉绳 → 头锥拉点（载荷不均系数 K={d.get('k_unbalance', 1.25):g}）。",
                "3. 腹下锚泊绳承担竖向压载（B+L），飞艇锚泊拉绳组勾选后一并计入绳组重量。",
            ]

        for line_src in bullets:
            for line in _wrap(line_src, metrics, mw):
                _text(p, mx, yy, line, t["muted"], "l", size=8.3)
                yy += 14.5
            yy += 3

        _dashed(p, mx, yy, x0 + width - 10, yy, t["grid"], 1.0)
        yy += 14

        rows = [
            ("锚泊风 / 阵风峰值压", f"{moor['speed']:.1f} m/s · {moor['pressure_kpa'] * moor['gust'] * 1000.0:.0f} Pa"),
            ("地面满充净浮力 / 风阻", f"{moor['net_lift'] * kg:.0f} / {moor['drag'] * kg:.0f} kgf"),
            ("最不利主绳拉力" if moor["mode"] == "sphere" else "头锥水平风载", f"{(moor['main_tension'] or 0.0) * kg:.1f} kgf"),
        ]
        if moor["mode"] != "sphere":
            v_hold = moor.get("vertical_tie_down", max(moor["net_lift"], 0.0) + moor["aero_lift"])
            rows.append(("锚泊绳竖向抵消力", f"{v_hold * kg:.1f} kgf"))
        for st in moor.get("stages") or []:
            sf_txt = f"SF {st['sf']:.2f}" if st["sf"] is not None else "未填破断力"
            rows.append((f"{st['label']}（{st['count']}）", f"{st['load'] * kg:.1f} kgf · {sf_txt}"))

        for label, val in rows:
            if yy > y0 + height - 28:
                break
            _text(p, mx, yy, label, t["fg"], "l", size=8.4)
            _text(p, x0 + width - 10, yy, val, t["work"], "r", bold=True, size=8.4)
            yy += 16.5

        if yy <= y0 + height - 8:
            status = "合格" if moor.get("ok") else "不合格"
            col = t["ok"] if moor.get("ok") else t["bad"]
            _text(p, mx, y0 + height - 14, f"锚泊校核结论：{status}", col, "l", bold=True, size=8.8)


# ---------------------------------------------------------------- 8. 尾翼设计与稳定性（飞艇专用）
class TailCanvas(Canvas):
    """四区专业尾翼设计图：左上平面裁剪尺寸 + 左下翼型剖面 + 右上攻角极曲线 + 右下静稳定性力矩对比。"""

    def draw(self, p, t, w, h):
        d = self.data
        tail = d.get("tail")
        if not tail:
            _text(p, w / 2, h / 2, "暂无尾翼设计数据", t["muted"], "c")
            return

        pad = 12.0
        col_w = (w - pad * 3) * 0.50
        row_h = (h - pad * 3) * 0.50
        x_l, x_r = pad, pad * 2 + col_w
        y_t, y_b = pad, pad * 2 + row_h

        for rx, ry in ((x_l, y_t), (x_l, y_b), (x_r, y_t), (x_r, y_b)):
            p.fillRect(QRectF(rx, ry, col_w, row_h), _color(t["band"]))
            p.setPen(QPen(_color(t["grid"]), 1.0))
            p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(rx, ry, col_w, row_h))

        # ---- 1. 左上：单片尾翼平面裁剪与尺寸图 ----
        _text(p, x_l + 10, y_t + 16,
              f"单片尾翼平面裁剪尺寸（{tail.get('layout', '十字型 (+)')} · {tail['fin_count']} 片 · 总平面 {tail['planform']:.2f} m²）",
              t["fg"], "l", bold=True, size=9.4)
        rc, tc = tail["root_chord"], tail["tip_chord"]
        span, mac = tail["span"], tail["mac"]
        sw_rad = math.radians(tail["sweep_deg"])
        dx_tip = span * math.tan(sw_rad)
        total_x = max(rc, dx_tip + tc, 1e-6)
        total_y = max(span, 1e-6)
        ml, mr, mt, mb = x_l + 52, x_l + col_w - 28, y_t + 58, y_t + row_h - 32
        sc = min((mr - ml) / total_x, (mb - mt) / total_y)
        ox = ml + ((mr - ml) - total_x * sc) * 0.5
        oy = mb

        p_root_le = QPointF(ox, oy)
        p_root_te = QPointF(ox + rc * sc, oy)
        p_tip_le = QPointF(ox + dx_tip * sc, oy - span * sc)
        p_tip_te = QPointF(ox + (dx_tip + tc) * sc, oy - span * sc)
        p.setBrush(_color(t["fin"], 180))
        p.setPen(QPen(_color(t["fg"]), 1.8))
        p.drawPolygon(QPolygonF([p_root_le, p_tip_le, p_tip_te, p_root_te]))

        # MAC 位置与 1/4 MAC 气动中心
        lam = tail["taper_ratio"]
        y_mac = span * (1.0 + 2.0 * lam) / (3.0 * (1.0 + lam))
        x_mac_le = y_mac * math.tan(sw_rad)
        p_mac_le = QPointF(ox + x_mac_le * sc, oy - y_mac * sc)
        p_mac_te = QPointF(ox + (x_mac_le + mac) * sc, oy - y_mac * sc)
        _dashed(p, p_mac_le.x(), p_mac_le.y(), p_mac_te.x(), p_mac_te.y(), t["work"], 1.8)
        ac_x = ox + (x_mac_le + 0.25 * mac) * sc
        ac_y = oy - y_mac * sc
        p.setBrush(_color(t["surv"]))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(ac_x, ac_y), 4.0, 4.0)
        _text(p, ac_x + 6, ac_y - 6, f"气动中心(MAC {mac:.2f}m)", t["work"], "l", size=8.0)

        # 尺寸标注：根弦、梢弦、翼展、后掠角
        _dim(p, p_root_le.x(), oy + 14, p_root_te.x(), oy + 14, f"根弦 c_r = {rc:.2f} m", t["fg"], above=False)
        _dim(p, p_tip_le.x(), p_tip_le.y() - 10, p_tip_te.x(), p_tip_te.y() - 10, f"梢弦 c_t = {tc:.2f} m", t["fg"], above=True)
        _dim(p, ox - 18, oy, ox - 18, oy - span * sc, f"", t["work"])
        _text(p, ox - 22, oy - span * sc * 0.5, f"b_f={span:.2f}m", t["work"], "r", bold=True, size=8.3)
        _text(p, x_l + col_w - 10, y_t + 34,
              f"Λ_LE={tail['sweep_deg']:g}° · Λ_TE={tail.get('te_sweep_deg', 0.0):.1f}° · λ={lam:.2f} · AR={d['aspect']:g}",
              t["bad"] if tail.get("te_sweep_deg", 0.0) < -1.0 else t["muted"], "r", size=8.0)

        # ---- 2. 左下：翼型剖面详图 ----
        _text(p, x_l + 10, y_b + 16,
              f"翼型剖面详图：{tail['airfoil']}（t/c = {tail['thickness_ratio']:.2f}，几何参考体积 {tail['volume_geo']:.1f} m³）",
              t["fg"], "l", bold=True, size=9.6)
        prof_pts = naca00xx_profile(tail["thickness_ratio"], 45)
        ax_l, ax_r = x_l + 32, x_l + col_w - 28
        ax_cy = y_b + row_h * 0.52
        chord_px = ax_r - ax_l
        y_scale_px = min(chord_px, (row_h - 70) / max(tail["thickness_ratio"] * 1.15, 0.12))
        upper = [QPointF(ax_l + xc * chord_px, ax_cy - yt * y_scale_px) for xc, yt in prof_pts]
        lower = [QPointF(ax_l + xc * chord_px, ax_cy + yt * y_scale_px) for xc, yt in reversed(prof_pts)]
        p.setBrush(_color(t["gas"], 160))
        p.setPen(QPen(_color(t["fg"]), 1.8))
        p.drawPolygon(QPolygonF(upper + lower))
        _dashed(p, ax_l - 8, ax_cy, ax_r + 8, ax_cy, t["muted"], 1.0)
        # 最大厚度位置 (x/c = 0.30)
        x30 = ax_l + 0.30 * chord_px
        t_half = 0.5 * tail["thickness_ratio"] * y_scale_px
        _dim(p, x30, ax_cy - t_half, x30, ax_cy + t_half, "", t["surv"])
        _text(p, x30 + 6, ax_cy - t_half - 4,
              f"最大厚度 {tail['thickness_ratio'] * tail['chord'] * 100:.0f} cm (@30%c)", t["surv"], "l", bold=True, size=8.2)
        _text(p, x_l + 14, y_b + row_h - 14,
              f"前缘半径 r_LE = {tail['le_radius'] * 100:.1f} cm · 雷诺数 Re = {tail['re_chord']:.2e} · 型阻 Cd0 = {tail['cd_tail']:.4f}",
              t["muted"], "l", size=8.2)

        # ---- 3. 右上：气动极曲线 (CL & L/D vs α) ----
        polar = d.get("polar") or []
        _text(p, x_r + 10, y_t + 16, "全艇+尾翼气动极曲线（随攻角 α 变化，参考面积 V^(2/3)）", t["fg"], "l", bold=True, size=9.6)
        if len(polar) >= 2:
            pl, pr, pt, pb = x_r + 44, x_r + col_w - 42, y_t + 38, y_t + row_h - 30
            pw, ph = pr - pl, pb - pt
            aoas = [r["aoa"] for r in polar]
            cls = [r["cl"] for r in polar]
            lds = [r["ld"] for r in polar]
            a_lo, a_hi = aoas[0], aoas[-1]
            cl_lo, cl_hi = min(cls + [0.0]), max(cls + [0.1])
            ld_lo, ld_hi = min(lds + [0.0]), max(lds + [0.5])

            def PX(a):
                return pl + (a - a_lo) / max(a_hi - a_lo, 1e-6) * pw

            def PY_cl(v):
                return pb - (v - cl_lo) / max(cl_hi - cl_lo, 1e-6) * ph

            def PY_ld(v):
                return pb - (v - ld_lo) / max(ld_hi - ld_lo, 1e-6) * ph

            _dashed(p, pl, PY_cl(0.0), pr, PY_cl(0.0), t["grid"], 0.9)
            cur_a = min(max(d["aoa"], a_lo), a_hi)
            _dashed(p, PX(cur_a), pt, PX(cur_a), pb, t["warn"], 1.3)
            _text(p, PX(cur_a) + 3, pt + 10, f"当前α={d['aoa']:g}°", t["warn"], "l", bold=True, size=8.0)
            if a_hi >= 15.0:
                _dashed(p, PX(15.0), pt, PX(15.0), pb, t["bad"], 1.1)
                _text(p, PX(15.0) - 3, pt + 10, "失速15°", t["bad"], "r", size=7.8)

            p.setPen(QPen(_color(t["work"]), 2.2))
            p.setBrush(Qt.NoBrush)
            p.drawPolyline(QPolygonF([QPointF(PX(r["aoa"]), PY_cl(r["cl"])) for r in polar]))
            p.setPen(QPen(_color(t["ok"]), 2.0))
            p.drawPolyline(QPolygonF([QPointF(PX(r["aoa"]), PY_ld(r["ld"])) for r in polar]))

            p.setPen(QPen(_color(t["fg"]), 1.2))
            p.drawLine(QPointF(pl, pt), QPointF(pl, pb))
            p.drawLine(QPointF(pl, pb), QPointF(pr, pb))
            _text(p, pl + 6, pb - ph + 24, "━ 升力系数 CL（左轴）", t["work"], "l", size=8.0)
            _text(p, pr - 6, pb - ph + 24, "━ 升阻比 L/D（右轴）", t["ok"], "r", size=8.0)
            _text(p, pl - 4, pt + 4, f"{cl_hi:.2f}", t["work"], "r", size=7.8)
            _text(p, pl - 4, pb - 2, f"{cl_lo:.2f}", t["work"], "r", size=7.8)
            _text(p, pr + 4, pt + 4, f"{ld_hi:.1f}", t["ok"], "l", size=7.8)
            _text(p, pr + 4, pb - 2, f"{ld_lo:.1f}", t["ok"], "l", size=7.8)
            for av in (-4, 0, 5, 10, 15, 20):
                if a_lo <= av <= a_hi:
                    _text(p, PX(av), pb + 12, f"{av}°", t["muted"], "c", size=7.8)

        # ---- 4. 右下：静稳定性力矩对比与工程诊断 ----
        _text(p, x_r + 10, y_b + 16, "静稳定性力矩平衡与工程诊断", t["fg"], "l", bold=True, size=9.6)
        m_munk = tail["munk_moment"]
        m_fin = tail["fin_moment"]
        m_max = max(m_munk, m_fin, 1e-6)
        bar_l, bar_w = x_r + 130, col_w - 200
        y_m1, y_m2 = y_b + 46, y_b + 78
        _text(p, bar_l - 8, y_m1 + 8, "艇身 Munk 失稳力矩", t["bad"], "r", size=8.4)
        p.fillRect(QRectF(bar_l, y_m1, bar_w * (m_munk / m_max), 16), _color(t["bad"], 180))
        _text(p, bar_l + bar_w * (m_munk / m_max) + 6, y_m1 + 8, f"{m_munk:.1f}", t["bad"], "l", bold=True, size=8.4)

        _text(p, bar_l - 8, y_m2 + 8, "尾翼恢复力矩", t["ok"], "r", size=8.4)
        p.fillRect(QRectF(bar_l, y_m2, bar_w * (m_fin / m_max), 16), _color(t["ok"], 190))
        _text(p, bar_l + bar_w * (m_fin / m_max) + 6, y_m2 + 8, f"{m_fin:.1f}", t["ok"], "l", bold=True, size=8.4)

        lvl_col = t[tail["level"]]
        tm = d.get("trim")
        layout_note = "X型单翼载荷降29%·下净空+" if "X" in tail.get("layout", "") else "十字型正交布置"
        summary_lines = [
            (f"力矩比 R_M={tail['moment_ratio']:.2f}（{tail['grade']}） · Cmα={tail['cm_alpha']:+.3f}/rad", lvl_col, True),
            (f"焦点 X_np/L={tail['x_np_ratio']:.2f} · 尾臂 {tail['lever']:.2f}m · b_f/D={tail['span_to_diameter']:.2f} · {layout_note}", t["fg"], False),
        ]
        if tm and not tm["ideal_offset"]:
            nose_txt = f" · 头锥抵消{tm['nose_moment_kgm']:.0f}kg·m" if tm.get("nose_mass", 0) > 0 else ""
            baffle_txt = f"(含拉筋{tm['baffle_mass']:.1f}kg)" if tm.get("baffle_mass", 0) > 1e-6 else ""
            summary_lines.append(
                (f"{tm['structure_mode']}：结构{tm['included_mass']:.1f}kg{baffle_txt} · 氦浮{tm['helium_lift_kg']:.1f}kgf{nose_txt}", t["fg"], False)
            )
            if tm["trim_mode"] == "设备前移配平（不加死重）":
                shift_s = f"建议设备置浮心前{tm['payload_shift_m']:.2f}m({tm['payload_pos_ratio']:.2f}L)" if tm["payload_shift_m"] > 0.05 else "头锥已够配平"
                summary_lines.append(
                    (f"配平：设备前移（{shift_s}）· 总增重 {tm['total_added_mass']:.1f}kg", t["warn"] if tm["net_impact_kg"] < -5 else t["fg"], False)
                )
            else:
                summary_lines.append(
                    (f"配平：前部配重 {tm['ballast_mass']:.1f}kg · 总增重 {tm['total_added_mass']:.1f}kg", t["warn"] if tm["net_impact_kg"] < -5 else t["fg"], False)
                )
        else:
            summary_lines.append((f"尾翼升力贡献 {tail['fin_lift_share'] * 100:.0f}% · 尾翼型阻占零攻角阻力 {tail['tail_drag_share'] * 100:.1f}%", t["muted"], False))
        summary_lines.append((f"设计建议：{tail['advice']}", lvl_col, False))
        metrics = QFontMetricsF(p.font())
        yy = y_b + 112
        for txt, col, is_b in summary_lines:
            for line in _wrap(txt, metrics, col_w - 24):
                if yy > y_b + row_h - 10:
                    break
                _text(p, x_r + 12, yy, line, col, "l", bold=is_b, size=8.2)
                yy += 14.5


# ---------------------------------------------------------------- 面板
class DiagramPanel(QWidget):
    sweepRequested = pyqtSignal(float, float, bool, str)
    sizingRequested = pyqtSignal(str)

    def __init__(self, sweep_name="直径"):
        super().__init__()
        self.tether = TetherCanvas(430, "输入参数后自动生成")
        self.mooring = MooringCanvas(430, "输入参数后自动生成")
        self.shape = ShapeCanvas(360)
        self.wind = WindCanvas(360)
        self.budget = BudgetCanvas(360)
        self.volume = VolumeCanvas(360)
        self.sweep = SweepCanvas()
        self.tail = TailCanvas(430, "输入飞艇参数后自动生成") if sweep_name != "直径" else None
        self.tabs = QTabWidget()
        tab_list = [
            (self.tether, "受力与姿态"), (self.mooring, "锚泊受力示意"), (self.shape, "外形示意"),
            (self.wind, "风廓线与风级"), (self.budget, "浮力与重量"), (self.volume, "氦气与副气囊体积"),
            (self.sweep_page(sweep_name), "选型曲线"),
        ]
        if self.tail is not None:
            tab_list.append((self.tail, "尾翼与稳定性"))
        for canvas, title in tab_list:
            self.tabs.addTab(canvas, title)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.tabs)

    def sweep_page(self, sweep_name):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(6)

        bar = QWidget()
        bar.setObjectName("SweepControlBar")
        bar_lay = QVBoxLayout(bar)
        bar_lay.setContentsMargins(8, 6, 8, 6)
        bar_lay.setSpacing(5)

        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(QLabel(f"扫描范围（当前{sweep_name}倍数）："))
        self.low = QDoubleSpinBox()
        self.low.setRange(0.2, 0.95)
        self.low.setSingleStep(0.1)
        self.low.setValue(0.6)
        self.low.setSuffix(" ×")
        self.low.lineEdit().setObjectName("SweepLowLineEdit")
        row.addWidget(self.low)
        row.addWidget(QLabel("～"))
        self.high = QDoubleSpinBox()
        self.high.setRange(1.05, 5.0)
        self.high.setSingleStep(0.1)
        self.high.setValue(1.6)
        self.high.setSuffix(" ×")
        self.high.lineEdit().setObjectName("SweepHighLineEdit")
        row.addWidget(self.high)
        row.addWidget(QLabel("（11 档）"))
        self.button = QPushButton("▶ 计算选型曲线")
        self.button.setToolTip(f"依次改变{sweep_name}并完整计算，约需数秒；结束后界面输入恢复原值")
        self.button.clicked.connect(
            lambda: self.sweepRequested.emit(
                self.low.value(), self.high.value(),
                self.auto_cable.isChecked(), self.cable_category.currentText(),
            )
        )
        row.addWidget(self.button)
        row.addStretch(1)
        self.recommend_btn = QPushButton("✨ 智能协同选型推荐…")
        self.recommend_btn.setToolTip("按所选缆绳大类协同寻优尺寸/径长比与最轻合格缆绳，给出三套推荐方案并支持一键回填")
        self.recommend_btn.clicked.connect(lambda: self.sizingRequested.emit(self.cable_category.currentText()))
        row.addWidget(self.recommend_btn)
        bar_lay.addLayout(row)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        self.auto_cable = QCheckBox("各档自动匹配最轻合格缆绳")
        self.auto_cable.setToolTip("勾选后，每个候选尺寸都会从所选缆绳大类中自动迭代匹配最轻的合格缆绳；不勾选则固定使用当前缆绳")
        row2.addWidget(self.auto_cable)
        self.cable_cat_label = QLabel("缆绳大类：")
        row2.addWidget(self.cable_cat_label)
        self.cable_category = QComboBox()
        self.cable_category.addItems(list_cable_categories())
        self.cable_category.setMinimumWidth(210)
        row2.addWidget(self.cable_category)
        row2.addStretch(1)
        self.auto_cable.toggled.connect(self.cable_category.setEnabled)
        self.auto_cable.toggled.connect(self.cable_cat_label.setEnabled)
        self.cable_category.setEnabled(False)
        self.cable_cat_label.setEnabled(False)
        bar_lay.addLayout(row2)

        layout.addWidget(bar)
        layout.addWidget(self.sweep, 1)
        return page
