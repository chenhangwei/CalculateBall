"""中英文双语切换模块：支持运行时无损切换简体中文 / English，并持久化用户语言偏好。"""
import re
from PyQt5.QtCore import QAbstractTableModel, QSettings, Qt
from PyQt5.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDockWidget, QGroupBox,
    QLabel, QPushButton, QRadioButton, QTabWidget,
)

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
    "设计步骤": "Design Steps",
    "校核与分析": "Checks & Analysis",
    "校核矩阵": "Check Matrix",
    "① 任务需求": "1. Mission",
    "❓ 使用说明": "❓ Help",
    "先填任务需求，再按左侧步骤补充设计参数。": "Fill in the mission first, then work through the steps on the left.",
    "按任务智能初选尺寸": "Size from Mission",
    "球体直径": "Balloon Diameter",
    "飞艇长度": "Airship Length",
    "径长比": "D/L Ratio",
    "目标高度": "Target Height",
    "客户负载": "Payload",
    "滞空天数": "Days Aloft",
    "工作风速": "Work Wind Speed",
    "生存风速": "Survival Wind Speed",
    "锚泊风速": "Mooring Wind Speed",
    "地貌类别": "Terrain",
    "场地海拔": "Site Altitude",
    "场地温度": "Site Temperature",
    "昼夜温差": "Day-Night Range",
    "举升气体": "Lifting Gas",
    "② 外形·膜材": "2. Hull & Film",
    "② 艇身·膜材": "2. Hull & Film",
    "③ 尾翼·气动": "3. Tail & Aero",
    "④ 环境·浮力": "4. Env & Lift",
    "⑤ 副气囊": "5. Ballonet",
    "⑥ 载荷·设备": "6. Payload & Equip",
    "⑦ 拉点·绳组": "7. Bridles & Ropes",
    "⑧ 风场·系留": "8. Wind & Tether",
    "⑨ 校核明细": "9. Check Details",
    "⑩ 校核明细": "10. Check Details",
    "⑧ 地面系统": "8. Ground System",
    "⑨ 地面系统": "9. Ground System",
    "阵风动态响应": "Gust Dynamics",
    "系留绞车": "Winch",
    "系留点配重": "Tether Anchor",
    "系留供电缆": "Power Tether",
    "➕ 加入对比": "➕ Add to Compare",
    "⚖ 方案对比": "⚖ Compare",
    "待机动画": "Standby Animation",
    "定位到对应输入项": "Go to Input",
    "校核项": "Check",
    "工作风": "Work Wind",
    "生存风": "Survival",
    "锚泊": "Mooring",
    "升空与缆绳姿态": "Lift-off & Tether",
    "俯仰配平": "Pitch Trim",
    "偏航静稳定": "Yaw Stability",
    "主系留缆强度": "Main Tether",
    "绳组强度": "Bridle Ropes",
    "拉点强度": "Patches",
    "膜材强度": "Envelope Film",
    "运行超压": "Overpressure",
    "艇身抗起皱": "Hull Wrinkling",
    "气体与副气囊": "Gas & Ballonet",
    "最大允许风速": "Max Allowable Wind",
    "法规高度要求": "Height Regulation",
    "其他事项": "Other",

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
    "③ 环境·浮力": "3. Env & Lift",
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

    # ── 100% 全界面补全映射 ──
    # 窗口与工具栏分类标签
    "浮空器设计软件": "Aerostat Design Suite",
    "机型": "Type",
    "数据": "Data",
    "渲染模式": "Render",
    "设计分析": "Design",
    "项目文件": "Project",
    "面板布局": "Panels",
    "相机视角": "Camera",
    "显示图层": "Layers",
    "浮窗与音效": "HUD & Audio",
    "▾ 展开工具": "▾ More Tools",
    "▴ 收起工具": "▴ Hide Tools",
    "📥 数据输入": "📥 Data Inputs",
    "🔊 音效": "🔊 Audio",
    "🔇 静音": "🔇 Muted",
    "等待中...": "Standby...",
    "输入设计参数后自动生成三维浮空器工程视图": "Enter design parameters to generate the 3D aerostat engineering viewport",
    "📊 实时结论与关键指标": "📊 Live Conclusions & KPIs",
    "🎨 主题设置": "🎨 Theme Settings",
    "💡 提示：选择“自动切换”并勾选下方选项，系统将根据当前时间自动选择合适的主题。": "💡 Tip: Choose 'Auto' and check the box below to switch Light/Dark theme automatically by time.",

    # QCheckBox
    "包含图表（外形、风廓线、浮力瀑布图、受力姿态、锚泊受力）": "Include charts (Profile, Wind, Lift Budget, Attitude, Mooring)",
    "包含附录（全部输入与结果参数清单、假设与符号）": "Include appendix (Full I/O parameter tables, assumptions & symbols)",
    "包含风速敏感性分析": "Include wind speed sensitivity analysis",
    "各档自动匹配最轻合格缆绳": "Auto-match lightest qualified cable per step",
    "启用按时间自动切换（白天6:00-18:00，晚上18:00-6:00）": "Enable auto theme by time (Day 6:00-18:00, Night 18:00-6:00)",
    "导出完成后自动打开文件": "Open file automatically after export",

    # QGroupBox
    "⑥ 设计示意图": "⑥ Design Diagrams",
    "关于软件的说明": "About This Software",
    "报告信息": "Report Metadata",
    "报告内容": "Report Contents",
    "操作": "Actions",
    "管材数据库": "Tube Database",
    "管材查询": "Tube Query",
    "缆绳数据库": "Cable Database",
    "缆绳查询": "Cable Query",
    "膜材数据库": "Film Database",
    "膜材查询": "Film Query",
    "设计结论与关键指标": "Design Conclusions & KPIs",
    "选择数据源（使用该计算页当前的输入与结果）": "Data Source (use current inputs & results of selected page)",
    "风力数据库": "Wind Database",
    "风力等级、风速、风压查询": "Beaufort Wind Scale, Speed & Pressure Query",

    # QTabWidget
    "受力与姿态": "Loads & Attitude",
    "外形示意": "Hull Profile",
    "尾翼与稳定性": "Tail & Stability",
    "氦气与副气囊体积": "Helium & Ballonet",
    "浮力与重量": "Lift & Mass",
    "选型曲线": "Sizing Curves",
    "锚泊受力示意": "Mooring Loads",
    "风廓线与风级": "Wind Profile & Scale",

    # QRadioButton
    "兜帆": "Kite Sail",
    "无帆": "No Sail",
    "系留气球": "Tethered Balloon",
    "翼帆": "Wing Sail",
    "飞艇": "Airship",

    # QPushButton
    "▶ 计算选型曲线": "▶ Run Sizing Sweep",
    "✨ 智能协同选型推荐…": "✨ AI Sizing Recommendation…",
    "一键切换 X 型尾翼": "Switch to X-Tail",
    "保存数据": "Save Data",
    "全部展开": "Expand All",
    "全部折叠": "Collapse All",
    "删除": "Delete",
    "刷新预览": "Refresh Preview",
    "增加": "Add",
    "导出 1:1 CAD 图纸 (DXF)": "Export 1:1 CAD Drawing (DXF)",
    "导出 PPT 报告…": "Export PPTX Report…",
    "导出 Word 报告…": "Export DOCX Report…",
    "应用到气球工作风速": "Apply to Balloon Work Wind",
    "应用到气球缆绳克重": "Apply to Balloon Cable Mass",
    "应用到气球膜材克重": "Apply to Balloon Film Mass",
    "应用到飞艇工作风速": "Apply to Airship Work Wind",
    "应用到飞艇缆绳克重": "Apply to Airship Cable Mass",
    "应用到飞艇膜材克重": "Apply to Airship Film Mass",
    "打开数据": "Open Data",
    "打开网站": "Open Website",
    "探索多尺寸选型包络": "Explore Sizing Envelope",
    "更新": "Update",
    "查询": "Query",
    "点击查询": "Search",
    "点击计算": "Calculate",
    "直接打印": "Print",
    "选...": "Pick...",

    # TableModel 表头
    "产家": "Manufacturer",
    "克重(Kg/㎡)": "Unit Mass (kg/m²)",
    "剥离负荷-径(N/5cm)": "Peel Warp (N/5cm)",
    "剥离负荷-纬(N/5cm)": "Peel Weft (N/5cm)",
    "压强(Kg/㎡)": "Pressure (kg/m²)",
    "厚度(mm)": "Thickness (mm)",
    "名称": "Name",
    "抗拉强度-纬(N/5cm)": "Tensile Weft (N/5cm)",
    "抗拉强度-经(N/5cm)": "Tensile Warp (N/5cm)",
    "撕裂强度-径(N)": "Tear Warp (N)",
    "撕裂强度-纬(N)": "Tear Weft (N)",
    "断裂伸长率-径（%)": "Elong. Warp (%)",
    "断裂伸长率-纬（%)": "Elong. Weft (%)",
    "材质": "Material",
    "破断力(kgf)": "Breaking Force (kgf)",
    "等级": "Level",
    "管材壁厚": "Wall Thk (mm)",
    "管材材质": "Tube Material",
    "管材规格(mm)": "Tube OD (mm)",
    "米重(Kg/m)": "Unit Mass (kg/m)",
    "缆绳材质": "Cable Material",
    "缆绳直径(mm)": "Cable Dia (mm)",
    "编号": "ID",
    "透氦率（L/㎡*24h*atm）": "He Perm. (L/m²·24h·atm)",
    "速度(m/s)": "Speed (m/s)",

    # QComboBox 选项
    "10 m 参考风速（风级表）": "10 m Ref Wind (Beaufort)",
    "A类（海面/海岛/沙漠）": "Cat A (Sea / Island / Desert)",
    "B类（田野/乡村/丛林）": "Cat B (Open Field / Rural)",
    "C类（密集建筑群城市）": "Cat C (Urban Dense Buildings)",
    "D类（密集高层城市）": "Cat D (High-Rise City Center)",
    "GNVR 工业组合型（适合大载重系留/运输）": "GNVR Industrial (Heavy Lift / Tethered)",
    "NPL 经典低阻型（适合飞行飞艇）": "NPL Classic Low-Drag (Powered Airship)",
    "TCOM 系留泪滴型（适合系留飞艇）": "TCOM Teardrop (Tethered Aerostat)",
    "两段半椭球（通用·系留/飞行）": "Dual Semi-Ellipsoid (General Purpose)",
    "PVC复合布": "PVC Composite Fabric",
    "PVC夹网布": "PVC Laminated Mesh",
    "PVC薄膜": "PVC Film",
    "TPU复合布": "TPU Composite Fabric",
    "TPU夹网布": "TPU Laminated Mesh",
    "TPU薄膜": "TPU Film",
    "Vectran-12股": "Vectran 12-Strand",
    "X 型 (×)": "X-Tail (×)",
    "十字型 (+)": "Cruciform (+)",
    "倒 Y 型 (3片120°)": "Inverted-Y (3×120°)",
    "不修正（风速不随高度变化）": "No Correction (Constant Wind)",
    "全部合成纤维绳（不含钢丝绳）": "All Synthetic Ropes (Excl. Steel)",
    "全部缆绳（不限材质）": "All Cables (Any Material)",
    "其他": "Other",
    "冰雪高原 (0.70)": "Snow / Ice Plateau (0.70)",
    "常规陆地/草地 (0.20)": "Standard Land / Grass (0.20)",
    "沙漠/戈壁 (0.35)": "Desert / Gobi (0.35)",
    "海洋/水面 (0.06)": "Ocean / Water (0.06)",
    "前后双副气囊（主动俯仰配平）": "Dual Fore/Aft Ballonets (Active Trim)",
    "单副气囊（底部共壳隔膜）": "Single Ballonet (Bottom Diaphragm)",
    "前部配重（计入总重）": "Nose Ballast (Added Mass)",
    "设备前移配平（不加死重）": "Forward Equip. Trim (Zero Dead Mass)",
    "理想抵消（不计入总重）": "Ideal Cancel (Zero Mass)",
    "双编迪尼玛(带护套)": "Double-Braid Dyneema (Jacketed)",
    "导流罩/扰流条（0.55×）": "Fairing / Strakes (0.55×)",
    "无修正（静缆 1.0×）": "No Correction (Static 1.0×)",
    "裸缆涡激振动 VIV（1.35×）": "Bare Cable VIV (1.35×)",
    "尼龙": "Nylon",
    "平纹尼": "Plain Nylon",
    "斜纹尼": "Twill Nylon",
    "牛津布": "Oxford Cloth",
    "网格布": "Mesh Fabric",
    "降落伞布": "Parachute Fabric",
    "高强涤纶": "High-Tenacity Polyester",
    "迪尼玛": "Dyneema",
    "芳纶-Technora": "Aramid-Technora",
    "钢丝绳-合成纤维芯": "Steel Wire (Synthetic Core)",
    "钢丝绳-天然纤维芯": "Steel Wire (Fiber Core)",
    "钢丝绳-钢芯": "Steel Wire (Steel Core)",
    "柏拉图": "Plato",
    "新建项目": "New Project",
    "手动输入过热度": "Manual Superheat Input",
    "自动热平衡（浅灰PU α=0.35 τ=0.03）": "Auto Thermal (Light Grey PU α=0.35 τ=0.03)",
    "自动热平衡（深色膜 α=0.60）": "Auto Thermal (Dark Film α=0.60)",
    "自动热平衡（白色Tedlar α=0.22 τ=0.08）": "Auto Thermal (White Tedlar α=0.22 τ=0.08)",
    "自动热平衡（银色镀铝 α=0.16）": "Auto Thermal (Silver Aluminized α=0.16)",
    "框架式（骨架+蒙皮）": "Framed (Tube + Skin)",
    "气囊式（充氦气）": "Inflatable (Helium-Filled)",
    "气囊式（充空气）": "Inflatable (Air-Filled)",
    "氢气": "Hydrogen",
    "氦气": "Helium",
    "热空气": "Hot Air",
    "目标高度设计风速": "Target Altitude Design Wind",
    "自定义 t/c": "Custom t/c",
    "自定义风廓线表": "Custom Wind Profile Table",

    # QLabel 字段与单位（全面补全）
    "%/天": "%/day",
    "m³/(㎡·天)": "m³/(m²·day)",
    "40L气瓶满瓶压力：": "40L Cylinder Pressure:",
    "V 形夹角（两边之间）：": "V-Angle (Between Sides):",
    "└ 直径：": "└ Diameter:",
    "└ 额定拉力：": "└ Rated Tension:",
    "吊索与拉点汇总": "Bridle & Patch Summary",
    "地面锚泊拉点与主支绳组": "Ground Mooring Patches & Lines",
    "头锥系留与锚泊绳组": "Nose-Cone Tether & Mooring Lines",
    "系留拉点与吊索支绳组": "Tether Patches & Bridle Lines",
    "首次预充氦气与40L气瓶": "Initial He Fill & 40L Cylinders",
    "个": "pcs",
    "套": "set",
    "天": "days",
    "根": "pcs",
    "片": "pcs",
    "级": "Lv",
    "结": "knots",
    "中心定位：": "Center Pos:",
    "主系留缆安全系数·工作：": "Main Tether SF (Work):",
    "主系留缆安全系数·生存：": "Main Tether SF (Survival):",
    "优良": "Good",
    "合格": "Pass",
    "建议": "Tip",
    "说明": "Note",
    "体积基准风阻系数 CD,V：": "Volumetric Drag Coeff CD,V:",
    "充气接口：": "Inflation Valve:",
    "充气时气温：": "Inflation Temp:",
    "充盈度:": "Fill Fraction:",
    "充装温度：": "Fill Temp:",
    "克重：": "Unit Mass:",
    "兜帆材质:": "Kite Sail Film:",
    "兜帆气动升力:": "Kite Sail Lift:",
    "兜帆质量:": "Kite Sail Mass:",
    "兜帆面积:": "Kite Sail Area:",
    "兜帆面积比例:": "Kite Sail Ratio:",
    "内部超压:": "Overpressure:",
    "净浮力（扣缆绳）：": "Net Lift (Excl. Cable):",
    "初始充气体积：": "Initial Fill Vol:",
    "初选推荐直径：": "Recommended Dia:",
    "初选推荐长度：": "Recommended Length:",
    "前缘后掠角 Λ：": "LE Sweep Angle Λ:",
    "前配重位置 (x/L)：": "Fore Ballast Pos (x/L):",
    "剥离负荷（纬）：": "Peel Weft:",
    "剥离负荷（经）：": "Peel Warp:",
    "副气囊体积：": "Ballonet Volume:",
    "副气囊余量：": "Ballonet Margin:",
    "副气囊质量（约）：": "Ballonet Mass (Est.):",
    "副气囊质量：": "Ballonet Mass:",
    "副气囊面积（约）：": "Ballonet Area (Est.):",
    "副气囊面积：": "Ballonet Area:",
    "升力系数 CL:": "Lift Coeff CL:",
    "升力线斜率 CLα：": "Lift Slope CLα:",
    "升降换气量：": "Climb/Desc Air Vol:",
    "升降速度：": "Climb/Desc Rate:",
    "单片平均弦长：": "Fin Mean Chord:",
    "单片翼展：": "Fin Span:",
    "单瓶40L有效产出：": "Effective Yield / 40L Cyl:",
    "压力高度（离地）：": "Pressure Alt (AGL):",
    "厚度：": "Thickness:",
    "受力绳 / 最不利风向：": "Loaded Lines / Worst Dir:",
    "变压器：": "Transformer:",
    "合理范围：": "Valid Range:",
    "地表反射率（反照）：": "Ground Albedo:",
    "地面满充净浮力：": "Ground Full Net Lift:",
    "场地单位浮力：": "Site Unit Lift:",
    "场地总浮升力：": "Site Gross Lift:",
    "场地海拔:": "Site Altitude:",
    "壁厚：": "Wall Thickness:",
    "夜间副气囊最大空气量：": "Max Night Ballonet Air:",
    "头锥拉力（水平风载）：": "Nose Load (Horiz Wind):",
    "头锥拉点单点载荷：": "Nose Patch Load/Pt:",
    "头锥拉点安全系数：": "Nose Patch SF:",
    "头锥拉点：": "Nose Patches:",
    "头锥拉绳：": "Nose Line:",
    "头锥：": "Nose Cone:",
    "安全阀：": "Relief Valve:",
    "实际初始充盈度：": "Actual Initial Fill:",
    "实际采用的风阻系数：": "Effective Drag CD:",
    "审核：": "Reviewed By:",
    "客户负载:": "Payload:",
    "尾翼/Munk 力矩比：": "Tail / Munk Moment Ratio:",
    "尾翼估算质量（参考）:": "Est. Fin Mass (Ref):",
    "尾翼几何体积：": "Fin Volume:",
    "尾翼展弦比 AR：": "Fin Aspect Ratio AR:",
    "尾翼布置优化提示": "Tail Layout Optimization Tip",
    "尾翼总平面面积：": "Total Fin Planform Area:",
    "尾翼总表面积:": "Total Fin Wetted Area:",
    "尾翼根梢比 λ：": "Fin Taper Ratio λ:",
    "尾翼浮力 / 配重 / 净增重：": "Fin Lift / Ballast / Net:",
    "尾翼片数：": "Fin Count:",
    "尾翼相对厚度 t/c：": "Fin Thickness t/c:",
    "尾翼结构与充气：": "Fin Structure & Gas:",
    "尾翼翼型：": "Fin Airfoil:",
    "尾翼阻力系数:": "Fin Drag Coeff:",
    "尾翼雷诺数 / 单片CLα：": "Fin Re / Panel CLα:",
    "峰值风阻：": "Peak Wind Drag:",
    "工作风廓线：": "Work Wind Profile:",
    "工作风结论：": "Work Wind Verdict:",
    "帆型:": "Sail Type:",
    "底部最小离地角：": "Min Ground Clearance:",
    "允许漂移半径：": "Allowed Drift Radius:",
    "载荷允许俯仰角 ±：": "Payload Pitch Limit ±:",
    "生存风最低高度：": "Min Height in Survival Wind:",
    "偏离判据（工作与生存）": "Excursion Limits",
    "建议充盈度：": "Recommended Fill:",
    "开片数量：": "Gore Count:",
    "当前为十字型(+)尾翼；若关注地面净空或下缆绳避让，可切换为 X 型(×) 尾翼（单翼弯矩降低约 29%）。": "Cruciform (+) tail active; switch to X-tail (×) for better ground/tether clearance (~29% lower bending moment).",
    "当前方案各项校核均衡良好": "All design checks are well balanced",
    "径长比:": "D/L Ratio:",
    "总水平力（锚点）：": "Total Horiz Force (Anchor):",
    "总逃逸体积：": "Total Leakage Vol:",
    "所需超压：": "Required Overpressure:",
    "扫描范围（当前直径倍数）：": "Sweep Range (× Current Dia):",
    "扫描范围（当前长度倍数）：": "Sweep Range (× Current Len):",
    "批准：": "Approved By:",
    "抗拉强度（纬）：": "Tensile Weft:",
    "抗拉强度（经）：": "Tensile Warp:",
    "报告标题：": "Report Title:",
    "报告编号：": "Report No.:",
    "拉力传感器：": "Load Cell:",
    "平均换气流量（参考）：": "Mean Air Exchange (ref.):",
    "缆绳断裂伸长率：": "Cable Break Elongation:",
    "主缆设计使用年限：": "Tether Service Life:",
    "主缆张力疲劳寿命：": "Tether Tension Fatigue Life:",
    "横摆—偏航动稳定：": "Sway-Yaw Stability:",
    "实测 10 m 平均风速：": "Measured Wind at 10 m:",
    "实测锚点平均拉力：": "Measured Anchor Tension:",
    "实测锚点离地角：": "Measured Anchor Angle:",
    "对比结果：": "Comparison:",
    "空气相对湿度：": "Relative Humidity:",
    "雨雪天气使用范围：": "Wet-weather Use:",
    "未选择": "Not selected",
    "不在雨雪天气使用": "Dry weather only",
    "仅地面停放": "Moored only",
    "升空与停放": "Aloft and moored",
    "附着水膜厚度：": "Water Film:",
    "清雪前最大积雪：": "Max Snow Before Clearing:",
    "积雪密度：": "Snow Density:",
    "覆冰厚度：": "Ice Thickness:",
    "雨雪冰校核：": "Rain/Snow/Ice Check:",
    "允许积雪厚度：": "Allowable Snow Depth:",
    "单个排气阀有效通径：": "Valve Bore (each):",
    "排气阀数量：": "Valve Count:",
    "排气阀能力：": "Valve Capacity:",
    "风机停机可承受：": "Margin, Fan Off:",
    "排气阀卡死可承受：": "Margin, Valves Stuck:",
    "织物纱线密度：": "Yarn Density:",
    "要求容许的裂口长度：": "Required Slit Tolerance:",
    "临界裂口长度：": "Critical Slit Length:",
    "快速放气装置：": "Rapid Deflation Device:",
    "未配备 / 未确认": "None / unconfirmed",
    "已配备": "Fitted",
    "控制箱：": "Control Box:",
    "搭载平台：": "Payload Mount:",
    "撕裂强度（纬）：": "Tear Weft:",
    "撕裂强度（经）：": "Tear Warp:",
    "支绳组勾选项重量：": "Checked Bridles Mass:",
    "断裂伸长率（纬）：": "Elongation Weft:",
    "断裂伸长率（经）：": "Elongation Warp:",
    "旋转连接器：": "Swivel Joint:",
    "晴空太阳辐照度：": "Clear-Sky Solar Irrad.:",
    "最不利锚泊主绳拉力：": "Worst Mooring Tension:",
    "未充满容积：": "Unfilled Volume:",
    "未输入（外形·膜材）": "Not Entered (Hull & Film)",
    "未输入（风场·系留）": "Not Entered (Wind & Tether)",
    "未输入（拉点·绳组）": "Not Entered (Bridles & Ropes)",
    "未设拉点（拉点·绳组）": "No Patches (Bridles & Ropes)",
    "末期充盈度（反推初始）：": "End Fill (Back-Calc Init):",
    "本体阻力面积 CD·A：": "Hull Drag Area CD·A:",
    "本体风阻：": "Hull Wind Drag:",
    "材质：": "Material:",
    "根弦 / 梢弦 / MAC：": "Root / Tip / MAC:",
    "框架骨架管材：": "Frame Tube Material:",
    "椭球球冠高度：": "Ellipsoid Cap Height:",
    "止口宽度：": "Seam Overlap:",
    "止口面积：": "Seam Area:",
    "气动升力（向上）：": "Aero Lift (Upward):",
    "气动升力：": "Aero Lift:",
    "气温影响（相对标准温）：": "Temp Effect (vs ISA):",
    "气球体积：": "Balloon Volume:",
    "气球直径：": "Balloon Diameter:",
    "气球表面积：": "Balloon Surface Area:",
    "氦气逃逸率：": "He Leakage Rate:",
    "氦气逸出：": "He Leakage:",
    "水平漂移距离：": "Horizontal Drift:",
    "浮空器处风压：": "Wind Press. at Hull:",
    "浮空器处风速：": "Wind Speed at Hull:",
    "浮空器高度：": "Aerostat Altitude:",
    "海拔损耗：": "Altitude Loss:",
    "滞空天数：": "Endurance Days:",
    "滞空末期充盈度（地面）：": "End-of-Mission Fill (Gnd):",
    "滞空末期毛浮力：": "End-of-Mission Gross Lift:",
    "滞空末期目标高度充盈度：": "End-of-Mission Fill (Alt):",
    "热平衡微风风速：": "Thermal Breeze Speed:",
    "热平衡（超温/过冷）：": "Thermal Balance (ΔT):",
    "版本：": "Version:",
    "特征面积比 S/V^(2/3)：": "Area Ratio S/V^(2/3):",
    "球体直径:": "Sphere Dia:",
    "球体高度：": "Sphere Height:",
    "球冠高度：": "Cap Height:",
    "生产厂家：": "Manufacturer:",
    "生存工况要求安全系数：": "Survival Required SF:",
    "生存风廓线：": "Survival Wind Profile:",
    "生存风结论：": "Survival Wind Verdict:",
    "电源板：": "Power Board:",
    "目标高度:": "Target Height:",
    "目标高度副气囊空气量：": "Ballonet Air at Alt:",
    "目标高度平均气温：": "Mean Temp at Alt:",
    "目标高度毛浮力（初期）：": "Initial Gross Lift at Alt:",
    "目标高度氦气充盈度：": "He Fill Fraction at Alt:",
    "目标高度阵风系数：": "Gust Factor at Alt:",
    "目标高度风压：": "Wind Pressure at Alt:",
    "目标高度风速：": "Wind Speed at Alt:",
    "破断力：": "Breaking Force:",
    "碳纤维杆米重:": "CFRP Rod Mass/m:",
    "碳纤维杆质量:": "CFRP Rod Mass:",
    "碳纤维杆长度:": "CFRP Rod Length:",
    "米重：": "Unit Mass:",
    "系留拉点位置 (x/L)：": "Tether Patch Pos (x/L):",
    "缆绳汇交点深度 (z/D)：": "Confluence Depth (z/D):",
    "系留拉点单点载荷：": "Tether Patch Load/Pt:",
    "系留拉点安全系数：": "Tether Patch SF:",
    "系留拉点：": "Tether Patches:",
    "系留支绳1：": "Bridle Line 1:",
    "系留支绳2：": "Bridle Line 2:",
    "系留支绳3：": "Bridle Line 3:",
    "系留绳组最小安全系数：": "Min Bridle Group SF:",
    "纯度衰减：": "Purity Loss:",
    "纵向配平方式：": "Pitch Trim Mode:",
    "缆绳大类：": "Cable Category:",
    "缆绳强度折减：": "Cable Strength Factor:",
    "缆绳悬空长度：": "Suspended Cable Len:",
    "缆绳米重:": "Cable Mass/m:",
    "缆绳要求安全系数：": "Cable Required SF:",
    "缆绳质量：": "Cable Mass:",
    "缆绳顶端夹角：": "Top Cable Angle:",
    "缆绳顶端拉力：": "Top Cable Tension:",
    "缆绳风阻系数：": "Cable Drag Coeff:",
    "缆绳风阻：": "Cable Wind Drag:",
    "编制单位：": "Organization:",
    "编制：": "Prepared By:",
    "网兜：": "Net Bag:",
    "翼展/艇径比 (b_f/D)：": "Fin Span / Dia (b_f/D):",
    "翼帆材质:": "Wing Sail Film:",
    "翼帆气动升力:": "Wing Sail Lift:",
    "翼帆质量:": "Wing Sail Mass:",
    "翼帆面积:": "Wing Sail Area:",
    "翼帆面积比例:": "Wing Sail Ratio:",
    "膜应力：": "Membrane Stress:",
    "膜材/拉点要求安全系数：": "Film / Patch Req. SF:",
    "膜材克重:": "Film Mass/m²:",
    "膜材安全系数：": "Film Safety Factor:",
    "膜材质量：": "Envelope Film Mass:",
    "自由大气湍流强度：": "Free-Air Turbulence:",
    "补气风机：": "Ballonet Blower:",
    "表面等效粗糙度：": "Surface Roughness:",
    "观察窗：": "Inspection Window:",
    "规格：": "Spec:",
    "计算高度处风速：": "Wind Speed at Calc H:",
    "诱导阻力因子 K：": "Induced Drag Factor K:",
    "超压系数 k：": "Overpressure Factor k:",
    "载荷不均系数：": "Load Unevenness Factor:",
    "透氦率：": "He Permeability:",
    "采用特征面积比：": "Effective Area Ratio:",
    "采用的升力线斜率：": "Effective Lift Slope:",
    "采用的尾翼阻力系数：": "Effective Fin Drag CD:",
    "锚泊主绳：": "Main Mooring Line:",
    "锚泊拉点单点载荷：": "Mooring Patch Load/Pt:",
    "锚泊拉点安全系数：": "Mooring Patch SF:",
    "锚泊拉点：": "Mooring Patches:",
    "锚泊支绳1：": "Mooring Line 1:",
    "锚泊支绳2：": "Mooring Line 2:",
    "锚泊支绳3：": "Mooring Line 3:",
    "锚泊结论：": "Mooring Verdict:",
    "锚泊绳对地夹角：": "Mooring Ground Angle:",
    "锚泊计算高度（头锥）：": "Mooring Calc H (Nose):",
    "锚泊计算高度：": "Mooring Calc Height:",
    "锚泊风速（离地 10 m）：": "Mooring Wind (10 m):",
    "锚点悬链角：": "Anchor Catenary Angle:",
    "锚点拉力：": "Anchor Tension:",
    "防逃逸阀：": "Check Valve:",
    "阵风峰值拉力：": "Gust Peak Tension:",
    "阵风峰值风压：": "Gust Peak Pressure:",
    "阵风系数：": "Gust Factor:",
    "阻力系数 CD:": "Drag Coeff CD:",
    "附件勾选项重量：": "Checked Equip. Mass:",
    "附件阻力增量 ΔCD：": "Appendage Drag ΔCD:",
    "静净浮力（未计缆）：": "Static Net Lift (No Cable):",
    "静稳定性评定：": "Static Stability Rating:",
    "项目名称 *：": "Project Name *:",
    "项目描述 *：": "Project Desc *:",
    "风      压：": "Wind Pressure:",
    "风      速：": "Wind Speed:",
    "风力名称：": "Wind Name:",
    "风力等级：": "Beaufort Level:",
    "风速仪：": "Anemometer:",
    "风速输入方式：": "Wind Input Mode:",
    "飞艇体积：": "Airship Volume:",
    "飞艇直径：": "Airship Diameter:",
    "飞艇表面积：": "Airship Surface Area:",
    "飞艇长度:": "Airship Length:",
    "飞艇长度：": "Airship Length:",
    "首次充气损耗余量：": "Initial Fill Loss Margin:",
    "首次需40L氦气瓶：": "Initial 40L He Cylinders:",
    "首次预充气量：": "Initial Pre-Fill Volume:",
    "高温膨胀排气：": "High-Temp Venting:",
    "高空风切变率：": "Wind Shear Exponent:",

    # 3D 膜材材质标签
    "白色 Tedlar/PU": "White Tedlar/PU",
    "浅灰 PU 复合膜": "Light Grey PU",
    "银色镀铝高反膜": "Silver Aluminized",
    "深色高吸热膜": "Dark High-Absorb",
    "标准白色复合膜": "Standard White Film",
    "🌐 Language / 语言设置": "🌐 Language",
    "未充满容积：": "Underfilled Volume:",
    "充装温度：": "Fill Temperature:",
    "氦气逸出：": "Helium Leakage:",
    "纯度衰减：": "Purity Decay:",
}

