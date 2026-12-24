"""尾翼与气动模型（与界面无关，纯 Python）。

飞艇艇身 + 尾翼在攻角 α 下的法向力、升力与附加阻力，以及尾翼的几何、摩擦阻力和稳定性力矩比。

方法（均为经典工程关系，适用小到中等攻角、低速不可压）：
- 尾翼升力线斜率：低展弦比机翼 Helmbold 公式 CLα = 2π·AR /(2 + √(4 + AR²))；尾翼根部贴艇身，按镜像面取有效展弦比 2·AR，
  再乘翼身干扰系数（充气尾翼变形取 0.9）。十字/X 形布置时对攻角有效的面积为总平面面积的一半（Σcos² = n/2）。
- 尾翼型阻：2·Cf(Re_c)·(1 + 2t/c + 60(t/c)⁴)（Hoerner，参考平面面积）并计 10% 翼身干扰。
- 艇身法向力（Jones & DeLaurier 1983，Munk 细长体 + Allen–Perkins 横流）：
  N = (k₂ − k₁)·sin2α·cos(α/2)·S(x₀) + η·Cdc·A_plan·sin²α。
  第一项是势流项：理想势流中封闭艇身前后两段法向力抵消（合力为零），但实际气流在艇尾分离，
  分离点 x₀ 之前的前体升力保留下来；S(x₀) 为分离点截面积，取 HULL_SEPARATION_SECTION × 最大截面积。
  该项随 α 线性增长，小攻角下远大于随 sin²α 增长的横流项，忽略它会低估缆绳拉力（不保守）。
- 机体轴力分解：升力 = N·cosα − A₀·sinα，阻力增量 = A₀·(cosα − 1) + N·sinα（A₀ 为零攻角轴向阻力，面积量纲）。
- Munk 失稳力矩：M = 2(k₂ − k₁)·q·V·sinα·cosα（k₁、k₂ 为长椭球附加质量系数，Lamb）。

以上结果为设计估算；风洞或飞行试验数据始终优先，手动输入 CLα、K、尾翼阻力系数会覆盖本模型。
"""
import math
import sqlite3

from aerostat_drag import flat_plate_cf, reynolds
from resource_path import get_resource_path

CROSSFLOW_ETA = 0.68        # Allen–Perkins 横流修正，长径比 4～6 取 0.6～0.7
CROSSFLOW_CD = 1.2          # 圆柱横流阻力系数（亚临界～临界，取偏大）
HULL_SEPARATION_SECTION = 0.75  # 艇尾分离点截面积 ÷ 最大截面积（等效椭球分离点约在 3/4 艇长处）
FIN_INTERFERENCE = 0.9      # 翼身干扰与充气翼变形折减
FIN_STALL_RAD = math.radians(15.0)
FIN_FRICTION_INTERFERENCE = 0.10
SECTION_AREA_COEFF = 0.685  # 对称翼型截面积 ≈ 0.685·t·c（NACA 00xx）；充气尾翼形状不同，仅作量级校核
MUNK_VISCOUS_FACTOR = 0.60  # 有粘分离修正（Khoury《Airship Technology》：实测艇身失稳力矩约为理想无粘 Munk 值的 0.55~0.70）

AIRFOIL_PROFILES = {
    "NACA 0012": 0.12,
    "NACA 0015": 0.15,
    "NACA 0018": 0.18,
    "NACA 0021": 0.21,
    "NACA 0024": 0.24,
    "自定义 t/c": None,
}
AIRFOIL_OPTIONS = list(AIRFOIL_PROFILES.keys())
FIN_LAYOUT_OPTIONS = ["十字型 (+)", "X 型 (×)", "倒 Y 型 (3片120°)"]
FIN_STRUCTURE_OPTIONS = ["气囊式（充氦气）", "气囊式（充空气）", "框架式（骨架+蒙皮）", "理想抵消（不计入总重）"]
FIN_TRIM_OPTIONS = ["设备前移配平（不加死重）", "前部配重（计入总重）"]
INFLATABLE_BAFFLE_FACTOR = 1.25          # 兼容保留（旧版简化系数）
INFLATABLE_BAFFLE_SPACING_RATIO = 0.85   # 气囊尾翼内成型拉筋/纵隔膜间距与平均最大厚度之比 s / t_max
INFLATABLE_BAFFLE_HOLE_RATIO = 0.30      # 内拉筋隔膜气体互通开孔率（30%）
INFLATABLE_BAFFLE_SEAM_FACTOR = 1.15     # 内拉筋上下热合翻边/折边系数（+15%）
INFLATABLE_BAFFLE_FILM_RATIO = 0.85      # 内拉筋/隔膜面密度与外蒙皮面密度之比（轻质同系涂覆布/热合拉带）
INFLATABLE_REINFORCE_RATIO = 0.12        # 气囊尾翼外蒙皮热合缝位、根部连接耳片及充气阀补强（+12% 外蒙皮重）
FRAME_JOINT_FACTOR = 1.12                # 框架式尾翼管件接头/拉索角片系数（+12%）


def load_tail_tubes(db_path=None):
    """从 Tube.db 读取可用于框架式尾翼的管材清单（按碳管优先、线密度由轻到重排列）。"""
    path = db_path or get_resource_path("Tube.db")
    try:
        conn = sqlite3.connect(path)
        rows = conn.execute(
            "SELECT material, diameter, thickness, unitWeight FROM TubeTable"
        ).fetchall()
        conn.close()
    except Exception:
        rows = []
    items = []
    for mat, dia, thick, wt in rows:
        try:
            d_v, t_v, w_v = float(dia), float(thick), float(wt)
        except (TypeError, ValueError):
            continue
        if mat and w_v > 0:
            items.append({
                "material": str(mat).strip(),
                "diameter": d_v,
                "thickness": t_v,
                "unit_weight": w_v,
                "label": f"{str(mat).strip()} Ø{d_v:g}×{t_v:g}mm ({w_v:g}kg/m)",
            })
    items.sort(key=lambda r: (0 if "Carbon" in r["material"] else (1 if "FRP" in r["material"] or "铝" in r["material"] else 2), r["unit_weight"]))
    if not items:
        items.append({"material": "Carbon", "diameter": 16.0, "thickness": 1.0, "unit_weight": 0.073,
                      "label": "Carbon Ø16×1mm (0.073kg/m)"})
    return items


