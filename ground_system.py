"""地面系统选型（与界面无关）：地锚、绞车、复合供电缆，以及场地风资源下的年可用天数。

单位：力 kgf、质量 kg、长度 m。安全系数与效率为工程假设默认值，应按所选设备与地勘资料修改。
结果用于选型初估，不含基础抗倾覆、土体承载与电缆温升校核。
"""
import math
from dataclasses import dataclass

from aerostat_physics import KGF_PER_KN

CONCRETE_DENSITY = 2400.0            # kg/m³
COPPER_RESISTIVITY = 0.0175          # Ω·mm²/m（20 ℃）
COPPER_DENSITY = 8900.0              # kg/m³
CURRENT_DENSITY_LIMIT = 5.0          # A/mm²（复合缆散热差，取保守值）
STANDARD_SECTIONS = (0.5, 0.75, 1.0, 1.5, 2.5, 4.0, 6.0, 10.0, 16.0, 25.0, 35.0, 50.0, 70.0)


@dataclass
class GroundInputs:
    friction: float = 0.5            # 配重块与地面摩擦系数
    sliding_sf: float = 1.5
    uplift_sf: float = 1.5
    anchor_capacity_kgf: float = None    # 单根地锚经拉拔试验确认的允许承载力
    chosen_deadweight_kg: float = None   # 拟用系留点配重（含绞车与车辆有效压重）
    winch_sf: float = 1.5            # 绞车额定拉力 ≥ 该系数 × 工作风峰值拉力
    brake_sf: float = 1.5            # 制动保持力 ≥ 该系数 × 生存风峰值拉力
    haul_speed: float = 1.0          # m/s
    winch_efficiency: float = 0.7
    drum_ratio: float = 20.0         # 卷筒直径 ÷ 缆径
    spare_length_pct: float = 10.0
    chosen_winch_pull_kgf: float = None
    load_power_w: float = None
    supply_voltage: float = None     # 直流或单相有效值
    max_drop_pct: float = 10.0
    section_mm2: float = None        # 单芯导体截面，None = 自动选
    mean_wind_10: float = None       # 场地年平均风速（离地 10 m）
    weibull_k: float = 2.0
    service_years: float = 3.0       # 主缆设计使用年限，用于疲劳校核


def deadweight_required_kg(horizontal_kn, vertical_kn, friction, sliding_sf, uplift_sf):
    """重力式配重：同时满足抗拔 W ≥ n_u·V 与抗滑 μ(W − V) ≥ n_s·H。"""
    h, v = max(horizontal_kn, 0.0), max(vertical_kn, 0.0)
    slide = v + sliding_sf * h / friction if friction > 0 else math.inf
    return max(uplift_sf * v, slide) * KGF_PER_KN


def anchor_sizing(params, res):
    work, survival = res["work"], res["survival"]
    cases = [("工作风", work["anchor_load"]), ("生存风", survival["anchor_load"]),
             ("静风", (0.0, max(res["calm_vertical_kn"], 0.0)))]
    rows = []
    for name, (h, v) in cases:
        rows.append({"case": name, "horizontal_kgf": h * KGF_PER_KN, "vertical_kgf": v * KGF_PER_KN,
                     "tension_kgf": math.hypot(h, v) * KGF_PER_KN,
                     "deadweight_kg": deadweight_required_kg(h, v, params.friction, params.sliding_sf,
                                                             params.uplift_sf)})
    governing = max(rows, key=lambda r: r["deadweight_kg"])
    max_tension = max(r["tension_kgf"] for r in rows)
    count = None
    if params.anchor_capacity_kgf and params.anchor_capacity_kgf > 0:
        count = max(1, int(math.ceil(params.uplift_sf * max_tension / params.anchor_capacity_kgf - 1e-9)))
    return {"cases": rows, "governing": governing["case"], "deadweight_kg": governing["deadweight_kg"],
            "concrete_m3": governing["deadweight_kg"] / CONCRETE_DENSITY, "screw_anchor_count": count,
            "max_tension_kgf": max_tension}