EN_TO_ZH = {v: k for k, v in ZH_TO_EN.items()}

# 管材下拉项前缀动态翻译（保留精确规格与米重）
_TUBE_PREFIX_MAP = (
    ("不锈钢304 ", "Stainless 304 "),
    ("玻璃纤维管(FRP) ", "FRP Tube "),
    ("铝合金6061-T6 ", "Al 6061-T6 "),
    ("铝合金7075-T6 ", "Al 7075-T6 "),
)

_DYNAMIC_PHRASES = (
    ("最大允许 10m 风速", "Max 10m wind"),
    ("综合健康度", "Health"),
    ("可通过“多尺寸选型”进一步探索最经济尺寸。", "Use Sizing Sweep to explore optimal dimensions."),
    ("离地10 m ", "10m AGL "),
    ("）；目标高度 ", "); Target H "),
    ("（", " ("),
    ("）", ")"),
    ("级)", " Bft)"),
    ("合格 (注意：", "Pass (Note: "),
    ("待完善：", "Pending: "),
    ("未校核系留绳组强度", "Tether rope strength not checked"),
    ("未校核系留拉点强度", "Tether patch strength not checked"),
    ("结论待完善", "Conclusion pending"),
    ("存在不合格项", "Checks failed"),
    ("锚泊工况不合格", "Mooring check failed"),
    ("膜材安全系数不足", "Film safety factor too low"),
    ("未校核缆绳强度；未校核膜材强度", "Cable & film strength not checked"),
    ("未校核缆绳强度", "Cable strength not checked"),
    ("未校核膜材强度", "Film strength not checked"),
    ("未输入头锥拉绳/头锥拉点破断力，未校核强度", "Nose line/patch breaking force not entered"),
    ("未输入锚泊绳/锚泊拉点破断力，未校核强度", "Mooring line/patch breaking force not entered"),
    ("锚泊风下风阻", "Mooring wind drag"),
    ("超过 净浮力×cot45°，球体被压向地面，竖向由地面支承，迎风锚泊绳承担全部水平风阻；应设地面防磨垫；", "exceeds net lift×cot45°; hull pressed to ground, windward line takes full drag (use ground pad); "),
    ("球体膜材", "Hull Film"),
    ("艇体膜材", "Hull Film"),
    ("尾翼(气囊式)", "Fins (Inflatable)"),
    ("尾翼(框架式)", "Fins (Framed)"),
    ("尾翼(理想抵)", "Fins (Ideal)"),
    ("尾翼 (气囊式)", "Fins (Inflatable)"),
    ("尾翼 (框架式)", "Fins (Framed)"),
    ("纵向配平配重", "Trim Ballast"),
    ("附件设备", "Equipment"),
    ("绳组/拉点", "Bridles/Patches"),
    ("副气囊", "Ballonet"),
    ("净余浮力", "Net Lift"),
    ("版本：", "Version: "),
    (" 档)", " steps)"),
    ("；", "; "),
    ("，", ", "),
    ("。", "."),
)


