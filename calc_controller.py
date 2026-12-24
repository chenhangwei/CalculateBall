"""计算控制器：读取界面输入 → 组装 DesignInputs → analyze() → 写回界面。球体页与飞艇页共用。"""
import dataclasses
import logging
import math

from PyQt5.QtCore import QTimer

import advanced_dynamics
import aerostat_cutting
import aerostat_drag
import aerostat_tail
import aerostat_thermal
import credibility
import ground_system
import weather_loads
from aerostat_model import (BOTTOM_ANGLE_WARNING_DEG, CableSpec, DesignInputs, MooringSpec, Requirements, RopeStage,
                            analyze, height_regulation_notes, hull_aero_areas, recommend_aerostat_size,
                            resolve_thermal_state, system_failures, unchecked_in_case, unchecked_in_mooring)
from aerostat_physics import (KGF_PER_KN, actual_temperature, aux_ratio_from_fill, calculate_buoyant_lift,
                              calculate_corrected_air_density, kg_to_kn, kn_to_kg, recommend_auxiliary_ratio,
                              recommend_divide_number)
from aerostat_wind import (DEFAULT_UPPER_WIND_SHEAR, MODE_REF10, MODE_TABLE, MODE_TARGET, WindProfile, beaufort_level,
                           beaufort_name, beaufort_text, gradient_height, gust_factor, parse_profile_table)
from Airship import Airship
from Sphere import Sphere

STYLE_OK = "color: #2e7d32; font-weight: bold;"
STYLE_WARN = "color: #ef6c00; font-weight: bold;"
STYLE_BAD = "color: #d32f2f; font-weight: bold;"
INVALID = "数据无效"
GROUNDED = "拖地"

ui = None
_aux_state = {"Sphere": {"manual": False, "updating": False}, "AirShip": {"manual": False, "updating": False}}
_size_state = {
    "Sphere": {"manual": False, "updating": False, "force_write": False},
    "AirShip": {"manual": False, "updating": False, "force_write": False},
}
_timers = {}
_drag_reports = {}
_last = {}
_sweeping = set()


def bind(ui_object):
    global ui
    ui = ui_object


# ---------------------------------------------------------------- 防抖与自动/手动模式
def _schedule(func):
    timer = _timers.get(func)
    if timer is None:
        timer = QTimer()
        timer.setSingleShot(True)
        timer.setInterval(150)
        timer.timeout.connect(func)
        _timers[func] = timer
    timer.start()


def flush_pending():
    """立即执行仍在防抖等待的重算。"""
    for func, timer in list(_timers.items()):
        if timer.isActive():
            timer.stop()
            func()


def _ctext(w, default=""):
    if w is None:
        return default
    import i18n
    return i18n.to_zh(w.currentText())


def SphereCalculateRealTime():
    _schedule(SphereCalculate)


def AirShipCalculateRealTime():
    _schedule(AirShipCalculate)


def SphereAuxRatioManualEdit():
    if not _aux_state["Sphere"]["updating"]:
        _aux_state["Sphere"]["manual"] = True


def AirShipAuxRatioManualEdit():
    if not _aux_state["AirShip"]["updating"]:
        _aux_state["AirShip"]["manual"] = True


def ResetSphereAuxRatioMode():
    _aux_state["Sphere"]["manual"] = False


def ResetAirShipAuxRatioMode():
    _aux_state["AirShip"]["manual"] = False


def aux_manual(prefix):
    return _aux_state[prefix]["manual"]


def set_aux_manual(prefix, manual):
    _aux_state[prefix]["manual"] = bool(manual)


def size_manual(prefix):
    return _size_state[prefix]["manual"]


def set_size_manual(prefix, manual):
    _size_state[prefix]["manual"] = bool(manual)


def _on_size_edited(prefix):
    state = _size_state[prefix]
    if state["updating"]:
        return
    key = "Diameter" if prefix == "Sphere" else "Length"
    field = widget(prefix, key)
    text = field.text().strip() if field is not None else ""
    if text:
        state["manual"] = True
        if prefix == "Sphere":
            ResetSphereAuxRatioMode()
        else:
            ResetAirShipAuxRatioMode()
    else:
        state["manual"] = False


def SphereSizeManualEdit():
    _on_size_edited("Sphere")


def AirShipSizeManualEdit():
    _on_size_edited("AirShip")


def _on_size_editing_finished(prefix):
    key = "Diameter" if prefix == "Sphere" else "Length"
    field = widget(prefix, key)
    if field is not None and not field.text().strip():
        _size_state[prefix]["manual"] = False
        _size_state[prefix]["force_write"] = True
        calculate_now(prefix)


def SphereSizeEditingFinished():
    _on_size_editing_finished("Sphere")


def AirShipSizeEditingFinished():
    _on_size_editing_finished("AirShip")


def apply_recommended_size(prefix):
    """切换为智能初选模式并立即按当前客户负载与环境条件更新尺寸。"""
    _size_state[prefix]["manual"] = False
    _size_state[prefix]["force_write"] = True
    return calculate_now(prefix)


def sync_divide_number(prefix, diameter_m):
    combo = widget(prefix, "DivideNumber")
    if combo is None:
        return
    roll_w = number(prefix, "RollWidth", None)
    sew_w = float(widget(prefix, "SewWidth").currentText()) if widget(prefix, "SewWidth") else 40.0
    rec = None
    if roll_w is not None and roll_w > 0:
        rec = aerostat_cutting.recommend_divide_by_roll_width(diameter_m, roll_w, sew_w)
    target = str(rec if rec is not None else recommend_divide_number(diameter_m))
    if combo.findText(target) < 0:
        combo.addItem(target)
    if combo.currentText() != target:
        combo.blockSignals(True)
        try:
            combo.setCurrentText(target)
        finally:
            combo.blockSignals(False)


def _update_cutting_outputs(prefix, diameter_m, meridian_m, surface_m2, sew_m2, divide_n, sew_width_mm):
    roll_w = number(prefix, "RollWidth", None)
    plan = aerostat_cutting.calculate_cutting_plan(
        diameter_m, meridian_m, surface_m2, sew_m2, divide_n, sew_width_mm, roll_width_m=roll_w
    )
    if plan["roll_width_m"] is None:
        put(prefix, "GoreMaxWidth", f"{plan['blank_gore_width_m']:.3f}（净 {plan['net_gore_width_m']:.3f}）")
        put(prefix, "CuttingPlanSummary", f"单瓣长 {plan['gore_length_m']:.2f} m（输入门幅可算套裁备料）")
    elif not plan["fits_roll"]:
        put(prefix, "GoreMaxWidth",
            f"{plan['blank_gore_width_m']:.3f} > 门幅 {plan['roll_width_m']:.2f}！", STYLE_BAD)
        rec = aerostat_cutting.recommend_divide_by_roll_width(diameter_m, plan["roll_width_m"], sew_width_mm)
        put(prefix, "CuttingPlanSummary", f"超门幅！建议开片数 ≥ {rec} 片", STYLE_BAD)
    else:
        put(prefix, "GoreMaxWidth",
            f"{plan['blank_gore_width_m']:.3f}（占门幅 {plan['width_usage'] * 100:.0f}%）", STYLE_OK)
        put(prefix, "CuttingPlanSummary",
            f"套裁利用率 {plan['nesting_efficiency'] * 100:.0f}% · 备料 {plan['material_buy_area_m2']:.1f}㎡ / {plan['roll_length_m']:.1f}m",
            STYLE_OK)


def _set_auto_size(prefix, key, value):
    field = widget(prefix, key)
    if field is None:
        return
    text = f"{value:.1f}"
    state = _size_state[prefix]
    force = state["force_write"]
    state["force_write"] = False
    if not force and not field.text().strip() and field.hasFocus():
        return
    if field.text().strip() == text:
        return
    state["updating"] = True
    field.blockSignals(True)
    try:
        field.setText(text)
    finally:
        field.blockSignals(False)
        state["updating"] = False


def last(prefix):
    """最近一次成功计算的上下文 {"inp", "res", "geometry", "seq"}；尚未成功计算过则为 None。"""
    return _last.get(prefix)


def calculate_now(prefix):
    """跳过防抖立即计算；返回本次是否成功产生了新结果（输入不完整或有误时为 False）。"""
    func = SphereCalculate if prefix == "Sphere" else AirShipCalculate
    timer = _timers.get(func)
    if timer is not None:
        timer.stop()
    before = _last.get(prefix, {}).get("seq", 0)
    func()
    return _last.get(prefix, {}).get("seq", 0) != before


# ---------------------------------------------------------------- 读写工具
def widget(prefix, name):
    for suffix in ("LineEdit", "ComboBox"):
        found = getattr(ui, f"{prefix}{name}{suffix}", None)
        if found is not None:
            return found
    return None


def put(prefix, name, text, style=None):
    target = widget(prefix, name)
    if target is None:
        return
    if isinstance(text, str):
        import i18n
        target.setProperty("_zh_text", text)
        text = i18n.tr(text)
    target.setText(text)
    if hasattr(target, "setCursorPosition"):
        target.setCursorPosition(0)
    if style is not None:
        _styled[target] = style
        target.setStyleSheet(_themed(style))


_styled = {}      # 控件 → 未按主题转换的结论颜色
_dark = False
_DARK_COLORS = {"#2e7d32": "#81c784", "#ef6c00": "#ffb74d", "#d32f2f": "#ff8a80"}


def _themed(style):
    if _dark:
        for light, dark in _DARK_COLORS.items():
            style = style.replace(light, dark)
    return style


def set_dark(flag):
    """切换主题后重新着色结论文字，深色底上改用较亮的颜色。"""
    global _dark
    _dark = bool(flag)
    for target, style in _styled.items():
        target.setStyleSheet(_themed(style))


def number(prefix, name, default=None, required=False):
    """读取浮点数；留空取 default。"""
    target = widget(prefix, name)
    text = target.text().strip() if target is not None else ""
    if not text:
        if required and default is None:
            raise ValueError(f"{name} 未填写")
        return default
    return float(text)


def ensure_default(prefix, name, value):
    target = widget(prefix, name)
    if target is not None and not target.text().strip():
        target.setText(str(value))


def kgf(force_kn):
    """内部力为 kN，界面统一显示 kgf。"""
    return None if force_kn is None else force_kn * KGF_PER_KN


def fmt(value, digits=2):
    return f"{value:.{digits}f}"


def fmt_or_invalid(valid, value, digits=2):
    return fmt(value, digits) if valid else INVALID


def checked(name):
    box = getattr(ui, name, None)
    return box is None or box.isChecked()


# ---------------------------------------------------------------- 质量清单
EQUIPMENT = ["NetBag", "RotateConnector", "ForceSensor", "Platform", "AirFan", "SafetyValve", "EscapeValve",
             "PowerBoard", "Transformer", "WindMeter", "ControlBox", "InflationPort", "ObservationWindow", "NoseCone"]
ROPES = ["MoorRope1", "MoorRope2", "MoorRope3", "MoorMainRope", "TetherRope1", "TetherRope2", "TetherRope3", "NoseRope"]
ROPE_LABELS = {"MoorRope1": "锚泊支绳1", "MoorRope2": "锚泊支绳2", "MoorRope3": "锚泊支绳3", "MoorMainRope": "锚泊主绳",
               "TetherRope1": "系留支绳1", "TetherRope2": "系留支绳2", "TetherRope3": "系留支绳3", "NoseRope": "头锥拉绳"}
TETHER_STAGES = ["TetherRope3", "TetherRope2", "TetherRope1"]          # 旋转连接器 → 拉点
MOOR_STAGES = ["MoorMainRope", "MoorRope3", "MoorRope2", "MoorRope1"]    # 地锚 → 锚泊拉点
NOSE_STAGES = ["NoseRope"]                                               # 头锥 → 头锥拉绳 → 头锥拉点


def equipment_mass(prefix, name):
    if prefix == "AirShip" and name == "NetBag":
        return 0.0
    box = getattr(ui, f"{prefix}{name}CheckBox", None)
    if box is not None and not box.isChecked():
        return 0.0
    unit = number(prefix, name, 0.0) or 0.0
    quantity = number(prefix, f"{name}Quantity", 1.0)
    return unit * (quantity if quantity is not None else 1.0)


def rope_mass(prefix, name):
    if not checked(f"checkBox_{prefix}{name}Enable"):
        return 0.0
    return (number(prefix, f"{name}Weight", 0.0) or 0.0) * (number(prefix, f"{name}Length", 0.0) or 0.0) \
        * (number(prefix, f"{name}Count", 1.0) or 0.0)


def mass_budget(prefix):
    """返回 (附件质量, 绳组与拉点质量, 系留拉点数量)，并刷新两个汇总框。勾选启用后既计重也参与载荷校核。"""
    accessories = sum(equipment_mass(prefix, name) for name in EQUIPMENT)
    pull_enabled = checked(f"checkBox_{prefix}PullPointEnable")
    pull_count = int(number(prefix, "PullPoint", 0.0) or 0) if pull_enabled else 0
    pull_mass = (number(prefix, "PullPointWeight", 0.0) or 0.0) * pull_count if pull_enabled else 0.0
    for key in ("MoorPullPoint", "NosePullPoint"):
        if checked(f"checkBox_{prefix}{key}Enable"):
            pull_mass += (number(prefix, f"{key}Weight", 0.0) or 0.0) * int(number(prefix, key, 0.0) or 0)
    ropes = pull_mass + sum(rope_mass(prefix, name) for name in ROPES)
    put(prefix, "AccessoryCheckedWeight", fmt(accessories))
    put(prefix, "RopeGroupCheckedWeight", fmt(ropes))
    return accessories, ropes, pull_count


V_BRANCH_ROPES = {"MoorRope1", "MoorRope2", "MoorRope3", "TetherRope1", "TetherRope2", "TetherRope3"}


def _rope_stage(prefix, name):
    enabled = checked(f"checkBox_{prefix}{name}Enable")
    count = int(number(prefix, f"{name}Count", 0.0) or 0) if enabled else 0
    return RopeStage(name, ROPE_LABELS[name], count,
                     kg_to_kn(number(prefix, f"{name}Break", 0.0) or 0.0),
                     legs_per_rope=2 if name in V_BRANCH_ROPES else 1)


def build_rope_system(prefix, radius):
    """系留绳组（旋转连接器 → 支绳3 → 支绳2 → 支绳1）与锚泊工况。仅已勾选的绳组与拉点参与载荷校核。"""
    tether = [_rope_stage(prefix, name) for name in TETHER_STAGES]
    nose = prefix == "AirShip"
    if nose:
        # 飞艇迎风锚泊：头锥 → 头锥拉绳 → 头锥拉点；独立锚泊拉绳组（MoorRope1~3/MoorMainRope/MoorPullPoint）另行保留
        nose_count = int(number(prefix, "NosePullPoint", 0.0) or 0) if checked(f"checkBox_{prefix}NosePullPointEnable") else 0
        nose_pull = RopeStage("NosePullPoint", "头锥拉点", nose_count,
                              kg_to_kn(number(prefix, "NosePullRating", 0.0) or 0.0), True)
        stages = [_rope_stage(prefix, name) for name in NOSE_STAGES] + [nose_pull]
    else:
        moor_count = int(number(prefix, "MoorPullPoint", 0.0) or 0) if checked(f"checkBox_{prefix}MoorPullPointEnable") else 0
        moor_pull = RopeStage("MoorPullPoint", "锚泊拉点", moor_count,
                              kg_to_kn(number(prefix, "MoorPullRating", 0.0) or 0.0), True)
        stages = [_rope_stage(prefix, name) for name in MOOR_STAGES] + [moor_pull]
    terrain = _ctext(widget(prefix, "WindTerrain"))
    height = number(prefix, "MoorHeight", None)
    if height is None:
        height = max(2.0 * radius, 10.0)
    mooring = MooringSpec(
        wind=WindProfile(MODE_REF10, terrain, number(prefix, "TargetHeight", 100.0), speed=number(prefix, "MoorWind", 25.0)),
        mode="nose" if nose else "sphere", height=height, rope_angle_deg=number(prefix, "MoorRopeAngle", 45.0),
        stages=stages)
    return tether, mooring


