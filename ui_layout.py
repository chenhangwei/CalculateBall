"""界面组装：声明式字段登记 + 按设计流程把现有行重新分组。

页面结构（气球页 / 飞艇页相同）：
    顶部    设计结论条（工作风、生存风、最大允许风速）
    四列    ① 外形与材料  ② 场地·气体·浮力  ③ 重量清单  ④ 系留缆绳与风
    底部    ⑤ 校核结果（工作风 | 生存风），⑥ 设计示意图（受力姿态、外形、风廓线、浮力重量、选型曲线）
输入项统一蓝底，只读结果统一灰底；力的单位为 kgf，质量为 kg，风压为 Pa。
"""
import logging

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                             QScrollArea, QSizePolicy, QTextEdit, QVBoxLayout, QWidget)

from aerostat_tail import AIRFOIL_OPTIONS, FIN_LAYOUT_OPTIONS, FIN_STRUCTURE_OPTIONS, FIN_TRIM_OPTIONS, load_tail_tubes
from aerostat_wind import TERRAIN_OPTIONS, WIND_MODES, beaufort_level, beaufort_name, beaufort_text
from Airship import HULL_PROFILE_OPTIONS
from diagrams import DiagramPanel
from ui_tips import apply_tips
from weather_loads import MODES as WEATHER_MODES

INPUT_STYLE = "QLineEdit:enabled, QComboBox:enabled { background-color: rgb(83, 209, 255); color: #102030; }"
ROW_STRETCH = (4, 6, 1)
PAGE_DEFAULTS = {"Sphere": {"FittingDrag": "0.02"}, "AirShip": {"FittingDrag": "0.01"}}
PAGE_LABELS = {
    "Sphere": {"RecommendedSize": "初选推荐直径："},
    "AirShip": {"RecommendedSize": "初选推荐长度：",
                "MoorMainTension": "头锥拉力（水平风载）：", "MoorHeight": "锚泊计算高度（头锥）：",
                "MoorPullLoad": "头锥拉点单点载荷：", "MoorPullSF": "头锥拉点安全系数："},
}


def _f(kind, label, unit="", default="", tip="", placeholder="", items=None):
    return dict(kind=kind, label=label, unit=unit, default=default, tip=tip, placeholder=placeholder, items=items)


