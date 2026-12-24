"""进阶动力学筛查（与界面无关）：弹性缆绳的阵风冲击、飞艇横摆—偏航动稳定、球体横向摆动、缆绳张力疲劳。

单位：质量 kg，力 N，长度 m，速度 m/s。均为简化模型，用于发现风险，不能代替多体动力学分析与试验。
"""
import cmath
import math

AXIAL_DAMPING = 0.02            # 缆绳轴向阻尼比（工程假设）
GUST_PEAK_FACTOR = 2.5          # 峰值与标准差之比，同 GB 50009 峰值因子
FATIGUE_SLOPE = 4.09            # API RP 2SK 六股钢丝绳张力疲劳曲线斜率
FATIGUE_SAFETY = 3.0            # 疲劳计算寿命 ÷ 设计使用年限的最小倍数
MIN_LATERAL_DAMPING = 0.05      # 横摆—偏航模态阻尼比低于此值提示（工程假设）


# ---------------------------------------------------------------- 弹性缆绳
def elastic_gust_response(mass, chord, lift, cda, cla, rho, mean_speed, gust_factor, stiffness_n):
    """质点 + 只受拉弹性缆的平面运动，风速先跌落后冲高（一个正弦周期），扫描周期取最不利。

    stiffness_n 为缆绳轴向刚度 EA（N）。返回 {"factor" 动态峰值÷准静态峰值, "slack" 是否松弛,
    "touchdown" 是否被压到地面, "axial_period_s"}。
    """
    if min(lift, chord, mass, mean_speed, stiffness_n) <= 0:
        return None
    gust_speed = mean_speed * math.sqrt(max(gust_factor, 1.0))

    def aero(speed, vx, vz):
        ux, uz = speed - vx, -vz
        q_rate = 0.5 * rho * math.hypot(ux, uz)
        return q_rate * cda * ux, q_rate * cda * uz + 0.5 * rho * ux * abs(ux) * cla

    drag0, up0 = aero(mean_speed, 0.0, 0.0)
    tension0 = math.hypot(drag0, lift + up0)
    # 准静态基准取风速跌落、平均、冲高三点的较大者：气动力向下时低风速反而拉力大
    static_peak = tension0
    for speed in (gust_speed, max(2.0 * mean_speed - gust_speed, 0.0)):
        drag, up = aero(speed, 0.0, 0.0)
        static_peak = max(static_peak, math.hypot(drag, lift + up))
    free_length = chord / (1.0 + tension0 / stiffness_n)
    k = stiffness_n / free_length
    omega = math.sqrt(k / mass)
    c = 2.0 * AXIAL_DAMPING * mass * omega
    swing = 2.0 * math.pi * math.sqrt(mass * chord / tension0)
    worst, slack, touchdown = 0.0, False, False
    for duration in (3.0, 8.0, 0.5 * swing, swing):
        duration = min(max(duration, 1.0), 90.0)
        x, z = chord * drag0 / tension0, chord * (lift + up0) / tension0
        vx = vz = t = 0.0
        step = min(0.15 / omega, duration / 60.0, 0.05)
        end = duration + 0.75 * swing
        while t < end:
            speed = mean_speed
            if t < duration:
                speed -= (gust_speed - mean_speed) * math.sin(2.0 * math.pi * t / duration)
            fx, fz = aero(speed, vx, vz)
            r = math.hypot(x, z)
            tension = 0.0
            if r > free_length:
                tension = max(k * (r - free_length) + c * (x * vx + z * vz) / r, 0.0)
            else:
                slack = True
            vx += step * (fx - tension * x / r) / mass
            vz += step * (lift + fz - tension * z / r) / mass
            x += step * vx
            z += step * vz
            if z <= 0.0:
                touchdown = True   # 被压到地面，之后的张力没有意义
                break
            worst = max(worst, tension)
            t += step
    return {"factor": worst / static_peak, "slack": slack, "touchdown": touchdown,
            "axial_period_s": 2.0 * math.pi / omega}


# ---------------------------------------------------------------- 横摆—偏航
def ellipsoid_yaw_inertia_factor(fineness):
    """长椭球绕横轴转动的附加惯量系数 k′（Lamb）。"""
    e2 = 1.0 - 1.0 / max(fineness, 1.05) ** 2
    e = math.sqrt(e2)
    log = math.log((1.0 + e) / (1.0 - e))
    alpha = 2.0 * (1.0 - e2) / e ** 3 * (0.5 * log - e)
    beta = 1.0 / e2 - (1.0 - e2) / (2.0 * e ** 3) * log
    return e2 ** 2 * (beta - alpha) / ((2.0 - e2) * (2.0 * e2 - (2.0 - e2) * (beta - alpha)))


def quartic_roots(coefficients):
    """四次多项式 a4·s⁴+…+a0 的根（Durand–Kerner）。"""
    lead = coefficients[0]
    monic = [c / lead for c in coefficients]
    scale = max(abs(monic[i]) ** (1.0 / i) for i in range(1, 5)) or 1.0
    roots = [scale * cmath.exp(1j * (2.0 * math.pi * i / 4 + 0.4)) for i in range(4)]
    for _ in range(300):
        change = 0.0
        for i in range(4):
            value = 0j
            for c in monic:
                value = value * roots[i] + c
            denominator = 1.0 + 0j
            for j in range(4):
                if j != i:
                    denominator *= roots[i] - roots[j]
            if denominator == 0:
                roots[i] += scale * 1e-6
                continue
            delta = value / denominator
            roots[i] -= delta
            change = max(change, abs(delta))
        if change < 1e-12 * scale:
            break
    return roots


