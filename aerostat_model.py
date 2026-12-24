"""系留浮空器设计分析流水线（与界面无关）：浮力 → 风 → 系留平衡 → 强度校核 → 最大允许风速。

单位：力 kN、质量 kg、压力 kPa、长度 m。
最不利组合：升力取白天最高气温（含日照过热）、风压取夜间最低气温（空气密度最大）。
"""
import math
from dataclasses import dataclass, replace
from typing import Callable, Optional

from advanced_dynamics import FATIGUE_SAFETY, elastic_gust_response, fatigue_life, sphere_reduced_velocity
from aerostat_physics import (
    KELVIN, actual_temperature, calculate_actual_air_pressure, calculate_air_pressure, calculate_altitude_loss,
    calculate_buoyant_lift, calculate_initial_helium_charge, calculate_pressure_height, calculate_temperature_effect,
    fill_contraction_ratio, gas_cell_lift, gas_expansion_ratio, gas_molar_ratio, is_hot_air, kg_to_kn, kn_to_kg,
    solve_tether_equilibrium,
)
from aerostat_wind import MODE_REF10, WindField, WindProfile, gradient_height
from ground_system import evaluate as evaluate_ground
from gust_dynamics import gust_response
from hull_safety import exhaust_valve, pressure_faults, relative_pressure_gradient, slit_tolerance
from weather_loads import ground_snow_check, hull_loads, iced_cable, vapour_density_deficit

BOTTOM_ANGLE_WARNING_DEG = 5.0   # 底部悬链角低于此值仅提示，不判不合格
BLOWDOWN_WARNING_RATIO = 0.10    # 生存风下高度降幅超过目标高度的该比例才提示（工程假设）
CALM_PRESSURE_KPA = 0.0006       # 约 1 m/s 的动压，代表静风姿态
MAX_SEARCH_SPEED = 70.0          # 最大允许风速搜索上限（目标高度处，m/s）
FILM_N_PER_5CM_TO_KN_PER_M = 20.0 / 1000.0


@dataclass
class CableSpec:
    diameter_m: float = 0.005
    unit_weight_kg_m: float = 0.026
    drag_coeff: float = 1.2
    breaking_force_kn: float = 0.0   # 新缆最小破断力
    strength_factor: float = 0.8     # 接头效率 × 老化/蠕变折减
    viv_mode: str = "none"           # "none" | "bare_viv" (涡激振动放大 1.35×) | "faired" (导流罩减阻 0.55×)
    viv_factor: Optional[float] = None
    break_elongation_pct: float = 3.5  # 断裂伸长率，用于轴向刚度 EA = 破断力 ÷ 伸长率


VIV_MODE_FACTORS = {
    "none": 1.0,
    "bare_viv": 1.35,
    "faired": 0.55,
}


def effective_cable_cd(cable):
    """考虑缆绳涡激振动（VIV）或导流罩（fairing）后的有效法向阻力系数。"""
    if cable.viv_factor is not None:
        factor = max(float(cable.viv_factor), 0.1)
    else:
        factor = VIV_MODE_FACTORS.get(cable.viv_mode, 1.0)
    return max(float(cable.drag_coeff), 0.0) * factor


@dataclass
class Requirements:
    cable_sf: float = 4.0
    film_sf: float = 4.0
    survival_sf: float = 2.5
    min_angle_deg: float = 0.0       # 工作风锚点最小离地角（缆绳偏角上限 = 90° − 该值）；0 表示只要求缆绳不拖地
    overpressure_k: float = 1.2      # 运行超压 ≥ k × 阵风动压
    # 偏离判据，0 表示不限
    max_drift_m: float = 0.0         # 下风向占用范围（连接点漂移 + 囊体半长）上限，工作风与生存风
    max_pitch_deg: float = 0.0       # 载荷允许的俯仰角 ±，飞艇工作风
    survival_min_height_m: float = 0.0   # 生存风下浮空器最低高度


@dataclass
class RopeStage:
    """绳组的一级（同规格的一组绳或一组拉点）。count = 根数/个数；breaking_kn = 单根破断力（拉点为额定拉力），0 = 不校核。"""
    key: str
    label: str
    count: int
    breaking_kn: float = 0.0
    is_pull: bool = False            # 拉点：额定拉力直接比较（不乘缆绳强度折减），要求取膜材/拉点安全系数
    legs_per_rope: int = 1           # 每根绳的受力肢数：直绳/拉点 = 1，连续 V 形折返支绳 = 2


@dataclass
class MooringSpec:
    """锚泊工况（地面停放）：锚泊风速单独取值，浮力按地面满充净浮力。

    mode "sphere"：球体由 N 根锚泊主绳沿圆周均布拉向地锚，只受拉、背风侧松弛，扫描风向取最不利；
    mode "nose"：飞艇头锥迎风系于锚泊塔，头锥仅承受水平风阻载荷 D；向上的满充净浮力与气动升力由腹下锚泊绳抵消。
    stages 从受力源头（主绳/头锥一侧）排到囊体拉点，最后一级为锚泊拉点。
    """
    wind: WindProfile
    mode: str = "sphere"
    height: float = 10.0             # 囊体中心离地高度，m（风压按此高度取）
    rope_angle_deg: float = 45.0     # 锚泊主绳与地面夹角（球体）
    stages: list = None
    directions: int = 12             # 一个均布间隔内的风向扫描点数


@dataclass
class DesignInputs:
    # 几何与质量
    shape: str                       # "sphere" | "airship"
    volume: float
    surface_area: float
    max_radius: float
    aux_geometry: Callable[[float], tuple]
    aux_unit_weight: float
    fixed_mass: float                # 除副气囊、缆绳外的全部质量（kg）
    drag_area: float = 0.0           # Σ(CD·S)，m²，不含诱导阻力的另计项由调用方累加
    lift_area: float = 0.0           # Σ(CL·S)，m²
    # 场地与环境
    altitude: float = 0.0
    target_height: float = 100.0
    field_temp_c: float = 20.0
    temp_diff_c: float = 0.0
    # 气体
    gas_type: str = "氦气"
    purity: float = 99.0
    superheat_k: float = 0.0
    aux_ratio: float = 0.2
    fill_fraction: Optional[float] = None      # 气体充盈度（占总容积）；None = 夜间最冷时副气囊刚好装满
    fill_end_target: Optional[float] = None    # 滞空末期充盈度（地面）；给定时反推初始充盈度 = 末期 + 逸出
    fill_temp_c: Optional[float] = None        # 充气时气温；None = 夜间最低温
    climb_speed: float = 1.0                   # 升降速度 m/s，用于副气囊换气流量
    leakage_rate: float = 0.0        # m³/(m²·天)
    stay_days: float = 0.0
    purity_decay_per_day: float = 0.0  # 百分点/天
    # 风
    work_wind: Optional[WindProfile] = None
    survival_wind: Optional[WindProfile] = None
    terrain: str = "B"
    gust_override: Optional[float] = None
    free_turbulence: float = 0.07
    # 缆绳与要求
    cable: CableSpec = None
    requirements: Requirements = None
    # 膜材与拉点
    film_strength_n5cm: float = 0.0  # 经纬向较小者，N/5cm
    seam_efficiency: float = 0.7
    overpressure_kpa: Optional[float] = None   # None：自动取 k × 工作阵风动压
    pull_points: int = 0
    bridle_v_angle_deg: float = 30.0           # 前级绳拉成“V”形，V 两边之间的夹角；分叉半角 = 它的一半
    load_nonuniformity: float = 1.25
    pull_point_rating_kn: float = 0.0
    membrane_shapes: Optional[list] = None     # 回转椭球分段 [(赤道半径, 极半轴)]；None 时按 max_radius 的球/圆柱近似
    membrane_profile: Optional[tuple] = None   # 通用回转体母线 (radius_fn, x_min, x_max)，供非椭球飞艇(TCOM/NPL/GNVR)主曲率膜应力
    aero_at_q: Optional[Callable[[float, float], tuple]] = None  # 实时气动回调 (q_kpa, net_lift_kn) -> (drag_area, lift_area, aoa_deg)
    tether_stages: Optional[list] = None       # 系留绳组 [RopeStage]，从旋转连接器排到支绳1（不含主缆与拉点）
    mooring: Optional[MooringSpec] = None
    rope_strength_factor: float = 0.8          # 绳组接头效率 × 老化折减（同缆绳）
    pull_point_label: str = "系留拉点"
    extra_gas_volume_m3: float = 0.0           # 充氦气囊尾翼内部体积（m³），0 表示充空气/框架/理想抵消
    # Phase 2 高级结构与吊索参数（均为可选，默认保持与历史工况兼容）
    include_hydrostatic_head: bool = False     # True 时主膜应力直接计入顶部气体静水压头 Δρ·g·2R
    hull_length: float = 0.0                   # 飞艇总长（m），>0 时启用纵向弯矩起皱屈曲校核
    x_tether_ratio: float = 0.45               # 系留拉点纵向位置比 x/L
    tail_weight_kn: float = 0.0                # 尾翼自重（kN）
    nose_weight_kn: float = 0.0                # 头锥自重（kN）
    payload_weight_kn: float = 0.0             # 集中载荷自重（kN）
    bridle_fore_angle_deg: Optional[float] = None  # 前吊索与竖直向夹角 α_f（°），非空时启用前后非对称吊索校核
    bridle_aft_angle_deg: Optional[float] = None   # 后吊索与竖直向夹角 α_a（°）
    bridle_fore_legs: int = 1
    bridle_aft_legs: int = 1
    # Phase 3 热平衡与副气囊风机 P-Q 参数（均为可选）
    auto_superheat: bool = False               # True 时根据太阳辐射-对流-红外双节点热平衡自动估算昼夜过热/过冷
    film_alpha_solar: float = 0.22
    film_emissivity_ir: float = 0.85
    film_transmittance_solar: float = 0.0
    solar_irradiance_w_m2: float = 950.0
    surface_albedo: float = 0.20
    thermal_wind_m_s: float = 0.8              # 热平衡最不利微风风速（正午晴空微风为最大超温工况）
    night_supercool_k: float = 0.0             # 夜间辐射过冷度（≤ 0 K；自动热平衡时自动求解）
    fan_q_max_m3_h: Optional[float] = None     # 单台鼓风机零压最大风量 Q_max（m³/h）
    fan_p_max_kpa: Optional[float] = None      # 单台鼓风机零流最大静压 P_max（kPa）
    fan_count: int = 1                         # 并联工作风机台数
    valve_diameter_m: Optional[float] = None   # 单个排气阀有效通径；None = 只给所需值
    valve_count: int = 1
    # 天气与裂口
    humidity_pct: float = 0.0                  # 空气相对湿度，0 = 按干空气
    weather: Optional[object] = None           # weather_loads.WeatherInputs；None 时不计算
    yarns_per_cm: float = 0.0                  # 织物纱线密度，0 = 不评估裂口容限
    slit_limit_mm: float = 25.0                # 希望能容许的裂口长度
    # 首次预充氦气与 40L 高压气瓶配备参数
    pending_notes: Optional[list] = None       # 需人工确认的事项（如偏航稳定性），使总结论停留在“待完善”
    ground: Optional[object] = None            # ground_system.GroundInputs：地锚/绞车/供电与风资源，None 时不计算
    bottle_water_l: float = 40.0               # 单个高压气瓶水容积（国标 40 L）
    bottle_pressure_mpa: float = 14.0          # 满瓶充装表压（MPa，20 ℃ 标称）
    bottle_residual_mpa: float = 0.5           # 放气后留存残压（MPa，安全规范不得放空）
    fill_loss_pct: float = 5.0                 # 首次充气置换吹扫与管路工艺损耗余量（%）

    @property
    def bridle_half_angle_deg(self):
        return max(self.bridle_v_angle_deg, 0.0) / 2.0


