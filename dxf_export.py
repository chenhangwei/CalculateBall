"""1:1 工程图纸 CAD (DXF) 导出（纯 Python，零第三方依赖，标准 AutoCAD ASCII DXF 格式，单位：mm，比例 1:1）。"""
import datetime
import math

from aerostat_cutting import generate_gore_pattern
from aerostat_tail import naca00xx_profile

LAYERS = (
    ("HULL_PROFILE", 4),      # 青色：囊体 1:1 轮廓
    ("AUX_AIRBAG", 5),        # 蓝色：副气囊隔层
    ("FIN_SIDE", 30),         # 橙色：尾翼侧视投影
    ("FIN_PLANFORM", 30),     # 橙色：1:1 单片尾翼平面下料图
    ("AIRFOIL_SECTION", 3),   # 绿色：1:1 翼型剖面详图
    ("GORE_PATTERN", 6),      # 品红：1:1 展平单瓣净缝合线
    ("GORE_CUT_LINE", 2),     # 黄色：1:1 展平单瓣含止口裁剪外轮廓
    ("CENTERLINE", 1),        # 红色：中心线、浮心与参考线
    ("DIMENSIONS_TEXT", 7),   # 白/黑：工程标注与标题栏
)


class _DxfWriter:
    def __init__(self):
        self.entities = []

    def line(self, layer, x1, y1, x2, y2):
        self.entities.append(
            f"0\nLINE\n8\n{layer}\n10\n{x1:.3f}\n20\n{y1:.3f}\n30\n0.0\n"
            f"11\n{x2:.3f}\n21\n{y2:.3f}\n31\n0.0\n"
        )

    def circle(self, layer, cx, cy, r):
        self.entities.append(
            f"0\nCIRCLE\n8\n{layer}\n10\n{cx:.3f}\n20\n{cy:.3f}\n30\n0.0\n40\n{r:.3f}\n"
        )

    def polyline(self, layer, pts, closed=False):
        if len(pts) < 2:
            return
        flag = 1 if closed else 0
        out = [f"0\nPOLYLINE\n8\n{layer}\n66\n1\n70\n{flag}\n"]
        for x, y in pts:
            out.append(f"0\nVERTEX\n8\n{layer}\n10\n{x:.3f}\n20\n{y:.3f}\n30\n0.0\n")
        out.append("0\nSEQEND\n")
        self.entities.append("".join(out))

    def text(self, layer, x, y, txt, height=180.0):
        safe = str(txt).replace("\n", " ")
        self.entities.append(
            f"0\nTEXT\n8\n{layer}\n7\nSTANDARD\n10\n{x:.3f}\n20\n{y:.3f}\n30\n0.0\n"
            f"40\n{height:.2f}\n1\n{safe}\n"
        )

    def to_string(self):
        layer_defs = []
        for name, color in LAYERS:
            layer_defs.append(
                f"0\nLAYER\n2\n{name}\n70\n0\n62\n{color}\n6\nCONTINUOUS\n"
            )
        style_table = (
            "0\nTABLE\n2\nSTYLE\n70\n1\n"
            "0\nSTYLE\n2\nSTANDARD\n70\n0\n40\n0.0\n41\n0.85\n50\n0.0\n71\n0\n42\n200.0\n"
            "3\ntxt.shx\n4\ngbcbig.shx\n"
            "0\nENDTAB\n"
        )
        header = (
            "0\nSECTION\n2\nHEADER\n"
            "9\n$ACADVER\n1\nAC1009\n"
            "9\n$DWGCODEPAGE\n3\nANSI_936\n"
            "9\n$INSUNITS\n70\n4\n"
            "0\nENDSEC\n"
        )
        tables = (
            "0\nSECTION\n2\nTABLES\n"
            + style_table
            + f"0\nTABLE\n2\nLAYER\n70\n{len(LAYERS)}\n"
            + "".join(layer_defs)
            + "0\nENDTAB\n0\nENDSEC\n"
        )
        body = "0\nSECTION\n2\nENTITIES\n" + "".join(self.entities) + "0\nENDSEC\n0\nEOF\n"
        return header + tables + body