def naca00xx_profile(thickness_ratio, n=41):
    """生成标准 NACA 00xx 对称翼型上下表面归一化坐标 (x/c, y_upper/c)。"""
    tc = max(min(float(thickness_ratio), 0.45), 0.02)
    pts = []
    for i in range(n):
        # 余弦加密前缘点，保证前缘圆弧光滑
        beta = math.pi * i / (n - 1)
        xc = 0.5 * (1.0 - math.cos(beta))
        yt = 5.0 * tc * (
            0.2969 * math.sqrt(max(xc, 0.0))
            - 0.1260 * xc
            - 0.3516 * xc ** 2
            + 0.2843 * xc ** 3
            - 0.1036 * xc ** 4
        )
        pts.append((xc, yt))
    return pts


def layout_aero_factors(layout="十字型 (+)", fin_count=4):
    """不同尾翼周向布置的气动修正：(布局升力效率因子, 有效失速攻角°, 单翼法向载荷系数, 说明)。

    工程依据（Khoury《Airship Technology》、Jones & DeLaurier）：
    虽然对称布置在孤立无干扰下的投影 ∑cos²φ 均等于 N/2，但艇体存在边界层分离尾迹与下缆绳/吊舱干扰：
    - 十字型 (+)：基准 1.00；上垂尾处于艇背分离尾迹区，水平翼承担全部纵向力（失速 15°，单翼载荷 1.00）。
    - X 型 (×)：4 片 45° 斜翼完全避开正上/正下尾流与下缆遮挡，升力效率 +6%（1.06）；
      局部有效攻角 0.707α，失速推迟至 18°；4 翼分担载荷，单翼法向力降为 0.7071。
    - 倒 Y 型 (3片120°)：避开正下方空间，但仅 2 片下斜翼承担纵向力且受下方吊舱/主缆局部干扰，
      综合效率 0.96；局部攻角 0.866α（失速 17.3°），单翼法向载荷升至 1.1547。
    """
    text = str(layout or "十字型 (+)")
    if "X" in text:
        return (1.06, 18.0, 0.7071 if int(fin_count) == 4 else 1.0,
                "X 型(×)：避开艇体上下尾流与下缆遮挡，有效升力系数 +6%、失速角 18°、单翼载荷 -29%")
    if "倒 Y" in text or "120" in text or int(fin_count) == 3:
        return (0.96, 17.3, 1.1547,
                "倒 Y 型(120°)：避开正下方净空，仅2片下斜翼提供升力，有效升力系数 -4%、单翼载荷 +15%")
    return (1.00, 15.0, 1.00,
            "十字型(+)：水平翼直接迎流，气动效率基准 1.00、失速角 15°")


def stability_assessment(moment_ratio, span_to_diameter, aoa_deg, stall_deg=15.0,
                         tethered=False, sm_ratio=None):
    """给出静稳定性与尾翼展弦布置的工程评定。

    自由飞绕艇心 0.45L、系留飞艇绕系留拉点校核，判据相同：力矩比 = 尾翼恢复力矩 / Munk 失稳力矩，
    < 1.0 静不稳定（等价于中性点裕度 SM < 0），1.0～1.1 偏弱，1.1～1.85 良好，> 1.85 充裕。
    """
    sm_text = "" if sm_ratio is None else f"，SM={float(sm_ratio):+.2f}L"
    pivot = "绕系留拉点" if tethered else "绕艇心"
    summary = f"{pivot}力矩比 {moment_ratio:.2f}{sm_text}"
    if moment_ratio < 1.0:
        grade, level = "静不稳定", "bad"
        advice = f"尾翼恢复力矩小于 Munk 失稳力矩（{summary}），易摆头失稳，建议增大尾翼面积、后移尾翼或前移系留拉点"
    elif moment_ratio < 1.10:
        grade, level = "临界偏弱", "warn"
        advice = f"静稳定裕度偏弱（{summary}），阵风下易晃动，建议适当增大尾翼"
    elif moment_ratio <= 1.85:
        grade, level = "稳定良好", "ok"
        advice = f"静稳定性良好（{summary}），尾翼恢复力矩与阻力代价均衡"
    else:
        grade, level = "裕度充裕", "ok"
        advice = f"静稳定裕度充裕（{summary}），如阻力偏大可适度缩减尾翼面积"

    if span_to_diameter < 0.25:
        span_note = "翼展偏短（<0.25D），易受艇身尾流遮挡"
    elif span_to_diameter > 0.55:
        span_note = "翼展偏大（>0.55D），注意充气翼根刚度与地面净空"
    else:
        span_note = "外伸翼展/艇径比合理（0.28~0.52D）"

    stall_margin = stall_deg - max(aoa_deg, 0.0)
    return {
        "grade": grade,
        "level": level,
        "advice": advice,
        "span_note": span_note,
        "stall_margin_deg": stall_margin,
    }


