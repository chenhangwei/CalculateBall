"""交互式三维浮空器工程视口：基于 numpy 向量化投影与 QPainter 高清渲染。

支持：
- 球形系留气球（含兜帆/翼帆）与流线形系留飞艇（4 种线型族 + 十字/X/倒Y 3D 尾翼）
- 工程透视（内部副气囊、氦气界面与气动流线动画）、膜材应力与超压云图、全缆绳系留场景
- 鼠标左键旋转、右键平移、滚轮缩放、预设视角与三维参数标注
"""
import math

import numpy as np
from PyQt5.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen,
                         QPolygonF)
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                             QSlider, QVBoxLayout, QWidget)

from aerostat_physics import KGF_PER_KN
from aerostat_tail import naca00xx_profile
from i18n import tr


def _hull_profile_r(shape, t_arr):
    """按 geometry['shape'] 计算沿轴线 t in [0, 1] 的局部半径向量 r(t) 及轴向坐标 x(t)。

    飞艇严格复用 Airship.radius_at（或 shape['hull_pts']），保证 3D 视口、PPT、CAD 与物理计算 100% 同源一致。
    """
    if shape["kind"] == "sphere":
        a, b = float(shape["a"]), float(shape["b"])
        # z_norm in [-1, 1], r = b * sqrt(1 - z^2), z = a * z_norm
        z_norm = 2.0 * t_arr - 1.0
        r = b * np.sqrt(np.clip(1.0 - z_norm * z_norm, 0.0, 1.0))
        return z_norm * a, r

    a1, a2, b = float(shape["a1"]), float(shape["a2"]), float(shape["b"])
    length = a1 + a2
    x = t_arr * length - 0.5 * length  # 3D 视口中心在 0
    x_rel = t_arr * length - a1        # 相对最大截面坐标 [-a1, a2]

    hull_pts = shape.get("hull_pts")
    if hull_pts and len(hull_pts) >= 2:
        hx = np.asarray([pt[0] for pt in hull_pts], dtype=float)
        hr = np.asarray([pt[1] for pt in hull_pts], dtype=float)
        r = np.interp(x_rel, hx, hr, left=0.0, right=0.0)
        return x, np.clip(r, 0.0, b)

    from Airship import Airship
    profile = shape.get("hull_profile", shape.get("profile", "两段半椭球（通用·系留/飞行）"))
    ratio = (2.0 * b) / max(length, 1e-9)
    center = a1 / max(length, 1e-9)
    ship = Airship(length, ratio, center, 16, 0.04, profile=profile)
    r = np.asarray([ship.radius_at(float(xx)) for xx in x_rel], dtype=float)
    return x, np.clip(r, 0.0, b)


def _build_revolved_mesh(shape, n_axial=40, n_circ=24, cutaway=False, pitch_rad=0.0):
    """生成回转体三角面片：返回 (vertices (N,3), faces (M,3), axial_t (M,))。"""
    # 余弦加密采样：在鼻尖 (t=0) 与尾尖 (t=1) 加密采样点，避免端头出现多边形尖角
    s = np.linspace(0.0, 1.0, n_axial)
    t = 0.5 * (1.0 - np.cos(math.pi * s))
    phi_max = 1.5 * math.pi if cutaway else 2.0 * math.pi
    n_c = int(n_circ * 0.75) if cutaway else n_circ
    phi = np.linspace(0.0, phi_max, n_c + 1)

    ax, r = _hull_profile_r(shape, t)
    # 气球绕 Z 轴竖直旋转；飞艇沿 X 轴水平（鼻端 -X，尾端 +X）
    tt, pp = np.meshgrid(np.arange(n_axial), np.arange(n_c + 1), indexing="ij")
    rr = r[tt]
    aa = ax[tt]
    ang = phi[pp]

    if shape["kind"] == "sphere":
        vx = rr * np.cos(ang)
        vy = rr * np.sin(ang)
        vz = aa
    else:
        # 飞艇：X 轴为艇身轴线（鼻端在 -X，迎风向左），Y 为左右，Z 为上下
        vx0 = aa
        vy = rr * np.sin(ang)
        vz0 = rr * np.cos(ang)
        # 俯仰角 pitch_rad：正攻角抬头（鼻端 -X 向上 +Z）
        cp, sp = math.cos(pitch_rad), math.sin(pitch_rad)
        vx = vx0 * cp + vz0 * sp
        vz = -vx0 * sp + vz0 * cp

    verts = np.stack([vx.ravel(), vy.ravel(), vz.ravel()], axis=1)
    stride = n_c + 1
    i0 = np.arange(n_axial - 1)[:, None] * stride + np.arange(n_c)[None, :]
    i1 = i0 + 1
    i2 = i0 + stride
    i3 = i2 + 1
    f1 = np.stack([i0, i2, i1], axis=-1).reshape(-1, 3)
    f2 = np.stack([i1, i2, i3], axis=-1).reshape(-1, 3)
    faces = np.concatenate([f1, f2], axis=0)
    t_face = np.repeat(0.5 * (t[:-1] + t[1:]), n_c)
    axial_t = np.concatenate([t_face, t_face], axis=0)
    return verts, faces, axial_t


def _build_gore_seam_lines(shape, divide_n, cutaway=False, pitch_rad=0.0, n_pts=36):
    """按实际开片数 divide_n 生成球体/飞艇表面经向（纵向）热合拼缝线列表。

    返回列表元素为 (pts (K,3), outward_normals (K,3))。
    """
    n_g = int(divide_n or 0)
    if n_g < 2:
        return []
    t = np.linspace(0.0, 1.0, n_pts)
    ax, r = _hull_profile_r(shape, t)
    r_out = r * 1.003  # 略外扩防与主壳表面重合闪烁
    phi_limit = 1.5 * math.pi + 1e-6 if cutaway else 2.0 * math.pi
    cp, sp = math.cos(pitch_rad), math.sin(pitch_rad)

    seams = []
    for k in range(n_g):
        ang = 2.0 * math.pi * k / n_g
        if cutaway and ang > phi_limit:
            continue
        ca, sa = math.cos(ang), math.sin(ang)
        if shape["kind"] == "sphere":
            pts = np.stack([r_out * ca, r_out * sa, ax], axis=1)
            nx = np.full(n_pts, ca)
            ny = np.full(n_pts, sa)
            nz = np.zeros(n_pts)
            norms = np.stack([nx, ny, nz], axis=1)
        else:
            vx0 = ax
            vy = r_out * sa
            vz0 = r_out * ca
            vx = vx0 * cp + vz0 * sp
            vz = -vx0 * sp + vz0 * cp
            pts = np.stack([vx, vy, vz], axis=1)
            # 径向外法向同样绕 Y 轴按俯仰角旋转
            n_x0 = np.zeros(n_pts)
            n_y = np.full(n_pts, sa)
            n_z0 = np.full(n_pts, ca)
            n_x = n_x0 * cp + n_z0 * sp
            n_z = -n_x0 * sp + n_z0 * cp
            norms = np.stack([n_x, n_y, n_z], axis=1)
        seams.append((pts, norms))
    return seams


def _sphere_seam_height(a, aux_ratio):
    """求球体/椭球底部共壳对称翻折隔膜的接缝高度 h_seam（满足 2 * V_cap(h_seam) = aux_ratio * V）。"""
    target = min(max(float(aux_ratio), 0.01), 0.90) * 0.5
    lo, hi = 0.0, a
    for _ in range(32):
        mid = 0.5 * (lo + hi)
        frac = mid * mid * (3.0 * a - mid) / (4.0 * a * a * a)
        if frac < target:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def _build_airship_diaphragm_lobe(shape, t0, t1, crown_frac, pitch_rad=0.0, n_u=18, n_v=14):
    """生成贴合飞艇下腹内壁、上方圆润拱起的共壳隔膜副气囊单室三维网格。"""
    u = np.linspace(0.0, 1.0, n_u)
    t = t0 + (t1 - t0) * u
    x_arr, r_arr = _hull_profile_r(shape, t)
    r_in = r_arr * 0.990  # 略缩防 Z-fighting

    # 底部贴壁半张角随 u 从 0 平滑增至 theta_max 再回 0，确保首尾锚定在艇腹
    theta_max = math.radians(52.0 + 36.0 * min(max(crown_frac, 0.15), 1.0))
    sin_u = np.sin(np.pi * u)
    half_th = theta_max * (np.maximum(sin_u, 0.0) ** 0.55)

    # 每个截面生成一圈闭合环：前一半沿下腹内壁从 -half_th 到 +half_th，后一半沿上拱形隔膜从 +half_th 回到 -half_th
    s_bot = np.linspace(-1.0, 1.0, n_v)
    s_top = np.linspace(1.0, -1.0, n_v)[1:-1]  # 避免端点重复
    n_ring = len(s_bot) + len(s_top)

    vx0 = np.zeros((n_u, n_ring))
    vy = np.zeros((n_u, n_ring))
    vz0 = np.zeros((n_u, n_ring))

    for i in range(n_u):
        ri = float(r_in[i])
        xi = float(x_arr[i])
        th_m = float(half_th[i])
        z_edge = -ri * math.cos(th_m)
        # 满充拱顶高度（对称翻折并限制在上艇壁以内）
        arch_h = (z_edge + ri) * (0.85 + 0.75 * min(crown_frac, 1.0)) * (sin_u[i] ** 0.65)
        z_peak = min(z_edge + arch_h, ri * 0.82)

        # 下壁面（贴合主艇身下腹）
        th_b = s_bot * th_m
        vx0[i, :n_v] = xi
        vy[i, :n_v] = ri * np.sin(th_b)
        vz0[i, :n_v] = -ri * np.cos(th_b)

        # 上拱形隔膜
        if len(s_top) > 0:
            th_t = s_top * th_m
            vx0[i, n_v:] = xi
            vy[i, n_v:] = ri * np.sin(th_t)
            vz0[i, n_v:] = z_edge + (z_peak - z_edge) * np.cos(0.5 * np.pi * s_top)

    cp, sp = math.cos(pitch_rad), math.sin(pitch_rad)
    vx = vx0 * cp + vz0 * sp
    vz = -vx0 * sp + vz0 * cp
    verts = np.stack([vx.ravel(), vy.ravel(), vz.ravel()], axis=1)

    faces = []
    for i in range(n_u - 1):
        row0 = i * n_ring
        row1 = (i + 1) * n_ring
        for j in range(n_ring):
            jn = (j + 1) % n_ring
            faces.append([row0 + j, row1 + j, row0 + jn])
            faces.append([row0 + jn, row1 + j, row1 + jn])
    return verts, np.array(faces, dtype=np.int32)


