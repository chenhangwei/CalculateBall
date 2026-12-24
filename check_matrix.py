"""校核矩阵：把一次分析结果整理成“校核项 × 工况”的表格（与界面无关）。

总结论与 aerostat_model.overall_status 同源；每条不合格、提示和待确认信息都归到某一格，
因此总结论不合格时矩阵里一定有红格，待完善时一定有“未校核”格。
"""
from dataclasses import dataclass, field

from advanced_dynamics import MIN_LATERAL_DAMPING
from aerostat_model import overall_status, req_sf_film
from aerostat_physics import KGF_PER_KN, kn_to_kg
from aerostat_wind import beaufort_level

CASES = (("work", "工作风"), ("survival", "生存风"), ("mooring", "锚泊"))
STATE_TEXT = {"ok": "合格", "warn": "注意", "unchecked": "未校核", "fail": "不合格", "na": "不适用"}
_SEVERITY = {"na": 0, "ok": 1, "warn": 2, "unchecked": 3, "fail": 4}
ROW_LABELS = {
    "lift": "升空与缆绳姿态",
    "drift": "水平漂移范围",
    "pitch": "载荷俯仰角",
    "trim": "俯仰配平",
    "yaw": "偏航静稳定",
    "sway": "横摆—偏航动稳定",
    "cable": "主系留缆强度",
    "fatigue": "主缆张力疲劳",
    "gust": "阵风动态响应",
    "ropes": "绳组强度",
    "pull": "拉点强度",
    "film": "膜材强度",
    "pressure": "运行超压",
    "wrinkle": "艇身抗起皱",
    "gas": "气体与副气囊",
    "fan": "副气囊风机",
    "valve": "副气囊排气阀",
    "fault": "压力系统故障",
    "tear": "膜材裂口容限",
    "weather": "雨雪冰增重",
    "winch": "系留绞车",
    "anchor": "系留点配重",
    "power": "系留供电缆",
    "wind": "最大允许风速",
    "law": "法规高度要求",
    "other": "其他事项",
}


@dataclass
class Cell:
    state: str = "na"
    text: str = "—"
    margin: float = None            # 裕度 = 实际 ÷ 要求 − 1
    field_key: str = ""             # 点击后定位的输入项
    detail: list = field(default_factory=list)

    def raise_to(self, state):
        if _SEVERITY[state] > _SEVERITY[self.state]:
            self.state = state


def classify(text):
    """按校核提示文字归到矩阵行。"""
    if text.startswith("雨雪冰"):
        return "weather"
    if text.startswith("压力系统故障"):
        return "fault"
    if "动态放大" in text or "阵风中" in text:
        return "gust"
    if "漂移半径" in text:
        return "drift"
    if "载荷允许" in text:
        return "pitch"
    if "最低高度" in text or "风压到地面" in text:
        return "lift"
    if "绞车" in text:
        return "winch"
    if "地锚" in text:
        return "anchor"
    if "供电" in text:
        return "power"
    if "俯仰" in text or "配平攻角" in text:
        return "trim"
    if "偏航" in text:
        return "yaw"
    if "起皱安全系数" in text or "弯矩" in text:
        return "wrinkle"
    if "主系留缆安全系数" in text:
        return "cable"
    if "膜材安全系数" in text or "压应力" in text:
        return "film"
    if "超压" in text:
        return "pressure"
    if "快速放气" in text or "限高" in text:
        return "law"
    if "拉点" in text and "安全系数" in text:
        return "pull"
    if "安全系数" in text or "吊索" in text or "锚泊主绳数量" in text:
        return "ropes"
    if any(word in text for word in ("超重", "拖地", "锚点夹角", "悬链角", "缆长固定", "压向地面", "净浮力")):
        return "lift"
    return "other"


def _ratio_cell(value, required, field_key):
    if value is None:
        return Cell("unchecked", f"缺强度数据（要求 ≥ {required:g}）", None, field_key)
    return Cell("ok" if value >= required else "fail", f"{value:.2f}，需 ≥ {required:g}", value / required - 1.0,
                field_key)