def rope_topology_notes(prefix):
    """拓扑一致性提示：已启用的拉点数应为对应已启用支绳1 根数的 2 倍（每根支绳1 两端各接一个拉点，拉成 V 形）。"""
    notes = []
    for pull, rope, label in (("PullPoint", "TetherRope1", "系留"), ("MoorPullPoint", "MoorRope1", "锚泊")):
        if not (checked(f"checkBox_{prefix}{pull}Enable") and checked(f"checkBox_{prefix}{rope}Enable")):
            continue
        n_pull = int(number(prefix, pull, 0.0) or 0)
        n_rope = int(number(prefix, f"{rope}Count", 0.0) or 0)
        if n_pull > 0 and n_rope > 0 and n_pull != 2 * n_rope:
            notes.append(f"{label}拉点 {n_pull} 个，与{ROPE_LABELS[rope]} {n_rope} 根不匹配（应为 2 × {n_rope} = {2 * n_rope} 个）")
    return notes


# ---------------------------------------------------------------- 风、缆绳与要求
def resolve_upper_shear(mode, terrain, target_height, manual_shear):
    """留空(None) = 自动：目标高度超过梯度风高度时自动切换为默认高空风切变率；填数值则手动覆盖。"""
    if manual_shear is not None:
        return manual_shear
    zg = gradient_height(terrain)
    if mode != MODE_TABLE and zg is not None and target_height > zg + 1e-6:
        return DEFAULT_UPPER_WIND_SHEAR
    return 0.0


def build_wind(prefix, terrain, target_height):
    mode = widget(prefix, "WindMode").currentIndex()
    work_speed = number(prefix, "WindPressure", 10.0)
    survival_speed = number(prefix, "SurvivalWind", 20.0)
    upper_shear = resolve_upper_shear(mode, terrain, target_height, number(prefix, "UpperWindShear", None))
    if mode == MODE_TABLE:
        work = WindProfile(MODE_TABLE, terrain, target_height, table=parse_profile_table(widget(prefix, "WindTable").text()))
        survival_text = widget(prefix, "SurvivalWindTable").text().strip()
        survival = WindProfile(MODE_TABLE, terrain, target_height,
                               table=parse_profile_table(survival_text)) if survival_text else work
    else:
        work = WindProfile(mode, terrain, target_height, speed=work_speed, upper_shear=upper_shear)
        survival = WindProfile(mode, terrain, target_height, speed=survival_speed, upper_shear=upper_shear)
    return work, survival


def drag_report(prefix):
    """最近一次风阻系数选型的结果与输入环境（供选型对话框使用）。"""
    return _drag_reports.get(prefix)


def resolve_drag(prefix, kind, diameter, length=None, surface=None, volume=None, frontal=None):
    """按选型模型给出本体风阻系数（参考面积 = 迎风投影面积 frontal）；风阻系数输入框留空 = 自动，填数值 = 手动覆盖。

    同时显示阻力面积 CD·A 与体积基准系数 CD,V：CD 以迎风面积归一化，艇越胖迎风面积越大、CD 可能越小，
    但实际风阻 ∝ CD·A，比较不同外形应看 CD·A 或 CD,V。
    """
    altitude = number(prefix, "Altitude", 100.0)
    height = number(prefix, "TargetHeight", 100.0)
    field_temp = number(prefix, "GroundTemperature", 20.0)
    work, _ = build_wind(prefix, _ctext(widget(prefix, "WindTerrain")), height)
    speed = work.speed(height)
    z_abs = altitude + height
    density = calculate_corrected_air_density(z_abs, altitude, field_temp)
    temp = actual_temperature(z_abs, altitude, field_temp)
    q = 0.5 * density * speed * speed
    fitting = number(prefix, "FittingDrag", None)
    overpressure = number(prefix, "OverPressure", None)
    if kind == "sphere":
        result = aerostat_drag.sphere_design(diameter, speed, density, temp, fitting, overpressure, q)
    else:
        ks = number(prefix, "SurfaceRoughness", 0.3)
        result = aerostat_drag.airship_design(length, diameter, surface, volume, speed, density, temp, ks, fitting,
                                              overpressure, q)
    manual = number(prefix, "DragCoefficient", None)
    used = result.cd if manual is None else manual
    outside = manual is not None and not result.low <= manual <= result.high
    put(prefix, "DragUsed", fmt(used, 3) + ("（手动）" if manual is not None else "（自动）"),
        STYLE_WARN if outside else "")
    put(prefix, "DragRange", f"{result.low:.3f} ～ {result.high:.3f}")
    if frontal is None:
        frontal = math.pi * diameter * diameter / 4.0
    drag_area = used * frontal
    cd_volume = drag_area / volume ** (2.0 / 3.0) if volume else None
    put(prefix, "DragArea", fmt(drag_area, 2))
    put(prefix, "DragVolumeCd", fmt(cd_volume, 4) if cd_volume is not None else "")
    _drag_reports[prefix] = {"result": result, "used": used, "manual": manual, "kind": kind, "diameter": diameter,
                             "frontal": frontal, "drag_area": drag_area, "cd_volume_used": cd_volume,
                             "length": length, "surface": surface, "volume": volume, "speed": speed,
                             "density": density, "temp": temp, "ks": number(prefix, "SurfaceRoughness", 0.3),
                             "q": q, "overpressure": overpressure}
    return used


def build_cable_and_requirements(prefix):
    viv_widget = widget(prefix, "CableVivMode")
    viv_text = _ctext(viv_widget)
    if "VIV" in viv_text:
        viv_mode = "bare_viv"
    elif "导流" in viv_text:
        viv_mode = "faired"
    else:
        viv_mode = "none"
    cable = CableSpec(
        diameter_m=number(prefix, "CableDiameter", 5.0) / 1000.0,
        unit_weight_kg_m=number(prefix, "CableUnitWeight", 0.026),
        drag_coeff=number(prefix, "CableDragCoeff", 1.2),
        breaking_force_kn=kg_to_kn(number(prefix, "CableBreakingForce", 0.0)),
        strength_factor=number(prefix, "CableStrengthFactor", 0.8),
        viv_mode=viv_mode, break_elongation_pct=number(prefix, "CableElongation", 3.5),
    )
    requirements = Requirements(
        cable_sf=number(prefix, "RequiredSafetyFactor", 4.0),
        film_sf=number(prefix, "ReqFilmSF", 4.0),
        survival_sf=number(prefix, "SurvivalSF", 2.5),
        min_angle_deg=number(prefix, "MinAngle", 45.0),
        max_drift_m=number(prefix, "MaxDrift", 0.0),
        max_pitch_deg=number(prefix, "MaxPitch", 0.0),
        survival_min_height_m=number(prefix, "SurvMinHeight", 0.0),
        overpressure_k=number(prefix, "OverPressureK", 1.2),
    )
    return cable, requirements


def common_inputs(prefix, geometry, shape, fixed_mass, drag_area, lift_area, film_unit_weight, max_radius):
    altitude = number(prefix, "Altitude", 100.0)
    height = number(prefix, "TargetHeight", 100.0)
    terrain = _ctext(widget(prefix, "WindTerrain"))
    work, survival = build_wind(prefix, terrain, height)
    cable, requirements = build_cable_and_requirements(prefix)
    gust_text = widget(prefix, "GustFactor").text().strip()
    overpressure = number(prefix, "OverPressure", None)
    aux_film = number(prefix, "AuxiliaryFilmUnitWeight", film_unit_weight)
    ratio_text = widget(prefix, "AuxiliaryAirbagRatio").text()
    fill_end = number(prefix, "FillEndTarget", None)
    if fill_end is not None and not 0.0 < fill_end <= 1.0:
        raise ValueError("末期充盈度应在 0～1 之间")
    fill_text = widget(prefix, "FillFraction").text().strip()
    fill_fraction = float(fill_text) if fill_text else None
    if fill_fraction is not None and not 0.0 < fill_fraction <= 1.0:
        raise ValueError("气体充盈度应在 0～1 之间")
    tether_stages, mooring = build_rope_system(prefix, max_radius)
    sh_widget = widget(prefix, "AutoSuperheat")
    sh_text = _ctext(sh_widget)
    auto_superheat = "自动热平衡" in sh_text
    alpha_solar, emissivity_ir, transmittance_solar = 0.22, 0.85, 0.08
    if "银色" in sh_text:
        alpha_solar, emissivity_ir, transmittance_solar = 0.16, 0.30, 0.00
    elif "浅灰" in sh_text:
        alpha_solar, emissivity_ir, transmittance_solar = 0.35, 0.88, 0.03
    elif "深色" in sh_text:
        alpha_solar, emissivity_ir, transmittance_solar = 0.60, 0.90, 0.00
    albedo_widget = widget(prefix, "SurfaceAlbedo")
    albedo_text = _ctext(albedo_widget)
    surface_albedo = aerostat_thermal.SURFACE_ALBEDO_PRESETS.get(albedo_text, 0.20)
    solar_irradiance = number(prefix, "SolarIrradiance", 950.0)
    thermal_wind = number(prefix, "ThermalWind", 0.8)
    return DesignInputs(
        shape=shape, volume=geometry["volume"], surface_area=geometry["surface"], max_radius=max_radius,
        aux_geometry=geometry["aux_geometry"], aux_unit_weight=aux_film, fixed_mass=fixed_mass,
        drag_area=drag_area, lift_area=lift_area, altitude=altitude, target_height=height,
        field_temp_c=number(prefix, "GroundTemperature", 20.0), temp_diff_c=number(prefix, "TempDiff", 0.0),
        gas_type=_ctext(widget(prefix, "GasType")), purity=number(prefix, "GasPurity", 99.0),
        superheat_k=number(prefix, "GasTemperature", 0.0), aux_ratio=float(ratio_text) if ratio_text.strip() else 0.2,
        fill_fraction=fill_fraction, fill_end_target=fill_end, fill_temp_c=number(prefix, "FillTemperature", None),
        climb_speed=number(prefix, "ClimbSpeed", 1.0),
        leakage_rate=number(prefix, "HeliumLeakageRate", 0.0), stay_days=number(prefix, "StayDays", 0.0),
        purity_decay_per_day=number(prefix, "PurityDecay", 0.0), work_wind=work, survival_wind=survival,
        terrain=terrain, gust_override=float(gust_text) if gust_text else None,
        free_turbulence=number(prefix, "FreeTurbulence", 0.07), cable=cable, requirements=requirements,
        film_strength_n5cm=number(prefix, "FilmStrength", 0.0), seam_efficiency=number(prefix, "SeamEfficiency", 0.7),
        overpressure_kpa=(overpressure / 1000.0) if overpressure is not None else None,
        pull_points=0, bridle_v_angle_deg=number(prefix, "BridleAngle", 30.0),
        pending_notes=height_regulation_notes(height, 2.0 * max_radius, geometry["volume"],
                                              _ctext(widget(prefix, "RapidDeflation")) == "已配备"),
        load_nonuniformity=number(prefix, "LoadNonUniformity", 1.25),
        pull_point_rating_kn=kg_to_kn(number(prefix, "PullRating", 0.0)),
        tether_stages=tether_stages, mooring=mooring, rope_strength_factor=cable.strength_factor,
        auto_superheat=auto_superheat, film_alpha_solar=alpha_solar, film_emissivity_ir=emissivity_ir,
        film_transmittance_solar=transmittance_solar, solar_irradiance_w_m2=solar_irradiance,
        surface_albedo=surface_albedo, thermal_wind_m_s=thermal_wind,
        bridle_fore_angle_deg=number(prefix, "BridleForeAngle", None),
        bridle_aft_angle_deg=number(prefix, "BridleAftAngle", None),
        fan_q_max_m3_h=number(prefix, "FanQMax", None),
        fan_p_max_kpa=(lambda v: None if v is None else v / 1000.0)(number(prefix, "FanPMax", None)),
        bottle_pressure_mpa=number(prefix, "BottlePressure", 14.0),
        fill_loss_pct=number(prefix, "FillLossPct", 5.0),
        ground=ground_inputs(prefix),
        valve_diameter_m=(lambda v: v / 1000.0 if v else None)(number(prefix, "ValveDiameter", None)),
        valve_count=int(number(prefix, "ValveCount", 1)),
        humidity_pct=number(prefix, "Humidity", 70.0), weather=weather_inputs(prefix),
        yarns_per_cm=number(prefix, "YarnDensity", 10.0), slit_limit_mm=number(prefix, "SlitLimit", 25.0),
    )


def weather_inputs(prefix):
    return weather_loads.WeatherInputs(
        mode=weather_loads.MODES.get(_ctext(widget(prefix, "WeatherMode")), "unset"),
        rain_film_mm=number(prefix, "RainFilm", 0.2), snow_depth_cm=number(prefix, "SnowDepth", 2.0),
        snow_density=number(prefix, "SnowDensity", 150.0), ice_mm=number(prefix, "IceThickness", 0.0))


def _show_measurement(prefix, inp, res):
    wind, tension, angle = (number(prefix, name, None) for name in ("MeasWind", "MeasTension", "MeasAngle"))
    if not (wind and tension and angle):
        put(prefix, "MeasResult", "填写三项实测值后给出")
        return
    fit = credibility.calibrate(inp, res, wind, tension, angle)
    if fit is None or fit["drag_ratio"] is None:
        put(prefix, "MeasResult", "实测数据与缆绳参数不相容，无法反推，请核对单位和测量位置", STYLE_WARN)
        return
    drag = _drag_reports.get(prefix) or {}
    cd = f"，相当于风阻系数 {drag['used'] * fit['drag_ratio']:.3f}" if prefix == "Sphere" and drag.get("used") else ""
    text = (f"实测阻力为模型的 {fit['drag_ratio']:.2f} 倍{cd}；向上合力比模型{'多' if fit['lift_error_kgf'] >= 0 else '少'} "
            f"{abs(fit['lift_error_kgf']):.0f} kgf")
    if not 0.5 <= fit["drag_ratio"] <= 2.0:
        text += "。偏差过大，请先核对单位、测量位置和是否处于目标高度，再考虑修正模型"
    close = abs(fit["drag_ratio"] - 1.0) <= 0.15 and abs(fit["lift_error_kgf"]) <= 0.1 * abs(fit["model_lift_kgf"])
    put(prefix, "MeasResult", text, STYLE_OK if close else STYLE_WARN)


def _show_hull_safety(prefix, inp, res):
    """排气阀、压力系统故障、裂口容限与雨雪冰。"""
    valve = res["valve"]
    needed = valve["required_diameter_m"]
    if needed is None:
        put(prefix, "ValveRequired", "—")
    elif valve["ok"] is None:
        put(prefix, "ValveRequired", f"需排 {valve['q_req_m3_h']:.0f} m³/h：{valve['count']} 个 ≥ Ø{needed * 1000:.0f} mm")
    else:
        put(prefix, "ValveRequired", f"{'满足' if valve['ok'] else '不足'}：可排 {valve['q_avail_m3_h']:.0f} / "
                                     f"需 {valve['q_req_m3_h']:.0f} m³/h", STYLE_OK if valve["ok"] else STYLE_BAD)
    faults = res["faults"]
    if faults is None:
        put(prefix, "FaultFanOff", "—")
        put(prefix, "FaultValveStuck", "—")
    else:
        put(prefix, "FaultFanOff",
            f"下降 {faults['descent_margin_m']:.0f} m 或降温 {faults['cooling_margin_k']:.1f} K")
        put(prefix, "FaultValveStuck", "未输入膜材强度" if faults["climb_margin_m"] is None
            else f"上升 {faults['climb_margin_m']:.0f} m 或升温 {faults['heating_margin_k']:.0f} K",
            STYLE_WARN if faults["warnings"] else "")
        widget(prefix, "FaultValveStuck").setToolTip("\n".join(faults["warnings"]))
    tear = res["tear"]
    if tear is None:
        put(prefix, "TearSlit", "未输入膜材强度")
    else:
        put(prefix, "TearSlit", f"{'> ' if tear['capped'] else ''}{tear['critical_mm']:.0f}",
            STYLE_WARN if tear["critical_mm"] < inp.slit_limit_mm else STYLE_OK)
    weather = res["weather"]
    if weather["ground"] is None:
        put(prefix, "WeatherSummary", "未选择使用范围" if weather["mode"] == "unset" else "不在雨雪天气使用",
            STYLE_WARN if weather["mode"] == "unset" else "")
        put(prefix, "SnowAllowed", "—")
        return
    ground = weather["ground"]
    parts = [f"停放{ground['kind']} {ground['mass_kg']:.0f} kg"]
    parts += [f"升空{row['kind']} {row['mass_kg']:.0f} kg " + ("可升空" if row["flyable"] else "拖地")
              for row in weather["aloft"]]
    style = STYLE_BAD if weather["failures"] else (STYLE_WARN if weather["warnings"] else STYLE_OK)
    verdict = "不合格" if weather["failures"] else "满足"
    put(prefix, "WeatherSummary", f"{verdict}：停放{ground['kind']} {ground['mass_kg']:.0f} kg"
        + (f"，升空增重 {max(r['mass_kg'] for r in weather['aloft']):.0f} kg" if weather["aloft"] else ""), style)
    widget(prefix, "WeatherSummary").setToolTip("\n".join(parts + weather["failures"] + weather["warnings"]))
    put(prefix, "SnowAllowed", fmt(ground["allowed_snow_cm"], 1))


