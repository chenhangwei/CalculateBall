"""PPT 研究报告生成器：将设计计算结果导出为高可视化、含动态流体/风场/系留/呼吸 GIF 与原生图表的 .pptx 演示文稿。

与界面无关（仅依赖 python-pptx、Pillow、PyQt5.QtGui 离屏绘图）；ctx 约定见 report_export.collect_context。
"""
import datetime
import io
import math

from PIL import Image
from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from aerostat_model import overall_status
from aerostat_physics import KGF_PER_KN, kn_to_kg
from aerostat_wind import MODE_TABLE, beaufort_level, beaufort_text, gradient_height, gust_factor
from report_docx import KIND_NAME, force_text, kgf, n, verdict_of

SLIDE_W = Inches(13.333)
SLIDE_H = Inches(7.5)
FONT_NAME = "Microsoft YaHei"

# ---------------------------------------------------------------- 色彩系统
NAVY = RGBColor(0x0D, 0x1F, 0x3C)
SLATE_DARK = RGBColor(0x1E, 0x3A, 0x5F)
BLUE = RGBColor(0x19, 0x76, 0xD2)
CYAN = RGBColor(0x00, 0xAC, 0xC1)
TEAL = RGBColor(0x00, 0x89, 0x7B)
SKY = RGBColor(0x4F, 0xC3, 0xF7)
GREEN = RGBColor(0x2E, 0x7D, 0x32)
GREEN_BG = RGBColor(0xE8, 0xF5, 0xE9)
AMBER = RGBColor(0xEF, 0x6C, 0x00)
AMBER_BG = RGBColor(0xFF, 0xF3, 0xE0)
RED = RGBColor(0xC6, 0x28, 0x28)
RED_BG = RGBColor(0xFF, 0xEB, 0xEE)
BG_LIGHT = RGBColor(0xF4, 0xF7, 0xFB)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
BORDER = RGBColor(0xD7, 0xE0, 0xEC)
ROW_ALT = RGBColor(0xF8, 0xFA, 0xFC)
TEXT_DARK = RGBColor(0x1E, 0x29, 0x3B)
TEXT_MUTED = RGBColor(0x64, 0x74, 0x8B)

VERDICT_STYLE = {
    "合格": (GREEN, GREEN_BG),
    "不合格": (RED, RED_BG),
    "未校核": (AMBER, AMBER_BG),
    "提示": (AMBER, AMBER_BG),
}


# ---------------------------------------------------------------- 底层绘图工具（GIF 动态图）
def _qc(hex_str, alpha=255):
    c = QColor(hex_str)
    c.setAlpha(alpha)
    return c


def _qtext(p, x, y, text, color, align="l", bold=False, size=10.0):
    p.save()
    font = QFont(FONT_NAME)
    font.setPointSizeF(size)
    font.setBold(bold)
    p.setFont(font)
    fm = QFontMetricsF(font)
    w = fm.horizontalAdvance(text)
    left = x if align == "l" else (x - w / 2 if align == "c" else x - w)
    p.setPen(_qc(color) if isinstance(color, str) else color)
    p.drawText(QPointF(left, y + fm.ascent() - fm.height() / 2), text)
    p.restore()