# 新增字段登记：键 → 规格。对象名为 f"{前缀}{键}LineEdit"（下拉框为 ComboBox）。
FIELDS = {
    # ---- 风 ----
    "WindMode": _f("combo", "风速输入方式：", items=WIND_MODES,
                   tip="10 m 参考风速：风级表口径，适用目标高度不超过梯度风高度（约 300～550 m）；\n"
                       "目标高度设计风速：直接给工作高度处风速（建议 >500 m 时使用，取自站点探空统计）；\n"
                       "自定义风廓线表：逐点给出高度—平均风速。"),
    "SurvivalWind": _f("in", "生存风速：", "m/s", "20", "与工作风速同一参考位置的生存（极端）工况平均风速"),
    "WindTable": _f("in", "工作风廓线：", "", "", "格式 高度:风速，用逗号分隔，例：10:8, 300:15, 1000:22（m，m/s，平均风）",
                    "10:8, 300:15, 1000:22"),
    "SurvivalWindTable": _f("in", "生存风廓线：", "", "", "格式同工作风廓线", "10:15, 300:28, 1000:40"),
    "WindTerrain": _f("combo", "地面粗糙度：", items=TERRAIN_OPTIONS,
                      tip="GB 50009-2012 地面粗糙度类别：只决定梯度风高度以下的剖面形状与湍流强度"),
    "GustFactor": _f("in", "阵风系数：", "", "", "留空 = 自动（GB 50009 随高度、地貌变化）；填数值 = 全高度取定值",
                     "自动（随高度）"),
    "FreeTurbulence": _f("in", "自由大气湍流强度：", "", "0.07",
                         "梯度风高度以上湍流强度渐变到该值（工程假设，建议用站点实测阵风数据校准）"),
    "UpperWindShear": _f("in", "高空风切变率：", "m/s/km", "",
                         "梯度风高度以上自由大气的平均风速垂向梯度（m/s/km）。\n"
                         "留空 = 自动：目标高度 ≤ 梯度风高度时取 0，超过梯度风高度时自动切换为 4.0 m/s/km；\n"
                         "填 0 = 强制按 GB 50009 截断取恒定；填其他数值 = 手动覆盖（中纬度常见 3～6 m/s/km）",
                         "自动（超梯度高 4.0）"),
    # ---- 地面系统：地锚与绞车 ----
    "GroundFriction": _f("in", "配重与地面摩擦系数：", "", "0.5", "重力式配重抗滑用；按地面材质取值（混凝土对土约 0.4～0.6）"),
    "AnchorSlidingSF": _f("in", "抗滑安全系数：", "", "1.5", "工程假设默认值 1.5"),
    "AnchorUpliftSF": _f("in", "抗拔安全系数：", "", "1.5", "工程假设默认值 1.5"),
    "AnchorCapacity": _f("in", "单根地锚允许承载力：", "kgf", "",
                         "螺旋锚/打入锚经现场拉拔试验确认的允许值；填写后给出所需根数", "按拉拔试验"),
    "ChosenDeadweight": _f("in", "拟用系留点配重：", "kg", "",
                           "绞车、车辆有效压重与配重块之和；填写后参与校核，留空只给所需值", "可不填"),
    "AnchorDeadweight": _f("out", "系留点所需配重：", "kg", tip="按工作风、生存风、静风三种缆绳拉力方向取最大（抗拔与抗滑）"),
    "AnchorConcrete": _f("out", "折合混凝土：", "m³", tip="按 2400 kg/m³"),
    "ScrewAnchorCount": _f("out", "系留点地锚根数：", "", tip="抗拔安全系数 × 最大缆绳拉力 ÷ 单根允许承载力"),
    "MooringAnchorOut": _f("out", "锚泊地锚：", "", tip="球体按最不利主绳拉力；飞艇按腹下拉绳承担的向上净力"),
    "WinchSF": _f("in", "绞车拉力系数：", "", "1.5", "绞车额定拉力 ≥ 该系数 × 工作风阵风峰值拉力（工程假设）"),
    "BrakeSF": _f("in", "制动保持系数：", "", "1.5", "制动/棘轮保持力 ≥ 该系数 × 生存风阵风峰值拉力（工程假设）"),
    "WinchEfficiency": _f("in", "绞车传动效率：", "", "0.7", "电机到缆绳的总效率"),
    "DrumRatio": _f("in", "卷筒直径比 D/d：", "", "20", "卷筒直径 ÷ 缆径；合成纤维绳常取 16～25，钢丝绳更大，以缆绳厂家要求为准"),
    "SpareLength": _f("in", "缆长余量：", "%", "10", "卷筒容绳量和供电缆长度在悬空缆长上增加的余量"),
    "ChosenWinchPull": _f("in", "拟用绞车额定拉力：", "kgf", "", "填写后参与校核，留空只给所需值", "可不填"),
    "WinchPull": _f("out", "所需绞车额定拉力：", "kgf"),
    "WinchBrake": _f("out", "所需制动保持力：", "kgf"),
    "WinchPower": _f("out", "收缆电机功率：", "kW", tip="工作风峰值拉力 × 升降速度 ÷ 传动效率"),
    "DrumSize": _f("out", "卷筒与容绳：", "", tip="卷筒直径、宽度、缠绕层数与挡边外径（宽度取 1.5 倍直径）"),
    # ---- 地面系统：供电缆 ----
    "LoadPower": _f("in", "空中设备功率：", "W", "", "经系留缆供电的设备功率；留空表示不做供电缆选型", "不供电可留空"),
    "SupplyVoltage": _f("in", "供电电压：", "V", "", "地面端直流或单相交流有效值；不做三相与高频升压计算", "如 220"),
    "MaxVoltDrop": _f("in", "允许压降：", "%", "10", ""),
    "ConductorSection": _f("in", "单芯导体截面：", "mm²", "", "留空 = 按压降与电流密度自动选标准截面", "自动"),
    "PowerSection": _f("out", "采用导体截面：", "mm²"),
    "PowerElectric": _f("out", "电流 / 压降 / 线损：", "", tip="双芯铜导体，20 ℃ 电阻率"),
    "PowerMass": _f("out", "导体重量：", "", tip="两芯铜导体本身重量，不含绝缘、护套和加强件；缆绳米重应包含全部"),
    # ---- 地面系统：阵风动态与年可用天数 ----
    "MeanWindSpeed": _f("in", "场地年平均风速（10 m）：", "m/s", "", "来自气象站或实测；留空不计算可用天数", "气象资料"),
    "WeibullK": _f("in", "威布尔形状参数 k：", "", "2.0", "内陆常见 1.6～2.2；没有资料取 2（瑞利分布）"),
    "Availability": _f("out", "年可用天数（估算）：", "", tip="平均风速不超过“工作风速与最大允许风速较小值”的时间折合天数"),
    "StormHours": _f("out", "超限小时数（估算）：", "", tip="威布尔分布外推，对极端大风不可靠，不能代替重现期风速统计"),
    "GustResponse": _f("out", "阵风动态响应：", "", tip="摆动周期与动态拉力放大倍数（取刚性缆单摆与弹性缆两种模型较大者，相对准静态峰值）"),
    # ---- 进阶动力学 ----
    "CableElongation": _f("in", "缆绳断裂伸长率：", "%", "3.5",
                          "决定缆绳刚度（EA = 破断力 ÷ 伸长率）。超高分子量聚乙烯、芳纶约 3.5，涤纶约 12，钢丝绳约 2；以厂家数据为准"),
    "ServiceYears": _f("in", "主缆设计使用年限：", "年", "3", "疲劳计算寿命须不小于该值的 3 倍"),
    "FatigueLife": _f("text", "主缆张力疲劳寿命：", "",
                      tip="API RP 2SK 六股钢丝绳曲线，按场地风速分布累计；不含绞车卷筒与导向轮的弯曲疲劳，纤维缆的更换周期以厂家弯曲疲劳数据为准"),
    "LateralModes": _f("text", "横摆—偏航动稳定：", "", tip="工作风下侧向摆动与航向耦合的最小阻尼比和周期；两自由度线性模型，未含滚转与俯仰"),
    # ---- 实测对比 ----
    "MeasWind": _f("in", "实测 10 m 平均风速：", "m/s", "", "平稳升空、处于目标高度时离地 10 m 处 10 分钟平均风速", "试飞数据"),
    "MeasTension": _f("in", "实测锚点平均拉力：", "kgf", "", "同一时段地面端缆绳平均拉力（拉力计读数）", "试飞数据"),
    "MeasAngle": _f("in", "实测锚点离地角：", "°", "", "同一时段缆绳在锚点处与水平面的夹角", "试飞数据"),
    "MeasResult": _f("text", "对比结果：", "", tip="由实测拉力和角度反推浮空器处的阻力与向上合力，与模型比较；不会自动修改设计输入"),
    # ---- 天气 ----
    "Humidity": _f("in", "空气相对湿度：", "%", "70",
                   "湿空气比干空气轻，会减小浮力（30 ℃、80% 时约减 1.3% 空气密度）；填 0 按干空气"),
    "WeatherMode": _f("combo", "雨雪天气使用范围：", items=tuple(WEATHER_MODES), default="未选择",
                      tip="仅地面停放：校核积雪、覆冰是否压过净浮力；\n升空与停放：另按淋雨、覆冰增重重算工作风升空"),
    "RainFilm": _f("in", "附着水膜厚度：", "mm", "0.2", "上半表面平均水膜，工程假设值；与膜面憎水性有关，宜以淋雨称重实测修正"),
    "SnowDepth": _f("in", "清雪前最大积雪：", "cm", "2", "停放时允许积到多厚再清雪；坡度大于 60° 处按不积雪"),
    "SnowDensity": _f("in", "积雪密度：", "kg/m³", "150", "新雪约 100，湿雪、老雪 200～300；默认 150"),
    "IceThickness": _f("in", "覆冰厚度：", "mm", "0", "上半表面和缆绳的均匀覆冰（密度 900 kg/m³）；不在结冰条件使用时填 0"),
    "WeatherSummary": _f("out", "雨雪冰校核：", "", tip="停放时与最小净浮力比较；升空时按增重后的浮力重算工作风"),
    "SnowAllowed": _f("out", "允许积雪厚度：", "cm", tip="积雪重量等于最小净浮力时的厚度，超过前必须清雪"),
    # ---- 排气阀与压力系统故障 ----
    "ValveDiameter": _f("in", "单个排气阀有效通径：", "mm", "", "填写后参与校核；留空只给所需通径", "留空=只给所需值"),
    "ValveCount": _f("in", "排气阀数量：", "个", "1", "同时工作的副气囊排气阀数量，不含备用阀"),
    "ValveRequired": _f("out", "排气阀能力：", "",
                        tip="需求取较大者：上升膨胀 + 日照升温，或风机失控常开的送风量；按孔口流量系数 0.6、压差 = 运行超压估算"),
    "FaultFanOff": _f("out", "风机停机可承受：", "", tip="风机停机后，超压降到工作阵风动压以前还能下降的高度或降温幅度（囊体容积不变）"),
    "FaultValveStuck": _f("out", "排气阀卡死可承受：", "", tip="阀门全部打不开时，达到膜材破坏压力以前还能上升的高度或升温幅度"),
    # ---- 裂口容限与安全装置 ----
    "YarnDensity": _f("in", "织物纱线密度：", "根/cm", "10", "基布经纬密度较小者，查材料规格书；用于估算裂口容限"),
    "SlitLimit": _f("in", "要求容许的裂口长度：", "mm", "25", "运行中可能未及时发现的破口长度（工程假设）"),
    "TearSlit": _f("out", "临界裂口长度：", "mm", tip="裂口超过该长度时可能失稳扩展（Hedgepeth 断纱应力集中模型，未计纱线滑移，偏保守）"),
    "RapidDeflation": _f("combo", "快速放气装置：", items=("未配备 / 未确认", "已配备"), default="未配备 / 未确认",
                         tip="缆绳断开后能自动快速放气的装置，系留高度超过 50 m 时法规要求配备。与“防逃逸阀”分开确认"),
    # ---- 材料来源 ----
    "FilmSource": _f("in", "膜材出处：", "", "", "从材料库选择时自动填入（名称、来源、可信度）；手动改参数后自动清空", "手动输入时可备注"),
    "CableSource": _f("in", "缆绳出处：", "", "", "从缆绳库选择时自动填入；手动改参数后自动清空", "手动输入时可备注"),
    # ---- 外形初选与智能开片 ----
    "RecommendedSize": _f("out", "初选推荐尺寸：", "m",
                          tip="按当前客户负载、场地海拔/温度、目标高度与工作风速智能初选的最小可行尺寸"),
    "RollWidth": _f("in", "原材料门幅：", "m", "1.50",
                    "膜材整卷门幅（常见 1.35 / 1.50 / 1.80 / 2.00 / 2.20 m）。填写后自动按门幅约束推荐最优偶数开片数，留空则按直径经验推荐",
                    "留空=按直径经验"),
    "GoreMaxWidth": _f("out", "单片最大展开宽：", "m",
                       tip="赤道/最大截面处单片净弧宽 + 止口宽 + 裁边余量；必须不大于原材料门幅"),
    "CuttingPlanSummary": _f("out", "智能下料与备料：", "",
                             tip="含错位头尾套裁估算利用率、建议备料总面积及需采购整卷长度"),
    # ---- 气体 / 浮力 ----
    "GasPurity": _f("in", "气体纯度：", "%", "99"),
    "PurityDecay": _f("in", "纯度衰减：", "%/天", "0", "仅在有实测纯度记录时填写；已按透氦率填了氦气逃逸率时保持 0"),
    "UnitLift": _f("out", "场地单位浮力：", "kgf/m³", tip="场地海拔与场地环境温度下每立方米气体的毛浮力"),
    "TempEffect": _f("out", "气温影响（相对标准温）：", "kgf",
                    tip="场地环境温度相对同海拔标准大气温度（15.04−0.00649h）的满充浮力变化：低温为正、高温为负"),
    "EffectiveLift": _f("out", "目标高度毛浮力（初期）：", "kgf", tip="白天最高气温、含日照过热与排气后的毛浮力"),
    "LiftStepFill": _f("out", " 未充满容积：", "kgf", tip="充盈度小于 1 时少充的部分"),
    "LiftStepFillTemp": _f("out", " 充装温度：", "kgf", tip="充装温度修正"),
    "LiftStepVent": _f("out", " 高温膨胀排气：", "kgf", tip="目标高度白天最热时氦气超容排出的部分"),
    "LiftStepLeak": _f("out", " 氦气逸出：", "kgf", tip="滞空期间氦气逸出损失"),
    "LiftStepPurity": _f("out", " 纯度衰减：", "kgf", tip="滞空期间纯度衰减损失"),
    "EndLift": _f("out", "滞空末期毛浮力：", "kgf", tip="计入氦气逃逸与纯度衰减；设计以末期为准"),
    "StaticNet": _f("out", "静净浮力（未计缆绳）：", "kgf", tip="毛浮力 − 膜材 − 副气囊 − 设备 − 负载 − 绳组"),
    "PressureHeight": _f("out", "压力高度（离地）：", "m", tip="主气囊气体膨胀至充满全部容积的高度，超过后开始排气"),
    # ---- 膜材 / 超压 / 拉点 ----
    "FilmStrength": _f("in", "膜材抗拉强度：", "N/5cm", "", "经向、纬向较小者；从膜材库选择时自动填入", "从膜材库选择或输入"),
    "SeamEfficiency": _f("in", "接缝效率：", "", "0.7", "接缝强度/母材强度，焊接 0.7～0.9，缝合粘贴 0.5～0.7"),
    "FillFraction": _f("in", "气体充盈度：", "", "", "充装气体体积 ÷ 总容积。例：副气囊比例 0.2、充盈度 0.9，则实际充气 0.9 倍总容积，浮力只比满充少 0.1 倍总容积；留空 = 建议充盈度", "自动"),
    "FillVolume": _f("out", "初始充气体积：", "m³", tip="场地充装时的混合气体积 = 充盈度 × 总容积"),
    "FillEndTarget": _f("in", "末期充盈度（反推初始）：", "", "", "希望滞空末期（地面）保持的充盈度；填写后按 初始 = 末期 + 逸出体积÷总容积 反推初始充气量，并忽略“气体充盈度”", "可选"),
    "FillUsed": _f("out", "实际初始充盈度：", "", tip="计算采用的初始充盈度（手填、反推或默认）"),
    "AuxMargin": _f("in", "副气囊余量：", "", "0.05", "指定充盈度时，副气囊比例自动 = 1 − 充盈度 + 余量；默认 0.05"),
    "FillTemperature": _f("in", "充气时气温：", "℃", "", "充气时的环境温度；留空 = 场地环境温度。单独填写时按该充气温度锁定充入质量", "同场地温度"),
    "FillRecommended": _f("out", "建议充盈度：", "", tip="到达目标高度（白天最热）时氦气刚好充满囊体的充盈度 = 1 ÷ 膨胀比"),
    "AuxAirCold": _f("out", "夜间副气囊最大空气量：", "m³", tip="滞空末期、夜间最冷时副气囊需容纳的空气（含氦气逸出让出的体积），不得超过副气囊容积"),
    "ClimbSpeed": _f("in", "升降速度：", "m/s", "1", "绞车收放速度，用于估算副气囊换气流量"),
    "AuxFlow": _f("out", "平均换气流量（参考）：", "m³/h",
                  tip="升降换气量 ÷ 升降时间，含昼夜温度变化，仅供参考；风机、排气阀选型以下方校核值为准"),
    "DragUsed": _f("out", "实际采用的风阻系数：", "", tip="计算采用的本体风阻系数（参考面积 = 迎风投影面积）"),
    "DragRange": _f("out", "合理范围：", "", tip="选型模型给出的不确定度范围"),
    "DragArea": _f("out", "本体阻力面积 CD·A：", "m²", tip="风阻系数 × 迎风投影面积；本体风阻 = 风压 × CD·A"),
    "DragVolumeCd": _f("out", "体积基准风阻系数 CD,V：", "", tip="CD·A ÷ V^(2/3)；同体积外形比较用"),
    "FittingDrag": _f("in", "附件阻力增量 ΔCD：", "", "0.02", "拉点、吊带、充气口、阀门、接缝带等的附加阻力系数"),
    "SurfaceRoughness": _f("in", "表面等效粗糙度：", "mm", "0.3", "艇身表面等效沙粒粗糙度"),
    "TargetFill": _f("out", "目标高度氦气充盈度：", "", tip="白天最热时氦气体积 ÷ 总容积 = 充盈度 × 膨胀比（最大 1，超过即排氦）"),
    "FillEnd": _f("out", "滞空末期充盈度（地面）：", "", tip="充盈度 − 滞空期间氦气逸出体积 ÷ 总容积；逸出的氦气由副气囊空气补位"),
    "TargetFillEnd": _f("out", "滞空末期目标高度充盈度：", "", tip="滞空末期、白天最热时氦气体积 ÷ 总容积；小于 1 说明囊体已不饱满，设计浮力按此末期值计算"),
    "AuxAirTarget": _f("out", "目标高度副气囊空气量：", "m³", tip="白天最热、到达目标高度时副气囊内剩余空气；为 0 表示囊体已被氦气充满"),
    "AuxExchange": _f("out", "升降换气量：", "m³", tip="地面与目标高度之间副气囊需排出（上升）/补入（下降）的空气体积，用于安全阀与风机选型"),
    "OverPressureK": _f("in", "超压系数 k：", "", "1.2", "运行超压 ≥ k × 阵风动压，否则迎风面凹陷；一般取 1.0～1.5"),
    "OverPressure": _f("in", "内部恒定压强：", "Pa", "800", "副气囊充放气维持的囊体内外压差（运行超压），默认 800 Pa；留空 = 自动取 k × 工作阵风动压", "自动"),
    "ReqFilmSF": _f("in", "膜材/拉点要求安全系数：", "", "4"),
    "SurvivalSF": _f("in", "生存工况要求安全系数：", "", "2.5",
                     "生存风与地面锚泊下有效破断力/拉点/膜材的最低安全系数（配合 0.8 折减等效新绳总系数 3.125）"),
    "CableStrengthFactor": _f("in", "缆绳强度折减：", "", "0.8",
                              "接头×弯折/老化折减：迪尼玛插编+鸡心环取 0.80～0.85，成品实测破断力取 0.90～0.95；若按新绳标称直接套总安全系数则填 1.0"),
    "BridleAngle": _f("in", "V 形夹角（两边之间）：", "°", "30",
                      "前级绳拉成 V 形，V 两边之间的夹角；计算取半角 = 夹角 ÷ 2，每分叉一级单根载荷 ÷ cos 半角"),
    "LoadNonUniformity": _f("in", "载荷不均系数：", "", "1.25",
                            "V形分支两肢分配不均系数（K=2×重侧占比）：50/50=1.0，3.5:5(41/59)=1.2，35/65=1.3；迪尼玛+鸡心环滑动推荐 1.2～1.3"),
    "PullRating": _f("in", "└ 额定拉力：", "kgf", "", "单个系留拉点/吊带破断力；留空则不校核", "可选"),
    "TetherRope3Break": _f("rope_spec", "└ 直径：", "kgf", "", "单根新绳破断力；由上方米重选型自动带入，留空则不校核", "自动带入或手填"),
    "TetherRope2Break": _f("rope_spec", "└ 直径：", "kgf", "", "单根新绳破断力；由上方米重选型自动带入，留空则不校核", "自动带入或手填"),
    "TetherRope1Break": _f("rope_spec", "└ 直径：", "kgf", "", "单根新绳破断力；由上方米重选型自动带入，留空则不校核", "自动带入或手填"),
    "MoorWind": _f("in", "锚泊风速（离地 10 m）：", "m/s", "25", "锚泊（地面停放）工况设计风速，一般不低于 10 级（≥ 24.5 m/s）"),
    "MoorHeight": _f("in", "锚泊计算高度：", "m", "", "锚泊时囊体中心离地高度；留空 = 自动取 max(囊体高度, 10 m)", "自动"),
    "MoorRopeAngle": _f("in", "锚泊绳对地夹角：", "°", "45", "锚泊主绳与地面的夹角（球体沿圆周均布锚泊）"),
    "MoorMainRopeBreak": _f("rope_spec", "└ 直径：", "kgf", "", "单根新绳破断力；由上方米重选型自动带入，留空则不校核", "自动带入或手填"),
    "MoorRope3Break": _f("rope_spec", "└ 直径：", "kgf", "", "单根新绳破断力；由上方米重选型自动带入，留空则不校核", "自动带入或手填"),
    "MoorRope2Break": _f("rope_spec", "└ 直径：", "kgf", "", "单根新绳破断力；由上方米重选型自动带入，留空则不校核", "自动带入或手填"),
    "MoorRope1Break": _f("rope_spec", "└ 直径：", "kgf", "", "单根新绳破断力；由上方米重选型自动带入，留空则不校核", "自动带入或手填"),
    "MoorPullRating": _f("in", "└ 额定拉力：", "kgf", "", "单个锚泊拉点破断力；留空则不校核", "可选"),
    "MoorPullPoint": _f("pull", "锚泊拉点："),
    "NosePullPoint": _f("pull", "头锥拉点："),
    "NosePullRating": _f("in", "└ 额定拉力：", "kgf", "", "单个头锥拉点破断力；留空则不校核", "可选"),
    "NoseRope": _f("rope", "头锥拉绳："),
    "NoseRopeBreak": _f("rope_spec", "└ 直径：", "kgf", "", "单根头锥拉绳新绳破断力；由上方米重选型自动带入，留空则不校核", "自动带入或手填"),
    "Transformer": _f("equip", "变压器：", "Kg", "0", "变压器（如 DC1000V-DC24V）单件质量，勾选后计入设备重量"),
    "NoseCone": _f("equip1", "头锥：", "Kg", "0", "飞艇头锥（金属锚泊连接装置，固定 1 个，无浮力），勾选后计入设备重量"),
    # ---- 飞艇线型与气动 ----
    "HullProfile": _f("combo", "气囊线型族：", items=HULL_PROFILE_OPTIONS, default=HULL_PROFILE_OPTIONS[0],
                      tip="• 两段半椭球（通用·系留/飞行）：经典解析近似，通用基准\n"
                          "• TCOM 系留泪滴型（适合系留飞艇）：前体圆钝、后体饱满大容积，高抗弯、适合大载重系留\n"
                          "• NPL 经典低阻型（适合飞行飞艇）：后段抛物线尖尾，巡航摩擦/压差阻力极低，适合自航飞行\n"
                          "• GNVR 工业组合型（适合大载重系留/运输）：前椭圆+中圆柱+后抛物线，标准开片最省料"),
    "HullCpCb": _f("out", "棱柱系数 C_P / 浮心：", "", tip="棱柱系数 C_P = V/(πb²L) 与主囊浮心距鼻端位置比例 x_CB/L"),
    "HullBendingCap": _f("out", "超压临界抗弯力矩：", "kN·m", tip="起皱起始弯矩 M_w = π·Δp·R³/2；完全折弯（压溃）弯矩约为其 2 倍"),
    "TetherPointPos": _f("in", "系留拉点位置 (x/L)：", "", "0.40",
                         "主系留缆等效拉点距鼻端比例（工程常见 0.35～0.45）；当“配平攻角”留空时用于自动反算配平攻角", "0.40"),
    "ConfluenceDepth": _f("in", "缆绳汇交点深度 (z/D)：", "", "0.50",
                          "系留缆汇交点在艇身轴线下方的距离 ÷ 最大直径，用于俯仰配平。\n"
                          "0.5 = 缆绳直接连在艇腹；采用吊索汇交时按实际几何填写", "0.50"),
    "AoA": _f("in", "配平攻角：", "°", "",
              "留空（默认）= 按系留拉点位置、浮心、重量与气动力矩自动反算稳定配平攻角；找不到稳定配平点时判为不合格。\n"
              "手动填写则按该值计算载荷，但结论保持“待完善”", "留空=自动反算"),
    "CLAlpha": _f("in", "升力线斜率 CLα：", "/rad", "", "留空由尾翼+艇身模型自动计算；手动填写则覆盖", "自动（模型）"),
    "InducedK": _f("in", "诱导阻力因子 K：", "", "", "留空自动；手动填写则覆盖", "自动（模型）"),
    "FinAreaRatioInput": _f("in", "特征面积比 S/V^(2/3)：", "", "",
                            "基于体积特征面积 V^(2/3) 开展尾翼选型（4片尾翼总平面面积比工程常见 0.35～0.60）。\n"
                            "留空 = 智能选型（按黏性修正 Munk 力矩比 R_M=1.25 反算，受单片翼展 ≤ 0.55D、根弦和面积比 ≤ 1.0 限制）；手动填写则直接采用",
                            "自动（智能按R_M=1.25选型）"),
    "FinCount": _f("out", "尾翼片数：", "片", "4", "由尾部布置方式自动选取（十字型/X型 = 4 片，倒 Y 型 = 3 片），只读显示"),
    "FinLayout": _f("combo", "尾部布置方式：", items=FIN_LAYOUT_OPTIONS, default="十字型 (+)",
                    tip="十字型(+)：上下左右正交；X 型(×)：45°斜向对称布置，离地净空更大、避开下缆绳，且 4 片同时分担载荷（单翼弯矩降约29%）"),
    "FinPos": _f("in", "尾翼前缘位置 (x/L)：", "", "",
                 "尾翼根部前缘距鼻端的比例位置（常见 0.72～0.84）。往前移（调小数值）可使尾翼脱离尾尖、缩短尾臂力矩并改变配平力矩；留空 = 自动贴近尾部",
                 "自动（贴近尾端）"),
    "FinStructure": _f("combo", "尾翼结构与充气：", items=FIN_STRUCTURE_OPTIONS, default="气囊式（充氦气）",
                       tip="气囊式（充氦气）：膜材+内拉带重计入总重，同时计入尾翼氦气浮力；\n"
                           "气囊式（充空气）：计入总重，但不产生浮力；\n"
                           "框架式（骨架+蒙皮）：按管材骨架+蒙皮计入总重，无浮力；\n"
                           "理想抵消：保留传统简化模式，自重与浮力不计入总重"),
    "FinTube": _f("combo", "框架骨架管材：", items=[t["label"] for t in load_tail_tubes()],
                  tip="仅框架式尾翼启用：从 Tube.db 选用骨架管材估算前/后缘梁及翼肋重量"),
    "FinSkinUnitWeight": _f("in", "尾翼蒙皮克重：", "kg/㎡", "0.05",
                            "仅框架式尾翼启用：尾翼不充氦，通常选用热缩膜等超轻蒙皮（默认 0.05 kg/㎡），可点击右侧“…”从膜材数据库选用",
                            "0.05"),
    "FinTrimMode": _f("combo", "纵向配平方式：", items=FIN_TRIM_OPTIONS, default="设备前移配平（不加死重）",
                      tip="尾翼净重离开浮心产生低尾力矩：\n"
                          "设备前移配平（不加死重，默认）：通过前移吊舱/电池/控制盒等已有设备抵消力矩，不增加死重；\n"
                          "前部配重（计入总重）：按力臂比在前部加装配重块并计入总质量"),
    "FinBallastPos": _f("in", "前配重位置 (x/L)：", "", "0.10",
                        "前部配重距离鼻端的位置比例（0.05～0.30），越小力臂越长、所需配重越轻", "0.10"),
    "FinTrimSummary": _f("out", "尾翼浮力 / 配重 / 净增重：", "", tip="汇总尾翼充氦浮力、配平配重及对总重量的净影响"),
    "FinAirfoil": _f("combo", "尾翼翼型：", items=AIRFOIL_OPTIONS, default="NACA 0015",
                     tip="选择标准对称翼型，自动联动相对厚度 t/c；选「自定义 t/c」时可自由填写"),
    "FinAspect": _f("in", "尾翼展弦比 AR：", "", "0.75", "单片外伸翼展² ÷ 单片面积；充气尾翼靠宽根弦抗弯，推荐 0.55～0.90（默认 0.75）"),
    "FinThickness": _f("in", "尾翼相对厚度 t/c：", "", "0.15", "充气尾翼约 0.12～0.25"),
    "FinTaperRatio": _f("in", "尾翼根梢比 λ：", "", "0.55", "梢弦长 ÷ 根弦长：0.50～0.65 为典型梯形尾翼，1.0 为矩形翼"),
    "FinSweepAngle": _f("in", "前缘后掠角 Λ：", "°", "42", "尾翼前缘后掠角度，推荐 38°～48° 以保证后缘竖直或微向后掠、不往前倾"),
    "FinPlanform": _f("out", "尾翼总平面面积：", "㎡", tip="尾翼总平面面积 = 特征面积比 × V^(2/3)"),
    "FinSpan": _f("out", "单片翼展：", "m", tip="单片尾翼翼展"),
    "FinChord": _f("out", "单片平均弦长：", "m", tip="单片尾翼平均弦长"),
    "FinRootTipChord": _f("out", "根弦 / 梢弦 / MAC：", "m", tip="下料裁剪用几何尺寸：根弦长 c_r / 梢弦长 c_t / 平均气动弦长 MAC"),
    "FinSpanRatio": _f("out", "翼展/艇径比 (b_f/D)：", "", tip="单片外伸翼展与艇身最大直径之比，工程推荐 0.28～0.52（过小易受尾流遮挡）"),
    "FinAreaRatio": _f("out", "采用特征面积比：", "", tip="实际采用的尾翼总平面面积 ÷ V^(2/3)"),
    "FinVolumeGeo": _f("out", "尾翼几何体积：", "m³", tip="选型后由翼型截面与弦长估算的尾翼总体积（不计入主浮力）"),
    "TailDragUsed": _f("out", "采用的尾翼阻力系数：", "", tip="尾翼阻力系数"),
    "FinRe": _f("out", "尾翼雷诺数 / 单片CLα：", "", tip="按 MAC 计算的翼型雷诺数与单片尾翼升力线斜率"),
    "CLAlphaUsed": _f("out", "采用的升力线斜率：", "/rad", tip="升力线斜率"),
    "StabilityMargin": _f("out", "尾翼/Munk 力矩比：", "", tip="尾翼恢复力矩比"),
    "StabilityStatus": _f("out", "静稳定性评定：", "", tip="依据尾翼/Munk 力矩比、翼展/艇径比与焦点位置综合评定"),
    "CableDragCoeff": _f("in", "缆绳风阻系数：", "", "1.2",
                       "圆柱横流：光滑护套缆 1.0～1.1，编织/钢丝绳 1.2～1.3，考虑涡激振动取 1.5"),
    "CableVivMode": _f("combo", "缆绳 VIV/导流修正：",
                       items=("无修正（静缆 1.0×）", "裸缆涡激振动 VIV（1.35×）", "导流罩/扰流条（0.55×）"),
                       default="无修正（静缆 1.0×）",
                       tip="裸缆在横流中发生涡激振动(VIV)会放大法向阻力约 1.35 倍；加装导流罩可减阻至约 0.55 倍"),
    "AutoSuperheat": _f("combo", "气体过热度模式：",
                        items=("手动输入过热度", "自动热平衡（白色Tedlar α=0.22 τ=0.08）", "自动热平衡（银色镀铝 α=0.16）",
                               "自动热平衡（浅灰PU α=0.35 τ=0.03）", "自动热平衡（深色膜 α=0.60）"),
                        default="手动输入过热度",
                        tip="选择自动热平衡后，按太阳辐射—对流—红外双区双节点稳态热平衡自动计算白天最大超温与夜间辐射过冷"),
    "SolarIrradiance": _f("in", "晴空太阳辐照度：", "W/m²", "950",
                          "自动热平衡用的正午晴空水平总太阳辐照度（海平面典型 850～1050 W/m²，程序自动按海拔修正）", "950"),
    "SurfaceAlbedo": _f("combo", "地表反射率（反照）：",
                        items=("常规陆地/草地 (0.20)", "海洋/水面 (0.06)", "沙漠/戈壁 (0.35)", "冰雪高原 (0.70)"),
                        default="常规陆地/草地 (0.20)",
                        tip="自动热平衡中下半球接收的地表短波反射比例；海面最低(0.06)，沙漠(0.35)与雪地(0.70)显著加剧白天超温"),
    "ThermalWind": _f("in", "热平衡微风风速：", "m/s", "0.8",
                      "热平衡最不利工况发生在晴朗正午微风/静风（典型 0.5～1.0 m/s），不采用高速工作风速以避免低估最大超温", "0.8"),
    "ThermalSummary": _f("out", "热平衡（超温/过冷）：", "",
                         tip="自动热平衡实时求解结果：白天氦气平均超温 / 夜间辐射过冷（计入副气囊收缩与夜间浮力损失）及向阳面蒙皮最高温"),
    "BottlePressure": _f("in", "40L气瓶满瓶压力：", "MPa", "14.0",
                         "国标 40 L 钢瓶 20 ℃ 标称充装表压（国内高纯氦常见 13.5～14.5 MPa，默认 14.0 MPa；放气留存 0.5 MPa 安全残压）", "14.0"),
    "FillLossPct": _f("in", "首次充气损耗余量：", "%", "5",
                      "首次充气前管路吹扫置换、减压阀节流及接口微漏预留的安全余量（工程常用 3%～8%，默认 5%）", "5"),
    "PrechargeVolume": _f("out", "首次预充气量：", "",
                          tip="考虑场地海拔气压、充气温度、运行内压及充氦尾翼后的首次预充气量（含工艺损耗余量）：现场几何体积 / 0℃标方 Nm³ / 20℃工业标方 Sm³ / 质量 kg"),
    "BottleYield": _f("out", "单瓶40L有效产出：", "",
                      tip="计入高压氦气实际气体压缩因子 Z(P,T) 与 0.5 MPa 残压后，每瓶 40L 气瓶在当前海拔与充气温度下可撑开的囊内体积及标况体积"),
    "BottleCount": _f("out", "首次需40L氦气瓶：", "",
                      tip="首次预充所需 40 L 钢瓶总数（向上取整）及钢瓶搬运毛重估算（约 55 kg/瓶）；若有滞空逸出则同步给出滞空补气参考瓶数"),
    "FanRecommend": _f("out", "副气囊风机建议：", "", tip="按下降气压压缩速率与离心风机 P-Q 曲线推荐的单台零压风量与最大静压；填写下方选配风机后显示实际校核结果"),
    "BallonetLayout": _f("combo", "副气囊布置形式：",
                         items=("单副气囊（底部共壳隔膜）", "前后双副气囊（主动俯仰配平）"),
                         default="单副气囊（底部共壳隔膜）",
                         tip="• 单副气囊（底部共壳隔膜）：位于浮心下方，共用艇身下腹蒙皮，结构最轻，适合中小型系留飞艇；\n"
                             "• 前后双副气囊（主动俯仰配平）：分设前囊(45%)与后囊(55%)，可通过差动充排气产生主动俯仰配平力矩，隔膜面积约增 15%"),
    "BallonetSpec": _f("out", "隔膜结构 / 配平能力：", "",
                       tip="按底部共壳对称翻折隔膜模型计算的接缝高度、满充顶高；飞艇选双副气囊时同步给出前/后容积与最大主动俯仰配平力矩"),
    # ---- 气球倒置西瓜网兜参数化设计（仅气球） ----
    "NetBagGores": _f("in", "网兜开片数（环向结）：", "片", "",
                      "倒置西瓜网兜环向结数量，默认与球体开片数一致（留空=自动同步球体开片数）", "留空=同球体开片数"),
    "NetBagMeshSide": _f("in", "菱形网格边长：", "m", "0.8",
                         "倒置西瓜网兜单个菱形网格的斜边长度（默认 0.8 m）", "0.8"),
    "NetBagAxialKnots": _f("in", "纵向结数量：", "结", "",
                           "沿球体子午线方向的纵向结层数；留空时自动按包覆深度大于球体 2/3 尺寸求解最小结数", "留空=自动(>2/3球高)"),
    "NetBagRopeUnitWeight": _f("in", "网兜缆绳米重：", "kg/m", "0.015",
                               "点击右侧按钮从缆绳数据库选材（与其他缆绳一致），同步米重与直径；留空则沿用下方手填网兜重量", "从缆绳库选择或输入"),
    "NetBagRopeDiameter": _f("in", "网兜缆绳直径：", "mm", "4",
                             "从缆绳数据库选材时自动填入，用于计算每个网结的打结耗绳余量（约 6d/结）", "4"),
    "NetBagCoverInfo": _f("out", "网兜包覆与节点：", "",
                          tip="显示环向结 × 纵向结总数及网兜沿球体高度/弧长的包覆比例（需 > 66.7%）"),
    "NetBagTotalLength": _f("out", "网兜总长度：", "m",
                            tip="包含全部菱形网格斜边、打结耗绳余量与顶环围绳的网兜总用绳长度"),
    "NetBagTotalWeight": _f("out", "网兜总重量：", "kg",
                            tip="网兜总长度 × 缆绳米重；启用网兜勾选后自动同步到下方网兜质量并计入总重"),
    "FanQMax": _f("in", "鼓风机零压风量 Qmax：", "m³/h", "", "选配单台鼓风机零压最大风量（留空=自动推荐）", "留空=自动推荐"),
    "FanPMax": _f("in", "鼓风机最大静压 Pmax：", "Pa", "", "选配单台鼓风机零流最大静压（留空=自动推荐）", "留空=自动推荐"),
    "BridleForeAngle": _f("in", "前吊索夹角 αf：", "°", "", "前吊索与竖直方向夹角（与后吊索夹角同时填写即启用前后非对称吊索校核）", "可选"),
    "BridleAftAngle": _f("in", "后吊索夹角 αa：", "°", "", "后吊索与竖直方向夹角（与前吊索夹角同时填写即启用前后非对称吊索校核）", "可选"),
    "BridleAsymLoad": _f("out", "非对称前后吊索：", "", tip="填写前后吊索夹角后显示阵风下前/后吊索拉力及前吊索松弛判别"),
    "WarpStrain": _f("in", "经向弹性预缩率：", "%", "0", "1:1 DXF 裁剪样板沿子午线方向的充气弹性预缩补偿（如 0.5 表示下料缩短 0.5%）", "0"),
    "WeftStrain": _f("in", "纬向弹性预缩率：", "%", "0", "1:1 DXF 裁剪样板沿环向（瓣宽方向）的充气弹性预缩补偿（如 0.8 表示瓣宽缩短 0.8%）", "0"),
    "HydrostaticHead": _f("out", "囊顶静水压头 / 顶SF：", "", tip="轻质气体自底至顶产生的静水压头 Δρ·g·2R 及囊顶膜材安全系数"),
    "WrinkleSF": _f("out", "囊体纵向起皱安全系数：", "", tip="飞艇充气囊体起皱起始弯矩 π·Δp·R³/2 ÷ 最大纵向弯矩 M_max（建议工作 ≥ 1.5）"),
    "CableBreakingForce": _f("in", "缆绳破断力（新缆）：", "kgf", "", "从缆绳库选择时自动填入", "从缆绳库选择或输入"),
    "RequiredSafetyFactor": _f("in", "缆绳要求安全系数：", "", "4",
                               "工作风下有效破断力与阵风峰值拉力之比的下限（默认 4，配合 0.8 折减等效新绳总安全系数 5.0，不重复折减）"),
    "MinAngle": _f("in", "底部最小离地角：", "°", "45",
                 "工作风下锚点处缆绳与地面夹角的下限。默认 45，即缆绳偏角（从竖直方向量）≤ 45°，参照美国能源部 ARM 系留气球操作限值，"
                 "非通用标准。填 0 = 只要求缆绳不拖地"),
    "MaxDrift": _f("in", "允许漂移半径：", "m", "",
                   "浮空器向下风方向占用范围（缆绳连接点水平漂移 + 囊体半长）的上限，按场地障碍物和空域确定；留空不限", "留空不限"),
    "MaxPitch": _f("in", "载荷允许俯仰角 ±：", "°", "",
                   "静风到工作风配平俯仰角的允许范围，按相机、雷达等载荷要求填写；留空不限", "留空不限"),
    "SurvMinHeight": _f("in", "生存风最低高度：", "m", "",
                        "大风下浮空器允许被压低到的最低高度；留空时只要求缆绳不拖地、不压到地面", "留空不限"),
    "AeroLift": _f("out", "气动升力（向上）：", "kgf", tip="工作风下由配平攻角产生的气动升力，已计入缆绳受力"),
    # ---- 结果：结论 ----
    "Conclusion": _f("text", "工作风结论：", tip="工作风 + 阵风下全部校核"),
    "SurvConclusion": _f("text", "生存风结论：", tip="生存风 + 阵风下强度校核；缆绳拖地或浮空器压到地面判不合格"),
    "MaxWindSpeed": _f("out", "最大允许风速：", tip="满足工作风全部校核的最大风速，给出离地 10 m 与目标高度两个值"),
    # ---- 结果：工作风 ----
    "SpeedTarget": _f("out", "目标高度风速：", "m/s"),
    "ActualWindPressure": _f("out", "目标高度风压：", "Pa", tip="½ρV²，ρ 按场地气温递减修正（夜间最低气温，偏保守）"),
    "GustTarget": _f("out", "目标高度阵风系数：", ""),
    "CableDrag": _f("out", "缆绳风阻：", "kgf", tip="全缆风阻水平分量，沿缆分段按局部倾角与局部风压积分"),
    "TotalHorizontalForce": _f("out", "总水平力（锚点）：", "kgf", tip="本体风阻 + 缆绳风阻"),
    "TetherTension": _f("out", "缆绳顶端拉力：", "kgf", tip="平均风下浮空器连接点拉力"),
    "AnchorTension": _f("out", "锚点拉力：", "kgf", tip="用于地锚/绞盘选型"),
    "PeakTension": _f("out", "阵风峰值拉力：", "kgf", tip="阵风压下缆绳最大拉力"),
    "SafetyFactor": _f("out", "主系留缆安全系数：", "", tip="主系留缆破断力 × 强度折减 ÷ 阵风峰值拉力"),
    "TopAngle": _f("out", "缆绳顶端夹角：", "°"),
    "CableDrift": _f("out", "水平漂移距离：", "m", tip="浮空器相对锚点的下风向水平距离"),
    "ReqOverPressure": _f("out", "所需超压：", "Pa", tip="k × 阵风动压"),
    "FilmStress": _f("out", "膜应力：", "kN/5cm", tip="每 5 cm 宽度膜材承受的拉力：球体 Δp·R/2；艇身环向 Δp·r，再乘 0.05 m；与膜材抗拉强度（N/5cm）同口径"),
    "FilmSF": _f("out", "膜材安全系数：", "", tip="抗拉强度 × 接缝效率 ÷ 膜应力"),
    "PullLoad": _f("out", "系留拉点单点载荷：", "kgf", tip="逐级分叉后单个系留拉点载荷"),
    "PullSF": _f("out", "系留拉点安全系数：", ""),
    "TetherRope3Load": _f("out", "系留支绳3：", ""),
    "TetherRope2Load": _f("out", "系留支绳2：", ""),
    "TetherRope1Load": _f("out", "系留支绳1：", ""),
    # ---- 结果：锚泊 ----
    "MoorConclusion": _f("text", "锚泊结论："),
    "MoorSpeed": _f("out", "计算高度处风速：", "m/s"),
    "MoorPressure": _f("out", "阵风峰值风压：", "Pa"),
    "MoorNetLift": _f("out", "地面满充净浮力：", "kgf"),
    "MoorDrag": _f("out", "峰值风阻：", "kgf"),
    "MoorAeroLift": _f("out", "气动升力：", "kgf"),
    "MoorMainTension": _f("out", "最不利锚泊主绳拉力：", "kgf"),
    "MoorTaut": _f("out", "受力绳 / 最不利风向：", ""),
    "MoorMainRopeLoad": _f("out", "锚泊主绳：", ""),
    "MoorRope3Load": _f("out", "锚泊支绳3：", ""),
    "MoorRope2Load": _f("out", "锚泊支绳2：", ""),
    "MoorRope1Load": _f("out", "锚泊支绳1：", ""),
    "NoseRopeLoad": _f("out", "头锥拉绳：", ""),
    "MoorPullLoad": _f("out", "锚泊拉点单点载荷：", "kgf"),
    "MoorPullSF": _f("out", "锚泊拉点安全系数：", ""),
    # ---- 结果：生存风 ----
    "SurvSpeedTarget": _f("out", "浮空器处风速：", "m/s"),
    "SurvActualWindPressure": _f("out", "浮空器处风压：", "Pa"),
    "SurvHeight": _f("out", "浮空器高度：", "m"),
    "SurvDrift": _f("out", "水平漂移距离：", "m"),
    "SurvTetherTension": _f("out", "缆绳顶端拉力：", "kgf"),
    "SurvPeakTension": _f("out", "阵风峰值拉力：", "kgf"),
    "SurvSafetyFactor": _f("out", "主系留缆安全系数：", ""),
    "SurvFilmSF": _f("out", "膜材安全系数：", ""),
    "SurvPullSF": _f("out", "系留拉点安全系数：", ""),
    "SurvRopeSF": _f("out", "系留绳组最小安全系数：", ""),
    "SurvAngle": _f("out", "锚点悬链角：", "°"),
}