def _stage_cell(rows, field_key_of):
    """绳组/拉点：有缺数据的级别即“未校核”，否则取裕度最小的一级。"""
    if not rows:
        return Cell()
    detail = [f"{r['label']}：单肢载荷 {r['load'] * KGF_PER_KN:.1f} kgf，"
              + (f"安全系数 {r['sf']:.2f}（要求 ≥ {r['required']:g}）" if r["sf"] is not None else "未输入破断力/额定拉力")
              for r in rows]
    known = [r for r in rows if r["sf"] is not None]
    missing = [r for r in rows if r["sf"] is None]
    weakest = min(known, key=lambda r: r["sf"] / r["required"]) if known else None
    if missing:
        cell = Cell("unchecked", f"{missing[0]['label']}缺强度数据", None, field_key_of(missing[0]["key"]), detail)
        if weakest is not None and weakest["sf"] < weakest["required"]:
            cell = _ratio_cell(weakest["sf"], weakest["required"], field_key_of(weakest["key"]))
            cell.detail = detail
        return cell
    cell = _ratio_cell(weakest["sf"], weakest["required"], field_key_of(weakest["key"]))
    cell.detail = detail
    return cell


def rope_field(key):
    return {"PullPoint": "PullRating", "MoorPullPoint": "MoorPullRating",
            "NosePullPoint": "NosePullRating"}.get(key, f"{key}Break")


def _case_cells(inp, case, working):
    req = inp.requirements
    mean, film = case["mean"], case["film"]
    cells = {}

    size_field = "Diameter" if inp.shape == "sphere" else "Length"
    if mean["flyable"]:
        angle = mean["angle_deg"]
        limited = working and req.min_angle_deg > 0
        margin = angle / req.min_angle_deg - 1.0 if limited else None
        text = f"离地角 {angle:.1f}°，需 ≥ {req.min_angle_deg:g}" if limited else f"悬链角 {angle:.1f}°"
        cells["lift"] = Cell("ok", text, margin, size_field)
        cells["lift"].detail = [f"锚点悬链角 {angle:.1f}°（缆绳偏角 {90.0 - angle:.1f}°），缆长 {mean['cable_length']:.0f} m，"
                                f"水平漂移 {mean['drift']:.0f} m（能否悬空按最小升力判定）"]
        if case["blown_down"]:
            cells["lift"].detail.append(f"缆长固定，浮空器高度由 {inp.target_height:.0f} m 降到 {case['height']:.1f} m")
    else:
        cells["lift"] = Cell("warn", "缆绳拖地", None, size_field)
    if not working and case["blown_down"] and case["height"] <= 1.0:
        cells["lift"] = Cell("warn", "压到地面", None, size_field)

    reach = case.get("reach_m")
    if req.max_drift_m > 0 and reach is not None:
        cells["drift"] = Cell("ok", f"{reach:.0f} m，需 ≤ {req.max_drift_m:g}",
                              req.max_drift_m / reach - 1.0 if reach > 0 else None, "MaxDrift",
                              [f"缆绳连接点水平漂移 {mean['drift']:.0f} m + 囊体半长；风向改变时按该半径扫过一圈"])
    pitch = case.get("pitch_deg")
    if pitch is not None:
        cells["pitch"] = Cell("ok", f"{case['pitch_wind']} {pitch:+.1f}°，需 ±{req.max_pitch_deg:g} 内",
                              req.max_pitch_deg / abs(pitch) - 1.0 if pitch else None, "MaxPitch",
                              ["静风与工作风平均风速两端配平角中偏离较大者，不含阵风引起的俯仰摆动"])

    if case.get("trim_aoa_deg") is not None and inp.shape == "airship":
        cells["trim"] = Cell("ok", f"配平 {case['trim_aoa_deg']:+.1f}°", None, "TetherPointPos",
                             ["对浮心的俯仰力矩平衡：缆绳拉力、重力摆、艇身失稳力矩与尾翼力矩之和为零"])

    req_cable = req.cable_sf if working else req.survival_sf
    cells["cable"] = _ratio_cell(case["cable_sf"], req_cable,
                                 "CableBreakingForce" if case["cable_sf"] is None else "CableDiameter")
    cable = inp.cable
    if case["cable_sf"] is not None:
        cells["cable"].detail = [
            f"有效强度 = 破断力 {cable.breaking_force_kn * KGF_PER_KN:.0f} kgf × 折减 {cable.strength_factor:g}"
            f" = {cable.breaking_force_kn * cable.strength_factor * KGF_PER_KN:.0f} kgf",
            f"阵风峰值拉力 {case['peak_tension'] * KGF_PER_KN:.0f} kgf（取最小、最大升力两端较大值）"]

    cells["ropes"] = _stage_cell([r for r in case["ropes"] if not r["is_pull"]], rope_field)
    cells["pull"] = _stage_cell([r for r in case["ropes"] if r["is_pull"]], rope_field)

    cells["film"] = _ratio_cell(film["sf"], req_sf_film(req, working), "FilmStrength")
    if film["sf"] is not None:
        cells["film"].detail = [f"有效强度 {film['strength']:.2f} kN/m（强力 × 接缝效率）÷ 膜应力 {film['stress']:.2f} kN/m"]

    if film["operating_kpa"] is not None:
        need, have = film["required_kpa"] * 1000.0, film["operating_kpa"] * 1000.0
        automatic = inp.overpressure_kpa is None
        cells["pressure"] = Cell(
            "ok" if have + 1e-9 >= need else "warn",
            f"{have:.0f} Pa，需 ≥ {need:.0f}" + ("（自动）" if automatic and working else ""),
            None if automatic or need <= 0 else have / need - 1.0, "OverPressure",
            [f"所需超压 = {req.overpressure_k:g} × 阵风动压 = {need:.0f} Pa"])

    bending = case.get("bending")
    if bending is not None and bending.get("wrinkle_sf") is not None:
        sf = bending["wrinkle_sf"]
        cells["wrinkle"] = Cell("ok" if sf >= 1.0 else "warn", f"{sf:.2f}，需 ≥ 1.0", sf - 1.0, "OverPressure",
                                [f"起皱起始弯矩 πΔpR³/2 = {bending['m_crit_knm']:.1f} kN·m ÷ 最大纵向弯矩 "
                                 f"{bending['m_max_knm']:.1f} kN·m"])
    return cells


