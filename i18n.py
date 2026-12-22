"""中英文双语切换模块：支持运行时无损切换简体中文 / English，并持久化用户语言偏好。"""
from PyQt5.QtCore import QSettings
from PyQt5.QtWidgets import QCheckBox, QGroupBox, QLabel, QPushButton, QRadioButton, QTabWidget

_LANG = {"code": "zh"}

ABOUT_HTML_EN = """
<div style='font-family: "Microsoft YaHei", "Segoe UI"; font-size: 10pt; line-height: 1.6; color: {main_color};'>
    <p align='center'><b>3D Tethered Aerostat &amp; Airship Design Suite</b></p>
    <p><b>Core Capabilities:</b></p>
    <ul style='margin-top: 0px; margin-bottom: 10px;'>
        <li>Interactive 3D Engineering Viewport (Engineering X-Ray, Stress Map, Aero Flow, Full Tether)</li>
        <li>Sphere Balloon &amp; Streamlined Airship Unified Parametric Design</li>
        <li>Material Database Selection (Film, Cable, Tube, Wind)</li>
        <li>Real-time Buoyancy, Wind Profile, Mooring &amp; Safety Factor Evaluation</li>
        <li>AI Design Assistant, Sensitivity Trends &amp; Automated Report Export</li>
    </ul>
    <p align='center' style='margin-top: 20px; color: {footer_color};'>Aerostat Engineering Software · Python &amp; PyQt5</p>
</div>
"""