def build_airship_dxf(shape, tail_panel=None, title="系留飞艇 1:1 轮廓与尾翼图纸"):
    """生成飞艇 1:1 CAD 图纸 DXF 字符串（单位 mm）。"""
    d = _DxfWriter()
    mm = 1000.0
    a1, a2, b = shape["a1"], shape["a2"], shape["b"]
    length = a1 + a2
    hull_pts = shape.get("hull_pts")
    if not hull_pts:
        hull_pts = [
            (-a1 + length * i / 160, b * math.sqrt(max(1.0 - ((-a1 + length * i / 160) / (a1 if (-a1 + length * i / 160) < 0 else a2)) ** 2, 0.0)))
            for i in range(161)
        ]

    # 1. 主囊体 1:1 轮廓（原点 X=0 为鼻尖，Y=0 为中心轴）
    upper = [((x + a1) * mm, r * mm) for x, r in hull_pts]
    lower = [((x + a1) * mm, -r * mm) for x, r in reversed(hull_pts[1:-1])]
    d.polyline("HULL_PROFILE", upper + lower, closed=True)

    # 中心轴线与最大截面线
    d.line("CENTERLINE", -400.0, 0.0, length * mm + 400.0, 0.0)
    d.line("CENTERLINE", a1 * mm, -b * mm - 300.0, a1 * mm, b * mm + 300.0)
    txt_h = max(length * mm * 0.012, 120.0)
    d.text("DIMENSIONS_TEXT", 0.0, b * mm + txt_h * 3.4,
           f"{title} | 比例 1:1 | 单位 mm | 线型: {shape.get('hull_profile', '两段半椭球')}", txt_h * 1.1)
    d.text("DIMENSIONS_TEXT", 0.0, b * mm + txt_h * 1.5,
           f"全长 L={length:.3f} m ({length * mm:.0f} mm) | 最大直径 D={2 * b:.3f} m | a1={a1:.2f} m, a2={a2:.2f} m | C_P={shape.get('cp', 0.667):.3f}",
           txt_h * 0.95)

    # 浮心与系留拉点标记
    if shape.get("x_cb") is not None:
        xcb_mm = shape["x_cb"] * mm
        d.line("CENTERLINE", xcb_mm, -b * mm * 0.4, xcb_mm, b * mm * 0.4)
        d.circle("CENTERLINE", xcb_mm, 0.0, max(b * mm * 0.04, 60.0))
        d.text("DIMENSIONS_TEXT", xcb_mm + 80.0, 120.0, f"CB x={shape['x_cb']:.2f}m", txt_h * 0.85)
    if shape.get("x_tether") is not None:
        xt_mm = shape["x_tether"] * mm
        yt_mm = -b * mm
        d.circle("CENTERLINE", xt_mm, yt_mm, max(b * mm * 0.04, 60.0))
        d.text("DIMENSIONS_TEXT", xt_mm + 80.0, yt_mm - txt_h, f"系留拉点 x={shape['x_tether']:.2f}m", txt_h * 0.85)

    # 2. 副气囊隔层（支持底部共壳单副气囊与前后双副气囊）
    aux_h = shape.get("aux_h", 0.0)
    if aux_h > 0:
        is_dual = ("双" in str(shape.get("ballonet_layout", ""))) or (shape.get("ballonet_layout") == "dual")
        crown_z = min(-b + (shape.get("aux_crown_h") or aux_h * 1.15), b * 0.55)
        r_map = dict(hull_pts)

        def _r_interp(xx):
            if xx in r_map:
                return r_map[xx]
            aa = a1 if xx < 0 else a2
            return b * math.sqrt(max(1.0 - (xx / max(aa, 1e-9)) ** 2, 0.0))

        lobes = [(-a1 + 0.14 * length, -a1 + 0.45 * length), (-a1 + 0.53 * length, -a1 + 0.84 * length)] if is_dual else [(-a1 + 0.16 * length, -a1 + 0.72 * length)]
        for x_left, x_right in lobes:
            aux_pts = []
            for i in range(41):
                u = i / 40.0
                xx = x_left + (x_right - x_left) * u
                hull_bot = -_r_interp(xx)
                dome = math.sin(math.pi * u) ** 0.85
                zz = min(hull_bot + (crown_z - hull_bot) * dome, _r_interp(xx) * 0.88)
                aux_pts.append(((xx + a1) * mm, zz * mm))
            d.polyline("AUX_AIRBAG", aux_pts, closed=False)

    # 3. 尾翼侧视投影 + 1:1 单片尾翼平面下料图 + 1:1 翼型剖面图
    span = shape.get("span", 0.0)
    chord = shape.get("chord", 0.0)
    count = int(shape.get("fin_count", 0))
    if span > 0 and chord > 0 and count >= 2:
        rc = shape.get("root_chord", chord * 1.33)
        tc = shape.get("tip_chord", chord * 0.67)
        sw_deg = shape.get("sweep_deg", 25.0)
        is_x = "X" in shape.get("layout", "") and count == 4
        is_y = ("Y" in shape.get("layout", "") or "120" in shape.get("layout", "")) and count == 3
        rr = length - 0.12 * chord
        rf = rr - rc
        tf = rf + span * math.tan(math.radians(sw_deg))
        tr = tf + tc

        def _hull_r(x_nose):
            xr = x_nose - a1
            aa = a1 if xr < 0 else a2
            return b * math.sqrt(max(1.0 - (xr / max(aa, 1e-9)) ** 2, 0.0))

        root_mid = _hull_r(0.5 * (rf + rr))
        top_fac = 0.7071 if is_x else 1.0
        bot_fac = 0.7071 if is_x else (0.5 if (is_y or count == 3) else 1.0)
        for sign, fac in ((1.0, top_fac), (-1.0, bot_fac)):
            tip_y = sign * (root_mid + span * fac) * mm
            fin_poly = [
                (rf * mm, sign * _hull_r(rf) * mm),
                (tf * mm, tip_y),
                (tr * mm, tip_y),
                (rr * mm, sign * _hull_r(rr) * mm),
            ]
            d.polyline("FIN_SIDE", fin_poly, closed=True)

        # ---- 区域 2：1:1 单片尾翼平面下料图（放在主视图正下方）----
        oy = -(b + span + 1.8) * mm
        ox = 0.0
        dx_tip = span * math.tan(math.radians(sw_deg))
        plan_poly = [
            (ox, oy),
            (ox + dx_tip * mm, oy + span * mm),
            (ox + (dx_tip + tc) * mm, oy + span * mm),
            (ox + rc * mm, oy),
        ]
        d.polyline("FIN_PLANFORM", plan_poly, closed=True)
        lam = shape.get("taper_ratio", tc / max(rc, 1e-9))
        mac = shape.get("mac", chord)
        y_mac = span * (1.0 + 2.0 * lam) / (3.0 * (1.0 + lam))
        x_mac_le = y_mac * math.tan(math.radians(sw_deg))
        d.line("CENTERLINE", (x_mac_le) * mm, oy + y_mac * mm, (x_mac_le + mac) * mm, oy + y_mac * mm)
        d.circle("CENTERLINE", (x_mac_le + 0.25 * mac) * mm, oy + y_mac * mm, max(mac * mm * 0.03, 40.0))
        d.text("DIMENSIONS_TEXT", ox, oy - txt_h * 1.8,
               f"1:1 单片尾翼平面图 ({shape.get('layout', '十字型')}, {count}片) | 后掠 {sw_deg:g}度",
               txt_h * 0.85)
        d.text("DIMENSIONS_TEXT", ox, oy - txt_h * 3.4,
               f"根弦 c_r={rc * mm:.0f}mm | 梢弦 c_t={tc * mm:.0f}mm | 翼展 b_f={span * mm:.0f}mm | MAC={mac * mm:.0f}mm",
               txt_h * 0.82)

        # ---- 区域 3：1:1 翼型剖面详图（放在区域 2 右侧，留足水平间距防文字重叠）----
        tc_ratio = shape.get("thickness", 0.15)
        prof = naca00xx_profile(tc_ratio, 61)
        ax_x = max(rc, dx_tip + tc) * mm + max(length * mm * 0.22, 3200.0)
        ax_y = oy + span * mm * 0.5
        c_mm = chord * mm
        upper_af = [(ax_x + xc * c_mm, ax_y + yt * c_mm) for xc, yt in prof]
        lower_af = [(ax_x + xc * c_mm, ax_y - yt * c_mm) for xc, yt in reversed(prof[1:-1])]
        d.polyline("AIRFOIL_SECTION", upper_af + lower_af, closed=True)
        d.line("CENTERLINE", ax_x - 200.0, ax_y, ax_x + c_mm + 200.0, ax_y)
        d.line("CENTERLINE", ax_x + 0.30 * c_mm, ax_y - 0.55 * tc_ratio * c_mm,
               ax_x + 0.30 * c_mm, ax_y + 0.55 * tc_ratio * c_mm)
        d.text("DIMENSIONS_TEXT", ax_x, oy - txt_h * 1.8,
               f"1:1 翼型剖面 ({shape.get('airfoil', 'NACA 0015')}, t/c={tc_ratio:.2f})",
               txt_h * 0.85)
        d.text("DIMENSIONS_TEXT", ax_x, oy - txt_h * 3.4,
               f"平均弦长 {c_mm:.0f}mm | 最大厚度 {tc_ratio * c_mm:.0f}mm",
               txt_h * 0.82)

    # ---- 区域 4：1:1 展平单瓣裁剪样板（含双轴弹性预缩与止口宽，放在尾翼图下方）----
    divide_n = int(shape.get("divide_n", 16) or 16)
    sew_mm = float(shape.get("sew_width_mm", 40.0) or 40.0)
    warp_eps = float(shape.get("warp_strain", 0.0) or 0.0)
    weft_eps = float(shape.get("weft_strain", 0.0) or 0.0)
    gore = generate_gore_pattern(hull_pts, divide_n, sew_mm, warp_eps, weft_eps)
    gy = -(b + span + 4.5) * mm - txt_h * 4.5 - gore["max_cut_width_m"] * mm * 0.6
    d.polyline("GORE_PATTERN", [(s * mm, gy + y * mm) for s, y in gore["net_outline"]], closed=True)
    d.polyline("GORE_CUT_LINE", [(s * mm, gy + y * mm) for s, y in gore["cut_outline"]], closed=True)
    d.line("CENTERLINE", -200.0, gy, gore["meridian_cut_m"] * mm + 200.0, gy)
    d.text("DIMENSIONS_TEXT", 0.0, gy - gore["max_cut_width_m"] * mm * 0.65 - txt_h,
           f"1:1 单瓣裁剪样板 (N={divide_n}瓣, 止口={sew_mm:g}mm, 预缩 经{warp_eps*100:.2f}%/纬{weft_eps*100:.2f}%) | "
           f"下料长 {gore['meridian_cut_m']*mm:.0f}mm | 最大下料宽 {gore['max_cut_width_m']*mm:.0f}mm",
           txt_h * 0.9)

    today = datetime.date.today().isoformat()
    d.text("DIMENSIONS_TEXT", 0.0, gy - gore["max_cut_width_m"] * mm * 0.65 - txt_h * 3.0,
           f"导出日期: {today} | 系留浮空器设计计算软件", txt_h * 0.75)
    return d.to_string()