# 结果文字较长的输出项：用自动换行的结果框，窄面板下也能看全
for _key in ("FanRecommend", "ValveRequired", "FaultFanOff", "FaultValveStuck", "WeatherSummary", "AnchorDeadweight",
             "MooringAnchorOut", "ScrewAnchorCount", "DrumSize", "PowerElectric", "PowerMass", "GustResponse",
             "Availability", "StormHours", "ThermalSummary", "PrechargeVolume", "BottleYield", "BottleCount",
             "CuttingPlanSummary", "BallonetSpec", "NetBagCoverInfo", "BridleAsymLoad", "HydrostaticHead",
             "FinTrimSummary", "FinRootTipChord", "StabilityStatus", "FinRe", "MoorTaut"):
    FIELDS[_key]["kind"] = "text"

# 现有字段的标签/单位覆盖（键 → {"label":…, "unit":…}）
OVERRIDES = {
    "Diameter": {"placeholder": "按负载自动初选，可手填"},
    "Length": {"placeholder": "按负载自动初选，可手填"},
    "CustomerLoad": {"placeholder": "输入客户负载自动初选尺寸"},
    "TotalLift": {"label": "场地总浮升力：", "unit": "kgf"},
    "AltitudeLoss": {"label": "海拔损耗：", "unit": "kgf"},
    "Temperature": {"label": "目标高度平均气温："},
    "GroundTemperature": {"label": "场地环境温度："},
    "TempDiff": {"label": "昼夜温差："},
    "GasTemperature": {"label": "气体过热度：", "unit": "K"},
    "WindPressure": {"label": "工作风速：", "unit": "m/s"},
    "HorizontalForce": {"label": "本体风阻：", "unit": "kgf"},
    "NetBuoyancy": {"label": "净浮力（扣缆绳）：", "unit": "kgf"},
    "IncludedAngle": {"label": "锚点悬链角："},
    "CableWeight": {"label": "缆绳质量：", "unit": "kg"},
    "CableLength": {"label": "缆绳悬空长度："},
    "TargetHeight": {"label": "目标高度（离地）："},
    "CableUnitWeight": {"label": "缆绳米重："},
    "RequiredSafetyFactor": {"label": "缆绳要求安全系数："},
    "MinAngle": {"label": "底部最小离地角："},
    "CableBreakingForce": {"label": "缆绳破断力（新缆）："},
    "OtherWeight": {"label": "其他重量："},
    "DragCoefficient": {"label": "风阻系数 CD（留空=自动）：", "placeholder": "自动（选型模型）"},
    "PullPointWeight": {"label": "系留拉点："},
}

