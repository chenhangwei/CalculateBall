"""系留浮空器物理基础：标准大气、浮力、气体膨胀与压力高度、系留缆绳分段平衡。

单位约定：力 kN、质量 kg、压力 kPa（= kN/m²）、长度 m、温度 ℃。
浮力以“质量当量 kg”给出（calculate_buoyant_lift），用 kg_to_kn() 转为力。
"""
import math

KELVIN = 273.15
LAPSE_RATE = 0.0065       # ISO 2533 / ISA 对流层温度递减率 K/m
G = 9.80665               # 标准重力加速度 m/s²
R_AIR = 287.05287         # 干空气比气体常数 J/(kg·K)
R_AIR_KPA = R_AIR / 1000.0  # kJ/(kg·K)，与 kPa 配套
R_UNIVERSAL_KPA = 0.008314462618  # 通用气体常数 kPa·m³/(mol·K)
P0_ISA_KPA = 101.325      # ISA 海平面标准大气压 kPa
T0_ISA_C = 15.0           # ISA 海平面标准气温 ℃
T0_ISA_K = T0_ISA_C + KELVIN  # 288.15 K
ISA_EXPONENT = G / (R_AIR * LAPSE_RATE)  # ≈ 5.2558761
T11_ISA_K = T0_ISA_K - LAPSE_RATE * 11000.0  # 216.65 K (-56.5 ℃)
P11_ISA_KPA = P0_ISA_KPA * (T11_ISA_K / T0_ISA_K) ** ISA_EXPONENT
KGF_PER_KN = 1000.0 / G


def kg_to_kn(mass_kg):
    """质量（kg）对应的重力 / 浮力（kN）。"""
    return mass_kg * G / 1000.0


def kn_to_kg(force_kn):
    return force_kn * 1000.0 / G


def _to_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- 大气模型 (ISO 2533 / ISA)
def calculate_temperature(altitude_m):
    """ISO 2533 标准大气温度（℃），0~11 km 对流层线性递减，11~20 km 等温层。"""
    h = max(0.0, _to_float(altitude_m))
    return T0_ISA_C - LAPSE_RATE * h if h < 11000.0 else (T11_ISA_K - KELVIN)


def calculate_air_pressure(altitude_m):
    """ISO 2533 标准大气压力（kPa）。"""
    h = max(0.0, _to_float(altitude_m))
    if h < 11000.0:
        t_k = calculate_temperature(h) + KELVIN
        return P0_ISA_KPA * (t_k / T0_ISA_K) ** ISA_EXPONENT
    return P11_ISA_KPA * math.exp(-G * (h - 11000.0) / (R_AIR * T11_ISA_K))


def calculate_air_density(altitude_m):
    """ISO 2533 标准大气密度（kg/m³）。"""
    return calculate_air_pressure(altitude_m) / (R_AIR_KPA * (calculate_temperature(altitude_m) + KELVIN))


def actual_temperature(abs_altitude_m, field_altitude_m, field_temp_c):
    """以场地实测温度为基准，按递减率推算任意海拔的环境温度（℃）。"""
    return field_temp_c - LAPSE_RATE * (abs_altitude_m - field_altitude_m)


def calculate_actual_air_pressure(abs_altitude_m, field_altitude_m=None, field_temp_c=None):
    """实测温度修正下的大气压力（kPa）：场地海拔处取标准大气压，高空按实测温度气柱静力平衡推算。"""
    z = max(0.0, _to_float(abs_altitude_m))
    if field_altitude_m is None or field_temp_c is None:
        return calculate_air_pressure(z)
    h0 = max(0.0, _to_float(field_altitude_m))
    p0 = calculate_air_pressure(h0)
    dh = z - h0
    if abs(dh) < 1e-9:
        return p0
    t0_k = _to_float(field_temp_c) + KELVIN
    if t0_k <= 50.0:
        return calculate_air_pressure(z)
    if z <= 11000.0 and h0 <= 11000.0:
        tz_k = max(t0_k - LAPSE_RATE * dh, 50.0)
        return p0 * (tz_k / t0_k) ** ISA_EXPONENT
    if h0 < 11000.0 < z:
        t11_k = max(t0_k - LAPSE_RATE * (11000.0 - h0), 50.0)
        p11 = p0 * (t11_k / t0_k) ** ISA_EXPONENT
        return p11 * math.exp(-G * (z - 11000.0) / (R_AIR * t11_k))
    return p0 * math.exp(-G * dh / (R_AIR * max(t0_k, 50.0)))