def hull_aero_areas(volume, aoa_deg, cl_alpha, induced_k):
    """艇身随攻角的气动面积：返回 (升力面积 CL·V^(2/3), 诱导阻力面积 K·CL²·V^(2/3))。"""
    reference = volume ** (2.0 / 3.0)
    cl = cl_alpha * math.radians(aoa_deg)
    return cl * reference, induced_k * cl * cl * reference


def _clamp(value, low, high):
    return min(max(value, low), high)


def _gas_state(inp):
    """气体侧：副气囊、初始/末期升力、压力高度。升力取白天最高温（最不利）。

    囊体总容积不变，氦气质量不变：氦气体积随气压降低、温度升高而膨胀，挤出副气囊内的空气（经安全阀排出）；
    氦气收缩（下降、降温、逸出）时由风机向副气囊补气，保持内压和外形。副气囊空气量 = 总容积 − 氦气体积。
    若飞艇采用充氦尾翼（extra_gas_volume_m3 > 0），尾翼与主气囊氦气腔连通且始终保持满充，
    尾翼氦气的膨胀与收缩一并由主艇身副气囊吸收并纳入总质量守恒与压力高度计算。
    """
    volume = inp.volume
    v_tail = max(float(inp.extra_gas_volume_m3 or 0.0), 0.0)
    v_total = volume + v_tail
    tail_ratio = (v_tail / volume) if volume > 0 else 0.0
    z_abs = inp.altitude + inp.target_height
    t_hot = actual_temperature(z_abs, inp.altitude, inp.field_temp_c) + inp.temp_diff_c / 2.0
    r_fill = _clamp(inp.aux_ratio, 0.0, 0.95)
    leak = inp.surface_area * max(inp.leakage_rate, 0.0) * max(inp.stay_days, 0.0)
    t_fill = inp.field_temp_c if inp.fill_temp_c is None else inp.fill_temp_c
    hot_air = is_hot_air(inp.gas_type)
    night_sc = min(float(inp.night_supercool_k), 0.0) if not hot_air else 0.0
    x_min = fill_contraction_ratio(inp.field_temp_c, inp.temp_diff_c, inp.fill_temp_c, night_supercool_k=night_sc)
    leak_ratio = leak / volume if volume > 0 else 0.0
    expansion = gas_expansion_ratio(inp.altitude, inp.target_height, inp.field_temp_c, inp.temp_diff_c, inp.superheat_k,
                                    inp.fill_temp_c)
    fill_rec_raw = ((v_total / expansion - v_tail) / volume) if (volume > 0 and expansion > 0) else 1.0
    notes = []
    if leak > 0 and inp.purity_decay_per_day > 0 and inp.stay_days > 0:
        notes.append("氦气逃逸率与纯度衰减同时填写，二者叠加计入末期浮力损失，可能重复；"
                     "已按透氦率填了逃逸率时纯度衰减应填 0，有实测纯度记录时才填实测值")
    if inp.fill_end_target is not None:
        wanted = _clamp(inp.fill_end_target, 0.01, 1.0) + leak_ratio
        fill = _clamp(wanted, 0.01, 1.0)
        if wanted > 1.0 + 1e-9:
            notes.append(f"末期充盈度 {inp.fill_end_target:g} 加逸出 {leak_ratio:.3f} 超过满充，初始充盈度已限为 1，实际末期仅 {fill - leak_ratio:.3f}")
        if inp.fill_fraction is not None:
            notes.append("已按末期充盈度反推初始充盈度，忽略所填初始充盈度")
    elif inp.fill_fraction is None:
        # 默认：目标高度白天最热时氦气（含充氦尾翼膨胀）刚好充满总容积（最大浮力，且不超容）
        fill = _clamp(fill_rec_raw, 0.01, 1.0)
    else:
        fill = _clamp(inp.fill_fraction, 0.01, 1.0)
    r_free = 1.0 - fill
    v0 = volume * fill
    v0_total = v0 + v_tail
    # 氦气只会逸出，不会被排出：目标高度白天最热时总氦气体积超过（主囊+尾翼）容积即为设计不可行
    fill_target_raw = ((v0_total * expansion - v_tail) / volume) if volume > 0 else 0.0
    alarms = []
    if fill_target_raw > 1.0 + 1e-9:
        tail_msg = f"（含充氦尾翼 {v_tail:.1f} m³ 膨胀量）" if v_tail > 1e-6 else ""
        alarms.append(f"氦气充盈度大于 1：目标高度白天最热时主囊氦气体积将达主囊容积的 {fill_target_raw:.3f} 倍{tail_msg}，囊体无法容纳"
                      f"（主囊充盈度需 ≤ {max(fill_rec_raw, 0.0):.3f}，或降低目标高度、减小昼夜温差与日照过热）")

    def lift_kg(gas_volume_fill_total, purity):
        cell = gas_cell_lift(v_total, gas_volume_fill_total, purity / 100.0, inp.altitude, t_fill,
                             z_abs, t_hot, inp.superheat_k, inp.gas_type, field_temp_c=inp.field_temp_c)
        return cell["lift_kg"], cell

    lift_start, cell_start = lift_kg(v0_total, inp.purity)
    # 首个高温日超容排出的氦气不会再回来，之后只有逸出
    total_mass = cell_start["retained_mass"] + cell_start["vented_mass"]
    v_effective_total = v0_total * cell_start["retained_mass"] / total_mass if total_mass > 0 else 0.0
    purity_end = max(inp.purity - max(inp.purity_decay_per_day, 0.0) * max(inp.stay_days, 0.0), 0.0)
    lift_end, cell_end = lift_kg(max(v_effective_total - leak, 0.0), purity_end)
    governing = lift_end if inp.stay_days > 0 else lift_start
    cell_gov = cell_end if inp.stay_days > 0 else cell_start

    # 夜间辐射过冷浮力损失：T_gas < T_amb 时氦气体积收缩导致排开空气质量减小
    t_target_night_amb_k = actual_temperature(z_abs, inp.altitude, inp.field_temp_c) - inp.temp_diff_c / 2.0 + KELVIN
    p_gov = _clamp((purity_end if inp.stay_days > 0 else inp.purity) / 100.0, 1e-6, 1.0)
    mix_gov = p_gov * gas_molar_ratio(inp.gas_type) + 1.0 - p_gov
    if not hot_air and night_sc < 0.0 and t_target_night_amb_k > 0.0 and mix_gov > 0.0:
        night_sc_loss_kg = min(
            (cell_gov["retained_mass"] / mix_gov) * (-night_sc / t_target_night_amb_k),
            governing,
        )
    else:
        night_sc_loss_kg = 0.0
    # 湿空气比干空气轻，排开的空气质量减小；最大升力工况仍按干空气（偏大，用于强度）
    humidity_loss_kg = 0.0
    if not hot_air and mix_gov > 0.0:
        deficit = vapour_density_deficit(t_hot, inp.humidity_pct,
                                         calculate_actual_air_pressure(z_abs, inp.altitude, inp.field_temp_c))
        humidity_loss_kg = min(cell_gov["retained_mass"] / mix_gov * deficit, max(governing - night_sc_loss_kg, 0.0))
    governing_effective = max(governing - night_sc_loss_kg - humidity_loss_kg, 0.0)

    # 毛浮力逐项分解（kg）：场地总浮升力 + 各项变化 = 设计毛浮力。氦气浮力只取决于氦气质量，高度、气温只通过排气与过冷影响它
    sh_ref = inp.superheat_k if hot_air else 0.0
    field_total = calculate_buoyant_lift(volume, inp.altitude, inp.gas_type, inp.field_temp_c, sh_ref, inp.purity)
    unit_lift = field_total / volume if volume > 0 else 0.0
    temp_effect = calculate_temperature_effect(volume, inp.altitude, inp.gas_type, inp.field_temp_c, sh_ref, inp.purity)
    purity_fraction = _clamp(inp.purity / 100.0, 1e-6, 1.0)
    mixture = purity_fraction * gas_molar_ratio(inp.gas_type) + 1.0 - purity_fraction
    if hot_air:
        t_air_k = t_hot + KELVIN
        lift_factor = max((t_air_k + inp.superheat_k) / (t_air_k * mixture) - 1.0, 0.0) if t_air_k > 0 else 0.0
    else:
        lift_factor = max(1.0 / mixture - 1.0, 0.0)
    lift_filled_total = (cell_start["retained_mass"] + cell_start["vented_mass"]) * lift_factor
    main_frac0 = (v0 / v0_total) if v0_total > 0 else 1.0
    lift_filled_main = lift_filled_total * main_frac0
    lift_filled_tail = lift_filled_total - lift_filled_main
    lift_steps = [("fill", "未充满容积", fill * field_total - field_total),
                  ("fill_temp", "充装温度", lift_filled_main - fill * field_total)]
    if v_tail > 1e-6:
        lift_steps.append(("tail", "充氦尾翼浮力", lift_filled_tail))
    lift_steps.append(("vent", "高温膨胀排气", lift_start - lift_filled_total))
    if inp.stay_days > 0:
        lift_leak, _ = lift_kg(max(v_effective_total - leak, 0.0), inp.purity)
        lift_steps += [("leak", "氦气逸出", lift_leak - lift_start), ("purity", "纯度衰减", lift_end - lift_leak)]
    if night_sc_loss_kg > 1e-6:
        lift_steps.append(("supercool", "夜间辐射过冷", -night_sc_loss_kg))
    if humidity_loss_kg > 1e-6:
        lift_steps.append(("humidity", "空气湿度", -humidity_loss_kg))

    # 副气囊容积严格取用户输入的比例；滞空末期、夜间最冷时需容纳（主囊+尾翼）氦气收缩、排氦与逸出让出的体积
    r_cap = _clamp(r_fill, 0.0, 0.95) if volume > 0 else 0.0
    v_night_main = v_effective_total * x_min - v_tail - leak
    r_required = (1.0 - v_night_main / volume) if volume > 0 else 0.0
    if r_fill < r_free - 1e-9:
        alarms.append(f"副气囊比例 {r_fill:.3f} 必须大于（1 − 充盈度）= {r_free:.3f}：副气囊装不下充装时的空余体积"
                      "（请增大副气囊比例或提高充盈度）")
    if r_required > r_cap + 1e-9:
        notes.append(f"副气囊容积不足：滞空末期夜间需容纳主囊容积的 {r_required:.3f}，当前 {r_cap:.3f}，"
                     "囊体将失去饱满度，请增大副气囊比例或减少逸出")

    aux_area, aux_height = inp.aux_geometry(r_cap)

    # 各工况下主囊内氦气与副气囊空气的体积：充氦尾翼始终满充 v_tail，膨胀/收缩均反映在主囊内
    p_field = calculate_air_pressure(inp.altitude)
    p_target = calculate_actual_air_pressure(z_abs, inp.altitude, inp.field_temp_c)
    t_fill_k = t_fill + KELVIN
    t_target_cold_k = max(t_target_night_amb_k + night_sc, 1.0)
    v_left_total = max(v_effective_total - leak, 0.0)
    capacity = r_cap * volume

    def volume_state(key, label, helium_main):
        helium = _clamp(helium_main, 0.0, volume)
        return {"key": key, "label": label, "helium": helium, "air": volume - helium,
                "fill": helium / volume if volume > 0 else 0.0, "fits": volume - helium <= capacity + 1e-9}

    after = "（滞空末期）" if inp.stay_days > 0 else ""
    volume_states = [
        volume_state("fill", "充装（场地）", v0),
        volume_state("hot", "目标高度·白天最热", v0_total * expansion - v_tail),
        volume_state("cold", "目标高度·夜间最冷", v_effective_total * p_field / p_target * t_target_cold_k / t_fill_k - v_tail),
        volume_state("night", "地面·夜间最冷" + after, v_night_main),
    ]
    if inp.stay_days > 0:
        volume_states.append(volume_state("hot_end", "目标高度·白天最热（滞空末期）", v_left_total * expansion - v_tail))
    fill_target = min(max(fill_target_raw, 0.0), 1.0)
    air_ground = (1.0 - fill) * volume
    air_target = (1.0 - fill_target) * volume
    exchange = max(air_ground - air_target, 0.0)
    climb_time_min = inp.target_height / inp.climb_speed / 60.0 if inp.climb_speed > 0 and inp.target_height > 0 else 0.0
    fill_end = max((v_effective_total - v_tail - leak) / volume, 0.0) if volume > 0 else 0.0
    fill_target_end_raw = ((v_left_total * expansion - v_tail) / volume) if volume > 0 else 0.0
    tail_share_gov = min(v_tail / v_effective_total, 1.0) if (v_tail > 0 and v_effective_total > 0) else 0.0
    tail_lift_kg = governing_effective * tail_share_gov
    hull_lift_kg = governing_effective - tail_lift_kg
    # 强度工况的最大升力：放飞初期（无逸出、纯度未衰减），日照过热使气体膨胀、多排开空气
    lift_max = lift_start
    if not hot_air:
        t_air_k = t_hot + KELVIN
        lift_max = cell_start["retained_mass"] * max((t_air_k + inp.superheat_k) / (t_air_k * mixture) - 1.0, 0.0)
    lift_max = max(lift_max, lift_start, governing_effective)
    return {
        "lift_max_kg": lift_max,
        "fill_end": fill_end,
        "alarms": alarms,
        "fill_target_raw": fill_target_raw,
        "fill_target_end_raw": fill_target_end_raw,
        "fill_target_end": min(max(fill_target_end_raw, 0.0), 1.0),
        "fill_recommended": _clamp(fill_rec_raw, 0.01, 1.0) if expansion > 0 else 1.0,
        "aux_air_cold": max(r_required, 0.0) * volume,
        "aux_flow_m3_min": exchange / climb_time_min if climb_time_min > 0 else 0.0,
        "fill_target": fill_target,
        "aux_air_target": air_target,
        "aux_exchange": exchange,
        "t_target_hot_c": t_hot,
        "aux_ratio_fill": r_fill,
        "fill_fraction": fill,
        "warnings": notes,
        "aux_ratio_capacity": r_cap,
        "aux_volume": r_cap * volume,
        "aux_area": aux_area,
        "aux_height": aux_height,
        "aux_mass": aux_area * inp.aux_unit_weight,
        "initial_gas_volume": v0,
        "tail_gas_volume": v_tail,
        "total_initial_gas_volume": v0_total,
        "expansion_ratio": expansion,
        "leak_volume": leak,
        "purity_end": purity_end,
        "lift_start_kg": lift_start,
        "lift_end_kg": lift_end,
        "night_supercool_k": night_sc,
        "night_supercool_lift_loss_kg": night_sc_loss_kg,
        "humidity_lift_loss_kg": humidity_loss_kg,
        "hull_lift_governing_kg": hull_lift_kg,
        "tail_lift_kg": tail_lift_kg,
        "lift_governing_kg": governing_effective,
        "lift_steps": lift_steps,
        "volume_states": volume_states,
        "gas_volume_target": cell_gov["gas_volume"],
        "vented": cell_gov["vented"],
        "vented_mass_kg": cell_gov["vented_mass"],
        "pressure_height": calculate_pressure_height(inp.altitude, inp.field_temp_c, inp.temp_diff_c,
                                                     inp.superheat_k, r_free, fill_temp_c=inp.fill_temp_c,
                                                     extra_ratio=tail_ratio),
        "field_total_lift_kg": field_total,
        "unit_lift_kg_m3": unit_lift,
        "temp_effect_kg": temp_effect,
        "altitude_loss_kg": calculate_altitude_loss(volume, inp.altitude, inp.gas_type, inp.field_temp_c, sh_ref,
                                                    inp.purity),
    }