def to_zh(text):
    """将英文显示文本反向还原为规范中文键（用于物理查表与数据库查询）。"""
    if not isinstance(text, str):
        return text
    if text in EN_TO_ZH:
        return EN_TO_ZH[text]
    for zh_p, en_p in _TUBE_PREFIX_MAP:
        if text.startswith(en_p):
            return zh_p + text[len(en_p):]
    return text


def tr_dynamic(text):
    """支持静态词典 + 管材规格 + 运行时拼接结论的完整英文化翻译。"""
    if not isinstance(text, str) or _LANG["code"] != "en":
        return text
    if text in ZH_TO_EN:
        return ZH_TO_EN[text]
    stripped = text.strip()
    if stripped and stripped in ZH_TO_EN:
        lead = text[:len(text) - len(text.lstrip())]
        trail = text[len(text.rstrip()):]
        return lead + ZH_TO_EN[stripped] + trail
    if text.startswith("▾ ") or text.startswith("▸ "):
        prefix, body = text[:2], text[2:]
        return prefix + tr_dynamic(body)
    for zh_p, en_p in _TUBE_PREFIX_MAP:
        if text.startswith(zh_p):
            return en_p + text[len(zh_p):]
    out = text
    for zh_s, en_s in _DYNAMIC_PHRASES:
        if zh_s in out:
            out = out.replace(zh_s, en_s)
    return out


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
        return tr_dynamic(zh_text)
    return zh_text