def calculate_corrected_air_density(abs_altitude_m, field_altitude_m, field_temp_c):
    """实测温度气柱下的空气密度（kg/m³）。"""
    t_k = actual_temperature(abs_altitude_m, field_altitude_m, field_temp_c) + KELVIN
    if t_k <= 0:
        return calculate_air_density(abs_altitude_m)
    return calculate_actual_air_pressure(abs_altitude_m, field_altitude_m, field_temp_c) / (R_AIR_KPA * t_k)


def is_hot_air(gas_type):
    """是否为热空气浮升方式。"""
    gas_text = str(gas_type) if gas_type is not None else ""
    return "热空气" in gas_text or "热气" in gas_text


# ---------------------------------------------------------------- 浮力
def calculate_buoyant_lift(volume, altitude_m, gas_type, env_temp_c=None, superheat_k=0.0, purity_percent=99.0,
                           field_altitude_m=None, field_temp_c=None):
    """毛浮力的质量当量（kg）：lift = V·(ρ_air − ρ_gas_mix)。

    superheat_k：气体温度高出环境温度的数值（日照过热），杂质按同温空气计。
    给出 field_altitude_m 与 field_temp_c 时，高空气压按实测温度气柱静力平衡推算。
    """
    h = _to_float(altitude_m)
    if volume <= 0:
        return 0.0

    p_kpa = calculate_actual_air_pressure(h, field_altitude_m, field_temp_c)
    if env_temp_c is not None and env_temp_c + KELVIN > 0:
        t_env_k = env_temp_c + KELVIN
        rho_air = p_kpa / (R_AIR_KPA * t_env_k)
    else:
        t_env_k = calculate_temperature(h) + KELVIN
        rho_air = calculate_air_density(h)

    m_air = 0.028964
    gas_text = str(gas_type) if gas_type is not None else ""
    if "氢" in gas_text:
        m_gas = 0.002016
    elif "热空气" in gas_text or "热气" in gas_text:
        m_gas = m_air
    else:
        m_gas = 0.0040026

    t_gas_k = max(t_env_k + _to_float(superheat_k), 1.0)
    p = min(max(_to_float(purity_percent, 99.0) / 100.0, 0.0), 1.0)

    rho_hot_air = rho_air * (t_env_k / t_gas_k)
    rho_gas_mix = p * rho_hot_air * (m_gas / m_air) + (1.0 - p) * rho_hot_air
    return max(volume * (rho_air - rho_gas_mix), 0.0)


def gas_molar_ratio(gas_type):
    """气体与空气的摩尔质量比 μ = M_gas / M_air。"""
    gas_text = str(gas_type) if gas_type is not None else ""
    m_air = 0.028964
    if "氢" in gas_text:
        return 0.002016 / m_air
    if "热空气" in gas_text or "热气" in gas_text:
        return 1.0
    return 0.0040026 / m_air