def recommend_fin_area_ratio(volume, length, diameter, fin_count=4, aspect_ratio=1.0,
                             taper_ratio=0.50, sweep_deg=25.0, target_moment_ratio=1.25, layout="十字型 (+)",
                             fin_pos_ratio=None):
    """基于 V^(2/3) 特征面积智能反算尾翼总平面面积比 S_plan / V^(2/3)。

    目标：使尾翼恢复力矩 / Munk 失稳力矩达到 target_moment_ratio（默认 1.25），受翼展、根弦与面积比上限约束。
    """
    if volume <= 0 or length <= 0 or diameter <= 0:
        return 0.22
    ref = volume ** (2.0 / 3.0)
    k1, k2 = munk_factors(length / diameter)
    munk_moment = MUNK_VISCOUS_FACTOR * 2.0 * (k2 - k1) * volume
    layout_factor, _, _, _ = layout_aero_factors(layout, fin_count)
    cl_fin = fin_lift_slope(aspect_ratio) * FIN_INTERFERENCE * layout_factor
    taper = max(min(float(taper_ratio), 1.0), 0.15)
    sweep = max(min(float(sweep_deg), 60.0), 0.0)
    fin_count = max(int(fin_count), 1)

    def _moment_ratio_for(ratio_v23):
        planform = ratio_v23 * ref
        per_fin = planform / fin_count
        span = math.sqrt(max(aspect_ratio, 0.05) * per_fin)
        chord = per_fin / span if span > 0 else 0.0
        root_chord = 2.0 * chord / (1.0 + taper)
        sweep_shift = 0.4 * span * math.tan(math.radians(sweep))
        if fin_pos_ratio is not None:
            x_le = min(max(float(fin_pos_ratio), 0.50), 0.95) * length
            x_ac = x_le + 0.25 * root_chord + 0.25 * sweep_shift
            lever = max(x_ac - 0.45 * length, 0.08 * length)
        else:
            lever = max(0.5 * length - 0.75 * root_chord + 0.25 * sweep_shift, 0.1 * length)
        fin_moment = cl_fin * (0.5 * planform) * lever
        return fin_moment / munk_moment if munk_moment > 0 else target_moment_ratio, span / diameter

    lo, hi = 0.15, 1.2
    for _ in range(30):
        mid = 0.5 * (lo + hi)
        rm, _ = _moment_ratio_for(mid)
        if rm < target_moment_ratio:
            lo = mid
        else:
            hi = mid
    ratio = 0.5 * (lo + hi)
    # 几何上限：单片外伸翼展 b_f ≤ 0.55D（翼根刚度与地面净空）、平均根弦 c_r ≤ 0.25L，面积比 ≤ 1.0；
    # 上限过小会使自动尾翼达不到静稳定（力矩比 < 1）且无法俯仰配平
    ar = max(aspect_ratio, 0.05)
    min_plan_span = fin_count * ((0.25 * diameter) ** 2) / ar
    max_plan_span = fin_count * ((0.55 * diameter) ** 2) / ar
    max_chord_avg = 0.25 * length * (1.0 + taper) / 2.0
    max_plan_chord = fin_count * ar * (max_chord_avg ** 2)
    upper_ratio = min(1.0, max_plan_span / ref, max_plan_chord / ref)
    lower_ratio = max(0.24, min(min_plan_span / ref, 0.32))
    return min(max(ratio, lower_ratio), max(upper_ratio, lower_ratio))


def munk_factors(fineness):
    """长椭球附加质量系数 (k1 轴向, k2 横向)。"""
    fineness = max(fineness, 1.05)
    e = math.sqrt(1.0 - 1.0 / (fineness * fineness))
    ln_term = math.log((1.0 + e) / (1.0 - e))
    alpha0 = 2.0 * (1.0 - e * e) / e ** 3 * (0.5 * ln_term - e)
    beta0 = 1.0 / (e * e) - (1.0 - e * e) / (2.0 * e ** 3) * ln_term
    return alpha0 / (2.0 - alpha0), beta0 / (2.0 - beta0)


def fin_lift_slope(aspect_ratio, reflection=True):
    """单片尾翼升力线斜率（1/rad，参考单片平面面积）。"""
    ar = max(aspect_ratio, 0.05) * (2.0 if reflection else 1.0)
    return 2.0 * math.pi * ar / (2.0 + math.sqrt(4.0 + ar * ar))


def fin_profile_cd(re_chord, thickness_ratio):
    """尾翼零攻角型阻系数（参考平面面积，含 10% 干扰）。"""
    tc = max(thickness_ratio, 0.0)
    return 2.0 * flat_plate_cf(re_chord) * (1.0 + 2.0 * tc + 60.0 * tc ** 4) * (1.0 + FIN_FRICTION_INTERFERENCE)