def ground_inputs(prefix):
    def optional(name):
        return number(prefix, name, None)

    return ground_system.GroundInputs(
        friction=number(prefix, "GroundFriction", 0.5), sliding_sf=number(prefix, "AnchorSlidingSF", 1.5),
        uplift_sf=number(prefix, "AnchorUpliftSF", 1.5), anchor_capacity_kgf=optional("AnchorCapacity"),
        chosen_deadweight_kg=optional("ChosenDeadweight"), winch_sf=number(prefix, "WinchSF", 1.5),
        brake_sf=number(prefix, "BrakeSF", 1.5), haul_speed=number(prefix, "ClimbSpeed", 1.0),
        winch_efficiency=number(prefix, "WinchEfficiency", 0.7), drum_ratio=number(prefix, "DrumRatio", 20.0),
        spare_length_pct=number(prefix, "SpareLength", 10.0), chosen_winch_pull_kgf=optional("ChosenWinchPull"),
        load_power_w=optional("LoadPower"), supply_voltage=optional("SupplyVoltage"),
        max_drop_pct=number(prefix, "MaxVoltDrop", 10.0), section_mm2=optional("ConductorSection"),
        mean_wind_10=optional("MeanWindSpeed"), weibull_k=number(prefix, "WeibullK", 2.0),
                service_years=number(prefix, "ServiceYears", 3.0),
    )


def _show_ground(prefix, res):
    data = res.get("ground")
    if data is None:
        return
    anchor, winch, power, wind = data["anchor"], data["winch"], data["power"], data["availability"]
    put(prefix, "AnchorDeadweight", f"{anchor['deadweight_kg']:.0f}（控制：{anchor['governing']}）")
    put(prefix, "AnchorConcrete", fmt(anchor["concrete_m3"], 2))
    put(prefix, "ScrewAnchorCount", f"{anchor['screw_anchor_count']} 根" if anchor["screw_anchor_count"]
        else "填单根承载力后给出")
    moor = data["mooring_anchor"]
    if moor is None:
        put(prefix, "MooringAnchorOut", "—")
    else:
        screws = f"，或地锚 {moor['screw_anchor_count']} 根" if moor["screw_anchor_count"] else ""
        mast = f"；塔架水平力 {moor['mast_load_kgf']:.0f} kgf" if moor["mast_load_kgf"] is not None else ""
        put(prefix, "MooringAnchorOut",
            f"{moor['count']} 处 × 配重 {moor['deadweight_kg']:.0f} kg{screws}{mast}")
    put(prefix, "WinchPull", fmt(winch["rated_pull_kgf"], 0))
    put(prefix, "WinchBrake", fmt(winch["brake_kgf"], 0))
    put(prefix, "WinchPower", fmt(winch["power_kw"], 2))
    put(prefix, "DrumSize", f"Ø{winch['drum_diameter_mm']:.0f}×{winch['drum_width_mm']:.0f} mm · "
                            f"{winch['layers']} 层 · 挡边 Ø{winch['flange_diameter_mm']:.0f} · 容绳 {winch['rope_length_m']:.0f} m")
    if power is None:
        for name in ("PowerSection", "PowerElectric", "PowerMass"):
            put(prefix, name, "—")
    else:
        style = STYLE_OK if power["ok"] else STYLE_BAD
        put(prefix, "PowerSection", "无可行截面" if power["section_mm2"] is None
            else f"{power['section_mm2']:g}" + ("（自动）" if power["auto"] else ""), style)
        put(prefix, "PowerElectric", power["message"] if power["current_a"] is None
            else f"{power['current_a']:.2f} A · 压降 {power['drop_pct']:.1f}% · 线损 {power['loss_w']:.0f} W", style)
        put(prefix, "PowerMass", "—" if power["mass_kg"] is None
            else f"{power['mass_kg']:.1f} kg（{power['mass_per_m']:.3f} kg/m）")
    if wind is None:
        put(prefix, "Availability", "填场地年平均风速后给出")
        put(prefix, "StormHours", "—")
    else:
        put(prefix, "Availability",
            f"{wind['days']:.0f} 天（风速 ≤ {wind['limit_v10']:.1f} m/s（{beaufort_level(wind['limit_v10'])}级）的时间占 {wind['fraction']:.1%}）")
        mooring = "" if wind["hours_over_mooring"] is None else f"，超锚泊风 {wind['hours_over_mooring']:.2g} h/年"
        put(prefix, "StormHours", f"超生存风 {wind['hours_over_survival']:.2g} h/年{mooring}")
    dynamics = res.get("dynamics") or {}
    parts = []
    for key, name in (("work", "工作风"), ("survival", "生存风")):
        response = dynamics.get(key)
        if response:
            parts.append(f"{name}：周期 {response['period_s']:.1f} s，放大 {response['factor']:.2f}"
                         + ("，缆绳会松弛" if (response["elastic"] or {}).get("slack") else "")
                         + ("，会被压到地面" if (response["elastic"] or {}).get("touchdown") else ""))
    put(prefix, "GustResponse", "；".join(parts) if parts else "无法悬浮，未计算")
    fatigue = res.get("fatigue")
    if fatigue is None:
        put(prefix, "FatigueLife", "需要破断力、场地年平均风速，且工作风可升空")
    else:
        years = fatigue["life_years"]
        put(prefix, "FatigueLife", ("> 100 年" if years > 100 else f"{years:.1f} 年")
            + f"（要求 ≥ {fatigue['required_years']:g} 年，不含弯曲疲劳）", STYLE_OK if fatigue["ok"] else STYLE_WARN)


def leak_ratio_of(inp):
    """滞空期间氦气逸出体积 ÷ 总容积。"""
    if inp.volume <= 0:
        return 0.0
    return inp.surface_area * max(inp.leakage_rate, 0.0) * max(inp.stay_days, 0.0) / inp.volume


def explicit_fill(inp):
    """用户指定的初始充盈度（手填或由末期充盈度反推）；未指定返回 None。"""
    if inp.fill_end_target is not None:
        return min(min(max(inp.fill_end_target, 0.01), 1.0) + leak_ratio_of(inp), 1.0)
    return inp.fill_fraction


def update_auto_aux_ratio(prefix, altitude, height, temp, temp_diff, superheat, fill_temp=None, leak_ratio=0.0,
                          fill=None, margin=0.05, night_supercool_k=0.0, extra_ratio=0.0):
    """未手动修改时自动设定副气囊比例：指定了充盈度 → 1 − 充盈度 + 余量；否则按高度、温差、过热/过冷、逸出量与充氦尾翼推荐。"""
    state = _aux_state[prefix]
    if state["manual"]:
        return
    if fill is not None:
        ratio = aux_ratio_from_fill(fill, margin)
        ratio = math.ceil(ratio * 100.0 - 1e-9) / 100.0
    else:
        recommended = recommend_auxiliary_ratio(
            altitude, height, temp, temp_diff, superheat, fill_temp, leak_ratio,
            night_supercool_k=night_supercool_k, extra_ratio=extra_ratio,
        )
        ratio = min(math.ceil(recommended * 100.0 - 1e-9) / 100.0, 0.8)
    state["updating"] = True
    widget(prefix, "AuxiliaryAirbagRatio").setText(fmt(min(ratio, 0.95)))
    state["updating"] = False


# ---------------------------------------------------------------- 结果显示
def _sf_style(value, required):
    return STYLE_OK if value is not None and value >= required else STYLE_BAD


def _text_or_dash(value, digits=2, empty="—"):
    return fmt(value, digits) if value is not None else empty


def _conclusion(result_case, extra_warnings, missing_notes, extra_failures=()):
    failures = list(extra_failures) + list(result_case["failures"])
    if failures:
        return "不合格：" + "；".join(failures), STYLE_BAD
    notes = list(extra_warnings) + list(result_case["warnings"])
    if missing_notes:
        text = "待完善：" + "；".join(missing_notes)
        return text + ("（注意：" + "；".join(notes) + "）" if notes else ""), STYLE_WARN
    if notes:
        return "合格（注意：" + "；".join(notes) + "）", STYLE_WARN
    return "合格", STYLE_OK


def wind_level_tip(prefix, name, speed_10, where):
    """在风速框的悬停提示末尾追加当前风速对应的风力等级（风级按离地 10 m 定义）。"""
    target = widget(prefix, name)
    if target is None:
        return
    _append_tip(prefix, name, f"{where}等效离地 10 m 风速 {speed_10:.1f} m/s = {beaufort_text(speed_10)}")


def _append_tip(prefix, name, extra):
    """在固定悬停提示末尾追加一行随计算变化的说明（固定部分保存在 baseTip 属性中）。"""
    target = widget(prefix, name)
    base = target.property("baseTip")
    if base is None:
        base = target.toolTip()
        target.setProperty("baseTip", base)
    if base.endswith("</div>"):
        target.setToolTip(base[:-6] + f"<br><b>{extra}</b></div>")
    else:
        target.setToolTip(f"{base}\n{extra}")


def _put_stages(prefix, rows, keys):
    """逐级绳组结果：“载荷 kgf · SF 安全系数”；未勾选显示未启用，勾选但数量为 0 显示未设置。"""
    by_key = {row["key"]: row for row in rows}
    for key in keys:
        row = by_key.get(key)
        if row is None:
            empty = "未启用" if not checked(f"checkBox_{prefix}{key}Enable") else "未设置（数量为 0）"
            put(prefix, f"{key}Load", empty)
        elif row["sf"] is None:
            put(prefix, f"{key}Load", f"{kgf(row['load']):.1f} kgf（未输入破断力）", STYLE_WARN)
        else:
            put(prefix, f"{key}Load", f"{kgf(row['load']):.1f} kgf · SF {row['sf']:.2f}",
                _sf_style(row["sf"], row["required"]))


def _show_mooring(prefix, moor, req):
    if moor is None:
        return
    put(prefix, "MoorSpeed", fmt(moor["speed"], 1))
    wind_level_tip(prefix, "MoorSpeed", moor["speed_10"], "锚泊风：")
    wind_level_tip(prefix, "MoorWind", moor["speed_10"], "锚泊风：")
    put(prefix, "MoorPressure", fmt(moor["pressure_kpa"] * moor["gust"] * 1000.0, 1))
    put(prefix, "MoorNetLift", fmt(kgf(moor["net_lift"]), 1), STYLE_OK if moor["net_lift"] > 0 else STYLE_WARN)
    put(prefix, "MoorDrag", fmt(kgf(moor["drag"]), 1))
    put(prefix, "MoorAeroLift", fmt(kgf(moor["aero_lift"]), 1))
    put(prefix, "MoorMainTension", _text_or_dash(kgf(moor["main_tension"]), 1))
    if moor["mode"] == "sphere" and moor["taut"] is not None:
        text = f"{moor['taut']}/{moor['main_count']} 根张紧；风向 {moor['direction_deg']:.0f}°"
        put(prefix, "MoorTaut", text + ("；贴地" if moor["contact"] else ""), STYLE_WARN if moor["contact"] else "")
    elif moor["mode"] == "sphere":
        put(prefix, "MoorTaut", "—")
    _put_stages(prefix, moor["stages"], NOSE_STAGES if moor["mode"] == "nose" else MOOR_STAGES)
    pull = moor["pull"]
    put(prefix, "MoorPullLoad", _text_or_dash(kgf(pull["load"]), 1, empty="未设拉点（拉点·绳组）"))
    put(prefix, "MoorPullSF", _text_or_dash(pull["sf"], empty="未设拉点（拉点·绳组）" if pull["load"] is None else "未输入（拉点·绳组）"),
        _sf_style(pull["sf"], req.survival_sf) if pull["sf"] is not None else STYLE_WARN)
    text, style = _conclusion(moor, [], unchecked_in_mooring(moor))
    put(prefix, "MoorConclusion", text, style)
    widget(prefix, "MoorConclusion").setToolTip(text)