def gas_cell_lift(max_volume, gas_volume_fill, purity_fraction, field_altitude_m, fill_temp_c,
                  height_abs_m, air_temp_c, superheat_k, gas_type, field_temp_c=None):
    """质量守恒的气囊升力（主气囊）。

    gas_volume_fill：充装状态（场地气压、充装温度）下的混合气体积（含杂质空气）；purity_fraction：纯度（体积分数）。
    目标高度白天最高气温 air_temp_c、气体过热 superheat_k：气体膨胀超过容积 max_volume 即排出，
    保留质量决定升力；轻于空气的气体按与环境同温计算（不计日照过热增益，偏保守），热空气按过热温差计算。
    返回 dict：lift_kg、retained_mass、vented_mass、gas_volume（目标高度气体体积）、vented。
    """
    mu = gas_molar_ratio(gas_type)
    hot_air = is_hot_air(gas_type)
    p = min(max(purity_fraction, 1e-6), 1.0)
    t_fill_k = fill_temp_c + KELVIN
    t_air_k = air_temp_c + KELVIN
    t_gas_k = t_air_k + superheat_k
    if gas_volume_fill <= 0 or max_volume <= 0 or t_fill_k <= 0 or t_air_k <= 0 or t_gas_k <= 0:
        return {"lift_kg": 0.0, "retained_mass": 0.0, "vented_mass": 0.0, "gas_volume": 0.0, "vented": False}
    mixture = p * mu + 1.0 - p
    p_field = calculate_air_pressure(field_altitude_m)
    p_height = calculate_actual_air_pressure(height_abs_m, field_altitude_m, field_temp_c)
    rho_air_fill = p_field / (R_AIR_KPA * t_fill_k)
    mass_fill = gas_volume_fill * rho_air_fill * mixture
    rho_air_gas = p_height / (R_AIR_KPA * t_gas_k)
    capacity_mass = max_volume * rho_air_gas * mixture
    retained = min(mass_fill, capacity_mass)
    rho_air_amb = p_height / (R_AIR_KPA * t_air_k)
    if hot_air:
        lift_factor = max(t_gas_k / (t_air_k * mixture) - 1.0, 0.0)
        gas_vol = retained / (rho_air_gas * mixture)
    else:
        lift_factor = max(1.0 / mixture - 1.0, 0.0)
        gas_vol = retained / (rho_air_amb * mixture)
    return {
        "lift_kg": max(retained * lift_factor, 0.0),
        "retained_mass": retained,
        "vented_mass": mass_fill - retained,
        "gas_volume": gas_vol,
        "vented": mass_fill > capacity_mass,
    }


def calculate_altitude_loss(volume, altitude_m, gas_type, env_temp_c=None, superheat_k=0.0, purity_percent=99.0):
    """同一体积由海平面移到场地海拔的毛浮力损失（kg 当量）。"""
    lift0 = calculate_buoyant_lift(volume, 0.0, gas_type, env_temp_c, superheat_k, purity_percent)
    lift_h = calculate_buoyant_lift(volume, altitude_m, gas_type, env_temp_c, superheat_k, purity_percent)
    return max(lift0 - lift_h, 0.0) if lift0 > 0 else 0.0


def calculate_temperature_effect(volume, altitude_m, gas_type, field_temp_c, superheat_k=0.0, purity_percent=99.0):
    """场地实测温度相对同海拔标准大气温度的满充毛浮力变化（kg 当量）：低温为正（空气更密）、高温为负（空气更稀）。"""
    if volume <= 0:
        return 0.0
    lift_actual = calculate_buoyant_lift(volume, altitude_m, gas_type, field_temp_c, superheat_k, purity_percent)
    lift_isa = calculate_buoyant_lift(volume, altitude_m, gas_type, None, superheat_k, purity_percent)
    return lift_actual - lift_isa


def gas_expansion_ratio(field_altitude_m, height_m, field_temp_c, temp_diff_c=0.0, superheat_k=0.0, fill_temp_c=None):
    """气体由充装状态升至 height_m 白天最高温（含日照过热）时的体积膨胀比。

    V2/V1 = (P_场地/P_高空)·(T_气体,高空/T_气体,充装)，高空气压按实测温度气柱静力平衡推算；
    fill_temp_c 缺省取场地环境温度 field_temp_c。
    """
    t_fill = (field_temp_c if fill_temp_c is None else fill_temp_c) + KELVIN
    t_gas = (actual_temperature(field_altitude_m + height_m, field_altitude_m, field_temp_c)
             + temp_diff_c / 2.0 + _to_float(superheat_k) + KELVIN)
    p_field = calculate_air_pressure(field_altitude_m)
    p_height = calculate_actual_air_pressure(field_altitude_m + height_m, field_altitude_m, field_temp_c)
    if t_fill <= 0 or t_gas <= 0 or p_height <= 0:
        return 1.0
    return (p_field / p_height) * (t_gas / t_fill)