EQUIPMENT = ["NetBag", "RotateConnector", "ForceSensor", "Platform", "AirFan", "SafetyValve", "EscapeValve",
             "PowerBoard", "Transformer", "WindMeter", "ControlBox", "InflationPort", "ObservationWindow"]
EQUIPMENT_SPHERE = list(EQUIPMENT)
EQUIPMENT_AIRSHIP = [k for k in EQUIPMENT if k != "NetBag"] + ["NoseCone"]
ROPES = ["MoorRope1Weight", "MoorRope2Weight", "MoorRope3Weight", "MoorMainRopeWeight",
         "TetherRope1Weight", "TetherRope2Weight", "TetherRope3Weight"]

# 约定：“#标题” 开始一节，“#标题|折叠” 默认折叠；“^键” 是节头下始终可见的汇总行；“-” 为分隔线
_COMMON_COL_AUX = ["#副气囊容积与压力高度", "AuxiliaryAirbagRatio", "AuxMargin", "FillFraction", "FillEndTarget",
                   "FillRecommended", "FillUsed", "FillVolume", "PressureHeight",
                   "#副气囊隔膜几何与重量", "AuxiliaryAirbagHeight", "AuxiliaryAirbagVolume", "AuxiliaryAirbagArea",
                   "AuxiliaryFilmUnitWeight", "AuxiliaryAirbagWeight", "BallonetSpec",
                   "#副气囊换气与鼓风机选型", "AuxAirTarget", "AuxAirCold", "AuxExchange", "ClimbSpeed", "AuxFlow",
                   "FanRecommend", "FanQMax", "FanPMax",
                   "#排气阀与压力系统故障", "ValveRequired", "ValveDiameter", "ValveCount", "FaultFanOff", "FaultValveStuck"]
