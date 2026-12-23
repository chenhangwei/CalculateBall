"""下一步指引：校核项说明、处理办法和所需最小强度（与界面无关）。

所需数值按当前载荷反算，只作为选型提示，不自动写入输入框。
"""
import math

from aerostat_model import FILM_N_PER_5CM_TO_KN_PER_M, req_sf_film
from aerostat_physics import KGF_PER_KN
from aerostat_sizing import (CAT_ALL_SYNTHETIC, filter_cables, load_cable_catalog,
                             min_engineering_cable_diameter_mm)
from check_matrix import CASES, rope_field

STATE_TAG = {"fail": "不合格", "unchecked": "缺数据/待确认", "warn": "注意"}
_PRIORITY = {"fail": 0, "unchecked": 1, "warn": 2}

ROW_HELP = {
    "lift": "浮力能否把缆绳悬空到目标高度，锚点夹角是否满足要求。按最小升力（滞空末期、夜间最冷）判定。",
    "trim": "缆绳拉力、重量和气动力矩能否在某个攻角稳定平衡。找不到稳定攻角时飞艇会俯仰失控。",
    "yaw": "尾翼恢复力矩 ÷ 艇身失稳力矩。小于 1 表示航向静不稳定。这是经验模型，定型前应做风洞或 CFD 确认。",
    "cable": "主系留缆有效强度（破断力 × 强度折减）÷ 阵风峰值拉力，须不小于要求的安全系数。",
    "gust": "用单摆模型模拟阵风中的摆动惯性，看动态拉力比准静态峰值放大多少。简化模型，不含缆绳弹性和松弛冲击。",
    "winch": "拟用绞车的额定拉力是否不小于 拉力系数 × 工作风阵风峰值拉力。",
    "anchor": "拟用配重是否同时满足抗拔与抗滑。未校核基础抗倾覆和地基承载。",
    "power": "供电缆的压降和电流密度是否可行，缆绳米重是否包含了导体重量。",
    "ropes": "旋转连接器到拉点之间的各级支绳，按分叉角和载荷不均系数分配拉力后逐级校核。",
    "pull": "单个拉点分到的载荷与拉点额定拉力之比。",
    "film": "膜材强力 × 接缝效率 ÷ 内压引起的膜应力。",
    "pressure": "内部超压须不小于 超压系数 × 阵风动压，否则迎风面会凹陷。",
    "wrinkle": "艇身最大纵向弯矩不得超过起皱起始弯矩 πΔpR³/2。",
    "gas": "气体膨胀和收缩能否被容积与副气囊容纳。",
    "fan": "鼓风机在气囊运行超压下能否打进气，出风量是否满足下降或过云骤冷时的补气需求。",
    "wind": "能通过全部工作风校核的最大风速（离地 10 m），应不小于设定的工作风速。",
    "law": "系留气球超过 50 m 须装快速放气装置，超过 150 m 原则上不允许（《通用航空飞行管制条例》第三十七条）。",
    "other": "其他需要留意的事项。",
}

STEP_HELP = {
    "任务需求": "先定任务：尺寸（或智能初选）、目标高度、载荷、滞空天数、风速、场地和气象。",
    "外形·膜材": "定囊体尺寸和蒙皮。膜材克重决定自重，抗拉强度用于膜应力校核；点克重框右侧“…”可从膜材库选。",
    "艇身·膜材": "定艇身线型和蒙皮。膜材克重决定自重，抗拉强度用于膜应力校核；点克重框右侧“…”可从膜材库选。",
    "尾翼·气动": "尾翼大小和缆绳连接位置决定稳定性与配平。留空的项目按程序自动选型。",
    "环境·浮力": "气象和气体参数决定浮力；逃逸率与滞空天数决定滞空末期浮力。",
    "副气囊": "副气囊要容得下气体的膨胀与收缩；风机能力限制下降速度。",
    "载荷·设备": "勾选实际携带的设备并填单重。“防逃逸阀”按快速放气装置计。",
    "拉点·绳组": "填各级支绳的破断力和拉点额定拉力，不填则强度为“未校核”。",
    "风场·系留": "选缆绳（点米重框右侧“…”从缆绳库带入直径、米重、破断力），定风场和安全系数要求。",
    "地面系统": "按缆绳拉力给出配重、地锚、绞车和供电缆所需值；填入拟用设备后参与校核。填年平均风速可估算可用天数。",
    "校核明细": "完整的计算结果清单，只读。",
}