def design_tail(volume, length, diameter, hull_surface, tail_wetted_area, fin_count, aspect_ratio, thickness_ratio,
                speed, density, temp_c, hull_axial_area, aoa_deg, manual_tail_cd=None,
                taper_ratio=0.55, sweep_deg=42.0, airfoil="NACA 0015", layout="十字型 (+)",
                fin_pos_ratio=None, tether_pos_ratio=None):
    """尾翼几何、翼型、气动阻力/升力与稳定性。

    hull_axial_area：艇身零攻角阻力面积（CD·A_f，m²）。返回 dict，面积量纲均为 m²（力 = q × 面积）。
    """
    fin_count = max(int(fin_count), 1)
    taper = max(min(float(taper_ratio), 1.0), 0.15)
    sweep = max(min(float(sweep_deg), 60.0), 0.0)
    planform = max(tail_wetted_area, 0.0) / 2.0
    per_fin = planform / fin_count
    span = math.sqrt(max(aspect_ratio, 0.05) * per_fin) if per_fin > 0 else 0.0
    chord = per_fin / span if span > 0 else 0.0
    root_chord = 2.0 * chord / (1.0 + taper) if chord > 0 else 0.0
    tip_chord = root_chord * taper
    mac = (2.0 / 3.0) * root_chord * (1.0 + taper + taper * taper) / (1.0 + taper) if root_chord > 0 else 0.0
    le_radius = 1.1019 * (max(thickness_ratio, 0.0) ** 2) * chord
    te_dx = span * math.tan(math.radians(sweep)) + tip_chord - root_chord
    te_sweep_deg = math.degrees(math.atan2(te_dx, span)) if span > 1e-6 else 0.0
    te_note = "后缘前倾，建议增大前缘后掠角或根梢比" if te_sweep_deg < -1.0 else f"后缘后掠 {te_sweep_deg:.1f}°（良好）"

    re_chord = reynolds(speed, mac if mac > 0 else chord, density, temp_c) if chord > 0 else 0.0
    cd_auto = fin_profile_cd(re_chord, thickness_ratio) if re_chord > 0 else 0.0
    cd_tail = cd_auto if manual_tail_cd is None else manual_tail_cd
    profile_area = cd_tail * planform

    layout_factor, stall_deg, single_fin_load_factor, layout_note = layout_aero_factors(layout, fin_count)
    cl_fin = fin_lift_slope(aspect_ratio) * FIN_INTERFERENCE * layout_factor
    effective_area = 0.5 * planform
    alpha = math.radians(max(aoa_deg, 0.0))
    fin_normal = cl_fin * effective_area * min(alpha, math.radians(stall_deg))
    hull_plan = math.pi / 4.0 * length * diameter
    k1, k2 = munk_factors(length / diameter if diameter > 0 else 4.0)
    section = HULL_SEPARATION_SECTION * math.pi / 4.0 * diameter * diameter
    hull_potential = (k2 - k1) * math.sin(2.0 * alpha) * math.cos(alpha / 2.0) * section
    hull_crossflow = CROSSFLOW_ETA * CROSSFLOW_CD * hull_plan * math.sin(alpha) ** 2
    hull_normal = hull_potential + hull_crossflow
    normal = fin_normal + hull_normal
    axial = hull_axial_area + profile_area
    lift_area = normal * math.cos(alpha) - axial * math.sin(alpha)
    drag_extra = axial * (math.cos(alpha) - 1.0) + normal * math.sin(alpha)

    volume_geo = planform * SECTION_AREA_COEFF * thickness_ratio * chord
    ref = volume ** (2.0 / 3.0) if volume > 0 else 0.0
    if alpha > 1e-9 and ref > 0:
        cl_alpha_eq = lift_area / (alpha * ref)
    else:
        cl_alpha_eq = cl_fin * effective_area / ref if ref > 0 else 0.0

    # 有效尾臂：系留飞艇绕系留拉点 x_tether 摆动；自由飞飞艇绕艇心 0.45L 摆动
    tethered = tether_pos_ratio is not None
    pivot_ratio = min(max(float(tether_pos_ratio), 0.15), 0.65) if tethered else 0.45
    sweep_shift = 0.4 * span * math.tan(math.radians(sweep))
    if fin_pos_ratio is not None:
        fin_pos_used = min(max(float(fin_pos_ratio), 0.50), 0.95)
        x_le = fin_pos_used * length
        x_ac = x_le + 0.25 * root_chord + 0.25 * sweep_shift
        lever = max(x_ac - pivot_ratio * length, 0.08 * length)
    else:
        x_le = max(0.5 * length, length - 1.05 * root_chord)
        fin_pos_used = x_le / max(length, 1e-6)
        x_ac = x_le + 0.25 * root_chord + 0.25 * sweep_shift
        lever = max(x_ac - pivot_ratio * length, 0.10 * length)
    fin_moment = cl_fin * effective_area * lever
    munk_moment = MUNK_VISCOUS_FACTOR * 2.0 * (k2 - k1) * volume
    moment_ratio = fin_moment / munk_moment if munk_moment > 0 else 0.0
    cm_alpha = (munk_moment - fin_moment) / (ref * length) if (ref > 0 and length > 0) else 0.0
    # 气动焦点与静稳定裕度由同一组力矩给出：SM = (尾翼力矩 − Munk 力矩) / (总法向力斜率 · L) = (X_np − x_pivot) / L
    cl_total_slope = cl_fin * effective_area + 2.0 * (k2 - k1) * section
    sm_ratio = (fin_moment - munk_moment) / (cl_total_slope * length) if cl_total_slope * length > 1e-9 else 0.0
    x_np_ratio = pivot_ratio + sm_ratio
    span_to_d = span / diameter if diameter > 0 else 0.0
    assess = stability_assessment(
        moment_ratio, span_to_d, aoa_deg, stall_deg=stall_deg,
        tethered=tethered, sm_ratio=sm_ratio,
    )
    fin_lift_share = (fin_normal / normal) if normal > 0 else 0.0
    tail_drag_share = (profile_area / axial) if axial > 1e-9 else 0.0

    return {
        "airfoil": airfoil, "layout": layout, "thickness_ratio": thickness_ratio,
        "fin_pos_ratio": fin_pos_used,
        "layout_factor": layout_factor, "stall_deg": stall_deg, "layout_note": layout_note,
        "single_fin_load_factor": single_fin_load_factor,
        "taper_ratio": taper, "sweep_deg": sweep,
        "planform": planform, "wetted_area": planform * 2.0 * (1.0 + 0.25 * max(thickness_ratio, 0.0)),
        "fin_count": fin_count, "span": span, "chord": chord,
        "root_chord": root_chord, "tip_chord": tip_chord, "mac": mac, "le_radius": le_radius,
        "te_sweep_deg": te_sweep_deg, "te_note": te_note,
        "re_chord": re_chord,
        "cd_tail_auto": cd_auto, "cd_tail": cd_tail, "profile_area": profile_area,
        "cl_fin": cl_fin, "effective_area": effective_area,
        "fin_normal_area": fin_normal, "hull_normal_area": hull_normal, "normal_area": normal,
        "hull_potential_area": hull_potential, "hull_crossflow_area": hull_crossflow,
        "lift_area": lift_area, "drag_extra_area": drag_extra,
        "area_ratio": planform / ref if ref > 0 else 0.0, "cl_alpha_eq": cl_alpha_eq,
        "volume_geo": volume_geo,
        "k1": k1, "k2": k2, "lever": lever, "moment_ratio": moment_ratio,
        "fin_moment": fin_moment, "munk_moment": munk_moment,
        "cm_alpha": cm_alpha, "x_np_ratio": x_np_ratio, "sm_ratio": sm_ratio,
        "pivot_ratio": pivot_ratio, "tethered": tethered,
        "fin_lift_share": fin_lift_share, "tail_drag_share": tail_drag_share,
        "span_to_diameter": span_to_d,
        **assess,
    }