def membrane_stress(equatorial, polar, pressure, samples=721):
    """回转椭球内压下的薄膜应力合力（力/长度），薄膜理论。

    t 为参数角（赤道 t=0，极点 t=90°）：
      R2 = a²·√(cos²t/a² + sin²t/b²)          （平行圆方向的曲率半径，沿法线到轴线的距离）
      R1 = (a²sin²t + b²cos²t)^1.5 /(a·b)     （子午线方向的曲率半径）
      N_φ（子午向）= p·R2/2；  N_θ（环向）= N_φ·(2 − R2/R1)
    球体 a=b=R：N = pR/2；赤道环向 N_θ = (p·a/2)(2 − a²/b²)，a/b > √2（扁球）时为压应力。
    返回最大拉力合力、位置与最小环向合力。
    """
    a, b = float(equatorial), float(polar)
    if a <= 0 or b <= 0:
        return {"max": 0.0, "where": "赤道", "hoop_min": 0.0, "meridional": 0.0, "hoop": 0.0}
    best, where = -math.inf, 0.0
    hoop_min, hoop_equator, meridional_equator = math.inf, 0.0, 0.0
    for i in range(samples):
        t = 0.5 * math.pi * i / (samples - 1)
        sin_t, cos_t = math.sin(t), math.cos(t)
        r2 = a * a * math.sqrt(cos_t * cos_t / (a * a) + sin_t * sin_t / (b * b))
        r1 = (a * a * sin_t * sin_t + b * b * cos_t * cos_t) ** 1.5 / (a * b)
        n_phi = pressure * r2 / 2.0
        n_theta = n_phi * (2.0 - r2 / r1)
        if i == 0:
            hoop_equator, meridional_equator = n_theta, n_phi
        hoop_min = min(hoop_min, n_theta)
        for value in (n_phi, n_theta):
            if value > best:
                best, where = value, t
    if abs(a - b) < 1e-9 * a:
        place = "各处相等"
    else:
        place = "赤道" if where < 0.05 else ("极点" if where > 0.5 * math.pi - 0.05 else "中纬度")
    return {"max": best, "where": place, "hoop_min": hoop_min, "meridional": meridional_equator, "hoop": hoop_equator}


def revolution_membrane_stress(radius_fn, x_min, x_max, pressure, samples=241):
    """任意光滑回转体母线 r(x) 在均匀内压 p 下的薄膜应力（主曲率半径法）。

    R2 = r·√(1 + r'²)，1/R1 = -r'' / (1 + r'²)^(3/2)（凸面 r'' ≤ 0，圆柱段 r'' = 0 → R2/R1 = 0）。
    N_φ = p·R2/2，N_θ = N_φ·(2 - R2/R1)。
    """
    length = float(x_max) - float(x_min)
    if length <= 1e-9 or pressure <= 0.0:
        return {"max": 0.0, "where": "最大截面", "hoop_min": 0.0}
    margin = 0.02 * length
    xa, xb = x_min + margin, x_max - margin
    h = max(length * 2e-3, 1e-4)
    best = 0.0
    hoop_min = math.inf
    best_x = 0.5 * (xa + xb)
    for i in range(samples):
        x = xa + (xb - xa) * i / (samples - 1)
        r = radius_fn(x)
        if r <= 1e-9:
            continue
        rm = radius_fn(max(x_min, x - h))
        rp = radius_fn(min(x_max, x + h))
        dx1 = x - max(x_min, x - h)
        dx2 = min(x_max, x + h) - x
        if dx1 <= 1e-9 or dx2 <= 1e-9:
            continue
        dr = (rp - rm) / (dx1 + dx2)
        d2r = 2.0 * ((rp - r) / dx2 - (r - rm) / dx1) / (dx1 + dx2)
        # 仅在曲率连续区计入二阶导，防止分段拼接处奇异跳变
        inv_r1 = max(-d2r, 0.0) / ((1.0 + dr * dr) ** 1.5)
        r2 = r * math.sqrt(1.0 + dr * dr)
        ratio = min(r2 * inv_r1, 2.5)
        n_phi = pressure * r2 / 2.0
        n_theta = n_phi * (2.0 - ratio)
        hoop_min = min(hoop_min, n_theta)
        local_max = max(n_phi, n_theta)
        if local_max > best:
            best = local_max
            best_x = x
    if hoop_min is math.inf:
        hoop_min = 0.0
    rel = (best_x - x_min) / length
    where = "前部" if rel < 0.35 else ("后部" if rel > 0.65 else "中部最大截面")
    return {"max": best, "where": where, "hoop_min": hoop_min}


def _film_stress_kn_per_m(inp, overpressure_kpa):
    """膜应力（kN/m）：非椭球回转母线按主曲率数值求解；椭球分段取薄膜理论最大值；否则球体 Δp·R/2、艇身 Δp·r。"""
    if inp.membrane_profile is not None:
        r_fn, x_min, x_max = inp.membrane_profile
        return revolution_membrane_stress(r_fn, x_min, x_max, overpressure_kpa)["max"]
    if inp.membrane_shapes:
        return max(membrane_stress(a, b, overpressure_kpa)["max"] for a, b in inp.membrane_shapes)
    if inp.shape == "sphere":
        return overpressure_kpa * inp.max_radius / 2.0
    return overpressure_kpa * inp.max_radius


def hydrostatic_pressure_head_kpa(inp):
    """浮空器内部轻质气体自底至顶的静水压头 Δp_head = (ρ_air - ρ_gas)·g·(2R) / 1000（kPa）。"""
    z_abs = inp.altitude + inp.target_height
    t_cold = inp.field_temp_c - inp.temp_diff_c / 2.0
    t_alt = actual_temperature(z_abs, inp.altitude, t_cold)
    superheat = inp.superheat_k if is_hot_air(inp.gas_type) else 0.0
    unit_lift_kg_m3 = calculate_buoyant_lift(1.0, z_abs, inp.gas_type, t_alt, superheat, inp.purity)
    return max(unit_lift_kg_m3, 0.0) * kg_to_kn(1.0) * (2.0 * max(inp.max_radius, 0.0))