HELP_HTML = """
<h3>设计流程</h3>
<ol>
<li><b>任务需求</b>：填目标高度、载荷、风速、场地气象，点“按任务智能初选尺寸”。</li>
<li><b>选材料</b>：膜材（外形·膜材步骤）、主缆（风场·系留步骤），尽量从材料库选。</li>
<li><b>补强度数据</b>：支绳破断力、拉点额定拉力（拉点·绳组步骤）。下方清单会给出所需最小值。</li>
<li><b>处理不合格项</b>：按校核矩阵右侧的“怎么做”逐项处理。</li>
<li><b>比较与定型</b>：“加入对比”保存方案，并排比较后导出报告。</li>
</ol>
<h3>结论含义</h3>
<ul>
<li><b style="color:#15803d">合格</b>：已校核且满足要求。</li>
<li><b style="color:#a16207">注意</b>：不影响总结论，但建议处理。</li>
<li><b style="color:#c2410c">未校核 / 待确认</b>：缺数据或需人工确认。只要存在，总结论就是“待完善”。</li>
<li><b style="color:#b91c1c">不合格</b>：不满足要求，方案不能采用。</li>
</ul>
<h3>三种工况</h3>
<ul>
<li><b>工作风</b>：正常升空作业。</li>
<li><b>生存风</b>：缆长不变，浮空器可被风压低，只要求结构不破坏。</li>
<li><b>锚泊</b>：地面停放时的绳组和拉点。</li>
</ul>
<h3>使用限制</h3>
<p>结果来自工程简化模型。阻力、稳定性和配平应以实测、风洞或 CFD 数据标定后再用于定型；
软件结论不能替代试验验证、检验和法规审批。</p>
"""


def _ceil(value):
    return int(math.ceil(value - 1e-6))


def required_strengths(inp, res):
    """满足安全系数所需的最小值 {输入项键名: 数值}：缆绳/支绳破断力与拉点额定拉力 kgf，膜材强力 N/5cm。"""
    need = {}

    def at_least(key, value):
        need[key] = max(need.get(key, 0), _ceil(value))

    req = inp.requirements
    ropes = []
    for case, working in ((res["work"], True), (res["survival"], False)):
        if inp.cable.strength_factor > 0:
            sf = req.cable_sf if working else req.survival_sf
            at_least("CableBreakingForce", sf * case["peak_tension"] * KGF_PER_KN / inp.cable.strength_factor)
        film = case["film"]
        if film["stress"] is not None and inp.seam_efficiency > 0:
            # 按含囊顶静水压头的应力给值，填入后不再出现囊顶提示
            at_least("FilmStrength", req_sf_film(req, working) * max(film["stress"], film["top_stress"] or 0.0)
                     / (FILM_N_PER_5CM_TO_KN_PER_M * inp.seam_efficiency))
        ropes += case["ropes"]
    ropes += (res.get("mooring") or {}).get("stages", [])
    for row in ropes:
        factor = 1.0 if row["is_pull"] else inp.rope_strength_factor
        if factor > 0:
            at_least(rope_field(row["key"]), row["required"] * row["load"] * KGF_PER_KN / factor)
    return need


def suggest_cable(inp, need_kgf):
    """缆绳库中满足破断力的最轻合成纤维绳说明；没有则返回 None。"""
    try:
        catalog = filter_cables(load_cable_catalog(), CAT_ALL_SYNTHETIC)
    except Exception:
        return None
    minimum = min_engineering_cable_diameter_mm(inp.volume)
    for cable in catalog:
        if cable.breaking_force_kn * KGF_PER_KN >= need_kgf and cable.diameter_mm >= minimum - 1e-9:
            return (f"缆绳库中最轻的候选：{cable.label}（破断力 {cable.breaking_force_kn * KGF_PER_KN:.0f} kgf，"
                    f"{cable.unit_weight_kg_m:g} kg/m）。换绳后拉力会略变，以复核结果为准。")
    return "缆绳库里的合成纤维绳没有满足要求的规格：降低风速要求、减小尺寸，或补充缆绳库。"


def _stage_lines(inp, res, case, is_pull, need):
    if case == "mooring":
        rows = (res.get("mooring") or {}).get("stages", [])
    else:
        rows = res[case]["ropes"]
    word = "额定拉力" if is_pull else "破断力"
    return [f"{row['label']}：{word} ≥ {need[rope_field(row['key'])]} kgf"
            for row in rows if row["is_pull"] == is_pull and rope_field(row["key"]) in need
            and (row["sf"] is None or row["sf"] < row["required"])]