def show_results(prefix, inp, res, geometry):
    gas, work, survival, max_wind = res["gas"], res["work"], res["survival"], res["max_wind"]
    req = inp.requirements

    put(prefix, "Volume", fmt(geometry["volume"]))
    put(prefix, "WindwardArea", fmt(geometry["windward"]))
    put(prefix, "SewArea", fmt(geometry["sew"]))
    put(prefix, "FilmWeight", fmt(geometry["film_mass"]))
    for name in ("Area", "SurfaceArea"):
        put(prefix, name, fmt(geometry["surface"]))
    put(prefix, "FillUsed", fmt(gas["fill_fraction"], 3))
    put(prefix, "FillVolume", fmt(gas["initial_gas_volume"]))
    put(prefix, "TargetFill", fmt(gas["fill_target_raw"], 3), STYLE_BAD if gas["alarms"] else "")
    put(prefix, "FillRecommended", fmt(gas["fill_recommended"], 3))
    put(prefix, "FillEnd", fmt(gas["fill_end"], 3), STYLE_WARN if inp.stay_days > 0 and gas["leak_volume"] > 0 else "")
    put(prefix, "TargetFillEnd", fmt(gas["fill_target_end_raw"], 3), STYLE_WARN if inp.stay_days > 0 and gas["leak_volume"] > 0 else "")
    put(prefix, "AuxAirCold", fmt(gas["aux_air_cold"]))
    put(prefix, "AuxFlow", fmt(gas["aux_flow_m3_min"] * 60.0, 0))
    _show_hull_safety(prefix, inp, res)
    _show_measurement(prefix, inp, res)
    fan = res.get("ballonet_fan")
    fan_tip = ""
    if fan is not None and (fan["q_req_m3_h"] > 0 or fan["fan_ok"] is False):
        cool_q = fan.get("q_req_cooling_m3_h", 0.0)
        advice = (f"建议 Pmax ≥ {fan['recommended_p_max_kpa'] * 1000:.0f} Pa，"
                  f"单台 Qmax ≥ {fan['recommended_q_max_m3_h']:.0f} m³/h")
        if fan.get("q_avail_m3_h") is not None:
            if fan["q_avail_m3_h"] <= 0:
                text = f"不足：静压 {fan['p_max_kpa'] * 1000:.0f} ≤ 超压 {fan['operating_kpa'] * 1000:.0f} Pa"
                reason = "风机最大静压不高于气囊运行超压，吹不进气"
            else:
                text = (f"{'满足' if fan['fan_ok'] else '不足'}：出风 {fan['q_avail_m3_h']:.0f} / "
                        f"需 {fan['q_req_m3_h']:.0f} m³/h")
                reason = f"最大安全下降速度 {fan['max_safe_descent_m_s']:.2f} m/s"
            put(prefix, "FanRecommend", text, STYLE_OK if fan["fan_ok"] else STYLE_BAD)
            fan_tip = (f"{text}\n{reason}\n"
                       f"需求 = 下降补气 {fan['q_req_descent_m3_h']:.0f} + 过云骤冷 {cool_q:.0f} m³/h\n"
                       f"运行超压下出风量按 Qmax·√(1 − 超压/Pmax) 估算\n{advice}")
        else:
            put(prefix, "FanRecommend",
                f"建议 Q≥{fan['recommended_q_max_m3_h']:.0f} m³/h @ P≥{fan['recommended_p_max_kpa'] * 1000:.0f} Pa"
                + (f"（含骤冷 {cool_q:.0f}）" if cool_q > 1.0 else ""))
    else:
        put(prefix, "FanRecommend", "—")
    widget(prefix, "FanRecommend").setToolTip(fan_tip)
    thermal = res.get("thermal")
    if thermal is not None:
        put(prefix, "ThermalSummary",
            f"日 {thermal['day_superheat_k']:+.1f} K / 夜 {thermal['night_supercool_k']:+.1f} K · 膜顶 {thermal['film_max_temp_c']:.1f} ℃",
            STYLE_WARN if thermal["day_superheat_k"] >= 18.0 or thermal["film_max_temp_c"] >= 65.0 else STYLE_OK)
    else:
        put(prefix, "ThermalSummary", f"手动超温 {inp.superheat_k:+.1f} K（未计夜间过冷）")
    hc = res.get("helium_charge")
    if hc is not None:
        tail_note = f"（含尾翼 {hc['extra_gas_volume_m3']:.1f}）" if hc["extra_gas_volume_m3"] > 0.05 else ""
        put(prefix, "PrechargeVolume",
            f"现场 {hc['fill_volume_site_m3']:.1f} m³{tail_note} · {hc['fill_volume_nm3']:.1f} Nm³ ({hc['fill_volume_sm3']:.1f} Sm³) · {hc['fill_mass_kg']:.1f} kg")
        put(prefix, "BottleYield",
            f"现场 {hc['bottle_usable_site_m3']:.2f} m³/瓶 · {hc['bottle_usable_nm3']:.2f} Nm³/瓶 (Z={hc['bottle_z_full']:.3f})")
        makeup_note = f" + 滞空补气 {hc['makeup_bottles']} 瓶" if hc["makeup_bottles"] > 0 else ""
        put(prefix, "BottleCount",
            f"{hc['bottles_required']} 瓶（精确 {hc['bottles_exact']:.1f} · 钢瓶毛重 {hc['cylinder_gross_weight_kg']:.0f} kg{makeup_note}）",
            STYLE_OK)
    else:
        put(prefix, "PrechargeVolume", "—（热空气无需高压气瓶）")
        put(prefix, "BottleYield", "—")
        put(prefix, "BottleCount", "—")
    put(prefix, "AuxAirTarget", fmt(gas["aux_air_target"]))
    put(prefix, "AuxExchange", fmt(gas["aux_exchange"]))
    put(prefix, "AuxiliaryAirbagHeight", fmt(gas["aux_height"]))
    put(prefix, "AuxiliaryAirbagVolume", fmt(gas["aux_volume"]))
    put(prefix, "AuxiliaryAirbagArea", fmt(gas["aux_area"]))
    put(prefix, "AuxiliaryAirbagWeight", fmt(gas["aux_mass"]))
    put(prefix, "TotalEscapeVolume", fmt(gas["leak_volume"], 4))
    put(prefix, "Temperature", fmt(actual_temperature(inp.altitude + inp.target_height, inp.altitude, inp.field_temp_c)))
    put(prefix, "UnitLift", fmt(gas["unit_lift_kg_m3"], 3))
    put(prefix, "TotalLift", fmt(gas["field_total_lift_kg"]))
    put(prefix, "AltitudeLoss", fmt(gas["altitude_loss_kg"]))
    temp_eff = gas["temp_effect_kg"]
    put(prefix, "TempEffect", f"{temp_eff:+.2f}",
        STYLE_WARN if temp_eff < -0.5 else (STYLE_OK if temp_eff > 0.5 else ""))
    steps = {key: delta for key, _, delta in gas["lift_steps"]}
    for name, key in (("LiftStepFill", "fill"), ("LiftStepFillTemp", "fill_temp"), ("LiftStepVent", "vent"),
                      ("LiftStepLeak", "leak"), ("LiftStepPurity", "purity")):
        put(prefix, name, f"{steps.get(key, 0.0):+.2f}")
    put(prefix, "EffectiveLift", fmt(gas["lift_start_kg"]))
    put(prefix, "EndLift", fmt(gas["lift_end_kg"]), STYLE_WARN if inp.stay_days > 0 else "")
    put(prefix, "StaticNet", fmt(res["static_net_kg"]), STYLE_OK if res["static_net_kn"] > 0 else STYLE_BAD)
    over_height = inp.target_height > gas["pressure_height"]
    put(prefix, "PressureHeight", f"{gas['pressure_height']:.0f}", STYLE_BAD if over_height else "")

    mean, peak = work["mean"], work["peak"]
    flyable = mean["flyable"]
    angle_ok = flyable and mean["angle_deg"] >= req.min_angle_deg
    put(prefix, "SpeedTarget", fmt(work["wind"]["speed_target"], 1))
    wind_level_tip(prefix, "SpeedTarget", work["wind"]["speed_10"], "工作风：")
    wind_level_tip(prefix, "WindPressure", work["wind"]["speed_10"], "工作风：")
    put(prefix, "ActualWindPressure", fmt(work["wind"]["pressure_target_kpa"] * 1000.0, 1))
    put(prefix, "GustTarget", fmt(work["wind"]["gust_target"]))
    put(prefix, "HorizontalForce", fmt(kgf(work["body_drag"]), 1))
    put(prefix, "CableDrag", fmt_or_invalid(flyable, kgf(mean["cable_drag_h"]), 1))
    put(prefix, "TotalHorizontalForce", fmt_or_invalid(flyable, kgf(mean["horizontal"]), 1))
    put(prefix, "TetherTension", fmt(kgf(mean["tension"]), 1))
    put(prefix, "AnchorTension", fmt_or_invalid(flyable, kgf(mean["anchor_tension"]), 1))
    put(prefix, "PeakTension", fmt(kgf(work["peak_tension"]), 1))
    put(prefix, "TopAngle", fmt(mean["top_angle_deg"], 1))
    put(prefix, "CableDrift", fmt_or_invalid(flyable, mean["drift"], 1))
    put(prefix, "CableLength", fmt_or_invalid(flyable, mean["cable_length"]))
    put(prefix, "CableWeight", fmt_or_invalid(flyable, kn_to_kg(mean["cable_weight"])))
    put(prefix, "NetBuoyancy", fmt_or_invalid(flyable, kgf(mean["net_buoyancy"]), 1), STYLE_OK if flyable else STYLE_BAD)
    put(prefix, "IncludedAngle", fmt(mean["angle_deg"], 1) if flyable else GROUNDED,
        (STYLE_WARN if flyable and mean["angle_deg"] < BOTTOM_ANGLE_WARNING_DEG else STYLE_OK) if angle_ok else STYLE_BAD)
    cable_sf = work["cable_sf"]
    put(prefix, "SafetyFactor", _text_or_dash(cable_sf, empty="未输入（风场·系留）"),
        _sf_style(cable_sf, req.cable_sf) if cable_sf is not None else STYLE_WARN)
    film = work["film"]
    put(prefix, "ReqOverPressure", fmt(film["required_kpa"] * 1000.0, 1))
    put(prefix, "FilmStress", _text_or_dash(None if film["stress"] is None else film["stress"] * 0.05, 3))
    head_pa = (film.get("hydrostatic_head_kpa") or 0.0) * 1000.0
    top_sf = film.get("top_sf")
    put(prefix, "HydrostaticHead",
        f"+{head_pa:.0f} Pa / SF {top_sf:.2f}" if top_sf is not None else f"+{head_pa:.0f} Pa",
        _sf_style(top_sf, req.film_sf) if top_sf is not None else "")
    bending = work.get("bending")
    if bending is not None and bending.get("wrinkle_sf") is not None:
        w_sf = bending["wrinkle_sf"]
        put(prefix, "WrinkleSF", f"{w_sf:.2f} ({bending['m_max_knm']:.1f}/{bending['m_crit_knm']:.1f} kN·m)",
            STYLE_BAD if w_sf < 1.0 else (STYLE_WARN if w_sf < 1.5 else STYLE_OK))
    else:
        put(prefix, "WrinkleSF", "—")
    put(prefix, "FilmSF", _text_or_dash(film["sf"], empty="未输入（外形·膜材）"),
        _sf_style(film["sf"], req.film_sf) if film["sf"] is not None else STYLE_WARN)
    pull_empty = "未设拉点（拉点·绳组）" if work["pull"]["load"] is None else "未输入（拉点·绳组）"
    put(prefix, "PullLoad", _text_or_dash(kgf(work["pull"]["load"]), 1, empty="未设拉点（拉点·绳组）"))
    put(prefix, "PullSF", _text_or_dash(work["pull"]["sf"], empty=pull_empty),
        _sf_style(work["pull"]["sf"], req.film_sf) if work["pull"]["sf"] is not None else STYLE_WARN)
    asym = work.get("bridle_asym")
    if asym is not None:
        slack_txt = " [前索松弛!]" if asym.get("fore_slack") else ""
        put(prefix, "BridleAsymLoad",
            f"前 {kgf(asym['fore_leg_kn']):.1f} / 后 {kgf(asym['aft_leg_kn']):.1f} kgf{slack_txt}",
            STYLE_WARN if asym.get("fore_slack") else "")
    else:
        put(prefix, "BridleAsymLoad", "—")

    s_mean = survival["mean"]
    put(prefix, "SurvSpeedTarget", fmt(survival["wind"]["speed_target"], 1))
    wind_level_tip(prefix, "SurvSpeedTarget", survival["wind"]["speed_10"], "生存风：")
    wind_level_tip(prefix, "SurvivalWind", survival["wind"]["speed_10"], "生存风：")
    put(prefix, "SurvActualWindPressure", fmt(survival["wind"]["pressure_target_kpa"] * 1000.0, 1))
    put(prefix, "SurvHeight", fmt(survival["height"], 1), STYLE_WARN if survival["blown_down"] else "")
    put(prefix, "SurvDrift", fmt_or_invalid(s_mean["flyable"], s_mean["drift"], 1))
    put(prefix, "SurvTetherTension", fmt(kgf(s_mean["tension"]), 1))
    put(prefix, "SurvPeakTension", fmt(kgf(survival["peak_tension"]), 1))
    put(prefix, "SurvAngle", fmt(s_mean["angle_deg"], 1) if s_mean["flyable"] else GROUNDED,
        STYLE_OK if s_mean["flyable"] else STYLE_WARN)
    s_sf = survival["cable_sf"]
    put(prefix, "SurvSafetyFactor", _text_or_dash(s_sf, empty="未输入（风场·系留）"),
        _sf_style(s_sf, req.survival_sf) if s_sf is not None else STYLE_WARN)
    put(prefix, "SurvFilmSF", _text_or_dash(survival["film"]["sf"], empty="未输入（外形·膜材）"),
        _sf_style(survival["film"]["sf"], req.survival_sf) if survival["film"]["sf"] is not None else STYLE_WARN)
    put(prefix, "SurvPullSF", _text_or_dash(survival["pull"]["sf"], empty=pull_empty),
        _sf_style(survival["pull"]["sf"], req.survival_sf) if survival["pull"]["sf"] is not None else STYLE_WARN)
    _put_stages(prefix, work["ropes"], TETHER_STAGES)
    surv_ropes = [r for r in survival["ropes"] if not r["is_pull"] and r["sf"] is not None]
    if surv_ropes:
        weakest = min(surv_ropes, key=lambda r: r["sf"])
        put(prefix, "SurvRopeSF", f"{weakest['sf']:.2f}（{weakest['label']}）", _sf_style(weakest["sf"], req.survival_sf))
    else:
        put(prefix, "SurvRopeSF", "未输入破断力（拉点·绳组）", STYLE_WARN)
    _show_mooring(prefix, res.get("mooring"), req)
    _show_ground(prefix, res)

    gas_notes = list(gas["warnings"]) + rope_topology_notes(prefix)
    ground = res.get("ground") or {"failures": [], "pending": []}
    missing = unchecked_in_case(work) + list(res.get("pending_notes") or []) + ground["pending"]
    text, style = _conclusion(work, gas_notes, missing, list(gas["alarms"]) + system_failures(res))
    put(prefix, "Conclusion", text, style)
    widget(prefix, "Conclusion").setToolTip(text)
    surv_failures = list(gas["alarms"]) + list(survival["failures"])
    surv_missing = unchecked_in_case(survival)
    if surv_failures:
        surv_text, surv_style = "不合格：" + "；".join(surv_failures), STYLE_BAD
        surv_tip = surv_text
    else:
        if surv_missing:
            surv_text, surv_style = "待完善：" + "；".join(surv_missing), STYLE_WARN
        else:
            surv_text, surv_style = "合格", STYLE_OK
        surv_tip = surv_text + ("（" + "；".join(survival["warnings"]) + "）" if survival["warnings"] else "")
    put(prefix, "SurvConclusion", surv_text, surv_style)
    widget(prefix, "SurvConclusion").setToolTip(surv_tip)

    if gas["alarms"]:
        wind_text = "无效（存在充盈度/副气囊报警，请先解决）"
    elif max_wind["scale"] <= 0:
        wind_text = "无（静风即不满足）"
    else:
        level = beaufort_level(max_wind["speed_10"])
        level_target = beaufort_level(max_wind["speed_target"])
        prefix_text = "≥ " if max_wind["unbounded"] else ""
        wind_text = (f"{prefix_text}离地10 m {max_wind['speed_10']:.1f} m/s（{level}级）；"
                     f"目标高度 {max_wind['speed_target']:.1f} m/s（{level_target}级）")
    put(prefix, "MaxWindSpeed", wind_text)
    max_tip = wind_text
    if not gas["alarms"] and max_wind["scale"] > 0:
        max_tip += f"\n离地 10 m：{beaufort_text(max_wind['speed_10'])}"
    widget(prefix, "MaxWindSpeed").setToolTip(max_tip)
    _last[prefix] = {"inp": inp, "res": res, "geometry": geometry, "seq": _last.get(prefix, {}).get("seq", 0) + 1}
    _push_diagrams(prefix, inp, res, geometry)
    return work


# ---------------------------------------------------------------- 示意图
def _tether_state(name, color, case):
    mean = case["mean"]
    peak = case.get("peak") or {}
    tension = kgf(mean["tension"])
    top = math.radians(mean["top_angle_deg"])
    return {"name": name, "color": color, "path": mean.get("path"), "flyable": mean["flyable"],
            "peak_flyable": peak.get("flyable", mean["flyable"]), "height": case["height"],
            "drift": mean["drift"], "angle": mean["angle_deg"], "top_angle": mean["top_angle_deg"], "tension": tension,
            "anchor_tension": kgf(mean["anchor_tension"]), "drag": tension * math.cos(top), "lift": tension * math.sin(top),
            "cable_length": mean["cable_length"], "speed10": case["wind"]["speed_10"],
            "blown_down": case["blown_down"]}