def lateral_modes(speed, q, mass, inertia, fin_area, hull_area, lever, munk_moment, forward, tension, pull_forward,
                  chord):
    """系留飞艇横摆—偏航线性化动稳定（侧向位移 y、航向 ψ 两自由度）。

    fin_area / hull_area：尾翼、艇身侧力斜率面积 m²/rad；lever：尾翼气动中心到重心距离；munk_moment：失稳力矩斜率 m³；
    forward：系留点在重心前方的距离；tension：缆绳顶端拉力；pull_forward：其水平分量。mass、inertia 含气体与附加质量。
    返回 {"stable", "damping_ratio" 最小阻尼比, "period_s" 该模态周期（非振荡为 None）}。
    """
    spring = tension / chord
    c11, c12 = q * (fin_area + hull_area) / speed, -q * fin_area * lever / speed
    k11, k12 = spring, -q * (fin_area + hull_area) + spring * forward
    stiffness = q * (fin_area * lever - munk_moment)
    c21, c22 = -stiffness / speed, q * fin_area * lever ** 2 / speed
    k21, k22 = spring * forward, stiffness + spring * forward ** 2 + forward * pull_forward
    polynomial = (mass * inertia,
                  mass * c22 + inertia * c11,
                  mass * k22 + c11 * c22 + inertia * k11 - c12 * c21,
                  c11 * k22 + k11 * c22 - c12 * k21 - k12 * c21,
                  k11 * k22 - k12 * k21)
    worst = max(quartic_roots(polynomial), key=lambda s: s.real / max(abs(s), 1e-12))
    return {"stable": worst.real < 1e-9 * max(abs(worst), 1.0), "damping_ratio": -worst.real / max(abs(worst), 1e-12),
            "period_s": 2.0 * math.pi / abs(worst.imag) if abs(worst.imag) > 1e-6 * abs(worst) else None}


def airship_lateral_modes(inp, res, tail, x_cb):
    """由分析结果组装工作风下的横摆—偏航模态；无法悬空或无风时返回 None。"""
    work = res["work"]
    mean, speed = work["mean"], work["wind"]["speed_target"]
    q = work["wind"]["pressure_target_kpa"] * 1000.0
    if not mean["flyable"] or speed <= 0 or q <= 0 or inp.hull_length <= 0:
        return None
    rho = 2.0 * q / speed ** 2
    a, b = inp.hull_length / 2.0, inp.max_radius
    x_tether = inp.x_tether_ratio * inp.hull_length
    gas = inp.volume * max(rho - res["gas"]["unit_lift_kg_m3"], 0.0)
    tail_mass = inp.tail_weight_kn * 1000.0 / 9.80665
    shell = max(res["mass_total_kg"] - tail_mass, 0.0)
    lever = max(tail["lever"] + x_tether - x_cb, 0.0)
    displaced = rho * inp.volume * (a * a + b * b) / 5.0
    inertia = (shell * (a * a / 4.0 + 5.0 * b * b / 12.0) + gas * (a * a + b * b) / 5.0 + tail_mass * lever ** 2
               + ellipsoid_yaw_inertia_factor(a / b) * displaced)
    mass = res["mass_total_kg"] + gas + tail["k2"] * rho * inp.volume
    tension = mean["tension"] * 1000.0
    section = 0.75 * math.pi * b * b
    return lateral_modes(speed, q, mass, inertia, tail["cl_fin"] * tail["effective_area"],
                         2.0 * (tail["k2"] - tail["k1"]) * section, lever, tail["munk_moment"], x_cb - x_tether, tension,
                         tension * math.cos(math.radians(mean["top_angle_deg"])),
                         math.hypot(mean["drift"], work["height"]))


def sphere_reduced_velocity(speed, period_s, diameter):
    """折减风速 U* = V·T/D；系留圆球在 U* 约大于 4～5 时会出现大幅横向涡激摆动。"""
    return speed * period_s / diameter if diameter > 0 else 0.0


# ---------------------------------------------------------------- 张力疲劳
def fatigue_damage(mean_tension, sigma_tension, breaking, cycles):
    """窄带随机张力的 Miner 损伤。

    API RP 2SK 六股钢丝绳曲线 N·R^M = K，K = 10^(3.20 − 2.79·Lm)；R 为张力幅程、Lm 为平均张力，均除以破断力。
    幅程服从瑞利分布：E[R^M] = (2√2·σ)^M·Γ(1 + M/2)。
    """
    if breaking <= 0 or sigma_tension <= 0:
        return 0.0
    level = 10.0 ** (3.20 - 2.79 * mean_tension / breaking)
    ranges = (2.0 * math.sqrt(2.0) * sigma_tension / breaking) ** FATIGUE_SLOPE * math.gamma(1.0 + FATIGUE_SLOPE / 2.0)
    return cycles * ranges / level


def fatigue_life(bins, breaking, weibull_scale, weibull_k):
    """bins：[(风速下限, 上限, 平均张力, 峰值张力, 摆动周期 s)]，张力与 breaking 同单位。返回计算寿命（年）。"""
    def exceed(speed):
        return math.exp(-((max(speed, 0.0) / weibull_scale) ** weibull_k))

    damage = 0.0
    for low, high, mean, peak, period in bins:
        seconds = 8760.0 * 3600.0 * (exceed(low) - exceed(high))
        damage += fatigue_damage(mean, max(peak - mean, 0.0) / GUST_PEAK_FACTOR, breaking, seconds / max(period, 0.5))
    return math.inf if damage <= 0 else 1.0 / damage