def aux_ratio_from_fill(fill, margin=0.05):
    """已知充盈度时的副气囊比例：1 − 充盈度 + 余量（限 0～0.95）。"""
    return min(max(1.0 - fill + max(margin, 0.0), 0.0), 0.95)


def fill_contraction_ratio(field_temp_c, temp_diff_c=0.0, fill_temp_c=None, night_supercool_k=0.0):
    """充装后降到场地夜间最低温（含夜间辐射过冷 ≤ 0）时气体体积 ÷ 充装体积（≤ 1）；fill_temp_c 缺省取场地环境温度。"""
    t_cold = field_temp_c - temp_diff_c / 2.0 + min(_to_float(night_supercool_k), 0.0) + KELVIN
    t_fill = (field_temp_c if fill_temp_c is None else fill_temp_c) + KELVIN
    if t_cold <= 0 or t_fill <= 0:
        return 1.0
    return min(t_cold / t_fill, 1.0)


DIVIDE_TABLE = (
    (2.0, 6), (3.0, 8), (4.0, 10), (5.0, 12), (6.0, 16), (7.0, 18),
    (9.0, 24), (12.0, 32), (14.0, 40), (17.0, 48), (20.0, 56), (22.0, 64), (25.0, 72),
)


def recommend_divide_number(diameter_m):
    """按赤道直径（或飞艇最大直径）推荐开片（瓣片）数量。"""
    d = _to_float(diameter_m, 0.0)
    for limit, count in DIVIDE_TABLE:
        if d < limit:
            return count
    return 80


def recommend_auxiliary_ratio(field_altitude_m, target_height_m, field_temp_c=20.0, temp_diff_c=0.0, superheat_k=0.0,
                              fill_temp_c=None, leak_ratio=0.0, night_supercool_k=0.0, extra_ratio=0.0):
    """推荐副气囊比例（0~0.8）：目标高度白天最热时氦气刚好充满容积，夜间最冷（含辐射过冷）时副气囊刚好装满。

    当飞艇采用充氦尾翼（extra_ratio = V_tail / V_hull > 0）时，尾翼与主囊氦气腔连通且始终满充，
    主副气囊须吸收（主囊 + 尾翼）共同的膨胀与收缩：
        比例 = (1 + extra_ratio) · (1 − 收缩比/膨胀比) + 滞空逸出体积占比
    """
    expansion = gas_expansion_ratio(field_altitude_m, target_height_m, field_temp_c, temp_diff_c, superheat_k, fill_temp_c)
    contraction = fill_contraction_ratio(field_temp_c, temp_diff_c, fill_temp_c, night_supercool_k)
    extra = max(_to_float(extra_ratio, 0.0), 0.0)
    return min(max((1.0 + extra) * (1.0 - contraction / expansion) + max(leak_ratio, 0.0), 0.0), 0.8)


