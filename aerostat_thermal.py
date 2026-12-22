"""浮空器太阳辐射—对流—红外双区双节点热平衡与气体过热度/过冷度估算模块。

模型基于 Carlson-Horn / Farley 稳态热平衡：
  - 外表面区分向阳上半区（直射+散射+偏天空红外）与背阴下半区（地表反照+偏地面红外）；
  - 囊内氦气通过自然对流与上下蒙皮耦合换热（双节点：蒙皮 T_f_top/T_f_bot 与氦气 T_g）；
  - 支持半透明膜材太阳透射温室效应、Swinbank 晴空红外天空温度、球体/飞艇差异化投影与对流；
  - 支持白天最大超温、夜间辐射过冷以及过云骤冷副气囊热收缩补气速率估算。
"""
import math

from aerostat_physics import KELVIN, R_AIR_KPA, calculate_air_pressure

SIGMA_SB = 5.670374419e-8  # Stefan-Boltzmann 常数，W/(m²·K⁴)
R_HELIUM_KPA = 2.0771      # 氦气气体常数，kPa·m³/(kg·K)
CP_HELIUM = 5193.0         # 氦气定压比热容，J/(kg·K)

# 常见浮空器蒙皮光学属性预设：(太阳吸收率 α_s, 红外发射率 ε_IR, 太阳透射率 τ_s)
FILM_OPTICAL_PRESETS = {
    "白色Tedlar/PU复合材料": (0.22, 0.85, 0.08),
    "银色镀铝反射膜": (0.16, 0.30, 0.00),
    "浅灰高强聚氨酯膜": (0.35, 0.88, 0.03),
    "深色/迷彩涂覆膜": (0.60, 0.90, 0.00),
}

# 常见地表反照率预设
SURFACE_ALBEDO_PRESETS = {
    "常规陆地/草地 (0.20)": 0.20,
    "海洋/水面 (0.06)": 0.06,
    "沙漠/戈壁 (0.35)": 0.35,
    "冰雪高原 (0.70)": 0.70,
}


def air_thermal_properties(temp_c, altitude_m=0.0):
    """估算空气的密度 ρ (kg/m³)、运动粘度 ν (m²/s)、导热系数 k (W/(m·K)) 与普朗特数 Pr。"""
    t_k = max(float(temp_c) + KELVIN, 180.0)
    mu = 1.458e-6 * (t_k ** 1.5) / (t_k + 110.4)
    rho = max(calculate_air_pressure(altitude_m) / (R_AIR_KPA * t_k), 1e-4)
    nu = mu / rho
    k_air = 2.495e-3 * (t_k ** 1.5) / (t_k + 194.0)
    pr = 0.71
    return rho, nu, k_air, pr


def helium_thermal_properties(temp_c, altitude_m=0.0):
    """估算囊内氦气的密度 ρ (kg/m³)、运动粘度 ν (m²/s)、导热系数 k (W/(m·K)) 与普朗特数 Pr。"""
    t_k = max(float(temp_c) + KELVIN, 180.0)
    rho = max(calculate_air_pressure(altitude_m) / (R_HELIUM_KPA * t_k), 1e-5)
    mu = 1.865e-5 * ((t_k / KELVIN) ** 0.68)
    nu = mu / rho
    k_he = 0.144 * ((t_k / KELVIN) ** 0.71)
    pr = 0.68
    return rho, nu, k_he, pr


def sky_effective_temp_k(ambient_temp_k, sky_temp_drop_k=None):
    """晴空有效红外辐射温度（K）。

    未显式指定 sky_temp_drop_k 时，采用浮空器热分析经典的 Swinbank 公式：
        T_sky = 0.0552 · T_amb^1.5
    """
    t_amb_k = max(float(ambient_temp_k), 180.0)
    if sky_temp_drop_k is not None:
        return max(t_amb_k - max(float(sky_temp_drop_k), 0.0), 150.0)
    t_swinbank = 0.0552 * (t_amb_k ** 1.5)
    return max(min(t_swinbank, t_amb_k - 5.0), 150.0)


def effective_solar_absorptivity(alpha_solar, transmittance_solar=0.0):
    """计入半透明膜材囊内多次反射（温室效应）后的等效太阳吸收率 α_eff。

    光学腔体能量平衡：直射透入的 τ_s 份额在内壁多次漫反射，最终被内壁吸收的份额为
    τ_s · α_s / (α_s + τ_s)，故 α_eff = α_s + τ_s · α_s / (α_s + τ_s)。
    """
    alpha = min(max(float(alpha_solar), 0.01), 0.99)
    tau = min(max(float(transmittance_solar), 0.0), max(0.98 - alpha, 0.0))
    if tau <= 0.0:
        return alpha
    return min(alpha + tau * alpha / (alpha + tau), 0.99)