_AIRSHIP_COL_AUX = list(_COMMON_COL_AUX)
_AIRSHIP_COL_AUX.insert(_AIRSHIP_COL_AUX.index("#副气囊隔膜几何与重量") + 1, "BallonetLayout")

_SPHERE_COL_PAYLOAD = ["#有效载荷与配重", "CustomerLoad", "OtherWeight", "#安全装置", "RapidDeflation",
                       "#气球倒置西瓜网兜参数化设计", "NetBagGores", "NetBagMeshSide", "NetBagAxialKnots",
                       "NetBagRopeUnitWeight", "NetBagRopeDiameter", "NetBagCoverInfo",
                       "NetBagTotalLength", "NetBagTotalWeight",
                       "#机载设备清单", "^AccessoryCheckedWeight"] + EQUIPMENT_SPHERE
_AIRSHIP_COL_PAYLOAD = ["#有效载荷与配重", "CustomerLoad", "OtherWeight", "#安全装置", "RapidDeflation",
                        "#机载设备清单", "^AccessoryCheckedWeight"] + EQUIPMENT_AIRSHIP

_SPHERE_COL_ROPES = ["#吊索与拉点汇总", "^RopeGroupCheckedWeight",
                     "#系留拉点与吊索支绳组",
                     "PullPointWeight", "PullRating",
                     "TetherRope1Weight", "TetherRope1Break",
                     "TetherRope2Weight", "TetherRope2Break",
                     "TetherRope3Weight", "TetherRope3Break",
                     "#地面锚泊拉点与主支绳组",
                     "MoorPullPoint", "MoorPullRating",
                     "MoorRope1Weight", "MoorRope1Break",
                     "MoorRope2Weight", "MoorRope2Break",
                     "MoorRope3Weight", "MoorRope3Break",
                     "MoorMainRopeWeight", "MoorMainRopeBreak"]
_AIRSHIP_COL_ROPES = list(_SPHERE_COL_ROPES)
_nose_pos = _AIRSHIP_COL_ROPES.index("TetherRope3Break") + 1
_AIRSHIP_COL_ROPES[_nose_pos:_nose_pos] = ["#头锥系留与锚泊绳组", "NosePullPoint", "NosePullRating", "NoseRope", "NoseRopeBreak"]
_COMMON_COL2 = ["#作业场地与气象环境", "Altitude", "GroundTemperature", "TempDiff", "Humidity", "FillTemperature", "Temperature",
                "#雨雪冰增重", "WeatherMode", "RainFilm", "SnowDepth", "SnowDensity", "IceThickness", "WeatherSummary",
                "SnowAllowed",
                "#举升气体与热平衡", "GasType", "GasPurity", "GasTemperature", "AutoSuperheat",
                "SolarIrradiance", "SurfaceAlbedo", "ThermalWind", "ThermalSummary", "PurityDecay",
                "#首次预充氦气与40L气瓶", "BottlePressure", "FillLossPct", "PrechargeVolume", "BottleYield", "BottleCount",
                "#气体逸出与滞空周期", "HeliumLeakageRate", "StayDays", "TotalEscapeVolume",
                "#静浮力逐项核算（kgf）", "UnitLift", "TotalLift", "AltitudeLoss", "TempEffect",
                "LiftStepFill", "LiftStepFillTemp", "LiftStepVent", "EffectiveLift",
                "LiftStepLeak", "LiftStepPurity", "EndLift",
                "#充盈度状态校核", "TargetFill", "FillEnd", "TargetFillEnd"]