def calculate_pressure_height(field_altitude_m, field_temp_c, temp_diff_c, superheat_k, aux_ratio, max_height_m=20000.0,
                              fill_temp_c=None, extra_ratio=0.0):
    """压力高度（离地 m）：主气囊（含连通充氦尾翼）气体膨胀至充满全部容积的高度，超过后开始排气。"""
    if aux_ratio <= 0:
        return 0.0
    if aux_ratio >= 1:
        return max_height_m
    extra = max(_to_float(extra_ratio, 0.0), 0.0)
    target = (1.0 + extra) / (1.0 - aux_ratio + extra)

    def expansion(z):
        return gas_expansion_ratio(field_altitude_m, z, field_temp_c, temp_diff_c, superheat_k, fill_temp_c)

    if expansion(max_height_m) < target:
        return max_height_m
    lo, hi = 0.0, max_height_m
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if expansion(mid) < target:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def helium_compressibility_z(pressure_kpa, temp_c=20.0, gas_type="氦气"):
    """高压轻质气体（氦气/氢气）实际气体压缩因子 Z(P, T)（第二维里方程，NIST 拟合）。

    常温高压下氦气存在显著正偏差（如 14 MPa、20 ℃ 时 Z ≈ 1.069），若按理想气体 Z=1 估算，
    会高估 40L 高压钢瓶的单瓶可用气量约 7%。
    """
    p_kpa = max(_to_float(pressure_kpa, 0.0), 0.0)
    t_c = _to_float(temp_c, 20.0)
    t_k = max(t_c + KELVIN, 150.0)
    gas_text = str(gas_type) if gas_type is not None else ""
    if "氢" in gas_text:
        b_m3_mol = (13.6 + 0.010 * t_c) * 1e-6
    else:
        b_m3_mol = (11.98 - 0.005 * t_c) * 1e-6
    return max(1.0 + b_m3_mol * p_kpa / (R_UNIVERSAL_KPA * t_k), 0.5)