def _push_diagrams(prefix, inp, res, geometry):
    panel = getattr(ui, f"{prefix}Diagrams", None)
    if panel is None or prefix in _sweeping:
        return
    work, survival, gas = res["work"], res["survival"], res["gas"]
    shape = dict(geometry["shape"])
    survival_wind = inp.survival_wind or inp.work_wind
    sphere = shape["kind"] == "sphere"
    half = (shape["b"], shape["a"]) if sphere else (0.5 * (shape["a1"] + shape["a2"]), shape["b"])
    panel.tether.set_data({
        "states": [_tether_state("工作风", "work", work), _tether_state("生存风", "surv", survival)],
        "target": inp.target_height, "balloon": half,
        "wind_fns": [(inp.work_wind.speed, "work"), (survival_wind.speed, "surv")]})
    panel.mooring.set_data({
        "moor": res.get("mooring"),
        "sphere_ratio": shape["a"] / shape["b"] if sphere else 1.0,
        "airship_dl": (2 * shape["b"] / (shape["a1"] + shape["a2"])) if not sphere else 0.3,
        "moor_pull_count": int(number(prefix, "MoorPullPoint", 0.0) or 0) if checked(f"checkBox_{prefix}MoorPullPointEnable") else 0,
        "v_angle": inp.bridle_v_angle_deg,
        "k_unbalance": inp.load_nonuniformity,
    })

    aux_area, aux_h = geometry["aux_geometry"](inp.aux_ratio)
    shape["aux_h"] = aux_h
    volume, surface = geometry["volume"], geometry["surface"]
    aux_volume = inp.aux_ratio * volume
    if sphere:
        info = [("直径 D", f"{2 * shape['b']:.2f} m"), ("高径比", f"{shape['a'] / shape['b']:.2f}"),
                ("体积", f"{volume:.1f} m³"), ("表面积", f"{surface:.1f} m²"), ("迎风投影面积", f"{geometry['windward']:.1f} m²"),
                ("开片数量", f"{shape['divide']} 片")]
    else:
        info = [("长度 L", f"{shape['a1'] + shape['a2']:.2f} m"), ("直径 D", f"{2 * shape['b']:.2f} m"),
                ("高径比 D/L", f"{2 * shape['b'] / (shape['a1'] + shape['a2']):.3f}"),
                ("最大截面位置", f"距鼻端 {shape['a1']:.2f} m"), ("体积", f"{volume:.1f} m³"),
                ("表面积", f"{surface:.1f} m²"), ("迎风投影面积", f"{geometry['windward']:.1f} m²"),
                ("尾翼总平面面积", f"{shape['planform']:.1f} m²")]
    info += [("副气囊比例", f"{inp.aux_ratio:.3f}"), ("副气囊体积", f"{aux_volume:.1f} m³"),
             ("主气囊容积", f"{volume - aux_volume:.1f} m³"), ("副气囊面积", f"{aux_area:.1f} m²")]
    shape["info"] = info
    panel.shape.set_data(shape)
    if getattr(panel, "tail", None) is not None and "tail_panel" in geometry:
        panel.tail.set_data(geometry["tail_panel"])

    target = inp.target_height
    z_max = max(math.ceil(target * 1.3 / 10.0) * 10.0, 30.0)
    work_marks = [(10.0, "10 m：{v:.1f} m/s（{level}级）"), (target, "目标高度：{v:.1f} m/s（{level}级）")]
    surv_marks = [(10.0, "10 m：{v:.1f} m/s（{level}级）")] + (
        [(survival["height"], "被压低到 " + f"{survival['height']:.0f} m：" + "{v:.1f} m/s（{level}级）")]
        if survival["blown_down"] else [(target, "目标高度：{v:.1f} m/s（{level}级）")]
    )
    zg = gradient_height(inp.terrain) if inp.work_wind.mode != MODE_TABLE else None

    def _gust_fn(profile):
        if inp.gust_override is not None:
            g = max(float(inp.gust_override), 1.0)
            return lambda z, p=profile, gf=g: p.speed(z) * math.sqrt(gf)
        return lambda z, p=profile: p.speed(z) * math.sqrt(gust_factor(z, inp.terrain, inp.free_turbulence))

    panel.wind.set_data({
        "z_max": z_max, "target": target, "zg": zg,
        "upper_shear": getattr(inp.work_wind, "upper_shear", 0.0),
        "curves": [("工作风", "work", inp.work_wind.speed, work_marks),
                   ("生存风", "surv", survival_wind.speed, surv_marks)],
        "gust_curves": [("work", _gust_fn(inp.work_wind)), ("surv", _gust_fn(survival_wind))],
    })

    items = [("场地总浮升力", gas["field_total_lift_kg"], "total")]
    items += [(label, abs(delta), "gain" if delta > 0 else "loss") for _, label, delta in gas["lift_steps"]
              if abs(delta) >= 0.05]
    items += [("毛浮力", gas["lift_governing_kg"], "total")]
    items += [(name, kg, "loss") for name, kg in geometry["budget"] if kg > 1e-9]
    items += [("副气囊膜材", gas["aux_mass"], "loss"), ("静净浮力", res["static_net_kg"], "total")]
    mean = work["mean"]
    if mean["flyable"]:
        aero = kn_to_kg(work["aero_lift"])
        if aero > 0.5:
            items.append(("气动升力", aero, "gain"))
        net_after = kn_to_kg(mean["net_buoyancy"])
        items += [("缆绳重量/风阻", res["static_net_kg"] + max(aero, 0.0) - net_after, "loss"), ("锚点净浮力", net_after, "total")]
    panel.budget.set_data({"items": items})
    panel.volume.set_data({"states": gas["volume_states"], "volume": geometry["volume"], "capacity": gas["aux_volume"]})
    studio = getattr(ui, "DesignStudioPage", None)
    if studio is not None:
        studio.refresh_from_controller(prefix)


_REASONS = (("超重", "浮力不足"), ("拖地", "浮力不足"), ("主系留缆安全系数", "主系留缆强度"), ("缆绳安全系数", "缆绳强度"),
            ("膜材安全系数", "膜材强度"), ("拉点安全系数", "拉点强度"), ("支绳", "绳组强度"), ("超压", "超压不足"),
            ("锚点夹角", "锚点角过小"), ("充盈度", "充盈度报警"))


def _short_reason(texts):
    for text in texts:
        for key, label in _REASONS:
            if key in text:
                return label
    return "其他"


def _sweep_verdict(res):
    """返回 (ok/survival/fail, 简短原因)。"""
    if res["gas"]["alarms"]:
        return "fail", "充盈度报警"
    if not res["work"]["ok"]:
        return "fail", _short_reason(res["work"]["failures"])
    if not res["survival"]["ok"]:
        return "survival", _short_reason(res["survival"]["failures"])
    if res["max_wind"]["scale"] <= 0:
        return "still", "静风不合格"   # 靠风产生的气动升力才能悬空缆绳
    return "ok", ""


def _make_candidate_builder(prefix):
    """基于当前界面任务条件构造无副作用的候选方案生成器，供选型曲线自动配绳与智能协同选型复用。"""
    sew_width = float(widget(prefix, "SewWidth").currentText())
    film_unit = number(prefix, "FilmUnitWeight", 0.2)
    accessories, ropes, pull_count = mass_budget(prefix)
    nose_mass = equipment_mass(prefix, "NoseCone") if prefix == "AirShip" else 0.0
    other = number(prefix, "OtherWeight", 0.0) or 0.0
    customer = number(prefix, "CustomerLoad", 0.0) or 0.0
    movable_payload = max(customer + accessories - nose_mass, 0.0)
    payload_total = customer + other + accessories + ropes
    aux_margin = number(prefix, "AuxMargin", 0.05)
    speed_h, density_h, temp_h, q_h, fitting, over_p = _drag_env(prefix)
    manual_cd = number(prefix, "DragCoefficient", None)

    if prefix == "Sphere":
        base_size = number(prefix, "Diameter", 10.0)
        ratio = number(prefix, "Ratio", 1.0)
        base_inp = common_inputs(prefix, {"volume": 1.0, "surface": 1.0, "aux_geometry": lambda r: (0.0, 0.0)},
                                 "sphere", 0.0, 0.0, 0.0, film_unit, 1.0)
        base_inp.pull_points = pull_count
        sail_type = ui.sailButtonGroup.checkedId() if hasattr(ui, "sailButtonGroup") else 0
        s_ratio = s_mat = s_cl = s_cd = rod_unit = 0.0
        rod_manual = ""
        if sail_type in (1, 2):
            s_kind = "PocketSail" if sail_type == 1 else "WingSail"
            s_ratio = number("", f"{s_kind}AreaRatio", 0.0) or 0.0
            s_mat = number("", f"{s_kind}Material", 0.0) or 0.0
            s_cl = number("", f"{s_kind}LiftCoeff", 0.0) or 0.0
            s_cd = number("", f"{s_kind}DragCoeff", 0.0) or 0.0
            rod_manual = widget("", "WingSailRodLength").text().strip() if sail_type == 2 else ""
            rod_unit = (number("", "WingSailRodUnitWeight", 0.0) or 0.0) if sail_type == 2 else 0.0

        def make_inp(size, dl_ratio, cable_spec, film_entry):
            f_unit = film_entry.unit_weight_kg_m2 if film_entry is not None else film_unit
            f_str = film_entry.strength_n5cm if film_entry is not None else base_inp.film_strength_n5cm
            sp = Sphere(size, ratio, recommend_divide_number(size), sew_width)
            vol, surf = sp.Calculate_volume(), sp.Calculate_surface_area()
            windw, sew_a = sp.Calculate_windwardArea(), sp.Calculate_sewArea()
            f_mass = f_unit * (surf + sew_a)
            s_mass = s_lift = s_drag = 0.0
            if sail_type in (1, 2):
                s_area = surf * s_ratio
                s_mass = s_area * s_mat
                if sail_type == 2:
                    s_mass += (float(rod_manual) if rod_manual else size * 4) * rod_unit
                s_lift = s_area * s_cl
                s_drag = s_area * s_cd
            cd = manual_cd if manual_cd is not None else aerostat_drag.sphere_design(
                size, speed_h, density_h, temp_h, fitting, over_p, q_h).cd
            t_inp = dataclasses.replace(
                base_inp,
                volume=vol, surface_area=surf, max_radius=size / 2,
                aux_geometry=lambda r, s=sp: s.auxiliary_geometry(r, 60),
                fixed_mass=f_mass + payload_total + s_mass,
                drag_area=cd * windw + s_drag, lift_area=s_lift,
                cable=cable_spec, film_strength_n5cm=f_str,
            )
            t_inp.aux_ratio = _trial_aux_ratio(prefix, t_inp, aux_margin)
            return t_inp

        base_dl = None
    else:
        base_size = number(prefix, "Length", 20.0)
        base_dl = number(prefix, "DLRatio", 0.30)
        center_ratio = number(prefix, "CenterRatio", 0.30)
        fin_area_v23 = number(prefix, "FinAreaRatioInput", None)
        hull_prof_w = widget(prefix, "HullProfile")
        hull_profile = _ctext(hull_prof_w, "两段半椭球（通用·系留/飞行）")
        tether_pos = number(prefix, "TetherPointPos", 0.40)
        confluence = number(prefix, "ConfluenceDepth", 0.5)
        aoa_typed = number(prefix, "AoA", None)
        aoa = 5.0 if aoa_typed is None else aoa_typed
        manual_tail_cd = number(prefix, "TailDragCoeff", None)
        manual_cl, manual_k = number(prefix, "CLAlpha", None), number(prefix, "InducedK", None)
        fin_aspect = number(prefix, "FinAspect", 0.75)
        fin_thickness = number(prefix, "FinThickness", 0.15)
        fin_taper = number(prefix, "FinTaperRatio", 0.55)
        fin_sweep = number(prefix, "FinSweepAngle", 42.0)
        fin_airfoil_w = widget(prefix, "FinAirfoil")
        fin_airfoil = _ctext(fin_airfoil_w, "NACA 0015")
        fin_layout_w = widget(prefix, "FinLayout")
        fin_layout = _ctext(fin_layout_w, "十字型 (+)")
        fin_count = 3.0 if ("倒 Y" in fin_layout or "120" in fin_layout) else 4.0
        fin_struct_w = widget(prefix, "FinStructure")
        fin_structure = _ctext(fin_struct_w, "气囊式（充氦气）")
        fin_tube_w = widget(prefix, "FinTube")
        tube_map = {t["label"]: t["unit_weight"] for t in aerostat_tail.load_tail_tubes()}
        fin_tube_wt = tube_map.get(_ctext(fin_tube_w), 0.073)
        fin_trim_w = widget(prefix, "FinTrimMode")
        fin_trim_mode = _ctext(fin_trim_w, "设备前移配平（不加死重）")
        fin_ballast_pos = number(prefix, "FinBallastPos", 0.10)
        fin_skin_wt = number(prefix, "FinSkinUnitWeight", 0.05)
        fin_pos_ratio = number(prefix, "FinPos", None)
        ks = number(prefix, "SurfaceRoughness", 0.3)
        base_inp = common_inputs(prefix, {"volume": 1.0, "surface": 1.0, "aux_geometry": lambda r: (0.0, 0.0)},
                                 "airship", 0.0, 0.0, 0.0, film_unit, 1.0)
        base_inp.pull_points = pull_count

        def make_inp(size, dl_ratio, cable_spec, film_entry):
            f_unit = film_entry.unit_weight_kg_m2 if film_entry is not None else film_unit
            f_str = film_entry.strength_n5cm if film_entry is not None else base_inp.film_strength_n5cm
            r_dl = base_dl if dl_ratio is None else dl_ratio
            d = size * r_dl
            sh = Airship(size, r_dl, center_ratio, recommend_divide_number(d), sew_width, profile=hull_profile)
            vol, surf, sew_a = sh.calculate_volume(), sh.calculate_surface_area(), sh.calculate_sewArea()
            windw = (d / 2) ** 2 * math.pi
            f_mass = f_unit * (surf + sew_a)
            cd = manual_cd if manual_cd is not None else aerostat_drag.airship_design(
                size, d, surf, vol, speed_h, density_h, temp_h, ks, fitting, over_p, q_h).cd
            t_res = aerostat_tail.design_tail_v23(
                vol, size, d, surf, fin_area_v23, fin_count, fin_aspect, fin_thickness,
                speed_h, density_h, temp_h, cd * windw, aoa, manual_tail_cd, fin_taper, fin_sweep, fin_airfoil, fin_layout,
                fin_pos_ratio=fin_pos_ratio,
            )
            tm = aerostat_tail.tail_mass_and_trim(
                t_res, sh.a1, sh.a2, f_unit, fin_structure, fin_tube_wt, fin_trim_mode, fin_ballast_pos,
                x_cb_override=sh.buoyancy_center(), nose_cone_mass=nose_mass, movable_payload_mass=movable_payload,
                skin_unit_weight=fin_skin_wt,
            )
            if manual_cl is not None or manual_k is not None:
                l_area, d_extra = hull_aero_areas(vol, aoa, 1.2 if manual_cl is None else manual_cl,
                                                  0.4 if manual_k is None else manual_k)
            else:
                l_area, d_extra = t_res["lift_area"], t_res["drag_extra_area"]
            d_area = cd * windw + t_res["profile_area"] + d_extra
            fixed_m = f_mass + payload_total + tm["total_added_mass"]
            aero_cb = aerostat_tail.make_airship_aero_callback(
                vol, size, d, sh.buoyancy_center(), tether_pos * size, cd * windw, t_res,
                total_weight_kn=kg_to_kn(fixed_m), manual_aoa_deg=aoa_typed,
                manual_cl=manual_cl, manual_k=manual_k, z_tether=confluence * d,
            )
            mem_prof = None if "两段半椭球" in sh.profile else (sh.radius_at, -sh.a1, sh.a2)
            t_inp = dataclasses.replace(
                base_inp,
                volume=vol, surface_area=surf, max_radius=sh.b,
                membrane_shapes=[(sh.b, sh.a1), (sh.b, sh.a2)],
                membrane_profile=mem_prof,
                aero_at_q=aero_cb,
                aux_geometry=lambda r, s=sh: s.auxiliary_geometry(r, 80),
                fixed_mass=fixed_m,
                extra_gas_volume_m3=tm["helium_vol"],
                drag_area=d_area, lift_area=l_area,
                cable=cable_spec, film_strength_n5cm=f_str,
            )
            t_inp.aux_ratio = _trial_aux_ratio(prefix, t_inp, aux_margin)
            return t_inp

    w_v10 = base_inp.work_wind.speed(10.0)
    s_v10 = (base_inp.survival_wind or base_inp.work_wind).speed(10.0)
    summary = (
        f"非膜材总重 {payload_total:.1f} kg（客户负载 {customer:.1f} + 附件/绳组/其他 {payload_total - customer:.1f} kg）｜"
        f"目标高度 {base_inp.target_height:.0f} m｜工作风(10m) {w_v10:.1f} m/s（{beaufort_level(w_v10)}级）｜生存风(10m) {s_v10:.1f} m/s（{beaufort_level(s_v10)}级）"
    )
    return make_inp, base_size, base_dl, base_inp.cable, summary


