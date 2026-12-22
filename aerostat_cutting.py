"""缝制与开片智能化计算模块：基于原材料门幅、囊体几何与止口宽度，自动计算最优开片数、单片展开宽度、套裁利用率及备料卷长。"""
import math

# 常见偶数工程开片档位（优先对称、便于极点收口与拉点均布）
STANDARD_DIVIDE_CANDIDATES = (
    6, 8, 10, 12, 14, 16, 18, 20, 24, 28, 32, 36, 40, 44, 48, 56, 64, 72, 80, 96, 112, 128
)


def recommend_divide_by_roll_width(diameter_m, roll_width_m, sew_width_mm=40.0, trim_margin_m=0.02):
    """根据最大截面直径、原材料门幅与止口宽度，智能推荐满足门幅约束的最小合理偶数开片数。

    单片下料展开最大宽度 = π·D / N + 止口宽(m) + 裁边余量(m) <= 原材料门幅(m)。
    同时兼顾气动圆顺度（N >= 8，大直径下按经验下限避免过少瓣片产生明显多边形折角）。
    """
    d = max(float(diameter_m or 0.0), 0.0)
    w_roll = float(roll_width_m or 0.0)
    sew_m = max(float(sew_width_mm or 0.0), 0.0) * 0.001
    trim = max(float(trim_margin_m or 0.0), 0.0)
    if d <= 0.0 or w_roll <= sew_m + trim + 0.05:
        return None

    usable_w = w_roll - sew_m - trim
    n_min_roll = math.ceil((math.pi * d) / usable_w)
    # 工程圆顺度下限：至少 8 片；大囊体适当提高下限防止极区褶皱
    n_min_round = 8 if d < 4.0 else (12 if d < 8.0 else 16)
    n_req = max(n_min_roll, n_min_round, 6)
    # 取大于等于 n_req 的最小偶数
    if n_req % 2 != 0:
        n_req += 1

    # 若接近标准工程档位（仅多 2 片以内），优先对齐标准偶数档位以方便对称布拉点；否则直接取 n_req 省料
    for cand in STANDARD_DIVIDE_CANDIDATES:
        if cand >= n_req:
            if cand - n_req <= 2:
                return cand
            return n_req
    return n_req