def _build_ballonet_meshes(shape, aux_ratio, pitch_rad=0.0):
    """生成工程真实结构的副气囊 3D 网格列表 [(verts, faces, color_hex), ...]。

    - 球体：底部共壳拱形隔膜（下球冠紧贴主球内壁，上穹顶沿纬线接缝对称拱起）
    - 飞艇单副气囊：中前部底部共壳拱形隔膜（贴合艇腹，首尾平滑收口）
    - 飞艇双副气囊：浮心前后两室独立拱形隔膜（前囊天蓝、后囊青蓝）
    """
    ratio = max(min(float(aux_ratio or 0.0), 0.85), 0.02)
    if shape["kind"] == "sphere":
        a, b = float(shape["a"]), float(shape["b"])
        h_seam = _sphere_seam_height(a, ratio)
        z_seam = -a + h_seam
        n_lat, n_circ = 12, 24
        # 纬度参数从南极 (-a) 到接缝 (z_seam)，再经上拱隔膜回北极峰 (z_crown)
        z_lower = np.linspace(-a * 0.992, z_seam, n_lat)
        r_lower = b * 0.992 * np.sqrt(np.maximum(1.0 - (z_lower / a) ** 2, 0.0))
        z_upper = (2.0 * z_seam - z_lower[:-1])[::-1]
        r_upper = r_lower[:-1][::-1]
        z_prof = np.concatenate([z_lower, z_upper])
        r_prof = np.concatenate([r_lower, r_upper])

        ang = np.linspace(0.0, 2.0 * np.pi, n_circ + 1)
        rr, aa = np.meshgrid(r_prof, ang, indexing="ij")
        zz = np.broadcast_to(z_prof[:, None], rr.shape)
        vx = rr * np.cos(aa)
        vy = rr * np.sin(aa)
        verts = np.stack([vx.ravel(), vy.ravel(), zz.ravel()], axis=1)

        stride = n_circ + 1
        n_p = len(z_prof)
        i0 = np.arange(n_p - 1)[:, None] * stride + np.arange(n_circ)[None, :]
        i1 = i0 + 1
        i2 = i0 + stride
        i3 = i2 + 1
        f1 = np.stack([i0, i2, i1], axis=-1).reshape(-1, 3)
        f2 = np.stack([i1, i2, i3], axis=-1).reshape(-1, 3)
        faces = np.concatenate([f1, f2], axis=0)
        return [(verts, faces, "#38bdf8")]

    layout = str(shape.get("ballonet_layout", "single"))
    is_dual = (layout == "dual") or ("双" in layout)
    crown_frac = min(max((ratio / 0.35) ** 0.55, 0.25), 1.0)
    if is_dual:
        v_f, f_f = _build_airship_diaphragm_lobe(shape, 0.14, 0.45, crown_frac, pitch_rad)
        v_a, f_a = _build_airship_diaphragm_lobe(shape, 0.53, 0.84, crown_frac, pitch_rad)
        return [(v_f, f_f, "#38bdf8"), (v_a, f_a, "#0284c7")]
    v_s, f_s = _build_airship_diaphragm_lobe(shape, 0.16, 0.72, crown_frac, pitch_rad)
    return [(v_s, f_s, "#38bdf8")]


def _build_ballonet_mesh(shape, aux_ratio, pitch_rad=0.0):
    """兼容接口：返回合并后的内部副气囊 (verts, faces)。"""
    parts = _build_ballonet_meshes(shape, aux_ratio, pitch_rad)
    if len(parts) == 1:
        return parts[0][0], parts[0][1]
    verts_list, faces_list = [], []
    offset = 0
    for v, f, _ in parts:
        verts_list.append(v)
        faces_list.append(f + offset)
        offset += len(v)
    return np.concatenate(verts_list, axis=0), np.concatenate(faces_list, axis=0)


def _build_fin_meshes(shape, pitch_rad=0.0):
    """生成飞艇 3D 尾翼网格列表 [(verts, faces), ...]。"""
    if shape["kind"] != "airship":
        return []
    a1, a2, b = float(shape["a1"]), float(shape["a2"]), float(shape["b"])
    length = a1 + a2
    fin_count = int(round(shape.get("fin_count", 4) or 4))
    layout = shape.get("layout", shape.get("fin_layout", "十字型 (+)"))
    span = float(shape.get("span", shape.get("fin_span", 0.35 * 2 * b)) or 0.35 * 2 * b)
    c_root = float(shape.get("root_chord", shape.get("fin_root_chord", 0.25 * length)) or 0.25 * length)
    c_tip = float(shape.get("tip_chord", shape.get("fin_tip_chord", 0.14 * length)) or 0.14 * length)
    sweep_deg = float(shape.get("sweep_deg", shape.get("fin_sweep_deg", 42.0)) or 42.0)
    t_c = float(shape.get("thickness", shape.get("fin_t_c", 0.15)) or 0.15)

    # 尾翼根部前缘 X 坐标（优先使用 fin_pos_ratio，默认靠近尾部）
    fin_pos_ratio = shape.get("fin_pos_ratio")
    if fin_pos_ratio is not None:
        x_root_le = (float(fin_pos_ratio) - 0.5) * length
    else:
        x_root_le = 0.5 * length - c_root * 1.05
    dx_sweep = span * math.tan(math.radians(min(max(sweep_deg, 5.0), 70.0)))

    if "X" in layout:
        angles = [45.0, 135.0, 225.0, 315.0]
    elif "倒 Y" in layout or "120" in layout or fin_count == 3:
        angles = [0.0, 120.0, 240.0]  # 0=上垂尾, 120/240=下斜尾
    else:
        angles = [0.0, 90.0, 180.0, 270.0]

    prof = naca00xx_profile(t_c, n=8)  # [(x/c, y/c), ...]
    xs_n = np.array([pt[0] for pt in prof])
    ys_n = np.array([pt[1] for pt in prof])
    # 构造翼型截面闭合点：上表面 + 下表面
    xc = np.concatenate([xs_n, xs_n[::-1][1:]])
    yc = np.concatenate([ys_n, -ys_n[::-1][1:]])

    # 根截面沿真实气囊型线贴合（略微嵌入 0.88 倍保证零缝隙），梢截面保持平直外缘
    xr = x_root_le + xc * c_root
    t_root = np.clip((xr + 0.5 * length) / max(length, 1e-6), 0.0, 1.0)
    _, r_hull_root = _hull_profile_r(shape, t_root)
    ur = np.maximum(r_hull_root * 0.88, b * 0.04)
    wr = yc * c_root

    xt = x_root_le + dx_sweep + xc * c_tip
    wt = yc * c_tip
    r_tip_outer = float(np.mean(r_hull_root)) * 0.85 + span
    ut = np.full_like(xt, r_tip_outer)

    meshes = []
    cp, sp = math.cos(pitch_rad), math.sin(pitch_rad)
    for deg in angles:
        rad = math.radians(deg)
        ca, sa = math.cos(rad), math.sin(rad)

        n_pts = len(xc)
        # 映射到 (vx0, vy, vz0)：展向角 rad 从 +Z 顺时针绕 X 轴
        def _to_body(x_a, u_a, w_a):
            vy = u_a * sa + w_a * ca
            vz0 = u_a * ca - w_a * sa
            vx = x_a * cp + vz0 * sp
            vz = -x_a * sp + vz0 * cp
            return np.stack([vx, vy, vz], axis=1)

        vr = _to_body(xr, ur, wr)
        vt = _to_body(xt, ut, wt)
        verts = np.concatenate([vr, vt], axis=0)
        faces = []
        for i in range(n_pts - 1):
            faces.append([i, i + 1, n_pts + i])
            faces.append([i + 1, n_pts + i + 1, n_pts + i])
        # 翼梢封口
        center_tip = vt.mean(axis=0, keepdims=True)
        tip_idx = len(verts)
        verts = np.concatenate([verts, center_tip], axis=0)
        for i in range(n_pts - 1):
            faces.append([n_pts + i, n_pts + i + 1, tip_idx])
        meshes.append((verts, np.array(faces, dtype=np.int32)))
    return meshes