def build_sphere_dxf(shape, title="系留气球 1:1 轮廓图纸"):
    """生成球体（回转椭球）1:1 CAD 图纸 DXF 字符串（单位 mm）。"""
    d = _DxfWriter()
    mm = 1000.0
    a, b = shape["a"], shape["b"]
    pts = []
    for i in range(160):
        th = 2.0 * math.pi * i / 160.0
        pts.append((b * math.cos(th) * mm, a * math.sin(th) * mm))
    d.polyline("HULL_PROFILE", pts, closed=True)
    d.line("CENTERLINE", -b * mm - 300.0, 0.0, b * mm + 300.0, 0.0)
    d.line("CENTERLINE", 0.0, -a * mm - 300.0, 0.0, a * mm + 300.0)
    aux_h = shape.get("aux_h", 0.0)
    if aux_h > 0:
        seam_h = shape.get("aux_seam_h") or (aux_h * 0.68)
        crown_h = shape.get("aux_crown_h") or min(seam_h * 2.0, 2.0 * a * 0.92)
        z_seam = -a + seam_h
        z_crown = -a + crown_h
        if -a < z_seam < a:
            xr = b * math.sqrt(max(1.0 - (z_seam / a) ** 2, 0.0))
            # 水平热合接缝参考线 + 满充拱形隔膜轮廓
            d.line("AUX_AIRBAG", -xr * mm, z_seam * mm, xr * mm, z_seam * mm)
            dome_pts = []
            for i in range(41):
                u = i / 40.0
                xx = -xr + 2.0 * xr * u
                zz = z_seam + (z_crown - z_seam) * math.sin(math.pi * u)
                dome_pts.append((xx * mm, zz * mm))
            d.polyline("AUX_AIRBAG", dome_pts, closed=False)
    txt_h = max(b * mm * 0.04, 120.0)
    d.text("DIMENSIONS_TEXT", -b * mm, a * mm + 450.0,
           f"{title} | 比例 1:1 | 单位 mm | 赤道直径 D={2 * b:.3f} m ({2 * b * mm:.0f} mm) | 竖向高 {2 * a:.3f} m",
           txt_h)

    # 1:1 球瓣展平裁剪样板（位于主视图下方）
    divide_n = int(shape.get("divide_n", 16) or 16)
    sew_mm = float(shape.get("sew_width_mm", 40.0) or 40.0)
    warp_eps = float(shape.get("warp_strain", 0.0) or 0.0)
    weft_eps = float(shape.get("weft_strain", 0.0) or 0.0)
    merid_pts = [(-a * math.cos(math.pi * i / 80.0), b * math.sin(math.pi * i / 80.0)) for i in range(81)]
    gore = generate_gore_pattern(merid_pts, divide_n, sew_mm, warp_eps, weft_eps)
    gx = -gore["meridian_cut_m"] * mm * 0.5
    gy = -(a + 2.2) * mm - gore["max_cut_width_m"] * mm * 0.6
    d.polyline("GORE_PATTERN", [(gx + s * mm, gy + y * mm) for s, y in gore["net_outline"]], closed=True)
    d.polyline("GORE_CUT_LINE", [(gx + s * mm, gy + y * mm) for s, y in gore["cut_outline"]], closed=True)
    d.line("CENTERLINE", gx - 200.0, gy, gx + gore["meridian_cut_m"] * mm + 200.0, gy)
    d.text("DIMENSIONS_TEXT", gx, gy - gore["max_cut_width_m"] * mm * 0.65 - txt_h,
           f"1:1 球瓣裁剪样板 (N={divide_n}瓣, 止口={sew_mm:g}mm, 预缩 经{warp_eps*100:.2f}%/纬{weft_eps*100:.2f}%) | "
           f"下料长 {gore['meridian_cut_m']*mm:.0f}mm | 最大下料宽 {gore['max_cut_width_m']*mm:.0f}mm",
           txt_h * 0.85)
    return d.to_string()
