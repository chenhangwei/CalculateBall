"""可信度分析（与界面无关）：输入误差向结果的传播，以及用一次实测数据反推阻力与净浮力。"""
import random
from dataclasses import dataclass, replace

from aerostat_model import _evaluate_case
from aerostat_physics import KGF_PER_KN, kg_to_kn, kn_to_kg, solve_tether_equilibrium
from aerostat_wind import WindField

# (键, 名称, 默认 ±%, 依据)；均为工程假设，有实测或厂家数据时应改小
PARAMETERS = (
    ("wind", "风速", 10.0, "气象资料与场地差异"),
    ("drag", "本体风阻系数", 15.0, "经验公式，未经风洞标定"),
    ("cable_cd", "缆绳风阻系数", 20.0, "表面状态与涡激振动"),
    ("lift", "毛浮力", 3.0, "容积、纯度、温度"),
    ("mass", "系统总重", 5.0, "制造与胶带、附件偏差"),
    ("cable_break", "缆绳破断力", 10.0, "批次与接头差异"),
    ("film_strength", "膜材强度", 10.0, "批次、老化与接缝差异"),
)
OUTPUTS = (
    ("net_lift", "静净浮力 kgf", 1), ("work_angle", "工作风悬链角 °", 1), ("work_peak", "工作风峰值拉力 kgf", 0),
    ("work_cable_sf", "缆绳安全系数·工作", 2), ("surv_cable_sf", "缆绳安全系数·生存", 2),
    ("work_film_sf", "膜材安全系数·工作", 2),
)
SAMPLES = 200
SEGMENTS = 100


class _TabulatedField:
    """WindField 的查表版本：风压随高度预先制表、线性插值；整体缩放时动压按倍数平方变化。接口与 WindField 相同。"""

    def __init__(self, field, top, points=400):
        self._field, self._factor = field, 1.0
        self._step = max(float(top), 1.0) / points
        heights = [i * self._step for i in range(points + 2)]
        self._mean = [field.pressure(z) for z in heights]
        self._peak = [field.gust(z) * q for z, q in zip(heights, self._mean)]
        self.profile = field.profile

    def _lookup(self, table, z):
        position = max(z, 0.0) / self._step
        index = min(int(position), len(table) - 2)
        return (table[index] + (table[index + 1] - table[index]) * (position - index)) * self._factor

    def pressure(self, z):
        return self._lookup(self._mean, z)

    def peak_pressure(self, z):
        return self._lookup(self._peak, z)

    def gust(self, z):
        return self._field.gust(z)

    def scaled(self, factor):
        other = object.__new__(_TabulatedField)
        other.__dict__.update(self.__dict__)
        other._factor = self._factor * factor ** 2
        other.profile = self.profile.scaled(factor)
        return other


@dataclass
class _Setup:
    inp: object
    res: object
    work: _TabulatedField
    survival: _TabulatedField


def _setup(inp, res):
    cold = inp.field_temp_c - inp.temp_diff_c / 2.0

    def field(profile):
        return _TabulatedField(WindField(profile, inp.altitude, cold, inp.terrain, inp.gust_override,
                                         inp.free_turbulence), inp.target_height)

    return _Setup(inp, res, field(inp.work_wind), field(inp.survival_wind or inp.work_wind))


def _scaled_aero(callback, factor):
    """只缩放阻力面积；配平状态与锚泊接口沿用原回调。"""
    if callback is None:
        return None

    def scaled(q_kpa, net_lift_kn):
        drag, lift, aoa = callback(q_kpa, net_lift_kn)
        return drag * factor, lift, aoa

    for name in ("trimmed", "moored"):
        if hasattr(callback, name):
            setattr(scaled, name, getattr(callback, name))
    return scaled


def _evaluate(setup, factors):
    """factors：{参数键: 倍数}，缺省为 1。返回 (输出字典, 工作风合格, 生存风合格)。"""
    f = {key: factors.get(key, 1.0) for key, *_ in PARAMETERS}
    inp, res = setup.inp, setup.res
    cable = replace(inp.cable, drag_coeff=inp.cable.drag_coeff * f["cable_cd"],
                    breaking_force_kn=inp.cable.breaking_force_kn * f["cable_break"])
    varied = replace(inp, cable=cable, drag_area=inp.drag_area * f["drag"],
                     aero_at_q=_scaled_aero(inp.aero_at_q, f["drag"]),
                     film_strength_n5cm=inp.film_strength_n5cm * f["film_strength"])
    net_kg = res["gas"]["lift_governing_kg"] * f["lift"] - res["mass_total_kg"] * f["mass"]
    net_kn, req = kg_to_kn(net_kg), inp.requirements
    work = _evaluate_case(varied, net_kn, setup.work.scaled(f["wind"]), req.cable_sf, True, SEGMENTS, False,
                          max_extra_kn=res["max_extra_kn"])
    mean = work["mean"]
    survival = _evaluate_case(varied, net_kn, setup.survival.scaled(f["wind"]), req.survival_sf, False, SEGMENTS, False,
                              auto_overpressure_kpa=work["film"]["required_kpa"],
                              fixed_length=mean["cable_length"] if mean["flyable"] else None,
                              max_extra_kn=res["max_extra_kn"])
    outputs = {"net_lift": net_kg, "work_angle": mean["angle_deg"] if mean["flyable"] else 0.0,
               "work_peak": work["peak_tension"] * KGF_PER_KN, "work_cable_sf": work["cable_sf"],
               "surv_cable_sf": survival["cable_sf"], "work_film_sf": work["film"]["sf"]}
    return outputs, work["ok"], survival["ok"]