def run_sweep(prefix, low_factor, high_factor, points=11, auto_cable=False, cable_category=None):
    """依次改变直径/长度并完整计算，收集选型曲线数据；支持勾选自动匹配最轻合格缆绳。"""
    from PyQt5.QtCore import Qt
    from PyQt5.QtWidgets import QApplication
    from aerostat_sizing import filter_cables, load_cable_catalog, match_lightest_cable
    panel = getattr(ui, f"{prefix}Diagrams")
    name, calc = ("Diameter", SphereCalculate) if prefix == "Sphere" else ("Length", AirShipCalculate)
    field = widget(prefix, name)
    original = field.text()
    try:
        base = float(original)
    except ValueError:
        return
    rows = []
    matched_cables = []
    panel.button.setEnabled(False)
    QApplication.setOverrideCursor(Qt.WaitCursor)
    try:
        if auto_cable:
            make_inp, _, base_dl, base_cable, _ = _make_candidate_builder(prefix)
            candidates = filter_cables(load_cable_catalog(), cable_category)
            for index in range(points):
                x = base * (low_factor + (high_factor - low_factor) * index / (points - 1))
                inp, _, chosen, _ = match_lightest_cable(
                    lambda c_spec, _f, _x=x: make_inp(_x, base_dl, c_spec, None),
                    candidates, base_cable, None,
                )
                res = analyze(inp, compute_max_wind=True, compute_deficit=False)
                rows.append((x, {"inp": inp, "res": res}))
                matched_cables.append(
                    {"label": chosen.label, "short": chosen.short_label, "wt": chosen.unit_weight_kg_m}
                    if chosen else None
                )
                QApplication.processEvents()
        else:
            _sweeping.add(prefix)
            field.blockSignals(True)
            try:
                for index in range(points):
                    x = base * (low_factor + (high_factor - low_factor) * index / (points - 1))
                    field.setText(f"{x:.4g}")
                    before = _last.get(prefix, {}).get("seq", 0)
                    calc()
                    ctx = _last.get(prefix)
                    if ctx is None or ctx["seq"] == before:
                        continue
                    rows.append((float(field.text()), ctx))
                    QApplication.processEvents()
            finally:
                field.setText(original)
                field.blockSignals(False)
                _sweeping.discard(prefix)
                calc()
    finally:
        panel.button.setEnabled(True)
        QApplication.restoreOverrideCursor()
    if len(rows) < 2:
        return
    last_inp = rows[-1][1]["inp"]
    work_v10 = _last[prefix]["res"]["work"]["wind"]["speed_10"]
    verdict, reason = [], []
    for _, ctx in rows:
        kind, text = _sweep_verdict(ctx["res"])
        verdict.append(kind)
        reason.append(text)
    recommended = next((i for i, v in enumerate(verdict) if v == "ok"), None)
    recommended_kind = "ok"
    if recommended is None:
        recommended = next((i for i, v in enumerate(verdict) if v in ("survival", "still")), None)
        recommended_kind = "work" if recommended is not None else None
    max_wind, net = [], []
    for _, ctx in rows:
        res = ctx["res"]
        valid = not res["gas"]["alarms"] and res["max_wind"]["scale"] > 0
        max_wind.append(res["max_wind"]["speed_10"] if valid else 0.0)
        mean = res["work"]["mean"]
        net.append(kn_to_kg(mean["net_buoyancy"]) if mean["flyable"] else None)
    panel.sweep.set_data({
        "xs": [x for x, _ in rows], "current": base, "xlabel": "直径 m" if prefix == "Sphere" else "长度 m",
        "max_wind": max_wind, "work_v10": work_v10, "verdict": verdict, "reason": reason,
        "recommended": recommended, "recommended_kind": recommended_kind, "unit": "m",
        "sf_work": [c["res"]["work"]["cable_sf"] for _, c in rows], "sf_surv": [c["res"]["survival"]["cable_sf"] for _, c in rows],
        "req_work": last_inp.requirements.cable_sf, "req_surv": last_inp.requirements.survival_sf,
        "static_net": [c["res"]["static_net_kg"] for _, c in rows], "net": net,
        "matched_cables": matched_cables if auto_cable else None,
    })


def _apply_sizing_record(prefix, rec):
    """将智能协同选型推荐的尺寸/径长比/缆绳/膜材一键回填到主界面并立即重算。"""
    calc = SphereCalculate if prefix == "Sphere" else AirShipCalculate
    _size_state[prefix]["manual"] = True
    if prefix == "Sphere":
        w_sz = widget(prefix, "Diameter")
        w_sz.blockSignals(True)
        w_sz.setText(f"{rec['size']:.4g}")
        w_sz.blockSignals(False)
        sync_divide_number(prefix, rec["size"])
    else:
        w_sz = widget(prefix, "Length")
        w_sz.blockSignals(True)
        w_sz.setText(f"{rec['size']:.4g}")
        w_sz.blockSignals(False)
        if rec.get("dl_ratio") is not None:
            w_dl = widget(prefix, "DLRatio")
            w_dl.blockSignals(True)
            w_dl.setText(f"{rec['dl_ratio']:.4g}")
            w_dl.blockSignals(False)
        sync_divide_number(prefix, rec["size"] * (rec.get("dl_ratio") or number(prefix, "DLRatio", 0.30)))

    cable = rec.get("cable")
    if cable is not None:
        for field_name, val in (
            ("CableDiameter", f"{cable.diameter_mm:g}"),
            ("CableUnitWeight", f"{cable.unit_weight_kg_m:g}"),
            ("CableBreakingForce", f"{cable.breaking_force_kn * KGF_PER_KN:.1f}"),
        ):
            w = widget(prefix, field_name)
            if w is not None:
                w.blockSignals(True)
                w.setText(val)
                w.blockSignals(False)

    film = rec.get("film")
    if film is not None:
        for field_name, val in (
            ("FilmUnitWeight", f"{film.unit_weight_kg_m2:g}"),
            ("FilmStrength", f"{film.strength_n5cm:g}"),
        ):
            w = widget(prefix, field_name)
            if w is not None:
                w.blockSignals(True)
                w.setText(val)
                w.blockSignals(False)

    cable_source = widget(prefix, "CableSource")
    if cable is not None and cable_source is not None:
        cable_source.setText(f"{cable.label}（缆绳库，协同选型匹配）")
    film_source = widget(prefix, "FilmSource")
    if film is not None and film_source is not None:
        film_source.setText(f"{film.label}（膜材库，协同选型匹配）")
    calc()


def open_sizing_dialog(prefix, default_category=None):
    """打开智能协同选型推荐弹窗。"""
    from aerostat_sizing import recommend_designs
    from sizing_dialog import SizingDialog

    make_inp, base_size, base_dl, base_cable, summary = _make_candidate_builder(prefix)
    kind = "sphere" if prefix == "Sphere" else "airship"

    def _run(cat, auto_film, sweep_dl, prog_cb):
        return recommend_designs(
            kind=kind, base_size=base_size, base_dl_ratio=base_dl,
            make_inp_for_geom=make_inp, base_cable=base_cable,
            cable_category=cat, auto_film=auto_film, sweep_dl_ratio=sweep_dl,
            progress_cb=prog_cb,
        )

    try:
        from PyQt5.QtWidgets import QApplication
        parent_win = QApplication.activeWindow()
    except Exception:
        parent_win = None
    dlg = SizingDialog(
        prefix=prefix, mission_summary=summary, runner_fn=_run,
        apply_fn=lambda rec: _apply_sizing_record(prefix, rec),
        default_category=default_category,
        parent=parent_win or getattr(ui, f"{prefix}Diagrams", None),
    )
    dlg.exec_()


def _bind_airfoil_combo():
    combo = widget("AirShip", "FinAirfoil")
    thick = widget("AirShip", "FinThickness")
    if combo is None or thick is None:
        return
    guard = {"busy": False}

    def _on_airfoil(text):
        if guard["busy"]:
            return
        val = aerostat_tail.AIRFOIL_PROFILES.get(text)
        if val is not None:
            guard["busy"] = True
            thick.setText(f"{val:g}")
            guard["busy"] = False

    def _on_thick(text):
        if guard["busy"]:
            return
        try:
            v = float(text)
        except ValueError:
            return
        guard["busy"] = True
        matched = next((k for k, tv in aerostat_tail.AIRFOIL_PROFILES.items() if tv is not None and abs(tv - v) < 1e-4), "自定义 t/c")
        combo.setCurrentText(matched)
        guard["busy"] = False

    combo.currentTextChanged.connect(_on_airfoil)
    thick.textChanged.connect(_on_thick)


def _bind_tail_mode_controls():
    struct_w = widget("AirShip", "FinStructure")
    tube_w = widget("AirShip", "FinTube")
    skin_w = widget("AirShip", "FinSkinUnitWeight")
    trim_w = widget("AirShip", "FinTrimMode")
    ballast_w = widget("AirShip", "FinBallastPos")
    if struct_w is None:
        return

    def _sync():
        s = _ctext(struct_w)
        is_frame = s == "框架式（骨架+蒙皮）"
        is_ideal = s == "理想抵消（不计入总重）"
        if tube_w is not None:
            tube_w.setEnabled(is_frame)
        if skin_w is not None:
            skin_w.setEnabled(is_frame)
        if trim_w is not None:
            trim_w.setEnabled(not is_ideal)
        if ballast_w is not None and trim_w is not None:
            ballast_w.setEnabled((not is_ideal) and _ctext(trim_w) == "前部配重（计入总重）")

    struct_w.currentTextChanged.connect(_sync)
    if trim_w is not None:
        trim_w.currentTextChanged.connect(_sync)
    _sync()


def connect_diagrams():
    _bind_airfoil_combo()
    _bind_tail_mode_controls()
    for prefix in ("Sphere", "AirShip"):
        panel = getattr(ui, f"{prefix}Diagrams", None)
        if panel is not None:
            panel.sweepRequested.connect(
                lambda lo, hi, auto, cat, p=prefix: run_sweep(p, lo, hi, auto_cable=auto, cable_category=cat)
            )
            panel.sizingRequested.connect(lambda cat, p=prefix: open_sizing_dialog(p, cat))


def _trial_aux_ratio(prefix, inp, margin):
    if _aux_state[prefix]["manual"]:
        return inp.aux_ratio
    fill = explicit_fill(inp)
    if fill is not None:
        ratio = math.ceil(aux_ratio_from_fill(fill, margin) * 100.0 - 1e-9) / 100.0
    else:
        extra_r = (inp.extra_gas_volume_m3 / inp.volume) if (inp.volume > 0 and inp.extra_gas_volume_m3 > 0) else 0.0
        rec = recommend_auxiliary_ratio(inp.altitude, inp.target_height, inp.field_temp_c, inp.temp_diff_c,
                                        inp.superheat_k, inp.fill_temp_c, leak_ratio_of(inp),
                                        night_supercool_k=inp.night_supercool_k, extra_ratio=extra_r)
        ratio = min(math.ceil(rec * 100.0 - 1e-9) / 100.0, 0.8)
    return min(ratio, 0.95)


def _drag_env(prefix):
    altitude = number(prefix, "Altitude", 100.0)
    height = number(prefix, "TargetHeight", 100.0)
    field_temp = number(prefix, "GroundTemperature", 20.0)
    work, _ = build_wind(prefix, _ctext(widget(prefix, "WindTerrain")), height)
    speed = work.speed(height)
    z_abs = altitude + height
    density = calculate_corrected_air_density(z_abs, altitude, field_temp)
    temp = actual_temperature(z_abs, altitude, field_temp)
    return speed, density, temp, 0.5 * density * speed * speed, number(prefix, "FittingDrag", None), number(prefix, "OverPressure", None)


def _show_recommended_size(prefix, recommended, current, auto_mode):
    short = not auto_mode and current + 1e-6 < recommended
    suffix = "(自动)" if auto_mode else ("(偏小)" if short else "(手动)")
    style = STYLE_OK if auto_mode else (STYLE_WARN if short else "")
    put(prefix, "RecommendedSize", f"{recommended:.1f}{suffix}", style)