def fore_aft_bridle_loads(total_tension_kn, tether_angle_deg, fore_angle_deg, aft_angle_deg,
                          fore_legs=1, aft_legs=1, nonuniformity=1.25):
    """飞艇前后非对称吊索（Bridle）静力平衡分解。

    参数：
        total_tension_kn: 汇合点主系留缆拉力 T（kN）
        tether_angle_deg: 汇合点主缆与水平面夹角 γ（°，90° 表示无风竖直，风大时减小）
        fore_angle_deg: 前吊索与竖直向夹角 α_f（°，向艇头偏斜）
        aft_angle_deg: 后吊索与竖直向夹角 α_a（°，向艇尾偏斜）
    力学原理：
        无风时前后吊索按 sin(α_a):sin(α_f) 分配；随风速增大 γ 减小，后吊索受力递增、前吊索卸载；
        当 γ ≤ 90° - α_a 时前吊索彻底松弛（T_fore = 0），后吊索独自承担全部主缆拉力 T。
    """
    t = max(float(total_tension_kn), 0.0)
    gamma = math.radians(_clamp(float(tether_angle_deg), 1.0, 90.0))
    af = math.radians(_clamp(float(fore_angle_deg), 1.0, 80.0))
    aa = math.radians(_clamp(float(aft_angle_deg), 1.0, 80.0))
    denom = math.sin(af + aa)
    n_f = max(int(fore_legs), 1)
    n_a = max(int(aft_legs), 1)
    k = max(float(nonuniformity), 1.0)

    if denom <= 1e-9 or t <= 1e-12:
        return {
            "fore_total_kn": 0.0, "aft_total_kn": 0.0,
            "fore_leg_kn": 0.0, "aft_leg_kn": 0.0,
            "fore_slack": True, "aft_slack": True,
            "max_leg_kn": 0.0, "asymmetry_ratio": 1.0,
        }

    # 平衡方程：-Tf*sin(af) + Ta*sin(aa) = T*cos(gamma); Tf*cos(af) + Ta*cos(aa) = T*sin(gamma)
    tf_raw = -t * math.cos(gamma + aa) / denom
    ta_raw = t * math.cos(gamma - af) / denom
    fore_slack = tf_raw <= 1e-12
    aft_slack = ta_raw <= 1e-12
    if fore_slack and not aft_slack:
        tf, ta = 0.0, t
    elif aft_slack and not fore_slack:
        tf, ta = t, 0.0
    else:
        tf, ta = max(tf_raw, 0.0), max(ta_raw, 0.0)

    fore_leg = (tf / n_f) * (k if n_f > 1 else 1.0)
    aft_leg = (ta / n_a) * (k if n_a > 1 else 1.0)
    max_leg = max(fore_leg, aft_leg)
    sym_ref = t / (n_f + n_a)
    asym = (max_leg / sym_ref) if sym_ref > 1e-12 else 1.0
    return {
        "fore_total_kn": tf,
        "aft_total_kn": ta,
        "fore_leg_kn": fore_leg,
        "aft_leg_kn": aft_leg,
        "fore_slack": fore_slack,
        "aft_slack": aft_slack,
        "max_leg_kn": max_leg,
        "asymmetry_ratio": asym,
    }


def _evaluate_case(inp, static_net_kn, wind, req_sf, working, segments=400, compute_deficit=True,
                   auto_overpressure_kpa=None, fixed_length=None, tail_lift_kn=0.0, max_extra_kn=0.0):
    """单一风工况评估。wind：WindField；working 决定判据。

    工作风按偏离量判：离地角、漂移范围、俯仰角；生存风按后果判：拖地或被压到地面即不合格，
    另可限制漂移范围和最低高度。强度在两个工况都校核。

    fixed_length 给定时（生存风）：缆绳长度不变，浮空器被风压低到缆长刚好够到的高度，
    此后的风压、阵风、拉力都按该平衡高度计算；缆长够用时仍取目标高度。
    max_extra_kn 为最大升力超出 static_net_kn 的部分：拉力与强度取两端较大者，能否悬空按最小升力判定。
    """
    h = inp.target_height
    cable = inp.cable
    req = inp.requirements
    w_kn_m = kg_to_kn(cable.unit_weight_kg_m)
    cd_cable = effective_cable_cd(cable)

    def aero_areas(q_body, extra_lift=0.0):
        if inp.aero_at_q is not None:
            return inp.aero_at_q(q_body, static_net_kn + extra_lift)
        return inp.drag_area, inp.lift_area, None

    def solve(pressure_at, scale, extra_lift=0.0, height=None, n=segments):
        hh = h if height is None else height
        q_body = pressure_at(hh) * scale
        d_area, l_area, _ = aero_areas(q_body, extra_lift)
        return solve_tether_equilibrium(
            static_net_kn + extra_lift + l_area * q_body, d_area * q_body,
            lambda z: pressure_at(z), cable.diameter_m, w_kn_m, hh, cd_cable, n)

    blown_down = False
    if fixed_length is not None and static_net_kn > 0:
        limit = fixed_length * 1.005   # 粗分段与正式求解的长度差

        def length_needed(height):
            r = solve(wind.pressure, 1.0, 0.0, height, 120)
            return r["cable_length"] if r["flyable"] else math.inf

        if length_needed(h) > limit:
            blown_down = True
            lo, hi = 0.5, h
            if length_needed(lo) > limit:
                h = lo
            else:
                for _ in range(18):   # h/2^18，100 m 时约 0.4 mm
                    mid = 0.5 * (lo + hi)
                    lo, hi = (mid, hi) if length_needed(mid) <= limit else (lo, mid)
                h = lo
    q_t = wind.pressure(h)
    beta_t = wind.gust(h)
    d_area_t, l_area_t, trim_aoa_t = aero_areas(q_t)

    mean = solve(wind.pressure, 1.0)
    peak = solve(wind.peak_pressure, 1.0)
    strong, strong_extra = peak, 0.0
    if max_extra_kn > 0:
        high = solve(wind.peak_pressure, 1.0, max_extra_kn)
        if max(high["tension"], high["anchor_tension"]) > max(peak["tension"], peak["anchor_tension"]):
            strong, strong_extra = high, max_extra_kn

    def lift_deficit():
        hi = max(1.0, abs(static_net_kn))
        while not solve(wind.pressure, 1.0, hi)["flyable"]:
            hi *= 2
            if hi > 1e6:
                return None
        lo = 0.0
        for _ in range(40):
            mid = 0.5 * (lo + hi)
            lo, hi = (lo, mid) if solve(wind.pressure, 1.0, mid)["flyable"] else (mid, hi)
        return hi

    failures, warnings = [], []
    trimmed = getattr(inp.aero_at_q, "trimmed", None)
    if trimmed is not None and not all(trimmed(q_t, static_net_kn + extra) for extra in (0.0, max_extra_kn)):
        failures.append(f"俯仰无法稳定配平：尾翼失速角内没有稳定平衡点（按 {trim_aoa_t:+.0f}° 估算载荷），"
                        "需调整系留拉点位置或增大尾翼")
    deficit = None
    if not working and blown_down and h <= 1.0:
        failures.append("浮空器被风压到地面")
    elif not mean["flyable"]:
        deficit = lift_deficit() if compute_deficit else None
        hint = f"，需增加净浮力约 {kn_to_kg(deficit):.0f} kgf" if deficit is not None else ""
        overweight = static_net_kn + l_area_t * q_t <= 0
        text = ("超重：净浮力为负" if overweight else "缆绳底部拖地：浮力不足以将缆绳悬空至目标高度") + hint
        failures.append(text)
    else:
        angle = mean["angle_deg"]
        if working and req.min_angle_deg > 0 and angle < req.min_angle_deg:
            failures.append(f"锚点夹角 {angle:.1f}° 小于要求的 {req.min_angle_deg:g}°（缆绳偏角 {90.0 - angle:.1f}°）")
        elif angle < BOTTOM_ANGLE_WARNING_DEG:
            warnings.append(f"缆绳底部悬链角仅 {angle:.1f}°，近乎贴地，阵风或浮力波动时有拖地风险")
        if not peak["flyable"]:
            failures.append("阵风下缆绳底部拖地")
        if blown_down and h < inp.target_height * (1.0 - BLOWDOWN_WARNING_RATIO):
            warnings.append(f"缆长固定为 {fixed_length:.0f} m，浮空器被压低到 {h:.0f} m（目标 {inp.target_height:.0f} m），"
                            f"向下风漂移 {mean['drift']:.0f} m")

    reach = None
    if mean["flyable"]:
        half_extent = inp.hull_length / 2.0 if inp.shape == "airship" and inp.hull_length > 0 else inp.max_radius
        reach = mean["drift"] + half_extent
        if req.max_drift_m > 0 and reach > req.max_drift_m:
            failures.append(f"下风向占用范围 {reach:.0f} m 超过允许漂移半径 {req.max_drift_m:g} m")
    if not working and req.survival_min_height_m > 0 and h < req.survival_min_height_m:
        failures.append(f"生存风下浮空器高度 {h:.1f} m 低于要求的最低高度 {req.survival_min_height_m:g} m")
    # 载荷俯仰角在整个使用风速范围内都要满足：配平角随风速单调变化，查静风与工作风两端
    pitch, pitch_wind = None, None
    if working and inp.shape == "airship" and req.max_pitch_deg > 0 and trim_aoa_t is not None:
        pitch, pitch_wind = trim_aoa_t, "工作风"
        calm = aero_areas(min(CALM_PRESSURE_KPA, q_t))[2]
        if abs(calm) > abs(pitch):
            pitch, pitch_wind = calm, "静风"
        if abs(pitch) > req.max_pitch_deg:
            failures.append(f"{pitch_wind}配平俯仰角 {pitch:+.1f}° 超过载荷允许的 ±{req.max_pitch_deg:g}°")

    if working and trimmed is not None and trim_aoa_t is not None and trim_aoa_t < -2.0:
        warnings.append(f"配平攻角为 {trim_aoa_t:.1f}°（低头），气动力向下压，建议后移系留拉点")

    top_peak = strong["tension"]
    anchor_peak = strong["anchor_tension"]
    # 气动升力向下时（低头配平）阵风反而减小拉力，此时静风下的最大净浮力控制
    calm_tension = max(static_net_kn + max_extra_kn, 0.0)
    rope_force = max(top_peak, calm_tension)
    peak_tension = max(top_peak, anchor_peak, calm_tension)
    # 缆绳地面端载荷 (水平, 竖直向上)，供地锚与绞车选型；拖地无法求解时按顶端拉力全部作水平力
    if strong["flyable"]:
        phi = math.radians(strong["angle_deg"])
        anchor_load = (anchor_peak * math.cos(phi), anchor_peak * math.sin(phi))
    else:
        anchor_load = (top_peak, max(static_net_kn + strong_extra + l_area_t * beta_t * q_t, 0.0))
    cable_strength = cable.breaking_force_kn * cable.strength_factor
    cable_sf = cable_strength / peak_tension if cable_strength > 0 and peak_tension > 0 else None
    if cable_sf is not None and cable_sf < req_sf:
        failures.append(f"主系留缆安全系数 {cable_sf:.2f} 小于要求 {req_sf:g}")

    # 膜材与超压：运行超压 ≥ k × 阵风动压，否则迎风面凹陷；同时计算囊体顶部气体静水压头 Δρ·g·2R
    q_peak_body = beta_t * q_t
    p_required = req.overpressure_k * q_peak_body
    p_operating = inp.overpressure_kpa if inp.overpressure_kpa is not None else (
        p_required if working else auto_overpressure_kpa)
    head_kpa = hydrostatic_pressure_head_kpa(inp)
    film = {
        "required_kpa": p_required, "operating_kpa": p_operating,
        "hydrostatic_head_kpa": head_kpa,
        "top_overpressure_kpa": (p_operating + head_kpa) if p_operating is not None else None,
        "stress": None, "top_stress": None, "sf": None, "top_sf": None, "strength": None,
    }
    if p_operating is not None and p_operating + 1e-12 < p_required:
        (failures if working else warnings).append(
            f"运行超压 {p_operating * 1000:.0f} Pa 小于所需 {p_required * 1000:.0f} Pa，迎风面有凹陷风险")
    if p_operating is not None:
        p_top = p_operating + head_kpa
        base_stress = _film_stress_kn_per_m(inp, p_operating)
        top_stress = _film_stress_kn_per_m(inp, p_top)
        film["top_stress"] = top_stress
        film["stress"] = top_stress if inp.include_hydrostatic_head else base_stress
        if inp.membrane_shapes:
            hoops = [membrane_stress(a, b, p_operating)["hoop_min"] for a, b in inp.membrane_shapes]
            if min(hoops) < -1e-12:
                warnings.append("赤道环向为压应力（外形过扁，a/b > √2），膜面易起皱，建议提高高径比")
        if inp.film_strength_n5cm > 0:
            film["strength"] = inp.film_strength_n5cm * FILM_N_PER_5CM_TO_KN_PER_M * inp.seam_efficiency
            film["sf"] = film["strength"] / film["stress"] if film["stress"] > 0 else None
            film["top_sf"] = film["strength"] / top_stress if top_stress > 0 else None
            req_film = req_sf_film(req, working)
            if film["sf"] is not None and film["sf"] < req_film:
                failures.append(f"膜材安全系数 {film['sf']:.2f} 小于要求 {req_film:g}")
            elif not inp.include_hydrostatic_head and film["top_sf"] is not None and film["top_sf"] < req_film:
                warnings.append(
                    f"计入顶部气体静水压头 +{head_kpa * 1000:.0f} Pa 后，囊顶膜材安全系数降至 {film['top_sf']:.2f}（要求 {req_film:g}）"
                )

    # 飞艇纵向弯矩与起皱屈曲校核
    bending = None
    if inp.shape == "airship" and inp.hull_length > 0 and p_operating is not None:
        from aerostat_tail import hull_bending_moment_analysis
        bending = hull_bending_moment_analysis(
            inp.hull_length, inp.max_radius, p_operating, static_net_kn + strong_extra, top_peak,
            aero_lift_kn=l_area_t * q_peak_body, x_tether_ratio=inp.x_tether_ratio,
            payload_weight_kn=inp.payload_weight_kn, tail_weight_kn=inp.tail_weight_kn,
            nose_weight_kn=inp.nose_weight_kn, tail_lift_kn=tail_lift_kn,
        )
        w_sf = bending["wrinkle_sf"]
        if w_sf is not None:
            if w_sf < 1.0:
                (failures if working else warnings).append(
                    f"囊体纵向弯矩 {bending['m_max_knm']:.1f} kN·m 超过起皱起始弯矩 {bending['m_crit_knm']:.1f} kN·m"
                    f"（起皱安全系数 {w_sf:.2f} < 1.0，完全折弯弯矩约 {2 * bending['m_crit_knm']:.1f} kN·m），需提高内压或减小长径比"
                )
            elif working and w_sf < 1.5:
                warnings.append(
                    f"囊体纵向起皱安全系数偏低（{w_sf:.2f} < 1.5，最大弯矩 {bending['m_max_knm']:.1f} kN·m），建议提高工作超压"
                )

    # 前后非对称吊索分配（可选）
    bridle_asym = None
    if inp.bridle_fore_angle_deg is not None and inp.bridle_aft_angle_deg is not None:
        top_angle = strong.get("top_angle_deg")
        if top_angle is None:
            v_top = max(static_net_kn + l_area_t * q_peak_body, 0.0)
            h_top = max(d_area_t * q_peak_body, 0.0)
            top_angle = math.degrees(math.atan2(v_top, h_top)) if (v_top + h_top) > 1e-9 else 90.0
        bridle_asym = fore_aft_bridle_loads(
            top_peak, top_angle, inp.bridle_fore_angle_deg, inp.bridle_aft_angle_deg,
            inp.bridle_fore_legs, inp.bridle_aft_legs, inp.load_nonuniformity,
        )
        if bridle_asym["fore_slack"]:
            warnings.append(
                f"强风下前吊索松弛卸载，后吊索承担全部主缆拉力 {bridle_asym['aft_total_kn']:.2f} kN"
                f"（非对称倍率 {bridle_asym['asymmetry_ratio']:.2f}×）"
            )

    pull = {"load": None, "sf": None}
    stages = list(inp.tether_stages or [])
    if inp.pull_points > 0:
        stages.append(RopeStage("PullPoint", inp.pull_point_label, inp.pull_points, inp.pull_point_rating_kn, True))
    rope_rows, rope_failures = staged_rope_loads(
        rope_force, stages, inp.bridle_half_angle_deg, inp.load_nonuniformity, inp.rope_strength_factor,
        req_sf, req_sf_film(req, working))
    failures += rope_failures
    pull_rows = [r for r in rope_rows if r["is_pull"]]
    if pull_rows:
        pull = {"load": pull_rows[-1]["load"], "sf": pull_rows[-1]["sf"]}

    if working and wind.profile.mode == MODE_REF10:
        zg = gradient_height(inp.terrain)
        if zg is not None and h > zg + 1e-6 and abs(getattr(wind.profile, "upper_shear", 0.0)) < 1e-9:
            warnings.append(
                f"目标高度 {h:.0f} m 超过梯度风高度 {zg:.0f} m，GB 50009 在 {zg:.0f} m 以上取恒定平均风速（未计高空风切变，可能偏乐观）；"
                "建议填写“高空风切变率”或改用目标高度设计风速/自定义风廓线表"
            )

    return {
        "wind": {"speed_target": wind.profile.speed(h), "speed_10": wind.profile.speed(10.0),
                 "pressure_target_kpa": q_t, "gust_target": beta_t},
        "mean": mean,
        "peak": peak,
        "height": h,
        "blown_down": blown_down,
        "reach_m": reach,
        "pitch_deg": pitch,
        "pitch_wind": pitch_wind,
        "trim_aoa_deg": trim_aoa_t,
        "body_drag": d_area_t * q_t,
        "aero_lift": l_area_t * q_t,
        "peak_tension": peak_tension,
        "cable_sf": cable_sf,
        "cable_cd_eff": cd_cable,
        "film": film,
        "bending": bending,
        "bridle_asym": bridle_asym,
        "pull": pull,
        "ropes": rope_rows,
        "lift_deficit": deficit,
        "anchor_load": anchor_load,
        "failures": failures,
        "warnings": warnings,
        "ok": not failures,
    }