def _qarrow(p, x1, y1, x2, y2, color, width=2.2, head=8.0, alpha=255):
    p.save()
    col = _qc(color, alpha) if isinstance(color, str) else color
    p.setPen(QPen(col, width, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
    ang = math.atan2(y2 - y1, x2 - x1)
    tip = QPolygonF([
        QPointF(x2, y2),
        QPointF(x2 - head * math.cos(ang - 0.42), y2 - head * math.sin(ang - 0.42)),
        QPointF(x2 - head * math.cos(ang + 0.42), y2 - head * math.sin(ang + 0.42)),
    ])
    p.setBrush(col)
    p.setPen(Qt.NoPen)
    p.drawPolygon(tip)
    p.restore()


def _qimage_to_pil(qimg):
    """将 QImage (ARGB32) 高效转为 PIL RGB Image。"""
    qimg = qimg.convertToFormat(QImage.Format_RGBA8888)
    ptr = qimg.bits()
    ptr.setsize(qimg.byteCount())
    return Image.frombuffer("RGBA", (qimg.width(), qimg.height()), bytes(ptr), "raw", "RGBA", 0, 1).convert("RGB")


def _render_gif(width, height, frames, draw_fn, duration_ms=240):
    pil_frames = []
    for idx in range(frames):
        img = QImage(width, height, QImage.Format_ARGB32)
        img.fill(QColor("#ffffff"))
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        draw_fn(p, width, height, idx / frames)
        p.end()
        pil_frames.append(_qimage_to_pil(img).quantize(colors=128, method=Image.Quantize.FASTOCTREE))
    buf = io.BytesIO()
    pil_frames[0].save(
        buf, format="GIF", save_all=True, append_images=pil_frames[1:],
        duration=duration_ms, loop=0, optimize=True,
    )
    return buf.getvalue()


# ---------------------------------------------------------------- 4 类物理动态图
def _airship_profile_fn(shape, scale):
    """返回与选型线型 100% 一致的缩放后艇身半径函数 prof(xx_scaled) 及轮廓采样点列表 [(xx, rr), ...]。"""
    a1_raw = max(float(shape.get("a1", 9.0)), 1e-6)
    a2_raw = max(float(shape.get("a2", 18.0)), 1e-6)
    b_raw = max(float(shape.get("b", 4.0)), 1e-6)
    hull_pts = shape.get("hull_pts")
    if not hull_pts or len(hull_pts) < 2:
        from Airship import Airship
        length = a1_raw + a2_raw
        prof_name = shape.get("hull_profile", shape.get("profile", "两段半椭球（通用·系留/飞行）"))
        ship = Airship(length, (2.0 * b_raw) / length, a1_raw / length, 16, 0.04, profile=prof_name)
        hull_pts = ship.profile_points(121)
    scaled_pts = [(float(x) * scale, float(r) * scale) for x, r in hull_pts]
    xs = [pt[0] for pt in scaled_pts]
    rs = [pt[1] for pt in scaled_pts]

    def prof(xx):
        if xx <= xs[0] or xx >= xs[-1]:
            return 0.0
        # 二分查找线性插值
        lo, hi = 0, len(xs) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if xs[mid] <= xx:
                lo = mid
            else:
                hi = mid
        x1, x2 = xs[lo], xs[hi]
        if x2 <= x1:
            return rs[lo]
        return rs[lo] + (rs[hi] - rs[lo]) * (xx - x1) / (x2 - x1)

    return prof, scaled_pts


def make_flow_aero_gif(ctx, width=780, height=450, frames=30):
    """动态图 1：流体绕流流线、尾流涡旋与气动力矢量脉动。"""
    is_sphere = ctx["kind"] == "Sphere"
    shape = ctx["geometry"]["shape"]
    drag_info = ctx.get("drag") or {}
    drag_res = drag_info.get("result")
    cd = drag_info.get("used", getattr(drag_res, "cd", 0.47) if drag_res else 0.47)
    re = getattr(drag_res, "reynolds", 0.0) if drag_res else 0.0
    regime = getattr(drag_res, "regime", "湍流") if drag_res else "湍流"
    work = ctx["res"]["work"]
    speed = work["wind"]["speed_target"]
    q_pa = work["wind"]["pressure_target_kpa"] * 1000.0
    fd_kgf = kgf(work["body_drag"]) or 0.0
    fl_kgf = kgf(work["aero_lift"]) or 0.0
    aoa_deg = 0.0
    if not is_sphere:
        aoa_raw = work.get("trim_aoa_deg")
        if aoa_raw is None:
            aoa_raw = (ctx["geometry"].get("tail_panel") or {}).get("aoa", 0.0)
        aoa_deg = float(aoa_raw or 0.0)
    show_aoa = (not is_sphere) and (abs(aoa_deg) > 0.05 or fl_kgf > 0.1)
    vis_aoa_deg = math.copysign(min(max(abs(aoa_deg), 5.0), 18.0), aoa_deg if abs(aoa_deg) > 0.05 else 1.0) if show_aoa else 0.0

    def draw(p, w, h, phase):
        # 渐变背景（流场风洞感）
        grad = QLinearGradient(0, 0, w, 0)
        grad.setColorAt(0.0, QColor("#eef5fc"))
        grad.setColorAt(0.5, QColor("#f7fbff"))
        grad.setColorAt(1.0, QColor("#eef3f9"))
        p.fillRect(QRectF(0, 0, w, h), grad)

        # 顶部信息栏（左右分栏留足间距，避免重叠）
        p.fillRect(QRectF(0, 0, w, 34), _qc("#0d1f3c"))
        aoa_hdr = f"   α = {aoa_deg:.1f}°" if show_aoa else ""
        _qtext(p, 14, 17, f"流体绕流与气动载荷仿真  |  V = {speed:.1f} m/s   q = {q_pa:.0f} Pa   CD = {cd:.3f}{aoa_hdr}",
               "#ffffff", "l", True, 9.2)
        short_regime = regime.split("（", 1)[0] if "（" in regime else regime
        _qtext(p, w - 14, 17, f"Re = {re:.2e}（{short_regime}）", "#4fc3f7", "r", True, 8.8)

        cx, cy = w * 0.46, h * 0.54
        if is_sphere:
            rx, ry = 82.0, 82.0 * (shape["a"] / max(shape["b"], 0.1))
            ry = min(max(ry, 55.0), 100.0)
            r_eff = max(rx, ry)
        else:
            length = shape["a1"] + shape["a2"]
            scale = min(290.0 / max(length, 1.0), 85.0 / max(shape["b"], 0.1))
            a1, a2, b = shape["a1"] * scale, shape["a2"] * scale, shape["b"] * scale
            r_eff = b

        # 绕流流线 + 流动粒子（势流绕圆柱/椭球近似）
        stream_offsets = [-150, -118, -86, -54, -24, 24, 54, 86, 118, 150]
        for s_idx, y_off in enumerate(stream_offsets):
            pts = []
            n_pts = 48
            for i in range(n_pts + 1):
                x = 24 + (w - 48) * (i / n_pts)
                dx = x - cx
                dist2 = dx * dx + y_off * y_off + 1e-6
                # 偶极子绕流偏移 + 尾流轻微波动
                wake = 0.0
                if dx > 0:
                    wake = 6.0 * math.sin(0.045 * dx - 2 * math.pi * phase + s_idx) * math.exp(-abs(y_off) / (r_eff * 1.4)) * min(dx / 120.0, 1.0)
                deflect = y_off * (1.0 + (r_eff * r_eff * 0.85) / max(dist2, r_eff * r_eff * 0.9)) + wake
                if is_sphere:
                    y_s = cy + deflect * (0.85 if abs(y_off) > r_eff else 1.0)
                    # 防止穿入球体内部
                    if abs(dx) < rx * 1.05:
                        lim = math.sqrt(max(1.0 - (dx / (rx * 1.06)) ** 2, 0.0)) * (ry * 1.08)
                        if abs(y_s - cy) < lim:
                            y_s = cy + math.copysign(lim + 3, y_off)
                else:
                    y_s = cy + deflect * 0.78
                    if -a1 * 1.05 < dx < a2 * 1.05:
                        aa = a1 * 1.05 if dx < 0 else a2 * 1.05
                        lim = b * 1.08 * math.sqrt(max(1.0 - (dx / aa) ** 2, 0.0))
                        if abs(y_s - cy) < lim:
                            y_s = cy + math.copysign(lim + 3, y_off)
                pts.append(QPointF(x, y_s))

            p.setPen(QPen(_qc("#1976d2", 95), 1.5))
            p.setBrush(Qt.NoBrush)
            p.drawPolyline(QPolygonF(pts))

            # 沿流线运动的粒子（3 个/条）
            for k in range(3):
                t_pos = (phase + k / 3.0 + s_idx * 0.07) % 1.0
                idx_f = t_pos * n_pts
                i0 = min(int(idx_f), n_pts - 1)
                frac = idx_f - i0
                px = pts[i0].x() * (1 - frac) + pts[i0 + 1].x() * frac
                py = pts[i0].y() * (1 - frac) + pts[i0 + 1].y() * frac
                # 速度越快颜色越偏青绿/橙
                near_crest = math.exp(-((px - cx) / max(r_eff * 1.4, 40)) ** 2)
                p_col = "#00acc1" if near_crest > 0.45 else "#1976d2"
                p.setBrush(_qc(p_col, 220))
                p.setPen(Qt.NoPen)
                p.drawEllipse(QPointF(px, py), 3.6, 3.6)

        # 绘制浮空器本体
        if is_sphere:
            body = QPainterPath()
            body.addEllipse(QRectF(cx - rx, cy - ry, 2 * rx, 2 * ry))
            bg_grad = QLinearGradient(cx - rx, cy - ry, cx + rx, cy + ry)
            bg_grad.setColorAt(0.0, QColor("#b2dfdb"))
            bg_grad.setColorAt(1.0, QColor("#4db6ac"))
            p.setBrush(bg_grad)
            p.setPen(QPen(_qc("#0d1f3c"), 2.2))
            p.drawPath(body)
        else:
            p.save()
            p.translate(cx, cy)
            if show_aoa:
                # Qt 坐标系 y 向下：机头在 -x 侧，顺时针旋转 (+vis_aoa_deg) 使机头抬头呈正迎角
                p.rotate(vis_aoa_deg)
            hull_pts = shape.get("hull_pts")
            if hull_pts and len(hull_pts) >= 2:
                scaled_pts = [(xx * scale, rr * scale) for xx, rr in hull_pts]
            else:
                from Airship import Airship
                prof_name = shape.get("hull_profile", shape.get("profile", "两段半椭球（通用·系留/飞行）"))
                sh_l = shape["a1"] + shape["a2"]
                sh_obj = Airship(sh_l, (2.0 * shape["b"]) / max(sh_l, 1e-9), shape["a1"] / max(sh_l, 1e-9), 16, 0.04, profile=prof_name)
                scaled_pts = [(xx * scale, rr * scale) for xx, rr in sh_obj.profile_points(121)]
            hull = QPainterPath()
            hull.moveTo(scaled_pts[0][0], 0.0)
            for xx, yy in scaled_pts:
                hull.lineTo(xx, -yy)
            for xx, yy in reversed(scaled_pts):
                hull.lineTo(xx, yy)
            hull.closeSubpath()
            # 尾翼
            fin_h = b * 0.95
            for sign in (-1, 1):
                fin = QPolygonF([
                    QPointF(a2 * 0.52, sign * b * 0.65),
                    QPointF(a2 * 0.68, sign * (b * 0.65 + fin_h)),
                    QPointF(a2 * 0.90, sign * (b * 0.65 + fin_h)),
                    QPointF(a2 * 0.94, sign * b * 0.28),
                ])
                p.setBrush(_qc("#ffb74d", 220))
                p.setPen(QPen(_qc("#0d1f3c"), 1.6))
                p.drawPolygon(fin)
            bg_grad = QLinearGradient(-a1, -b, a2, b)
            bg_grad.setColorAt(0.0, QColor("#b2dfdb"))
            bg_grad.setColorAt(1.0, QColor("#4db6ac"))
            p.setBrush(bg_grad)
            p.setPen(QPen(_qc("#0d1f3c"), 2.2))
            p.drawPath(hull)
            # 艇体纵轴虚线（迎角参考线）
            if show_aoa:
                p.setPen(QPen(_qc("#ef6c00", 220), 1.8, Qt.DashLine))
                p.drawLine(QPointF(-a1 - 72, 0.0), QPointF(a2 + 24, 0.0))
            p.restore()

            # 水平来流参考线 + 迎角 α 圆弧标注
            if show_aoa:
                p.setPen(QPen(_qc("#0277bd", 200), 1.6, Qt.DashLine))
                p.drawLine(QPointF(max(cx - a1 - 95, 22), cy), QPointF(cx + a2 + 12, cy))
                _qarrow(p, max(cx - a1 - 95, 24), cy, max(cx - a1 - 50, 66), cy, "#0277bd", 2.2, 7)
                _qtext(p, max(cx - a1 - 92, 24), cy + 16, f"水平来流 V∞", "#0277bd", "l", True, 8.6)
                r_arc = a1 + 42.0
                arc_rect = QRectF(cx - r_arc, cy - r_arc, 2 * r_arc, 2 * r_arc)
                p.setPen(QPen(_qc("#ef6c00"), 2.2))
                p.setBrush(Qt.NoBrush)
                # Qt drawArc 角度：180° 为 -x 水平向左，顺时针向上为负跨度 (-vis_aoa_deg)
                p.drawArc(arc_rect, int(180 * 16), int(-vis_aoa_deg * 16))
                mid_rad = math.radians(vis_aoa_deg * 0.5)
                lbl_x = cx - (r_arc + 10) * math.cos(mid_rad)
                lbl_y = cy - (r_arc + 10) * math.sin(mid_rad) - 10
                _qtext(p, max(lbl_x, 22), lbl_y, f"迎角 α = {aoa_deg:.1f}°", "#e65100", "r" if lbl_x > 140 else "l", True, 9.6)

        # 脉动气动力矢量
        pulse = 1.0 + 0.12 * math.sin(2 * math.pi * phase)
        drag_start_x = cx + (rx if is_sphere else a2) + 8
        _qarrow(p, drag_start_x, cy, drag_start_x + 76 * pulse, cy, "#c62828", 3.2, 10)
        _qtext(p, drag_start_x + 8, cy - 16, f"风阻 FD = {fd_kgf:.1f} kgf", "#c62828", "l", True, 10.5)

        if fl_kgf > 0.1:
            lift_start_y = cy - (ry if is_sphere else b) - 10
            _qarrow(p, cx, lift_start_y, cx, lift_start_y - 52 * pulse, "#2e7d32", 3.0, 9)
            _qtext(p, cx + 8, lift_start_y - 36, f"气动升力 FL = {fl_kgf:.1f} kgf（迎角 α 产生）", "#2e7d32", "l", True, 9.6)

        # 底部图例
        _qtext(p, 16, h - 16,
               "● 蓝/青粒子：绕流流线" + ("   -- 橙虚线：艇体纵轴（迎角 α）" if show_aoa else ""),
               "#00838f", "l", True, 8.8)
        _qtext(p, w - 16, h - 16, "■ 红：风阻 FD   ■ 绿：气动升力 FL" if fl_kgf > 0.1 else "■ 红色箭头：气动阻力脉动（工作风）",
               "#c62828", "r", True, 8.8)

    return _render_gif(width, height, frames, draw)


def make_wind_gust_gif(ctx, width=780, height=450, frames=30):
    """动态图 2：高空风速廓线（实测/GB 50009 边界层+梯度风层）与阵风脉动包络。"""
    inp = ctx["inp"]
    work_w = ctx["res"]["work"]["wind"]
    surv_w = ctx["res"]["survival"]["wind"]
    target_h = inp.target_height
    z_max = max(target_h * 1.2, 50.0)
    v10_w, vt_w, beta_w = work_w["speed_10"], work_w["speed_target"], work_w["gust_target"]
    v10_s, vt_s, beta_s = surv_w["speed_10"], surv_w["speed_target"], surv_w["gust_target"]
    work_prof = inp.work_wind
    surv_prof = inp.survival_wind or inp.work_wind
    zg = gradient_height(inp.terrain) if (work_prof is not None and work_prof.mode != MODE_TABLE) else None

    def v_mean(prof, fallback_v, z):
        return prof.speed(z) if prof is not None else fallback_v

    def g_at(z):
        if inp.gust_override is not None:
            return max(float(inp.gust_override), 1.0)
        return gust_factor(z, inp.terrain, inp.free_turbulence)

    samples_z = [z_max * i / 48 for i in range(49)]
    v_max = max(
        max(v_mean(surv_prof, vt_s, z) * math.sqrt(g_at(z)) for z in samples_z),
        max(v_mean(work_prof, vt_w, z) * math.sqrt(g_at(z)) for z in samples_z),
        10.0,
    ) * 1.12

    def draw(p, w, h, phase):
        p.fillRect(QRectF(0, 0, w, h), _qc("#ffffff"))
        p.fillRect(QRectF(0, 0, w, 34), _qc("#0d1f3c"))
        _qtext(p, 14, 17, f"高空风场廓线与阵风脉动  |  目标高度 {target_h:.0f} m   工作阵风系数 β = {beta_w:.2f}",
               "#ffffff", "l", True, 9.5)

        ml, mr, mt, mb = 64, 30, 52, 46
        aw, ah = w - ml - mr, h - mt - mb

        def X(v):
            return ml + (v / v_max) * aw

        def Y(z):
            return mt + ah - (z / z_max) * ah

        # 网格
        for i in range(5):
            zz = z_max * i / 4
            p.setPen(QPen(_qc("#e2e8f0"), 1.0, Qt.DashLine))
            p.drawLine(QPointF(ml, Y(zz)), QPointF(ml + aw, Y(zz)))
            _qtext(p, ml - 8, Y(zz), f"{zz:.0f}m", "#64748b", "r", False, 8.5)
        for i in range(6):
            vv = v_max * i / 5
            p.setPen(QPen(_qc("#e2e8f0"), 1.0, Qt.DashLine))
            p.drawLine(QPointF(X(vv), mt), QPointF(X(vv), mt + ah))
            _qtext(p, X(vv), mt + ah + 14, f"{vv:.0f}", "#64748b", "c", False, 8.5)

        # 动态阵风脉动包络（工作风，使用真实的随高度变化阵风系数）
        pulse = 0.5 + 0.5 * math.sin(2 * math.pi * phase)
        poly_env = [QPointF(X(v_mean(work_prof, vt_w, z)), Y(z)) for z in samples_z]
        for z in reversed(samples_z):
            gust_mult = 1.0 + (math.sqrt(g_at(z)) - 1.0) * pulse
            poly_env.append(QPointF(X(v_mean(work_prof, vt_w, z) * gust_mult), Y(z)))
        p.setBrush(_qc("#1976d2", 55))
        p.setPen(Qt.NoPen)
        p.drawPolygon(QPolygonF(poly_env))

        # 生存风 & 工作风廓线（平均实线 + 阵风峰值虚线）
        for prof, fb_v, col in ((surv_prof, vt_s, "#c62828"), (work_prof, vt_w, "#1976d2")):
            pts = [QPointF(X(v_mean(prof, fb_v, z)), Y(z)) for z in samples_z]
            p.setPen(QPen(_qc(col), 2.5))
            p.setBrush(Qt.NoBrush)
            p.drawPolyline(QPolygonF(pts))
            g_pts = [QPointF(X(v_mean(prof, fb_v, z) * math.sqrt(g_at(z))), Y(z)) for z in samples_z]
            p.setPen(QPen(_qc(col, 165), 1.5, Qt.DashLine))
            p.drawPolyline(QPolygonF(g_pts))

        # 脉动风速箭头
        for frac in (0.25, 0.5, 0.75, 1.0):
            zz = target_h * frac
            vv_now = v_mean(work_prof, vt_w, zz) * (1.0 + (math.sqrt(g_at(zz)) - 1.0) * pulse)
            _qarrow(p, ml + 4, Y(zz), X(vv_now), Y(zz), "#00acc1", 2.4, 8, 210)

        # 梯度风高度线
        if zg and 0 < zg < z_max * 0.95:
            shear = getattr(work_prof, "upper_shear", 0.0) if work_prof is not None else 0.0
            p.setPen(QPen(_qc("#94a3b8"), 1.1, Qt.DashLine))
            p.drawLine(QPointF(ml, Y(zg)), QPointF(ml + aw, Y(zg)))
            zg_txt = (f"梯度风高度 zg={zg:.0f}m（以上高空风切变 {shear:+.1f} m/s/km）"
                      if abs(shear) > 1e-9 else f"梯度风高度 zg={zg:.0f}m（以上平均风速恒定，阵风仍衰减）")
            _qtext(p, ml + 8, Y(zg) - 10, zg_txt, "#64748b", "l", False, 8.2)

        # 目标高度线
        p.setPen(QPen(_qc("#ef6c00"), 1.4, Qt.DashLine))
        p.drawLine(QPointF(ml, Y(target_h)), QPointF(ml + aw, Y(target_h)))
        _qtext(p, ml + aw - 6, Y(target_h) - 10, f"目标高度 {target_h:.0f} m: 工作 {vt_w:.1f} m/s · 生存 {vt_s:.1f} m/s",
               "#ef6c00", "r", True, 9.0)

        # 轴线与图例
        p.setPen(QPen(_qc("#1e293b"), 1.6))
        p.drawLine(QPointF(ml, mt), QPointF(ml, mt + ah))
        p.drawLine(QPointF(ml, mt + ah), QPointF(ml + aw, mt + ah))
        _qtext(p, ml + aw / 2, h - 14, "实线：平均风速 (m/s) ｜ 虚线：阵风峰值风速 (m/s)", "#475569", "c", True, 9.0)
        _qtext(p, ml + 14, mt + 12, f"━ 工作风 ({v10_w:.1f} m/s @10m)", "#1976d2", "l", True, 9.5)
        _qtext(p, ml + 210, mt + 12, f"━ 生存风 ({v10_s:.1f} m/s @10m)", "#c62828", "l", True, 9.5)

    return _render_gif(width, height, frames, draw)


def make_tether_motion_gif(ctx, width=780, height=450, frames=30):
    """动态图 3：系留姿态随阵风摆动与受力平衡动态演示。"""
    work = ctx["res"]["work"]
    mean = work["mean"]
    peak = work.get("peak") or {}
    target_h = ctx["inp"].target_height
    flyable = mean["flyable"]
    peak_flyable = peak.get("flyable", flyable)
    base_drift = mean["drift"] if flyable else target_h * 0.45
    base_h = work["height"] if flyable else target_h * 0.5
    angle_deg = mean["angle_deg"] if flyable else 0.0
    fd_kgf = kgf(work["body_drag"]) or 0.0
    fnet_kgf = kn_to_kg(mean["net_buoyancy"]) if flyable else 0.0
    t_peak_kgf = kgf(work["peak_tension"]) or 0.0

    def draw(p, w, h, phase):
        p.fillRect(QRectF(0, 0, w, h), _qc("#f8fbff"))
        p.fillRect(QRectF(0, 0, w, 34), _qc("#0d1f3c"))
        if not flyable:
            status = "⚠ 缆绳底部拖地（净浮力不足）"
        elif not peak_flyable:
            status = f"漂移 {base_drift:.0f} m · 锚点角 {angle_deg:.1f}° · ⚠ 阵风下底部拖地"
        else:
            status = f"漂移 {base_drift:.0f} m · 锚点角 {angle_deg:.1f}° · 峰值拉力 {t_peak_kgf:.0f} kgf"
        _qtext(p, 14, 17, f"系留动态平衡与阵风摆动  |  {status}", "#ffffff", "l", True, 9.8)

        ml, mr, mt, mb = 85, 95, 55, 52
        aw, ah = w - ml - mr, h - mt - mb
        y0 = mt + ah
        sway = math.sin(2 * math.pi * phase)  # -1 .. +1
        drift_max = max(base_drift * 1.25, target_h * 0.6, 10.0)
        z_max = max(base_h * 1.22, target_h * 1.15, 10.0)

        def X(x):
            return ml + (x / drift_max) * aw

        def Y(z):
            return y0 - (z / z_max) * ah

        # 地面
        p.fillRect(QRectF(0, y0, w, 8), _qc("#8d6e63"))
        # 锚点
        ax, ay = X(0), y0
        p.setBrush(_qc("#0d1f3c"))
        p.setPen(Qt.NoPen)
        p.drawPolygon(QPolygonF([QPointF(ax, ay), QPointF(ax - 8, ay + 12), QPointF(ax + 8, ay + 12)]))
        _qtext(p, ax, ay + 24, "锚点", "#475569", "c", True, 9.0)

        # 动态风箭头
        for i, fz in enumerate((0.3, 0.6, 0.9)):
            yy = Y(z_max * fz)
            shift = 12 * ((phase + i * 0.25) % 1.0)
            _qarrow(p, 16 + shift, yy, 68 + shift, yy, "#00acc1", 2.2, 7, 190)

        # 浮空器位置随阵风微幅摆动
        cur_drift = base_drift * (1.0 + 0.08 * sway)
        cur_h = base_h * (1.0 - 0.03 * sway)
        bx, by = X(cur_drift), Y(cur_h)

        # 悬链线轨迹（平均风拖地或阵风峰值拖地时显示贴地拖行高亮段）
        dragging_now = (not flyable) or (not peak_flyable and sway > 0.20)
        if dragging_now:
            drag_frac = 0.36 if not flyable else 0.14 + 0.24 * max((sway - 0.20) / 0.80, 0.0)
            lift_x = ax + (bx - ax) * drag_frac
            gy = y0 - 2.0
            p.setPen(QPen(_qc("#c62828", 85), 7.5, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(ax, gy), QPointF(lift_x, gy))
            p.setPen(QPen(_qc("#c62828"), 3.0, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(ax, gy), QPointF(lift_x, gy))
            cable_path = QPainterPath()
            cable_path.moveTo(lift_x, gy)
            ctrl_x = lift_x + (bx - lift_x) * 0.55
            ctrl_y = gy
            cable_path.quadTo(ctrl_x, ctrl_y, bx, by)
            p.setPen(QPen(_qc("#c62828"), 2.8))
            p.setBrush(Qt.NoBrush)
            p.drawPath(cable_path)
            _qtext(p, (ax + lift_x) * 0.5, gy - 14,
                   "⚠ 阵风峰值底部拖地" if flyable else "⚠ 缆绳底部拖地", "#c62828", "c", True, 9.2)
        else:
            cable_path = QPainterPath()
            cable_path.moveTo(ax, ay)
            ctrl_x = ax + (bx - ax) * 0.58
            ctrl_y = ay - (ay - by) * 0.34
            cable_path.quadTo(ctrl_x, ctrl_y, bx, by)
            p.setPen(QPen(_qc("#1976d2"), 3.0))
            p.setBrush(Qt.NoBrush)
            p.drawPath(cable_path)

        # 浮空器图标
        rx, ry = (24, 24) if ctx["kind"] == "Sphere" else (34, 16)
        p.setBrush(_qc("#4db6ac", 210))
        p.setPen(QPen(_qc("#0d1f3c"), 2.0))
        p.drawEllipse(QPointF(bx, by), rx, ry)

        # 三力矢量
        _qarrow(p, bx, by - ry, bx, by - ry - 48, "#2e7d32", 2.8, 9)
        _qtext(p, bx + 6, by - ry - 40, f"净浮力 {fnet_kgf:.0f} kgf", "#2e7d32", "l", True, 9.5)
        _qarrow(p, bx + rx, by, bx + rx + 54 * (1 + 0.1 * sway), by, "#c62828", 2.8, 9)
        _qtext(p, bx + rx + 6, by - 14, f"风阻 {fd_kgf:.0f} kgf", "#c62828", "l", True, 9.5)
        if flyable:
            ang_rad = math.atan2(by - ctrl_y, bx - ctrl_x)
            _qarrow(p, bx, by, bx - 46 * math.cos(ang_rad), by - 46 * math.sin(ang_rad), "#ef6c00", 2.6, 8)
            _qtext(p, bx - 12, by + 26, f"拉力 T = {t_peak_kgf:.0f} kgf", "#ef6c00", "r", True, 9.5)

            # 锚点角弧线
            p.setPen(QPen(_qc("#1976d2"), 1.6))
            p.drawArc(QRectF(ax - 32, ay - 32, 64, 64), 0, int(angle_deg * 16))
            _qtext(p, ax + 40, ay - 12, f"{angle_deg:.1f}°", "#1976d2", "l", True, 9.5)

    return _render_gif(width, height, frames, draw)


def make_gas_breathing_gif(ctx, width=780, height=450, frames=40):
    """动态图 4：囊体热胀冷缩与副气囊呼吸循环（双段节拍：稳态驻留对齐 + 过渡呼吸演示）。"""
    states = ctx["res"]["gas"].get("volume_states") or []
    vol = max(ctx["geometry"]["volume"], 1.0)
    aux_cap = max(ctx["res"]["gas"].get("aux_volume", 0.0), 0.0)
    is_sphere = ctx["kind"] == "Sphere"
    shape = ctx["geometry"]["shape"]
    if not states:
        states = [{"label": "工作状态", "helium": vol * 0.8, "air": vol * 0.2, "fill": 0.8}]
    # 每个工况分配固定 8 帧（5 帧稳态驻留 + 3 帧平滑呼吸过渡），确保节拍清晰且每项均精确对齐
    frames_per_state = 8
    total_frames = max(frames_per_state * len(states), 16)

    def draw(p, w, h, phase):
        p.fillRect(QRectF(0, 0, w, h), _qc("#f8fbff"))
        p.fillRect(QRectF(0, 0, w, 34), _qc("#0d1f3c"))

        # 双段节拍：t ∈ [0, 0.55) 稳态驻留（左右数值 100% 精确一致）；t ∈ [0.55, 1.0) 呼吸过渡至下一工况
        pos = phase * len(states)
        i0 = int(pos) % len(states)
        i1 = (i0 + 1) % len(states)
        t = pos - int(pos)
        s0, s1 = states[i0], states[i1]
        hold_frac = 0.55
        in_transition = (len(states) > 1) and (t >= hold_frac)
        if in_transition:
            u_raw = (t - hold_frac) / (1.0 - hold_frac)
            u = u_raw * u_raw * (3.0 - 2.0 * u_raw)  # smoothstep
        else:
            u = 0.0

        he_v = s0["helium"] * (1.0 - u) + s1["helium"] * u
        air_v = s0["air"] * (1.0 - u) + s1["air"] * u
        fill = s0["fill"] * (1.0 - u) + s1["fill"] * u
        air_ratio = min(max(air_v / vol, 0.0), 0.80)
        delta_air = s1["air"] - s0["air"]

        if in_transition:
            hdr_state = f"过渡中：{s0['label']} → {s1['label']}"
        else:
            hdr_state = f"当前工况：{s0['label']}"
        _qtext(p, 14, 17, f"囊体热胀冷缩与副气囊呼吸循环  |  {hdr_state}", "#ffffff", "l", True, 9.2)

        # 绘制剖面（球体为椭圆，飞艇严格采用选型线型 hull_pts / Airship.radius_at + 尾翼）
        if is_sphere:
            cx, cy = w * 0.38, h * 0.54
            rx, ry = 125.0, 115.0
            body = QPainterPath()
            body.addEllipse(QRectF(cx - rx, cy - ry, 2 * rx, 2 * ry))
            p.save()
            p.setClipPath(body)
            p.fillRect(QRectF(cx - rx, cy - ry, 2 * rx, 2 * ry), _qc("#80cbc4", 185))
            air_h = 2 * ry * (air_ratio ** 0.72)
            crown_y = cy + ry - air_h
            edge_y = min(cy + ry - air_h * 0.52, cy + ry * 0.94)
            arch = QPainterPath()
            arch.moveTo(cx - rx * 1.05, edge_y)
            arch.quadTo(cx, crown_y - (edge_y - crown_y) * 0.85, cx + rx * 1.05, edge_y)
            arch_fill = QPainterPath(arch)
            arch_fill.lineTo(cx + rx * 1.05, cy + ry * 1.1)
            arch_fill.lineTo(cx - rx * 1.05, cy + ry * 1.1)
            arch_fill.closeSubpath()
            p.fillPath(arch_fill, _qc("#4fc3f7", 210))
            p.setPen(QPen(_qc("#0d1f3c", 180), 2.0, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawPath(arch)
            p.restore()
            p.setPen(QPen(_qc("#0d1f3c"), 2.4))
            p.setBrush(Qt.NoBrush)
            p.drawPath(body)
            bottom_y = cy + ry
        else:
            a1_raw = max(shape.get("a1", 9.0), 1.0)
            a2_raw = max(shape.get("a2", 18.0), 1.0)
            b_raw = max(shape.get("b", 4.0), 0.5)
            scale = min(400.0 / (a1_raw + a2_raw), 100.0 / b_raw)
            a1, a2, b = a1_raw * scale, a2_raw * scale, b_raw * scale
            cx, cy = w * 0.36 - (a2 - a1) * 0.28, h * 0.53
            prof, scaled_pts = _airship_profile_fn(shape, scale)

            body = QPainterPath()
            body.moveTo(cx + scaled_pts[0][0], cy)
            for xx, rr in scaled_pts:
                body.lineTo(cx + xx, cy - rr)
            for xx, rr in reversed(scaled_pts):
                body.lineTo(cx + xx, cy + rr)
            body.closeSubpath()

            # 尾翼（贴合真实艇身线型）
            fin_h = b * 0.85
            for sign in (-1, 1):
                fin = QPolygonF([
                    QPointF(cx + a2 * 0.52, cy + sign * prof(a2 * 0.52)),
                    QPointF(cx + a2 * 0.68, cy + sign * (prof(a2 * 0.55) + fin_h)),
                    QPointF(cx + a2 * 0.90, cy + sign * (prof(a2 * 0.55) + fin_h)),
                    QPointF(cx + a2 * 0.94, cy + sign * prof(a2 * 0.94)),
                ])
                p.setBrush(_qc("#ffb74d", 200))
                p.setPen(QPen(_qc("#0d1f3c"), 1.6))
                p.drawPolygon(fin)

            p.save()
            p.setClipPath(body)
            p.fillRect(QRectF(cx - a1 - 10, cy - b - 10, a1 + a2 + 20, 2 * b + 20), _qc("#80cbc4", 185))
            air_h = 2 * b * (air_ratio ** 0.68)
            is_dual = ("双" in str(shape.get("ballonet_layout", ""))) or (shape.get("ballonet_layout") == "dual")
            lobes = [(-0.56 * a1, -0.04 * a1), (0.06 * a2, 0.62 * a2)] if is_dual else [(-0.48 * a1, 0.58 * a2)]
            crown_y = max(cy + b - air_h * 1.15, cy - b * 0.55)
            for x_left, x_right in lobes:
                arch = QPainterPath()
                arch.moveTo(cx + x_left, cy + prof(x_left))
                n_arc = 40
                for i in range(1, n_arc + 1):
                    uu = i / n_arc
                    xx = x_left + (x_right - x_left) * uu
                    bot_y = cy + prof(xx)
                    dome = math.sin(math.pi * uu) ** 0.85
                    yy = bot_y - (bot_y - crown_y) * dome
                    yy = max(yy, cy - prof(xx) * 0.88)
                    arch.lineTo(cx + xx, yy)
                arch_fill = QPainterPath(arch)
                arch_fill.lineTo(cx + x_right, cy + b * 1.2)
                arch_fill.lineTo(cx + x_left, cy + b * 1.2)
                arch_fill.closeSubpath()
                p.fillPath(arch_fill, _qc("#4fc3f7", 210))
                p.setPen(QPen(_qc("#0d1f3c", 180), 2.0, Qt.DashLine))
                p.setBrush(Qt.NoBrush)
                p.drawPath(arch)
            p.restore()
            p.setPen(QPen(_qc("#0d1f3c"), 2.4))
            p.setBrush(Qt.NoBrush)
            p.drawPath(body)
            ry = b
            bottom_y = cy + b

        _qtext(p, cx, cy - ry * 0.25, f"氦气主气囊\n{he_v:.1f} m³ ({fill * 100:.1f}%)", "#004d40", "c", True, 10.5)
        if air_h > 22:
            _qtext(p, cx, bottom_y - air_h * 0.45, f"副气囊空气 {air_v:.1f} m³", "#01579b", "c", True, 9.5)

        # 仅在过渡期显示风机补气 / 超压排气箭头；稳态驻留期显示稳态保压标识，与右侧监测严格同步
        if in_transition and abs(delta_air) > 0.2:
            if delta_air > 0:
                _qarrow(p, cx, bottom_y + 34, cx, bottom_y + 4, "#1976d2", 3.0, 9)
                _qtext(p, cx + 12, bottom_y + 20, "风机补气（降温/收缩）", "#1976d2", "l", True, 9.2)
            else:
                _qarrow(p, cx, bottom_y + 4, cx, bottom_y + 34, "#ef6c00", 3.0, 9)
                _qtext(p, cx + 12, bottom_y + 20, "超压排气（升温/膨胀）", "#ef6c00", "l", True, 9.2)
        else:
            _qtext(p, cx, bottom_y + 20, "● 稳态保压（与右侧高亮工况实时一致）", "#2e7d32", "c", True, 8.8)

        # 右侧工况进度条与指示卡（稳态高亮 i0，过渡期用蓝虚线标示 i0→i1 切换）
        px = w * 0.72
        _qtext(p, px, 72, "工况循环监测", "#0d1f3c", "l", True, 11.0)
        for idx, st in enumerate(states):
            yy = 104 + idx * 46
            is_cur = (idx == i0) and (not in_transition)
            is_from = (idx == i0) and in_transition
            is_to = (idx == i1) and in_transition
            if is_cur:
                bg_c, bd_c, bd_w = "#e3f2fd", "#1976d2", 1.8
                lbl_c, sub_c = "#0d1f3c", "#1976d2"
            elif is_to:
                bg_c, bd_c, bd_w = "#fff3e0", "#ef6c00", 1.6
                lbl_c, sub_c = "#e65100", "#ef6c00"
            elif is_from:
                bg_c, bd_c, bd_w = "#f1f5f9", "#90caf9", 1.2
                lbl_c, sub_c = "#334155", "#64748b"
            else:
                bg_c, bd_c, bd_w = "#ffffff", "#cbd5e1", 1.0
                lbl_c, sub_c = "#64748b", "#94a3b8"
            p.fillRect(QRectF(px, yy, 195, 36), _qc(bg_c))
            p.setPen(QPen(_qc(bd_c), bd_w))
            p.drawRect(QRectF(px, yy, 195, 36))
            prefix_tag = "→ " if is_to else ("● " if is_cur else "")
            _qtext(p, px + 8, yy + 12, f"{prefix_tag}{st['label']}", lbl_c, "l", is_cur or is_to, 8.8)
            _qtext(p, px + 8, yy + 27, f"充盈 {st['fill']:.2f} | 空气 {st['air']:.1f} m³", sub_c, "l", False, 8.0)

        _qtext(p, px, h - 40, f"副气囊额定容积：{aux_cap:.1f} m³", "#0d1f3c", "l", True, 9.5)

    return _render_gif(width, height, total_frames, draw, duration_ms=340)


def make_mooring_dynamics_gif(ctx, width=780, height=450, frames=30):
    """动态图 5：地面锚泊阵风脉动与迎风张紧绳组受力动态仿真（气球圆周多绳 / 飞艇头锥迎风）。"""
    moor = ctx["res"].get("mooring") or {}
    mode = moor.get("mode") or ("sphere" if ctx["kind"] == "Sphere" else "airship")
    speed = moor.get("speed", 0.0) or 0.0
    net_lift = kgf(moor.get("net_lift")) or 0.0
    drag = kgf(moor.get("drag")) or 0.0
    aero_lift = kgf(moor.get("aero_lift")) or 0.0
    main_t = kgf(moor.get("main_tension")) or 0.0
    n_main = int(moor.get("main_count") or 16)
    n_taut = int(moor.get("taut") or max(n_main // 2 - 1, 1))
    dir_deg = float(moor.get("direction_deg") or 0.0)

    def draw(p, w, h, phase):
        p.fillRect(QRectF(0, 0, w, h), _qc("#f8fbff"))
        p.fillRect(QRectF(0, 0, w, 34), _qc("#0d1f3c"))
        pulse = 0.5 + 0.5 * math.sin(2 * math.pi * phase)
        sway = math.sin(2 * math.pi * phase)

        if mode == "sphere":
            _qtext(p, 14, 17,
                   f"地面锚泊迎风张紧与 V 形传力仿真  |  V = {speed:.1f} m/s · 张紧 {n_taut}/{n_main} 根 · 最不利主绳 {main_t:.0f} kgf",
                   "#ffffff", "l", True, 9.2)
            # 左半区：立面受力与 V 形分支
            ground_y = h - 54
            p.fillRect(QRectF(14, ground_y, w * 0.54, 7), _qc("#8d6e63"))
            cx = w * 0.28 + 10.0 * sway
            cy = h * 0.44 - 4.0 * sway
            r = 68.0
            # 风箭头（脉动）
            for i, fy in enumerate((cy - 44, cy, cy + 44)):
                shift = 12 * ((phase + i * 0.25) % 1.0)
                _qarrow(p, 20 + shift, fy, 74 + shift, fy, "#00acc1", 2.2, 7, 210)
            _qtext(p, 24, cy - 68, f"阵风峰值\nFD = {drag:.0f} kgf", "#c62828", "l", True, 8.8)

            # 迎风张紧主绳（红脉动）与 V 形分支（橙）
            ax_w, ay_w = 88.0, ground_y
            tx_w, ty_w = cx - r * 0.86, cy + r * 0.28
            mx_w, my_w = (ax_w + tx_w) * 0.5 + 10, (ay_w + ty_w) * 0.5 + 8
            p.setPen(QPen(_qc("#c62828", int(185 + 70 * pulse)), 3.0 + 1.0 * pulse))
            p.drawLine(QPointF(ax_w, ay_w), QPointF(mx_w, my_w))
            # V 形两肢（1 根 = 2 肢）
            p.setPen(QPen(_qc("#ef6c00", 230), 2.2))
            p.drawLine(QPointF(mx_w, my_w), QPointF(cx - r * 0.92, cy - r * 0.05))
            p.drawLine(QPointF(mx_w, my_w), QPointF(cx - r * 0.58, cy + r * 0.62))
            # 背风松弛绳（灰虚线）
            ax_l, ay_l = w * 0.50, ground_y
            slack = QPainterPath()
            slack.moveTo(cx + r * 0.82, cy + r * 0.30)
            slack.quadTo((cx + r * 0.82 + ax_l) * 0.5 - 12, ground_y - 8, ax_l, ay_l)
            p.setPen(QPen(_qc("#94a3b8"), 1.6, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawPath(slack)

            # 球体
            bg = QLinearGradient(cx - r, cy - r, cx + r, cy + r)
            bg.setColorAt(0.0, QColor("#b2dfdb"))
            bg.setColorAt(1.0, QColor("#4db6ac"))
            p.setBrush(bg)
            p.setPen(QPen(_qc("#0d1f3c"), 2.2))
            p.drawEllipse(QPointF(cx, cy), r, r)
            _qtext(p, cx, cy, "迎风锚泊\n球体", "#004d40", "c", True, 9.5)

            # 净浮力与风阻矢量
            _qarrow(p, cx, cy - r, cx, cy - r - 44, "#2e7d32", 2.8, 8)
            _qtext(p, cx + 8, cy - r - 32, f"满充净浮力 {net_lift:.0f} kgf", "#2e7d32", "l", True, 8.8)
            _qtext(p, ax_w + 4, ground_y + 18, "迎风张紧主绳+V形双肢", "#c62828", "l", True, 8.5)
            _qtext(p, ax_l, ground_y + 18, "背风松弛", "#64748b", "r", False, 8.5)

            # 右半区：圆周俯视图（张紧扇区）
            px, py, pr = w * 0.78, h * 0.52, 92.0
            _qtext(p, px, 56, f"圆周俯视（共 {n_main} 根 · 迎风 {n_taut} 根张紧）", "#0d1f3c", "c", True, 9.2)
            p.setPen(QPen(_qc("#cbd5e1"), 1.2, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(px, py), pr, pr)
            p.setBrush(_qc("#b2dfdb", 180))
            p.setPen(QPen(_qc("#0d1f3c"), 1.6))
            p.drawEllipse(QPointF(px, py), pr * 0.42, pr * 0.42)

            half_span = math.pi * (n_taut / max(n_main, 1))
            for idx in range(n_main):
                ang = math.radians(dir_deg) + 2 * math.pi * idx / max(n_main, 1)
                # 来风方向为 180°（左侧吹来），迎风侧为靠近 π 的扇区
                diff = abs((ang - math.pi + math.pi) % (2 * math.pi) - math.pi)
                is_taut = diff <= half_span + 1e-6
                x1, y1 = px + pr * 0.42 * math.cos(ang), py + pr * 0.42 * math.sin(ang)
                x2, y2 = px + pr * math.cos(ang), py + pr * math.sin(ang)
                if is_taut:
                    is_worst = diff < (math.pi / max(n_main, 1)) * 0.8
                    col = "#c62828" if is_worst else "#ef6c00"
                    lw = (3.0 + 1.0 * pulse) if is_worst else 2.0
                    p.setPen(QPen(_qc(col, int(190 + 65 * pulse)), lw))
                else:
                    p.setPen(QPen(_qc("#cbd5e1"), 1.2, Qt.DashLine))
                p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
            _qarrow(p, px - pr - 34 + 6 * pulse, py, px - pr - 6 + 6 * pulse, py, "#00acc1", 2.6, 8)
            _qtext(p, px, h - 22, "红线：最不利主绳  |  橙线：迎风张紧  |  灰虚：背风松弛", "#475569", "c", True, 8.4)
        else:
            v_hold = max(net_lift, 0.0) + aero_lift
            _qtext(p, 14, 17,
                   f"飞艇头锥迎风锚泊动态仿真  |  V = {speed:.1f} m/s · 头锥风载 {main_t:.0f} kgf · 锚泊绳抵消 {v_hold:.0f} kgf",
                   "#ffffff", "l", True, 9.2)
            ground_y = h - 56
            p.fillRect(QRectF(18, ground_y, w - 36, 7), _qc("#8d6e63"))
            mx, my = 155.0, ground_y
            # 锚泊塔
            p.setPen(QPen(_qc("#334155"), 3.2))
            p.drawLine(QPointF(mx, my), QPointF(mx, my - 135))
            _qtext(p, mx, my + 18, "锚泊塔 / 旋转头锥", "#334155", "c", True, 9.0)
            # 脉动风箭头
            for i, fy in enumerate((my - 210, my - 145, my - 80)):
                shift = 12 * ((phase + i * 0.25) % 1.0)
                _qarrow(p, 24 + shift, fy, 88 + shift, fy, "#00acc1", 2.4, 8, 210)
            # 艇体随阵风微俯仰（严格采用选型线型 hull_pts / Airship.radius_at）
            shape = ctx["geometry"]["shape"]
            a1_raw = max(float(shape.get("a1", 9.0)), 1.0)
            a2_raw = max(float(shape.get("a2", 18.0)), 1.0)
            b_raw = max(float(shape.get("b", 4.0)), 0.5)
            scale = min(335.0 / (a1_raw + a2_raw), 62.0 / b_raw)
            a1, a2, b = a1_raw * scale, a2_raw * scale, b_raw * scale
            nx, ny = mx + 6, my - 135
            cx, cy = nx + a1 + 48, ny - 10 - 6 * sway
            _, scaled_pts = _airship_profile_fn(shape, scale)
            hull = QPainterPath()
            hull.moveTo(cx + scaled_pts[0][0], cy)
            for xx, rr in scaled_pts:
                hull.lineTo(cx + xx, cy - rr)
            for xx, rr in reversed(scaled_pts):
                hull.lineTo(cx + xx, cy + rr)
            hull.closeSubpath()
            bg = QLinearGradient(cx - a1, cy - b, cx + a2, cy + b)
            bg.setColorAt(0.0, QColor("#b2dfdb"))
            bg.setColorAt(1.0, QColor("#4db6ac"))
            p.setBrush(bg)
            p.setPen(QPen(_qc("#0d1f3c"), 2.2))
            p.drawPath(hull)
            # 腹下锚泊绳（抵消向上净浮力 + 气动升力）
            p.setPen(QPen(_qc("#1565c0", 225), 2.5))
            p.drawLine(QPointF(cx - 26, cy + b - 2), QPointF(cx - 46, ground_y))
            p.drawLine(QPointF(cx + 26, cy + b - 2), QPointF(cx + 46, ground_y))
            p.setBrush(_qc("#1565c0"))
            p.drawEllipse(QPointF(cx - 46, ground_y), 3.6, 3.6)
            p.drawEllipse(QPointF(cx + 46, ground_y), 3.6, 3.6)
            _qarrow(p, cx, cy + b + 2, cx, ground_y - 10, "#1565c0", 2.8, 8)
            _qtext(p, cx + 52, ground_y - 14, f"锚泊绳抵消向上力 {v_hold:.0f} kgf", "#1565c0", "l", True, 8.9)
            # 头锥拉绳（红脉动，仅承受水平风阻）
            p.setPen(QPen(_qc("#c62828", int(185 + 70 * pulse)), 3.2 + 0.8 * pulse))
            p.drawLine(QPointF(nx, ny), QPointF(cx - a1 + 4, cy))
            # 矢量箭头
            _qarrow(p, cx, cy - b, cx, cy - b - 50, "#2e7d32", 2.8, 8)
            _qtext(p, cx + 8, cy - b - 38, f"净浮力+升力 {v_hold:.0f} kgf", "#2e7d32", "l", True, 9.2)
            _qarrow(p, cx + a2 + 6, cy, cx + a2 + 68 * (0.9 + 0.2 * pulse), cy, "#c62828", 3.0, 9)
            _qtext(p, cx + a2 + 8, cy - 18, f"风阻 {drag:.0f} kgf", "#c62828", "l", True, 9.2)
            _qarrow(p, cx - a1, cy, cx - a1 - 68 * (0.9 + 0.2 * pulse), cy, "#ef6c00", 3.0, 9)
            _qtext(p, nx + 6, ny - 26, f"头锥风载 {main_t:.0f} kgf", "#ef6c00", "l", True, 9.4)
            _qtext(p, w / 2, h - 18, "头锥仅承受水平风阻并随风标迎风，向上净浮力与气动升力由腹下锚泊绳向下拉住抵消", "#475569", "c", True, 8.7)

    return _render_gif(width, height, frames, draw, duration_ms=260)


# ---------------------------------------------------------------- PPTX 排版辅助
def _set_slide_bg(slide, color):
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = color


def _add_transition(slide, kind="fade", speed="med"):
    """为幻灯片添加原生切换动效（fade / push / wipe）。"""
    sp_tree = slide._element
    for old in sp_tree.findall("{http://schemas.openxmlformats.org/presentationml/2006/main}transition"):
        sp_tree.remove(old)
    ns_p = "http://schemas.openxmlformats.org/presentationml/2006/main"
    trans = etree.Element(f"{{{ns_p}}}transition", spd=speed)
    etree.SubElement(trans, f"{{{ns_p}}}{kind}")
    sp_tree.append(trans)


def _rect(slide, left, top, width, height, fill_color, border_color=None, border_pt=1.0, rounded=False):
    shape_type = MSO_SHAPE.ROUNDED_RECTANGLE if rounded else MSO_SHAPE.RECTANGLE
    shp = slide.shapes.add_shape(shape_type, left, top, width, height)
    if rounded and len(shp.adjustments) > 0:
        shp.adjustments[0] = 0.04
    shp.fill.solid()
    shp.fill.fore_color.rgb = fill_color
    if border_color is not None:
        shp.line.color.rgb = border_color
        shp.line.width = Pt(border_pt)
    else:
        shp.line.fill.background()
    return shp


def _textbox(slide, left, top, width, height, text="", size=11, bold=False, color=TEXT_DARK,
             align=PP_ALIGN.LEFT, valign=MSO_ANCHOR.TOP):
    tb = slide.shapes.add_textbox(left, top, width, height)
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = valign
    tf.margin_left = tf.margin_right = Inches(0.04)
    tf.margin_top = tf.margin_bottom = Inches(0.02)
    p = tf.paragraphs[0]
    p.alignment = align
    run = p.add_run()
    run.text = text
    run.font.name = FONT_NAME
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color
    return tb


def _card(slide, left, top, width, height, title=None, accent=BLUE):
    """白底圆角卡片 + 顶部细彩条 + 标题。返回内容区起始 y (Inches)。"""
    _rect(slide, left, top, width, height, WHITE, BORDER, 0.75, rounded=True)
    _rect(slide, left, top, width, Inches(0.05), accent)
    if title:
        _textbox(slide, left + Inches(0.14), top + Inches(0.08), width - Inches(0.28), Inches(0.28),
                 title, size=11.5, bold=True, color=NAVY)
        return top + Inches(0.38)
    return top + Inches(0.12)


def _add_picture_fit(slide, img_bytes, left, top, width, height):
    """按原图比例居中放入指定矩形区域，杜绝变形与遮挡。"""
    if not img_bytes:
        return
    with Image.open(io.BytesIO(img_bytes)) as im:
        iw, ih = im.size
    if iw <= 0 or ih <= 0:
        return
    box_ratio = width / height
    img_ratio = iw / ih
    if img_ratio > box_ratio:
        draw_w = width
        draw_h = width / img_ratio
    else:
        draw_h = height
        draw_w = height * img_ratio
    x = left + (width - draw_w) / 2
    y = top + (height - draw_h) / 2
    slide.shapes.add_picture(io.BytesIO(img_bytes), x, y, width=draw_w, height=draw_h)


def _gif_caption_box(slide, left, top, width, height, notes, title="▶ 动图说明（放映模式自动循环）"):
    """动图卡片底部的结构化动态原理解读框。"""
    _rect(slide, left, top, width, height, RGBColor(0xF0, 0xF7, 0xFF), RGBColor(0xBF, 0xDB, 0xFE), 0.75, rounded=True)
    _rect(slide, left, top, Inches(0.06), height, CYAN)
    tb = slide.shapes.add_textbox(left + Inches(0.14), top + Inches(0.04), width - Inches(0.22), height - Inches(0.08))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = Inches(0.02)
    tf.margin_top = tf.margin_bottom = Inches(0.01)
    p0 = tf.paragraphs[0]
    r0 = p0.add_run()
    r0.text = title
    r0.font.name = FONT_NAME
    r0.font.size = Pt(9.0)
    r0.font.bold = True
    r0.font.color.rgb = NAVY
    for line in notes:
        p = tf.add_paragraph()
        p.space_before = Pt(1.5)
        r = p.add_run()
        r.text = f"• {line}"
        r.font.name = FONT_NAME
        r.font.size = Pt(8.5)
        r.font.color.rgb = TEXT_DARK


def _style_chart_axes(chart, cat_pt=8.5, val_pt=8.5, min_val=None):
    """统一缩小坐标轴刻度字体，防止横轴类别标签被省略为 '...'。"""
    chart.has_title = False
    for axis, pt in ((chart.category_axis, cat_pt), (chart.value_axis, val_pt)):
        axis.tick_labels.font.name = FONT_NAME
        axis.tick_labels.font.size = Pt(pt)
        axis.tick_labels.font.color.rgb = TEXT_DARK
    if min_val is not None:
        chart.value_axis.minimum_scale = min_val


def _enable_pie_callout_labels(plot, series, values, font_pt=8.0):
    """为饼图各扇区写入精确的“重量 kg + 百分比 %”外侧引线标签，避免 numFmt 把 kg 错套到百分比上。"""
    c_ns = "http://schemas.openxmlformats.org/drawingml/2006/chart"
    plot.has_data_labels = True
    total = sum(values) or 1.0
    for idx, val in enumerate(values):
        dl = series.points[idx].data_label
        dl.position = XL_LABEL_POSITION.OUTSIDE_END
        tf = dl.text_frame
        tf.clear()
        p1 = tf.paragraphs[0]
        r1 = p1.add_run()
        r1.text = f"{val:.1f} kg"
        r1.font.name = FONT_NAME
        r1.font.size = Pt(font_pt)
        r1.font.bold = True
        r1.font.color.rgb = TEXT_DARK
        p2 = tf.add_paragraph()
        r2 = p2.add_run()
        r2.text = f"{100.0 * val / total:.1f}%"
        r2.font.name = FONT_NAME
        r2.font.size = Pt(font_pt)
        r2.font.bold = False
        r2.font.color.rgb = TEXT_MUTED

    for container in (plot.data_labels._element, series.data_labels._element):
        leader = container.find(f"{{{c_ns}}}showLeaderLines")
        if leader is None:
            leader = etree.SubElement(container, f"{{{c_ns}}}showLeaderLines")
        leader.set("val", "1")


def _styled_table(slide, left, top, width, height, headers, rows, col_widths=None, font_pt=9.5):
    """生成带深色表头、斑马纹与状态着色的专业表格。"""
    n_rows = 1 + len(rows)
    n_cols = len(headers)
    table_shape = slide.shapes.add_table(n_rows, n_cols, left, top, width, height)
    tbl = table_shape.table
    if col_widths:
        total = sum(col_widths)
        for i, cw in enumerate(col_widths):
            tbl.columns[i].width = int(width * (cw / total))

    def fmt_cell(cell, text, size, bold, fg, bg, align=PP_ALIGN.CENTER):
        cell.fill.solid()
        cell.fill.fore_color.rgb = bg
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        cell.margin_left = cell.margin_right = Inches(0.06)
        cell.margin_top = cell.margin_bottom = Inches(0.03)
        tf = cell.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.alignment = align
        r = p.add_run()
        r.text = str(text)
        r.font.name = FONT_NAME
        r.font.size = Pt(size)
        r.font.bold = bold
        r.font.color.rgb = fg

    for c_idx, h_text in enumerate(headers):
        fmt_cell(tbl.cell(0, c_idx), h_text, font_pt, True, WHITE, SLATE_DARK, PP_ALIGN.CENTER)

    for r_idx, row in enumerate(rows, 1):
        bg_row = WHITE if r_idx % 2 == 1 else ROW_ALT
        for c_idx, val in enumerate(row):
            s_val = "—" if val is None else str(val)
            if s_val in VERDICT_STYLE:
                fg, bg = VERDICT_STYLE[s_val]
                bold = True
            else:
                fg, bg = TEXT_DARK, bg_row
                bold = (c_idx == 0)
            align = PP_ALIGN.LEFT if c_idx == 0 else PP_ALIGN.CENTER
            fmt_cell(tbl.cell(r_idx, c_idx), s_val, font_pt, bold, fg, bg, align)
    return table_shape


# ---------------------------------------------------------------- 报告构建器
class PptReport:
    def __init__(self, ctx):
        self.ctx = ctx
        self.kind = ctx["kind"]
        self.is_sphere = self.kind == "Sphere"
        self.name = KIND_NAME[self.kind]
        self.inp, self.res, self.geo = ctx["inp"], ctx["res"], ctx["geometry"]
        self.gas, self.work, self.surv, self.maxw = self.res["gas"], self.res["work"], self.res["survival"], self.res["max_wind"]
        self.req, self.cable = self.inp.requirements, self.inp.cable
        self.info = ctx.get("info") or {}
        self.options = ctx.get("options") or {}
        self.images = ctx.get("images") or {}
        self.drag = ctx.get("drag")
        self.date = ctx.get("date") or datetime.date.today()
        self.prs = Presentation()
        self.prs.slide_width = SLIDE_W
        self.prs.slide_height = SLIDE_H
        self.blank = self.prs.slide_layouts[6]
        self.page_no = 0
        self._page_boxes = []

    @property
    def title(self):
        if self.info.get("title"):
            return self.info["title"]
        shape = self.geo["shape"]
        size = f"{2 * shape['b']:.1f} m " if self.is_sphere else f"{shape['a1'] + shape['a2']:.1f} m "
        return f"{size}{self.name}设计计算报告"

    def overall(self):
        status = overall_status(self.res)
        if status["state"] == "ok":
            return "ok", "全部校核合格"
        reasons = status["failures"] if status["state"] == "fail" else status["unchecked"]
        return status["state"], "；".join(reasons[:2]) + ("等" if len(reasons) > 2 else "")

    def _new_slide(self, section_tag, slide_title, transition="fade"):
        self.page_no += 1
        slide = self.prs.slides.add_slide(self.blank)
        _set_slide_bg(slide, BG_LIGHT)
        _add_transition(slide, transition)

        # 顶部导航条
        _rect(slide, Inches(0), Inches(0), SLIDE_W, Inches(0.82), NAVY)
        _rect(slide, Inches(0), Inches(0.82), SLIDE_W, Inches(0.04), CYAN)

        # 章节标签胶囊
        _rect(slide, Inches(0.55), Inches(0.18), Inches(1.55), Inches(0.42), BLUE, rounded=True)
        _textbox(slide, Inches(0.55), Inches(0.18), Inches(1.55), Inches(0.42), section_tag,
                 size=10.5, bold=True, color=WHITE, align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.MIDDLE)
        # 标题
        _textbox(slide, Inches(2.25), Inches(0.16), Inches(9.5), Inches(0.48), slide_title,
                 size=20, bold=True, color=WHITE, valign=MSO_ANCHOR.MIDDLE)

        # 底部页脚
        _rect(slide, Inches(0.55), Inches(7.10), Inches(12.23), Inches(0.015), BORDER)
        _textbox(slide, Inches(0.55), Inches(7.14), Inches(8.5), Inches(0.28),
                 f"{self.title}  |  {self.info.get('organization') or '系留浮空器工程设计计算'}",
                 size=8.5, color=TEXT_MUTED)
        pbox = _textbox(slide, Inches(10.8), Inches(7.14), Inches(1.98), Inches(0.28),
                        f"第 {self.page_no} 页", size=9.0, bold=True, color=SLATE_DARK, align=PP_ALIGN.RIGHT)
        self._page_boxes.append((self.page_no, pbox))
        return slide

    def build(self):
        self.slide_cover()
        self.slide_agenda()
        self.slide_kpi_overview()
        self.slide_geometry()
        self.slide_aero_flow()
        self.slide_wind_profile()
        self.slide_buoyancy_balance()
        self.slide_gas_breathing()
        self.slide_tether_dynamics()
        if self.res.get("mooring"):
            self.slide_mooring()
        self.slide_checks_sensitivity()
        if self.images.get("sweep"):
            self.slide_sweep()
        self.slide_conclusion()
        total = self.page_no
        for no, pbox in self._page_boxes:
            pbox.text_frame.paragraphs[0].runs[0].text = f"第 {no} / {total} 页"
        return self.prs

    # ---- 目录与动态演示导航
    def slide_agenda(self):
        slide = self._new_slide("目录导航", "报告章节结构与动态仿真说明", "push")
        items = [
            ("01", "核心指标与边界条件", "关键设计指标卡、主系留缆与膜材安全系数矩阵、场地环境边界", False),
            ("02", "囊体外形与重量分布", "外形尺寸与副气囊结构图、系统重量占比饼图与关键几何参数", False),
            ("03", "流体绕流与气动载荷", "绕流流线粒子与风阻/升力矢量脉动仿真、雷诺数与 CD 分项明细", True),
            ("04", "高空风廓线与阵风脉动", "边界层/梯度风层廓线与阵风脉动包络动态图、工作风 vs 生存风对比", True),
            ("05", "浮力修正与重量平衡", "毛浮力逐项修正瀑布图、浮力/重量柱状对比与静净浮力余量", False),
            ("06", "气体热力学与副气囊呼吸", "昼夜温差与升降过程囊体呼吸动态图、氦气/空气体积分配", True),
            ("07", "系留动态平衡与缆绳受力", "悬链线阵风摆动与三力动态平衡仿真、工作风/生存风姿态对比", True),
        ]
        if self.res.get("mooring"):
            items.append(("08", "地面锚泊受力与绳组校核", "迎风张紧扇区/头锥合力动态仿真、V 形双肢分级绳组与拉点校核", True))
        n_next = len(items) + 1
        items.append((f"{n_next:02d}", "强度校核与风速敏感性", "全工况强度安全汇总表、风速缩放敏感性曲线与允许风速红线", False))
        if self.images.get("sweep"):
            items.append((f"{len(items) + 1:02d}", "尺寸参数化选型曲线", "尺寸缩放包络曲线、合格区间与安全裕度趋势", False))
        items.append((f"{len(items) + 1:02d}", "设计总评与工程建议", "综合校核结论、最薄弱环节识别、风速红线与改进建议", False))

        col_rows = (len(items) + 1) // 2
        card_h = Inches(min(0.86, 5.15 / max(col_rows, 1) - 0.08))
        for idx, (num, title, desc, has_gif) in enumerate(items):
            col = idx // col_rows
            row = idx % col_rows
            x = Inches(0.55 + col * 6.22)
            y = Inches(1.04 + row * (card_h.inches + 0.10))
            _rect(slide, x, y, Inches(6.00), card_h, WHITE, BORDER, 0.75, rounded=True)
            _rect(slide, x + Inches(0.12), y + Inches(0.12), Inches(0.58), card_h - Inches(0.24),
                  CYAN if has_gif else BLUE, rounded=True)
            _textbox(slide, x + Inches(0.12), y + Inches(0.12), Inches(0.58), card_h - Inches(0.24),
                     num, size=13, bold=True, color=WHITE, align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.MIDDLE)
            title_w = Inches(3.85) if has_gif else Inches(5.05)
            _textbox(slide, x + Inches(0.82), y + Inches(0.08), title_w, Inches(0.30),
                     title, size=11.5, bold=True, color=NAVY)
            if has_gif:
                _rect(slide, x + Inches(4.78), y + Inches(0.10), Inches(1.08), Inches(0.26), RGBColor(0xE0, 0xF7, 0xFA), CYAN, 0.75, rounded=True)
                _textbox(slide, x + Inches(4.78), y + Inches(0.10), Inches(1.08), Inches(0.26),
                         "▶ 动态仿真", size=8.0, bold=True, color=TEAL, align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.MIDDLE)
            _textbox(slide, x + Inches(0.82), y + Inches(0.38), Inches(5.05), card_h - Inches(0.42),
                     desc, size=8.8, color=TEXT_MUTED)

        # 底部动图放映提示条
        gif_count = sum(1 for _, _, _, g in items if g)
        _rect(slide, Inches(0.55), Inches(6.32), Inches(12.23), Inches(0.58), RGBColor(0xE8, 0xF4, 0xFD), BLUE, 0.75, rounded=True)
        _textbox(slide, Inches(0.75), Inches(6.34), Inches(11.83), Inches(0.54),
                 f"▶ 动态演示提示：本报告内置 {gif_count} 组物理动态仿真图（标记「▶ 动态仿真」的页面）与原生可编辑统计图表，"
                 f"每页动图下方均配有「▶ 动图说明」图例与物理解读；建议使用 PowerPoint / WPS 全屏放映模式（F5）观看动态效果。",
                 size=9.5, bold=True, color=NAVY, valign=MSO_ANCHOR.MIDDLE)

    # ---- 1. 封面
    def slide_cover(self):
        slide = self.prs.slides.add_slide(self.blank)
        _set_slide_bg(slide, NAVY)
        _add_transition(slide, "fade")

        # 左侧与右侧装饰几何条（保持纯中文简洁封面，无右侧图片）
        _rect(slide, Inches(0), Inches(0), Inches(0.32), SLIDE_H, CYAN)
        _rect(slide, Inches(0.32), Inches(0), Inches(0.10), SLIDE_H, BLUE)
        _rect(slide, Inches(12.85), Inches(0), Inches(0.483), SLIDE_H, SLATE_DARK)

        # 顶部类型标签
        _rect(slide, Inches(1.05), Inches(1.00), Inches(2.8), Inches(0.44), BLUE, rounded=True)
        _textbox(slide, Inches(1.05), Inches(1.00), Inches(2.8), Inches(0.44),
                 f"{self.name} · 工程设计报告", size=11.5, bold=True, color=WHITE,
                 align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.MIDDLE)

        # 主标题与中文副标题
        _textbox(slide, Inches(1.05), Inches(1.75), Inches(11.0), Inches(1.25),
                 self.title, size=38, bold=True, color=WHITE)
        _textbox(slide, Inches(1.05), Inches(3.05), Inches(10.8), Inches(0.55),
                 "工程设计计算、气动流体仿真与结构强度校核报告",
                 size=16, color=SKY)

        # 综合结论徽章
        state, text = self.overall()
        badge_bg = {"ok": GREEN, "pending": AMBER, "fail": RED}[state]
        _rect(slide, Inches(1.05), Inches(3.92), Inches(10.8), Inches(0.76), badge_bg, rounded=True)
        _textbox(slide, Inches(1.28), Inches(3.92), Inches(10.4), Inches(0.76),
                 f"综合校核结论：{ {'ok': '合格', 'pending': '待完善', 'fail': '不合格'}[state]}  （{text}）",
                 size=15, bold=True, color=WHITE, valign=MSO_ANCHOR.MIDDLE)

        # 底部项目元数据卡片
        meta = [
            ("项目名称", self.info.get("project") or self.title),
            ("项目描述", (self.info.get("description") or "—").replace("\n", " ")[:48]),
            ("报告编号 / 版本", f"{self.info.get('number') or '—'} / {self.info.get('version') or 'V1.0'}"),
            ("编制单位", self.info.get("organization") or "—"),
            ("编制 / 审核", f"{self.info.get('author') or '—'} / {self.info.get('reviewer') or '—'}"),
            ("编制日期", self.date.strftime("%Y-%m-%d")),
        ]
        for idx, (k, v) in enumerate(meta):
            col = idx % 3
            row = idx // 3
            x = Inches(1.05 + col * 3.75)
            y = Inches(5.12 + row * 0.88)
            _textbox(slide, x, y, Inches(3.5), Inches(0.26), k, size=10, color=SKY)
            _textbox(slide, x, y + Inches(0.26), Inches(3.5), Inches(0.42), v, size=12.5, bold=True, color=WHITE)

    # ---- 2. 核心指标总览
    def slide_kpi_overview(self):
        slide = self._new_slide("01 核心概览", "设计核心指标与校核一览", "push")
        work, surv, req = self.work, self.surv, self.req
        mean = work["mean"]

        kpis = [
            ("囊体总容积", f"{n(self.geo['volume'], 1)}", "m³", "设计基准容积", BLUE),
            ("目标高度毛浮力", f"{n(self.gas['lift_governing_kg'], 1)}", "kgf", "滞空控制值", TEAL),
            ("静净浮力", f"{n(self.res['static_net_kg'], 1)}", "kgf", "合格 (>0)" if self.res["static_net_kg"] > 0 else "超重 (<0)",
             GREEN if self.res["static_net_kg"] > 0 else RED),
            ("主系留缆安全系数 · 工作", f"{n(work['cable_sf'], 2)}", f"≥{req.cable_sf:g}", verdict_of(work["cable_sf"], req.cable_sf),
             GREEN if (work["cable_sf"] or 0) >= req.cable_sf else RED),
            ("膜材安全系数 · 工作", f"{n(work['film']['sf'], 2)}", f"≥{req.film_sf:g}", verdict_of(work["film"]["sf"], req.film_sf),
             GREEN if (work["film"]["sf"] or 0) >= req.film_sf else RED),
            ("最大允许风速", f"{n(self.maxw['speed_10'], 1)}", "m/s", f"{beaufort_level(self.maxw['speed_10'])} 级风",
             CYAN if self.maxw["scale"] >= 1.0 else RED),
        ]
        for idx, (label, val, unit, sub, col) in enumerate(kpis):
            x = Inches(0.55 + idx * 2.06)
            _card(slide, x, Inches(1.02), Inches(1.94), Inches(1.52), accent=col)
            _textbox(slide, x + Inches(0.12), Inches(1.14), Inches(1.70), Inches(0.26), label, size=9.5, bold=True, color=TEXT_MUTED)
            _textbox(slide, x + Inches(0.12), Inches(1.44), Inches(1.70), Inches(0.46), f"{val} {unit}", size=19, bold=True, color=col)
            _textbox(slide, x + Inches(0.12), Inches(2.04), Inches(1.70), Inches(0.32), sub, size=9.0, bold=True, color=TEXT_DARK)

        # 下方左：校核矩阵表；右：设计条件摘要表
        y_table = _card(slide, Inches(0.55), Inches(2.72), Inches(7.45), Inches(4.20), "关键校核指标矩阵", BLUE)
        rows = [
            ("工作风净浮力（扣缆绳）", f"{n(kn_to_kg(mean['net_buoyancy']), 1)} kgf" if mean["flyable"] else "拖地", "> 0", "合格" if mean["flyable"] else "不合格"),
            ("锚点悬链角（工作风）", f"{n(mean['angle_deg'], 1)}°" if mean["flyable"] else "拖地", f"≥ {req.min_angle_deg:g}°",
             "合格" if (mean["flyable"] and mean["angle_deg"] >= req.min_angle_deg) else "不合格"),
            ("主系留缆安全系数（工作风）", n(work["cable_sf"]), f"≥ {req.cable_sf:g}", verdict_of(work["cable_sf"], req.cable_sf)),
            ("主系留缆安全系数（生存风）", n(surv["cable_sf"]), f"≥ {req.survival_sf:g}", verdict_of(surv["cable_sf"], req.survival_sf)),
            ("膜材安全系数（工作风）", n(work["film"]["sf"]), f"≥ {req.film_sf:g}", verdict_of(work["film"]["sf"], req.film_sf)),
            ("运行超压（工作风）", f"{n((work['film']['operating_kpa'] or 0) * 1000, 0)} Pa",
             f"≥ {n((work['film']['required_kpa'] or 0) * 1000, 0)} Pa",
             "合格" if (work["film"]["operating_kpa"] or 0) + 1e-12 >= (work["film"]["required_kpa"] or 0) else "不合格"),
            ("最大允许风速（10 m）", f"{n(self.maxw['speed_10'], 1)} m/s" if self.maxw["scale"] > 0 else "无",
             f"≥ {work['wind']['speed_10']:.1f} m/s", "合格" if self.maxw["scale"] >= 1.0 else "不合格"),
        ]
        _styled_table(slide, Inches(0.70), y_table, Inches(7.15), Inches(3.55),
                      ["校核项目", "计算值", "规范要求", "判定"], rows, [3.0, 1.7, 1.4, 1.05], font_pt=9.5)

        y_env = _card(slide, Inches(8.20), Inches(2.72), Inches(4.58), Inches(4.20), "设计输入边界条件", TEAL)
        env_rows = [
            ("场地海拔 / 目标高度", f"{self.inp.altitude:.0f} m / {self.inp.target_height:.0f} m"),
            ("环境温度 / 昼夜温差", f"{self.inp.field_temp_c:.1f} ℃ / {self.inp.temp_diff_c:.1f} ℃"),
            ("工作风 (10 m)", f"{work['wind']['speed_10']:.1f} m/s ({beaufort_level(work['wind']['speed_10'])} 级)"),
            ("生存风 (10 m)", f"{surv['wind']['speed_10']:.1f} m/s ({beaufort_level(surv['wind']['speed_10'])} 级)"),
            ("填充气体 / 纯度", f"{self.inp.gas_type} / {self.inp.purity:g}%"),
            ("滞空天数 / 副气囊比", f"{self.inp.stay_days:g} 天 / {self.inp.aux_ratio:.3f}"),
            ("系统总重 (不含缆)", f"{self.res['mass_total_kg']:.1f} kg"),
        ]
        _styled_table(slide, Inches(8.35), y_env, Inches(4.28), Inches(3.55),
                      ["设计条件", "参数值"], env_rows, [2.1, 2.18], font_pt=9.5)

    # ---- 3. 外形与重量组成（含原生 Doughnut 统计图）
    def slide_geometry(self):
        slide = self._new_slide("02 外形结构", "囊体外形尺寸与重量分布", "push")
        y_left = _card(slide, Inches(0.55), Inches(1.02), Inches(7.10), Inches(5.90), "外形与副气囊结构示意", BLUE)
        if self.images.get("shape"):
            _add_picture_fit(slide, self.images["shape"], Inches(0.70), y_left, Inches(6.80), Inches(5.25))

        # 右上：原生重量分布饼图（图形外侧引线标注重量与占比，兼顾 PowerPoint 与 WPS）
        y_rt = _card(slide, Inches(7.85), Inches(1.02), Inches(4.93), Inches(3.25), "系统重量分布统计 (kg / %)", TEAL)
        budget = [(k, v) for k, v in self.geo.get("budget", []) if v > 0]
        if budget:
            cdata = CategoryChartData()
            cdata.categories = [k for k, _ in budget]
            cdata.add_series("重量 (kg)", [round(v, 1) for _, v in budget])
            chart_frame = slide.shapes.add_chart(
                XL_CHART_TYPE.PIE, Inches(7.92), y_rt, Inches(4.78), Inches(2.78), cdata
            )
            chart = chart_frame.chart
            chart.has_title = False
            chart.has_legend = True
            chart.legend.position = XL_LEGEND_POSITION.RIGHT
            chart.legend.include_in_layout = False
            chart.legend.font.name = FONT_NAME
            chart.legend.font.size = Pt(8.5)
            plot = chart.plots[0]
            _enable_pie_callout_labels(plot, chart.series[0], [v for _, v in budget], font_pt=8.0)

        # 右下：几何参数表
        y_rb = _card(slide, Inches(7.85), Inches(4.42), Inches(4.93), Inches(2.50), "关键几何参数", SLATE_DARK)
        shape = self.geo["shape"]
        geo_rows = [
            ("外形尺寸", f"D={2 * shape['b']:.2f}m, H={2 * shape['a']:.2f}m" if self.is_sphere
             else f"L={shape['a1'] + shape['a2']:.2f}m, D={2 * shape['b']:.2f}m"),
            ("表面积 / 迎风面积", f"{self.geo['surface']:.1f} m² / {self.geo['windward']:.1f} m²"),
            ("主气囊 / 副气囊", f"{self.geo['volume'] - self.gas['aux_volume']:.1f} m³ / {self.gas['aux_volume']:.1f} m³"),
            ("副气囊膜面积 / 质量", f"{self.gas['aux_area']:.1f} m² / {self.gas['aux_mass']:.1f} kg"),
        ]
        _styled_table(slide, Inches(8.00), y_rb, Inches(4.63), Inches(1.90), ["参数", "数值"], geo_rows, [2.1, 2.53], font_pt=9.5)

    # ---- 4. 流体绕流与气动分析（动态图 + 动图说明）
    def slide_aero_flow(self):
        slide = self._new_slide("03 流体分析", "流体绕流与气动载荷分析（动态仿真）", "fade")
        y_gif = _card(slide, Inches(0.55), Inches(1.02), Inches(7.55), Inches(5.90), "流体绕流流线与气动力矢量动态图", CYAN)
        gif_bytes = make_flow_aero_gif(self.ctx)
        _add_picture_fit(slide, gif_bytes, Inches(0.70), y_gif, Inches(7.25), Inches(4.12))

        drag = self.drag or {}
        d_res = drag.get("result")
        cd_used = drag.get("used", getattr(d_res, "cd", 0.47) if d_res else 0.47)
        re_val = getattr(d_res, "reynolds", 0.0) if d_res else 0.0
        regime = getattr(d_res, "regime", "湍流") if d_res else "湍流"
        fd_kgf = kgf(self.work["body_drag"]) or 0.0
        fl_kgf = kgf(self.work["aero_lift"]) or 0.0
        aoa_deg = 0.0
        if not self.is_sphere:
            aoa_raw = self.work.get("trim_aoa_deg")
            if aoa_raw is None:
                aoa_raw = (self.geo.get("tail_panel") or {}).get("aoa", 0.0)
            aoa_deg = float(aoa_raw or 0.0)
        _gif_caption_box(
            slide, Inches(0.70), Inches(5.64), Inches(7.25), Inches(1.14),
            [
                f"蓝/青流动粒子表征绕流速度场（囊体肩部加速偏转、背风侧尾流微幅涡动），当前 Re = {re_val:.2e}（{regime.split('（', 1)[0]}）。",
                f"红色脉动矢量表示工作风阻力 FD = {fd_kgf:.1f} kgf（CD = {cd_used:.3f}）"
                + (f"；绿色矢量表示飞艇在正迎角 α = {aoa_deg:.1f}°（橙虚线纵轴相对水平来流抬头）下产生的气动升力 FL = {fl_kgf:.1f} kgf。"
                   if fl_kgf > 0.1 else "，纯迎风球体无气动升力。"),
                "正迎角下艇身与尾翼使水平来流向下偏转，反作用力形成向上的气动升力 FL，与风阻 FD 一并计入系留缆绳校核。",
            ],
        )
        _card(slide, Inches(8.30), Inches(1.02), Inches(4.48), Inches(1.85), "气动特征参数", BLUE)
        _textbox(slide, Inches(8.45), Inches(1.42), Inches(2.0), Inches(0.46), f"CD = {cd_used:.3f}", size=19, bold=True, color=BLUE)
        _textbox(slide, Inches(10.50), Inches(1.42), Inches(2.1), Inches(0.46), f"Re = {re_val:.1e}", size=14.5, bold=True, color=TEAL)
        aoa_line = f"  |  配平迎角 α = {aoa_deg:.1f}°" if (not self.is_sphere and (abs(aoa_deg) > 0.05 or fl_kgf > 0.1)) else ""
        _textbox(slide, Inches(8.45), Inches(1.96), Inches(4.18), Inches(0.76),
                 f"阻力面积 ΣCD·S = {self.inp.drag_area:.2f} m²{aoa_line}\n"
                 f"工作风风阻 {n(kgf(self.work['body_drag']), 1)} kgf  |  气动升力 {n(kgf(self.work['aero_lift']), 1)} kgf",
                 size=9.5, color=TEXT_DARK)

        # 右下：阻力系数构成表（完整展示依据说明，不截断）
        y_rb = _card(slide, Inches(8.30), Inches(3.05), Inches(4.48), Inches(3.87), "风阻系数构成明细", SLATE_DARK)
        if d_res and getattr(d_res, "components", None):
            c_rows = [(c.name, n(c.value, 3), c.basis) for c in d_res.components]
            c_rows.append(("模型合计", n(d_res.cd, 3), f"合理范围 {d_res.low:.3f} ~ {d_res.high:.3f}"))
        else:
            c_rows = [("采用风阻系数", n(cd_used, 3), "手动/默认")]
        _styled_table(slide, Inches(8.42), y_rb, Inches(4.24), Inches(3.32),
                      ["分项", "系数", "依据"], c_rows, [1.22, 0.68, 2.34], font_pt=8.0)

    # ---- 5. 风场廓线与阵风脉动（动态图 + 动图说明）
    def slide_wind_profile(self):
        slide = self._new_slide("04 风场分析", "高空风速廓线与阵风脉动（动态仿真）", "push")
        y_gif = _card(slide, Inches(0.55), Inches(1.02), Inches(7.35), Inches(5.90), "高空风廓线与阵风脉动包络动态图", BLUE)
        _add_picture_fit(slide, make_wind_gust_gif(self.ctx), Inches(0.70), y_gif, Inches(7.05), Inches(4.12))
        ww, sw = self.work["wind"], self.surv["wind"]
        _gif_caption_box(
            slide, Inches(0.70), Inches(5.64), Inches(7.05), Inches(1.14),
            [
                f"蓝/红实线为工作风与生存风平均风速廓线，虚线为考虑阵风系数（工作 β = {ww['gust_target']:.2f}）后的峰值风速包络。",
                f"动态浅蓝阴影与青色箭头实时演示目标高度 {self.inp.target_height:.0f} m 及以下各层的阵风脉动幅值变化。",
                f"目标高度处工作风速 {ww['speed_target']:.1f} m/s、生存风速 {sw['speed_target']:.1f} m/s，为缆绳与膜材峰值强度校核基准。",
            ],
        )

        # 右上：静态风廓线图（含风级色带）
        y_rt = _card(slide, Inches(8.10), Inches(1.02), Inches(4.68), Inches(2.90), "风级分区与基准廓线", CYAN)
        if self.images.get("wind"):
            _add_picture_fit(slide, self.images["wind"], Inches(8.22), y_rt, Inches(4.44), Inches(2.35))

        # 右下：工作风 vs 生存风对比表
        y_rb = _card(slide, Inches(8.10), Inches(4.08), Inches(4.68), Inches(2.84), "工作风 vs 生存风参数", SLATE_DARK)
        w, s = self.work["wind"], self.surv["wind"]
        w_rows = [
            ("10 m 风速 / m·s⁻¹", n(w["speed_10"], 1), n(s["speed_10"], 1)),
            ("蒲福风级", f"{beaufort_level(w['speed_10'])} 级", f"{beaufort_level(s['speed_10'])} 级"),
            ("目标高度风速 / m·s⁻¹", n(w["speed_target"], 1), n(s["speed_target"], 1)),
            ("平均动压 q / Pa", n(w["pressure_target_kpa"] * 1000, 1), n(s["pressure_target_kpa"] * 1000, 1)),
            ("阵风系数 β / 峰值动压", f"{n(w['gust_target'], 2)} / {n(w['pressure_target_kpa']*w['gust_target']*1000, 0)}Pa",
             f"{n(s['gust_target'], 2)} / {n(s['pressure_target_kpa']*s['gust_target']*1000, 0)}Pa"),
        ]
        _styled_table(slide, Inches(8.22), y_rb, Inches(4.44), Inches(2.25),
                      ["项目", "工作风", "生存风"], w_rows, [1.85, 1.28, 1.31], font_pt=9.0)

    # ---- 6. 浮力构成与重量平衡（瀑布图 + 原生柱状图）
    def slide_buoyancy_balance(self):
        slide = self._new_slide("05 浮力平衡", "浮力修正瀑布图与重量平衡", "push")
        y_left = _card(slide, Inches(0.55), Inches(1.02), Inches(6.95), Inches(5.90), "浮力与重量平衡瀑布图", TEAL)
        if self.images.get("budget"):
            _add_picture_fit(slide, self.images["budget"], Inches(0.70), y_left, Inches(6.65), Inches(5.28))

        # 右上：原生柱状图对比
        y_rt = _card(slide, Inches(7.70), Inches(1.02), Inches(5.08), Inches(3.05), "关键浮力/重量对比 (kgf / kg)", BLUE)
        mean = self.work["mean"]
        anchor_net = kn_to_kg(mean["net_buoyancy"]) if mean["flyable"] else 0.0
        cdata = CategoryChartData()
        cdata.categories = ["场地满充", "目标毛浮力", "系统总重", "静净浮力", "锚点净浮力"]
        cdata.add_series("数值", [
            round(self.gas["field_total_lift_kg"], 1),
            round(self.gas["lift_governing_kg"], 1),
            round(self.res["mass_total_kg"], 1),
            round(self.res["static_net_kg"], 1),
            round(anchor_net, 1),
        ])
        cf = slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(7.85), y_rt, Inches(4.78), Inches(2.50), cdata)
        ch = cf.chart
        ch.has_legend = False
        _style_chart_axes(ch, cat_pt=8.5, val_pt=8.5)
        pl = ch.plots[0]
        pl.has_data_labels = True
        pl.data_labels.position = XL_LABEL_POSITION.OUTSIDE_END
        pl.data_labels.font.name = FONT_NAME
        pl.data_labels.font.size = Pt(8.5)

        # 右下：逐项修正表
        y_rb = _card(slide, Inches(7.70), Inches(4.22), Inches(5.08), Inches(2.70), "毛浮力逐项修正明细 (kgf)", SLATE_DARK)
        level = self.gas["field_total_lift_kg"]
        b_rows = [("场地总浮升力（满容积）", "—", n(level, 1))]
        for _, lbl, delta in self.gas["lift_steps"]:
            level += delta
            b_rows.append((lbl, f"{delta:+.1f}", n(level, 1)))
        b_rows.append(("设计毛浮力取值", "—", n(self.gas["lift_governing_kg"], 1)))
        _styled_table(slide, Inches(7.85), y_rb, Inches(4.78), Inches(2.12),
                      ["修正项目", "变化量", "累计 kgf"], b_rows[:7], [2.4, 1.15, 1.23], font_pt=9.0)

    # ---- 7. 气体热力学与副气囊呼吸（动态图 + 动图说明 + 原生堆叠柱状图）
    def slide_gas_breathing(self):
        slide = self._new_slide("06 气体呼吸", "气体状态变化与副气囊呼吸（动态仿真）", "fade")
        y_gif = _card(slide, Inches(0.55), Inches(1.02), Inches(7.35), Inches(5.90), "囊体热胀冷缩与副气囊呼吸动态图", TEAL)
        _add_picture_fit(slide, make_gas_breathing_gif(self.ctx), Inches(0.70), y_gif, Inches(7.05), Inches(4.12))
        _gif_caption_box(
            slide, Inches(0.70), Inches(5.64), Inches(7.05), Inches(1.14),
            [
                f"绿色区为氦气主气囊，下方蓝色弧形区为副气囊空气；动图依次循环展示场地充装、高空最热/最冷与滞空末期状态。",
                f"升温/上升时主气囊膨胀压缩副气囊并触发超压排气（橙箭头），降温/下降时风机向副气囊补气（蓝箭头）以维持囊体保形超压。",
                f"副气囊额定容积 {self.gas['aux_volume']:.1f} m³，升降换气量 {self.gas['aux_exchange']:.1f} m³，运行超压下需风机送风 ≥ {(self.res.get('ballonet_fan') or {}).get('q_req_m3_h', 0.0):.0f} m³/h。",
            ],
        )

        # 右上：原生堆叠柱状图（各工况氦气 vs 空气）
        y_rt = _card(slide, Inches(8.10), Inches(1.02), Inches(4.68), Inches(3.25), "各工况气体体积分配 (m³)", CYAN)
        states = self.gas.get("volume_states") or []
        short_state = {"fill": "场地充装", "hot": "高空最热", "cold": "高空最冷",
                       "night": "地面最冷", "hot_end": "末期最热"}
        if states:
            cdata = CategoryChartData()
            cdata.categories = [short_state.get(s.get("key"), s["label"][:5]) for s in states]
            cdata.add_series("氦气", [round(s["helium"], 1) for s in states])
            cdata.add_series("副气囊空气", [round(s["air"], 1) for s in states])
            cf = slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_STACKED, Inches(8.22), y_rt, Inches(4.44), Inches(2.70), cdata)
            ch = cf.chart
            _style_chart_axes(ch, cat_pt=8.5, val_pt=8.5, min_val=0.0)
            ch.has_legend = True
            ch.legend.position = XL_LEGEND_POSITION.TOP
            ch.legend.include_in_layout = False
            ch.legend.font.name = FONT_NAME
            ch.legend.font.size = Pt(8.5)

        # 右下：气体关键指标表
        y_rb = _card(slide, Inches(8.10), Inches(4.42), Inches(4.68), Inches(2.50), "气体与换气关键参数", SLATE_DARK)
        g_rows = [
            ("初始充盈度 / 建议充盈度", f"{n(self.gas['fill_fraction'], 3)} / {n(self.gas['fill_recommended'], 3)}"),
            ("压力高度（离地）", f"{n(self.gas['pressure_height'], 0)} m"),
            ("滞空逸出量 / 末期纯度", f"{n(self.gas['leak_volume'], 2)} m³ / {n(self.gas['purity_end'], 1)}%"),
            ("升降换气量 / 平均流量", f"{n(self.gas['aux_exchange'], 1)} m³ / {n(self.gas['aux_flow_m3_min'] * 60, 0)} m³/h"),
        ]
        _styled_table(slide, Inches(8.22), y_rb, Inches(4.44), Inches(1.90), ["参数", "数值"], g_rows, [2.25, 2.19], font_pt=9.0)

    # ---- 8. 系留动态平衡与受力（动态图 + 动图说明）
    def slide_tether_dynamics(self):
        slide = self._new_slide("07 系留力学", "系留姿态摆动与缆绳受力分析（动态仿真）", "push")
        y_gif = _card(slide, Inches(0.55), Inches(1.02), Inches(7.35), Inches(5.90), "系留姿态随阵风摆动动态图", BLUE)
        _add_picture_fit(slide, make_tether_motion_gif(self.ctx), Inches(0.70), y_gif, Inches(7.05), Inches(4.12))
        wm = self.work["mean"]
        _gif_caption_box(
            slide, Inches(0.70), Inches(5.64), Inches(7.05), Inches(1.14),
            [
                "动图模拟工作风阵风脉动下囊体随风向下风侧摆动与悬链线形态实时响应，直观展现净浮力（绿）、风阻（红）与缆绳拉力（橙）的动态平衡。",
                (f"当前工作风下缆绳悬空，水平漂移 {wm['drift']:.0f} m、锚点悬链角 {wm['angle_deg']:.1f}°、阵风峰值拉力 {n(kgf(self.work['peak_tension']), 0)} kgf。"
                 if wm["flyable"] else "当前工作风下净浮力不足，缆绳呈红色拖地预警状态，需增容或减重。"),
                "右侧静态对比图叠加了工作风与生存风姿态，便于直接比对极端工况下的压低高度与漂移增量。",
            ],
        )

        # 右上：静态叠加对比图
        y_rt = _card(slide, Inches(8.10), Inches(1.02), Inches(4.68), Inches(2.75), "工作风 / 生存风姿态叠加", AMBER)
        if self.images.get("tether"):
            _add_picture_fit(slide, self.images["tether"], Inches(8.22), y_rt, Inches(4.44), Inches(2.20))

        # 右下：系留受力数据表
        y_rb = _card(slide, Inches(8.10), Inches(3.92), Inches(4.68), Inches(3.00), "系留状态与缆绳拉力 (kgf)", SLATE_DARK)
        wm, sm = self.work["mean"], self.surv["mean"]
        t_rows = [
            ("缆绳状态", "悬空" if wm["flyable"] else "拖地", "悬空" if sm["flyable"] else "拖地"),
            ("水平漂移 / m", n(wm["drift"], 1) if wm["flyable"] else "—", n(sm["drift"], 1) if sm["flyable"] else "—"),
            ("锚点悬链角 / °", n(wm["angle_deg"], 1) if wm["flyable"] else "—", n(sm["angle_deg"], 1) if sm["flyable"] else "—"),
            ("顶端拉力(均) / kgf", n(kgf(wm["tension"]), 1), n(kgf(sm["tension"]), 1)),
            ("阵风峰值拉力 / kgf", n(kgf(self.work["peak_tension"]), 1), n(kgf(self.surv["peak_tension"]), 1)),
        ]
        _styled_table(slide, Inches(8.22), y_rb, Inches(4.44), Inches(2.42),
                      ["项目", "工作风", "生存风"], t_rows, [1.9, 1.25, 1.29], font_pt=9.0)

    # ---- 8.5 地面锚泊受力与分级绳组校核（动态图 + 动图说明 + 锚泊校核表）
    def slide_mooring(self):
        moor = self.res.get("mooring")
        if not moor:
            return
        slide = self._new_slide("08 锚泊校核", "地面锚泊受力与分级绳组校核（动态仿真）", "fade")
        y_gif = _card(slide, Inches(0.55), Inches(1.02), Inches(7.35), Inches(5.90),
                      "锚泊阵风脉动与迎风张紧受力动态图", CYAN)
        _add_picture_fit(slide, make_mooring_dynamics_gif(self.ctx), Inches(0.70), y_gif, Inches(7.05), Inches(4.12))

        if moor["mode"] == "sphere":
            notes = [
                f"左图演示地面满充净浮力（{n(kgf(moor['net_lift']), 0)} kgf）与峰值风阻（{n(kgf(moor['drag']), 0)} kgf）作用下，迎风侧主绳与 V 形双肢（1 根 = 2 肢）同步张紧、背风侧松弛的受力状态。",
                f"右图俯视展示圆周 {moor.get('main_count', 16)} 根主绳中迎风侧 {moor.get('taut', '—')} 根张紧扇区，红线高亮最不利主绳（拉力 {n(kgf(moor['main_tension']), 0)} kgf）。",
                f"各级锚泊支绳按连续穿环 V 形分支（不均系数 K = {self.inp.load_nonuniformity:g}）与有效破断折减校核，详见右侧分级表。",
            ]
        else:
            v_hold = moor.get("vertical_tie_down", max(moor["net_lift"], 0.0) + moor["aero_lift"])
            notes = [
                f"动图演示飞艇绕锚泊塔风标迎风时的力系解耦：旋转头锥仅承受水平峰值风阻（{n(kgf(moor['main_tension']), 0)} kgf）。",
                f"向上的满充净浮力与气动升力合力（{n(kgf(v_hold), 0)} kgf）由腹下锚泊绳向下拉住抵消，不叠加至头锥。",
                "右侧给出头锥拉绳与头锥拉点单根/单点风载及安全系数校核结果。",
            ]
        _gif_caption_box(slide, Inches(0.70), Inches(5.64), Inches(7.05), Inches(1.14), notes)

        # 右上：锚泊静态示意图或关键受力卡
        y_rt = _card(slide, Inches(8.10), Inches(1.02), Inches(4.68), Inches(2.75),
                     "锚泊受力工程示意图" if self.images.get("mooring") else "锚泊工况关键受力指标", TEAL)
        if self.images.get("mooring"):
            _add_picture_fit(slide, self.images["mooring"], Inches(8.22), y_rt, Inches(4.44), Inches(2.20))
        else:
            m_kpi = [
                ("锚泊风速 / 阵风动压", f"{n(moor['speed'], 1)} m/s / {moor['pressure_kpa'] * moor['gust'] * 1000:.0f} Pa"),
                ("地面满充净浮力", f"{n(kgf(moor['net_lift']), 1)} kgf"),
                ("峰值风阻 / 气动升力", f"{n(kgf(moor['drag']), 1)} / {n(kgf(moor['aero_lift']), 1)} kgf"),
                ("最不利主绳 / 头锥合力", f"{n(kgf(moor['main_tension']), 1)} kgf"),
            ]
            _styled_table(slide, Inches(8.22), y_rt, Inches(4.44), Inches(2.18),
                          ["项目", "计算值"], m_kpi, [2.1, 2.34], font_pt=9.0)

        # 右下：锚泊绳组与拉点分级校核表
        y_rb = _card(slide, Inches(8.10), Inches(3.92), Inches(4.68), Inches(3.00), "锚泊分级绳组与拉点校核", SLATE_DARK)
        stage_rows = [
            (f"{r['label']}({r['count']})",
             f"{n(kgf(r['load']), 0)} kgf",
             n(r["sf"]),
             verdict_of(r["sf"], r["required"]) if r["sf"] is not None else "未校核")
            for r in moor.get("stages", [])[:6]
        ]
        if stage_rows:
            _styled_table(slide, Inches(8.22), y_rb, Inches(4.44), Inches(2.42),
                          ["分级项目", "单根/点载荷", "SF", "判定"], stage_rows, [1.62, 1.18, 0.72, 0.92], font_pt=8.8)
        else:
            _textbox(slide, Inches(8.28), y_rb + Inches(0.4), Inches(4.3), Inches(0.8),
                     "当前未启用锚泊分级绳组或拉点参数。", size=10, color=TEXT_MUTED)

    # ---- 9. 强度校核与风速敏感性（原生折线图 + 校核汇总）
    def slide_checks_sensitivity(self):
        tag = "09 校核与敏感性" if self.res.get("mooring") else "08 校核与敏感性"
        slide = self._new_slide(tag, "风速敏感性曲线与强度安全校核", "push")
        sens = self.ctx.get("sensitivity") or []

        y_left = _card(slide, Inches(0.55), Inches(1.02), Inches(6.95), Inches(5.90), "风速敏感性分析（峰值拉力与缆绳安全系数）", BLUE)
        if self.images.get("sensitivity"):
            _add_picture_fit(slide, self.images["sensitivity"], Inches(0.70), y_left, Inches(6.65), Inches(5.28))
        elif sens:
            picks = sens if len(sens) <= 10 else [sens[round(i * (len(sens) - 1) / 9)] for i in range(10)]
            cdata = CategoryChartData()
            cdata.categories = [f"{r['speed_10']:.1f}" for r in picks]
            cdata.add_series("峰值拉力 (kgf)", [round(kgf(r["peak_tension"]) or 0.0, 0) for r in picks])
            cf = slide.shapes.add_chart(XL_CHART_TYPE.LINE_MARKERS, Inches(0.75), y_left, Inches(6.55), Inches(5.20), cdata)
            _style_chart_axes(cf.chart, cat_pt=8.5, val_pt=8.5)
            cf.chart.has_legend = True
            cf.chart.legend.position = XL_LEGEND_POSITION.TOP
            cf.chart.legend.font.name = FONT_NAME
            cf.chart.legend.font.size = Pt(8.5)

        # 右侧：完整强度校核表
        y_right = _card(slide, Inches(7.70), Inches(1.02), Inches(5.08), Inches(5.90), "结构强度与稳定性校核汇总", GREEN)
        w, s, req = self.work, self.surv, self.req
        wm, sm = w["mean"], s["mean"]
        c_rows = [
            ("工作 · 缆绳不拖地", "悬空" if wm["flyable"] else "拖地", "悬空", "合格" if wm["flyable"] else "不合格"),
            ("工作 · 锚点离地角", f"{n(wm['angle_deg'], 1)}°" if wm["flyable"] else "—", f"≥{req.min_angle_deg:g}°",
             "合格" if (wm["flyable"] and wm["angle_deg"] >= req.min_angle_deg) else "不合格"),
            ("工作 · 主系留缆安全系数", n(w["cable_sf"]), f"≥{req.cable_sf:g}", verdict_of(w["cable_sf"], req.cable_sf)),
            ("工作 · 膜材安全系数", n(w["film"]["sf"]), f"≥{req.film_sf:g}", verdict_of(w["film"]["sf"], req.film_sf)),
            ("工作 · 系留拉点安全系数", n(w["pull"]["sf"]), f"≥{req.film_sf:g}", verdict_of(w["pull"]["sf"], req.film_sf) if w["pull"]["load"] is not None else "未校核"),
            ("生存 · 主系留缆安全系数", n(s["cable_sf"]), f"≥{req.survival_sf:g}", verdict_of(s["cable_sf"], req.survival_sf)),
            ("生存 · 膜材安全系数", n(s["film"]["sf"]), f"≥{req.survival_sf:g}", verdict_of(s["film"]["sf"], req.survival_sf)),
        ]
        ropes = [r for r in s.get("ropes", []) if not r["is_pull"] and r["sf"] is not None]
        if ropes:
            weak = min(ropes, key=lambda r: r["sf"] / r["required"])
            c_rows.append((f"生存 · {weak['label']}安全系数", n(weak["sf"]), f"≥{weak['required']:g}", verdict_of(weak["sf"], weak["required"])))
        moor = self.res.get("mooring")
        if moor:
            checked = [r for r in moor["stages"] if r["sf"] is not None]
            if checked:
                weak = min(checked, key=lambda r: r["sf"] / r["required"])
                c_rows.append((f"锚泊 · {weak['label']}", n(weak["sf"]), f"≥{weak['required']:g}", verdict_of(weak["sf"], weak["required"])))
            elif moor["failures"]:
                c_rows.append(("锚泊工况", "—", "—", "不合格"))
        c_rows += [
            ("最大允许风速(10m)", f"{n(self.maxw['speed_10'], 1)} m/s", f"≥{w['wind']['speed_10']:.1f}",
             "合格" if self.maxw["scale"] >= 1.0 else "不合格"),
        ]
        _styled_table(slide, Inches(7.85), y_right, Inches(4.78), Inches(5.20),
                      ["校核项", "计算值", "要求", "判定"], c_rows, [2.05, 1.05, 0.85, 0.83], font_pt=9.5)

    # ---- 10. 选型曲线（可选）
    def slide_sweep(self):
        num = 10 if self.res.get("mooring") else 9
        slide = self._new_slide(f"{num:02d} 尺寸选型", "设计尺寸参数化选型曲线", "push")
        y_left = _card(slide, Inches(0.55), Inches(1.02), Inches(12.23), Inches(5.90),
                       f"{'直径' if self.is_sphere else '长度'}缩放选型包络与安全裕度", BLUE)
        _add_picture_fit(slide, self.images["sweep"], Inches(0.75), y_left, Inches(11.83), Inches(5.25))

    # ---- 11. 结论与建议
    def slide_conclusion(self):
        num = 10 + (1 if self.res.get("mooring") else 0) + (1 if self.images.get("sweep") else 0)
        slide = self._new_slide(f"{num:02d} 结论建议", "设计总评与工程建议", "fade")
        state, text = self.overall()
        banner_col = {"ok": GREEN, "pending": AMBER, "fail": RED}[state]
        _rect(slide, Inches(0.55), Inches(1.02), Inches(12.23), Inches(0.86), banner_col, rounded=True)
        _textbox(slide, Inches(0.80), Inches(1.02), Inches(11.73), Inches(0.86),
                 "总体结论：" + {"ok": "设计方案合格，满足全部校核条件", "pending": "结论待完善：" + text,
                               "fail": "存在未通过项：" + text}[state],
                 size=17, bold=True, color=WHITE, valign=MSO_ANCHOR.MIDDLE)

        # 三大支柱卡片
        margins = [("缆绳·工作", self.work["cable_sf"], self.req.cable_sf),
                   ("缆绳·生存", self.surv["cable_sf"], self.req.survival_sf),
                   ("膜材·工作", self.work["film"]["sf"], self.req.film_sf)]
        checked = [(lbl, v / r) for lbl, v, r in margins if v is not None]
        weak_str = f"{min(checked, key=lambda x: x[1])[0]} ({min(checked, key=lambda x: x[1])[1]:.2f}×)" if checked else "待输入强度"

        pillars = [
            ("01 浮力与姿态", f"静净浮力 {self.res['static_net_kg']:.1f} kgf",
             f"锚点角 {n(self.work['mean']['angle_deg'], 1)}° | 漂移 {n(self.work['mean']['drift'], 0)} m", TEAL),
            ("02 强度最薄弱环节", weak_str,
             f"工作峰值拉力 {n(kgf(self.work['peak_tension']), 1)} kgf", AMBER),
            ("03 运行风速红线", f"{n(self.maxw['speed_10'], 1)} m/s ({beaufort_level(self.maxw['speed_10'])} 级)",
             f"风速裕度 {100 * (self.maxw['scale'] - 1):.0f}%", BLUE if self.maxw["scale"] >= 1.0 else RED),
        ]
        for idx, (title, main, sub, col) in enumerate(pillars):
            x = Inches(0.55 + idx * 4.14)
            y_c = _card(slide, x, Inches(2.08), Inches(3.95), Inches(1.85), title, col)
            _textbox(slide, x + Inches(0.18), y_c + Inches(0.08), Inches(3.60), Inches(0.55), main, size=18, bold=True, color=col)
            _textbox(slide, x + Inches(0.18), y_c + Inches(0.75), Inches(3.60), Inches(0.45), sub, size=10.5, color=TEXT_DARK)

        # 下方：精简工程建议（最多 4 条，简明扼要）
        y_adv = _card(slide, Inches(0.55), Inches(4.12), Inches(12.23), Inches(2.80), "核心工程建议", SLATE_DARK)
        from report_docx import Report as DocxReport
        advice = DocxReport(self.ctx).suggestions(state == "ok")[:4]
        _styled_table(slide, Inches(0.75), y_adv, Inches(11.83), Inches(2.18),
                      ["序号", "建议措施"], [(f"{i}", item) for i, item in enumerate(advice, 1)],
                      [0.9, 10.93], font_pt=10.5)


def generate(output, ctx):
    """生成 .pptx 到文件路径或可写二进制流，返回 output。"""
    prs = PptReport(ctx).build()
    prs.save(output)
    return output