def _mooring_cells(inp, moor):
    cells = {"lift": Cell("ok", f"净浮力 {kn_to_kg(moor['net_lift']):.0f} kgf", None, "MoorWind",
                          [f"锚泊风 {moor['speed']:.1f} m/s（{beaufort_level(moor['speed'])}级），"
                           f"风阻 {kn_to_kg(moor['drag']):.0f} kgf"])}
    cells["ropes"] = _stage_cell([r for r in moor["stages"] if not r["is_pull"]], rope_field)
    cells["pull"] = _stage_cell([r for r in moor["stages"] if r["is_pull"]], rope_field)
    if not moor["stages"]:
        cells["ropes"] = Cell("unchecked", "缺锚泊绳数据", None,
                              "NoseRopeBreak" if moor["mode"] == "nose" else "MoorMainRopeBreak")
    return cells


def _fan_cell(fan):
    need, have = fan["q_req_m3_h"], fan["q_avail_m3_h"]
    state = "ok" if fan["fan_ok"] else "fail"
    detail = [f"需求 = 下降补气 {fan['q_req_descent_m3_h']:.0f} + 过云骤冷 {fan['q_req_cooling_m3_h']:.0f} m³/h；"
              f"运行超压 {fan['operating_kpa'] * 1000:.0f} Pa 下可出风 {have:.0f} m³/h"]
    if have <= 0:
        return Cell(state, f"静压 {fan['p_max_kpa'] * 1000:.0f} Pa，需 > {fan['operating_kpa'] * 1000:.0f}",
                    -1.0, "FanPMax", detail)
    return Cell(state, f"出风 {have:.0f} m³/h，需 ≥ {need:.0f}", have / need - 1.0 if need > 0 else None,
                "FanQMax", detail)