_COMMON_COL4 = ["#系留缆绳与VIV修正", "TargetHeight", "CableUnitWeight", "CableDiameter", "CableDragCoeff", "CableVivMode",
                "CableBreakingForce", "CableStrengthFactor", "CableElongation", "CableSource",
                "#设计风场与阵风廓线", "WindMode", "WindPressure", "SurvivalWind", "WindTable", "SurvivalWindTable",
                "WindTerrain", "GustFactor", "FreeTurbulence", "UpperWindShear",
                "#气动阻力模型", "DragCoefficient", "DragUsed", "DragRange", "DragArea", "DragVolumeCd", "FittingDrag", "SurfaceRoughness",
                "#安全系数与超压准则", "RequiredSafetyFactor", "ReqFilmSF", "SurvivalSF", "OverPressureK",
                "OverPressure", "#偏离判据（工作与生存）", "MinAngle", "MaxPitch", "MaxDrift", "SurvMinHeight",
                "#吊索几何与载荷分配", "BridleAngle", "LoadNonUniformity", "BridleForeAngle", "BridleAftAngle",
                "#地面锚泊工况", "MoorWind", "MoorHeight", "MoorRopeAngle",
                "#实测对比（标定阻力与浮力）", "MeasWind", "MeasTension", "MeasAngle", "MeasResult"]
_GROUND_COL = ["#地锚", "GroundFriction", "AnchorSlidingSF", "AnchorUpliftSF", "AnchorCapacity", "ChosenDeadweight",
               "AnchorDeadweight", "AnchorConcrete", "ScrewAnchorCount", "MooringAnchorOut",
               "#绞车", "WinchSF", "BrakeSF", "WinchEfficiency", "DrumRatio", "SpareLength", "ChosenWinchPull",
               "WinchPull", "WinchBrake", "WinchPower", "DrumSize",
               "#系留供电缆", "LoadPower", "SupplyVoltage", "MaxVoltDrop", "ConductorSection",
               "PowerSection", "PowerElectric", "PowerMass",
               "#阵风动态与年可用天数", "GustResponse", "MeanWindSpeed", "WeibullK", "Availability", "StormHours",
               "#主缆疲劳", "ServiceYears", "FatigueLife"]
_RESULT_FORCE = ["#设计风场与动压", "SpeedTarget", "ActualWindPressure", "GustTarget",
                 "#水平阻力与气动升力", "HorizontalForce", "CableDrag", "TotalHorizontalForce",
                 "#系留缆绳拉力", "TetherTension", "AnchorTension", "PeakTension"]
_RESULT_STATE = ["#系留姿态与悬链线", "TopAngle", "CableDrift", "CableLength", "CableWeight",
                 "#囊体超压与膜材强度", "ReqOverPressure", "FilmStress", "HydrostaticHead", "WrinkleSF",
                 "#吊索绳组与拉点校核（阵风峰值）", "TetherRope3Load", "TetherRope2Load", "TetherRope1Load",
                 "PullLoad", "PullSF", "BridleAsymLoad"]
_RESULT_SURV = ["#生存风场与动压", "SurvSpeedTarget", "SurvActualWindPressure",
                "#大风压低姿态（缆长固定）", "SurvHeight", "SurvDrift", "SurvAngle",
                "#生存风缆绳拉力", "SurvTetherTension", "SurvPeakTension",
                "#生存风结构安全系数", "SurvFilmSF", "SurvRopeSF", "SurvPullSF"]
_RESULT_MOOR = ["#锚泊风场与净浮力（阵风峰值）", "MoorSpeed", "MoorPressure", "MoorNetLift", "MoorDrag", "MoorAeroLift",
                "#锚泊绳系受力", "MoorMainTension", "MoorTaut",
                "MoorMainRopeLoad", "MoorRope3Load", "MoorRope2Load", "MoorRope1Load",
                "#锚泊拉点强度", "MoorPullLoad", "MoorPullSF"]

# 固定在页面顶部的“设计结论与关键指标”：(键, 行, 列, 占行, 占列)，共 12 列
HEADER_GRID = (("Conclusion", 0, 0, 1, 12), ("SurvConclusion", 1, 0, 1, 12), ("MoorConclusion", 2, 0, 1, 12),
               ("StaticNet", 3, 0, 1, 3), ("NetBuoyancy", 3, 3, 1, 3), ("MaxWindSpeed", 3, 6, 1, 6),
               ("SafetyFactor", 4, 0, 1, 3), ("SurvSafetyFactor", 4, 3, 1, 3), ("FilmSF", 4, 6, 1, 3),
               ("IncludedAngle", 4, 9, 1, 3))
HEADER_LABELS = {"StaticNet": "静净浮力（未计缆）：", "NetBuoyancy": "净浮力（扣缆绳）：",
                 "SafetyFactor": "主系留缆安全系数·工作：", "SurvSafetyFactor": "主系留缆安全系数·生存：",
                 "FilmSF": "膜材安全系数：", "IncludedAngle": "锚点悬链角："}

PLANS = {
    "Sphere": {
        "page": "SpherePage",
        "main": "horizontalLayout_SphereMain",
        "columns": [
            ("groupBox_SphereGeometry", "① 外形与膜材",
             ["#囊体几何外形", "Diameter", "RecommendedSize", "Ratio", "Height", "Volume", "Area", "WindwardArea",
              "#裁剪与缝制工艺", "RollWidth", "DivideNumber", "SewWidth", "SewArea", "GoreMaxWidth", "CuttingPlanSummary", "WarpStrain", "WeftStrain",
              "#主囊蒙皮材料", "FilmUnitWeight", "FilmWeight", "FilmStrength", "SeamEfficiency", "FilmSource",
              "#膜材裂口容限", "YarnDensity", "SlitLimit", "TearSlit",
              "#附加风帆配置", ("obj", "layout_SailType"), ("obj", "widget_PocketSail"), ("obj", "widget_WingSail")]),
            ("groupBox_SphereMaterial", "② 环境与浮力", _COMMON_COL2),
            ("groupBox_SphereLoad", "③ 副气囊", _COMMON_COL_AUX),
            ("groupBox_SpherePayload", "④ 载荷与设备", _SPHERE_COL_PAYLOAD),
            ("groupBox_SphereRopes", "⑤ 拉点与绳组", _SPHERE_COL_ROPES),
            ("groupBox_SphereCable", "⑥ 风场与系留",
             [k for k in _COMMON_COL4 if k not in ("SurfaceRoughness", "MaxPitch")]),
            ("groupBox_SphereGround", "⑦ 地面系统", _GROUND_COL),
        ],
    },
    "AirShip": {
        "page": "AirshipPage",
        "main": "horizontalLayout_AirShipMain",
        "columns": [
            ("groupBox_AirShipGeometry", "① 艇身与膜材",
             ["#艇身线型与几何", "HullProfile", "Length", "RecommendedSize", "DLRatio", "CenterRatio", "Diameter", "Volume", "SurfaceArea", "WindwardArea", "HullCpCb", "HullBendingCap",
              "#裁剪与缝制工艺", "RollWidth", "DivideNumber", "SewWidth", "SewArea", "GoreMaxWidth", "CuttingPlanSummary", "WarpStrain", "WeftStrain",
              "#主囊蒙皮材料", "FilmUnitWeight", "FilmWeight", "FilmStrength", "SeamEfficiency", "FilmSource",
              "#膜材裂口容限", "YarnDensity", "SlitLimit", "TearSlit",
              "#尾翼选型与结构配平", "FinAreaRatioInput", "FinCount", "FinLayout", "FinPos", "FinAirfoil", "FinAspect", "FinThickness",
              "FinTaperRatio", "FinSweepAngle", "FinStructure", "FinTube", "FinSkinUnitWeight", "FinTrimMode", "FinBallastPos",
              "FinPlanform", "FinSpan", "FinChord", "FinRootTipChord",
              "FinSpanRatio", "FinAreaRatio", "FinVolumeGeo", ("obj", "widget_AirShipTail"),
              "FinTrimSummary", "TailDragUsed", "FinRe",
              "#气动特性与静稳定性", "TetherPointPos", "ConfluenceDepth", "AoA", "CLAlpha", "InducedK", "CLAlphaUsed", "StabilityMargin", "StabilityStatus", "LateralModes"]),
            ("groupBox_AirShipMaterial", "③ 环境与浮力", _COMMON_COL2),
            ("groupBox_AirShipLoad", "④ 副气囊", _AIRSHIP_COL_AUX),
            ("groupBox_AirShipPayload", "⑤ 载荷与设备", _AIRSHIP_COL_PAYLOAD),
            ("groupBox_AirShipRopes", "⑥ 拉点与绳组", _AIRSHIP_COL_ROPES),
            ("groupBox_AirShipCable", "⑦ 风场与系留", [k for k in _COMMON_COL4 if k != "MoorRopeAngle"]),
            ("groupBox_AirShipGround", "⑧ 地面系统", _GROUND_COL),
        ],
    },
}
for _prefix in PLANS:
    PLANS[_prefix]["banner"] = [cell[0] for cell in HEADER_GRID]
    force = list(_RESULT_FORCE)
    moor = list(_RESULT_MOOR)
    moor_title = "地面锚泊"
    if _prefix == "AirShip":
        force.insert(force.index("TotalHorizontalForce") + 1, "AeroLift")
        moor = ["#锚泊风场与净浮力（阵风峰值）", "MoorSpeed", "MoorPressure", "MoorNetLift", "MoorDrag", "MoorAeroLift",
                "#头锥迎风锚泊受力", "MoorMainTension", "NoseRopeLoad",
                "#头锥拉点强度", "MoorPullLoad", "MoorPullSF"]
        moor_title = "头锥锚泊"
    PLANS[_prefix]["results"] = [("工作风·受力", force), ("工作风·结构", _RESULT_STATE),
                                 ("生存风校核", _RESULT_SURV), (moor_title, moor)]


# ----------------------------------------------------------------- 布局工具
def find_item(layout, target):
    """在布局树中查找 target（控件或子布局），返回 (父布局, 下标)。"""
    if layout is None:
        return None
    for index in range(layout.count()):
        item = layout.itemAt(index)
        if item is None:
            continue
        if item.widget() is target or item.layout() is target:
            return layout, index
        child = item.layout()
        if child is None and item.widget() is not None:
            inner = item.widget()
            if isinstance(inner, QScrollArea) and inner.widget() is not None:
                inner = inner.widget()
            child = inner.layout()
        if child is not None:
            found = find_item(child, target)
            if found:
                return found
    return None


def take_row(root_layout, widget):
    """取出包含 widget 的行布局（从原位置移除并断开父级），失败返回 None。"""
    found = find_item(root_layout, widget)
    if not found:
        return None
    row, _ = found
    parent = find_item(root_layout, row)
    if not parent:
        return None
    parent_layout, index = parent
    item = parent_layout.takeAt(index)
    taken = item.layout()
    if taken is not None:
        taken.setParent(None)
    return taken


def row_widgets(row):
    return [row.itemAt(i).widget() for i in range(row.count()) if row.itemAt(i).widget() is not None]


def set_row_visible(row, visible):
    for widget in row_widgets(row):
        widget.setVisible(visible)


def _first_label(row):
    for widget in row_widgets(row):
        if isinstance(widget, QLabel):
            return widget
    return None


def _unit_label(row, field):
    widgets = row_widgets(row)
    if field in widgets:
        position = widgets.index(field)
        for widget in widgets[position + 1:]:
            if isinstance(widget, QLabel):
                return widget
    return None


class SectionLabel(QLabel):
    """可点击的节标题，点击展开/折叠本节。"""
    clicked = pyqtSignal()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