def req_sf_film(req, working):
    return req.film_sf if working else req.survival_sf


def staged_rope_loads(force_kn, stages, half_angle_deg, nonuniformity, strength_factor, req_rope, req_pull,
                      parent_count=1, prefix_text=""):
    """逐级分叉的绳组载荷与安全系数。

    force_kn 为上一级（parent_count 条受力肢）中受力最大一肢的拉力；本级有效受力肢数 eff_n = count × legs_per_rope
    （直绳/拉点 legs_per_rope = 1；穿过鸡心环对折成 V 形的连续支绳 legs_per_rope = 2，1 根绳有 2 条受力肢与 2 个端头）。
    当 eff_n > 上级受力肢数时发生分叉，分出的各肢与上级成“V”形半角 θ：单肢 = 上级单肢 × 上级肢数 ÷ (eff_n · cosθ)。
    载荷不均系数 K 只乘一次（不逐级累乘），且只用于发生分叉后的各级；返回 (逐级结果列表, 不合格文字列表)。
    """
    cos_b = math.cos(math.radians(_clamp(half_angle_deg, 0.0, 80.0)))
    k = max(nonuniformity, 1.0)
    base_legs = max(int(parent_count), 1)
    per, n_parent = force_kn, base_legs
    rows, failures = [], []
    for stage in stages or []:
        n = int(stage.count)
        if n <= 0:
            continue
        legs = max(int(stage.legs_per_rope), 1)
        eff_n = n * legs
        split = eff_n > n_parent
        per = per * n_parent / eff_n / (cos_b if split else 1.0)
        n_parent = eff_n
        load = per * (k if eff_n > base_legs else 1.0)
        required = req_pull if stage.is_pull else req_rope
        strength = stage.breaking_kn * (1.0 if stage.is_pull else strength_factor)
        sf = strength / load if strength > 0 and load > 0 else None
        rows.append({"key": stage.key, "label": stage.label, "count": n, "legs": eff_n, "load": load, "sf": sf,
                     "required": required, "is_pull": stage.is_pull, "breaking": stage.breaking_kn})
        if sf is not None and sf < required:
            failures.append(f"{prefix_text}{stage.label}安全系数 {sf:.2f} 小于要求 {required:g}")
    return rows, failures


def _solve_linear(matrix, rhs):
    """小型线性方程组（高斯消元，部分主元）；奇异返回 None。"""
    n = len(rhs)
    a = [list(row) + [rhs[i]] for i, row in enumerate(matrix)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[pivot][col]) < 1e-12:
            return None
        a[col], a[pivot] = a[pivot], a[col]
        for r in range(n):
            if r != col:
                f = a[r][col] / a[col][col]
                for c in range(col, n + 1):
                    a[r][c] -= f * a[col][c]
    return [a[i][n] / a[i][i] for i in range(n)]


def _tension_only(directions, force, iterations=60):
    """只受拉绳系的平衡：Σ Tᵢ·uᵢ + F = 0，Tᵢ = max(0, −uᵢ·δ)（各绳刚度相同、小位移）。

    势能 ½Σmax(0, −uᵢ·δ)² − F·δ 为凸函数，按活动集牛顿迭代；松弛（受压）的绳自动退出。
    返回张力列表，无解（绳系无法平衡该外力）返回 None。
    """
    dim = len(force)
    scale = math.sqrt(sum(f * f for f in force)) or 1.0
    active = [True] * len(directions)
    tensions = None
    for _ in range(iterations):
        matrix = [[sum(u[i] * u[j] for u, on in zip(directions, active) if on) for j in range(dim)] for i in range(dim)]
        delta = _solve_linear(matrix, list(force))
        if delta is None:
            return None
        tensions = [-sum(u[i] * delta[i] for i in range(dim)) for u in directions]
        new_active = [t > 1e-12 * scale for t in tensions]
        if new_active == active:
            break
        if not any(new_active):
            return None
        active = new_active
    else:
        return None
    tensions = [max(t, 0.0) for t in tensions]
    residual = [force[i] + sum(t * u[i] for t, u in zip(tensions, directions)) for i in range(dim)]
    if math.sqrt(sum(r * r for r in residual)) > 1e-6 * scale:
        return None
    return tensions


def anchor_line_tensions(drag_kn, lift_kn, count, elevation_deg, wind_dir_deg=0.0):
    """球体 N 根锚泊主绳沿圆周均布、与地面夹角 γ，受水平风阻 D（沿 +x）与向上净升力 L。

    迎风侧绳张紧、背风侧松弛退出受力。若 D > L·cotγ（风把球体压向地面，绳系无法单独平衡），
    按“地面接触”处理：竖向由地面支承，迎风绳只平衡水平风阻。返回 (各绳张力, 是否地面接触)。
    """
    gamma = math.radians(_clamp(elevation_deg, 5.0, 85.0))
    c, s = math.cos(gamma), math.sin(gamma)
    azimuths = [math.radians(wind_dir_deg) + 2.0 * math.pi * i / count for i in range(count)]
    dirs3 = [(c * math.cos(a), c * math.sin(a), -s) for a in azimuths]
    tensions = _tension_only(dirs3, (drag_kn, 0.0, max(lift_kn, 0.0))) if lift_kn > 0 else None
    if tensions is not None:
        return tensions, False
    dirs2 = [(c * math.cos(a), c * math.sin(a)) for a in azimuths]
    tensions = _tension_only(dirs2, (drag_kn, 0.0))
    return (tensions or [0.0] * count), True