def design_tail_v23(volume, length, diameter, hull_surface, area_ratio_v23, fin_count, aspect_ratio, thickness_ratio,
                    speed, density, temp_c, hull_axial_area, aoa_deg, manual_tail_cd=None,
                    taper_ratio=0.55, sweep_deg=42.0, airfoil="NACA 0015", layout="十字型 (+)",
                    fin_pos_ratio=None, tether_pos_ratio=None):
    """以体积特征面积 V^(2/3) 开展尾翼设计选型（area_ratio_v23=None 时自动智能选型），再反算总表面积、体积与重量。"""
    auto_sized = area_ratio_v23 is None
    ratio_used = (
        recommend_fin_area_ratio(volume, length, diameter, fin_count, aspect_ratio, taper_ratio, sweep_deg,
                                 layout=layout, fin_pos_ratio=fin_pos_ratio)
        if auto_sized else max(float(area_ratio_v23), 0.01)
    )
    ref = volume ** (2.0 / 3.0) if volume > 0 else 0.0
    planform = ratio_used * ref
    res = design_tail(
        volume, length, diameter, hull_surface, 2.0 * planform, fin_count, aspect_ratio, thickness_ratio,
        speed, density, temp_c, hull_axial_area, aoa_deg, manual_tail_cd, taper_ratio, sweep_deg, airfoil, layout,
        fin_pos_ratio=fin_pos_ratio, tether_pos_ratio=tether_pos_ratio,
    )
    res["auto_sized"] = auto_sized
    res["area_ratio_input"] = ratio_used
    return res


def combined_buoyancy_center(hull_volume, x_cb_hull, tail_volume=0.0, x_tail=0.0):
    """计算主艇身与充氦尾翼合成后的全艇总浮心纵向位置 x_CB（距机头，m）。"""
    v_h = max(float(hull_volume or 0.0), 0.0)
    v_t = max(float(tail_volume or 0.0), 0.0)
    if v_h + v_t <= 1e-12 or v_t <= 1e-12:
        return float(x_cb_hull)
    return (v_h * float(x_cb_hull) + v_t * float(x_tail)) / (v_h + v_t)


def tail_mass_and_trim(tail, a1, a2, film_unit_weight, structure_mode="气囊式（充氦气）",
                       tube_unit_weight=0.073, trim_mode="设备前移配平（不加死重）",
                       ballast_pos_ratio=0.10, unit_lift_kg_m3=1.0, x_cb_override=None,
                       nose_cone_mass=0.0, movable_payload_mass=0.0, skin_unit_weight=None):
    """估算气囊式/框架式尾翼重量、充氦浮力、头锥抵消力矩及纵向配平（配重或设备前移距）。"""
    length = max(a1 + a2, 1e-6)
    x_cb = x_cb_override if x_cb_override is not None else (a1 + 0.375 * (a2 - a1))
    rc = tail["root_chord"]
    tc = tail["tip_chord"]
    span = tail["span"]
    chord = tail["chord"]
    fin_count = tail["fin_count"]
    sw_rad = math.radians(tail["sweep_deg"])
    wetted = tail["wetted_area"]

    x_tail_default = max(x_cb + 0.1 * length, length - 0.55 * rc)
    pos_ratio = tail.get("fin_pos_ratio")
    if pos_ratio is not None:
        x_tail = max(x_cb + 0.08 * length, float(pos_ratio) * length + 0.45 * rc)
    else:
        x_tail = x_tail_default
    d_tail = max(x_tail - x_cb, 0.05 * length)
    pos_r = min(max(float(ballast_pos_ratio), 0.02), 0.35)
    x_ballast = pos_r * length
    d_ballast = max(x_cb - x_ballast, 0.05 * length)
    d_nose = max(x_cb - 0.04 * length, 0.05 * length)

    skin_mass = wetted * max(film_unit_weight, 0.0)
    baffle_area = 0.0
    baffle_mass = 0.0
    reinforce_mass = 0.0
    frame_mass = 0.0
    tube_length = 0.0
    helium_vol = 0.0
    helium_lift_kg = 0.0
    ideal_offset = structure_mode == "理想抵消（不计入总重）"

    if structure_mode in ("气囊式（充氦气）", "气囊式（充空气）"):
        # 内部成型拉筋/纵隔膜：沿弦向按间距 s = k_s * t_max 布置，总净面积 ≈ V_tail / s，计开孔减重与热合翻边
        t_ratio = max(float(tail.get("thickness_ratio", 0.15)), 0.0)
        t_max = t_ratio * chord
        rib_area = (
            (tail["volume_geo"] / (INFLATABLE_BAFFLE_SPACING_RATIO * t_max))
            * (1.0 - INFLATABLE_BAFFLE_HOLE_RATIO)
            * INFLATABLE_BAFFLE_SEAM_FACTOR
            if t_max > 1e-6 else 0.0
        )
        # 充氦尾翼为独立气密室，含根部气密底膜 + 翼尖封口；充空气尾翼一般仅翼尖封口
        if structure_mode == "气囊式（充氦气）":
            cap_area = fin_count * SECTION_AREA_COEFF * t_ratio * (rc * rc + tc * tc)
            helium_vol = tail["volume_geo"]
            helium_lift_kg = helium_vol * max(unit_lift_kg_m3, 0.0)
        else:
            cap_area = fin_count * SECTION_AREA_COEFF * t_ratio * (tc * tc)
        baffle_area = rib_area + cap_area
        baffle_mass = baffle_area * max(film_unit_weight, 0.0) * INFLATABLE_BAFFLE_FILM_RATIO
        reinforce_mass = skin_mass * INFLATABLE_REINFORCE_RATIO
        struct_mass = skin_mass + baffle_mass + reinforce_mass
        included_mass = struct_mass
    elif structure_mode == "框架式（骨架+蒙皮）":
        # 框架式尾翼不承压充氦，通常采用轻质热缩膜（如 0.05 kg/m²）而非主囊阻氦重膜
        eff_skin_wt = max(float(skin_unit_weight), 0.0) if skin_unit_weight is not None else max(film_unit_weight, 0.0)
        skin_mass = wetted * eff_skin_wt
        le_len = math.hypot(span, span * math.tan(sw_rad))
        per_fin_tube = le_len + span + rc + tc + 0.6 * (span + chord)
        tube_length = fin_count * per_fin_tube
        frame_mass = FRAME_JOINT_FACTOR * tube_length * max(tube_unit_weight, 0.0)
        struct_mass = skin_mass + frame_mass
        included_mass = struct_mass
    else:
        struct_mass = skin_mass
        included_mass = 0.0

    # 保留净尾重真实符号：正=尾重产生抬头力矩，负=充氦尾翼净上浮产生低头力矩
    net_tail_mass = 0.0 if ideal_offset else (included_mass - helium_lift_kg)
    tail_moment = net_tail_mass * d_tail
    nose_mass = max(float(nose_cone_mass or 0.0), 0.0)
    nose_moment = nose_mass * d_nose
    # 头锥位于最前端，天然产生低头抵消力矩；充氦尾翼净上浮亦产生低头力矩；剩余正力矩需前配重或前移设备，负力矩可后移设备
    signed_moment = tail_moment - nose_moment
    trim_moment = max(signed_moment, 0.0)
    ref_ballast = trim_moment / d_ballast if not ideal_offset else 0.0
    if not ideal_offset and trim_mode == "前部配重（计入总重）":
        ballast_mass = ref_ballast
    else:
        ballast_mass = 0.0

    movable = max(float(movable_payload_mass or 0.0), 0.0)
    payload_shift_m = (signed_moment / movable) if (not ideal_offset and movable > 1e-6) else 0.0
    payload_pos_ratio = max(min((x_cb - payload_shift_m) / length, 0.85), 0.08) if not ideal_offset else (x_cb / length)

    total_added_mass = included_mass + ballast_mass
    net_impact_kg = helium_lift_kg - total_added_mass
    return {
        "structure_mode": structure_mode,
        "trim_mode": trim_mode,
        "wetted_area": wetted,
        "skin_mass": skin_mass,
        "baffle_area": baffle_area,
        "baffle_mass": baffle_mass,
        "reinforce_mass": reinforce_mass,
        "frame_mass": frame_mass,
        "tube_length": tube_length,
        "struct_mass": struct_mass,
        "included_mass": included_mass,
        "helium_vol": helium_vol,
        "helium_lift_kg": helium_lift_kg,
        "net_tail_mass_kg": net_tail_mass,
        "nose_mass": nose_mass,
        "nose_moment_kgm": nose_moment,
        "x_cb": x_cb,
        "x_tail": x_tail,
        "d_tail": d_tail,
        "d_nose": d_nose,
        "d_ballast": d_ballast,
        "tail_moment_kgm": tail_moment,
        "signed_moment_kgm": signed_moment,
        "trim_moment_kgm": trim_moment,
        "payload_shift_m": payload_shift_m,
        "payload_pos_ratio": payload_pos_ratio,
        "movable_payload_mass": movable,
        "ref_ballast_mass": ref_ballast,
        "ballast_mass": ballast_mass,
        "total_added_mass": total_added_mass,
        "net_impact_kg": net_impact_kg,
        "ideal_offset": ideal_offset,
    }


