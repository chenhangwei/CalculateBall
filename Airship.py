"""流线形飞艇几何：支持两段半椭球、TCOM 系留泪滴型、NPL 经典低阻型、GNVR 工业组合型。

副气囊为艇身底部通长的空气囊：体积 = 比例 × 艇身总体积，面积取贴合囊壁的球冠面积（数值积分）。
"""
import math

from Sphere import PI, bisect_increasing, simpson

HULL_PROFILE_OPTIONS = [
    "两段半椭球（通用·系留/飞行）",
    "TCOM 系留泪滴型（适合系留飞艇）",
    "NPL 经典低阻型（适合飞行飞艇）",
    "GNVR 工业组合型（适合大载重系留/运输）",
]


def _match_profile(profile):
    p = str(profile or "")
    if "TCOM" in p:
        return "TCOM 系留泪滴型（适合系留飞艇）"
    if "NPL" in p:
        return "NPL 经典低阻型（适合飞行飞艇）"
    if "GNVR" in p:
        return "GNVR 工业组合型（适合大载重系留/运输）"
    return HULL_PROFILE_OPTIONS[0]


class Airship:
    def __init__(self, length, ratio, center, divide, sewWidth, profile="两段半椭球（通用·系留/飞行）"):
        self.ratio = ratio
        self.center = center
        self.length = length
        self.width = length * ratio
        self.b = self.width / 2
        self.a1 = self.length * center
        self.a2 = self.length * (1 - center)
        self.divide = divide
        self.sewWidth = sewWidth
        self.profile = _match_profile(profile)

    def radius_at(self, x):
        """相对最大截面 x ∈ [-a1, a2] 处的艇身回转半径 r(x)。"""
        if x <= -self.a1 or x >= self.a2 or self.b <= 0:
            return 0.0
        if x < 0:
            u = -x / max(self.a1, 1e-9)
            if "GNVR" in self.profile:
                # 前 75% 为椭圆鼻体，后 25% 为圆柱段
                if u <= 0.25:
                    return self.b
                ue = (u - 0.25) / 0.75
                return self.b * math.sqrt(max(1.0 - ue * ue, 0.0))
            return self.b * math.sqrt(max(1.0 - u * u, 0.0))
        u = x / max(self.a2, 1e-9)
        if "TCOM" in self.profile:
            return self.b * (max(1.0 - u * u, 0.0) ** 0.38)
        if "NPL" in self.profile:
            return self.b * max(1.0 - u * u, 0.0)
        if "GNVR" in self.profile:
            if u <= 0.25:
                return self.b
            up = (u - 0.25) / 0.75
            return self.b * max(1.0 - up * up, 0.0)
        return self.b * math.sqrt(max(1.0 - u * u, 0.0))

    def profile_points(self, n=161):
        """返回 [(x_rel_max, r), ...]，用于高精度绘图与 1:1 DXF 导出。"""
        return [(-self.a1 + self.length * i / (n - 1), self.radius_at(-self.a1 + self.length * i / (n - 1)))
                for i in range(n)]

    def calculate_volume(self):
        if "两段半椭球" in self.profile:
            return (2.0 / 3.0) * PI * self.b ** 2 * (self.a1 + self.a2)
        return simpson(lambda x: PI * self.radius_at(x) ** 2, -self.a1, self.a2, 240)

    def buoyancy_center(self):
        """精确体积形心（浮心）距鼻端距离 x_CB（m）。"""
        if "两段半椭球" in self.profile:
            return self.a1 + 0.375 * (self.a2 - self.a1)
        vol = self.calculate_volume()
        if vol <= 1e-12:
            return 0.45 * self.length
        moment = simpson(lambda x: PI * (x + self.a1) * (self.radius_at(x) ** 2), -self.a1, self.a2, 240)
        return moment / vol

    def prismatic_coeff(self):
        """棱柱系数 C_P = V / (π·b²·L)。"""
        denom = PI * self.b ** 2 * self.length
        return self.calculate_volume() / denom if denom > 0 else 0.0

    @staticmethod
    def _spheroid_surface_area(a, b):
        """旋转椭球（绕 a 轴）整体表面积。"""
        if b <= 0 or a <= 0:
            return 0.0
        if abs(a - b) < 1e-6:
            return 4 * PI * b ** 2
        if a > b:
            e = math.sqrt(1 - b * b / (a * a))
            return 2 * PI * b * b * (1 + a / (b * e) * math.asin(e))
        e = math.sqrt(1 - a * a / (b * b))
        return 2 * PI * b * b + PI * (a * a / e) * math.log((1 + e) / (1 - e))

    def ellipsoid_surface_area1(self):
        return self._spheroid_surface_area(self.a1, self.b)

    def ellipsoid_surface_area2(self):
        return self._spheroid_surface_area(self.a2, self.b)

    def calculate_surface_area(self):
        if "两段半椭球" in self.profile:
            return self.ellipsoid_surface_area1() / 2 + self.ellipsoid_surface_area2() / 2
        eps = max(self.length * 1e-4, 1e-5)

        def elem(x):
            r = self.radius_at(x)
            dr = (self.radius_at(min(self.a2, x + eps)) - self.radius_at(max(-self.a1, x - eps))) / (
                min(self.a2, x + eps) - max(-self.a1, x - eps)
            )
            return 2.0 * PI * r * math.sqrt(1.0 + dr * dr)

        return simpson(elem, -self.a1 + eps, self.a2 - eps, 240)

    @staticmethod
    def _quarter_perimeter(a, b):
        h = ((a - b) ** 2) / ((a + b) ** 2)
        return PI * (a + b) * (1 + (3 * h) / (10 + math.sqrt(4 - 3 * h))) / 4

    def meridian_length(self):
        """鼻尖到尾尖的子午线长度。"""
        if "两段半椭球" in self.profile:
            return self._quarter_perimeter(self.a1, self.b) + self._quarter_perimeter(self.a2, self.b)
        eps = max(self.length * 1e-4, 1e-5)

        def elem(x):
            dr = (self.radius_at(min(self.a2, x + eps)) - self.radius_at(max(-self.a1, x - eps))) / (
                min(self.a2, x + eps) - max(-self.a1, x - eps)
            )
            return math.sqrt(1.0 + dr * dr)

        return simpson(elem, -self.a1 + eps, self.a2 - eps, 240)

    def calculate_sewArea(self):
        return self.meridian_length() * self.divide * self.sewWidth * 0.001

    # ---- 副气囊 ----
    def _cap_volume(self, h):
        if "两段半椭球" in self.profile:
            return 0.5 * PI * self.length * h * h * (3 * self.b - h) / (3 * self.b)
        if h <= 0.0:
            return 0.0
        if h >= 2.0 * self.b:
            return self.calculate_volume()
        z_cut = -self.b + h  # 水平切面相对中心轴高度（底端为 -b）

        def section_area(x):
            r = self.radius_at(x)
            if r <= 1e-12:
                return 0.0
            hx = z_cut + r
            if hx <= 0.0:
                return 0.0
            if hx >= 2.0 * r:
                return PI * r * r
            cos_t = max(-1.0, min(1.0, (r - hx) / r))
            theta = math.acos(cos_t)
            return r * r * (theta - math.sin(theta) * cos_t)

        return simpson(section_area, -self.a1, self.a2, 200)

    def _cap_height(self, volume):
        if volume <= 0:
            return 0.0
        return bisect_increasing(lambda h: self._cap_volume(h) - volume, 0.0, 2 * self.b)

    def _profile_cap_area(self, h, steps=240):
        """通用回转体（TCOM/NPL/GNVR）表面上低于水平面 z = -b + h 的贴壁面积数值积分。"""
        if h <= 0.0:
            return 0.0
        if h >= 2.0 * self.b:
            return self.calculate_surface_area()
        z_cut = -self.b + h
        eps = max(self.length * 1e-4, 1e-5)

        def element(x):
            r = self.radius_at(x)
            if r <= 1e-12:
                return 0.0
            hx = z_cut + r
            if hx <= 0.0:
                return 0.0
            if hx >= 2.0 * r:
                half_angle = PI
            else:
                half_angle = math.acos(max(-1.0, min(1.0, (r - hx) / r)))
            x1, x2 = max(-self.a1, x - eps), min(self.a2, x + eps)
            dr = (self.radius_at(x2) - self.radius_at(x1)) / max(x2 - x1, 1e-12)
            return 2.0 * r * half_angle * math.sqrt(1.0 + dr * dr)

        return simpson(element, -self.a1 + eps, self.a2 - eps, min(steps, 400))

    @staticmethod
    def _half_spheroid_cap_area(a, b, h, steps=2000):
        """半椭球（x ≥ 0）表面上高度不超过截面 z = -(b-h) 的部分的面积。"""
        z0 = b - h

        def element(theta):
            rho = b * math.sin(theta)
            if rho <= 1e-12:
                return 0.0
            ratio = z0 / rho
            if ratio >= 1:
                half_angle = 0.0
            elif ratio <= -1:
                half_angle = PI
            else:
                half_angle = math.acos(ratio)
            return rho * math.sqrt(b * b * math.cos(theta) ** 2 + a * a * math.sin(theta) ** 2) * 2 * half_angle

        return simpson(element, 0.0, PI / 2, steps)

    def _aux(self, ratio, steps=2000):
        ratio = min(max(float(ratio), 0.0), 0.999)
        if ratio == 0:
            return 0.0, 0.0
        h = self._cap_height(ratio * self.calculate_volume())
        if "两段半椭球" in self.profile:
            area = (self._half_spheroid_cap_area(self.a1, self.b, h, steps)
                    + self._half_spheroid_cap_area(self.a2, self.b, h, steps))
        else:
            area = self._profile_cap_area(h, steps=max(120, min(steps, 320)))
        return area, h

    def calculate_AuxiliaryAirbagHeight(self, auxiliaryAirbagRatio):
        return self._aux(auxiliaryAirbagRatio)[1]

    def calculate_AuxiliaryArea(self, auxiliaryAirbagRatio):
        return self._aux(auxiliaryAirbagRatio)[0]

    def auxiliary_geometry(self, ratio, steps=2000):
        """返回 (副气囊面积 m², 球冠高度 m)，副气囊体积 = ratio × 艇身总体积。"""
        return self._aux(ratio, steps)

    def ballonet_layout_spec(self, ratio, layout="single", fore_share=0.45, unit_lift_kg_m3=1.02, steps=200):
        """飞艇副气囊工程布置分析：支持底部共壳单副气囊（single）与前后双副气囊（dual）。

        - single（底部共壳拱形单副气囊）：布置于艇身浮心下方，底部共用主囊下腹蒙皮，
          仅需单层拱形隔膜与一套风机/阀门，结构最轻，无主动俯仰配平能力。
        - dual（前后双副气囊）：在浮心前后分设前副气囊（中心约 0.30L）与后副气囊（中心约 0.68L），
          通过前/后差动充排气转移空气体积 ΔV 产生主动俯仰配平力矩 M_trim = Δρ·g·ΔV·(x_a - x_f)，
          双隔室使隔膜总面积相对单囊约增加 15%。
        """
        ratio = min(max(float(ratio), 0.0), 0.999)
        is_dual = (layout == "dual") or ("双" in str(layout))
        total_vol = self.calculate_volume()
        vol_aux = ratio * total_vol
        if vol_aux <= 0.0:
            return {
                "layout": "dual" if is_dual else "single",
                "volume_m3": 0.0, "diaphragm_area_m2": 0.0,
                "seam_height_m": 0.0, "crown_height_m": 0.0, "cap_height_m": 0.0,
                "fore_vol_m3": 0.0, "aft_vol_m3": 0.0,
                "fore_x_ratio": 0.30, "aft_x_ratio": 0.68,
                "lever_arm_m": 0.0, "max_transfer_vol_m3": 0.0, "trim_moment_knm": 0.0,
                "area_factor": 1.15 if is_dual else 1.0,
            }
        # 对称翻折共壳隔膜：2 * V_cap(h_seam) = V_aux
        h_seam = self._cap_height(min(0.5 * vol_aux, 0.5 * total_vol))
        h_crown = min(2.0 * h_seam, 1.85 * self.b)
        base_area, h_cap = self._aux(ratio, steps=steps)
        if "两段半椭球" in self.profile:
            single_diaph = (self._half_spheroid_cap_area(self.a1, self.b, h_seam, min(steps, 400))
                            + self._half_spheroid_cap_area(self.a2, self.b, h_seam, min(steps, 400)))
        else:
            single_diaph = self._profile_cap_area(h_seam, steps=max(120, min(steps, 260)))

        if is_dual:
            f = min(max(float(fore_share), 0.25), 0.75)
            # 贴壁双隔室相对于单隔室的面积放大系数（经验 1.12~1.18，按几何相似律加权）
            geom_ratio = (f ** (2.0 / 3.0) + (1.0 - f) ** (2.0 / 3.0))
            area_factor = 1.0 + 0.58 * (geom_ratio - 1.0)  # f=0.45 时约 1.15
            fore_vol = vol_aux * f
            aft_vol = vol_aux * (1.0 - f)
            fore_x, aft_x = 0.30, 0.68
            lever_m = (aft_x - fore_x) * self.length
            max_dv = min(fore_vol, aft_vol)
            trim_knm = max(float(unit_lift_kg_m3), 0.0) * 9.80665 / 1000.0 * max_dv * lever_m
            return {
                "layout": "dual",
                "volume_m3": vol_aux,
                "diaphragm_area_m2": single_diaph * area_factor,
                "cap_area_m2": base_area * area_factor,
                "seam_height_m": h_seam,
                "crown_height_m": h_crown,
                "cap_height_m": h_cap,
                "fore_vol_m3": fore_vol,
                "aft_vol_m3": aft_vol,
                "fore_x_ratio": fore_x,
                "aft_x_ratio": aft_x,
                "lever_arm_m": lever_m,
                "max_transfer_vol_m3": max_dv,
                "trim_moment_knm": trim_knm,
                "area_factor": area_factor,
            }
        return {
            "layout": "single",
            "volume_m3": vol_aux,
            "diaphragm_area_m2": single_diaph,
            "cap_area_m2": base_area,
            "seam_height_m": h_seam,
            "crown_height_m": h_crown,
            "cap_height_m": h_cap,
            "fore_vol_m3": vol_aux,
            "aft_vol_m3": 0.0,
            "fore_x_ratio": self.buoyancy_center() / max(self.length, 1e-9),
            "aft_x_ratio": 0.0,
            "lever_arm_m": 0.0,
            "max_transfer_vol_m3": 0.0,
            "trim_moment_knm": 0.0,
            "area_factor": 1.0,
        }