def _safety_cells(inp, res):
    """排气阀、压力系统故障、裂口容限（工作风列）与雨雪冰（升空→工作风列，停放→锚泊列）。"""
    work, mooring = {}, {}
    valve = res.get("valve")
    if valve is not None and valve["ok"] is not None:
        need, have = valve["q_req_m3_h"], valve["q_avail_m3_h"]
        work["valve"] = Cell("ok" if valve["ok"] else "fail", f"可排 {have:.0f} m³/h，需 ≥ {need:.0f}",
                             have / need - 1.0 if need > 0 else None, "ValveDiameter",
                             [f"上升 {valve['q_ascent_m3_h']:.0f} + 日照升温 {valve['q_heating_m3_h']:.0f}，"
                              f"或风机常开 {valve['q_fan_m3_h']:.0f} m³/h，取较大者"])
    faults = res.get("faults")
    if faults is not None and faults["climb_margin_m"] is not None:
        work["fault"] = Cell("warn" if faults["warnings"] else "ok",
                             f"停风机可降 {faults['descent_margin_m']:.0f} m / 阀卡死可升 {faults['climb_margin_m']:.0f} m",
                             None, "OverPressure", list(faults["warnings"]))
    tear = res.get("tear")
    if tear is not None:
        ok = tear["critical_mm"] >= inp.slit_limit_mm
        work["tear"] = Cell("ok" if ok else "warn",
                            f"临界 {tear['critical_mm']:.0f} mm，需 ≥ {inp.slit_limit_mm:g}", None, "YarnDensity",
                            [f"母材安全系数 {tear['base_sf']:.1f}，裂口超过临界长度可能失稳扩展（未计纱线滑移，偏保守）"])
    weather = res.get("weather")
    if weather is not None:
        for row in weather["aloft"]:
            text = f"{row['kind']} {row['mass_kg']:.0f} kg，" + (
                f"悬链角 {row['angle_deg']:.1f}°" if row["flyable"] else "拖地")
            if "weather" not in work or not row["flyable"]:
                work["weather"] = Cell("ok", text, None, "WeatherMode")
        ground = weather["ground"]
        if ground is not None:
            mooring["weather"] = Cell("ok", f"{ground['kind']} {ground['mass_kg']:.0f} kg，积雪限 "
                                            f"{ground['allowed_snow_cm']:.1f} cm", None, "SnowDepth")
        elif weather["mode"] == "none":
            work["weather"] = Cell("na", "仅限干燥天气", None, "WeatherMode")
        for state, texts in (("fail", weather["failures"]), ("warn", weather["warnings"])):
            for text in texts:
                cells = mooring if ground is not None and "升空" not in text else work
                cell = cells.setdefault("weather", Cell("ok", "未选择使用范围", None, "WeatherMode"))
                cell.raise_to(state)
                cell.detail.append(text)
    return work, mooring