# 精确文本映射表（简体中文 -> English）
ZH_TO_EN = {
    # 顶层标签页
    "一体化三维设计台": "3D Design Studio",
    "风压数据页面": "Wind Data",
    "膜材数据页面": "Film Data",
    "缆绳数据页面": "Cable Data",
    "管材数据页面": "Tube Data",
    "导出报告": "Export Report",
    "关于本软件": "About",

    # 顶部控制条
    "球形气球": "Sphere Balloon",
    "流线飞艇": "Airship",
    "✨ 智能初选": "✨ Auto Size",
    "📈 多尺寸选型": "📈 Sizing Sweep",
    "💨 风阻模型": "💨 Drag Model",
    "💾 保存": "💾 Save",
    "📂 打开": "📂 Open",
    "📄 报告": "📄 Report",
    "面板:": "Panels:",
    "📥 输入": "📥 Inputs",
    "📊 KPI": "📊 KPIs",
    "🧠 曲线": "🧠 Trends",
    "纯3D": "3D Only",
    "⚡ 浮窗": "⚡ HUDs",
    "▾ 工具": "▾ Tools",
    "▴ 收起": "▴ Hide",
    "📈 选型": "📈 Sweep",
    "💨 风阻": "💨 Drag",
    "⚡ 常用参数（记忆高频）": "⚡ Quick Inputs (Frequent)",
    "📊 核心实时输出": "📊 Live Key Outputs",

    # Dock 标题
    "实时结论与关键指标": "Live Conclusions & KPIs",
    "集中式数据输入与校核明细": "Centralized Inputs & Checks",
    "智能辅助与实时趋势分析": "AI Assistant & Live Trends",

    # 输入子标签页
    "① 外形材料": "① Geometry & Film",
    "② 尾翼·气动": "② Tail & Aero",
    "② 场地浮力": "② Site & Lift",
    "③ 场地浮力": "③ Site & Lift",
    "③ 副气囊·重量": "③ Ballonet & Mass",
    "④ 副气囊·重量": "④ Ballonet & Mass",
    "④ 缆绳·风场": "④ Tether & Wind",
    "⑤ 缆绳·风场": "⑤ Tether & Wind",
    "⑤ 校核明细": "⑤ Check Details",
    "⑥ 校核明细": "⑥ Check Details",
    "尾翼与气动稳定性": "Tail & Aerodynamics",

    # 分析子标签页
    "智能设计助手": "AI Assistant",
    "风速敏感性趋势": "Wind Sensitivity",
    "受力与姿态(2D)": "Tether & Attitude (2D)",
    "风廓线": "Wind Profile",
    "浮力与重量瀑布": "Lift & Mass Budget",
    "氦气与副气囊": "Helium & Ballonet",
    "锚泊受力": "Mooring Loads",

    # 3D 视口工具栏
    "工程透视": "Engineering",
    "应力云图": "Stress Map",
    "气动流场": "Aero Flow",
    "全缆场景": "Full Tether",
    "视角:": "View:",
    "等轴测": "Iso",
    "侧视": "Side",
    "俯视": "Top",
    "正视": "Front",
    "3D标注": "3D Labels",
    "力矢量": "Forces",
    "副气囊": "Ballonet",
    "开片线": "Gore Seams",
    "生存风": "Survival",
    "透明度:": "Opacity:",

    # KPI 标签
    "工作风：": "Work Wind:",
    "生存风：": "Survival Wind:",
    "锚泊：": "Mooring:",
    "最大允许风速：": "Max Wind Speed:",
    "静净浮力：": "Static Net Lift:",
    "扣缆净浮力：": "Net Lift (Tether):",
    "工作缆绳SF：": "Work Cable SF:",
    "生存缆绳SF：": "Surv Cable SF:",
    "膜材SF：": "Film SF:",
    "悬链角：": "Anchor Angle:",

    # 助手轴
    "浮力裕度": "Buoyancy",
    "抗风缆绳": "Wind & Cable",
    "膜材超压": "Membrane",
    "副气囊匹配": "Ballonet",
    "姿态稳定": "Stability",

    # About 页
    "☀️ 日间模式": "☀️ Light",
    "🌙 夜间模式": "🌙 Dark",
    "🔄 自动切换": "🔄 Auto",
    "主题模式设置": "Theme Settings",
    "自动根据时间切换日间/夜间模式（6:00-18:00为日间模式）": "Auto switch Light/Dark by time (6:00-18:00 Light)",
    "🌐 语言设置 / Language": "🌐 Language / 语言设置",
    "简体中文": "简体中文",
    "English": "English",

    # 常用输入分组与字段
    "① 外形与材料": "① Geometry & Material",
    "② 场地·气体·浮力": "② Site, Gas & Lift",
    "③ 副气囊与重量清单": "③ Ballonet & Mass Budget",
    "④ 系留缆绳与风": "④ Tether Cable & Wind",
    "⑤-1 工作风 · 风与受力": "⑤-1 Work Wind · Forces",
    "⑤-2 工作风 · 姿态与强度": "⑤-2 Work Wind · Attitude & Strength",
    "⑤-3 生存风校核": "⑤-3 Survival Wind Check",
    "⑤-4 锚泊校核": "⑤-4 Mooring Check",
    "直径：": "Diameter:",
    "长度：": "Length:",
    "高径比：": "Fineness Ratio:",
    "径长比：": "D/L Ratio:",
    "最大截面位置：": "Max Section Pos:",
    "体积：": "Volume:",
    "表面积：": "Surface Area:",
    "迎风投影面积：": "Frontal Area:",
    "海拔高度：": "Altitude:",
    "场地环境温度：": "Field Temp:",
    "昼夜温差：": "Diurnal Temp Diff:",
    "目标高度（离地）：": "Target Height (AGL):",
    "气体类型：": "Gas Type:",
    "气体纯度：": "Gas Purity:",
    "气体过热度：": "Superheat:",
    "客户负载：": "Payload:",
    "其他重量：": "Other Mass:",
    "膜材克重：": "Film Unit Mass:",
    "膜材重量：": "Film Mass:",
    "膜材抗拉强度：": "Film Strength:",
    "接缝效率：": "Seam Efficiency:",
    "副气囊比例：": "Ballonet Ratio:",
    "副气囊膜材克重：": "Ballonet Film Mass/m²:",
    "气体充盈度：": "Fill Fraction:",
    "缆绳米重：": "Cable Unit Mass:",
    "缆绳直径：": "Cable Diameter:",
    "缆绳破断力（新缆）：": "Cable Breaking Force:",
    "工作风速（离地10 m）：": "Work Wind (10m AGL):",
    "工作风速（目标高度）：": "Work Wind (Target H):",
    "生存风速（离地10 m）：": "Survival Wind (10m AGL):",
    "生存风速（目标高度）：": "Survival Wind (Target H):",
    "地面粗糙度：": "Terrain Roughness:",
    "内部恒定压强：": "Overpressure:",
    "风阻系数 CD（留空=自动）：": "Drag Coeff CD (blank=auto):",
    "气囊线型族：": "Hull Profile:",
    "配平攻角：": "Trim AoA:",
    "尾部布置方式：": "Fin Layout:",
    "尾翼前缘位置 (x/L)：": "Fin LE Pos (x/L):",
    "尾翼蒙皮克重：": "Fin Skin Mass/m²:",
    "原材料门幅：": "Roll Width:",
    "单片最大展开宽：": "Max Gore Blank Width:",
    "智能下料与备料：": "Smart Cutting & Nesting:",
    "棱柱系数 C_P / 浮心：": "Prismatic C_P / x_CB:",
    "超压临界抗弯力矩：": "Critical Bending Moment:",
    "缆绳 VIV/导流修正：": "Cable VIV / Fairing:",
    "气体过热度模式：": "Superheat Mode:",
    "副气囊风机建议：": "Ballonet Blower:",
    "鼓风机零压风量 Qmax：": "Blower Qmax:",
    "鼓风机最大静压 Pmax：": "Blower Pmax:",
    "前吊索夹角 αf：": "Fore Bridle Angle αf:",
    "后吊索夹角 αa：": "Aft Bridle Angle αa:",
    "非对称前后吊索：": "Asym. Fore/Aft Bridle:",
    "经向弹性预缩率：": "Warp Pre-Shrinkage:",
    "纬向弹性预缩率：": "Weft Pre-Shrinkage:",
    "囊顶静水压头 / 顶SF：": "Crown Hydrostatic Head / SF:",
    "囊体纵向起皱安全系数：": "Hull Wrinkle SF:",
    "副气囊布置形式：": "Ballonet Layout:",
    "隔膜结构 / 配平能力：": "Diaphragm / Pitch Trim:",
    "网兜开片数（环向结）：": "Net Bag Gores (Ring Knots):",
    "菱形网格边长：": "Diamond Mesh Side:",
    "纵向结数量：": "Axial Knot Layers:",
    "网兜缆绳米重：": "Net Rope Unit Mass:",
    "网兜缆绳直径：": "Net Rope Diameter:",
    "网兜包覆与节点：": "Net Coverage & Knots:",
    "网兜总长度：": "Net Bag Total Length:",
    "网兜总重量：": "Net Bag Total Mass:",
    "气球倒置西瓜网兜参数化设计": "Sphere Inverted Melon-Net Design",
    "③ 副气囊": "3. Ballonet",
    "④ 载荷·设备": "4. Payload & Equip",
    "⑤ 拉点·绳组": "5. Bridles & Ropes",
    "⑥ 风场·系留": "6. Wind & Tether",
    "⑦ 校核明细": "7. Check Details",
    "④ 副气囊": "4. Ballonet",
    "⑤ 载荷·设备": "5. Payload & Equip",
    "⑥ 拉点·绳组": "6. Bridles & Ropes",
    "⑦ 风场·系留": "7. Wind & Tether",
    "⑧ 校核明细": "8. Check Details",
    # 重组后的专业页签与分组名称
    "① 外形·膜材": "① Hull & Film",
    "① 艇身·膜材": "① Hull & Film",
    "② 环境·浮力": "② Env & Lift",
    "③ 环境·浮力": "③ Env & Lift",
    "③ 副气囊·载荷": "③ Ballonet & Mass",
    "④ 副气囊·载荷": "④ Ballonet & Mass",
    "④ 风场·系留": "④ Wind & Tether",
    "⑤ 风场·系留": "⑤ Wind & Tether",
    "工作风·受力": "Work · Forces",
    "工作风·结构": "Work · Struct",
    "生存风校核": "Survival Wind",
    "地面锚泊": "Ground Mooring",
    "头锥锚泊": "Nose Mooring",
    "囊体几何外形": "Hull Geometry",
    "艇身线型与几何": "Hull Profile & Geometry",
    "裁剪与缝制工艺": "Cutting & Seaming",
    "主囊蒙皮材料": "Envelope Film",
    "附加风帆配置": "Auxiliary Sail",
    "尾翼选型与结构配平": "Tail Sizing & Trim",
    "气动特性与静稳定性": "Aerodynamics & Stability",
    "作业场地与气象环境": "Site & Atmosphere",
    "举升气体与热平衡": "Lifting Gas & Thermal",
    "气体逸出与滞空周期": "Leakage & Endurance",
    "静浮力逐项核算（kgf）": "Static Lift Breakdown (kgf)",
    "充盈度状态校核": "Fill Fraction Status",
    "副气囊容积与压力高度": "Ballonet & Pressure Alt",
    "副气囊隔膜几何与重量": "Ballonet Diaphragm",
    "副气囊换气与鼓风机选型": "Ballonet Breathing & Blower",
    "有效载荷与配重": "Payload & Ballast",
    "机载设备清单": "Airborne Equipment",
    "拉点与吊索绳组": "Patches & Bridle Ropes",
    "系留缆绳与VIV修正": "Tether Cable & VIV",
    "设计风场与阵风廓线": "Wind & Gust Profile",
    "气动阻力模型": "Aerodynamic Drag Model",
    "安全系数与超压准则": "Safety Factors & Overpressure",
    "吊索几何与载荷分配": "Bridle Geometry & Split",
    "地面锚泊工况": "Ground Mooring Case",
    "设计风场与动压": "Design Wind & Dynamic Press.",
    "水平阻力与气动升力": "Drag & Aero Lift",
    "系留缆绳拉力": "Tether Tension",
    "系留姿态与悬链线": "Attitude & Catenary",
    "囊体超压与膜材强度": "Overpressure & Envelope Stress",
    "吊索绳组与拉点校核（阵风峰值）": "Bridle & Patch Loads (Gust)",
    "生存风场与动压": "Survival Wind & Dynamic Press.",
    "大风压低姿态（缆长固定）": "Blow-Down Attitude (Fixed L)",
    "生存风缆绳拉力": "Survival Tether Tension",
    "生存风结构安全系数": "Survival Structural SF",
    "锚泊风场与净浮力（阵风峰值）": "Mooring Wind & Lift (Gust)",
    "锚泊绳系受力": "Mooring Line Forces",
    "锚泊拉点强度": "Mooring Patch Strength",
    "头锥迎风锚泊受力": "Nose-Cone Mooring Forces",
    "头锥拉点强度": "Nose Patch Strength",
}