def _percentile(values, fraction):
    ordered = sorted(values)
    position = fraction * (len(ordered) - 1)
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def uncertainty(inp, res, ranges=None, samples=SAMPLES, progress=None, seed=20240101):
    """ranges：{参数键: ±%}。各参数独立，按以标称值为峰的对称三角分布抽样；随机种子固定，结果可复现。

    返回 {"ranges", "samples", "outputs": [{key,label,digits,nominal,p5,p50,p95}],
          "work_fail", "survival_fail"（不合格比例）, "effects": [{key,label,range,changes{输出键: (低,高)%}}]}。
    结论只反映所列输入误差，不含模型本身遗漏的物理因素。
    """
    spans = {key: max(float((ranges or {}).get(key, default)), 0.0) / 100.0 for key, _, default, _ in PARAMETERS}
    setup = _setup(inp, res)
    nominal, _, _ = _evaluate(setup, {})
    total = samples + 2 * len(PARAMETERS)
    done = 0

    def step():
        nonlocal done
        done += 1
        if progress is not None:
            progress(done, total)

    effects = []
    for key, label, _, _ in PARAMETERS:
        ends = []
        for sign in (-1.0, 1.0):
            ends.append(_evaluate(setup, {key: 1.0 + sign * spans[key]})[0])
            step()
        changes = {}
        for out, _, _ in OUTPUTS:
            base = nominal[out]
            if base and all(end[out] is not None for end in ends):
                changes[out] = tuple(100.0 * (end[out] - base) / abs(base) for end in ends)
        effects.append({"key": key, "label": label, "range": spans[key] * 100.0, "changes": changes})
    effects.sort(key=lambda e: -max((abs(v) for pair in e["changes"].values() for v in pair), default=0.0))

    generator = random.Random(seed)
    rows, work_fail, survival_fail = [], 0, 0
    for _ in range(samples):
        factors = {key: generator.triangular(1.0 - span, 1.0 + span, 1.0) if span > 0 else 1.0
                   for key, span in spans.items()}
        outputs, work_ok, survival_ok = _evaluate(setup, factors)
        rows.append(outputs)
        work_fail += not work_ok
        survival_fail += not survival_ok
        step()
    summary = []
    for key, label, digits in OUTPUTS:
        values = [row[key] for row in rows if row[key] is not None]
        if nominal[key] is None or not values:
            continue
        summary.append({"key": key, "label": label, "digits": digits, "nominal": nominal[key],
                        "p5": _percentile(values, 0.05), "p50": _percentile(values, 0.5),
                        "p95": _percentile(values, 0.95)})
    return {"ranges": {key: span * 100.0 for key, span in spans.items()}, "samples": samples, "outputs": summary,
            "work_fail": work_fail / samples, "survival_fail": survival_fail / samples, "effects": effects}


def calibrate(inp, res, wind_10, tension_kgf, angle_deg, iterations=40):
    """由一次平稳升空的实测值反推本体阻力与净浮力。

    wind_10 为离地 10 m 平均风速，tension_kgf 与 angle_deg 为锚点处缆绳平均拉力和离地角；假定处于目标高度。
    锚点拉力的水平、竖直分量扣除缆绳风阻与自重后即为浮空器处的阻力和向上合力（迭代求解）。
    数据不合理（无解）时返回 None。
    """
    import math

    from aerostat_model import effective_cable_cd
    if wind_10 <= 0 or tension_kgf <= 0 or not 0.0 < angle_deg <= 90.0:
        return None
    field = WindField(inp.work_wind, inp.altitude, inp.field_temp_c, inp.terrain, inp.gust_override, inp.free_turbulence)
    reference = field.profile.speed(10.0)
    if reference <= 0:
        return None
    field = field.scaled(wind_10 / reference)
    cable, height = inp.cable, inp.target_height
    phi = math.radians(angle_deg)
    horizontal, vertical = (tension_kgf / KGF_PER_KN * trig(phi) for trig in (math.cos, math.sin))
    drag, lift = horizontal, vertical + kg_to_kn(cable.unit_weight_kg_m) * height
    solved = None
    for _ in range(iterations):
        solved = solve_tether_equilibrium(lift, max(drag, 0.0), field.pressure, cable.diameter_m,
                                          kg_to_kn(cable.unit_weight_kg_m), height, effective_cable_cd(cable), 200)
        if not solved["flyable"]:
            return None
        error_h, error_v = horizontal - solved["horizontal"], vertical - solved["net_buoyancy"]
        if max(abs(error_h), abs(error_v)) < 1e-6 * (horizontal + vertical):
            break
        drag, lift = drag + error_h, lift + error_v
    if drag <= 0 or lift <= 0:
        return None
    q = field.pressure(height)
    if inp.aero_at_q is not None:
        drag_area, lift_area, _ = inp.aero_at_q(q, res["static_net_kn"])
    else:
        drag_area, lift_area = inp.drag_area, inp.lift_area
    model_lift = res["static_net_kn"] + lift_area * q
    return {"drag_kgf": drag * KGF_PER_KN, "model_drag_kgf": drag_area * q * KGF_PER_KN,
            "drag_ratio": drag / (drag_area * q) if drag_area * q > 0 else None,
            "lift_kgf": kn_to_kg(lift), "model_lift_kgf": kn_to_kg(model_lift),
            "lift_error_kgf": kn_to_kg(lift - model_lift)}