def calculate_cutting_plan(diameter_m, meridian_m, surface_area_m2, sew_area_m2, divide_n, sew_width_mm,
                           roll_width_m=None, trim_margin_m=0.02):
    """计算当前开片与门幅下的下料详情。

    返回 dict：
        net_gore_width_m: 单片净弧宽 (πD/N)
        blank_gore_width_m: 单片含止口与裁边余量的最大下料宽
        gore_length_m: 单片展开长度（子午线长）
        roll_width_m: 原材料门幅 (m)
        fits_roll: 是否放得进门幅
        width_usage: 单片宽占门幅比例 (0~1+)
        nesting_efficiency: 错位头尾套裁估算利用率 (0~1)
        material_buy_area_m2: 建议采购膜材总面积 (㎡)
        roll_length_m: 需采购的整卷长度 (m)
    """
    d = max(float(diameter_m or 0.0), 0.0)
    merid = max(float(meridian_m or 0.0), 0.0)
    n = max(int(round(float(divide_n or 1))), 1)
    sew_m = max(float(sew_width_mm or 0.0), 0.0) * 0.001
    trim = max(float(trim_margin_m or 0.0), 0.0)

    net_w = (math.pi * d) / n if d > 0 else 0.0
    blank_w = net_w + sew_m + trim
    net_total_area = max(float(surface_area_m2 or 0.0), 0.0) + max(float(sew_area_m2 or 0.0), 0.0)

    w_roll = float(roll_width_m) if (roll_width_m is not None and float(roll_width_m) > 0) else None
    if w_roll is None:
        return {
            "net_gore_width_m": net_w,
            "blank_gore_width_m": blank_w,
            "gore_length_m": merid,
            "roll_width_m": None,
            "fits_roll": True,
            "width_usage": None,
            "nesting_efficiency": None,
            "material_buy_area_m2": None,
            "roll_length_m": None,
        }

    fits = blank_w <= w_roll + 1e-6
    usage = blank_w / w_roll if w_roll > 0 else 0.0

    # 纺锤形瓣片面积 ≈ 0.64 * blank_w * merid；头尾错位套裁时，相邻两片错开半个周期，
    # 每增加一片仅额外占用约 0.56~0.68 倍 blank_w 的横向宽度（取决于门幅余量）。
    if fits and merid > 0 and blank_w > 0:
        # 一幅门幅内可并排错位嵌套的等效片数（连续近似后按卷长估算）
        # 单片实际面积:
        per_gore_area = net_total_area / n
        # 若门幅宽于 1.08 * blank_w，头尾倒置套裁每两片占宽约 1.18 * blank_w
        # 单卷内横向可排行数（按对计算或单排计算）
        pairs_across = max(int(w_roll // (1.18 * blank_w)), 0)
        if pairs_across >= 1:
            # 每 pair_across 对（2*pairs_across 片）占 1 个 merid 卷长
            strips_needed = math.ceil(n / (2 * pairs_across))
            roll_len = strips_needed * (merid + 0.03)
        else:
            # 一幅只能排 1 片宽，但前后头尾交错可节省约 28% 纵向长度
            single_across = max(int(w_roll // blank_w), 1)
            rows = math.ceil(n / single_across)
            roll_len = (merid + 0.03) * (1.0 + 0.72 * max(rows - 1, 0))
        buy_area = roll_len * w_roll
        nest_eff = min(net_total_area / max(buy_area, 1e-9), 0.96)
    else:
        roll_len = None
        buy_area = None
        nest_eff = None

    return {
        "net_gore_width_m": net_w,
        "blank_gore_width_m": blank_w,
        "gore_length_m": merid,
        "roll_width_m": w_roll,
        "fits_roll": fits,
        "width_usage": usage,
        "nesting_efficiency": nest_eff,
        "material_buy_area_m2": buy_area,
        "roll_length_m": roll_len,
    }


def generate_gore_pattern(profile_pts, divide_n, sew_width_mm=40.0, warp_strain=0.0, weft_strain=0.0):
    """生成回转体囊体 1:1 二维展平单瓣裁剪样板（含经纬向双轴弹性预缩补偿与止口宽）。

    参数：
        profile_pts: 回转体母线离散点 [(x_0, r_0), (x_1, r_1), ...]，单位 m，r >= 0
        divide_n: 开片数 N（瓣）
        sew_width_mm: 热合/缝制总止口宽（mm），均匀分摊到单瓣两侧各 sew_width_mm/2
        warp_strain: 经向（沿子午线长度方向）充压弹性伸长率（如 0.006 表示 0.6%），下料长度按 1/(1+ε_warp) 预缩
        weft_strain: 纬向（沿周向瓣宽方向）充压弹性伸长率（如 0.012 表示 1.2%），下料瓣宽按 1/(1+ε_weft) 预缩
    返回 dict：
        stations: [(s_cut, y_net_cut, y_cut), ...]（m）
        net_outline: 净缝合线闭合多边形 [(s, y), ...]（m）
        cut_outline: 含止口外裁剪线闭合多边形 [(s, y), ...]（m）
        meridian_inflated_m, meridian_cut_m, max_net_width_m, max_cut_width_m,
        net_area_m2, cut_area_m2, warp_strain, weft_strain, divide_n
    """
    pts = [(float(x), max(float(r), 0.0)) for x, r in (profile_pts or [])]
    if len(pts) < 2:
        raise ValueError("profile_pts 至少需要 2 个母线离散点")
    n = max(int(round(float(divide_n or 1))), 1)
    half_sew = max(float(sew_width_mm or 0.0), 0.0) * 0.0005
    eps_w = max(float(warp_strain or 0.0), -0.2)
    eps_f = max(float(weft_strain or 0.0), -0.2)
    scale_s = 1.0 / (1.0 + eps_w)
    scale_y = 1.0 / (1.0 + eps_f)

    s_inflated = [0.0]
    for i in range(1, len(pts)):
        dx = pts[i][0] - pts[i - 1][0]
        dr = pts[i][1] - pts[i - 1][1]
        s_inflated.append(s_inflated[-1] + math.hypot(dx, dr))

    stations = []
    for s_val, (_, r_val) in zip(s_inflated, pts):
        s_cut = s_val * scale_s
        y_net = (math.pi * r_val / n) * scale_y
        y_cut = y_net + half_sew
        stations.append((s_cut, y_net, y_cut))

    net_upper = [(s, y_net) for s, y_net, _ in stations]
    net_lower = [(s, -y_net) for s, y_net, _ in reversed(stations[1:-1])]
    cut_upper = [(s, y_cut) for s, _, y_cut in stations]
    cut_lower = [(s, -y_cut) for s, _, y_cut in reversed(stations[1:-1])]

    net_area = 0.0
    cut_area = 0.0
    for i in range(1, len(stations)):
        ds = stations[i][0] - stations[i - 1][0]
        net_area += ds * (stations[i - 1][1] + stations[i][1])
        cut_area += ds * (stations[i - 1][2] + stations[i][2])

    return {
        "stations": stations,
        "net_outline": net_upper + net_lower,
        "cut_outline": cut_upper + cut_lower,
        "meridian_inflated_m": s_inflated[-1],
        "meridian_cut_m": stations[-1][0],
        "max_net_width_m": 2.0 * max(y_net for _, y_net, _ in stations),
        "max_cut_width_m": 2.0 * max(y_cut for _, _, y_cut in stations),
        "net_area_m2": net_area,
        "cut_area_m2": cut_area,
        "warp_strain": eps_w,
        "weft_strain": eps_f,
        "divide_n": n,
    }