def _apply_widget_text(widget, text):
    if hasattr(widget, "text") and hasattr(widget, "setText"):
        cur = widget.text()
        orig = widget.property("_zh_text")
        if orig is None or (cur != orig and re.search(r"[\u4e00-\u9fff]", cur)):
            widget.setProperty("_zh_text", cur)
            orig = cur
        if _LANG["code"] == "en":
            widget.setText(tr_dynamic(orig))
        else:
            widget.setText(orig)
    elif isinstance(widget, QGroupBox):
        cur = widget.title()
        orig = widget.property("_zh_title")
        if orig is None:
            widget.setProperty("_zh_title", cur)
            orig = cur
        widget.setTitle(tr_dynamic(orig) if _LANG["code"] == "en" else orig)


def apply_language_to_tree(root_widget):
    """递归切换界面树中所有控件的显示语言（无损还原中文）。"""
    if root_widget is None:
        return
    # 窗口标题
    wt = root_widget.windowTitle()
    orig_wt = root_widget.property("_zh_win_title")
    if orig_wt is None and wt:
        root_widget.setProperty("_zh_win_title", wt)
        orig_wt = wt
    if orig_wt:
        root_widget.setWindowTitle(tr_dynamic(orig_wt) if _LANG["code"] == "en" else orig_wt)

    for cls in (QPushButton, QCheckBox, QRadioButton, QLabel):
        for w in root_widget.findChildren(cls):
            # 保持“简体中文”单选框本身始终显示母语名称
            if isinstance(w, QRadioButton) and w.objectName() == "radioButton_lang_zh":
                continue
            _apply_widget_text(w, None)
    for gb in root_widget.findChildren(QGroupBox):
        _apply_widget_text(gb, None)
    for dk in root_widget.findChildren(QDockWidget):
        cur = dk.windowTitle()
        orig = dk.property("_zh_dock_title")
        if orig is None:
            dk.setProperty("_zh_dock_title", cur)
            orig = cur
        dk.setWindowTitle(tr_dynamic(orig) if _LANG["code"] == "en" else orig)
    for tw in root_widget.findChildren(QTabWidget):
        orig_list = tw.property("_zh_tabs")
        if orig_list is None or len(orig_list) != tw.count():
            orig_list = [tw.tabText(i) for i in range(tw.count())]
            tw.setProperty("_zh_tabs", orig_list)
        for idx in range(tw.count()):
            orig = orig_list[idx]
            tw.setTabText(idx, tr_dynamic(orig) if _LANG["code"] == "en" else orig)
    for cb in root_widget.findChildren(QComboBox):
        orig_items = cb.property("_zh_items")
        if orig_items is None or len(orig_items) != cb.count():
            orig_items = [cb.itemText(i) for i in range(cb.count())]
            cb.setProperty("_zh_items", orig_items)
        was_blocked = cb.blockSignals(True)
        try:
            for idx, orig in enumerate(orig_items):
                cb.setItemText(idx, tr_dynamic(orig) if _LANG["code"] == "en" else orig)
        finally:
            cb.blockSignals(was_blocked)
    for tv in root_widget.findChildren(QAbstractItemView):
        m = tv.model()
        if isinstance(m, QAbstractTableModel) and m.columnCount() > 0:
            m.headerDataChanged.emit(Qt.Horizontal, 0, m.columnCount() - 1)