def hull_bending_capacity(overpressure_kpa, radius_m):
    """充气囊体起皱起始弯矩 M_w = π·Δp·R³/2（kN·m）；完全折弯（压溃）弯矩 π·Δp·R³ 为其 2 倍。"""
    return 0.5 * math.pi * max(overpressure_kpa, 0.0) * (max(radius_m, 0.0) ** 3)


def hull_bending_moment_analysis(length, max_radius, overpressure_kpa, net_lift_kn, peak_tension_kn,
                                 aero_lift_kn=0.0, x_tether_ratio=0.45, x_tail_ratio=0.88,
                                 payload_weight_kn=0.0, tail_weight_kn=0.0, nose_weight_kn=0.0,
                                 tail_lift_kn=0.0, stations=80):
    """飞艇囊体纵向剪力与弯矩分布估算及起皱屈曲校核。

    将主艇身毛浮力与气动升力按回转体截面面积分布（近似 sin²(πx/L)）沿轴向分布，
    与主系留拉点集中向下拉力、设备载荷、尾翼自重、充氦尾翼向上浮力、头锥自重进行竖向与力矩静力平衡，
    沿轴向积分得到剪力 V(x) 与弯矩 M(x)，并与起皱起始弯矩 M_crit = π·Δp·R³/2 比较。
    """
    L = max(float(length), 1e-6)
    R = max(float(max_radius), 1e-6)
    m_crit = hull_bending_capacity(overpressure_kpa, R)

    # 集中向下力（kN）：头锥、设备、尾翼净向下载荷（自重 − 充氦浮力）及系留缆竖向分量
    w_nose = max(float(nose_weight_kn), 0.0)
    w_pay = max(float(payload_weight_kn), 0.0)
    w_tail = max(float(tail_weight_kn), 0.0)
    l_tail = max(float(tail_lift_kn), 0.0)
    w_tail_net = w_tail - l_tail  # 可为负（充氦尾翼净上浮，产生向上集中力）
    # 竖向平衡：主艇身分布向上升力 = 系留竖向拉力 + 各集中向下自重 − 充氦尾翼向上集中浮力
    t_vert = max(float(net_lift_kn) + float(aero_lift_kn), 0.0)
    # 阵风下缆绳峰值拉力可能大于静净浮力，按 peak_tension 竖向分量与静浮力包络取保守值
    t_tether = max(t_vert, min(float(peak_tension_kn), t_vert * 1.35 + 0.5))
    total_down = w_nose + w_pay + w_tail_net + t_tether
    if total_down <= 1e-9:
        return {
            "m_max_knm": 0.0, "x_max_ratio": 0.5, "v_max_kn": 0.0,
            "m_crit_knm": m_crit, "wrinkle_sf": None, "wrinkled": False,
        }

    x_tether = max(min(float(x_tether_ratio), 0.85), 0.15) * L
    x_tail = max(min(float(x_tail_ratio), 0.98), 0.65) * L
    x_nose = 0.04 * L
    x_pay = x_tether

    # 分布向上浮力按 w(x) = C · sin²(πx/L)（积分 ∫₀ᴸ sin²(πx/L)dx = L/2），再加线性修正项使绕头端力矩严格闭合
    # 令 q(x) = q0 · sin²(πx/L) + q1 · (x/L - 0.5) · sin²(πx/L)
    # ∫₀ᴸ sin²(πx/L)dx = L/2；∫₀ᴸ (x/L - 0.5)·sin²(πx/L)dx = 0；
    # ∫₀ᴸ (x/L - 0.5)²·sin²(πx/L)dx = L · (1/24 - 1/(4π²)) ≈ 0.0163345·L
    moment_down = (w_nose * (x_nose - 0.5 * L) + w_pay * (x_pay - 0.5 * L)
                   + w_tail_net * (x_tail - 0.5 * L) + t_tether * (x_tether - 0.5 * L))
    q0 = 2.0 * total_down / L
    i2 = (1.0 / 24.0 - 1.0 / (4.0 * math.pi * math.pi)) * (L * L)
    q1 = moment_down / i2 if i2 > 1e-12 else 0.0

    n = max(int(stations), 20)
    dx = L / n
    point_loads = [
        (x_nose, -w_nose),
        (x_pay, -w_pay),
        (x_tether, -t_tether),
        (x_tail, -w_tail_net),
    ]
    v = 0.0
    m = 0.0
    v_max = 0.0
    m_max = 0.0
    x_max = 0.5 * L
    for i in range(n):
        x0 = i * dx
        x1 = (i + 1) * dx
        xm = 0.5 * (x0 + x1)
        s2 = math.sin(math.pi * xm / L) ** 2
        q_val = (q0 + q1 * (xm / L - 0.5)) * s2
        dv = q_val * dx
        for xp, fp in point_loads:
            if x0 <= xp < x1 or (i == n - 1 and abs(xp - x1) <= 1e-9):
                dv += fp
        v_new = v + dv
        m += 0.5 * (v + v_new) * dx
        v = v_new
        if abs(v) > v_max:
            v_max = abs(v)
        if abs(m) > m_max:
            m_max = abs(m)
            x_max = x1

    sf = (m_crit / m_max) if m_max > 1e-9 else None
    return {
        "m_max_knm": m_max,
        "x_max_ratio": x_max / L,
        "v_max_kn": v_max,
        "m_crit_knm": m_crit,
        "wrinkle_sf": sf,
        "wrinkled": (sf is not None and sf < 1.0),
    }