def get_lang():
    return _LANG["code"]


def set_lang(code):
    _LANG["code"] = "en" if code == "en" else "zh"
    QSettings("CalculateApp", "WorkspaceLayout").setValue("language", _LANG["code"])


def load_saved_lang():
    saved = QSettings("CalculateApp", "WorkspaceLayout").value("language", "zh", type=str)
    _LANG["code"] = "en" if saved == "en" else "zh"
    return _LANG["code"]


def tr(zh_text, en_text=None):
    if _LANG["code"] == "en":
        if en_text is not None:
            return en_text
        return ZH_TO_EN.get(zh_text, zh_text)
    return zh_text


def _apply_widget_text(widget, text):
    if hasattr(widget, "text") and hasattr(widget, "setText"):
        cur = widget.text()
        orig = widget.property("_zh_text")
        if orig is None:
            widget.setProperty("_zh_text", cur)
            orig = cur
        if _LANG["code"] == "en":
            # 保留 SectionLabel 前缀 ▾ / ▸
            if isinstance(orig, str) and (orig.startswith("▾ ") or orig.startswith("▸ ")):
                prefix, body = orig[:2], orig[2:]
                widget.setText(prefix + ZH_TO_EN.get(body, body))
            else:
                widget.setText(ZH_TO_EN.get(orig, orig))
        else:
            widget.setText(orig)
    elif isinstance(widget, QGroupBox):
        cur = widget.title()
        orig = widget.property("_zh_title")
        if orig is None:
            widget.setProperty("_zh_title", cur)
            orig = cur
        widget.setTitle(ZH_TO_EN.get(orig, orig) if _LANG["code"] == "en" else orig)


def apply_language_to_tree(root_widget):
    """递归切换界面树中所有控件的显示语言（无损还原中文）。"""
    if root_widget is None:
        return
    for cls in (QPushButton, QCheckBox, QRadioButton, QLabel):
        for w in root_widget.findChildren(cls):
            _apply_widget_text(w, None)
    for gb in root_widget.findChildren(QGroupBox):
        _apply_widget_text(gb, None)
    for tw in root_widget.findChildren(QTabWidget):
        for idx in range(tw.count()):
            cur = tw.tabText(idx)
            orig_list = tw.property("_zh_tabs")
            if orig_list is None or len(orig_list) != tw.count():
                orig_list = [tw.tabText(i) for i in range(tw.count())]
                tw.setProperty("_zh_tabs", orig_list)
            orig = orig_list[idx]
            tw.setTabText(idx, ZH_TO_EN.get(orig, orig) if _LANG["code"] == "en" else orig)