def ground_full_lift_kg(inp):
    """锚泊浮力：地面满充（主气囊 + 充氦尾翼占满全部容积）、夜间最低气温（空气密度最大）时的毛浮力，kg。"""
    t_cold = inp.field_temp_c - inp.temp_diff_c / 2.0
    superheat = inp.superheat_k if is_hot_air(inp.gas_type) else 0.0
    total_vol = inp.volume + max(float(inp.extra_gas_volume_m3 or 0.0), 0.0)
    return calculate_buoyant_lift(total_vol, inp.altitude, inp.gas_type, t_cold, superheat, inp.purity)


def evaluate_mooring(inp, mass_total_kg):
    """锚泊工况校核（风压取阵风峰值；要求取生存安全系数）。"""
    spec = inp.mooring
    req = inp.requirements
    t_cold = inp.field_temp_c - inp.temp_diff_c / 2.0
    field = WindField(spec.wind, inp.altitude, t_cold, inp.terrain, inp.gust_override, inp.free_turbulence)
    z = max(spec.height, 1.0)
    q = field.pressure(z)
    beta = field.gust(z)
    q_peak = q * beta
    gross_kg = ground_full_lift_kg(inp)
    net_lift = kg_to_kn(gross_kg - mass_total_kg)
    moored = getattr(inp.aero_at_q, "moored", None)
    if spec.mode == "nose" and moored is not None:
        m_drag_area, m_lift_area, _ = moored()
    elif inp.aero_at_q is not None:
        m_drag_area, m_lift_area, _ = inp.aero_at_q(q_peak, max(net_lift, 0.0))
    else:
        m_drag_area, m_lift_area = inp.drag_area, inp.lift_area
    drag = m_drag_area * q_peak
    aero = m_lift_area * q_peak
    stages = list(spec.stages or [])
    failures, warnings = [], []
    result = {"speed_10": spec.wind.speed(10.0), "speed": spec.wind.speed(z), "height": z, "pressure_kpa": q,
              "gust": beta, "gross_lift_kg": gross_kg, "net_lift": net_lift, "drag": drag, "aero_lift": aero,
              "mode": spec.mode, "rope_angle_deg": spec.rope_angle_deg, "main_tension": None, "resultant": None,
              "direction_deg": None, "contact": False, "taut": None, "main_count": 0, "tensions": [],
              "stages": [], "pull": {"load": None, "sf": None}}
    if net_lift <= 0:
        warnings.append("地面满充净浮力 ≤ 0，锚泊时囊体不上浮，锚泊绳不受浮力拉力（仅按风阻校核）")
    vertical = max(net_lift, 0.0) + aero

    if spec.mode == "sphere":
        main = stages[0] if stages else None
        count = int(main.count) if main is not None else 0
        if count < 3:
            failures.append("锚泊主绳数量少于 3 根，无法稳定锚泊球体")
            result.update(failures=failures, warnings=warnings, ok=False)
            return result
        sector = 360.0 / count
        worst = (-1.0, None, None, False)
        points = max(int(spec.directions), 2)
        for i in range(points + 1):
            direction = sector * i / points
            tensions, contact = anchor_line_tensions(drag, vertical, count, spec.rope_angle_deg, direction)
            top = max(tensions)
            if top > worst[0]:
                worst = (top, direction, tensions, contact)
        top, direction, tensions, contact = worst
        result.update(main_tension=top, direction_deg=direction, contact=contact, main_count=count,
                      tensions=list(tensions),
                      taut=sum(1 for t in tensions if t > 1e-6 * max(top, 1e-9)))
        if contact:
            warnings.append(f"锚泊风下风阻 {kn_to_kg(drag):.0f} kgf 超过 净浮力×cot{spec.rope_angle_deg:g}°，"
                            "球体被压向地面，竖向由地面支承，迎风锚泊绳承担全部水平风阻；应设地面防磨垫")
        rows, fails = staged_rope_loads(top, stages, inp.bridle_half_angle_deg, inp.load_nonuniformity,
                                        inp.rope_strength_factor, req.survival_sf, req.survival_sf,
                                        parent_count=count, prefix_text="锚泊工况：")
    else:
        # 飞艇头锥迎风锚泊于锚泊塔：头锥仅承受水平风阻载荷；向上的满充净浮力与气动升力由腹下锚泊绳抵消
        result.update(resultant=drag, main_tension=drag, vertical_tie_down=vertical)
        rows, fails = staged_rope_loads(drag, stages, inp.bridle_half_angle_deg, inp.load_nonuniformity,
                                        inp.rope_strength_factor, req.survival_sf, req.survival_sf,
                                        parent_count=1, prefix_text="锚泊工况：")
    failures += fails
    result["stages"] = rows
    pull_rows = [r for r in rows if r["is_pull"]]
    if pull_rows:
        result["pull"] = {"load": pull_rows[-1]["load"], "sf": pull_rows[-1]["sf"]}
    result.update(failures=failures, warnings=warnings, ok=not failures)
    return result


def find_max_wind_scale(evaluate, scale_high, iterations=16):
    """二分搜索满足全部校核的最大风速缩放倍数；evaluate(scale) 返回含 'ok' 的结果。"""
    low = 1e-4
    if not evaluate(low)["ok"]:
        return 0.0
    if evaluate(scale_high)["ok"]:
        return scale_high
    lo, hi = low, scale_high
    for _ in range(iterations):
        mid = 0.5 * (lo + hi)
        if evaluate(mid)["ok"]:
            lo = mid
        else:
            hi = mid
    return lo


def sensitivity_speeds(result, points=13, cap=61.2):
    """敏感性分析的离地 10 m 风速序列：从 0 到工作风与最大允许风速两者的合适上界，取整到 5 m/s。"""
    work_v10 = result["work"]["wind"]["speed_10"]
    max_v10 = result["max_wind"]["speed_10"] if result["max_wind"]["scale"] > 0 else 0.0
    top = max(1.6 * work_v10, 1.25 * max_v10, 5.0)
    top = min(math.ceil(top / 5.0) * 5.0, max(cap, work_v10))
    return [top * i / (points - 1) for i in range(points)]


def wind_sweep(inp, result, speeds_10):
    """工作风按离地 10 m 风速逐点缩放后的关键响应（敏感性分析）；result 为 analyze(inp) 的返回值。

    每个点返回 dict：speed_10、speed_target、flyable、angle_deg、tension、anchor_tension、peak_tension、drift、
    net_buoyancy（kgf，扣缆绳；拖地时为 None）、cable_sf、film_sf、ok。
    """
    work_field = WindField(inp.work_wind, inp.altitude, inp.field_temp_c - inp.temp_diff_c / 2.0, inp.terrain,
                           inp.gust_override, inp.free_turbulence)
    base_10 = work_field.profile.speed(10.0)
    base_target = work_field.profile.speed(inp.target_height)
    reference = base_10 if base_10 > 1e-9 else base_target
    rows = []
    for speed in speeds_10:
        scale = max(speed, 1e-4) / reference if reference > 1e-9 else 1.0
        case = _evaluate_case(inp, result["static_net_kn"], work_field.scaled(scale), inp.requirements.cable_sf, True,
                              160, False, max_extra_kn=result.get("max_extra_kn", 0.0))
        mean = case["mean"]
        rows.append({
            "speed_10": speed, "speed_target": case["wind"]["speed_target"], "flyable": mean["flyable"],
            "angle_deg": mean["angle_deg"] if mean["flyable"] else None, "tension": mean["tension"],
            "anchor_tension": mean["anchor_tension"] if mean["flyable"] else None, "peak_tension": case["peak_tension"],
            "drift": mean["drift"] if mean["flyable"] else None,
            "net_buoyancy": kn_to_kg(mean["net_buoyancy"]) if mean["flyable"] else None,
            "cable_sf": case["cable_sf"], "film_sf": case["film"]["sf"], "ok": case["ok"]})
    return rows


def evaluate_ballonet_fan(volume_m3, altitude_m, target_height_m, operating_overpressure_kpa,
                          descent_speed_m_s=1.0, fan_q_max_m3_h=None, fan_p_max_kpa=None, fan_count=1,
                          cloud_cooling_q_m3_h=0.0):
    """副气囊风机 P-Q 特性与最大安全下降速度校核（含过云骤冷热收缩补气需求）。

    下降时大气压随高度降低而升高，囊内升力气体被压缩，需要副气囊鼓风机以速率：
        Q_req_descent = V · (1/p · |dp/dz|) · v_d
    向副气囊补气以维持运行内压 p_op 不失压。天气转坏时常常边过云边回收，故与过云骤冷补气 Q_req_cooling 相加。
    离心风机抛物线 P-Q 特性：Q_avail(p_op) = n · Q_max · √(max(0, 1 - p_op / P_max))。
    """
    vol = max(float(volume_m3), 0.0)
    rel_dp_dz = max(relative_pressure_gradient(altitude_m), relative_pressure_gradient(altitude_m + target_height_m))

    v_d = max(float(descent_speed_m_s), 0.0)
    q_req_descent_m3_h = vol * rel_dp_dz * v_d * 3600.0
    q_req_cooling_m3_h = max(float(cloud_cooling_q_m3_h or 0.0), 0.0)
    q_req_m3_h = q_req_descent_m3_h + q_req_cooling_m3_h
    p_op = max(float(operating_overpressure_kpa or 0.0), 0.0)
    n_fan = max(int(fan_count or 1), 1)

    rec_p_max = max(p_op * 1.6, 0.8)
    # 推荐工作点取 P_op / P_max ≈ 0.625，此时 √(1 - 0.625) ≈ 0.612，留 1.25× 裕度
    rec_q_max = (q_req_m3_h * 1.25) / (n_fan * math.sqrt(max(1.0 - p_op / rec_p_max, 0.1))) if q_req_m3_h > 0 else 0.0

    if fan_q_max_m3_h is None or fan_p_max_kpa is None or fan_q_max_m3_h <= 0 or fan_p_max_kpa <= 0:
        return {
            "q_req_m3_h": q_req_m3_h,
            "q_req_descent_m3_h": q_req_descent_m3_h,
            "q_req_cooling_m3_h": q_req_cooling_m3_h,
            "q_avail_m3_h": None,
            "operating_kpa": p_op,
            "p_max_kpa": None,
            "max_safe_descent_m_s": None,
            "fan_ok": None,
            "recommended_q_max_m3_h": rec_q_max,
            "recommended_p_max_kpa": rec_p_max,
            "fan_count": n_fan,
        }

    p_max = float(fan_p_max_kpa)
    q_max = float(fan_q_max_m3_h)
    if p_op >= p_max:
        q_avail_m3_h = 0.0
    else:
        q_avail_m3_h = n_fan * q_max * math.sqrt(1.0 - p_op / p_max)

    denom = vol * rel_dp_dz * 3600.0
    max_safe_v = (max(q_avail_m3_h - q_req_cooling_m3_h, 0.0) / denom) if denom > 1e-12 else math.inf
    fan_ok = (p_max > p_op) and (q_avail_m3_h + 1e-9 >= q_req_m3_h)
    return {
        "q_req_m3_h": q_req_m3_h,
        "q_req_descent_m3_h": q_req_descent_m3_h,
        "q_req_cooling_m3_h": q_req_cooling_m3_h,
        "q_avail_m3_h": q_avail_m3_h,
        "operating_kpa": p_op,
        "p_max_kpa": p_max,
        "max_safe_descent_m_s": max_safe_v,
        "fan_ok": fan_ok,
        "recommended_q_max_m3_h": rec_q_max,
        "recommended_p_max_kpa": rec_p_max,
        "fan_count": n_fan,
    }


