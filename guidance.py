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
    "drift": "浮空器向下风方向占用的范围（缆绳连接点水平漂移 + 囊体半长）是否在允许漂移半径内。用于避开建筑、树木、电线和空域边界。",
    "pitch": "从静风到工作风，配平俯仰角是否始终在载荷（相机、雷达、天线）允许的范围内。要求值以载荷厂家为准。",
    "yaw": "尾翼恢复力矩 ÷ 艇身失稳力矩。小于 1 表示航向静不稳定。这是经验模型，定型前应做风洞或 CFD 确认。",
    "cable": "主系留缆有效强度（破断力 × 强度折减）÷ 阵风峰值拉力，须不小于要求的安全系数。",
    "gust": "模拟阵风先弱后强时的摆动与缆绳伸缩，看动态拉力比准静态峰值放大多少，取刚性缆、弹性缆两种简化模型的较大者。",
    "sway": "飞艇侧向摆动和航向摆动会不会互相激励、越摆越大。两自由度线性模型，只作筛查。",
    "fatigue": "反复的阵风拉力会不会在使用年限内使主缆疲劳。不含绞车卷筒处的弯曲疲劳，那通常才是纤维缆更换的依据。",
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
    "valve": "上升、升温或风机失控时，副气囊的空气能否及时排出，避免囊体超压。按孔口流量估算，以阀门厂家曲线为准。",
    "fault": "风机停机、排气阀卡死时还有多少高度和温度余量。只作提示，用于确定是否需要冗余阀和备用电源。",
    "tear": "膜面出现裂口后是否会自行扩展。按断纱应力集中模型估算，未采用材料库的撕裂强度，定型前应做带切口的双轴试验。",
    "weather": "雨、雪、覆冰的重量能否被净浮力承受。停放时积雪超过允许厚度前必须清除。",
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
    "载荷·设备": "勾选实际携带的设备并填单重。系留高度超过 50 m 时须确认“快速放气装置”（与“防逃逸阀”分开确认）。",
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
<li><b>生存风</b>：缆长不变，浮空器可被风压低；按后果判定：结构强度够、缆绳不拖地、浮空器不压到地面。</li>
<li><b>锚泊</b>：地面停放时的绳组和拉点。</li>
</ul>
<h3>偏离判据（在“风场·系留”步骤的“偏离判据”中设置）</h3>
<ul>
<li><b>工作风</b>：锚点离地角默认 ≥ 45°（缆绳偏角 ≤ 45°）；阵风中缆绳不松弛、不拖地；飞艇可填载荷允许的俯仰角。</li>
<li><b>两个工况</b>：可填允许漂移半径；生存风可填最低高度。</li>
<li>45° 参照美国能源部 ARM 系留气球的操作限值，并非通用标准，请按任务书和适用标准修改。</li>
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
        step = "外形·膜材" if inp.shape == "sphere" else "艇身·膜材"
        lines = [f"在“{step}”步骤选膜材，抗拉强度（经纬取小值）≥ {need.get('FilmStrength', 0)} N/5cm"]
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
        if "被压低到" in text and "悬链角仅" not in text and "拖地" not in text and "地面" not in text and "最低高度" not in text:
            return ["核对该高度和下风向漂移范围内没有建筑、树木或电线；可以接受则不用改设计",
                    "要求大风下保持高度时，增加净浮力（增大尺寸或减重）后复算"]
        if case == "survival":
            return ["增加净浮力（增大尺寸或减重）或减小风阻，使大风下缆绳不拖地、高度满足要求",
                    "或规定风速超过某值前收缆锚泊，并相应降低生存风速"]
        lines = ["增大尺寸（任务需求页“智能初选”）、减轻载荷与设备重量，或降低目标高度"]
        if "小于要求的" in text:
            lines.append("降低工作风速要求也能抬高离地角；任务书允许更大偏角时，改“底部最小离地角”（偏角 = 90° − 离地角）")
        return lines
    if row == "drift":
        return ["缩短缆长（降低目标高度），或增加净浮力使缆绳更陡", "场地允许时放大“允许漂移半径”"]
    if row == "pitch":
        return ["在“尾翼·气动”步骤调整系留拉点位置 (x/L) 或缆绳汇交点深度", "载荷带稳定平台时，可按平台补偿范围放宽“载荷允许俯仰角”"]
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
    if row == "valve":
        valve = res["valve"]
        fan_governs = valve["q_fan_m3_h"] > valve["q_ascent_m3_h"] + valve["q_heating_m3_h"]
        return [f"在“副气囊”步骤把排气阀换为有效通径 ≥ {_ceil(valve['required_diameter_m'] * 1000)} mm"
                f"（{valve['count']} 个），或增加数量",
                "需求由风机失控常开决定，也可换风量更小（仍满足补气需求）的风机" if fan_governs else "或降低升降速度"]
    if row == "fault":
        return ["设两个以上独立安全阀和超压报警；风机最大静压不宜远高于所需值", "也可提高膜材强度"]
    if row == "tear":
        return ["选强度更高的膜材或降低内部超压；核对“织物纱线密度”是否与规格书一致", "缩短巡检间隔，及时修补小破口"]
    if row == "weather":
        weather = res["weather"]
        if weather["mode"] == "unset":
            return ["在“环境·浮力”步骤选择“雨雪天气使用范围”"]
        lines = []
        if case == "mooring":
            lines.append(f"积雪达到 {weather['ground']['allowed_snow_cm']:.1f} cm 前清雪，并把“清雪前最大积雪”改为实际控制值")
        else:
            lines.append("增加净浮力，或把使用范围改为“仅地面停放”，雨雪来临前回收")
        return lines
    if row == "wind":
        return ["先处理其他不合格项；仍不够时降低工作风速要求"]
    if row == "gust":
        if "松弛" in text or "压到地面" in text:
            return ["增加净浮力（增大尺寸或减重），使阵风中缆绳保持张紧", "或降低该工况风速要求；弹性缆为简化模型，重要项目用多体动力学复核"]
        return ["降低工作风速要求，或选更高破断力的缆绳给动态放大留余量"]
    if row == "sway":
        return ["在“尾翼·气动”步骤前移系留拉点或增大尾翼面积比，再看阻尼比是否提高", "定型前用缩比模型或多体动力学分析确认"]
    if row == "fatigue":
        return ["选破断力更高的主缆，或缩短“主缆设计使用年限”并按期更换"]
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
        return ["配备快速放气装置，并在“载荷·设备”步骤选“已配备”；或把目标高度降到 50 m 以下",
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