# ---------------------------------------------------------------- 球体
def SphereCalculate():
    prefix = "Sphere"
    try:
        for name, value in (("Ratio", 1), ("Altitude", 100), ("FilmUnitWeight", 0.2),
                            ("AuxiliaryFilmUnitWeight", 0.2),
                            ("HeliumLeakageRate", 0.002), ("StayDays", 15), ("WindPressure", 10),
                            ("TargetHeight", 100), ("CableUnitWeight", 0.026),
                            ("CableDiameter", 5), ("GroundTemperature", 20)):
            ensure_default(prefix, name, value)
        ratio = number(prefix, "Ratio")
        sew_width = float(widget(prefix, "SewWidth").currentText())
        film_unit = number(prefix, "FilmUnitWeight")
        accessories, ropes, pull_count = mass_budget(prefix)
        other = number(prefix, "OtherWeight", 0.0) or 0.0
        customer = number(prefix, "CustomerLoad", 0.0) or 0.0
        payload_total = customer + other + accessories + ropes
        sail_type = ui.sailButtonGroup.checkedId() if hasattr(ui, "sailButtonGroup") else 0
        aux_margin = number(prefix, "AuxMargin", 0.05)

        if prefix not in _sweeping:
            speed_h, density_h, temp_h, q_h, fitting, over_p = _drag_env(prefix)
            manual_cd = number(prefix, "DragCoefficient", None)
            base_inp = common_inputs(prefix, {"volume": 1.0, "surface": 1.0, "aux_geometry": lambda r: (0.0, 0.0)},
                                     "sphere", 0.0, 0.0, 0.0, film_unit, 1.0)
            base_inp.pull_points = pull_count
            if sail_type in (1, 2):
                s_kind = "PocketSail" if sail_type == 1 else "WingSail"
                s_ratio = number("", f"{s_kind}AreaRatio", 0.0) or 0.0
                s_mat = number("", f"{s_kind}Material", 0.0) or 0.0
                s_cl = number("", f"{s_kind}LiftCoeff", 0.0) or 0.0
                s_cd = number("", f"{s_kind}DragCoeff", 0.0) or 0.0
                rod_manual = widget("", "WingSailRodLength").text().strip() if sail_type == 2 else ""
                rod_unit = (number("", "WingSailRodUnitWeight", 0.0) or 0.0) if sail_type == 2 else 0.0

            def _trial_sphere(d):
                sp = Sphere(d, ratio, recommend_divide_number(d), sew_width)
                vol, surf = sp.Calculate_volume(), sp.Calculate_surface_area()
                windw, sew_a = sp.Calculate_windwardArea(), sp.Calculate_sewArea()
                f_mass = film_unit * (surf + sew_a)
                s_mass = s_lift = s_drag = 0.0
                if sail_type in (1, 2):
                    s_area = surf * s_ratio
                    s_mass = s_area * s_mat
                    if sail_type == 2:
                        s_mass += (float(rod_manual) if rod_manual else d * 4) * rod_unit
                    s_lift = s_area * s_cl
                    s_drag = s_area * s_cd
                cd = manual_cd if manual_cd is not None else aerostat_drag.sphere_design(
                    d, speed_h, density_h, temp_h, fitting, over_p, q_h).cd
                t_inp = dataclasses.replace(
                    base_inp, volume=vol, surface_area=surf, max_radius=d / 2,
                    aux_geometry=lambda r, s=sp: s.auxiliary_geometry(r, 60),
                    fixed_mass=f_mass + payload_total + s_mass, drag_area=cd * windw + s_drag, lift_area=s_lift)
                t_inp.aux_ratio = _trial_aux_ratio(prefix, t_inp, aux_margin)
                return t_inp, payload_total

            recommended = recommend_aerostat_size(_trial_sphere, low=1.5, high=35.0)
            typed_d = number(prefix, "Diameter", None)
            auto_mode = (not _size_state[prefix]["manual"]) or typed_d is None
            if auto_mode:
                diameter = recommended
                _set_auto_size(prefix, "Diameter", diameter)
                sync_divide_number(prefix, diameter)
            else:
                diameter = typed_d
            if diameter <= 0:
                raise ValueError("气球直径须大于 0")
            _show_recommended_size(prefix, recommended, diameter, auto_mode)
        else:
            diameter = number(prefix, "Diameter")

        sphere = Sphere(diameter, ratio, float(widget(prefix, "DivideNumber").currentText()), sew_width)
        volume = sphere.Calculate_volume()
        surface = sphere.Calculate_surface_area()
        windward = sphere.Calculate_windwardArea()
        sew = sphere.Calculate_sewArea()
        _update_cutting_outputs(prefix, diameter, sphere.meridian_length(), surface, sew,
                                float(widget(prefix, "DivideNumber").currentText()), sew_width)
        film_mass = film_unit * (surface + sew)

        # 气球倒置西瓜网兜参数化计算（环向结=网兜开片数、菱形边长默认0.8m、纵向结自动满足>2/3球高）
        net_gores = number(prefix, "NetBagGores", None)
        net_mesh_side = number(prefix, "NetBagMeshSide", 0.8) or 0.8
        net_axial = number(prefix, "NetBagAxialKnots", None)
        net_rope_uwt = number(prefix, "NetBagRopeUnitWeight", 0.0) or 0.0
        net_rope_diam = number(prefix, "NetBagRopeDiameter", 0.0) or 0.0
        net_spec = sphere.net_bag_spec(
            gores=net_gores,
            mesh_side_m=net_mesh_side,
            axial_knots=net_axial,
            rope_unit_weight_kg_m=net_rope_uwt,
            rope_diameter_mm=net_rope_diam,
        )
        cov_pct = net_spec["cover_height_ratio"] * 100.0
        cov_note = "合格(>66.7%)" if net_spec["cover_ok"] else f"偏短(建议≥{net_spec['min_axial_knots']}结)"
        tight_note = " · 赤道偏紧" if net_spec["equator_tight"] else ""
        put(prefix, "NetBagCoverInfo",
            f"环{net_spec['ring_knots']}×纵{net_spec['axial_knots']}结(共{net_spec['total_knots']}结) · 包覆{cov_pct:.1f}% {cov_note}{tight_note}")
        put(prefix, "NetBagTotalLength", fmt(net_spec["total_length_m"], 1))
        put(prefix, "NetBagTotalWeight", fmt(net_spec["total_weight_kg"], 2))
        if net_rope_uwt > 0:
            net_edit = widget(prefix, "NetBag")
            if net_edit is not None:
                net_edit.blockSignals(True)
                net_edit.setText(fmt(net_spec["total_weight_kg"], 2))
                net_edit.blockSignals(False)
            accessories, ropes, pull_count = mass_budget(prefix)
            payload_total = customer + other + accessories + ropes

        sail_mass = sail_lift_area = sail_drag_area = 0.0
        if sail_type in (1, 2):
            kind = "PocketSail" if sail_type == 1 else "WingSail"
            area = surface * number("", f"{kind}AreaRatio")
            put("", f"{kind}Area", fmt(area))
            material = number("", f"{kind}Material")
            sail_mass = area * material
            put("", f"{kind}Weight", fmt(sail_mass))
            if sail_type == 2:
                rod_text = widget("", "WingSailRodLength").text().strip()
                rod_length = float(rod_text) if rod_text else diameter * 4
                if not rod_text:
                    widget("", "WingSailRodLength").setText(fmt(rod_length))
                rod_mass = rod_length * (number("", "WingSailRodUnitWeight", 0.0) or 0.0)
                put("", "WingSailRodWeight", fmt(rod_mass))
                sail_mass += rod_mass
            sail_lift_area = area * number("", f"{kind}LiftCoeff")
            sail_drag_area = area * number("", f"{kind}DragCoeff")

        geometry = {"volume": volume, "surface": surface, "windward": windward, "sew": sew, "film_mass": film_mass,
                    "aux_geometry": sphere.auxiliary_geometry,
                    "budget": [("球体膜材", film_mass), ("帆", sail_mass), ("附件设备", accessories), ("绳组/拉点", ropes),
                               ("其他重量", other), ("客户负载", customer)],
                    "shape": {"kind": "sphere", "a": sphere.a, "b": sphere.b,
                              "divide": int(float(widget(prefix, "DivideNumber").currentText())),
                              "divide_n": int(float(widget(prefix, "DivideNumber").currentText())),
                              "sew_width_mm": sew_width,
                              "warp_strain": (number(prefix, "WarpStrain", 0.0) or 0.0) / 100.0,
                              "weft_strain": (number(prefix, "WeftStrain", 0.0) or 0.0) / 100.0}}
        fixed_mass = film_mass + payload_total + sail_mass
        drag_area = resolve_drag(prefix, "sphere", diameter, volume=volume, frontal=windward) * windward + sail_drag_area
        inp = common_inputs(prefix, geometry, "sphere", fixed_mass, drag_area, sail_lift_area, film_unit, diameter / 2)
        inp.membrane_shapes = [(diameter / 2, diameter / 2 * ratio)]
        th_preview = resolve_thermal_state(inp)
        sh_eff = th_preview["day_superheat_k"] if th_preview is not None else inp.superheat_k
        nsc_eff = th_preview["night_supercool_k"] if th_preview is not None else inp.night_supercool_k
        update_auto_aux_ratio(prefix, inp.altitude, inp.target_height, inp.field_temp_c, inp.temp_diff_c, sh_eff,
                              inp.fill_temp_c, leak_ratio_of(inp), explicit_fill(inp), aux_margin,
                              night_supercool_k=nsc_eff)
        inp.aux_ratio = number(prefix, "AuxiliaryAirbagRatio", 0.2)
        inp.pull_points = pull_count
        bspec = sphere.diaphragm_ballonet_spec(inp.aux_ratio, steps=120)
        geometry["shape"]["aux_seam_h"] = bspec["seam_height_m"]
        geometry["shape"]["aux_crown_h"] = bspec["crown_height_m"]

        put(prefix, "Height", fmt(diameter * ratio))
        res = analyze(inp)
        put(prefix, "BallonetSpec",
            f"共壳拱形隔膜 · 接缝高 {bspec['seam_height_m']:.2f} m / 顶高 {bspec['crown_height_m']:.2f} m / 净膜 {bspec['diaphragm_area_m2']:.1f} m²"
            if bspec["volume_m3"] > 0 else "无副气囊")
        work = show_results(prefix, inp, res, geometry)
        if sail_type == 1:
            put("", "PocketSailLift", fmt(kgf(work["aero_lift"]), 1))
        elif sail_type == 2:
            put("", "WingSailLift", fmt(kgf(work["aero_lift"]), 1))
    except ValueError as error:
        _report_input_error(prefix, error)
    except Exception as error:  # noqa: BLE001
        logging.exception(error)