def _ground_cells(res, cells):
    """阵风动态响应；填了拟用设备或供电需求时给出绞车、配重、供电缆的校核格。"""
    for case, response in (res.get("dynamics") or {}).items():
        if response is None:
            continue
        sf = res[case]["cable_sf"]
        elastic = response["elastic"] or {}
        text = f"放大 {response['factor']:.2f} 倍"
        if elastic.get("touchdown"):
            text = "阵风中压到地面"
        elif case == "work" and elastic.get("slack"):
            text = "阵风中缆绳松弛"
        cells[case]["gust"] = Cell(
            "ok", text, None, "GustResponse",
            [f"摆动周期 {response['period_s']:.1f} s，阻尼比 {response['damping_ratio']:.2f}，"
             f"最大偏角 {response['max_angle_deg']:.0f}°（自竖直量起）；刚性缆放大 {response['rigid_factor']:.2f} 倍"]
            + ([f"弹性缆放大 {response['elastic']['factor']:.2f} 倍，轴向周期 {response['elastic']['axial_period_s']:.1f} s"
                + ("，过程中缆绳松弛再张紧" if response["elastic"]["slack"] else "")
                + ("，阵风中会被压到地面" if response["elastic"]["touchdown"] else "")] if response["elastic"] else [])
            + ([f"折减风速 {response['reduced_velocity']:.0f}：圆球大于约 5 时可能出现幅度接近一个直径的横向摆动，"
                "平均阻力也会增大，本软件未计入，应留裕度或加稳定装置"]
               if (response["reduced_velocity"] or 0.0) > 5.0 else [])
            + ([f"计入放大后缆绳安全系数 {sf / max(response['factor'], 1.0):.2f}"] if sf is not None else []))
    ground = res.get("ground")
    if ground is None:
        return
    params = ground["params"]
    if params.chosen_winch_pull_kgf:
        need = ground["winch"]["rated_pull_kgf"]
        have = params.chosen_winch_pull_kgf
        cells["work"]["winch"] = Cell("ok", f"{have:.0f} kgf，需 ≥ {need:.0f}", have / need - 1.0, "ChosenWinchPull",
                                      [f"制动保持力另需 ≥ {ground['winch']['brake_kgf']:.0f} kgf"])
    if params.chosen_deadweight_kg:
        need = ground["anchor"]["deadweight_kg"]
        have = params.chosen_deadweight_kg
        cells["work"]["anchor"] = Cell("ok", f"{have:.0f} kg，需 ≥ {need:.0f}", have / need - 1.0, "ChosenDeadweight",
                                       [f"控制工况：{ground['anchor']['governing']}"])
    power = ground["power"]
    if power is not None:
        text = "无可行截面" if power["drop_pct"] is None else (
            f"压降 {power['drop_pct']:.1f}%，需 ≤ {params.max_drop_pct:g}%")
        cells["work"]["power"] = Cell("ok", text, None, "SupplyVoltage")


