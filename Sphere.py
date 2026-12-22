"""球形（旋转椭球）气球几何：体积、表面积、迎风面积、缝位面积与副气囊（底部隔膜气囊）几何。

椭球绕竖直轴旋转：竖直半轴 a = 直径/2 × 高径比，水平半轴 b = c = 直径/2。
副气囊为底部的空气囊：其体积 = 比例 × 总体积，面积取贴合囊壁的球冠面积。
"""
import math

PI = math.pi


def simpson(func, a, b, n=400):
    """复化辛普森积分（n 取偶数）。"""
    if n % 2:
        n += 1
    h = (b - a) / n
    total = func(a) + func(b)
    for i in range(1, n):
        total += (4 if i % 2 else 2) * func(a + i * h)
    return total * h / 3.0


def bisect_increasing(func, lo, hi, iterations=100):
    """求单调递增函数 func 的零点，要求 func(lo) <= 0 <= func(hi)。"""
    for _ in range(iterations):
        mid = 0.5 * (lo + hi)
        if func(mid) < 0:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


class Sphere:
    def __init__(self, diameter, ratio, divide, sewWidth):
        self.a = diameter / 2 * ratio
        self.b = diameter / 2
        self.c = diameter / 2
        self.divide = divide
        self.sewWidth = sewWidth
        self.ratio = ratio

    def Calculate_volume(self):
        return (4 / 3) * PI * self.a * self.b * self.c

    def Calculate_surface_area(self):
        # Knud Thomsen 公式 p = 1.6075，误差小于 1.061%
        p = 1.6075
        term1 = (self.a * self.b) ** p
        term2 = (self.a * self.c) ** p
        term3 = (self.b * self.c) ** p
        return 4 * PI * ((term1 + term2 + term3) / 3) ** (1 / p)

    def Calculate_windwardArea(self):
        return PI * self.a * self.b

    def meridian_length(self):
        """子午线（极到极）长度：椭圆半周长，Ramanujan 近似。"""
        a, b = self.a, self.b
        return PI * (3 * (a + b) - math.sqrt((3 * a + b) * (a + 3 * b))) / 2

    def Calculate_sewArea(self):
        return self.meridian_length() * self.divide * self.sewWidth * 0.001

    # ---- 副气囊 ----
    def _cap_volume(self, h):
        a, b = self.a, self.b
        return PI * b * b * h * h * (3 * a - h) / (3 * a * a)

    def _cap_height(self, volume):
        if volume <= 0:
            return 0.0
        return bisect_increasing(lambda h: self._cap_volume(h) - volume, 0.0, 2 * self.a)

    def _cap_lateral_area(self, h, steps=400):
        a, b = self.a, self.b

        def element(z):
            return 2 * PI * math.sqrt(max(b * b * (1 - z * z / (a * a)) + b ** 4 * z * z / a ** 4, 0.0))

        return simpson(element, -a, -a + h, steps)

    def _aux_cap(self, total_volume, ratio, steps=400):
        ratio = min(max(float(ratio), 0.0), 0.999)
        if ratio == 0:
            return 0.0, 0.0
        h = self._cap_height(ratio * total_volume)
        return self._cap_lateral_area(h, steps), h

    def Calculate_AuxiliaryAirbagHeight(self, sphereVolume, auxiliaryAirbagRatio):
        return self._aux_cap(sphereVolume, auxiliaryAirbagRatio)[1]

    def Calculate_AuxiliaryAirbagArea(self, sphereVolume, auxiliaryAirbagRatio):
        return self._aux_cap(sphereVolume, auxiliaryAirbagRatio)[0]

    def auxiliary_geometry(self, ratio, steps=400):
        """返回 (副气囊面积 m², 球冠高度 m)，副气囊体积 = ratio × 总体积。"""
        return self._aux_cap(self.Calculate_volume(), ratio, steps)

    def diaphragm_ballonet_spec(self, ratio, steps=400):
        """底部共壳拱形隔膜式副气囊（图 3 工程结构）精确几何参数。

        原理：副气囊底部直接共用主气囊下球壳，仅需单层弧形隔膜沿水平纬线（距球底 h_seam）
        与主球内壁热合。放空时隔膜向下翻转紧贴球底；满充时向上对称拱起，形成容积为
        2 × V_cap(h_seam) 的拱形空气室。
        """
        ratio = min(max(float(ratio), 0.0), 0.999)
        total_vol = self.Calculate_volume()
        vol_aux = ratio * total_vol
        if vol_aux <= 0.0:
            return {
                "layout": "diaphragm_dome", "volume_m3": 0.0,
                "seam_height_m": 0.0, "seam_radius_m": 0.0, "seam_perimeter_m": 0.0,
                "crown_height_m": 0.0, "diaphragm_area_m2": 0.0, "cap_height_m": 0.0,
            }
        # 对称翻折条件：2 * V_cap(h_seam) = V_aux（若 ratio > 0.5 则接缝上限为赤道 h_seam <= a）
        h_seam = self._cap_height(min(0.5 * vol_aux, 0.5 * total_vol))
        z_seam = -self.a + h_seam
        r_seam = self.b * math.sqrt(max(1.0 - (z_seam / max(self.a, 1e-9)) ** 2, 0.0))
        h_crown = min(2.0 * h_seam, 2.0 * self.a)
        diaph_area = self._cap_lateral_area(h_seam, steps)
        return {
            "layout": "diaphragm_dome",
            "volume_m3": vol_aux,
            "seam_height_m": h_seam,
            "seam_radius_m": r_seam,
            "seam_perimeter_m": 2.0 * PI * r_seam,
            "crown_height_m": h_crown,
            "diaphragm_area_m2": diaph_area,
            "cap_height_m": self._cap_height(vol_aux),
        }

    def net_bag_spec(self, gores=None, mesh_side_m=0.8, axial_knots=None,
                     rope_unit_weight_kg_m=0.0, rope_diameter_mm=0.0,
                     top_ring_ratio=0.10, min_cover_ratio=2.0 / 3.0):
        """气球倒置西瓜承力网兜参数化几何、绳长与重量计算。

        结构原理：
        - 顶环套于球体顶部（半径 r_top = top_ring_ratio * b），网线沿球面呈左右螺旋交错菱形网格向下包覆；
        - 环向结数量 = 网兜开片数量 N_c（默认与球体开片数一致），相邻两层结在经度上交错半格形成菱形；
        - 每条菱形网格边长固定为 mesh_side_m（默认 0.8 m），在纬度半径 r(s) 处环向半节距 w = pi * r / N_c，
          沿子午线方向的层步进弧长 ds = sqrt(max(L^2 - w^2, (0.28 L)^2))；
        - 纵向结数量 N_r 需使包覆高度（及子午线弧长）严格大于球体 2/3 尺寸（> 66.7%）；
        - 输出网兜总绳长（含网格斜边、打结耗绳余量与顶环围绳）及总重量。
        """
        n_c = max(int(round(gores if gores is not None else self.divide)), 6)
        side = max(float(mesh_side_m or 0.8), 0.1)
        a, b = float(self.a), float(self.b)
        height_total = 2.0 * a

        # 构建高分辨率子午线查找表：theta in [0, pi]（0 = 球顶 z=+a，pi = 球底 z=-a）
        n_tbl = 600
        s_tbl = [0.0] * (n_tbl + 1)
        z_tbl = [0.0] * (n_tbl + 1)
        r_tbl = [0.0] * (n_tbl + 1)
        prev_r = 0.0
        prev_z = a
        z_tbl[0] = a
        r_tbl[0] = 0.0
        for i in range(1, n_tbl + 1):
            th = PI * i / n_tbl
            ri = b * math.sin(th)
            zi = a * math.cos(th)
            s_tbl[i] = s_tbl[i - 1] + math.hypot(ri - prev_r, zi - prev_z)
            r_tbl[i] = ri
            z_tbl[i] = zi
            prev_r, prev_z = ri, zi
        meridian_total = s_tbl[-1]

        def _lookup_by_s(s_val):
            s_clamped = min(max(s_val, 0.0), meridian_total)
            lo, hi = 0, n_tbl
            while lo < hi:
                mid = (lo + hi) // 2
                if s_tbl[mid] < s_clamped:
                    lo = mid + 1
                else:
                    hi = mid
            idx = lo
            if idx == 0:
                return z_tbl[0], r_tbl[0]
            ds0 = max(s_tbl[idx] - s_tbl[idx - 1], 1e-12)
            frac = (s_clamped - s_tbl[idx - 1]) / ds0
            return (z_tbl[idx - 1] + frac * (z_tbl[idx] - z_tbl[idx - 1]),
                    r_tbl[idx - 1] + frac * (r_tbl[idx] - r_tbl[idx - 1]))

        # 顶环开口位置（r_top = top_ring_ratio * b，位于球顶北半球）
        r_top = b * min(max(float(top_ring_ratio), 0.04), 0.25)
        th_top = math.asin(min(r_top / max(b, 1e-9), 0.99))
        s0 = s_tbl[int(round(th_top / PI * n_tbl))]

        # 沿子午线逐层放样菱形网格，直到达到球底或超过目标包覆
        layer_s = [s0]
        equator_tight = False
        while layer_s[-1] < meridian_total * 0.96:
            _, r_cur = _lookup_by_s(layer_s[-1])
            w_half = PI * r_cur / n_c
            if w_half >= 0.95 * side:
                equator_tight = True
            ds = math.sqrt(max(side * side - w_half * w_half, (0.28 * side) ** 2))
            next_s = layer_s[-1] + ds
            if next_s > meridian_total * 0.97:
                break
            layer_s.append(next_s)

        # 找到同时满足 竖向包覆高度 > 2/3*H 且 子午线弧长 > 2/3*S_meridian 的最小纵向结数量
        min_axial_knots = len(layer_s)
        for idx, sv in enumerate(layer_s):
            zv, _ = _lookup_by_s(sv)
            h_cov = (a - zv) / max(height_total, 1e-9)
            s_cov = sv / max(meridian_total, 1e-9)
            if h_cov > min_cover_ratio + 1e-6 and s_cov > min_cover_ratio + 1e-6:
                min_axial_knots = idx + 1
                break
        min_axial_knots = max(min_axial_knots, 3)

        if axial_knots is not None and int(axial_knots) >= 2:
            n_r = int(axial_knots)
        else:
            n_r = min_axial_knots

        # 计算实际 n_r 层对应的包覆高度与弧长（若用户指定更大层数则按最大可用层数截断计算包覆）
        eff_idx = min(n_r - 1, len(layer_s) - 1)
        s_end = layer_s[eff_idx]
        z_end, r_end = _lookup_by_s(s_end)
        cover_height_m = a - z_end
        cover_height_ratio = cover_height_m / max(height_total, 1e-9)
        cover_arc_ratio = s_end / max(meridian_total, 1e-9)
        cover_ok = (cover_height_ratio > min_cover_ratio) and (cover_arc_ratio > min_cover_ratio)

        # 节点数、斜边数、打结余量与总绳长
        total_knots = n_c * n_r
        total_edges = 2 * n_c * max(n_r - 1, 0)
        d_mm = max(float(rope_diameter_mm or 0.0), 0.0)
        # 每个结耗绳约 6 倍绳径（未填绳径时按网格边长 8% 计打结损耗）
        knot_allowance_m = (6.0 * d_mm / 1000.0) if d_mm > 0.0 else (0.08 * side)
        mesh_length_m = total_edges * side + total_knots * knot_allowance_m
        top_ring_length_m = 2.0 * PI * r_top
        total_length_m = mesh_length_m + top_ring_length_m

        u_wt = max(float(rope_unit_weight_kg_m or 0.0), 0.0)
        total_weight_kg = total_length_m * u_wt

        return {
            "gores": n_c,
            "ring_knots": n_c,
            "mesh_side_m": side,
            "axial_knots": n_r,
            "min_axial_knots": min_axial_knots,
            "total_knots": total_knots,
            "total_edges": total_edges,
            "top_ring_radius_m": r_top,
            "bottom_radius_m": r_end,
            "cover_height_m": cover_height_m,
            "cover_height_ratio": cover_height_ratio,
            "cover_arc_ratio": cover_arc_ratio,
            "cover_ok": cover_ok,
            "equator_tight": equator_tight,
            "mesh_length_m": mesh_length_m,
            "top_ring_length_m": top_ring_length_m,
            "total_length_m": total_length_m,
            "rope_unit_weight_kg_m": u_wt,
            "total_weight_kg": total_weight_kg,
        }