def how_to_fix(row, case, cell, inp, res, need):
    """某一格的处理办法（文字列表）；合格或不适用时为空。"""
    state = cell.state
    if state in ("ok", "na"):
        return []
    text = " ".join(cell.detail)
    if row == "cable":
        value = need.get("CableBreakingForce", 0)
        lines = [f"在“风场·系留”步骤让缆绳破断力 ≥ {value} kgf"
                 + ("（现在未填）" if state == "unchecked" else f"（现 {inp.cable.breaking_force_kn * KGF_PER_KN:.0f} kgf）"),
                 "点缆绳米重框右侧“…”可从缆绳库选择，直径、米重、破断力一起带入"]
        suggestion = suggest_cable(inp, value)
        if suggestion:
            lines.append(suggestion)
        if state == "fail":
            lines.append("也可在“展开工具 → 选型”里自动匹配尺寸与缆绳，或降低风速要求")
        return lines
    if row == "film":
        lines = [f"在“外形·膜材”步骤选膜材，抗拉强度（经纬取小值）≥ {need.get('FilmStrength', 0)} N/5cm"]
        if state == "fail":
            lines.append("或提高接缝效率；或在仍满足超压要求的前提下降低内部超压")
        return lines
    if row in ("ropes", "pull"):
        is_pull = row == "pull"
        lines = _stage_lines(inp, res, case, is_pull, need)
        if lines:
            lines.insert(0, "在“拉点·绳组”步骤填写或换规格，使：")
            if state == "fail":
                lines.append("也可增加拉点或支绳根数、减小 V 形夹角")
            return lines
        return ["在“拉点·绳组”步骤启用绳组和拉点，检查根数并填写强度"]
    if row == "pressure":
        required = res[case]["film"]["required_kpa"] * 1000.0 if case in ("work", "survival") else 0.0
        return [f"在“风场·系留”步骤把内部超压提高到 ≥ {_ceil(required)} Pa（清空则按工作风自动取值）",
                "提高超压会增大膜应力，改后请复核膜材强度"]
    if row == "lift":
        if case == "mooring":
            return ["地面净浮力不足时，减轻重量或增大尺寸；被风压地时设地面防磨垫"]
        return ["增大尺寸（任务需求页“智能初选”）、减轻载荷与设备重量，或降低目标高度",
                "只有生存风提示时，也可在大风前收缆降高"]
    if row == "trim":
        if "手动指定" in text:
            return ["清空“尾翼·气动”步骤里的配平攻角，改为自动配平"]
        return ["在“尾翼·气动”步骤调整系留拉点位置 (x/L)", "增大尾翼面积比，或按实际吊索填写缆绳汇交点深度"]
    if row == "yaw":
        return ["在“尾翼·气动”步骤增大尾翼面积比（清空为自动），或后移尾翼"]
    if row == "wrinkle":
        return ["提高内部超压，或减小长径比（增大径长比）"]
    if row == "gas":
        return ["按下方提示调整副气囊比例或充盈度（“副气囊”步骤）"]
    if row == "fan":
        fan = res["ballonet_fan"]
        other = "或降低内部超压（仍须 ≥ 超压系数 × 阵风动压）"
        if fan["q_avail_m3_h"] > 0:
            other += "、降低升降速度"
        return [f"在“副气囊”步骤换鼓风机：最大静压 Pmax ≥ {_ceil(fan['recommended_p_max_kpa'] * 1000)} Pa，"
                f"单台零压风量 Qmax ≥ {_ceil(fan['recommended_q_max_m3_h'])} m³/h", other]
    if row == "wind":
        return ["先处理其他不合格项；仍不够时降低工作风速要求"]
    if row == "gust":
        return ["降低工作风速要求，或选更高破断力的缆绳给动态放大留余量"]
    if row == "winch":
        return [f"在“地面系统”步骤换额定拉力 ≥ {_ceil(res['ground']['winch']['rated_pull_kgf'])} kgf 的绞车"]
    if row == "anchor":
        return [f"在“地面系统”步骤把配重加到 ≥ {_ceil(res['ground']['anchor']['deadweight_kg'])} kg",
                "或改用经拉拔试验的螺旋地锚（填单根承载力后给出根数）"]
    if row == "power":
        if state == "unchecked":
            return ["在“风场·系留”步骤把缆绳米重改为复合缆（含导体与护套）的实际米重，再复核浮力和拉力"]
        return ["在“地面系统”步骤提高供电电压、降低功率，或加大导体截面（注意重量增加）"]
    if row == "law":
        return ["在“载荷·设备”步骤勾选“防逃逸阀”（快速放气装置），或把目标高度降到 50 m 以下",
                "超过 150 m 需另行取得空域许可"]
    return ["按下方提示核对"]


def next_actions(matrix, inp, res):
    """按优先级排列的待处理事项：[{row, case, state, title, steps, field_key}]。"""
    need = required_strengths(inp, res)
    names = dict(CASES)
    actions = []
    for order, (row, label, by_case) in enumerate(matrix["rows"]):
        cells = [(case, cell) for case, cell in by_case.items() if cell.state in _PRIORITY]
        if not cells:
            continue
        case, worst = min(cells, key=lambda item: _PRIORITY[item[1].state])
        same = [(c, cell) for c, cell in cells if cell.state == worst.state]
        steps = []
        for c, cell in same:
            for line in how_to_fix(row, c, cell, inp, res, need):
                if line not in steps:
                    steps.append(line)
        actions.append({"row": row, "case": case, "state": worst.state,
                        "title": f"{label}（{'、'.join(names[c] for c, _ in same)}）",
                        "steps": steps, "field_key": worst.field_key, "order": order})
    # 最大允许风速由其他项派生，有别的不合格时排到最后
    actions.sort(key=lambda a: (_PRIORITY[a["state"]], a["row"] == "wind", a["order"]))
    return actions