def _nice_step(max_val, target_ticks=5):
    """返回适合工程标尺的规整刻度步长（1 / 2 / 2.5 / 5 × 10^n）。"""
    if max_val <= 0:
        return 10.0
    raw = max_val / max(target_ticks, 1)
    mag = 10.0 ** math.floor(math.log10(raw))
    norm = raw / mag
    for cand in (1.0, 2.0, 2.5, 5.0, 10.0):
        if norm <= cand:
            return cand * mag
    return 10.0 * mag


class _Canvas3D(QWidget):
    """内部 3D 绘图画布，支持鼠标轨道旋转、平移、缩放与多种工程着色模式。"""

    cameraChanged = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(200)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(True)
        self._on_resize_cb = None

        self.data = None
        self.dark = False
        self.mode = "engineering"  # engineering | stress | aero | tether
        self.azim = -38.0
        self.elev = 18.0
        self.zoom = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0

        self.show_labels = True
        self.show_forces = True
        self.show_ballonet = True
        self.show_gores = True
        self.show_survival = True
        self.animate_wind = True
        self.hud_alpha = 195  # 0..255，仅控制浮窗/HUD背景透明度，文字始终 100% 不透明

        self._phase = 0.0
        self._drag_pos = None
        self._drag_btn = None
        self._placed_labels = []
        self._hud_rect = QRectF(12, 12, 285, 102)

        self._timer = QTimer(self)
        self._timer.setInterval(45)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def _tick(self):
        if self.data and self.animate_wind and self.isVisible():
            self._phase = (self._phase + 0.04) % 1.0
            self.update()

    def set_data(self, payload):
        self.data = payload
        self.update()

    def set_mode(self, mode):
        self.mode = "engineering" if mode not in ("engineering", "stress", "tether") else mode
        if self.mode == "tether":
            self.azim, self.elev, self.zoom, self.pan_x, self.pan_y = -12.0, 12.0, 1.0, 0.0, 0.0
        self.update()

    def set_preset(self, preset):
        self.pan_x, self.pan_y, self.zoom = 0.0, 0.0, 1.0
        if preset == "iso":
            self.azim, self.elev = -38.0, 18.0
        elif preset == "side":
            self.azim, self.elev = 0.0, 2.0
        elif preset == "top":
            self.azim, self.elev = 0.0, 88.0
        elif preset == "front":
            self.azim, self.elev = -90.0, 4.0
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._on_resize_cb is not None:
            self._on_resize_cb()

    def mousePressEvent(self, event):
        self._drag_pos = event.pos()
        self._drag_btn = event.button()

    def mouseMoveEvent(self, event):
        if self._drag_pos is None:
            return
        dx = event.x() - self._drag_pos.x()
        dy = event.y() - self._drag_pos.y()
        self._drag_pos = event.pos()
        if self._drag_btn == Qt.LeftButton:
            self.azim = (self.azim + dx * 0.55) % 360.0
            self.elev = max(-85.0, min(88.0, self.elev + dy * 0.45))
        elif self._drag_btn in (Qt.RightButton, Qt.MiddleButton):
            self.pan_x += dx
            self.pan_y += dy
        self.update()

    def mouseReleaseEvent(self, event):
        self._drag_pos = None
        self._drag_btn = None

    def mouseDoubleClickEvent(self, event):
        self.set_preset("iso")

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        factor = 1.12 if delta > 0 else 1.0 / 1.12
        self.zoom = max(0.25, min(6.0, self.zoom * factor))
        self.update()
        event.accept()

    # ---------------------------------------------------------------- 3D 投影核心
    def _rot_matrix(self):
        az = math.radians(self.azim)
        el = math.radians(self.elev)
        ca, sa = math.cos(az), math.sin(az)
        ce, se = math.cos(el), math.sin(el)
        # X: 顺风水平，Y: 垂直屏幕深度，Z: 竖直高度
        rz = np.array([[ca, -sa, 0.0], [sa, ca, 0.0], [0.0, 0.0, 1.0]])
        rx = np.array([[1.0, 0.0, 0.0], [0.0, ce, -se], [0.0, se, ce]])
        # 将世界 (X, Y, Z) 映射到相机 (screen_x, depth, screen_up)
        return rx @ rz

    def _project(self, pts, rot, center, scale, w, h):
        rel = pts - center
        cam = rel @ rot.T
        sx = w * 0.5 + self.pan_x + cam[:, 0] * scale
        sy = h * 0.54 + self.pan_y - cam[:, 2] * scale
        depth = cam[:, 1]
        return sx, sy, depth

    def _draw_mesh(self, p, verts, faces, rot, center, scale, w, h, base_color, alpha=230,
                   stress_values=None, wireframe=False):
        if len(faces) == 0:
            return
        v0 = verts[faces[:, 0]]
        v1 = verts[faces[:, 1]]
        v2 = verts[faces[:, 2]]
        normals = np.cross(v1 - v0, v2 - v0)
        norms = np.linalg.norm(normals, axis=1, keepdims=True)
        normals = normals / np.maximum(norms, 1e-9)

        # 光照方向（世界坐标）
        light = np.array([-0.45, -0.55, 0.70])
        light /= np.linalg.norm(light)
        ndotl = np.clip(normals @ light, -0.2, 1.0)
        intensity = 0.42 + 0.58 * np.maximum(ndotl, 0.0)

        sx, sy, depth = self._project(verts, rot, center, scale, w, h)
        face_depth = depth[faces].mean(axis=1)
        order = np.argsort(face_depth)  # 画家算法：由远及近

        # 相机视线方向（在相机空间为 -Y）
        cam_normals = normals @ rot.T
        r0, g0, b0 = base_color.red(), base_color.green(), base_color.blue()

        p.save()
        if wireframe:
            p.setPen(QPen(QColor(r0, g0, b0, 90), 0.7))
        else:
            p.setPen(Qt.NoPen)

        for idx in order:
            if alpha >= 245 and cam_normals[idx, 1] > 0.15:
                continue
            f = faces[idx]
            poly = QPolygonF([
                QPointF(float(sx[f[0]]), float(sy[f[0]])),
                QPointF(float(sx[f[1]]), float(sy[f[1]])),
                QPointF(float(sx[f[2]]), float(sy[f[2]])),
            ])
            k = float(intensity[idx])
            if stress_values is not None:
                sv = float(stress_values[idx])  # 0..1
                # 蓝 -> 绿 -> 黄 -> 红
                if sv < 0.35:
                    t = sv / 0.35
                    cr, cg, cb = int(40 + 30 * t), int(150 + 60 * t), int(230 - 90 * t)
                elif sv < 0.70:
                    t = (sv - 0.35) / 0.35
                    cr, cg, cb = int(70 + 180 * t), int(210 - 20 * t), int(140 - 110 * t)
                else:
                    t = min((sv - 0.70) / 0.30, 1.0)
                    cr, cg, cb = int(250 - 20 * t), int(190 - 140 * t), int(30)
                col = QColor(min(255, int(cr * k * 1.08)), min(255, int(cg * k * 1.08)),
                             min(255, int(cb * k * 1.08)), alpha)
            else:
                col = QColor(min(255, int(r0 * k)), min(255, int(g0 * k)), min(255, int(b0 * k)), alpha)
            p.setBrush(col)
            p.drawPolygon(poly)
        p.restore()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        self._placed_labels = [self._hud_rect]
        for child in self.children():
            if isinstance(child, QWidget) and child.isVisible():
                self._placed_labels.append(QRectF(child.geometry()))
        self._pending_labels = []

        # 渐变工程背景
        grad = QLinearGradient(0, 0, 0, h)
        if self.dark:
            grad.setColorAt(0.0, QColor("#0d151c"))
            grad.setColorAt(0.65, QColor("#16232e"))
            grad.setColorAt(1.0, QColor("#1b262c"))
            fg = QColor("#eceff1")
            muted = QColor("#90a4ae")
            grid_c = QColor(120, 160, 185, 45)
        else:
            grad.setColorAt(0.0, QColor("#e8f2fb"))
            grad.setColorAt(0.65, QColor("#f5f9fd"))
            grad.setColorAt(1.0, QColor("#eef2f5"))
            fg = QColor("#1e293b")
            muted = QColor("#64748b")
            grid_c = QColor(100, 125, 150, 50)
        p.fillRect(self.rect(), QBrush(grad))

        if not self.data:
            p.setPen(muted)
            p.drawText(self.rect(), Qt.AlignCenter, "输入设计参数后自动生成三维浮空器工程视图")
            p.end()
            return

        d = self.data
        shape = d["shape"]
        rot = self._rot_matrix()

        # 确定场景中心与缩放比例
        is_tether_scene = (self.mode == "tether")
        if is_tether_scene:
            work_st = d["work_state"]
            surv_st = d.get("surv_state") if self.show_survival else None
            max_drift = max(
                float(work_st.get("drift", 0.0) or 0.0),
                float(surv_st.get("drift", 0.0) or 0.0) if surv_st else 0.0,
                10.0,
            )
            max_alt = max(
                float(work_st.get("height", d.get("target_height", 100.0)) or 0.0),
                float(surv_st.get("height", 0.0) or 0.0) if surv_st else 0.0,
                15.0,
            )
            span_m = max(max_drift * 1.32, max_alt * 1.28, 30.0)
            center = np.array([max_drift * 0.48, 0.0, max_alt * 0.48])
            scale = min(w, h) * 0.70 / span_m * self.zoom
            hull_offset = np.array([work_st.get("drift", 0.0), 0.0, work_st.get("height", max_alt)])
            # 全缆场景中若尺寸太小则适当放大浮空器可见度
            hull_vis_scale = max(1.0, min(6.0, span_m / max(d["char_len"] * 7.5, 1.0)))
        else:
            char_len = max(d["char_len"], 1.0)
            center = np.array([0.0, 0.0, 0.0])
            scale = min(w, h) * 0.56 / (char_len * 1.45) * self.zoom
            hull_offset = np.array([0.0, 0.0, 0.0])
            hull_vis_scale = 1.0

        # 1. 地面网格 / 参考平面
        if is_tether_scene:
            grid_z = 0.0
            grid_half = max(span_m * 0.75, 40.0)
        else:
            grid_z = -d["half_h"] * 1.45
            grid_half = d["char_len"] * 1.15
        step = grid_half / 4.0
        p.setPen(QPen(grid_c, 1.0))
        for k in range(-4, 5):
            g = k * step
            pts_x = np.array([[-grid_half + center[0], g, grid_z], [grid_half + center[0], g, grid_z]])
            sx, sy, _ = self._project(pts_x, rot, center, scale, w, h)
            p.drawLine(QPointF(sx[0], sy[0]), QPointF(sx[1], sy[1]))
            pts_y = np.array([[g + center[0], -grid_half, grid_z], [g + center[0], grid_half, grid_z]])
            sx, sy, _ = self._project(pts_y, rot, center, scale, w, h)
            p.drawLine(QPointF(sx[0], sy[0]), QPointF(sx[1], sy[1]))

        # 2. 全缆绳场景中的地面锚点、悬链线与生存风幽灵姿态
        if is_tether_scene:
            self._draw_tether_scene(p, d, rot, center, scale, w, h, fg, muted)

        # 3. 主囊体 + 内部副气囊 + 尾翼/帆
        pitch_rad = math.radians(d.get("aoa_deg", 0.0)) if shape["kind"] == "airship" else 0.0
        cutaway = (self.mode == "engineering" and self.show_ballonet)
        verts, faces, axial_t = _build_revolved_mesh(shape, n_axial=28, n_circ=24,
                                                     cutaway=cutaway, pitch_rad=pitch_rad)
        verts = verts * hull_vis_scale + hull_offset

        # 内部副气囊（工程透视模式下按单/双隔膜分色渲染，并绘制球体纬线接缝环）
        if self.show_ballonet and self.mode == "engineering":
            for bv, bf, bcol in _build_ballonet_meshes(shape, d.get("aux_ratio", 0.2), pitch_rad=pitch_rad):
                bv = bv * hull_vis_scale + hull_offset
                self._draw_mesh(p, bv, bf, rot, center, scale, w, h, QColor(bcol), alpha=215)
            if shape["kind"] == "sphere" and d.get("aux_ratio", 0.0) > 0.01:
                a_s, b_s = float(shape["a"]), float(shape["b"])
                z_seam = -a_s + _sphere_seam_height(a_s, d.get("aux_ratio", 0.2))
                r_seam = b_s * math.sqrt(max(1.0 - (z_seam / max(a_s, 1e-9)) ** 2, 0.0))
                ang_s = np.linspace(0.0, 2.0 * np.pi, 49)
                seam_pts = np.stack([r_seam * np.cos(ang_s), r_seam * np.sin(ang_s),
                                     np.full_like(ang_s, z_seam)], axis=1) * hull_vis_scale + hull_offset
                ssx, ssy, _ = self._project(seam_pts, rot, center, scale, w, h)
                seam_path = QPainterPath()
                seam_path.moveTo(ssx[0], ssy[0])
                for k_i in range(1, len(ssx)):
                    seam_path.lineTo(ssx[k_i], ssy[k_i])
                p.save()
                p.setPen(QPen(QColor("#0284c7"), 1.6, Qt.DashLine))
                p.setBrush(Qt.NoBrush)
                p.drawPath(seam_path)
                p.restore()

        # 主囊体着色
        stress_vals = None
        hull_alpha = 185 if cutaway else 242
        hull_color = QColor("#e2e8f0") if not self.dark else QColor("#cbd5e1")
        if self.mode == "stress":
            # 计算真实局部膜应力分布：环向张力正比于局部半径 r(x)/b，并叠加竖向氦气静水压头梯度 Δp_head·z_norm
            _, r_prof = _hull_profile_r(shape, axial_t)
            r_norm = r_prof / max(float(shape["b"]), 1e-6)
            face_z = (verts[faces[:, 0], 2] + verts[faces[:, 1], 2] + verts[faces[:, 2], 2]) / 3.0
            z_min, z_max = float(np.min(verts[:, 2])), float(np.max(verts[:, 2]))
            z_norm = (face_z - z_min) / max(z_max - z_min, 1e-6)
            p_op_pa = max(float(d.get("overpressure_pa", 0.0)), 0.0)
            p_head_pa = max(float(d.get("hydrostatic_head_pa", 0.0)), 0.0)
            p_top_pa = max(p_op_pa + p_head_pa, 1e-6)
            # 内压为 0 时保持零应力；否则按局部压力 (p_op + p_head * z_norm) 与局部半径加权
            if p_op_pa <= 1e-6 and d.get("film_stress_kn_m", None) == 0.0:
                stress_vals = np.zeros(len(faces), dtype=float)
            else:
                local_p_factor = (p_op_pa + p_head_pa * z_norm) / p_top_pa
                base_ratio = max(float(d.get("stress_ratio", 0.0)), 0.0)
                local_ratio = base_ratio * (0.35 + 0.65 * r_norm) * local_p_factor
                # 采用 γ=0.60 的感知映射，使低应力裕度区对内压变化同样敏感，同时超限 (>=1.0) 稳定呈红/橙告警
                stress_vals = np.clip(np.power(np.clip(local_ratio, 0.0, 1.0), 0.60), 0.0, 1.0)
            hull_alpha = 248
        elif d.get("verdict_level") == "bad":
            hull_color = QColor("#fca5a5")
        elif d.get("verdict_level") == "warn":
            hull_color = QColor("#fde68a")

        self._draw_mesh(p, verts, faces, rot, center, scale, w, h, hull_color,
                        alpha=hull_alpha, stress_values=stress_vals,
                        wireframe=(self.mode == "engineering" and not self.show_gores))

        # 真实开片热合拼缝线（按输入开片数 divide_n 绘制）
        if self.show_gores and not is_tether_scene:
            divide_n = int(shape.get("divide_n") or shape.get("divide") or 0)
            self._draw_gore_seams(
                p, shape, divide_n, cutaway, pitch_rad, hull_offset, hull_vis_scale,
                rot, center, scale, w, h,
            )

        # 飞艇尾翼
        if shape["kind"] == "airship":
            for fv, ff in _build_fin_meshes(shape, pitch_rad=pitch_rad):
                fv = fv * hull_vis_scale + hull_offset
                self._draw_mesh(p, fv, ff, rot, center, scale, w, h, QColor("#f59e0b"), alpha=235)

        # 4. 气动流线动画（工程透视模式下显示）
        if self.mode == "engineering" and not is_tether_scene:
            self._draw_wind_streamlines(p, d, rot, center, scale, w, h)

        # 5. 三维力学矢量
        if self.show_forces:
            self._draw_force_vectors(p, d, hull_offset, hull_vis_scale, rot, center, scale, w, h)

        # 6. 三维尺寸标注与参数标签 + 统一置顶绘制所有延迟标签（避免被模型/尾翼遮挡）
        if self.show_labels:
            self._draw_3d_labels(p, d, hull_offset, hull_vis_scale, rot, center, scale, w, h, fg, muted)
        for lbl_args in self._pending_labels:
            self._draw_smart_label(p, *lbl_args)

        # 7. HUD 状态角标 & 云图色标
        self._draw_hud(p, d, w, h, fg, muted)
        p.end()

    def _draw_gore_seams(self, p, shape, divide_n, cutaway, pitch_rad, hull_offset, hull_vis_scale,
                         rot, center, scale, w, h):
        """在囊体表面按实际开片数绘制经向/纵向热合拼缝线（正面实线，透视背面淡虚线）。"""
        seams = _build_gore_seam_lines(shape, divide_n, cutaway=cutaway, pitch_rad=pitch_rad)
        if not seams:
            return
        p.save()
        if self.mode == "stress":
            front_col = QColor(15, 23, 42, 110)
            back_col = None  # 应力云图主壳不透明，隐藏背面线避免穿模
        elif self.dark:
            front_col = QColor(226, 232, 240, 150)
            back_col = QColor(148, 163, 184, 48)
        else:
            front_col = QColor(51, 65, 85, 135)
            back_col = QColor(100, 116, 139, 45)

        front_pen = QPen(front_col, 1.05)
        back_pen = QPen(back_col, 0.75, Qt.DashLine) if back_col is not None else None

        for pts, norms in seams:
            pts_w = pts * hull_vis_scale + hull_offset
            sx, sy, _ = self._project(pts_w, rot, center, scale, w, h)
            # 相机视线中 cam[:, 1] 越大越靠前，径向外法向在相机 Y 分量 > -0.08 为正面
            cam_ny = (norms @ rot.T)[:, 1]
            facing_front = float(np.mean(cam_ny)) >= -0.08
            if not facing_front and back_pen is None:
                continue
            path = QPainterPath()
            path.moveTo(float(sx[0]), float(sy[0]))
            for k in range(1, len(sx)):
                path.lineTo(float(sx[k]), float(sy[k]))
            p.setPen(front_pen if facing_front else back_pen)
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
        p.restore()

    def _draw_smart_label(self, p, anchor_x, anchor_y, pref_x, pref_y, text, color, bold=True, size=9):
        """带碰撞检测与自动避让的三维胶囊标签：若与 HUD 或已有标签重叠，自动偏移并画引出线。"""
        p.save()
        font = QFont("Microsoft YaHei", size, QFont.Bold if bold else QFont.Normal)
        p.setFont(font)
        fm = QFontMetricsF(font)
        tw = fm.horizontalAdvance(text) + 12.0
        th = fm.height() + 6.0

        w, h = self.width(), self.height()
        candidates = [(0.0, 0.0)]
        for rad in (26.0, 52.0, 82.0, 114.0, 148.0, 185.0):
            for deg in (0, 90, -90, 45, -45, 135, -135, 180, 22, -22, 68, -68):
                a = math.radians(deg)
                candidates.append((rad * math.cos(a), rad * math.sin(a)))
        chosen = None
        for dx, dy in candidates:
            cx = max(6.0, min(w - tw - 6.0, pref_x + dx))
            cy = max(6.0, min(h - th - 6.0, pref_y + dy - th * 0.5))
            rect = QRectF(cx, cy, tw, th)
            if not any(rect.adjusted(-3, -2, 3, 2).intersects(r) for r in self._placed_labels):
                chosen = rect
                break
        if chosen is None:
            cx = max(6.0, min(w - tw - 6.0, pref_x))
            cy = max(6.0, min(h - th - 6.0, pref_y - th * 0.5))
            chosen = QRectF(cx, cy, tw, th)

        self._placed_labels.append(chosen)

        # 若标签偏离锚点较远，画细引出线
        center_pt = chosen.center()
        if math.hypot(center_pt.x() - anchor_x, center_pt.y() - anchor_y) > 18.0:
            p.setPen(QPen(QColor(color.red(), color.green(), color.blue(), 160), 1.1, Qt.DotLine))
            p.drawLine(QPointF(anchor_x, anchor_y), center_pt)

        bg_a = max(0, min(255, int(self.hud_alpha)))
        bd_a = max(0, min(255, int(bg_a * 0.78)))
        bg = QColor(15, 23, 42, bg_a) if self.dark else QColor(255, 255, 255, bg_a)
        border = QColor(color.red(), color.green(), color.blue(), bd_a)
        p.setPen(QPen(border, 1.0) if bd_a > 5 else Qt.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(chosen, 4, 4)

        p.setPen(color)
        p.drawText(chosen, Qt.AlignCenter, text)
        p.restore()

    def _draw_tether_scene(self, p, d, rot, center, scale, w, h, fg, muted):
        work_st = d["work_state"]
        surv_st = d.get("surv_state") if self.show_survival else None
        w_drift = float(work_st.get("drift", 0.0) or 0.0)
        w_alt = float(work_st.get("height", d.get("target_height", 0.0)) or 0.0)
        s_drift = float(surv_st.get("drift", 0.0) or 0.0) if surv_st else 0.0
        s_alt = float(surv_st.get("height", 0.0) or 0.0) if surv_st else 0.0

        # 1. 竖直升空高度标尺（Z 轴）与地面水平漂移标尺（X 轴）
        max_alt = max(w_alt, s_alt, 10.0)
        max_drift = max(w_drift, s_drift, 10.0)
        z_step = _nice_step(max_alt, target_ticks=5)
        x_step = _nice_step(max_drift, target_ticks=5)
        z_top = math.ceil(max_alt / z_step) * z_step
        x_top = math.ceil(max_drift / x_step) * x_step
        tick_len_z = max(max_drift, max_alt) * 0.022
        tick_len_x = max(max_drift, max_alt) * 0.022

        axis_col = QColor(71, 85, 105, 210) if not self.dark else QColor(148, 163, 184, 210)
        tick_font = QFont("Microsoft YaHei", 8)
        p.save()
        p.setFont(tick_font)

        # Z 轴高度标尺线（从锚点竖直向上）
        z_pts = np.array([[0.0, 0.0, 0.0], [0.0, 0.0, z_top * 1.06]])
        zsx, zsy, _ = self._project(z_pts, rot, center, scale, w, h)
        p.setPen(QPen(axis_col, 1.5))
        p.drawLine(QPointF(zsx[0], zsy[0]), QPointF(zsx[1], zsy[1]))
        # Z 轴刻度与数字
        z_val = z_step
        while z_val <= z_top + 1e-6:
            tk = np.array([[-tick_len_z, 0.0, z_val], [0.0, 0.0, z_val]])
            tx, ty, _ = self._project(tk, rot, center, scale, w, h)
            p.setPen(QPen(axis_col, 1.2))
            p.drawLine(QPointF(tx[0], ty[0]), QPointF(tx[1], ty[1]))
            p.setPen(muted)
            lbl = f"{z_val:g}m"
            p.drawText(QRectF(tx[0] - 46, ty[0] - 8, 42, 16), Qt.AlignRight | Qt.AlignVCenter, lbl)
            z_val += z_step
        p.setPen(fg)
        p.drawText(QPointF(zsx[1] - 32, zsy[1] - 8), tr("高度 H (m)", "Alt H (m)"))

        # X 轴水平漂移标尺线（从锚点沿地面下风向）
        x_pts = np.array([[0.0, 0.0, 0.0], [x_top * 1.06, 0.0, 0.0]])
        xsx, xsy, _ = self._project(x_pts, rot, center, scale, w, h)
        p.setPen(QPen(axis_col, 1.5))
        p.drawLine(QPointF(xsx[0], xsy[0]), QPointF(xsx[1], xsy[1]))
        # X 轴刻度与数字
        x_val = x_step
        while x_val <= x_top + 1e-6:
            tk = np.array([[x_val, 0.0, 0.0], [x_val, -tick_len_x, 0.0]])
            tx, ty, _ = self._project(tk, rot, center, scale, w, h)
            p.setPen(QPen(axis_col, 1.2))
            p.drawLine(QPointF(tx[0], ty[0]), QPointF(tx[1], ty[1]))
            p.setPen(muted)
            lbl = f"{x_val:g}m"
            p.drawText(QRectF(tx[1] - 24, ty[1] + 2, 48, 16), Qt.AlignHCenter | Qt.AlignTop, lbl)
            x_val += x_step
        p.setPen(fg)
        p.drawText(QPointF(xsx[1] + 6, xsy[1] + 4), tr("水平漂移 X (m)", "Drift X (m)"))
        p.restore()

        # 2. 辅助函数：绘制工况的垂直高度垂线、水平高度引导线及地面偏离投影
        def _draw_state_guides(drift_m, alt_m, color, prefix_zh, prefix_en):
            if alt_m <= 0.1 and drift_m <= 0.1:
                return
            p.save()
            guide_col = QColor(color.red(), color.green(), color.blue(), 165)
            h_guide_col = QColor(color.red(), color.green(), color.blue(), 115)

            # 垂直高度投影虚线：(drift, 0, alt) -> (drift, 0, 0)
            v_pts = np.array([[drift_m, 0.0, alt_m], [drift_m, 0.0, 0.0]])
            vsx, vsy, _ = self._project(v_pts, rot, center, scale, w, h)
            p.setPen(QPen(guide_col, 1.3, Qt.DashLine))
            p.drawLine(QPointF(vsx[0], vsy[0]), QPointF(vsx[1], vsy[1]))

            # 水平高度引导虚线：(0, 0, alt) -> (drift, 0, alt)
            h_pts = np.array([[0.0, 0.0, alt_m], [drift_m, 0.0, alt_m]])
            hsx, hsy, _ = self._project(h_pts, rot, center, scale, w, h)
            p.setPen(QPen(h_guide_col, 1.0, Qt.DotLine))
            p.drawLine(QPointF(hsx[0], hsy[0]), QPointF(hsx[1], hsy[1]))
            # Z 轴上的高度指示点
            p.setBrush(color)
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(hsx[0], hsy[0]), 3.0, 3.0)

            # 地面偏离投影点 (drift, 0, 0) 及高亮基线
            g_pts = np.array([[0.0, 0.0, 0.0], [drift_m, 0.0, 0.0]])
            gsx, gsy, _ = self._project(g_pts, rot, center, scale, w, h)
            p.setPen(QPen(guide_col, 2.2))
            p.drawLine(QPointF(gsx[0], gsy[0]), QPointF(gsx[1], gsy[1]))
            p.setBrush(color)
            p.setPen(QPen(fg, 1.0))
            p.drawEllipse(QPointF(vsx[1], vsy[1]), 4.0, 4.0)
            p.restore()

            tag = tr(prefix_zh, prefix_en)
            # 高度标签放在垂线中段
            mid_vx, mid_vy = 0.5 * (vsx[0] + vsx[1]), 0.5 * (vsy[0] + vsy[1])
            self._pending_labels.append((
                mid_vx, mid_vy, mid_vx + 10, mid_vy,
                f"{tag} H={alt_m:.1f} m", color, True, 8,
            ))
            # 水平偏离距离标签放在地面投影点旁
            self._pending_labels.append((
                vsx[1], vsy[1], vsx[1] + 8, vsy[1] + 18,
                f"{tag}{tr('漂移', ' Drift')} {drift_m:.1f} m", color, True, 8,
            ))

        _draw_state_guides(w_drift, w_alt, QColor("#0284c7"), "工作风", "Work")
        if surv_st is not None:
            _draw_state_guides(s_drift, s_alt, QColor("#ef4444"), "生存风", "Survival")

        # 3. 锚点
        anc = np.array([[0.0, 0.0, 0.0]])
        ax, ay, _ = self._project(anc, rot, center, scale, w, h)
        p.setBrush(QColor("#ef4444"))
        p.setPen(QPen(fg, 1.5))
        p.drawEllipse(QPointF(ax[0], ay[0]), 5, 5)
        self._pending_labels.append((ax[0], ay[0], ax[0] - 88, ay[0] + 14,
                                     tr("地面锚点 (0, 0)", "Anchor (0, 0)"), fg, True, 9))

        def _draw_cable(path_pts, top_drift, color, width, dashed=False):
            if not path_pts:
                return
            pts = np.array([[top_drift - pt[0], 0.0, pt[1]] for pt in path_pts], dtype=float)
            sx, sy, _ = self._project(pts, rot, center, scale, w, h)
            poly = QPainterPath()
            poly.moveTo(sx[0], sy[0])
            for i in range(1, len(sx)):
                poly.lineTo(sx[i], sy[i])
            pen = QPen(color, width, Qt.DashLine if dashed else Qt.SolidLine)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawPath(poly)

        _draw_cable(work_st.get("path"), w_drift, QColor("#0284c7"), 2.5, dashed=False)
        if surv_st is not None:
            _draw_cable(surv_st.get("path"), s_drift, QColor("#ef4444"), 2.0, dashed=True)
            # 生存风位置幽灵圈
            gp = np.array([[s_drift, 0.0, s_alt]])
            gx, gy, _ = self._project(gp, rot, center, scale, w, h)
            p.setPen(QPen(QColor("#ef4444"), 1.6, Qt.DashLine))
            p.setBrush(QColor(239, 68, 68, 45))
            p.drawEllipse(QPointF(gx[0], gy[0]), 10, 10)
            self._pending_labels.append((
                gx[0], gy[0], gx[0] + 16, gy[0] - 12,
                tr("生存风位置", "Survival Pos"),
                QColor("#ef4444"), True, 8,
            ))

    def _draw_wind_streamlines(self, p, d, rot, center, scale, w, h):
        char_len = d["char_len"]
        half_h = d["half_h"]
        ys = [-half_h * 0.9, 0.0, half_h * 0.9]
        zs = [-half_h * 0.65, 0.0, half_h * 0.65]
        x0, x1 = -char_len * 0.95, char_len * 0.95
        pen_col = QColor(14, 165, 233, 140) if not self.dark else QColor(56, 189, 248, 150)
        p.setPen(QPen(pen_col, 1.5))
        for y in ys:
            for z in zs:
                if abs(y) < 1e-3 and abs(z) < 1e-3:
                    continue
                pts = np.array([[x0, y, z], [0.0, y * 1.18, z * 1.18], [x1, y, z]])
                sx, sy, _ = self._project(pts, rot, center, scale, w, h)
                path = QPainterPath()
                path.moveTo(sx[0], sy[0])
                path.quadTo(sx[1], sy[1], sx[2], sy[2])
                p.setBrush(Qt.NoBrush)
                p.drawPath(path)
                # 动画粒子
                t = self._phase
                px = (1 - t) ** 2 * sx[0] + 2 * (1 - t) * t * sx[1] + t ** 2 * sx[2]
                py = (1 - t) ** 2 * sy[0] + 2 * (1 - t) * t * sy[1] + t ** 2 * sy[2]
                p.setBrush(pen_col)
                p.drawEllipse(QPointF(px, py), 2.5, 2.5)

    def _draw_arrow_3d(self, p, p0, p1, rot, center, scale, w, h, color, label=""):
        pts = np.array([p0, p1], dtype=float)
        sx, sy, _ = self._project(pts, rot, center, scale, w, h)
        x1, y1, x2, y2 = float(sx[0]), float(sy[0]), float(sx[1]), float(sy[1])
        p.save()
        p.setPen(QPen(color, 2.2))
        p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
        ang = math.atan2(y2 - y1, x2 - x1)
        head = 8.0
        tip = QPolygonF([
            QPointF(x2, y2),
            QPointF(x2 - head * math.cos(ang - 0.38), y2 - head * math.sin(ang - 0.38)),
            QPointF(x2 - head * math.cos(ang + 0.38), y2 - head * math.sin(ang + 0.38)),
        ])
        p.setBrush(color)
        p.drawPolygon(tip)
        if label:
            self._pending_labels.append((x2, y2, x2 + 8, y2, label, color, True, 9))
        p.restore()

    def _draw_force_vectors(self, p, d, offset, vis_s, rot, center, scale, w, h):
        L_ref = d["char_len"] * vis_s * 0.65
        f_net = d.get("net_buoyancy_kgf", 0.0)
        f_drag = d.get("drag_kgf", 0.0)
        f_aero = d.get("aero_lift_kgf", 0.0)
        t_top = d.get("tension_kgf", 0.0)
        f_max = max(abs(f_net), abs(f_drag), abs(f_aero), abs(t_top), 1.0)

        def _f_len(val):
            return L_ref * max(0.32, min(1.0, abs(val) / f_max))

        self._draw_arrow_3d(p, offset, offset + np.array([0, 0, _f_len(f_net)]), rot, center, scale, w, h,
                            QColor("#16a34a"), f"{tr('净浮力', 'Net Lift')} {f_net:.0f} kgf")
        self._draw_arrow_3d(p, offset, offset + np.array([_f_len(f_drag), 0, 0]), rot, center, scale, w, h,
                            QColor("#dc2626"), f"{tr('总风阻', 'Total Drag')} {f_drag:.0f} kgf")
        if abs(f_aero) > 1.0:
            x_off = d["char_len"] * vis_s * 0.14
            self._draw_arrow_3d(p, offset + np.array([x_off, 0, 0.0]),
                                offset + np.array([x_off, 0, _f_len(f_aero)]), rot, center, scale, w, h,
                                QColor("#0284c7"), f"{tr('气动升力', 'Aero Lift')} {f_aero:.0f} kgf")
        if t_top > 1.0:
            ang = math.radians(d.get("top_angle_deg", 60.0))
            tv = np.array([-math.cos(ang), 0.0, -math.sin(ang)]) * _f_len(t_top)
            self._draw_arrow_3d(p, offset, offset + tv, rot, center, scale, w, h,
                                QColor("#d97706"), f"{tr('缆绳拉力', 'Tension')} {t_top:.0f} kgf")

    def _draw_3d_labels(self, p, d, offset, vis_s, rot, center, scale, w, h, fg, muted):
        shape = d["shape"]
        p.save()
        p.setFont(QFont("Microsoft YaHei", 9))
        if shape["kind"] == "sphere":
            b, a = shape["b"] * vis_s, shape["a"] * vis_s
            pts = np.array([
                offset + np.array([-b, 0, -a * 1.15]),
                offset + np.array([b, 0, -a * 1.15]),
                offset + np.array([b * 1.18, 0, -a]),
                offset + np.array([b * 1.18, 0, a]),
            ])
            sx, sy, _ = self._project(pts, rot, center, scale, w, h)
            p.setPen(QPen(muted, 1.2, Qt.DashLine))
            p.drawLine(QPointF(sx[0], sy[0]), QPointF(sx[1], sy[1]))
            p.drawLine(QPointF(sx[2], sy[2]), QPointF(sx[3], sy[3]))
            mx1, my1 = (sx[0] + sx[1]) * 0.5, (sy[0] + sy[1]) * 0.5
            mx2, my2 = (sx[2] + sx[3]) * 0.5, (sy[2] + sy[3]) * 0.5
            self._draw_smart_label(p, mx1, my1, mx1 - 28, my1 + 16, f"D = {2 * shape['b']:.2f} m", fg, bold=False, size=9)
            self._draw_smart_label(p, mx2, my2, mx2 + 10, my2 + 22, f"H = {2 * shape['a']:.2f} m", fg, bold=False, size=9)
        else:
            half_l = 0.5 * (shape["a1"] + shape["a2"]) * vis_s
            b = shape["b"] * vis_s
            if self.mode == "tether":
                pts = np.array([offset + np.array([-half_l * 1.15, 0, 0])])
                sx, sy, _ = self._project(pts, rot, center, scale, w, h)
                self._draw_smart_label(
                    p, sx[0], sy[0], sx[0] - 165, sy[0],
                    f"L={shape['a1'] + shape['a2']:.1f}m  D={2 * shape['b']:.2f}m  AoA={d.get('aoa_deg', 0):.1f}°",
                    fg, bold=False, size=8,
                )
            else:
                pts = np.array([
                    offset + np.array([-half_l, 0, -b * 1.35]),
                    offset + np.array([half_l, 0, -b * 1.35]),
                    offset + np.array([-half_l * 0.35, 0, b * 1.32]),
                    offset + np.array([-half_l * 0.35, 0, -b * 1.32]),
                ])
                sx, sy, _ = self._project(pts, rot, center, scale, w, h)
                p.setPen(QPen(muted, 1.2, Qt.DashLine))
                p.drawLine(QPointF(sx[0], sy[0]), QPointF(sx[1], sy[1]))
                p.drawLine(QPointF(sx[2], sy[2]), QPointF(sx[3], sy[3]))
                mx1, my1 = (sx[0] + sx[1]) * 0.5, (sy[0] + sy[1]) * 0.5
                self._draw_smart_label(p, mx1, my1, mx1 - 30, my1 + 16, f"L = {shape['a1'] + shape['a2']:.2f} m", fg, bold=False, size=9)
                self._draw_smart_label(p, sx[2], sy[2], sx[2] + 8, sy[2] - 12,
                                       f"D = {2 * shape['b']:.2f} m  (AoA={d.get('aoa_deg', 0):.1f}°)", fg, bold=False, size=9)

                # 尾翼三维尺寸标注：翼展 b_f（气囊根部表面 -> 翼梢外缘）与根弦/梢弦
                span = float(shape.get("span", shape.get("fin_span", 0.0)) or 0.0)
                c_root = float(shape.get("root_chord", shape.get("fin_root_chord", 0.0)) or 0.0)
                c_tip = float(shape.get("tip_chord", shape.get("fin_tip_chord", 0.0)) or 0.0)
                if span > 0.05 and c_root > 0.05:
                    length = shape["a1"] + shape["a2"]
                    fin_pos_r = shape.get("fin_pos_ratio")
                    if fin_pos_r is not None:
                        x_le = (float(fin_pos_r) - 0.5) * length * vis_s
                    else:
                        x_le = (0.5 * length - c_root * 1.05) * vis_s
                    x_mid_root = (x_le + 0.5 * c_root * vis_s)
                    t_mid = min(max((x_mid_root / max(vis_s, 1e-6) + 0.5 * length) / max(length, 1e-6), 0.0), 1.0)
                    _, r_root_arr = _hull_profile_r(shape, np.array([t_mid]))
                    r_root = float(r_root_arr[0]) * vis_s
                    r_tip = r_root + span * vis_s
                    layout = shape.get("layout", shape.get("fin_layout", "十字型 (+)"))
                    ang_deg = 45.0 if "X" in layout else 0.0
                    rad = math.radians(ang_deg)
                    ca, sa = math.cos(rad), math.sin(rad)
                    pitch_rad = math.radians(d.get("aoa_deg", 0.0))
                    cp, sp = math.cos(pitch_rad), math.sin(pitch_rad)

                    def _fin_pt(x_a, u_a):
                        vy = u_a * sa
                        vz0 = u_a * ca
                        return offset + np.array([x_a * cp + vz0 * sp, vy, -x_a * sp + vz0 * cp])

                    f_pts = np.array([_fin_pt(x_mid_root, r_root), _fin_pt(x_mid_root, r_tip)])
                    fsx, fsy, _ = self._project(f_pts, rot, center, scale, w, h)
                    fin_col = QColor("#d97706") if not self.dark else QColor("#fbbf24")
                    p.setPen(QPen(fin_col, 1.8, Qt.DashLine))
                    p.drawLine(QPointF(fsx[0], fsy[0]), QPointF(fsx[1], fsy[1]))
                    p.setBrush(fin_col)
                    p.drawEllipse(QPointF(fsx[0], fsy[0]), 3, 3)
                    p.drawEllipse(QPointF(fsx[1], fsy[1]), 3, 3)
                    fmx, fmy = (fsx[0] + fsx[1]) * 0.5, (fsy[0] + fsy[1]) * 0.5
                    self._draw_smart_label(
                        p, fmx, fmy, fmx + 22, fmy - 18,
                        f"{tr('翼展', 'Span')} b_f={span:.2f}m ({tr('根→梢', 'root→tip')})  c_r={c_root:.2f}/c_t={c_tip:.2f}m",
                        fin_col, bold=True, size=8,
                    )
        p.restore()

    def _draw_hud(self, p, d, w, h, fg, muted):
        p.save()
        # 左上角三维状态信息卡（背景透明度随 hud_alpha 变化，文字保持 100% 不透明）
        card = QRectF(12, 12, 275, 96)
        bg_a = max(0, min(255, int(self.hud_alpha)))
        bd_a = max(0, min(255, int(bg_a * 0.55)))
        bg = QColor(15, 23, 42, bg_a) if self.dark else QColor(255, 255, 255, bg_a)
        p.setPen(QPen(QColor(148, 163, 184, bd_a), 1.0) if bd_a > 5 else Qt.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(card, 8, 8)

        verdict_col = {"ok": QColor("#16a34a"), "warn": QColor("#ea580c"), "bad": QColor("#dc2626")}.get(
            d.get("verdict_level", "ok"), QColor("#0284c7")
        )
        p.setFont(QFont("Microsoft YaHei", 10, QFont.Bold))
        p.setPen(fg)
        p.drawText(QPointF(24, 34), d.get("title", "浮空器三维模型"))
        p.setFont(QFont("Microsoft YaHei", 9, QFont.Bold))
        p.setPen(verdict_col)
        p.drawText(QPointF(24, 54), f"{tr('状态：', 'Status: ')}{d.get('verdict_short', 'OK')}  |  {tr('健康度', 'Health')} {d.get('health_score', 0)}/100")
        p.setFont(QFont("Microsoft YaHei", 8))
        p.setPen(muted)
        p.drawText(QPointF(24, 74),
                   f"{tr('体积', 'Vol')} {d.get('volume', 0):.1f} m³  ·  {tr('充盈度', 'Fill')} {d.get('fill_used', 0):.3f}  ·  {tr('超压', 'Δp')} {d.get('overpressure_pa', 0):.0f} Pa")
        p.drawText(QPointF(24, 93),
                   f"{tr('工作悬链角', 'Anchor ∠')} {d.get('anchor_angle_deg', 0):.1f}°  ·  {tr('最大风', 'Max Wind')} {d.get('max_wind_10', 0):.1f} m/s")

        # 应力云图动态数值色标（含当前峰值游标、内压与安全系数）
        if self.mode == "stress":
            bar = QRectF(w - 34, 28, 14, 152)
            g = QLinearGradient(bar.left(), bar.bottom(), bar.left(), bar.top())
            g.setColorAt(0.0, QColor(40, 150, 230))
            g.setColorAt(0.35, QColor(70, 210, 140))
            g.setColorAt(0.70, QColor(250, 190, 30))
            g.setColorAt(1.0, QColor(230, 50, 30))
            p.setBrush(QBrush(g))
            p.setPen(QPen(muted, 1.0))
            p.drawRect(bar)

            sigma_max = float(d.get("film_stress_kn_m", 0.0))
            sigma_allow = max(float(d.get("film_allowable_kn_m", 4.0)), 1e-6)
            s_ratio = max(float(d.get("stress_ratio", 0.0)), 0.0)
            s_sv = min(max(s_ratio, 0.0), 1.0) ** 0.60
            # 当前峰值游标三角（指向色条对应位置）
            mark_y = bar.bottom() - s_sv * bar.height()
            tri = QPolygonF([
                QPointF(bar.left() - 2, mark_y),
                QPointF(bar.left() - 9, mark_y - 4),
                QPointF(bar.left() - 9, mark_y + 4),
            ])
            p.setBrush(QBrush(QColor("#ef4444") if s_ratio >= 1.0 else fg))
            p.setPen(Qt.NoPen)
            p.drawPolygon(tri)

            p.setFont(QFont("Microsoft YaHei", 8))
            p.setPen(fg)
            ref_tag = tr("许用", "Allow") if d.get("has_film_strength") else tr("参考上限", "Ref Max")
            p.drawText(QRectF(w - 172, 22, 130, 16), Qt.AlignRight | Qt.AlignVCenter,
                       f"{ref_tag} {sigma_allow:.2f} kN/m")
            p.drawText(QRectF(w - 172, 168, 130, 16), Qt.AlignRight | Qt.AlignVCenter, "0.00 kN/m")

            # 右上角实时数值摘要卡（内压、峰值膜应力、安全系数）
            sf_val = d.get("film_sf")
            sf_str = f"SF = {sf_val:.1f}" if sf_val is not None else tr("未填膜材破断力(参考标尺)", "Ref Scale (No Film Strength)")
            p_op = float(d.get("overpressure_pa", 0.0))
            info_lines = [
                f"{tr('运行内压', 'Δp')}: {p_op:.0f} Pa",
                f"{tr('峰值膜应力', 'σ_max')}: {sigma_max:.2f} kN/m ({sigma_max * 50.0:.0f} N/5cm)",
                f"{tr('应力比', 'Ratio')}: {s_ratio * 100.0:.1f}%  ·  {sf_str}",
            ]
            card = QRectF(w - 238, 190, 224, 58)
            p.setBrush(QBrush(QColor(15, 23, 42, bg_a) if self.dark else QColor(255, 255, 255, bg_a)))
            p.setPen(QPen(QColor(148, 163, 184, bd_a), 1.0) if bd_a > 5 else Qt.NoPen)
            p.drawRoundedRect(card, 6, 6)
            p.setFont(QFont("Microsoft YaHei", 8))
            p.setPen(fg)
            for idx_l, line in enumerate(info_lines):
                p.drawText(QPointF(card.left() + 8, card.top() + 16 + idx_l * 17), line)

        # 右下角交互提示
        p.setFont(QFont("Microsoft YaHei", 8))
        p.setPen(muted)
        p.drawText(QPointF(14, h - 10), tr("左键拖动：旋转  |  右键拖动：平移  |  滚轮：缩放  |  双击：重置等轴测",
                                           "Left Drag: Orbit  |  Right Drag: Pan  |  Wheel: Zoom  |  Double-Click: Reset Iso"))
        p.restore()


class Aerostat3DWidget(QWidget):
    """带模式切换工具栏与视角预设的完整三维主视口控件。"""

    opacityChanged = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(4)

        bar_frame = QFrame(self)
        bar_frame.setObjectName("View3DSubBar")
        from design_studio import FlowLayout
        bar = FlowLayout(bar_frame, margin=5, h_spacing=6, v_spacing=4)

        def _make_sub_grp(tag_text, tag_kind, spacing=3):
            grp = QFrame(bar_frame)
            grp.setProperty("class", "SubGrp")
            outer = QVBoxLayout(grp)
            outer.setContentsMargins(4, 2, 5, 3)
            outer.setSpacing(2)
            tag = QLabel(tag_text, grp)
            tag.setProperty("class", f"SubTag_{tag_kind}")
            tag.setFixedHeight(15)
            tag.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            outer.addWidget(tag, 0, Qt.AlignLeft)
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(spacing)
            outer.addLayout(row)
            return grp, row

        grp_mode, gm_lay = _make_sub_grp("渲染模式", "render", spacing=3)
        self._mode_buttons = {}
        modes = [
            ("engineering", "工程透视"),
            ("stress", "应力云图"),
            ("tether", "全缆场景"),
        ]
        for key, text in modes:
            btn = QPushButton(text, grp_mode)
            btn.setProperty("class", "ModeBtn")
            btn.setCheckable(True)
            btn.setChecked(key == "engineering")
            btn.setFixedHeight(24)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, k=key: self._select_mode(k))
            self._mode_buttons[key] = btn
            gm_lay.addWidget(btn)
        bar.addWidget(grp_mode)

        grp_cam, gc_lay = _make_sub_grp("相机视角", "camera", spacing=3)
        for key, text in (("iso", "等轴测"), ("side", "侧视"), ("top", "俯视"), ("front", "正视")):
            btn = QPushButton(text, grp_cam)
            btn.setProperty("class", "CamBtn")
            btn.setFixedHeight(24)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, k=key: self.canvas.set_preset(k))
            gc_lay.addWidget(btn)
        bar.addWidget(grp_cam)

        grp_layer, gl_lay = _make_sub_grp("显示图层", "layer", spacing=7)
        self.cb_labels = QCheckBox("3D标注", grp_layer)
        self.cb_labels.setChecked(True)
        self.cb_forces = QCheckBox("力矢量", grp_layer)
        self.cb_forces.setChecked(True)
        self.cb_ballonet = QCheckBox("副气囊", grp_layer)
        self.cb_ballonet.setChecked(True)
        self.cb_gores = QCheckBox("开片线", grp_layer)
        self.cb_gores.setChecked(True)
        self.cb_survival = QCheckBox("生存风", grp_layer)
        self.cb_survival.setChecked(True)
        for cb, attr in (
            (self.cb_labels, "show_labels"),
            (self.cb_forces, "show_forces"),
            (self.cb_ballonet, "show_ballonet"),
            (self.cb_gores, "show_gores"),
            (self.cb_survival, "show_survival"),
        ):
            cb.toggled.connect(lambda v, a=attr: (setattr(self.canvas, a, v), self.canvas.update()))
            gl_lay.addWidget(cb)
        bar.addWidget(grp_layer)

        # 浮窗/HUD 背景透明度调节（文字始终保持 100% 不透明）
        grp_alpha, ga_lay = _make_sub_grp("浮窗透明", "alpha", spacing=5)
        self.alpha_slider = QSlider(Qt.Horizontal, grp_alpha)
        self.alpha_slider.setRange(0, 100)
        self.alpha_slider.setValue(76)
        self.alpha_slider.setFixedWidth(72)
        self.alpha_slider.setToolTip("调节三维视口上悬浮对话框与标签背景透明度（0%=完全透明，100%=实心；文字始终清晰不透明）")
        self.alpha_val_lbl = QLabel("76%", grp_alpha)
        self.alpha_val_lbl.setFixedWidth(32)
        self.alpha_val_lbl.setStyleSheet("color: #64748b; font-size: 8pt;")

        def _on_alpha(pct):
            self.alpha_val_lbl.setText(f"{pct}%")
            self.canvas.hud_alpha = int(round(pct * 255 / 100.0))
            self.canvas.update()
            self.opacityChanged.emit(pct)

        self.alpha_slider.valueChanged.connect(_on_alpha)
        ga_lay.addWidget(self.alpha_slider)
        ga_lay.addWidget(self.alpha_val_lbl)
        bar.addWidget(grp_alpha)

        self._bar_frame = bar_frame
        self._apply_bar_style(False)
        self._bar_frame.setVisible(False)
        root.addWidget(bar_frame)
        self.canvas = _Canvas3D(self)
        root.addWidget(self.canvas, 1)

    def set_toolbar_visible(self, visible):
        self._bar_frame.setVisible(bool(visible))

    def _select_mode(self, mode):
        for k, b in self._mode_buttons.items():
            b.setChecked(k == mode)
        self.canvas.set_mode(mode)

    def _apply_bar_style(self, flag):
        if flag:
            self._bar_frame.setStyleSheet("""
                QFrame#View3DSubBar { background-color: #1e293b; border: 1px solid #334155; border-radius: 6px; }
                QFrame.SubGrp { background-color: #0f172a; border: 1px solid #334155; border-radius: 5px; }
                QLabel.SubTag_render { background-color: #164e63; color: #67e8f9; border-radius: 3px; padding: 0px 5px; font-size: 7.5pt; font-weight: bold; }
                QLabel.SubTag_camera { background-color: #334155; color: #cbd5e1; border-radius: 3px; padding: 0px 5px; font-size: 7.5pt; font-weight: bold; }
                QLabel.SubTag_layer  { background-color: #134e4a; color: #5eead4; border-radius: 3px; padding: 0px 5px; font-size: 7.5pt; font-weight: bold; }
                QLabel.SubTag_alpha  { background-color: #334155; color: #94a3b8; border-radius: 3px; padding: 0px 5px; font-size: 7.5pt; font-weight: bold; }
                QPushButton.ModeBtn { background-color: transparent; color: #94a3b8; border: none; border-radius: 4px; padding: 2px 10px; font-weight: 600; }
                QPushButton.ModeBtn:hover { background-color: #334155; color: #f8fafc; }
                QPushButton.ModeBtn:checked { background-color: #0284c7; color: #ffffff; }
                QPushButton.CamBtn { background-color: #1e293b; color: #cbd5e1; border: 1px solid #475569; border-radius: 4px; padding: 2px 8px; }
                QPushButton.CamBtn:hover { background-color: #334155; color: #ffffff; }
            """)
        else:
            self._bar_frame.setStyleSheet("""
                QFrame#View3DSubBar { background-color: rgba(248, 250, 252, 220); border: 1px solid #cbd5e1; border-radius: 6px; }
                QFrame.SubGrp { background-color: #f1f5f9; border: 1px solid #cbd5e1; border-radius: 5px; }
                QLabel.SubTag_render { background-color: #cffafe; color: #0e7490; border-radius: 3px; padding: 0px 5px; font-size: 7.5pt; font-weight: bold; }
                QLabel.SubTag_camera { background-color: #e2e8f0; color: #334155; border-radius: 3px; padding: 0px 5px; font-size: 7.5pt; font-weight: bold; }
                QLabel.SubTag_layer  { background-color: #ccfbf1; color: #0f766e; border-radius: 3px; padding: 0px 5px; font-size: 7.5pt; font-weight: bold; }
                QLabel.SubTag_alpha  { background-color: #e2e8f0; color: #475569; border-radius: 3px; padding: 0px 5px; font-size: 7.5pt; font-weight: bold; }
                QPushButton.ModeBtn { background-color: transparent; color: #475569; border: none; border-radius: 4px; padding: 2px 10px; font-weight: 600; }
                QPushButton.ModeBtn:hover { background-color: #e2e8f0; color: #0f172a; }
                QPushButton.ModeBtn:checked { background-color: #0284c7; color: #ffffff; }
                QPushButton.CamBtn { background-color: #ffffff; color: #475569; border: 1px solid #cbd5e1; border-radius: 4px; padding: 2px 8px; }
                QPushButton.CamBtn:hover { background-color: #e2e8f0; color: #0f172a; }
            """)

    def set_dark(self, flag):
        self.canvas.dark = bool(flag)
        self._apply_bar_style(flag)
        self.canvas.update()

    def set_data(self, payload):
        self.canvas.set_data(payload)