def calculate_initial_helium_charge(main_fill_volume_m3, field_altitude_m, fill_temp_c,
                                    fill_overpressure_kpa=0.5, extra_gas_volume_m3=0.0,
                                    gas_type="氦气", cylinder_water_l=40.0,
                                    bottle_pressure_mpa=14.0, residual_pressure_mpa=0.5,
                                    loss_margin_pct=5.0, leak_volume_m3=0.0,
                                    bottle_ref_temp_c=20.0):
    """首次预充氦气（或氢气）量与 40L 高压气瓶配备计算。

    综合考虑：
      1. 囊内首次充装几何体积（主气囊初始充气体积 + 充氦尾翼体积）；
      2. 场地海拔大气压 P_field(H) 与囊内充装表压（运行超压）ΔP_fill；
      3. 现场充气温度 T_fill（高海拔低气压与高温均减少所需质量，低温增加所需质量）；
      4. 40L 高压钢瓶在充装基准温度（20 ℃）与残压（默认 0.5 MPa）下的实际气体压缩因子 Z(P, T)；
      5. 首次充气管路吹扫置换与接驳工艺损耗余量（默认 5%），并单列滞空期逸出补气参考瓶数。
    """
    if is_hot_air(gas_type):
        return None
    v_main = max(_to_float(main_fill_volume_m3, 0.0), 0.0)
    v_extra = max(_to_float(extra_gas_volume_m3, 0.0), 0.0)
    v_site_total = v_main + v_extra
    p_field = calculate_air_pressure(field_altitude_m)
    p_cell = p_field + max(_to_float(fill_overpressure_kpa, 0.0), 0.0)
    t_fill_c = _to_float(fill_temp_c, 20.0)
    t_fill_k = max(t_fill_c + KELVIN, 180.0)
    loss_factor = 1.0 + max(_to_float(loss_margin_pct, 0.0), 0.0) / 100.0

    # 囊内所需气体的物质的量（mol）
    z_cell = helium_compressibility_z(p_cell, t_fill_c, gas_type)
    n_cell_net = (p_cell * v_site_total) / (z_cell * R_UNIVERSAL_KPA * t_fill_k) if v_site_total > 0 else 0.0
    n_cell_req = n_cell_net * loss_factor

    # 40L 高压钢瓶单瓶可放出气体的物质的量（满瓶按出厂 20 ℃ 标称压力计，残压按现场温度留存）
    v_cyl_m3 = max(_to_float(cylinder_water_l, 40.0), 1.0) / 1000.0
    p_full_g_kpa = max(_to_float(bottle_pressure_mpa, 14.0), 0.5) * 1000.0
    p_res_g_kpa = min(max(_to_float(residual_pressure_mpa, 0.5), 0.0), p_full_g_kpa * 0.9) * 1000.0
    t_ref_c = _to_float(bottle_ref_temp_c, 20.0)
    t_ref_k = max(t_ref_c + KELVIN, 180.0)
    p_full_abs = p_full_g_kpa + P0_ISA_KPA
    p_res_abs = p_res_g_kpa + p_field
    z_full = helium_compressibility_z(p_full_abs, t_ref_c, gas_type)
    z_res = helium_compressibility_z(p_res_abs, t_fill_c, gas_type)
    n_full = (p_full_abs * v_cyl_m3) / (z_full * R_UNIVERSAL_KPA * t_ref_k)
    n_res = (p_res_abs * v_cyl_m3) / (z_res * R_UNIVERSAL_KPA * t_fill_k)
    dn_cyl = max(n_full - n_res, 1e-9)

    # 折算标况（0 ℃ Nm³）、工业常温标方（20 ℃ Sm³）与质量（kg）
    mol_to_nm3 = (R_UNIVERSAL_KPA * KELVIN) / P0_ISA_KPA
    mol_to_sm3 = (R_UNIVERSAL_KPA * (20.0 + KELVIN)) / P0_ISA_KPA
    molar_mass = 0.002016 if "氢" in str(gas_type or "") else 0.0040026

    fill_nm3_net = n_cell_net * mol_to_nm3
    fill_nm3_req = n_cell_req * mol_to_nm3
    fill_sm3_req = n_cell_req * mol_to_sm3
    fill_mass_kg = n_cell_req * molar_mass

    bottle_usable_nm3 = dn_cyl * mol_to_nm3
    bottle_usable_sm3 = dn_cyl * mol_to_sm3
    bottle_usable_site_m3 = (dn_cyl * z_cell * R_UNIVERSAL_KPA * t_fill_k) / p_cell if p_cell > 0 else 0.0

    bottles_exact = n_cell_req / dn_cyl if n_cell_req > 0 else 0.0
    bottles_required = int(math.ceil(bottles_exact - 1e-9)) if bottles_exact > 0 else 0

    # 滞空期间逸出补气参考（同海拔、同充气温度工况）
    v_leak = max(_to_float(leak_volume_m3, 0.0), 0.0)
    n_leak = (p_cell * v_leak) / (z_cell * R_UNIVERSAL_KPA * t_fill_k) if v_leak > 0 else 0.0
    makeup_nm3 = n_leak * mol_to_nm3
    makeup_bottles = int(math.ceil(n_leak / dn_cyl - 1e-9)) if n_leak > 0 else 0

    # 40L 国标钢瓶满瓶毛重约 55 kg/瓶
    gross_weight_kg = bottles_required * 55.0
    return {
        "gas_type": str(gas_type or "氦气"),
        "field_pressure_kpa": p_field,
        "cell_pressure_kpa": p_cell,
        "fill_temp_c": t_fill_c,
        "main_fill_volume_m3": v_main,
        "extra_gas_volume_m3": v_extra,
        "fill_volume_site_m3": v_site_total,
        "fill_volume_nm3_net": fill_nm3_net,
        "fill_volume_nm3": fill_nm3_req,
        "fill_volume_sm3": fill_sm3_req,
        "fill_mass_kg": fill_mass_kg,
        "loss_margin_pct": max(_to_float(loss_margin_pct, 0.0), 0.0),
        "cylinder_water_l": v_cyl_m3 * 1000.0,
        "bottle_pressure_mpa": p_full_g_kpa / 1000.0,
        "residual_pressure_mpa": p_res_g_kpa / 1000.0,
        "bottle_z_full": z_full,
        "bottle_usable_nm3": bottle_usable_nm3,
        "bottle_usable_sm3": bottle_usable_sm3,
        "bottle_usable_site_m3": bottle_usable_site_m3,
        "bottles_exact": bottles_exact,
        "bottles_required": bottles_required,
        "makeup_nm3": makeup_nm3,
        "makeup_bottles": makeup_bottles,
        "total_bottles_with_makeup": bottles_required + makeup_bottles,
        "cylinder_gross_weight_kg": gross_weight_kg,
    }