def resolve_thermal_state(inp):
    """按太阳辐射—对流—红外双区双节点热平衡求解昼夜过热/过冷状态（微风最不利工况）。

    未开启 auto_superheat 或为热空气时返回 None。
    """
    if not inp.auto_superheat or is_hot_air(inp.gas_type):
        return None
    from aerostat_thermal import estimate_diurnal_thermal
    z_abs = inp.altitude + inp.target_height
    t_alt_mid = actual_temperature(z_abs, inp.altitude, inp.field_temp_c)
    t_alt_day = t_alt_mid + inp.temp_diff_c / 2.0
    t_alt_night = t_alt_mid - inp.temp_diff_c / 2.0
    return estimate_diurnal_thermal(
        volume_m3=inp.volume,
        surface_area_m2=inp.surface_area,
        char_diameter_m=2.0 * inp.max_radius,
        day_ambient_temp_c=t_alt_day,
        night_ambient_temp_c=t_alt_night,
        thermal_wind_m_s=inp.thermal_wind_m_s,
        altitude_m=z_abs,
        solar_irradiance_w_m2=inp.solar_irradiance_w_m2,
        alpha_solar=inp.film_alpha_solar,
        emissivity_ir=inp.film_emissivity_ir,
        transmittance_solar=inp.film_transmittance_solar,
        albedo=inp.surface_albedo,
        shape=inp.shape,
    )


def unchecked_in_case(case):
    """单一风工况中因缺少强度输入而没有校核的项目。"""
    missing = []
    if case["cable_sf"] is None:
        missing.append("未校核缆绳强度")
    if case["film"]["sf"] is None:
        missing.append("未校核膜材强度")
    if any(row["sf"] is None for row in case["ropes"] if not row["is_pull"]):
        missing.append("未校核系留绳组强度")
    if any(row["sf"] is None for row in case["ropes"] if row["is_pull"]):
        missing.append("未校核系留拉点强度")
    return missing


def unchecked_in_mooring(moor):
    if moor["stages"] and all(row["sf"] is not None for row in moor["stages"]):
        return []
    return ["未输入头锥拉绳/头锥拉点破断力，未校核强度" if moor["mode"] == "nose"
            else "未输入锚泊绳/锚泊拉点破断力，未校核强度"]


def fan_failure(fan):
    """副气囊风机补气能力不足时的说明；未选风机或满足要求时返回 None。"""
    if not fan or fan.get("fan_ok") is not False:
        return None
    if fan["q_avail_m3_h"] <= 0:
        return (f"副气囊风机静压不足：Pmax {fan['p_max_kpa'] * 1000:.0f} Pa 不高于气囊运行超压 "
                f"{fan['operating_kpa'] * 1000:.0f} Pa，无法补气")
    return f"副气囊风机风量不足：超压下出风 {fan['q_avail_m3_h']:.0f} m³/h，需要 {fan['q_req_m3_h']:.0f} m³/h"


def valve_failure(valve):
    """排气阀能力不足时的说明；未填阀径或满足要求时返回 None。"""
    if not valve or valve["ok"] is not False:
        return None
    return (f"副气囊排气阀能力不足：可排 {valve['q_avail_m3_h']:.0f} m³/h，需要 {valve['q_req_m3_h']:.0f} m³/h"
            f"（每个有效通径 ≥ {valve['required_diameter_m'] * 1000:.0f} mm）")


def system_failures(res):
    """与风工况无关的不合格项：风机、排气阀、雨雪冰、地面系统。"""
    texts = [fan_failure(res.get("ballonet_fan")), valve_failure(res.get("valve"))]
    return ([text for text in texts if text] + list((res.get("weather") or {}).get("failures", []))
            + list((res.get("ground") or {}).get("failures", [])))


def evaluate_weather(inp, static_net_kg, max_extra_kn, work_field, work):
    """雨雪冰增重：停放时与最小净浮力比较；升空时按增重后的净浮力重算工作风。"""
    weather = inp.weather
    if weather is None:
        return None
    result = {"mode": weather.mode, "ground": None, "aloft": [], "failures": [], "warnings": []}
    if weather.mode == "unset":
        result["warnings"].append("雨雪冰：未选择使用范围，当前结论只适用于干燥天气")
    if weather.mode not in ("ground", "aloft"):
        return result
    operating = work["film"]["operating_kpa"]
    ground = ground_snow_check(weather, inp.shape, inp.surface_area, static_net_kg, operating)
    result["ground"] = ground
    result["failures"] += ground["failures"]
    result["warnings"] += ground["warnings"]
    if weather.mode != "aloft":
        return result
    req = inp.requirements.cable_sf
    loads = hull_loads(weather, inp.shape, inp.surface_area)
    for name, mass, cable in (("淋雨", loads["rain"], inp.cable), ("覆冰", loads["ice"], iced_cable(inp.cable, weather.ice_mm))):
        if mass <= 0:
            continue
        case = _evaluate_case(replace(inp, cable=cable), kg_to_kn(static_net_kg - mass), work_field, req, True, 200,
                              max_extra_kn=max_extra_kn)
        row = {"kind": name, "mass_kg": mass, "flyable": case["mean"]["flyable"] and case["peak"]["flyable"],
               "angle_deg": case["mean"]["angle_deg"] if case["mean"]["flyable"] else None,
               "cable_sf": case["cable_sf"], "lift_deficit_kg": None}
        result["aloft"].append(row)
        if not row["flyable"]:
            deficit = case["lift_deficit"]
            row["lift_deficit_kg"] = None if deficit is None else kn_to_kg(deficit)
            if work["mean"]["flyable"] and work["peak"]["flyable"]:
                hint = f"，需增加净浮力约 {row['lift_deficit_kg']:.0f} kgf" if row["lift_deficit_kg"] else ""
                result["failures"].append(f"雨雪冰：升空{name}增重 {mass:.0f} kg 后缆绳拖地{hint}")
        elif case["cable_sf"] is not None and case["cable_sf"] < req and not (
                work["cable_sf"] is not None and work["cable_sf"] < req):
            result["failures"].append(f"雨雪冰：升空{name}后主缆安全系数降至 {case['cable_sf']:.2f}，小于要求 {req:g}")
    return result


def overall_status(res):
    """全部工况的总结论：state 为 "fail"（有不合格）/ "pending"（有未校核或待确认项）/ "ok"。"""
    work, survival, moor = res["work"], res["survival"], res.get("mooring")
    failures = list(res["gas"]["alarms"]) + list(work["failures"])
    failures += [f"生存风：{text}" for text in survival["failures"]]
    unchecked = unchecked_in_case(work)
    if moor is not None:
        failures += [text if text.startswith("锚泊工况") else f"锚泊工况：{text}" for text in moor["failures"]]
        unchecked += unchecked_in_mooring(moor)
    unchecked += res.get("pending_notes") or []
    failures += system_failures(res)
    unchecked += (res.get("ground") or {}).get("pending", [])
    max_wind = res.get("max_wind")
    if not failures and max_wind is not None and max_wind["scale"] <= 0:
        failures.append("静风下即不满足校核")
    state = "fail" if failures else ("pending" if unchecked else "ok")
    return {"state": state, "failures": failures, "unchecked": unchecked}


def status_sentence(status):
    if status["state"] == "fail":
        return "不合格：" + "；".join(status["failures"])
    if status["state"] == "pending":
        return "待完善：" + "；".join(status["unchecked"])
    return "合格"


def dynamic_gust(inp, gas, mass_total_kg, static_net_kn, case):
    """单摆模型的阵风动态响应（见 gust_dynamics）；无法悬浮时返回 None。"""
    mean, speed = case["mean"], case["wind"]["speed_target"]
    q = case["wind"]["pressure_target_kpa"] * 1000.0
    if not mean["flyable"] or speed <= 0 or q <= 0:
        return None
    rho = 2.0 * q / speed ** 2
    volume = inp.volume + max(float(inp.extra_gas_volume_m3 or 0.0), 0.0)
    gas_mass = volume * max(rho - gas.get("unit_lift_kg_m3", 0.0), 0.0)
    added = 0.5
    if inp.shape == "airship" and inp.hull_length > 0 and inp.max_radius > 0:
        from aerostat_tail import munk_factors
        added = munk_factors(inp.hull_length / (2.0 * inp.max_radius))[0]   # 艇首迎风，取轴向附加质量
    mass = mass_total_kg + gas_mass + added * rho * inp.volume + 0.5 * kn_to_kg(mean["cable_weight"])
    # 静态气动面积：本体阻力加一半缆绳阻力；缆绳重量的一半挂在浮空器上
    cda = (case["body_drag"] + 0.5 * mean["cable_drag_h"]) * 1000.0 / q
    cla = case["aero_lift"] * 1000.0 / q
    lift = (static_net_kn - 0.5 * mean["cable_weight"]) * 1000.0
    chord = math.hypot(mean["drift"], case["height"])   # 摆长取锚点到浮空器的弦长
    gust = case["wind"]["gust_target"]
    result = gust_response(mass, chord, lift, cda, cla, rho, speed, gust)
    if result is None:
        return None
    result.update(mass_kg=mass, chord_m=chord, rigid_factor=result["factor"], elastic=None, reduced_velocity=None)
    if inp.cable.breaking_force_kn > 0 and inp.cable.break_elongation_pct > 0:
        stiffness = inp.cable.breaking_force_kn * 1000.0 / (inp.cable.break_elongation_pct / 100.0)
        result["elastic"] = elastic_gust_response(mass, chord, lift, cda, cla, rho, speed, gust, stiffness)
        if result["elastic"] is not None:
            result["factor"] = max(result["factor"], result["elastic"]["factor"])
    if inp.shape == "sphere":
        result["reduced_velocity"] = sphere_reduced_velocity(speed, result["period_s"], 2.0 * inp.max_radius)
    return result


def cable_fatigue(inp, static_net_kn, max_extra_kn, work_field, period_s, limit_v10):
    """主缆张力疲劳寿命（年）：按场地年平均风速的威布尔分布，对可升空风速分档累计。缺风资料或破断力时返回 None。"""
    params = inp.ground
    reference = work_field.profile.speed(10.0)
    if (params is None or not params.mean_wind_10 or not params.weibull_k or params.weibull_k <= 0
            or inp.cable.breaking_force_kn <= 0 or limit_v10 <= 0 or reference <= 0 or not period_s):
        return None
    bins, count = [], 8
    for i in range(count):
        low, high = limit_v10 * i / count, limit_v10 * (i + 1) / count
        case = _evaluate_case(inp, static_net_kn, work_field.scaled(0.5 * (low + high) / reference), 1.0, True, 60, False,
                              max_extra_kn=max_extra_kn)
        if case["mean"]["flyable"]:
            bins.append((low, high, max(case["mean"]["tension"], case["mean"]["anchor_tension"]),
                         max(case["peak"]["tension"], case["peak"]["anchor_tension"]), period_s))
    scale = params.mean_wind_10 / math.gamma(1.0 + 1.0 / params.weibull_k)
    years = fatigue_life(bins, inp.cable.breaking_force_kn * inp.cable.strength_factor, scale, params.weibull_k)
    required = FATIGUE_SAFETY * max(params.service_years, 0.0)
    return {"life_years": years, "required_years": required, "ok": years >= required}