def mooring_anchor_sizing(params, res):
    """锚泊地锚：球体按最不利主绳；飞艇按腹下拉绳承担向上净力（塔架水平力另行设计）。"""
    moor = res.get("mooring")
    if not moor:
        return None
    if moor["mode"] == "nose":
        horizontal, vertical = 0.0, moor.get("vertical_tie_down") or 0.0
        count = 1
    else:
        if moor.get("main_tension") is None:
            return None
        angle = math.radians(moor["rope_angle_deg"])
        horizontal = moor["main_tension"] * math.cos(angle)
        vertical = moor["main_tension"] * math.sin(angle)
        count = moor["main_count"]
    tension = math.hypot(horizontal, vertical)
    screws = None
    if params.anchor_capacity_kgf and params.anchor_capacity_kgf > 0:
        screws = max(1, int(math.ceil(params.uplift_sf * tension * KGF_PER_KN / params.anchor_capacity_kgf - 1e-9)))
    return {"count": count, "tension_kgf": tension * KGF_PER_KN,
            "deadweight_kg": deadweight_required_kg(horizontal, vertical, params.friction, params.sliding_sf,
                                                    params.uplift_sf),
            "screw_anchor_count": screws, "mast_load_kgf": moor["drag"] * KGF_PER_KN if moor["mode"] == "nose" else None}