def external_convection_coeff(char_diameter_m, wind_speed_m_s, ambient_temp_c, film_temp_c,
                              altitude_m=0.0, shape="sphere"):
    """浮空器外表面自然对流 + 强制对流复合换热系数 h_ext（W/(m²·K)）。

    - 球体强制对流采用 Whitaker 球体关联式：Nu_f = 2 + (0.4·Re^0.5 + 0.06·Re^(2/3))·Pr^0.4；
    - 飞艇（水平回转体）强制对流采用 Churchill-Bernstein 关联式；
    - 自然对流采用大瑞利数湍流关联式 Nu_n = 2 + 0.13·Ra^(1/3)；
    - 复合换热按 (Nu_f^3 + Nu_n^3)^(1/3) 平滑叠加。
    """
    d = max(float(char_diameter_m), 0.1)
    v = max(float(wind_speed_m_s), 0.0)
    t_film_avg = 0.5 * (ambient_temp_c + film_temp_c)
    _, nu, k_air, pr = air_thermal_properties(t_film_avg, altitude_m)
    re = v * d / max(nu, 1e-9)
    if str(shape).lower() == "airship":
        nu_forced = (0.3 + (0.62 * (re ** 0.5) * (pr ** (1.0 / 3.0)))
                     / ((1.0 + (0.4 / pr) ** (2.0 / 3.0)) ** 0.25)
                     * ((1.0 + (re / 282000.0) ** (5.0 / 8.0)) ** 0.8))
    else:
        nu_forced = 2.0 + (0.4 * (re ** 0.5) + 0.06 * (re ** (2.0 / 3.0))) * (pr ** 0.4)

    dt = abs(film_temp_c - ambient_temp_c)
    beta = 1.0 / max(t_film_avg + KELVIN, 180.0)
    gr = 9.80665 * beta * dt * (d ** 3) / max(nu * nu, 1e-18)
    ra = gr * pr
    nu_natural = 2.0 + 0.13 * (ra ** (1.0 / 3.0)) if ra > 0.0 else 2.0

    nu_comb = (nu_forced ** 3 + nu_natural ** 3) ** (1.0 / 3.0)
    return nu_comb * k_air / d


def internal_convection_coeff(char_diameter_m, film_temp_c, gas_temp_c, altitude_m=0.0):
    """囊内氦气与蒙皮之间的自然对流换热系数 h_int（W/(m²·K)，Carlson-Horn 关联式）。"""
    d = max(float(char_diameter_m), 0.1)
    t_avg = 0.5 * (film_temp_c + gas_temp_c)
    _, nu, k_he, pr = helium_thermal_properties(t_avg, altitude_m)
    dt = max(abs(film_temp_c - gas_temp_c), 0.1)
    beta = 1.0 / max(t_avg + KELVIN, 180.0)
    ra = 9.80665 * beta * dt * (d ** 3) * pr / max(nu * nu, 1e-18)
    nu_int = 2.5 + 0.13 * (ra ** (1.0 / 3.0))
    return max(nu_int * k_he / d, 0.8)


