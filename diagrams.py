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
from aerostat_wind import BEAUFORT_UPPER, beaufort_text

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
            crown_z = -a + aux_h
            edge_z = max(-a + aux_h * 0.55, -a * 0.96)
            arch = QPainterPath()
            arch.moveTo(X(-b * 1.05), Y(edge_z))
            arch.quadTo(X(0), Y(crown_z + (crown_z - edge_z) * 0.9), X(b * 1.05), Y(edge_z))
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

        # 尾翼（侧视）：上翼全高，下方按片数投影
        if span > 0 and chord > 0 and count >= 2:
            xt = a2
            rf, rr = xt - 1.45 * chord, xt - 0.12 * chord
            tf = rf + 0.35 * chord
            tr = tf + 0.67 * chord
            root_mid = prof(xt - 0.8 * chord)
            for sign, factor, alpha in ((1, 1.0, 190), (-1, 0.5 if count == 3 else 1.0, 120 if count == 3 else 190)):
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
            # 弧形副气囊隔层（位于艇身中下部，两端锚定于下艇壁、顶部呈拱形隆起）
            x_left, x_right = -0.48 * a1, 0.58 * a2
            crown_z = min(-b + aux_h * 1.15, b * 0.55)
            arch = QPainterPath()
            arch.moveTo(X(x_left), Y(-prof(x_left)))
            n_arc = 40
            for i in range(1, n_arc + 1):
                u = i / n_arc
                xx = x_left + (x_right - x_left) * u
                hull_bot = -prof(xx)
                dome = math.sin(math.pi * u) ** 0.85
                zz = hull_bot + (crown_z - hull_bot) * dome
                zz = min(zz, prof(xx) * 0.88)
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
            _text(p, X(a2 - 0.7 * chord), Y(prof(a2 - 0.8 * chord) + span) - 12, f"尾翼 {count} 片", t["fg"], "c", bold=True)
        # 尺寸
        yb = Y(-b) + 26
        _dim(p, X(-a1), yb, X(0), yb, f"a1 = {a1:.2f} m", t["muted"], above=False)
        _dim(p, X(0), yb, X(a2), yb, f"a2 = {a2:.2f} m", t["muted"], above=False)
        _dim(p, X(-a1), yb + 22, X(a2), yb + 22, f"L = {length:.2f} m", t["work"], above=False)
        _dashed(p, X(0), Y(b) - 8, X(0), Y(-b) + 6, t["muted"])
        _dim(p, X(0) + 22, Y(b), X(0) + 22, Y(-b), "", t["work"])
        _text(p, X(0) + 28, Y(0) + 2, f"D = {2 * b:.2f} m", t["work"])
        _arrow(p, X(-a1) - 56, Y(0), X(-a1) - 8, Y(0), t["muted"], 1.6, 7)
        _text(p, X(-a1) - 56, Y(0) - 12, "来风", t["muted"])
        # 尾视图
        ex, ey = w * 0.70, cy
        radius = b * s
        p.setPen(QPen(_color(t["fg"]), 2))
        p.setBrush(_color(t["gas"], 150))
        p.drawEllipse(QPointF(ex, ey), radius, radius)
        if aux_h > 0:
            p.setBrush(Qt.NoBrush)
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
        _text(p, ex, ey + radius + span * s + 16, f"尾视图：{count} 片，单片翼展 {span:.2f} m", t["fg"], "c")
        _text(p, ex, ey + radius + span * s + 34, f"平均弦长 {chord:.2f} m", t["muted"], "c")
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
                txt = label.format(v=v)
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
    """选型曲线：色条给出每个候选尺寸是否合格及不合格原因，下方三张“越高越好”的图配文字说明。"""

    def __init__(self):
        super().__init__(460, "点击上方“计算选型曲线”：逐个尺寸完整计算，给出哪些尺寸合格、推荐多大")

    def draw(self, p, t, w, h):
        d = self.data
        xs, n = d["xs"], len(d["xs"])
        unit = d.get("unit", "m")
        ml, mr = 64, 24
        pw = w - ml - mr
        _text(p, 10, 12, f"读图方法：横轴是{d['xlabel']}，每一列是一个候选尺寸（其余输入不变）。先看色条是否合格，"
                         "再看下面三张“越高越好”的图：曲线高过虚线（要求值）才算满足。", t["muted"])
        # 合格色条
        cell, sy, sh = pw / n, 44, 40
        colors = {"ok": t["ok"], "survival": t["warn"], "still": t["warn"], "fail": t["bad"]}
        _text(p, ml - 6, sy + sh / 2, "是否合格", t["fg"], "r", bold=True)
        matched = d.get("matched_cables")
        has_matched = bool(matched and any(matched))
        for i, (x, verdict, reason) in enumerate(zip(xs, d["verdict"], d["reason"])):
            rect = QRectF(ml + i * cell + 1, sy, cell - 2, sh)
            p.fillRect(rect, _color(colors[verdict], 215))
            head = {"fail": "工作风不合格", "survival": "生存风不合格", "still": "工作风合格"}.get(verdict)
            lines = ["合格"] if verdict == "ok" else [head, reason]
            for k, line in enumerate(lines):
                yy = sy + sh / 2 + (k - (len(lines) - 1) / 2) * 15
                _text(p, rect.center().x(), yy, line, "#ffffff", "c", bold=k == 0)
            _text(p, rect.center().x(), sy + sh + 12, f"{x:g}", t["fg"], "c")
            if has_matched and matched[i]:
                _text(p, rect.center().x(), sy + sh + 25, matched[i]["short"], t["muted"], "c", size=7.6)
        _text(p, ml - 6, sy + sh + 12, f"{d['xlabel']}", t["muted"], "r")
        if has_matched:
            _text(p, ml - 6, sy + sh + 25, "匹配缆绳", t["muted"], "r", size=7.6)
        if n > 1 and d["xs"][0] <= d["current"] <= d["xs"][-1]:
            pos = (d["current"] - xs[0]) / (xs[-1] - xs[0]) * (n - 1)
            cx = ml + cell * (pos + 0.5)
            p.setBrush(_color(t["fg"]))
            p.setPen(Qt.NoPen)
            p.drawPolygon(QPolygonF([QPointF(cx, sy - 1), QPointF(cx - 6, sy - 10), QPointF(cx + 6, sy - 10)]))
            _text(p, cx + 9, sy - 8, f"当前 {d['current']:g}", t["fg"], bold=True)
        rec, kind = d.get("recommended"), d.get("recommended_kind")
        rec_y = sy + sh + (42 if has_matched else 32)
        rec_cable = f"（配 {matched[rec]['label']}，{matched[rec]['wt']:g} kg/m）" if (has_matched and rec is not None and matched[rec]) else ""
        if kind == "ok":
            _text(p, ml, rec_y, f"推荐：{xs[rec]:g} {unit}{rec_cable}——扫描范围内能同时满足工作风和生存风校核的最小尺寸（再小就不合格）",
                  t["ok"], bold=True)
        elif kind == "work":
            _text(p, ml, rec_y, f"没有尺寸全部合格；工作风合格的最小尺寸为 {xs[rec]:g} {unit}{rec_cable}，但生存风或静风不合格，需另行处理（加强缆绳/减载/收缆）",
                  t["warn"], bold=True)
        else:
            _text(p, ml, rec_y, "扫描范围内没有合格尺寸：可加大扫描范围、勾选“自动匹配最轻合格缆绳”，或换更强缆绳大类/减轻负载", t["bad"], bold=True)

        gap = 48
        cw = (pw - 2 * gap) / 3
        top = rec_y + 24
        bottom = h - 62
        req_w, req_s = d["req_work"], d["req_surv"]
        sf_cap = 4 * max(req_w, req_s, 1.0)
        charts = [
            ("能抗多大的风？", f"纵轴：最大允许风速（离地 10 m，m/s）。高过蓝色虚线（您设定的工作风 {d['work_v10']:.1f}）才满足；0 表示连静风都不合格。",
             [("最大允许风速", "work", d["max_wind"])], [(d["work_v10"], "work", f"工作风 {d['work_v10']:.1f}")], "above"),
            ("缆绳够不够强？", f"纵轴：缆绳安全系数。工作风需 ≥ {req_w:g}（蓝）、生存风需 ≥ {req_s:g}（红），在虚线之上才合格。",
             [("工作风", "work", d["sf_work"]), ("生存风", "surv", d["sf_surv"])],
             [(req_w, "work", f"工作要求 {req_w:g}"), (req_s, "surv", f"生存要求 {req_s:g}")], "above"),
            ("浮力够不够？", "纵轴：净浮力 kgf。必须大于 0，越大越能把缆绳托起；红色区域表示浮力不足以托起设备和缆绳。",
             [("静净浮力（未计缆）", "ok", d["static_net"]), ("扣缆绳后", "work", d["net"])], [(0.0, "bad", "")], "below"),
        ]
        metrics = QFontMetricsF(p.font())
        for index, (title, sub, series, refs, shade) in enumerate(charts):
            x0 = ml + index * (cw + gap)
            _text(p, x0, top, title, t["fg"], bold=True, size=10.5)
            lines = _wrap(sub, metrics, min(cw + gap - 10, w - mr - x0))
            for k, line in enumerate(lines[:3]):
                _text(p, x0, top + 18 + 14 * k, line, t["muted"])
            plot_top = top + 18 + 14 * 3 + 6
            ph = bottom - plot_top
            if ph < 40:
                continue
            values = [v for _, _, ys in series for v in ys if v is not None]
            ref_values = [r[0] for r in refs]
            y_lo = min(values + ref_values + [0.0])
            y_hi = max(values + ref_values + [1e-9])
            if index == 1:
                y_hi = min(y_hi, sf_cap)
            pad = (y_hi - y_lo) * 0.12 or 1.0
            y_hi += pad
            y_lo = y_lo - pad if y_lo < 0 else 0.0

            def X(x):
                return x0 + (x - xs[0]) / (xs[-1] - xs[0]) * cw if xs[-1] > xs[0] else x0

            def Y(v):
                return plot_top + ph - (min(max(v, y_lo), y_hi) - y_lo) / (y_hi - y_lo) * ph

            p.fillRect(QRectF(x0, plot_top, cw, ph), _color(t["band"]))
            if shade == "above":
                level = refs[0][0] if index == 0 else min(r[0] for r in refs)
                p.fillRect(QRectF(x0, plot_top, cw, Y(level) - plot_top), _color(t["ok"], 38))
            else:
                p.fillRect(QRectF(x0, Y(0), cw, plot_top + ph - Y(0)), _color(t["bad"], 38))
            step = _nice_step(y_hi - y_lo, 5)
            v = math.ceil(y_lo / step) * step
            while v <= y_hi:
                _dashed(p, x0, Y(v), x0 + cw, Y(v), t["grid"], 0.8)
                _text(p, x0 - 4, Y(v), f"{v:g}", t["muted"], "r")
                v += step
            for value, color, label in refs:
                _dashed(p, x0, Y(value), x0 + cw, Y(value), t[color], 1.4)
                if label:
                    _text(p, x0 + cw - 2, Y(value) - 8, label, t[color], "r")
            if d["xs"][0] <= d["current"] <= d["xs"][-1]:
                _dashed(p, X(d["current"]), plot_top, X(d["current"]), plot_top + ph, t["fg"], 1.2)
            for line_index, (name, color, ys) in enumerate(series):
                pts = [(X(x), Y(v), v > y_hi, verdict) for x, v, verdict in zip(xs, ys, d["verdict"]) if v is not None]
                if len(pts) > 1:
                    p.setPen(QPen(_color(t[color]), 2.2))
                    p.setBrush(Qt.NoBrush)
                    p.drawPolyline(QPolygonF([QPointF(a, b) for a, b, _, _ in pts]))
                for a, b, clipped, verdict in pts:
                    p.setBrush(_color(colors[verdict]))
                    p.setPen(QPen(_color(t[color]), 1.2))
                    p.drawEllipse(QPointF(a, b), 3.8, 3.8)
                    if clipped:
                        _text(p, a, b - 9, "▲", t[color], "c")
                _text(p, x0 + 6, plot_top + 12 + 14 * line_index, f"━ {name}", t[color])
            step_x = _nice_step(xs[-1] - xs[0], 5)
            xv = math.ceil(xs[0] / step_x) * step_x
            while xv <= xs[-1] + 1e-9:
                _text(p, X(xv), plot_top + ph + 14, f"{xv:g}", t["muted"], "c")
                xv += step_x
            _text(p, x0 + cw / 2, plot_top + ph + 30, d["xlabel"], t["muted"], "c")
            if index == 1 and all(v is None for _, _, ys in series for v in ys):
                _text(p, x0 + cw / 2, plot_top + ph / 2, "未输入缆绳破断力，无法给出安全系数", t["muted"], "c")
        _text(p, w - 8, h - 8, "色条/圆点：绿 = 全部合格，橙 = 工作风合格但生存风或静风不合格，红 = 工作风不合格；黑色竖虚线 = 当前设计；▲ = 超出坐标范围",
              t["muted"], "r")