def winch_sizing(params, work_peak_kn, survival_peak_kn, cable_diameter_m, cable_length_m):
    rated = params.winch_sf * work_peak_kn * KGF_PER_KN
    brake = params.brake_sf * survival_peak_kn * KGF_PER_KN
    efficiency = max(params.winch_efficiency, 0.05)
    power_kw = work_peak_kn * max(params.haul_speed, 0.0) / efficiency
    d_mm = cable_diameter_m * 1000.0
    drum_mm = params.drum_ratio * d_mm
    length = cable_length_m * (1.0 + max(params.spare_length_pct, 0.0) / 100.0)
    width_mm = 1.5 * drum_mm
    layers, stored = 0, 0.0
    if d_mm > 0 and length > 0:
        wraps = max(int(width_mm // d_mm), 1)
        while stored < length and layers < 200:
            layers += 1
            stored += wraps * math.pi * (drum_mm + (2 * layers - 1) * d_mm) / 1000.0
    return {"rated_pull_kgf": rated, "brake_kgf": brake, "power_kw": power_kw, "drum_diameter_mm": drum_mm,
            "drum_width_mm": width_mm, "layers": layers, "flange_diameter_mm": drum_mm + 2 * (layers + 2) * d_mm,
            "rope_length_m": length}


def power_sizing(params, cable_length_m):
    """双芯供电：按允许压降与电流密度选导体截面；未输入功率或电压时返回 None。"""
    power, voltage = params.load_power_w, params.supply_voltage
    if not power or not voltage or power <= 0 or voltage <= 0 or cable_length_m <= 0:
        return None
    length = cable_length_m * (1.0 + max(params.spare_length_pct, 0.0) / 100.0)
    drop = min(max(params.max_drop_pct, 0.5), 50.0) / 100.0

    def solve(section):
        resistance = 2.0 * COPPER_RESISTIVITY * length / section
        disc = voltage * voltage - 4.0 * resistance * power
        if disc < 0:
            return None
        current = (voltage - math.sqrt(disc)) / (2.0 * resistance)
        return current, current * resistance / voltage, current * current * resistance

    def acceptable(section):
        state = solve(section)
        return state is not None and state[1] <= drop + 1e-9 and state[0] / section <= CURRENT_DENSITY_LIMIT + 1e-9

    chosen = params.section_mm2
    auto = not chosen
    if auto:
        chosen = next((s for s in STANDARD_SECTIONS if acceptable(s)), None)
    if not chosen or chosen <= 0:
        return {"ok": False, "auto": auto, "section_mm2": None, "current_a": None, "drop_pct": None, "loss_w": None,
                "mass_kg": None, "mass_per_m": None,
                "message": "标准截面内无法同时满足压降和电流密度，请提高供电电压或降低功率"}
    state = solve(chosen)
    mass_per_m = 2.0 * chosen * 1e-6 * COPPER_DENSITY
    result = {"ok": acceptable(chosen), "auto": auto, "section_mm2": chosen, "mass_per_m": mass_per_m,
              "mass_kg": mass_per_m * cable_length_m, "current_a": None, "drop_pct": None, "loss_w": None,
              "message": ""}
    if state is None:
        result["message"] = f"截面 {chosen:g} mm² 无法传输 {power:g} W：线路电阻过大"
        return result
    result.update(current_a=state[0], drop_pct=state[1] * 100.0, loss_w=state[2])
    if not result["ok"]:
        result["message"] = (f"截面 {chosen:g} mm²：压降 {state[1]:.1%}（限 {drop:.0%}）、"
                             f"电流密度 {state[0] / chosen:.1f} A/mm²（限 {CURRENT_DENSITY_LIMIT:g}）不满足")
    return result


def availability(params, work_v10, max_v10, survival_v10, mooring_v10):
    """按威布尔风速分布估算年可用天数与超限小时数；未给场地年平均风速时返回 None。"""
    mean, k = params.mean_wind_10, params.weibull_k
    if not mean or mean <= 0 or not k or k <= 0:
        return None
    scale = mean / math.gamma(1.0 + 1.0 / k)

    def exceed(speed):
        return math.exp(-((max(speed, 0.0) / scale) ** k))

    limit = min(work_v10, max_v10) if max_v10 is not None else work_v10
    fraction = 1.0 - exceed(limit)
    return {"limit_v10": limit, "fraction": fraction, "days": 365.0 * fraction,
            "hours_over_survival": 8760.0 * exceed(survival_v10),
            "hours_over_mooring": None if mooring_v10 is None else 8760.0 * exceed(mooring_v10),
            "scale": scale}


def evaluate(params, res, cable_diameter_m, cable_unit_weight, target_height):
    """汇总地面系统结果；failures / pending 参与总结论。"""
    mean = res["work"]["mean"]
    length = mean["cable_length"] if mean["flyable"] else target_height
    anchor = anchor_sizing(params, res)
    winch = winch_sizing(params, res["work"]["peak_tension"], res["survival"]["peak_tension"], cable_diameter_m, length)
    power = power_sizing(params, length)
    failures, pending = [], []
    if params.chosen_winch_pull_kgf and params.chosen_winch_pull_kgf < winch["rated_pull_kgf"]:
        failures.append(f"绞车额定拉力 {params.chosen_winch_pull_kgf:.0f} kgf 小于所需 {winch['rated_pull_kgf']:.0f} kgf")
    if params.chosen_deadweight_kg and params.chosen_deadweight_kg < anchor["deadweight_kg"]:
        failures.append(f"地锚配重 {params.chosen_deadweight_kg:.0f} kg 小于所需 {anchor['deadweight_kg']:.0f} kg")
    if power is not None:
        if not power["ok"]:
            failures.append(f"供电缆不可行：{power['message']}")
        elif power["mass_per_m"] > cable_unit_weight + 1e-9:
            pending.append(f"供电导体重 {power['mass_per_m']:.3f} kg/m 大于缆绳米重 {cable_unit_weight:g} kg/m："
                           "缆绳米重应包含导体与护套，请改为复合缆的实际米重")
    wind = None
    max_wind = res.get("max_wind")
    if max_wind is not None:
        moor = res.get("mooring")
        wind = availability(params, res["work"]["wind"]["speed_10"],
                            max_wind["speed_10"] if max_wind["scale"] > 0 else 0.0,
                            res["survival"]["wind"]["speed_10"], moor["speed_10"] if moor else None)
    return {"anchor": anchor, "mooring_anchor": mooring_anchor_sizing(params, res), "winch": winch, "power": power,
            "availability": wind, "cable_length_m": length, "failures": failures, "pending": pending, "params": params}