def estimate_superheat_k(surface_area_m2, char_diameter_m, ambient_temp_c, wind_speed_m_s,
                         altitude_m=0.0, solar_irradiance_w_m2=950.0, alpha_solar=0.22,
                         emissivity_ir=0.85, albedo=0.20, daytime=True, sky_temp_drop_k=None,
                         transmittance_solar=0.0, shape="sphere"):
    """求解浮空器双区双节点稳态热平衡，返回囊内氦气过热度 ΔT（K）与热通量明细。

    - 向阳上半区（A_top = 0.5·A）吸收直射太阳辐射 + 天空散射，主要向冷天空红外辐射；
    - 背阴下半区（A_bot = 0.5·A）吸收地表反照太阳辐射，主要与地面进行红外交换；
    - 囊内氦气通过内部自然对流与上下两区蒙皮耦合换热，达到稳态平均温度 T_g；
    - 夜间（daytime=False 或 solar_irradiance=0）向冷天空净辐射散热，得到负过热度（过冷 ΔT < 0）。
    """
    area = max(float(surface_area_m2), 1e-3)
    a_half = 0.5 * area
    d = max(float(char_diameter_m), 0.1)
    t_amb_c = float(ambient_temp_c)
    t_amb_k = t_amb_c + KELVIN
    alpha_eff = effective_solar_absorptivity(alpha_solar, transmittance_solar)
    eps = min(max(float(emissivity_ir), 0.05), 0.99)
    alb = min(max(float(albedo), 0.0), 0.85)

    # 海拔修正太阳总辐射（高空大气质量减小，晴空辐射略增，上限太阳常数 1361 W/m²）
    p_ratio = calculate_air_pressure(altitude_m) / 101.325
    i_total = max(float(solar_irradiance_w_m2), 0.0) * (1.0 + 0.12 * (1.0 - p_ratio)) if daytime else 0.0
    i_total = min(i_total, 1361.0)
    i_direct = 0.85 * i_total
    i_diffuse = 0.15 * i_total

    # 球体按 Cauchy 定理 A_proj = A/4；水平飞艇正午高太阳高度角投影约为 0.31·A
    proj_factor = 0.31 if str(shape).lower() == "airship" else 0.25
    a_proj = proj_factor * area
    q_solar_top = alpha_eff * (i_direct * a_proj + i_diffuse * a_half)
    q_solar_bot = alpha_eff * (alb * i_total * a_half)
    q_solar = q_solar_top + q_solar_bot

    t_sky_k = sky_effective_temp_k(t_amb_k, sky_temp_drop_k)
    t_ground_k = t_amb_k + (6.0 if daytime and i_total > 100.0 else -2.0)

    def solve_zone_film(t_g_k, q_sol_zone, f_sky, f_gnd):
        def res(t_f_k):
            h_ext = external_convection_coeff(d, wind_speed_m_s, t_amb_c, t_f_k - KELVIN, altitude_m, shape=shape)
            h_int = internal_convection_coeff(d, t_f_k - KELVIN, t_g_k - KELVIN, altitude_m)
            q_conv = h_ext * a_half * (t_f_k - t_amb_k)
            q_ir = eps * SIGMA_SB * a_half * (
                f_sky * (t_f_k ** 4 - t_sky_k ** 4) + f_gnd * (t_f_k ** 4 - t_ground_k ** 4)
            )
            q_int = h_int * a_half * (t_f_k - t_g_k)
            return q_conv + q_ir + q_int - q_sol_zone

        lo, hi = max(t_amb_k - 50.0, 150.0), t_amb_k + 110.0
        for _ in range(36):
            mid = 0.5 * (lo + hi)
            if res(mid) < 0.0:
                lo = mid
            else:
                hi = mid
        t_f_k = 0.5 * (lo + hi)
        h_ext = external_convection_coeff(d, wind_speed_m_s, t_amb_c, t_f_k - KELVIN, altitude_m, shape=shape)
        h_int = internal_convection_coeff(d, t_f_k - KELVIN, t_g_k - KELVIN, altitude_m)
        q_conv = h_ext * a_half * (t_f_k - t_amb_k)
        q_ir = eps * SIGMA_SB * a_half * (
            f_sky * (t_f_k ** 4 - t_sky_k ** 4) + f_gnd * (t_f_k ** 4 - t_ground_k ** 4)
        )
        q_int = h_int * a_half * (t_f_k - t_g_k)
        return t_f_k, h_ext, h_int, q_conv, q_ir, q_int

    def gas_net_heat(t_g_k):
        top = solve_zone_film(t_g_k, q_solar_top, 0.85, 0.15)
        bot = solve_zone_film(t_g_k, q_solar_bot, 0.15, 0.85)
        return top[5] + bot[5]

    # 外层二分求解氦气稳态温度 T_g（gas_net_heat 对 T_g 严格单调递减）
    lo_g, hi_g = max(t_amb_k - 45.0, 155.0), t_amb_k + 90.0
    for _ in range(34):
        mid_g = 0.5 * (lo_g + hi_g)
        if gas_net_heat(mid_g) > 0.0:
            lo_g = mid_g
        else:
            hi_g = mid_g
    t_g_k = 0.5 * (lo_g + hi_g)
    top = solve_zone_film(t_g_k, q_solar_top, 0.85, 0.15)
    bot = solve_zone_film(t_g_k, q_solar_bot, 0.15, 0.85)

    t_f_top_k, h_ext_top, h_int_top, q_conv_top, q_ir_top, _ = top
    t_f_bot_k, h_ext_bot, h_int_bot, q_conv_bot, q_ir_bot, _ = bot
    t_f_avg_k = 0.5 * (t_f_top_k + t_f_bot_k)
    superheat_k = t_g_k - t_amb_k
    return {
        "superheat_k": superheat_k,
        "film_temp_c": t_f_avg_k - KELVIN,
        "film_top_temp_c": t_f_top_k - KELVIN,
        "film_bot_temp_c": t_f_bot_k - KELVIN,
        "film_max_temp_c": max(t_f_top_k, t_f_bot_k) - KELVIN,
        "gas_temp_c": t_g_k - KELVIN,
        "sky_temp_c": t_sky_k - KELVIN,
        "alpha_eff": alpha_eff,
        "h_conv_w_m2k": 0.5 * (h_ext_top + h_ext_bot),
        "h_int_w_m2k": 0.5 * (h_int_top + h_int_bot),
        "q_solar_w": q_solar,
        "q_conv_w": q_conv_top + q_conv_bot,
        "q_ir_w": q_ir_top + q_ir_bot,
        "mode": "daytime" if (daytime and i_total > 0.0) else "nighttime",
    }