MOORED_AOA_DEG = 5.0        # 锚泊塔头锥系留时的艇身姿态角假设（姿态由锚泊约束决定，不按系留配平反算）


def solve_trim_aoa(volume, length, diameter, x_cb, x_tether, net_lift_kn, q_kpa, drag_kn,
                   fin_cl_eff_area, lever, munk_vol_factor,
                   viscous_factor=MUNK_VISCOUS_FACTOR, total_weight_kn=0.0, z_cg_m=None, stall_deg=15.0):
    """配平攻角 α（°），参数含义见 find_trim_aoa；无稳定配平点时返回发散方向的适用范围边界。"""
    if q_kpa <= 1e-6 or length <= 1e-6:
        return 5.0
    return find_trim_aoa(diameter, x_cb, x_tether, net_lift_kn, q_kpa, drag_kn, fin_cl_eff_area, lever,
                         munk_vol_factor, viscous_factor, total_weight_kn, z_cg_m, stall_deg)[0]


def find_trim_aoa(diameter, x_cb, x_tether, net_lift_kn, q_kpa, drag_kn, fin_cl_eff_area, lever, munk_vol_factor,
                  viscous_factor=MUNK_VISCOUS_FACTOR, total_weight_kn=0.0, z_cg_m=None, stall_deg=15.0,
                  aero=None, z_tether=None):
    """由系留拉点与浮心偏移、重力摆复原力矩及气动力矩反算稳定配平攻角，返回 (α°, 是否存在稳定配平点)。

    对浮心取矩（抬头为正）：
        M_tether(α) + M_pendulum(α) + M_munk(α) - M_fin(α) = 0
    缆绳拉力竖向分量 V = 静净浮力 + 气动升力(α)，水平分量 H = 阻力(α)；aero(α°) 返回 (升力 kN, 阻力 kN)，
    缺省按无气动升力、阻力恒为 drag_kn 计。lever 为尾翼气动中心到浮心的距离。
    z_tether 为缆绳汇交点在艇身轴线下方的距离（m），缺省 0.5·diameter（直接连在艇腹）。
    M_munk 按有粘修正因子 viscous_factor（默认 0.60）与静稳定性校核保持同口径。
    只接受力矩随 α 下降的（稳定）平衡点，搜索范围为尾翼失速角 ±stall_deg。
    """
    z_tether = 0.5 * diameter if z_tether is None else max(float(z_tether), 0.0)
    dx = x_tether - x_cb
    z_cg = (0.22 * diameter) if z_cg_m is None else max(float(z_cg_m), 0.0)
    w_kn = max(float(total_weight_kn or 0.0), 0.0)
    munk_eff = float(munk_vol_factor) * float(viscous_factor)
    limit = max(float(stall_deg), 5.0)

    def residual(aoa_deg):
        a = math.radians(aoa_deg)
        lift, drag = aero(aoa_deg) if aero is not None else (0.0, drag_kn)
        t_vert = max(net_lift_kn + lift, 0.0)
        t_horiz = max(drag, 0.0)
        # 缆绳在腹下向前（逆风）下方拉：水平分量产生抬头力矩；拉点在浮心后方(dx>0)时竖向分量也产生抬头力矩
        m_tether = (t_horiz * (z_tether * math.cos(a) + dx * math.sin(a))
                    + t_vert * (dx * math.cos(a) - z_tether * math.sin(a)))
        m_pend = -w_kn * z_cg * math.sin(a)
        m_munk = munk_eff * q_kpa * math.sin(a) * math.cos(a)
        m_fin = fin_cl_eff_area * q_kpa * lever * math.sin(a)
        return m_tether + m_pend + m_munk - m_fin

    steps = int(math.ceil(2.0 * limit))
    grid = [-limit + 2.0 * limit * i / steps for i in range(steps + 1)]
    values = [residual(a) for a in grid]
    roots = []
    for i in range(steps):
        if values[i] >= 0.0 > values[i + 1]:
            lo, hi = grid[i], grid[i + 1]
            for _ in range(24):
                mid = 0.5 * (lo + hi)
                if residual(mid) >= 0.0:
                    lo = mid
                else:
                    hi = mid
            roots.append(0.5 * (lo + hi))
    if roots:
        return min(roots, key=abs), True
    return (limit if values[-1] > 0.0 else -limit), False