def _section_row(title, page):
    collapsed = title.endswith("|折叠")
    title = title.replace("|折叠", "")
    row = QHBoxLayout()
    row.setObjectName("horizontalLayout_Section")
    label = SectionLabel(("▸ " if collapsed else "▾ ") + title, page)
    label.setObjectName("SectionLabel_" + title)
    label.setCursor(Qt.PointingHandCursor)
    label.setToolTip("点击展开 / 折叠本节")
    label.setProperty("title", title)
    label.setProperty("collapsed", collapsed)
    row.addWidget(label)
    return row


def _separator(page):
    line = QFrame(page)
    line.setFrameShape(QFrame.HLine)
    line.setObjectName("line_group")
    return line


class ConclusionBox(QTextEdit):
    """只读、自动换行、高度随文字行数变化的结论框；接口与 QLineEdit 一致（setText / text）。"""
    MAX_LINES = 4

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setLineWrapMode(QTextEdit.WidgetWidth)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.document().setDocumentMargin(3)
        self._fitting = False
        self._fit()

    def setText(self, text):
        self.setPlainText(text)
        self._fit()

    def text(self):
        return self.toPlainText()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        if self._fitting:
            return
        self._fitting = True
        try:
            width = self.viewport().width()
            if width > 20:
                self.document().setTextWidth(width)
            line = self.fontMetrics().lineSpacing()
            content = int(self.document().size().height()) + 2 * self.frameWidth()
            self.setFixedHeight(min(max(content, line + 10), self.MAX_LINES * line + 10))
        finally:
            self._fitting = False