def height_regulation_notes(target_height_m, diameter_m, volume_m3, has_rapid_deflation):
    """《通用航空飞行管制条例》第三十七条对系留气球（直径 > 1.8 m 或容积 > 3.2 m³）的高度要求。"""
    if diameter_m <= 1.8 and volume_m3 <= 3.2:
        return []
    notes = []
    if target_height_m > 150.0:
        notes.append(f"目标高度 {target_height_m:g} m 超过法规限高 150 m（仅低于水平 50 m 内建筑物顶部时除外），需核实空域许可")
    if target_height_m > 50.0 and not has_rapid_deflation:
        notes.append("目标高度超过 50 m 须加装快速放气装置和识别标志：请在“载荷·设备”步骤的“快速放气装置”中确认已配备")
    return notes


def analyze(inp, compute_max_wind=True, compute_deficit=True):
    """对一个设计点做完整评估。"""
    inp.cable = inp.cable or CableSpec()
    inp.requirements = inp.requirements or Requirements()

    # 可选：由太阳辐射-对流-红外双区双节点热平衡自动估算白天最大超温与夜间辐射过冷（微风最不利工况）
    thermal = resolve_thermal_state(inp)
    orig_superheat = inp.superheat_k
    orig_night_sc = inp.night_supercool_k
    if thermal is not None:
        inp.superheat_k = thermal["day_superheat_k"]
        inp.night_supercool_k = thermal["night_supercool_k"]

    try:
        gas = _gas_state(inp)
    finally:
        inp.superheat_k = orig_superheat
        inp.night_supercool_k = orig_night_sc

    mass_total = inp.fixed_mass + gas["aux_mass"]
    static_net_kg = gas["lift_governing_kg"] - mass_total
    static_net_kn = kg_to_kn(static_net_kg)

    # 风压按夜间最低气温（空气密度最大）取，与升力的白天最高温组合
    t_cold = inp.field_temp_c - inp.temp_diff_c / 2.0

    def field(profile):
        return WindField(profile, inp.altitude, t_cold, inp.terrain, inp.gust_override, inp.free_turbulence)

    work_field = field(inp.work_wind)
    survival_field = field(inp.survival_wind or inp.work_wind)
    req = inp.requirements

    tail_lift_kn = kg_to_kn(gas.get("tail_lift_kg", 0.0)) if gas.get("tail_lift_kg", 0.0) > 0 else 0.0
    max_extra_kn = kg_to_kn(max(gas["lift_max_kg"] - gas["lift_governing_kg"], 0.0))
    work = _evaluate_case(inp, static_net_kn, work_field, req.cable_sf, True, compute_deficit=compute_deficit,
                          tail_lift_kn=tail_lift_kn, max_extra_kn=max_extra_kn)
    survival = _evaluate_case(inp, static_net_kn, survival_field, req.survival_sf, False,
                              compute_deficit=compute_deficit,
                              auto_overpressure_kpa=work["film"]["required_kpa"],
                              fixed_length=work["mean"]["cable_length"] if work["mean"]["flyable"] else None,
                              tail_lift_kn=tail_lift_kn, max_extra_kn=max_extra_kn)

    ballonet_fan = evaluate_ballonet_fan(
        inp.volume + max(float(inp.extra_gas_volume_m3 or 0.0), 0.0), inp.altitude, inp.target_height,
        work["film"]["operating_kpa"], inp.climb_speed,
        inp.fan_q_max_m3_h, inp.fan_p_max_kpa, inp.fan_count,
        cloud_cooling_q_m3_h=(thermal["cloud_cooling_q_m3_h"] if thermal is not None else 0.0),
    )

    cooling_q = thermal["cloud_cooling_q_m3_h"] if thermal is not None else 0.0
    valve = exhaust_valve(
        inp.volume + max(float(inp.extra_gas_volume_m3 or 0.0), 0.0), inp.altitude, inp.target_height,
        work["film"]["operating_kpa"], inp.climb_speed, cooling_q, ballonet_fan["q_avail_m3_h"],
        inp.valve_diameter_m, inp.valve_count)
    gust_q = work["wind"]["pressure_target_kpa"] * work["wind"]["gust_target"]
    faults = pressure_faults(inp.altitude, inp.field_temp_c, inp.target_height, work["film"], gust_q,
                             inp.fan_p_max_kpa, req.survival_sf)
    tear = slit_tolerance(work["film"]["top_sf"], inp.seam_efficiency, inp.yarns_per_cm)

    t_fill_eff = inp.field_temp_c if inp.fill_temp_c is None else inp.fill_temp_c
    helium_charge = calculate_initial_helium_charge(
        main_fill_volume_m3=gas["initial_gas_volume"],
        field_altitude_m=inp.altitude,
        fill_temp_c=t_fill_eff,
        fill_overpressure_kpa=work["film"]["operating_kpa"] or 0.5,
        extra_gas_volume_m3=inp.extra_gas_volume_m3,
        gas_type=inp.gas_type,
        cylinder_water_l=inp.bottle_water_l,
        bottle_pressure_mpa=inp.bottle_pressure_mpa,
        residual_pressure_mpa=inp.bottle_residual_mpa,
        loss_margin_pct=inp.fill_loss_pct,
        leak_volume_m3=gas["leak_volume"],
    )

    speed_h = work_field.profile.speed(inp.target_height)
    if compute_max_wind:
        scale_high = MAX_SEARCH_SPEED / speed_h if speed_h > 0 else 1.0
        scale = find_max_wind_scale(
            lambda s: _evaluate_case(inp, static_net_kn, work_field.scaled(s), req.cable_sf, True, 80, False,
                                     max_extra_kn=max_extra_kn), scale_high)
        max_wind = {
            "scale": scale,
            "speed_target": speed_h * scale,
            "speed_10": work_field.profile.speed(10.0) * scale,
            "unbounded": scale >= scale_high,
        }
    else:
        max_wind = None
    dynamics = None
    if inp.ground is not None and compute_max_wind:
        dynamics = {}
        for key, case, required in (("work", work, req.cable_sf), ("survival", survival, req.survival_sf)):
            response = dynamic_gust(inp, gas, mass_total, static_net_kn, case)
            dynamics[key] = response
            if response is None:
                continue
            elastic = response["elastic"] or {}
            if elastic.get("touchdown"):
                case["failures"].append("阵风中浮空器被压到地面（弹性缆模型）")
            elif key == "work" and elastic.get("slack"):
                case["failures"].append("阵风中缆绳松弛后再张紧（弹性缆模型）")
            case["ok"] = not case["failures"]
            if case["cable_sf"] is None:
                continue
            reduced = case["cable_sf"] / max(response["factor"], 1.0)
            if case["cable_sf"] >= required > reduced:
                case["warnings"].append(f"阵风动态放大 {response['factor']:.2f} 倍，计入后缆绳安全系数 {reduced:.2f} "
                                        f"低于要求 {required:g}（简化动力学模型）")
    result = {
        "gas": gas,
        "thermal": thermal,
        "ballonet_fan": ballonet_fan,
        "valve": valve,
        "faults": faults,
        "tear": tear,
        "weather": evaluate_weather(inp, static_net_kg, max_extra_kn, work_field, work),
        "helium_charge": helium_charge,
        "mass_total_kg": mass_total,
        "static_net_kg": static_net_kg,
        "static_net_kn": static_net_kn,
        "max_extra_kn": max_extra_kn,
        "lift_governing_kn": kg_to_kn(gas["lift_governing_kg"]),
        "work": work,
        "survival": survival,
        "max_wind": max_wind,
        "mooring": evaluate_mooring(inp, mass_total) if inp.mooring is not None else None,
        "pending_notes": list(inp.pending_notes or []),
    }
    result["calm_vertical_kn"] = (static_net_kn + max_extra_kn
                                  - kg_to_kn(inp.cable.unit_weight_kg_m) * max(inp.target_height, 0.0))
    result["dynamics"] = dynamics
    limit = work["wind"]["speed_10"]
    if max_wind is not None:
        limit = min(limit, max_wind["speed_10"] if max_wind["scale"] > 0 else 0.0)
    result["fatigue"] = cable_fatigue(inp, static_net_kn, max_extra_kn, work_field,
                                      ((dynamics or {}).get("work") or {}).get("period_s"), limit)
    result["ground"] = None
    if inp.ground is not None:
        result["ground"] = evaluate_ground(inp.ground, result, inp.cable.diameter_m, inp.cable.unit_weight_kg_m,
                                           inp.target_height)
    return result


def recommend_aerostat_size(build_case, low=1.5, high=40.0, max_size=300.0, min_angle_deg=15.0,
                            step=0.1, iterations=18):
    """按当前载荷、场地环境与工作风速智能初选最小可行尺寸（气球直径 / 飞艇总长，m）。

    build_case(size) 返回 (DesignInputs, 有效载荷 kg)。
    可行判据：
      1) 静风裕度：静净浮力 ≥ 垂直缆重 + max(8% 毛浮力, 15% 载荷, 2 kgf)，保证无风可靠升空；
      2) 工作风姿态：平均风与峰值阵风下缆绳均不拖地，且平均风锚点悬链角 ≥ max(要求最小离地角, min_angle_deg)。
    """
    probe_inp, _ = build_case(high)
    probe_inp.cable = probe_inp.cable or CableSpec()
    probe_inp.requirements = probe_inp.requirements or Requirements()
    if _gas_state(probe_inp)["lift_governing_kg"] <= 0:
        return 10.0

    def feasible(size):
        inp, payload_kg = build_case(size)
        inp.cable = inp.cable or CableSpec()
        inp.requirements = inp.requirements or Requirements()
        inp.membrane_shapes = None
        gas = _gas_state(inp)
        if gas["lift_governing_kg"] <= 0:
            return False
        static_net_kg = gas["lift_governing_kg"] - (inp.fixed_mass + gas["aux_mass"])
        cable_vertical_kg = inp.cable.unit_weight_kg_m * max(inp.target_height, 0.0)
        reserve_kg = max(0.08 * gas["lift_governing_kg"], 0.15 * max(payload_kg, 0.0), 2.0)
        if static_net_kg < cable_vertical_kg + reserve_kg:
            return False
        t_cold = inp.field_temp_c - inp.temp_diff_c / 2.0
        work_field = WindField(inp.work_wind, inp.altitude, t_cold, inp.terrain, inp.gust_override, inp.free_turbulence)
        work = _evaluate_case(inp, kg_to_kn(static_net_kg), work_field, inp.requirements.cable_sf, True, 80, False)
        req_angle = max(inp.requirements.min_angle_deg, min_angle_deg)
        return bool(work["mean"]["flyable"] and work["peak"]["flyable"] and work["mean"]["angle_deg"] >= req_angle)

    if feasible(low):
        return round(math.ceil(low / step - 1e-9) * step, 4)
    lo, hi = low, high
    while not feasible(hi) and hi < max_size:
        lo = hi
        hi = min(hi * 1.8, max_size)
    if not feasible(hi):
        return round(hi, 2)
    for _ in range(iterations):
        mid = 0.5 * (lo + hi)
        if feasible(mid):
            hi = mid
        else:
            lo = mid
    size = math.ceil(hi / step - 1e-9) * step
    if not feasible(size) and size + step <= max_size:
        size += step
    return round(size, 4)