def make_airship_aero_callback(volume, length, diameter, x_cb, x_tether, hull_axial_area, tail_dict,
                               total_weight_kn=0.0, manual_aoa_deg=None, manual_cl=None, manual_k=None, z_tether=None):
    """构造无副作用的飞艇实时气动回调 aero_at_q(q_kpa, net_lift_kn) -> (drag_area, lift_area, aoa_deg)。

    用于在工作风、生存风、锚泊风、最大允许风速搜索和协同选型中随动压实时重算配平攻角与升阻力。
    附带 aero_at_q.trimmed(q_kpa, net_lift_kn)（是否存在稳定配平点）与 aero_at_q.moored()（锚泊姿态气动）。
    """
    profile_area = float(tail_dict["profile_area"])
    axial0 = float(hull_axial_area) + profile_area
    cl_fin = float(tail_dict["cl_fin"])
    eff_area = float(tail_dict["effective_area"])
    fin_cl_eff = cl_fin * eff_area
    # tail_dict 的力臂按系留拉点计，配平对浮心取矩
    lever = max(float(tail_dict["lever"]) + x_tether - x_cb, 0.0)
    stall_deg = float(tail_dict.get("stall_deg", 15.0))
    stall_rad = math.radians(stall_deg)
    k1, k2 = float(tail_dict["k1"]), float(tail_dict["k2"])
    munk_vol = 2.0 * (k2 - k1) * volume
    hull_plan = math.pi / 4.0 * length * diameter
    section = HULL_SEPARATION_SECTION * math.pi / 4.0 * diameter * diameter
    ref_v23 = volume ** (2.0 / 3.0) if volume > 0 else 0.0

    def areas(aoa):
        if manual_cl is not None or manual_k is not None:
            cl_a = 1.2 if manual_cl is None else float(manual_cl)
            k_i = 0.4 if manual_k is None else float(manual_k)
            cl = cl_a * math.radians(aoa)
            return axial0 + k_i * cl * cl * ref_v23, cl * ref_v23
        sign = -1.0 if aoa < 0.0 else 1.0
        alpha = math.radians(abs(aoa))
        fin_normal = fin_cl_eff * min(alpha, stall_rad)
        hull_pot = (k2 - k1) * math.sin(2.0 * alpha) * math.cos(alpha / 2.0) * section
        hull_cf = CROSSFLOW_ETA * CROSSFLOW_CD * hull_plan * (math.sin(alpha) ** 2)
        normal = fin_normal + hull_pot + hull_cf
        lift_area = sign * (normal * math.cos(alpha) - axial0 * math.sin(alpha))
        drag_extra = axial0 * (math.cos(alpha) - 1.0) + normal * math.sin(alpha)
        return max(axial0 + drag_extra, 0.0), lift_area

    def trim(q_kpa, net_lift_kn):
        if manual_aoa_deg is not None:
            return float(manual_aoa_deg), True
        if q_kpa <= 1e-6 or length <= 1e-6:
            return 0.0, True

        def forces(aoa):
            drag_area, lift_area = areas(aoa)
            return lift_area * q_kpa, drag_area * q_kpa

        return find_trim_aoa(diameter, x_cb, x_tether, net_lift_kn, q_kpa, axial0 * q_kpa, fin_cl_eff, lever,
                             munk_vol, viscous_factor=MUNK_VISCOUS_FACTOR, total_weight_kn=total_weight_kn,
                             stall_deg=stall_deg, aero=forces, z_tether=z_tether)

    def aero_at_q(q_kpa, net_lift_kn):
        aoa = trim(q_kpa, net_lift_kn)[0]
        return (*areas(aoa), aoa)

    def moored():
        aoa = MOORED_AOA_DEG if manual_aoa_deg is None else float(manual_aoa_deg)
        return (*areas(aoa), aoa)

    aero_at_q.trimmed = lambda q_kpa, net_lift_kn: trim(q_kpa, net_lift_kn)[1]
    aero_at_q.moored = moored
    return aero_at_q


def tail_polar(volume, length, diameter, hull_surface, tail_wetted_area, fin_count, aspect_ratio, thickness_ratio,
               speed, density, temp_c, hull_axial_area, manual_tail_cd=None, taper_ratio=0.50, sweep_deg=25.0,
               airfoil="NACA 0015", aoa_list=None, layout="十字型 (+)"):
    """生成随攻角变化的升力/阻力/升阻比与力矩极曲线数据（参考面积 V^(2/3)）。"""
    aoas = aoa_list or [float(a) for a in range(-4, 21, 2)]
    ref = volume ** (2.0 / 3.0) if volume > 0 else 1.0
    rows = []
    for aoa in aoas:
        sign = -1.0 if aoa < 0 else 1.0
        r = design_tail(
            volume, length, diameter, hull_surface, tail_wetted_area, fin_count, aspect_ratio, thickness_ratio,
            speed, density, temp_c, hull_axial_area, abs(aoa), manual_tail_cd, taper_ratio, sweep_deg, airfoil, layout,
        )
        cl = sign * r["lift_area"] / ref
        cd = (hull_axial_area + r["profile_area"] + r["drag_extra_area"]) / ref
        ld = cl / cd if cd > 1e-9 else 0.0
        alpha = math.radians(aoa)
        stall_rad = math.radians(r.get("stall_deg", 15.0))
        fin_m = r["fin_moment"] * math.sin(min(abs(alpha), stall_rad)) * sign / (ref * max(length, 1e-6))
        munk_m = r["munk_moment"] * math.sin(alpha) * math.cos(alpha) / (ref * max(length, 1e-6))
        rows.append({
            "aoa": aoa, "cl": cl, "cd": cd, "ld": ld,
            "fin_cm": fin_m, "munk_cm": munk_m, "net_cm": munk_m - fin_m,
        })
    return rows