def build_matrix(inp, res, tail=None):
    """返回 {"rows": [(key, label, {case: Cell})], "status", "controlling"}。"""
    cells = {"work": _case_cells(inp, res["work"], True), "survival": _case_cells(inp, res["survival"], False)}
    moor = res.get("mooring")
    cells["mooring"] = _mooring_cells(inp, moor) if moor is not None else {}
    _ground_cells(res, cells)

    def cell(case, row):
        return cells[case].setdefault(row, Cell("ok", "—"))

    def note(case, text, state):
        target = cell(case, classify(text))
        target.raise_to(state)
        if target.text == "—":
            target.text = STATE_TEXT[target.state]
        target.detail.append(text)

    for case, source in (("work", res["work"]), ("survival", res["survival"]), ("mooring", moor)):
        if source is None:
            continue
        for text in source["failures"]:
            note(case, text, "fail")
        for text in source["warnings"]:
            note(case, text, "warn")

    gas = res["gas"]
    cells["work"]["gas"] = Cell("ok", f"充盈度 {gas['fill_fraction']:.3f}", None, "AuxiliaryAirbagRatio")
    for texts, state in ((gas["alarms"], "fail"), (gas["warnings"], "warn")):
        for text in texts:
            cells["work"]["gas"].raise_to(state)
            cells["work"]["gas"].detail.append(text)

    fan = res.get("ballonet_fan")
    if fan is not None and fan["fan_ok"] is not None:
        cells["work"]["fan"] = _fan_cell(fan)
    work_safety, mooring_safety = _safety_cells(inp, res)
    cells["work"].update(work_safety)
    cells["mooring"].update(mooring_safety)

    fatigue = res.get("fatigue")
    if fatigue is not None:
        years = fatigue["life_years"]
        cells["work"]["fatigue"] = Cell(
            "ok" if fatigue["ok"] else "warn",
            ("> 100" if years > 100 else f"{years:.1f}") + f" 年，需 ≥ {fatigue['required_years']:g}", None, "ServiceYears",
            ["按 API RP 2SK 六股钢丝绳张力疲劳曲线和场地风速分布累计；不含卷筒、导向轮处的弯曲疲劳"])
    if tail is not None and tail.get("lateral"):
        modes = tail["lateral"]
        good = modes["damping_ratio"] >= MIN_LATERAL_DAMPING
        cells["work"]["sway"] = Cell(
            "ok" if good else "warn", f"最小阻尼比 {modes['damping_ratio']:.2f}" + ("" if modes["stable"] else "（发散）"),
            None, "TetherPointPos", ["侧向摆动与航向耦合的线性化模型，未含滚转、俯仰和缆绳动态"
                                     + ("" if modes["period_s"] is None else f"；该模态周期 {modes['period_s']:.1f} s")])
    if tail is not None:
        ratio = tail["moment_ratio"]
        cells["work"]["yaw"] = Cell("ok" if tail["level"] == "ok" else "warn", f"力矩比 {ratio:.2f}", ratio - 1.0,
                                    "FinAreaRatioInput", [tail["advice"]])

    for text in res.get("pending_notes") or []:
        note("work", text, "unchecked")
        row = classify(text)
        cells["work"][row].margin = None
        if row == "law":
            cells["work"][row].text = "需确认"
            cells["work"][row].field_key = "RapidDeflation" if "快速放气" in text else "TargetHeight"
        elif row == "trim":
            cells["work"][row].field_key = "AoA"

    ground = res.get("ground")
    if ground is not None:
        for text in ground["failures"]:
            note("work", text, "fail")
        for text in ground["pending"]:
            note("work", text, "unchecked")
            cells["work"][classify(text)].field_key = "CableUnitWeight"

    max_wind = res.get("max_wind")
    status = overall_status(res)
    if max_wind is not None:
        work_v10 = res["work"]["wind"]["speed_10"]
        speed = max_wind["speed_10"] if max_wind["scale"] > 0 else 0.0
        enough = max_wind["scale"] >= 1.0
        cells["work"]["wind"] = Cell(
            "ok" if enough else ("fail" if status["state"] == "fail" else "warn"),
            f"{speed:.1f} m/s（{beaufort_level(speed)}级），需 ≥ {work_v10:.1f}（{beaufort_level(work_v10)}级）",
            max_wind["scale"] - 1.0, "WindPressure",
            ["满足全部工作风校核的最大风速（离地 10 m），与设定工作风速比较"])

    keys = [key for key in ROW_LABELS if any(key in cells[case] for case, _ in CASES)]
    rows = [(key, ROW_LABELS[key], {case: cells[case].get(key, Cell()) for case, _ in CASES}) for key in keys]
    return {"rows": rows, "status": status, "controlling": controlling_item(rows)}


def controlling_item(rows):
    """控制项：优先不合格（无数值的最优先），否则裕度最小者；返回 (行名, 工况名, Cell) 或 None。

    最大允许风速由其他校核派生，只在没有别的可指认项时作为控制项。
    """
    names = dict(CASES)
    found = [(key, (label, names[case], c)) for key, label, by_case in rows for case, c in by_case.items()]
    for pool in ([item for key, item in found if key != "wind"], [item for _, item in found]):
        failed = [item for item in pool if item[2].state == "fail"]
        if failed:
            return min(failed, key=lambda item: float("-inf") if item[2].margin is None else item[2].margin)
    for pool in ([item for key, item in found if key != "wind"], [item for _, item in found]):
        measured = [item for item in pool if item[2].margin is not None and item[2].state in ("ok", "warn")]
        if measured:
            return min(measured, key=lambda item: item[2].margin)
    return None


def controlling_text(matrix):
    item = matrix["controlling"]
    if item is None:
        return "控制项：无可比较的数值"
    label, case, cell = item
    margin = "" if cell.margin is None else f"，裕度 {cell.margin * 100:+.0f}%"
    return f"控制项：{case} · {label}（{cell.text}）{margin}"
