"""压力系统与囊体安全（与界面无关）：排气阀能力、风机/阀门故障后果、膜材裂口容限。

单位：压力 kPa，长度 m，流量 m³/h（另有注明除外）。均为筛查级简化模型。
"""
import math

from aerostat_physics import G, KELVIN, calculate_air_density, calculate_air_pressure

VALVE_DISCHARGE_COEFF = 0.6     # 薄板孔口流量系数（工程假设，以阀门厂家流量曲线为准）


def relative_pressure_gradient(altitude_m):
    """(1/p)·|dp/dz|，1/m。"""
    z = max(float(altitude_m), 0.0)
    low, high = max(z - 10.0, 0.0), z + 10.0
    return max((calculate_air_pressure(low) - calculate_air_pressure(high)) / (high - low)
               / max(calculate_air_pressure(z), 1e-6), 0.0)


def exhaust_valve(volume_m3, altitude_m, target_height_m, operating_kpa, climb_speed, heating_q_m3_h=0.0,
                  fan_q_m3_h=0.0, diameter_m=None, count=1):
    """副气囊排气阀能力。

    需求取两种情形的较大者：上升膨胀 + 云开日照升温；风机失控常开时按运行超压下的送风量全部排出。
    单阀流量 = Cd·A·√(2Δp/ρ)，Δp 取运行超压（实际开启压力略高，偏保守）。
    """
    volume = max(float(volume_m3), 0.0)
    gradient = max(relative_pressure_gradient(altitude_m), relative_pressure_gradient(altitude_m + target_height_m))
    per_speed = volume * gradient * 3600.0
    q_ascent = per_speed * max(float(climb_speed), 0.0)
    q_heating, q_fan = max(float(heating_q_m3_h or 0.0), 0.0), max(float(fan_q_m3_h or 0.0), 0.0)
    q_req = max(q_ascent + q_heating, q_fan)
    pressure_pa = max(float(operating_kpa or 0.0), 0.0) * 1000.0
    n = max(int(count or 1), 1)
    velocity = VALVE_DISCHARGE_COEFF * math.sqrt(2.0 * pressure_pa / calculate_air_density(altitude_m))
    needed = None
    if velocity > 0:
        needed = math.sqrt(4.0 * q_req / 3600.0 / (velocity * n * math.pi))
    result = {"q_req_m3_h": q_req, "q_ascent_m3_h": q_ascent, "q_heating_m3_h": q_heating, "q_fan_m3_h": q_fan,
              "required_diameter_m": needed, "count": n, "diameter_m": diameter_m, "q_avail_m3_h": None,
              "max_safe_climb_m_s": None, "ok": None}
    if diameter_m:
        available = velocity * n * math.pi * diameter_m ** 2 / 4.0 * 3600.0
        result.update(q_avail_m3_h=available, ok=available + 1e-9 >= q_req,
                      max_safe_climb_m_s=max(available - q_heating, 0.0) / per_speed if per_speed > 0 else math.inf)
    return result


def pressure_faults(altitude_m, field_temp_c, target_height_m, film, gust_q_kpa, fan_p_max_kpa=None, required_sf=2.5):
    """风机停机与排气阀卡死的后果。

    按囊体容积不变、气体质量不变估算：下降 Δz 或降温 ΔT 时超压减小 ρgΔz、p·ΔT/T，上升和升温则相反。
    忽略膜材伸长（对胀破偏保守，对失压略偏保守）。
    """
    operating = film["operating_kpa"]
    if operating is None:
        return None
    pressure = calculate_air_pressure(altitude_m)
    per_metre = calculate_air_density(altitude_m) * G / 1000.0
    kelvin = field_temp_c + KELVIN
    slack = max(operating - max(gust_q_kpa, 0.0), 0.0)
    result = {"descent_margin_m": slack / per_metre, "cooling_margin_k": kelvin * slack / pressure,
              "burst_kpa": None, "climb_margin_m": None, "heating_margin_k": None, "fan_burst_sf": None,
              "warnings": []}
    if film["top_sf"] is None:
        return result
    head = film["hydrostatic_head_kpa"] or 0.0
    burst = (operating + head) * film["top_sf"] - head
    rise = max(burst - operating, 0.0)
    result.update(burst_kpa=burst, climb_margin_m=rise / per_metre, heating_margin_k=kelvin * rise / pressure)
    if result["climb_margin_m"] < target_height_m:
        result["warnings"].append(
            f"压力系统故障：排气阀全部卡死时，上升约 {result['climb_margin_m']:.0f} m 即达膜材破坏压力，"
            "应设两个以上独立安全阀")
    if fan_p_max_kpa:
        result["fan_burst_sf"] = (burst + head) / (fan_p_max_kpa + head)
        if result["fan_burst_sf"] < required_sf:
            result["warnings"].append(
                f"压力系统故障：风机失控且阀门不开时超压可达 {fan_p_max_kpa * 1000:.0f} Pa，"
                f"膜材安全系数降至 {result['fan_burst_sf']:.2f}（要求 {required_sf:g}），需设压力保护")
    return result


def hedgepeth_factor(broken_yarns):
    """连续断 n 根平行纱线时，裂口旁第一根纱的静应力集中系数 K = Π(2i+2)/(2i+1)（Hedgepeth 1961）。"""
    factor = 1.0
    for i in range(1, int(broken_yarns) + 1):
        factor *= (2.0 * i + 2.0) / (2.0 * i + 1.0)
    return factor


def slit_tolerance(film_sf, seam_efficiency, yarns_per_cm, limit_mm=2000.0):
    """裂口失稳扩展的临界长度，mm；缺强度数据返回 None。

    母材安全系数 = 含接缝安全系数 ÷ 接缝效率。涂层织物的纱线滑移会降低应力集中，故本模型偏保守；
    材料库中的撕裂强度与临界裂口长度没有可靠的通用换算关系，未采用。
    """
    if film_sf is None or seam_efficiency <= 0 or yarns_per_cm <= 0:
        return None
    base_sf = film_sf / seam_efficiency
    factor, n = 1.0, 0
    while n < limit_mm / 10.0 * yarns_per_cm:
        factor *= (2.0 * n + 4.0) / (2.0 * n + 3.0)
        if factor > base_sf:
            break
        n += 1
    return {"base_sf": base_sf, "critical_mm": n / yarns_per_cm * 10.0,
            "capped": factor <= base_sf}