class ResultBox(ConclusionBox):
    """步骤页内的多行只读结果：半透明灰底，与其他只读项一致并适应深浅主题。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet("")

    def setStyleSheet(self, text):
        if "{" not in text:
            text = ("QTextEdit { background: rgba(128, 128, 128, 45); border: 1px solid rgba(128, 128, 128, 70);"
                    f" border-radius: 4px; {text} }}")
        super().setStyleSheet(text)


def _make_field(page, prefix, key, spec, recalc):
    """创建输入/输出/下拉字段，返回 (行布局, 控件)。"""
    row = QHBoxLayout()
    row.setObjectName(f"horizontalLayout_{prefix}{key}")
    label_text = PAGE_LABELS.get(prefix, {}).get(key, spec["label"])
    if spec["kind"] in ("equip", "equip1"):
        # 设备行：复选框（计重）+ 单重 Kg（equip 再加 数量 套；equip1 固定 1 个）
        box = QCheckBox(page)
        box.setObjectName(f"{prefix}{key}CheckBox")
        box.setChecked(False)
        box.stateChanged.connect(recalc)
        setattr_ui(page, box.objectName(), box)
        row.addWidget(box)
        row.addWidget(QLabel(label_text, page))
        field = QLineEdit(page)
        field.setObjectName(f"{prefix}{key}LineEdit")
        field.setText(PAGE_DEFAULTS.get(prefix, {}).get(key, spec["default"]))
        field.setStyleSheet(INPUT_STYLE)
        field.textChanged.connect(recalc)
        field.setProperty("autoBound", True)
        setattr_ui(page, field.objectName(), field)
        row.addWidget(field)
        row.addWidget(QLabel(spec["unit"] or "Kg", page))
        if spec["kind"] == "equip":
            qty = QLineEdit("1", page)
            qty.setObjectName(f"{prefix}{key}QuantityLineEdit")
            qty.setFixedWidth(50)
            qty.setAlignment(Qt.AlignCenter)
            qty.textChanged.connect(recalc)
            qty.setProperty("autoBound", True)
            setattr_ui(page, qty.objectName(), qty)
            row.addWidget(qty)
            row.addWidget(QLabel("套", page))
            stretches = (0, 3, 4, 0, 1, 0)
        else:
            stretches = (0, 3, 4, 0)
        for index, value in enumerate(stretches):
            row.setStretch(index, value)
        return row, field
    if spec["kind"] == "rope_spec":
        # 绳组规格行：直径（mm，选绳自动显示）+ 破断力（kgf，选绳自动带入或手填）
        rope = key[:-len("Break")] if key.endswith("Break") else key
        lbl_text = label_text.strip()
        if not lbl_text.startswith("└"):
            lbl_text = f"└ {lbl_text}"
        lbl = QLabel(lbl_text, page)
        lbl.setProperty("subSpec", True)
        row.addWidget(lbl)
        dia = QLineEdit(page)
        dia.setObjectName(f"{prefix}{rope}DiaLineEdit")
        dia.setReadOnly(True)
        dia.setPlaceholderText("自动")
        dia.setFixedWidth(74)
        setattr_ui(page, dia.objectName(), dia)
        row.addWidget(dia)
        u_mm = QLabel("mm", page)
        u_mm.setFixedWidth(32)
        row.addWidget(u_mm)
        lbl_brk = QLabel("破断力：", page)
        lbl_brk.setFixedWidth(56)
        lbl_brk.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        row.addWidget(lbl_brk)
        field = QLineEdit(page)
        field.setObjectName(f"{prefix}{key}LineEdit")
        field.setStyleSheet(INPUT_STYLE)
        field.setPlaceholderText(spec["placeholder"])
        field.textChanged.connect(recalc)
        field.setProperty("autoBound", True)
        setattr_ui(page, field.objectName(), field)
        row.addWidget(field)
        u_kgf = QLabel("kgf", page)
        u_kgf.setFixedWidth(32)
        row.addWidget(u_kgf)
        for index, value in enumerate((0, 0, 0, 0, 1, 0)):
            row.setStretch(index, value)
        return row, field
    if spec["kind"] == "rope":
        # 与其余绳行同构：复选框（计重）+ 米重 Kg/m + 长度 m + 数量 根
        box = QCheckBox(page)
        box.setObjectName(f"checkBox_{prefix}{key}Enable")
        box.stateChanged.connect(recalc)
        setattr_ui(page, box.objectName(), box)
        row.addWidget(box)
        row.addWidget(QLabel(label_text, page))
        field = None
        for suffix, unit, placeholder in (("Weight", "Kg/m", "克重"), ("Length", "m", "长度"), ("Count", "根", "数量")):
            edit = QLineEdit(page)
            edit.setObjectName(f"{prefix}{key}{suffix}LineEdit")
            edit.setStyleSheet(INPUT_STYLE)
            edit.setPlaceholderText(placeholder)
            edit.textChanged.connect(recalc)
            edit.setProperty("autoBound", True)
            setattr_ui(page, edit.objectName(), edit)
            row.addWidget(edit)
            row.addWidget(QLabel(unit, page))
            field = field or edit
        for index, value in enumerate((1, 2, 2, 1, 2, 1, 2, 1)):
            row.setStretch(index, value)
        return row, field
    if spec["kind"] == "pull":
        # 与“系留拉点”行同构：复选框（计重）+ 单重 kg + 数量 个
        box = QCheckBox(page)
        box.setObjectName(f"checkBox_{prefix}{key}Enable")
        box.stateChanged.connect(recalc)
        setattr_ui(page, box.objectName(), box)
        row.addWidget(box)
        row.addWidget(QLabel(label_text, page))
        field = None
        for suffix, unit, placeholder in (("Weight", "Kg", "克重"), ("", "个", "数量")):
            edit = QLineEdit(page)
            edit.setObjectName(f"{prefix}{key}{suffix}LineEdit")
            edit.setStyleSheet(INPUT_STYLE)
            edit.setPlaceholderText(placeholder)
            edit.textChanged.connect(recalc)
            edit.setProperty("autoBound", True)
            setattr_ui(page, edit.objectName(), edit)
            row.addWidget(edit)
            row.addWidget(QLabel(unit, page))
            field = field or edit
        for index, value in enumerate((1, 2, 2, 1, 2, 1)):
            row.setStretch(index, value)
        return row, field
    lbl = QLabel(label_text, page)
    if label_text.lstrip().startswith("└"):
        lbl.setProperty("subSpec", True)
    row.addWidget(lbl)
    if spec["kind"] == "combo":
        field = QComboBox(page)
        field.setObjectName(f"{prefix}{key}ComboBox")
        field.addItems(spec["items"])
        field.setStyleSheet(INPUT_STYLE)
        if key == "WindTerrain":
            field.setCurrentIndex(1)
        elif spec.get("default") and spec["default"] in spec["items"]:
            field.setCurrentText(spec["default"])
        field.currentTextChanged.connect(recalc)
        setattr_ui(page, f"{prefix}{key}ComboBox", field)
    elif spec["kind"] == "text":
        field = (ConclusionBox if key.endswith("Conclusion") else ResultBox)(page)
        field.setObjectName(f"{prefix}{key}LineEdit")
        setattr_ui(page, f"{prefix}{key}LineEdit", field)
    else:
        field = QLineEdit(page)
        field.setObjectName(f"{prefix}{key}LineEdit")
        if spec["kind"] == "in":
            field.setText(PAGE_DEFAULTS.get(prefix, {}).get(key, spec["default"]))
            field.setStyleSheet(INPUT_STYLE)
            field.setPlaceholderText(spec["placeholder"])
            field.textChanged.connect(recalc)
        else:
            field.setReadOnly(True)
        setattr_ui(page, f"{prefix}{key}LineEdit", field)
    if spec["tip"]:
        field.setToolTip(spec["tip"])
    field.setProperty("autoBound", True)
    row.addWidget(field)
    row.addWidget(QLabel(spec["unit"], page))
    for index, value in enumerate(ROW_STRETCH):
        row.setStretch(index, value)
    return row, field


_UI = {}


def setattr_ui(page, name, widget):
    setattr(_UI["ui"], name, widget)


def _resolve_existing(ui, prefix, key):
    for name in (f"{prefix}{key}LineEdit", f"{prefix}{key}ComboBox", f"{key}LineEdit"):
        widget = getattr(ui, name, None)
        if widget is not None:
            return widget
    return None


def _apply_override(row, field, override):
    if not override:
        return
    if "label" in override:
        label = _first_label(row)
        if label is not None:
            label.setText(override["label"])
    if "unit" in override:
        unit = _unit_label(row, field)
        if unit is not None:
            unit.setText(override["unit"])
    if "placeholder" in override and hasattr(field, "setPlaceholderText"):
        field.setPlaceholderText(override["placeholder"])


def _clear_group(group):
    layout = group.layout()
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None and isinstance(widget, QFrame):
            widget.hide()
        child = item.layout()
        if child is not None:
            child.setParent(None)


def _new_group(page, name, title):
    group = QGroupBox(title, page)
    group.setObjectName(name)
    layout = QVBoxLayout(group)
    layout.setContentsMargins(10, 10, 10, 10)
    layout.setSpacing(4)
    return group, layout


def _fill(ui, page, prefix, layout, items, recalc, rows):
    for item in items:
        if isinstance(item, tuple) and item[0] == "obj":
            obj = getattr(ui, item[1], None)
            if obj is None:
                logging.error(f"界面对象 {item[1]} 不存在")
                continue
            found = find_item(page.layout(), obj)
            if found:
                taken = found[0].takeAt(found[1])
                if taken.layout() is not None:
                    taken.layout().setParent(None)
            if isinstance(obj, QWidget):
                layout.addWidget(obj)
            else:
                layout.addLayout(obj)
            continue
        if item == "-":
            layout.addWidget(_separator(page))
            continue
        if item.startswith("#"):
            layout.addLayout(_section_row(item[1:], page))
            continue
        summary = item.startswith("^")
        item = item.lstrip("^")
        widget = _resolve_existing(ui, prefix, item)
        if widget is not None:
            row = take_row(page.layout(), widget)
            if row is None:
                logging.error(f"未找到 {item} 所在行")
                continue
            _apply_override(row, widget, OVERRIDES.get(item))
        else:
            spec = FIELDS.get(item)
            if spec is None:
                logging.error(f"字段 {item} 既不存在也未登记")
                continue
            row, _ = _make_field(page, prefix, item, spec, recalc)
        row.setProperty("summary", summary)
        layout.addLayout(row)
        rows[item] = row


def _vertical_root(page):
    """页面根布局必须是纵向的；飞艇页原为横向布局，需把原有内容套入一个纵向容器。"""
    layout = page.layout()
    if isinstance(layout, QVBoxLayout):
        return layout
    container = QWidget(page)
    container.setObjectName("widget_PageContainer")
    vertical = QVBoxLayout(container)
    vertical.setContentsMargins(0, 0, 0, 0)
    vertical.setSpacing(layout.spacing())
    items = []
    while layout.count():
        items.append(layout.takeAt(0))
    for item in items:
        if item.layout() is not None:
            item.layout().setParent(None)
            vertical.addLayout(item.layout())
        elif item.widget() is not None:
            vertical.addWidget(item.widget())
        else:
            vertical.addItem(item)
    layout.addWidget(container)
    return vertical


_SECTIONS = {}


def _set_section(label, body, expanded):
    body.setVisible(expanded)
    label.setText(("▾ " if expanded else "▸ ") + label.property("title"))


def set_all_sections(prefix, expanded):
    for label, body in _SECTIONS.get(prefix, []):
        _set_section(label, body, expanded)


def _assemble_column(prefix, group_layout, holder):
    """把一列的行按“节头 + 汇总行 + 可折叠正文”放入分组。"""
    section = None

    def flush():
        if section is None:
            return
        header, summaries, body_items = section
        group_layout.addLayout(header)
        for row in summaries:
            group_layout.addLayout(row)
        body = QWidget()
        body.setProperty("sectionBody", True)
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(4)
        for item in body_items:
            if item.layout() is not None:
                item.layout().setParent(None)
                body_layout.addLayout(item.layout())
            elif item.widget() is not None:
                body_layout.addWidget(item.widget())
        group_layout.addWidget(body)
        label = header.itemAt(0).widget()
        collapsed = bool(label.property("collapsed"))
        _set_section(label, body, not collapsed)
        label.clicked.connect(lambda lb=label, bd=body: _set_section(lb, bd, bd.isHidden()))
        _SECTIONS.setdefault(prefix, []).append((label, body))

    while holder.count():
        item = holder.takeAt(0)
        lay = item.layout()
        if lay is not None and lay.objectName() == "horizontalLayout_Section":
            flush()
            lay.setParent(None)
            section = (lay, [], [])
        elif section is None:
            if lay is not None:
                lay.setParent(None)
                group_layout.addLayout(lay)
            elif item.widget() is not None:
                group_layout.addWidget(item.widget())
        elif lay is not None and lay.property("summary"):
            lay.setParent(None)
            section[1].append(lay)
        else:
            section[2].append(item)
    flush()


def _build_header(page, prefix, rows, recalc, ui):
    """页面顶部固定的结论与关键指标（网格），含全部展开/折叠按钮。"""
    header = QGroupBox("设计结论与关键指标", page)
    header.setObjectName(f"groupBox_{prefix}Banner")
    grid = QGridLayout(header)
    grid.setContentsMargins(10, 10, 10, 6)
    grid.setHorizontalSpacing(14)
    grid.setVerticalSpacing(2)
    for column in range(12):
        grid.setColumnStretch(column, 1)
    for key, r, c, rs, cs in HEADER_GRID:
        row = rows.get(key)
        if row is None:
            continue
        label = _first_label(row)
        if label is not None and key in HEADER_LABELS:
            label.setText(HEADER_LABELS[key])
        grid.addLayout(row, r, c, rs, cs)
    expand = QPushButton("全部展开", header)
    collapse = QPushButton("全部折叠", header)
    for button, flag in ((expand, True), (collapse, False)):
        button.setObjectName(f"ToggleAllButton_{prefix}_{int(flag)}")
        button.setFixedWidth(92)
        button.setToolTip("展开 / 折叠本页全部分节")
        button.clicked.connect(lambda _=False, f=flag: set_all_sections(prefix, f))
    grid.addWidget(expand, 0, 12)
    grid.addWidget(collapse, 1, 12)
    for row_index, (key, text, tip) in enumerate((
            ("Save", "保存数据", "把本页全部输入保存为文本数据文件（.txt），以后可用“打开数据”恢复"),
            ("Open", "打开数据", "读取之前保存的数据文件并重新计算；文件属于另一类浮空器时自动切换到对应页面"))):
        button = QPushButton(text, header)
        button.setObjectName(f"{key}DataButton_{prefix}")
        button.setFixedWidth(92)
        button.setToolTip(tip)
        setattr(ui, f"{prefix}{key}DataButton", button)
        grid.addWidget(button, 2 + row_index, 12)
    grid.setColumnStretch(12, 0)
    return header


def build_page(ui, prefix, recalc):
    """按 PLANS 重组页面；返回 {键: 行布局}，供显示/隐藏使用。

    页面 = 固定顶部（结论与关键指标）+ 可滚动正文（四列输入 + 校核结果明细）。
    """
    _UI["ui"] = ui
    plan = PLANS[prefix]
    page = getattr(ui, plan["page"])
    rows = {}
    _SECTIONS[prefix] = []
    root = _vertical_root(page)
    main = getattr(ui, plan["main"])
    groups = []
    for name, title, _ in plan["columns"]:
        group = getattr(ui, name, None)
        if group is None:
            group, _ = _new_group(page, name, title)
            setattr(ui, name, group)
            main.addWidget(group)
        groups.append(group)

    # 先按计划把全部行（含结论条、校核结果）取出并放入临时容器，再清空原分组，最后按序放回
    staging = {}
    for (name, title, items), group in zip(plan["columns"], groups):
        holder_layout = QVBoxLayout()
        _fill(ui, page, prefix, holder_layout, items, recalc, rows)
        staging[name] = holder_layout

    header_holder = QVBoxLayout()
    _fill(ui, page, prefix, header_holder, plan["banner"], recalc, rows)
    result_boxes = []
    for index, (title, items) in enumerate(plan["results"]):
        box, box_layout = _new_group(page, f"groupBox_{prefix}Result{index + 1}", title)
        setattr(ui, f"groupBox_{prefix}Result{index + 1}", box)
        holder = QVBoxLayout()
        _fill(ui, page, prefix, holder, items, recalc, rows)
        _assemble_column(prefix, box_layout, holder)
        box_layout.addStretch(1)
        result_boxes.append(box)

    for group in groups:
        _clear_group(group)
    for (name, title, _), group in zip(plan["columns"], groups):
        group.setTitle(title)
        _assemble_column(prefix, group.layout(), staging[name])
        group.layout().addStretch(1)

    # 飞艇不设网兜：将原 ui_form 残留的 AirShipNetBag 控件取消勾选并隐藏
    if prefix == "AirShip":
        for suf in ("CheckBox", "LineEdit", "QuantityLineEdit", "Label", "UnitLabel"):
            w_old = getattr(ui, f"AirShipNetBag{suf}", None)
            if w_old is not None:
                if hasattr(w_old, "setChecked"):
                    w_old.setChecked(False)
                w_old.hide()
        lay_old = getattr(ui, "horizontalLayout_netBagAirship", None)
        if lay_old is not None:
            for idx_i in range(lay_old.count()):
                w_i = lay_old.itemAt(idx_i).widget()
                if w_i is not None:
                    w_i.hide()

    for index in range(main.count()):
        main.setStretch(index, 1)

    while header_holder.count():
        header_holder.takeAt(0).layout().setParent(None)
    header = _build_header(page, prefix, rows, recalc, ui)
    setattr(ui, f"groupBox_{prefix}Banner", header)
    root.insertWidget(0, header)
    results = QHBoxLayout()
    results.setObjectName(f"horizontalLayout_{prefix}Results")
    for box in result_boxes:
        results.addWidget(box, 1)
    main_index = find_item(root, main)
    results_pos = (main_index[1] + 1) if main_index and main_index[0] is root else root.count()
    root.insertLayout(results_pos, results)
    diagram_box, diagram_layout = _new_group(page, f"groupBox_{prefix}Diagrams", "⑥ 设计示意图")
    panel = DiagramPanel("直径" if prefix == "Sphere" else "长度")
    diagram_layout.addWidget(panel)
    setattr(ui, f"{prefix}Diagrams", panel)
    root.insertWidget(results_pos + 1, diagram_box)

    for widget in page.findChildren(QLineEdit):
        widget.setMinimumWidth(0)
    _attach_wind_level_badges(ui, prefix, rows)
    missing = apply_tips(ui, page, prefix)
    if missing:
        logging.warning(f"以下控件缺少悬停提示：{', '.join(missing)}")

    # 顶部固定，其余放入可滚动正文
    items = []
    while root.count() > 1:
        items.append(root.takeAt(1))
    body = QWidget(page)
    body.setObjectName(f"widget_{prefix}Body")
    body_layout = QVBoxLayout(body)
    body_layout.setContentsMargins(0, 0, 0, 0)
    body_layout.setSpacing(root.spacing())
    for item in items:
        if item.layout() is not None:
            item.layout().setParent(None)
            body_layout.addLayout(item.layout())
        elif item.widget() is not None:
            body_layout.addWidget(item.widget())
        else:
            body_layout.addItem(item)
    scroll = QScrollArea(page)
    scroll.setObjectName(f"scrollArea_{prefix}Body")
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setWidget(body)
    root.addWidget(scroll, 1)
    return rows


WIND_SPEED_KEYS = (
    "WindPressure", "SurvivalWind", "MoorWind", "MeanWindSpeed", "MeasWind", "ThermalWind",
    "SpeedTarget", "SurvSpeedTarget", "MoorSpeed",
)


def _format_wind_unit(text, base_unit="m/s"):
    try:
        speed = float(str(text).strip())
    except (TypeError, ValueError):
        return base_unit, ""
    if speed < 0:
        return base_unit, ""
    level = beaufort_level(speed)
    return f"{base_unit} · {level}级 {beaufort_name(level)}", f"对应蒲福风级：{beaufort_text(speed)}"


def _attach_wind_level_badges(ui, prefix, rows):
    """为所有风速输入/只读字段的右侧单位标签自动附加实时蒲福风级。"""
    for key in WIND_SPEED_KEYS:
        row = rows.get(key)
        field = getattr(ui, f"{prefix}{key}LineEdit", None)
        if row is None or field is None:
            continue
        unit_lbl = _unit_label(row, field)
        if unit_lbl is None:
            continue
        base_unit = (unit_lbl.text() or "m/s").split("·", 1)[0].strip() or "m/s"

        def _refresh(text, lbl=unit_lbl, unit=base_unit):
            display, tip = _format_wind_unit(text, unit)
            lbl.setText(display)
            lbl.setToolTip(tip)

        field.textChanged.connect(_refresh)
        _refresh(field.text())


def update_wind_mode_rows(ui, prefix, rows, mode_index):
    """按风速输入方式切换风速/风廓线行的可见性与标签。"""
    set_row_visible(rows["SurvivalWind"], mode_index != 2)
    set_row_visible(rows["WindPressure"], mode_index != 2)
    set_row_visible(rows["WindTable"], mode_index == 2)
    set_row_visible(rows["SurvivalWindTable"], mode_index == 2)
    label = _first_label(rows["WindPressure"])
    survival_label = _first_label(rows["SurvivalWind"])
    if mode_index == 0:
        label.setText("工作风速（离地10 m）：")
        survival_label.setText("生存风速（离地10 m）：")
    elif mode_index == 1:
        label.setText("工作风速（目标高度）：")
        survival_label.setText("生存风速（目标高度）：")
