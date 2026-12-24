"""雨、雪、覆冰增重与空气湿度（与界面无关）。单位：质量 kg，长度 m，另有注明除外。"""
import math
from dataclasses import dataclass, replace

from aerostat_physics import G

ICE_DENSITY = 900.0        # kg/m³（雨凇）
SNOW_SLIDE_DEG = 60.0      # 坡度大于该角度处不积雪
MODES = {"未选择": "unset", "不在雨雪天气使用": "none", "仅地面停放": "ground", "升空与停放": "aloft"}


@dataclass
class WeatherInputs:
    mode: str = "unset"             # 未选择 | 不在雨雪天气使用 | 仅地面停放 | 升空与停放
    rain_film_mm: float = 0.2       # 上半表面平均附着水膜（工程假设）
    snow_depth_cm: float = 2.0      # 清雪前允许的最大积雪厚度
    snow_density: float = 150.0     # kg/m³
    ice_mm: float = 0.0             # 上半表面与缆绳的覆冰厚度


def snow_plan_area(shape, surface_area):
    """能积雪部分的水平投影面积：球体为 S/4，艇身（细长回转体）近似 S/π，扣除陡于 60° 的侧面。"""
    slide = math.sin(math.radians(SNOW_SLIDE_DEG))
    if shape == "sphere":
        return surface_area / 4.0 * slide ** 2
    return surface_area / math.pi * slide


def hull_loads(weather, shape, surface_area):
    """囊体增重 kg：{"rain", "snow", "ice"}。"""
    upper = surface_area / 2.0
    return {"rain": upper * max(weather.rain_film_mm, 0.0),
            "snow": snow_plan_area(shape, surface_area) * max(weather.snow_depth_cm, 0.0) / 100.0
            * max(weather.snow_density, 0.0),
            "ice": upper * max(weather.ice_mm, 0.0) / 1000.0 * ICE_DENSITY}


def iced_cable(cable, ice_mm):
    """均匀覆冰后的缆绳（直径、米重增大，强度不变）。"""
    outer = cable.diameter_m + 2.0 * max(ice_mm, 0.0) / 1000.0
    added = math.pi * (outer ** 2 - cable.diameter_m ** 2) / 4.0 * ICE_DENSITY
    return replace(cable, diameter_m=outer, unit_weight_kg_m=cable.unit_weight_kg_m + added)


def ground_snow_check(weather, shape, surface_area, net_lift_kg, operating_kpa):
    """停放时的积雪、覆冰与净浮力之比；net_lift_kg 为最小净浮力。"""
    loads = hull_loads(weather, shape, surface_area)
    name, mass = max((("积雪", loads["snow"]), ("覆冰", loads["ice"]), ("积水", loads["rain"])), key=lambda x: x[1])
    per_cm = snow_plan_area(shape, surface_area) / 100.0 * max(weather.snow_density, 0.0)
    allowed = net_lift_kg / per_cm if per_cm > 0 and net_lift_kg > 0 else 0.0
    failures, warnings = [], []
    if net_lift_kg > 0 and mass > net_lift_kg:
        failures.append(f"雨雪冰：停放时{name}重 {mass:.0f} kg，超过净浮力 {net_lift_kg:.0f} kgf，囊体会被压向地面")
    snow_kpa = max(weather.snow_depth_cm, 0.0) / 100.0 * max(weather.snow_density, 0.0) * G / 1000.0
    if operating_kpa is not None and snow_kpa > operating_kpa:
        warnings.append(f"雨雪冰：雪压 {snow_kpa * 1000:.0f} Pa 大于运行超压 {operating_kpa * 1000:.0f} Pa，囊顶会凹陷积雪")
    return {"kind": name, "mass_kg": mass, "allowed_snow_cm": allowed, "failures": failures, "warnings": warnings}


def vapour_density_deficit(temp_c, humidity_pct, pressure_kpa):
    """湿空气比同温同压干空气轻的比例 0.378·e/p（Magnus 公式求饱和水汽压）。"""
    humidity = min(max(float(humidity_pct or 0.0), 0.0), 100.0) / 100.0
    if humidity <= 0 or pressure_kpa <= 0:
        return 0.0
    saturation = 0.6112 * math.exp(17.62 * temp_c / (243.12 + temp_c))
    return 0.378 * humidity * saturation / pressure_kpa