def estimate_diurnal_thermal(volume_m3, surface_area_m2, char_diameter_m,
                             day_ambient_temp_c, night_ambient_temp_c,
                             thermal_wind_m_s=0.8, altitude_m=0.0,
                             solar_irradiance_w_m2=950.0, alpha_solar=0.22,
                             emissivity_ir=0.85, transmittance_solar=0.0,
                             albedo=0.20, shape="sphere"):
    """一站式求解昼夜双极值热平衡与过云骤冷热收缩补气流量。

    返回字典兼容原单工况 thermal 字段（superheat_k 等取白天最不利工况），
    并补充 night_supercool_k、film_max_temp_c、cloud_cooling_q_m3_h 与 day/night 明细。
    """
    v_th = max(float(thermal_wind_m_s), 0.1)
    day = estimate_superheat_k(
        surface_area_m2, char_diameter_m, day_ambient_temp_c, v_th,
        altitude_m=altitude_m, solar_irradiance_w_m2=solar_irradiance_w_m2,
        alpha_solar=alpha_solar, emissivity_ir=emissivity_ir, albedo=albedo,
        daytime=True, transmittance_solar=transmittance_solar, shape=shape,
    )
    night = estimate_superheat_k(
        surface_area_m2, char_diameter_m, night_ambient_temp_c, v_th,
        altitude_m=altitude_m, solar_irradiance_w_m2=0.0,
        alpha_solar=alpha_solar, emissivity_ir=emissivity_ir, albedo=albedo,
        daytime=False, transmittance_solar=transmittance_solar, shape=shape,
    )
    # 过云骤冷：太阳辐射突降至晴空的 20% 时，按气囊热容与总传热热阻估算最大降温速率与补气流量
    cloud = estimate_superheat_k(
        surface_area_m2, char_diameter_m, day_ambient_temp_c, v_th,
        altitude_m=altitude_m, solar_irradiance_w_m2=0.20 * max(float(solar_irradiance_w_m2), 0.0),
        alpha_solar=alpha_solar, emissivity_ir=emissivity_ir, albedo=albedo,
        daytime=True, transmittance_solar=transmittance_solar, shape=shape,
    )
    vol = max(float(volume_m3), 0.0)
    area = max(float(surface_area_m2), 1e-3)
    dt_cloud = max(day["gas_temp_c"] - cloud["gas_temp_c"], 0.0)
    t_day_gas_k = max(day["gas_temp_c"] + KELVIN, 180.0)
    rho_he, _, _, _ = helium_thermal_properties(day["gas_temp_c"], altitude_m)
    c_gas = max(rho_he * vol * CP_HELIUM, 1.0)
    h_ext = max(day["h_conv_w_m2k"], 0.5)
    h_int = max(day["h_int_w_m2k"], 0.5)
    h_rad = 4.0 * min(max(float(emissivity_ir), 0.05), 0.99) * SIGMA_SB * (t_day_gas_k ** 3)
    u_overall = 1.0 / (1.0 / (h_ext + h_rad) + 1.0 / h_int)
    tau_s = min(max(c_gas / max(u_overall * area, 1e-3), 180.0), 1800.0)
    cooling_rate_k_s = dt_cloud / tau_s if dt_cloud > 0.0 else 0.0
    cloud_cooling_q_m3_h = vol * (cooling_rate_k_s / t_day_gas_k) * 3600.0

    result = dict(day)
    result.update({
        "day": day,
        "night": night,
        "day_superheat_k": max(day["superheat_k"], 0.0),
        "night_supercool_k": min(night["superheat_k"], 0.0),
        "night_film_min_temp_c": min(night["film_top_temp_c"], night["film_bot_temp_c"]),
        "night_gas_temp_c": night["gas_temp_c"],
        "thermal_wind_m_s": v_th,
        "cloud_drop_k": dt_cloud,
        "thermal_tau_s": tau_s,
        "cloud_cooling_q_m3_h": cloud_cooling_q_m3_h,
    })
    return result