# ---------------------------------------------------------------- 系留缆绳
def solve_tether_equilibrium(base_net_buoyancy, body_drag, wind_pressure_at, cable_diameter_m,
                             cable_unit_weight, target_height, cable_drag_coeff=1.2, segments=400):
    """分段积分求解系留缆绳平衡（力、压力、线重须量纲一致，如 kN、kPa、kN/m）。

    从浮空器连接点向下沿缆长积分，每段计入自重与横流风阻：
        dTx/ds = q(z)·Cd·d·sin³φ
        dTz/ds = -w - q(z)·Cd·d·sin²φ·cosφ
    φ 为缆绳局部与地面夹角，q(z) 为离地高度 z 处的风压（常数或函数）。
    """
    q_at = wind_pressure_at if callable(wind_pressure_at) else (lambda z: wind_pressure_at)
    cdd = cable_drag_coeff * cable_diameter_m
    w = cable_unit_weight

    result = {
        "flyable": False,
        "angle_deg": 0.0,
        "top_angle_deg": math.degrees(math.atan2(base_net_buoyancy, body_drag)),
        "cable_length": target_height,
        "cable_weight": w * target_height,
        "cable_drag_h": 0.0,
        "cable_drag_v": 0.0,
        "horizontal": body_drag,
        "net_buoyancy": base_net_buoyancy - w * target_height,
        "tension": math.hypot(body_drag, base_net_buoyancy),
        "anchor_tension": 0.0,
        "drift": 0.0,
    }
    if base_net_buoyancy <= 0 or target_height <= 0:
        return result

    def deriv(tx, tz, z):
        phi = math.atan2(tz, tx)
        s, c = math.sin(phi), math.cos(phi)
        f = q_at(max(z, 0.0)) * cdd * s * s
        # dTx, dTz, dz, dx, 水平风阻, 向下风阻（均为每米缆长）
        return f * s, -w - f * c, -s, c, f * s, f * c

    tx, tz, z = body_drag, base_net_buoyancy, target_height
    length = drift = drag_h = drag_v = 0.0
    ds = target_height / segments
    path = [(0.0, target_height)]   # (距浮空器的水平距离, 离地高度)，供示意图使用
    keep_every = max(segments // 60, 1)
    steps = 0
    max_length = 50.0 * target_height

    while z > 1e-9:
        if tz <= 0 or length > max_length:
            result.update({"cable_length": length, "cable_weight": w * length, "net_buoyancy": tz})
            return result
        h = ds
        for _ in range(2):
            k1 = deriv(tx, tz, z)
            k2 = deriv(tx + 0.5 * h * k1[0], tz + 0.5 * h * k1[1], z + 0.5 * h * k1[2])
            if z + h * k2[2] >= 0:
                break
            h = z / -k2[2]
        tx += h * k2[0]
        tz += h * k2[1]
        z = max(z + h * k2[2], 0.0)
        drift += h * k2[3]
        drag_h += h * k2[4]
        drag_v += h * k2[5]
        length += h
        steps += 1
        if steps % keep_every == 0 or z <= 1e-9:
            path.append((drift, z))

    if tz <= 0:
        result.update({"cable_length": length, "cable_weight": w * length, "net_buoyancy": tz})
        return result

    result.update({
        "flyable": True,
        "angle_deg": math.degrees(math.atan2(tz, tx)),
        "cable_length": length,
        "cable_weight": w * length,
        "cable_drag_h": drag_h,
        "cable_drag_v": drag_v,
        "horizontal": tx,
        "net_buoyancy": tz,
        "anchor_tension": math.hypot(tx, tz),
        "drift": drift,
        "path": path,
    })
    return result