# ---------------------------------------------------------------- 6. 风速敏感性（仅用于 Word 报告）
class SensitivityCanvas(Canvas):
    """工作风按离地 10 m 风速缩放后的缆绳拉力、安全系数、净浮力、漂移与锚点角（2×3 小图，第 6 格为读图说明）。"""

    def __init__(self, min_height=320):
        super().__init__(min_height)

    def draw(self, p, t, w, h):
        d = self.data
        rows = d["rows"]
        xs = [r["speed_10"] for r in rows]
        if len(xs) < 2:
            return
        kg = KGF_PER_KN
        vlines = [(d["work_v10"], "work", f"工作风 {d['work_v10']:.1f}")]
        if d.get("max_v10") is not None and d["max_v10"] > 0:
            vlines.append((d["max_v10"], "bad", f"最大允许 {d['max_v10']:.1f}"))

        def column(key, factor=1.0):
            return [None if r[key] is None else r[key] * factor for r in rows]

        panels = [
            ("缆绳拉力 kgf", [("顶端拉力", "work", column("tension", kg)), ("阵风峰值", "surv", column("peak_tension", kg)),
                          ("锚点拉力", "ok", column("anchor_tension", kg))], [], None),
            ("安全系数", [("缆绳（阵风峰值）", "work", column("cable_sf")), ("膜材", "ok", column("film_sf"))],
             [(d["req_cable_sf"], "work", f"缆绳要求 {d['req_cable_sf']:g}"), (d["req_film_sf"], "ok", f"膜材要求 {d['req_film_sf']:g}")],
             6.0 * max(d["req_cable_sf"], d["req_film_sf"], 1.0)),
            ("净浮力（扣缆绳）kgf", [("锚点净浮力", "work", column("net_buoyancy"))], [(0.0, "bad", "")], None),
            ("水平漂移 m", [("向下风漂移", "work", column("drift"))], [], None),
            ("锚点悬链角 °", [("锚点角", "work", column("angle_deg"))], [(BOTTOM_ANGLE_WARNING_DEG, "warn", f"{BOTTOM_ANGLE_WARNING_DEG:g}° 提示线")], None),
        ]
        cols, gap = 3, 14
        cw, ch = (w - gap * (cols + 1)) / cols, (h - gap * 3) / 2
        for index, (title, series, refs, cap) in enumerate(panels):
            r, c = divmod(index, cols)
            self._panel(p, t, QRectF(gap + c * (cw + gap), gap + r * (ch + gap), cw, ch), title, xs, series, refs,
                        vlines, cap, shade_below_zero=index == 2)
        # 第 6 格：读图说明
        x0, y0 = gap + 2 * (cw + gap), gap + ch + gap
        metrics = QFontMetricsF(p.font())
        _text(p, x0, y0 + 12, "读图说明", t["fg"], bold=True)
        notes = [f"横轴：离地 10 m 平均风速 m/s（对应目标高度风速约为其 {d['ratio_target']:.2f} 倍）。",
                 f"蓝色虚线 = 当前设定的工作风（{d['work_v10']:.1f} m/s）"
                 + (f"；红色虚线 = 满足全部校核的最大允许风速（{d['max_v10']:.1f} m/s）。" if d.get("max_v10") else "。"),
                 "安全系数曲线应在虚线（要求值）之上；净浮力应大于 0（红色区域为拖地）。",
                 "曲线中断表示该风速下缆绳无法悬空（拖地），无平衡解。"]
        yy = y0 + 32
        for note in notes:
            for line in _wrap(note, metrics, cw - 6):
                _text(p, x0, yy, line, t["muted"])
                yy += 15
            yy += 4

    @staticmethod
    def _panel(p, t, rect, title, xs, series, refs, vlines, cap, shade_below_zero=False):
        ml, mr, mt, mb = 50, 10, 24, 30
        x0, y0 = rect.left() + ml, rect.top() + mt
        pw, ph = rect.width() - ml - mr, rect.height() - mt - mb
        if pw < 40 or ph < 40:
            return
        _text(p, rect.left() + 2, rect.top() + 8, title, t["fg"], bold=True)
        values = [v for _, _, ys in series for v in ys if v is not None] + [v for v, _, _ in refs]
        y_lo = min(values + [0.0])
        y_hi = max(values + [1e-9])
        if cap is not None:
            y_hi = min(y_hi, cap)
        pad = (y_hi - y_lo) * 0.1 or 1.0
        y_hi += pad
        y_lo = y_lo - pad if y_lo < 0 else 0.0
        x_lo, x_hi = xs[0], xs[-1]

        def X(x):
            return x0 + (x - x_lo) / (x_hi - x_lo) * pw

        def Y(v):
            return y0 + ph - (min(max(v, y_lo), y_hi) - y_lo) / (y_hi - y_lo) * ph

        p.fillRect(QRectF(x0, y0, pw, ph), _color(t["band"]))
        if shade_below_zero:
            p.fillRect(QRectF(x0, Y(0), pw, y0 + ph - Y(0)), _color(t["bad"], 38))
        step = _nice_step(y_hi - y_lo, 4)
        v = math.ceil(y_lo / step) * step
        while v <= y_hi:
            _dashed(p, x0, Y(v), x0 + pw, Y(v), t["grid"], 0.8)
            _text(p, x0 - 4, Y(v), f"{v:g}", t["muted"], "r")
            v += step
        step_x = _nice_step(x_hi - x_lo, 5)
        xv = math.ceil(x_lo / step_x) * step_x
        while xv <= x_hi + 1e-9:
            _text(p, X(xv), y0 + ph + 12, f"{xv:g}", t["muted"], "c")
            xv += step_x
        _text(p, x0 + pw / 2, y0 + ph + 25, "离地 10 m 风速 m/s", t["muted"], "c")
        for x, color, label in vlines:
            if x_lo <= x <= x_hi:
                _dashed(p, X(x), y0, X(x), y0 + ph, t[color], 1.2)
        for value, color, label in refs:
            _dashed(p, x0, Y(value), x0 + pw, Y(value), t[color], 1.4)
        placed = []
        for value, color, label in refs:
            if label:
                # 两条要求线过近时把后一个标签放到线下方，避免重叠
                dy = 10 if any(abs(Y(value) - other) < 16 for other in placed) else -8
                placed.append(Y(value) + dy)
                _text(p, x0 + pw - 2, Y(value) + dy, label, t[color], "r")
        for name, color, ys in series:
            segment = []
            p.setPen(QPen(_color(t[color]), 2.0))
            p.setBrush(Qt.NoBrush)
            for x, value in list(zip(xs, ys)) + [(None, None)]:
                if value is None:
                    if len(segment) > 1:
                        p.drawPolyline(QPolygonF(segment))
                    segment = []
                    continue
                segment.append(QPointF(X(x), Y(value)))
        if len(series) > 1:
            names = [f"━ {name}" for name, _, _ in series]
            box_w = max(QFontMetricsF(p.font()).horizontalAdvance(text) for text in names) + 10
            p.fillRect(QRectF(x0 + 2, y0 + 2, box_w, 16 * len(names) + 4), _color(t["bg"], 215))
            for line_index, (_, color, _) in enumerate(series):
                _text(p, x0 + 6, y0 + 12 + 16 * line_index, names[line_index], t[color])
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

        # 来风、风阻、向上合力、头锥合力箭头
        _arrow(p, x1 + 6, cy - hull_r * 0.8, tower_x - 16, cy - hull_r * 0.8, t["warn"], 2.2, 7.0)
        _text(p, x1 + 6, cy - hull_r * 0.8 - 12, f"迎风 {moor['speed']:.1f}m/s", t["warn"], "l", bold=True, size=8.2)
        hc = nose_x + hull_l * 0.45
        _arrow(p, hc, cy, hc + hull_l * 0.32, cy, t["warn"], 2.4, 8.0)
        _text(p, hc + hull_l * 0.32, cy - 12, f"风阻 {moor['drag'] * kg:.0f} kgf", t["warn"], "r", bold=True, size=8.5)
        lift_total = max(moor["net_lift"], 0.0) + moor["aero_lift"]
        _arrow(p, hc, cy, hc, max(38.0, cy - hull_r - 32.0), t["ok"], 2.4, 8.0)
        _text(p, hc + 6, max(42.0, cy - hull_r - 22.0), f"净浮力+升力 {lift_total * kg:.0f} kgf", t["ok"], "l", bold=True, size=8.5)
        _arrow(p, nose_x, cy, tower_x - 24, cy + 28, t["bad"], 2.6, 8.0)
        _text(p, tower_x - 26, cy + 40, f"头锥合力 {(moor['main_tension'] or 0.0) * kg:.0f} kgf", t["bad"], "r", bold=True, size=8.5)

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
                "1. 头锥迎风锚泊：飞艇绕锚泊塔自动对风（风标效应），由唯一金属头锥承受水平风阻与向上浮力/升力的合力。",
                f"2. 传力路径：头锥合力 R=√(D²+(B+L)²) → 头锥拉绳 → 头锥拉点（不均系数 K={d.get('k_unbalance', 1.25):g}）。",
                "3. 飞艇另备独立锚泊拉绳组，勾选后计入绳组重量。",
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
            ("最不利主绳 / 头锥合力", f"{(moor['main_tension'] or 0.0) * kg:.1f} kgf"),
        ]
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
        self.tabs = QTabWidget()
        for canvas, title in ((self.tether, "受力与姿态"), (self.mooring, "锚泊受力示意"), (self.shape, "外形示意"),
                              (self.wind, "风廓线与风级"), (self.budget, "浮力与重量"), (self.volume, "氦气与副气囊体积"),
                              (self.sweep_page(sweep_name), "选型曲线")):
            self.tabs.addTab(canvas, title)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.tabs)

    def sweep_page(self, sweep_name):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 4, 0, 0)
        row = QHBoxLayout()
        row.addWidget(QLabel(f"按{sweep_name}缩放，从"))
        self.low = QDoubleSpinBox()
        self.low.setRange(0.2, 0.95)
        self.low.setSingleStep(0.1)
        self.low.setValue(0.6)
        self.low.setSuffix(" ×")
        self.low.lineEdit().setObjectName("SweepLowLineEdit")
        row.addWidget(self.low)
        row.addWidget(QLabel("到"))
        self.high = QDoubleSpinBox()
        self.high.setRange(1.05, 5.0)
        self.high.setSingleStep(0.1)
        self.high.setValue(1.6)
        self.high.setSuffix(" ×")
        self.high.lineEdit().setObjectName("SweepHighLineEdit")
        row.addWidget(self.high)
        row.addWidget(QLabel(f"当前{sweep_name}（11 个点）"))
        self.button = QPushButton("计算选型曲线")
        self.button.setToolTip(f"依次改变{sweep_name}并完整计算，约需数秒；结束后界面输入恢复原值")
        self.button.clicked.connect(
            lambda: self.sweepRequested.emit(
                self.low.value(), self.high.value(),
                self.auto_cable.isChecked(), self.cable_category.currentText(),
            )
        )
        row.addWidget(self.button)
        row.addStretch(1)
        self.recommend_btn = QPushButton("智能协同选型推荐…")
        self.recommend_btn.setToolTip("按所选缆绳大类协同寻优尺寸/径长比与最轻合格缆绳，给出三套推荐方案并支持一键回填")
        self.recommend_btn.clicked.connect(lambda: self.sizingRequested.emit(self.cable_category.currentText()))
        row.addWidget(self.recommend_btn)
        layout.addLayout(row)

        row2 = QHBoxLayout()
        self.auto_cable = QCheckBox("自动匹配最轻合格缆绳")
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
        layout.addLayout(row2)

        layout.addWidget(self.sweep, 1)
        return page