# ---------------------------------------------------------------- 飞艇
def AirShipCalculate():
    prefix = "AirShip"
    try:
        for name, value in (("DLRatio", 0.25), ("CenterRatio", 0.3), ("Altitude", 100),
                            ("FilmUnitWeight", 0.2), ("AuxiliaryFilmUnitWeight", 0.2),
                            ("HeliumLeakageRate", 0.002), ("StayDays", 15), ("WindPressure", 10),
                            ("TargetHeight", 100), ("CableUnitWeight", 0.026),
                            ("CableDiameter", 5), ("GroundTemperature", 20)):
            ensure_default(prefix, name, value)
        dl_ratio = number(prefix, "DLRatio")
        center_ratio = number(prefix, "CenterRatio")
        sew_width = float(widget(prefix, "SewWidth").currentText())
        film_unit = number(prefix, "FilmUnitWeight")
        accessories, ropes, pull_count = mass_budget(prefix)
        nose_mass = equipment_mass(prefix, "NoseCone")
        other = number(prefix, "OtherWeight", 0.0) or 0.0
        customer = number(prefix, "CustomerLoad", 0.0) or 0.0
        movable_payload = max(customer + accessories - nose_mass, 0.0)
        payload_total = customer + other + accessories + ropes
        fin_area_v23 = number(prefix, "FinAreaRatioInput", None)
        hull_prof_w = widget(prefix, "HullProfile")
        hull_profile = _ctext(hull_prof_w, "两段半椭球（通用·系留/飞行）")
        tether_pos = number(prefix, "TetherPointPos", 0.40)
        confluence = number(prefix, "ConfluenceDepth", 0.5)
        aoa_typed = number(prefix, "AoA", None)
        aoa = 5.0 if aoa_typed is None else aoa_typed
        manual_tail_cd = number(prefix, "TailDragCoeff", None)
        manual_cl, manual_k = number(prefix, "CLAlpha", None), number(prefix, "InducedK", None)
        fin_aspect = number(prefix, "FinAspect", 0.75)
        fin_thickness = number(prefix, "FinThickness", 0.15)
        fin_taper = number(prefix, "FinTaperRatio", 0.55)
        fin_sweep = number(prefix, "FinSweepAngle", 42.0)
        fin_airfoil_w = widget(prefix, "FinAirfoil")
        fin_airfoil = _ctext(fin_airfoil_w, "NACA 0015")
        fin_layout_w = widget(prefix, "FinLayout")
        fin_layout = _ctext(fin_layout_w, "十字型 (+)")
        fin_count = 3.0 if ("倒 Y" in fin_layout or "120" in fin_layout) else 4.0
        put(prefix, "FinCount", str(int(fin_count)))
        fin_struct_w = widget(prefix, "FinStructure")
        fin_structure = _ctext(fin_struct_w, "气囊式（充氦气）")
        fin_tube_w = widget(prefix, "FinTube")
        tube_map = {t["label"]: t["unit_weight"] for t in aerostat_tail.load_tail_tubes()}
        fin_tube_wt = tube_map.get(_ctext(fin_tube_w), 0.073)
        fin_trim_w = widget(prefix, "FinTrimMode")
        fin_trim_mode = _ctext(fin_trim_w, "设备前移配平（不加死重）")
        fin_ballast_pos = number(prefix, "FinBallastPos", 0.10)
        fin_skin_wt = number(prefix, "FinSkinUnitWeight", 0.05)
        fin_pos_ratio = number(prefix, "FinPos", None)
        aux_margin = number(prefix, "AuxMargin", 0.05)
        unit_lift_est = calculate_buoyant_lift(
            1.0, number(prefix, "Altitude", 100.0), _ctext(widget(prefix, "GasType")),
            number(prefix, "GroundTemperature", 20.0), 0.0, number(prefix, "GasPurity", 99.0),
        )

        def _tail_state(ship, length, diameter, volume, surface, windward, film_mass, cd, speed, density, temp):
            """尾翼选型、配重与合成浮心；攻角留空时反算配平攻角后复算。初选试算与正式计算共用。"""
            def size_tail(alpha):
                tail = aerostat_tail.design_tail_v23(
                    volume, length, diameter, surface, fin_area_v23, fin_count, fin_aspect,
                    fin_thickness, speed, density, temp, cd * windward, alpha,
                    manual_tail_cd, fin_taper, fin_sweep, fin_airfoil, fin_layout,
                    fin_pos_ratio=fin_pos_ratio, tether_pos_ratio=tether_pos)
                tm = aerostat_tail.tail_mass_and_trim(
                    tail, ship.a1, ship.a2, film_unit, fin_structure, fin_tube_wt, fin_trim_mode, fin_ballast_pos,
                    unit_lift_est, x_cb_override=ship.buoyancy_center(), nose_cone_mass=nose_mass,
                    movable_payload_mass=movable_payload, skin_unit_weight=fin_skin_wt,
                )
                # 充氦尾翼产生的尾部浮力使全艇合成浮心后移，同步进入配平平衡计算
                x_cb = aerostat_tail.combined_buoyancy_center(volume, ship.buoyancy_center(),
                                                              tm["helium_vol"], tm["x_tail"])
                return tail, tm, x_cb

            alpha = aoa
            tail, tm, x_cb = size_tail(alpha)
            if aoa_typed is None:
                est_mass = film_mass + payload_total + tm["total_added_mass"]
                est_lift_kn = kg_to_kn(max((volume + tm["helium_vol"]) * unit_lift_est - est_mass, 10.0))
                alpha = aerostat_tail.make_airship_aero_callback(
                    volume, length, diameter, x_cb, tether_pos * length, cd * windward, tail,
                    total_weight_kn=kg_to_kn(est_mass), manual_cl=manual_cl, manual_k=manual_k,
                    z_tether=confluence * diameter,
                )(0.5 * density * speed ** 2 / 1000.0, est_lift_kn)[2]
                tail, tm, x_cb = size_tail(alpha)
            return alpha, tail, tm, x_cb

        if prefix not in _sweeping:
            speed_h, density_h, temp_h, q_h, fitting, over_p = _drag_env(prefix)
            manual_cd = number(prefix, "DragCoefficient", None)
            ks = number(prefix, "SurfaceRoughness", 0.3)
            base_inp = common_inputs(prefix, {"volume": 1.0, "surface": 1.0, "aux_geometry": lambda r: (0.0, 0.0)},
                                     "airship", 0.0, 0.0, 0.0, film_unit, 1.0)
            base_inp.pull_points = pull_count

            def _trial_airship(L):
                d = L * dl_ratio
                sh = Airship(L, dl_ratio, center_ratio, recommend_divide_number(d), sew_width, profile=hull_profile)
                vol, surf, sew_a = sh.calculate_volume(), sh.calculate_surface_area(), sh.calculate_sewArea()
                windw = (d / 2) ** 2 * math.pi
                f_mass = film_unit * (surf + sew_a)
                cd = manual_cd if manual_cd is not None else aerostat_drag.airship_design(
                    L, d, surf, vol, speed_h, density_h, temp_h, ks, fitting, over_p, q_h).cd
                alpha, t_res, tm, x_cb = _tail_state(sh, L, d, vol, surf, windw, f_mass, cd, speed_h, density_h, temp_h)
                if manual_cl is not None or manual_k is not None:
                    l_area, d_extra = hull_aero_areas(vol, alpha, 1.2 if manual_cl is None else manual_cl,
                                                      0.4 if manual_k is None else manual_k)
                else:
                    l_area, d_extra = t_res["lift_area"], t_res["drag_extra_area"]
                d_area = cd * windw + t_res["profile_area"] + d_extra
                fixed_m = f_mass + payload_total + tm["total_added_mass"]
                aero_cb = aerostat_tail.make_airship_aero_callback(
                    vol, L, d, x_cb, tether_pos * L, cd * windw, t_res,
                    total_weight_kn=kg_to_kn(fixed_m), manual_aoa_deg=aoa_typed,
                    manual_cl=manual_cl, manual_k=manual_k, z_tether=confluence * d,
                )
                mem_prof = None if "两段半椭球" in sh.profile else (sh.radius_at, -sh.a1, sh.a2)
                t_inp = dataclasses.replace(
                    base_inp, volume=vol, surface_area=surf, max_radius=sh.b,
                    membrane_profile=mem_prof, aero_at_q=aero_cb,
                    aux_geometry=lambda r, s=sh: s.auxiliary_geometry(r, 80),
                    fixed_mass=fixed_m,
                    extra_gas_volume_m3=tm["helium_vol"],
                    drag_area=d_area, lift_area=l_area)
                t_inp.aux_ratio = _trial_aux_ratio(prefix, t_inp, aux_margin)
                return t_inp, payload_total

            recommended = recommend_aerostat_size(_trial_airship, low=3.0, high=60.0)
            typed_l = number(prefix, "Length", None)
            auto_mode = (not _size_state[prefix]["manual"]) or typed_l is None
            if auto_mode:
                length = recommended
                _set_auto_size(prefix, "Length", length)
                sync_divide_number(prefix, length * dl_ratio)
            else:
                length = typed_l
            if length <= 0:
                raise ValueError("飞艇长度须大于 0")
            _show_recommended_size(prefix, recommended, length, auto_mode)
        else:
            length = number(prefix, "Length")

        ship = Airship(length, dl_ratio, center_ratio, float(widget(prefix, "DivideNumber").currentText()), sew_width,
                       profile=hull_profile)
        diameter = length * dl_ratio
        volume = ship.calculate_volume()
        surface = ship.calculate_surface_area()
        windward = (diameter / 2) ** 2 * 3.141592653589793
        sew = ship.calculate_sewArea()
        _update_cutting_outputs(prefix, diameter, ship.meridian_length(), surface, sew,
                                float(widget(prefix, "DivideNumber").currentText()), sew_width)
        film_mass = film_unit * (surface + sew)
        x_cb_hull = ship.buoyancy_center()
        cp = ship.prismatic_coeff()

        hull_cd = resolve_drag(prefix, "airship", diameter, length, surface, volume, windward)
        env = drag_report(prefix)
        aoa, tail, tm, x_cb = _tail_state(ship, length, diameter, volume, surface, windward, film_mass, hull_cd,
                                          env["speed"], env["density"], env["temp"])
        put(prefix, "HullCpCb", f"{cp:.3f} / {x_cb / max(length, 1e-9):.2f}L")
        if widget(prefix, "HullCpCb") is not None:
            cb_tip = f"艇身棱柱系数 Cp = {cp:.3f}，主艇身浮心 = {x_cb_hull / max(length, 1e-9):.3f}L"
            if tm["helium_vol"] > 1e-6:
                cb_tip += f"\n计入充氦尾翼（{tm['helium_vol']:.2f} m³，位于 {tm['x_tail'] / max(length, 1e-9):.2f}L）后，全艇合成浮心 = {x_cb / max(length, 1e-9):.3f}L"
            widget(prefix, "HullCpCb").setToolTip(cb_tip)
        if aoa_typed is None:
            widget(prefix, "AoA").setPlaceholderText(f"自动 ({aoa:.1f}°)")
        put(prefix, "TailSurfaceArea", fmt(tail["wetted_area"]))
        put(prefix, "TailWeight", fmt(tm["struct_mass"]))
        if widget(prefix, "TailWeight") is not None:
            if tm.get("baffle_mass", 0.0) > 1e-6:
                widget(prefix, "TailWeight").setToolTip(
                    f"外蒙皮 {tm['skin_mass']:.2f} kg + 内部成型拉筋/隔膜 {tm['baffle_mass']:.2f} kg（约 {tm['baffle_area']:.1f} m²）"
                    f" + 热合缝位/根部补强 {tm['reinforce_mass']:.2f} kg = {tm['struct_mass']:.2f} kg"
                )
            elif tm["frame_mass"] > 1e-6:
                widget(prefix, "TailWeight").setToolTip(
                    f"蒙皮 {tm['skin_mass']:.2f} kg + 骨架 {tm['frame_mass']:.2f} kg = {tm['struct_mass']:.2f} kg"
                )
            else:
                widget(prefix, "TailWeight").setToolTip(f"尾翼估算结构总重 {tm['struct_mass']:.2f} kg")
        polar = aerostat_tail.tail_polar(
            volume, length, diameter, surface, 2.0 * tail["planform"], fin_count, fin_aspect,
            fin_thickness, env["speed"], env["density"], env["temp"], hull_cd * windward,
            manual_tail_cd, fin_taper, fin_sweep, fin_airfoil, layout=fin_layout)
        if manual_cl is not None or manual_k is not None:
            lift_area, drag_extra = hull_aero_areas(volume, aoa, 1.2 if manual_cl is None else manual_cl,
                                                    0.4 if manual_k is None else manual_k)
        else:
            lift_area, drag_extra = tail["lift_area"], tail["drag_extra_area"]
        drag_area = hull_cd * windward + tail["profile_area"] + drag_extra
        show_tail(prefix, tail, manual_tail_cd, manual_cl is not None or manual_k is not None, lift_area, volume, aoa, tm)

        budget_items = [("艇体膜材", film_mass)]
        if tm["included_mass"] > 1e-9:
            budget_items.append((f"尾翼({fin_structure[:3]})", tm["included_mass"]))
        if tm["ballast_mass"] > 1e-9:
            budget_items.append(("纵向配平配重", tm["ballast_mass"]))
        budget_items += [("附件设备", accessories), ("绳组/拉点", ropes), ("其他重量", other), ("客户负载", customer)]

        ballonet_w = widget(prefix, "BallonetLayout")
        ballonet_text = _ctext(ballonet_w, "单副气囊（底部共壳隔膜）")
        ballonet_layout = "dual" if "双" in ballonet_text else "single"
        is_dual_ballonet = (ballonet_layout == "dual")
        dual_area_factor = 1.15 if is_dual_ballonet else 1.0

        geometry = {"volume": volume, "surface": surface, "windward": windward, "sew": sew, "film_mass": film_mass,
                    "aux_geometry": (lambda r, s=ship, f=dual_area_factor: (s.auxiliary_geometry(r)[0] * f, s.auxiliary_geometry(r)[1])),
                    "budget": budget_items,
                    "shape": {"kind": "airship", "a1": ship.a1, "a2": ship.a2, "b": ship.b, "fin_count": tail["fin_count"],
                              "span": tail["span"], "chord": tail["chord"], "planform": tail["planform"],
                              "root_chord": tail["root_chord"], "tip_chord": tail["tip_chord"], "mac": tail["mac"],
                              "taper_ratio": tail["taper_ratio"], "sweep_deg": tail["sweep_deg"], "airfoil": tail["airfoil"],
                              "layout": tail["layout"], "thickness": fin_thickness, "fin_pos_ratio": tail["fin_pos_ratio"],
                              "hull_profile": hull_profile, "hull_pts": ship.profile_points(161),
                              "cp": cp, "x_cb": x_cb, "x_tether": tether_pos * length,
                              "ballonet_layout": ballonet_layout,
                              "divide_n": int(float(widget(prefix, "DivideNumber").currentText())),
                              "sew_width_mm": sew_width,
                              "warp_strain": (number(prefix, "WarpStrain", 0.0) or 0.0) / 100.0,
                              "weft_strain": (number(prefix, "WeftStrain", 0.0) or 0.0) / 100.0},
                    "tail_panel": {"tail": tail, "polar": polar, "aspect": fin_aspect, "aoa": aoa, "trim": tm}}
        fixed_mass = film_mass + payload_total + tm["total_added_mass"]
        inp = common_inputs(prefix, geometry, "airship", fixed_mass, drag_area, lift_area, film_unit, ship.b)
        inp.extra_gas_volume_m3 = tm["helium_vol"]
        inp.membrane_shapes = [(ship.b, ship.a1), (ship.b, ship.a2)]
        inp.membrane_profile = None if "两段半椭球" in ship.profile else (ship.radius_at, -ship.a1, ship.a2)
        inp.hull_length = length
        inp.x_tether_ratio = tether_pos
        inp.tail_weight_kn = kg_to_kn(tm["included_mass"])
        inp.nose_weight_kn = kg_to_kn(nose_mass)
        inp.payload_weight_kn = kg_to_kn(payload_total)
        inp.aero_at_q = aerostat_tail.make_airship_aero_callback(
            volume, length, diameter, x_cb, tether_pos * length, hull_cd * windward, tail,
            total_weight_kn=kg_to_kn(fixed_mass), manual_aoa_deg=aoa_typed,
            manual_cl=manual_cl, manual_k=manual_k, z_tether=confluence * diameter,
        )
        th_preview = resolve_thermal_state(inp)
        sh_eff = th_preview["day_superheat_k"] if th_preview is not None else inp.superheat_k
        nsc_eff = th_preview["night_supercool_k"] if th_preview is not None else inp.night_supercool_k
        extra_r = (inp.extra_gas_volume_m3 / inp.volume) if (inp.volume > 0 and inp.extra_gas_volume_m3 > 0) else 0.0
        update_auto_aux_ratio(prefix, inp.altitude, inp.target_height, inp.field_temp_c, inp.temp_diff_c, sh_eff,
                              inp.fill_temp_c, leak_ratio_of(inp), explicit_fill(inp), aux_margin,
                              night_supercool_k=nsc_eff, extra_ratio=extra_r)
        inp.aux_ratio = number(prefix, "AuxiliaryAirbagRatio", 0.2)
        inp.pull_points = pull_count

        put(prefix, "Diameter", fmt(diameter))
        if aoa_typed is not None:
            inp.pending_notes.append(f"配平攻角为手动指定 {aoa_typed:g}°，未做俯仰配平校核（清空即自动配平）")
        if tail["level"] == "bad":
            inp.pending_notes.append("尾翼偏航静稳定裕度为负，需增大尾翼并用风洞/CFD 数据确认")
        res = analyze(inp)
        modes = tail["lateral"] = advanced_dynamics.airship_lateral_modes(inp, res, tail, x_cb)
        if modes is None:
            put(prefix, "LateralModes", "无法悬浮，未计算")
        else:
            state = "稳定" if modes["stable"] else ("不稳定" if modes["period_s"] else "航向发散")
            period = "" if modes["period_s"] is None else f"，周期 {modes['period_s']:.1f} s"
            put(prefix, "LateralModes", state + (f"：最小阻尼比 {modes['damping_ratio']:.2f}{period}" if state != "航向发散"
                                                 else "：系留点过于靠后或尾翼不足"),
                STYLE_OK if modes["damping_ratio"] >= advanced_dynamics.MIN_LATERAL_DAMPING else STYLE_WARN)
        if aoa_typed is None:
            aoa = res["work"]["trim_aoa_deg"]
            widget(prefix, "AoA").setPlaceholderText(f"自动 ({aoa:.1f}°)")
            geometry["tail_panel"]["aoa"] = aoa
            q_work = res["work"]["wind"]["pressure_target_kpa"]
            if q_work > 0:
                tail["stall_margin_deg"] = tail["stall_deg"] - max(aoa, 0.0)
                show_tail(prefix, tail, manual_tail_cd, manual_cl is not None or manual_k is not None,
                          res["work"]["aero_lift"] / q_work, volume, aoa, tm)
        bspec = ship.ballonet_layout_spec(
            inp.aux_ratio, layout=ballonet_layout,
            unit_lift_kg_m3=res["gas"].get("unit_lift_kg_m3", 1.02), steps=120,
        )
        geometry["shape"]["aux_seam_h"] = bspec["seam_height_m"]
        geometry["shape"]["aux_crown_h"] = bspec["crown_height_m"]
        if bspec["volume_m3"] <= 0:
            put(prefix, "BallonetSpec", "无副气囊")
        elif is_dual_ballonet:
            put(prefix, "BallonetSpec",
                f"前后双囊（前 {bspec['fore_vol_m3']:.1f} / 后 {bspec['aft_vol_m3']:.1f} m³ · 配平 ±{bspec['trim_moment_knm']:.1f} kN·m）")
        else:
            put(prefix, "BallonetSpec",
                f"底部共壳单囊（接缝高 {bspec['seam_height_m']:.2f} m / 顶高 {bspec['crown_height_m']:.2f} m / 净膜 {bspec['diaphragm_area_m2']:.1f} m²）")
        op_kpa = res["work"]["film"].get("operating_kpa") or 0.0
        put(prefix, "HullBendingCap", fmt(aerostat_tail.hull_bending_capacity(op_kpa, ship.b), 1))
        work = show_results(prefix, inp, res, geometry)
        put(prefix, "AeroLift", fmt(kgf(work["aero_lift"]), 1))
    except ValueError as error:
        _report_input_error(prefix, error)
    except Exception as error:  # noqa: BLE001
        logging.exception(error)


def show_tail(prefix, tail, manual_tail_cd, manual_aero, lift_area, volume, aoa, tm=None):
    put(prefix, "FinPlanform", fmt(tail["planform"]))
    put(prefix, "FinSpan", fmt(tail["span"]))
    put(prefix, "FinChord", fmt(tail["chord"]))
    put(prefix, "FinRootTipChord", f"{tail['root_chord']:.2f} / {tail['tip_chord']:.2f} / {tail['mac']:.2f}")
    span_style = STYLE_OK if 0.28 <= tail["span_to_diameter"] <= 0.55 else STYLE_WARN
    put(prefix, "FinSpanRatio", f"{tail['span_to_diameter']:.2f}", span_style)
    put(prefix, "FinAreaRatio", fmt(tail["area_ratio"], 3) + ("（自动）" if tail.get("auto_sized") else ""))
    put(prefix, "FinVolumeGeo", fmt(tail["volume_geo"], 1))
    if tm is not None:
        if tm["ideal_offset"]:
            put(prefix, "FinTrimSummary", "理想抵消（不计入总重与浮力）")
        else:
            net_sign = f"{tm['net_impact_kg']:+.1f} kgf"
            if tm["trim_mode"] == "设备前移配平（不加死重）":
                if tm["payload_shift_m"] > 0.05:
                    shift_txt = f"前移{tm['payload_shift_m']:.2f}m"
                elif tm["payload_shift_m"] < -0.05:
                    shift_txt = f"后移{abs(tm['payload_shift_m']):.2f}m"
                else:
                    shift_txt = "头锥/氦尾已平衡" if (tm["nose_mass"] > 0 or tm["helium_lift_kg"] > 0) else "无需前移"
                put(prefix, "FinTrimSummary",
                    f"浮+{tm['helium_lift_kg']:.1f} / {shift_txt} / 净{net_sign}",
                    STYLE_OK if tm["net_impact_kg"] >= -2.0 else STYLE_WARN)
            else:
                put(prefix, "FinTrimSummary",
                    f"浮+{tm['helium_lift_kg']:.1f} / 配重{tm['ballast_mass']:.1f} / 净{net_sign}",
                    STYLE_OK if tm["net_impact_kg"] >= -2.0 else STYLE_WARN)
            if tm.get("baffle_mass", 0.0) > 1e-6:
                mass_detail = (
                    f"外蒙皮 {tm['skin_mass']:.2f} + 内成型拉筋/隔膜 {tm['baffle_mass']:.2f}"
                    f"（{tm['baffle_area']:.1f} m²）+ 缝位/根部补强 {tm['reinforce_mass']:.2f}"
                )
            else:
                mass_detail = f"蒙皮 {tm['skin_mass']:.2f} + 骨架 {tm['frame_mass']:.2f}"
            widget(prefix, "FinTrimSummary").setToolTip(
                f"{tm['structure_mode']}：结构重 {tm['included_mass']:.2f} kg（{mass_detail}）\n"
                f"主艇身浮心 x_CB={tm['x_cb']:.2f}m，尾翼重心 x_tail={tm['x_tail']:.2f}m（尾翼净力矩 {tm['tail_moment_kgm']:+.1f} kg·m，正=抬头/负=低头）\n"
                f"头锥 {tm['nose_mass']:.1f} kg（力臂 {tm['d_nose']:.2f}m）天然抵消低头力矩 {tm['nose_moment_kgm']:.1f} kg·m\n"
                f"合成净力矩 {tm.get('signed_moment_kgm', tm['trim_moment_kgm']):+.1f} kg·m｜配平：{tm['trim_mode']}（参考前配重 {tm['ref_ballast_mass']:.2f} kg，"
                f"建议载荷 {tm['movable_payload_mass']:.0f} kg 置于 {tm['payload_pos_ratio']:.2f}L 处）\n"
                f"计入总重增量 {tm['total_added_mass']:.2f} kg，尾翼氦浮力 {tm['helium_lift_kg']:.2f} kgf"
            )
    put(prefix, "TailDragUsed", fmt(tail["cd_tail"], 4) + ("*" if manual_tail_cd is not None else ""))
    put(prefix, "FinRe", f"{tail['re_chord']:.2e} / {tail['cl_fin']:.2f}")
    ref = volume ** (2.0 / 3.0)
    equivalent = lift_area / (math.radians(aoa) * ref) if aoa > 1e-6 and ref > 0 else tail["cl_alpha_eq"]
    put(prefix, "CLAlphaUsed", fmt(equivalent, 3) + ("*" if manual_aero else ""))
    put(prefix, "StabilityMargin", fmt(tail["moment_ratio"], 2))
    st_style = {"ok": STYLE_OK, "warn": STYLE_WARN, "bad": STYLE_BAD}.get(tail["level"], "")
    sm_val = tail.get("sm_ratio")
    sm_txt = f"，SM={sm_val:+.2f}L" if sm_val is not None else ""
    put(prefix, "StabilityStatus", f"{tail['grade']}（X_np={tail['x_np_ratio']:.2f}L{sm_txt}）", st_style)
    widget(prefix, "StabilityStatus").setToolTip(
        f"{tail['advice']}\n{tail['span_note']}；{tail.get('te_note', '')}；失速裕度 {tail['stall_margin_deg']:.1f}°\n"
        f"{tail.get('layout_note', '')}"
    )


def _report_input_error(prefix, error):
    message = str(error)
    # 输入过程中的半截数字（如 "1."）不打扰用户；只提示风廓线等格式错误
    if "风廓线" in message or "条目" in message or "高度" in message:
        put(prefix, "Conclusion", f"输入有误：{message}", STYLE_BAD)
    logging.error(message)
