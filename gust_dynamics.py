"""阵风动态响应（与界面无关）：浮空器按“刚性缆 + 质点”单摆在顺风平面内做时域积分。

用于估计阵风中惯性过冲相对准静态峰值拉力的放大倍数。不计缆绳弹性与松弛冲击、俯仰偏航耦合和涡激振动，
结果是筛查指标，不能代替多体动力学分析。

单位：质量 kg，力 N，长度 m，速度 m/s。
"""
import math

GUST_DURATIONS = (2.0, 3.0, 5.0, 8.0, 12.0, 20.0)


def pendulum_response(mass, length, lift, cda, cla, rho, mean_speed, gust_speed, duration, dt=0.02, settle=2.0):
    """单个 1−cos 阵风的响应。

    mass 含结构、气体与附加质量；lift 为静态竖直向上的缆绳力（N）。
    返回 (最大拉力 N, 最大偏角 rad)；偏角自竖直向下风量起。
    """
    def forces(speed, theta, omega):
        horizontal_rel = speed - length * omega * math.cos(theta)
        q = 0.5 * rho * horizontal_rel * abs(horizontal_rel)
        return q * cda, lift + abs(q) * cla

    drag0, vertical0 = forces(mean_speed, 0.0, 0.0)
    theta, omega = math.atan2(drag0, vertical0), 0.0

    def speed_at(t):
        if 0.0 <= t <= duration:
            return mean_speed + (gust_speed - mean_speed) * 0.5 * (1.0 - math.cos(2.0 * math.pi * t / duration))
        return mean_speed

    def accel(t, th, om):
        drag, vertical = forces(speed_at(t), th, om)
        return (drag * math.cos(th) - vertical * math.sin(th)) / (mass * length)

    tension0 = math.hypot(drag0, vertical0)
    period = 2.0 * math.pi * math.sqrt(mass * length / max(tension0, 1e-6))
    end = duration + settle * period
    step = min(dt * max(period / 10.0, 1.0), duration / 40.0)
    t, max_tension, max_theta = 0.0, tension0, abs(theta)
    while t < end:
        k1t, k1o = omega, accel(t, theta, omega)
        k2t, k2o = omega + 0.5 * step * k1o, accel(t + 0.5 * step, theta + 0.5 * step * k1t, omega + 0.5 * step * k1o)
        k3t, k3o = omega + 0.5 * step * k2o, accel(t + 0.5 * step, theta + 0.5 * step * k2t, omega + 0.5 * step * k2o)
        k4t, k4o = omega + step * k3o, accel(t + step, theta + step * k3t, omega + step * k3o)
        theta += step * (k1t + 2 * k2t + 2 * k3t + k4t) / 6.0
        omega += step * (k1o + 2 * k2o + 2 * k3o + k4o) / 6.0
        t += step
        if abs(theta) >= 0.5 * math.pi:
            return max_tension, 0.5 * math.pi   # 被压到地面，之后的张力没有意义
        drag, vertical = forces(speed_at(t), theta, omega)
        tension = vertical * math.cos(theta) + drag * math.sin(theta) + mass * length * omega * omega
        max_tension = max(max_tension, tension)
        max_theta = max(max_theta, abs(theta))
    return max_tension, max_theta


def gust_response(mass, length, lift, cda, cla, rho, mean_speed, gust_factor):
    """扫描阵风持续时间取最不利；无法悬浮（lift ≤ 0）或无风时返回 None。

    gust_factor 为峰值与平均动压之比；动态放大倍数 = 动态最大拉力 ÷ 同一峰值风速下的静态拉力。
    """
    if lift <= 0 or length <= 0 or mass <= 0 or mean_speed <= 0:
        return None
    gust_speed = mean_speed * math.sqrt(max(gust_factor, 1.0))
    q_peak = 0.5 * rho * gust_speed ** 2
    static_peak = math.hypot(q_peak * cda, lift + q_peak * cla)
    q_mean = 0.5 * rho * mean_speed ** 2
    drag, vertical = q_mean * cda, lift + q_mean * cla
    tension = math.hypot(drag, vertical)
    static_peak = max(static_peak, tension)
    period = 2.0 * math.pi * math.sqrt(mass * length / tension)
    damping = rho * cda * mean_speed * math.cos(math.atan2(drag, vertical)) / (2.0 * mass * 2.0 * math.pi / period)
    worst = None
    for duration in sorted(set(GUST_DURATIONS + (0.5 * period, period))):
        if not 1.0 <= duration <= 120.0:
            continue
        peak, angle = pendulum_response(mass, length, lift, cda, cla, rho, mean_speed, gust_speed, duration)
        if worst is None or peak > worst[0]:
            worst = (peak, angle, duration)
    peak, angle, duration = worst
    return {"period_s": period, "damping_ratio": damping, "factor": peak / static_peak,
            "worst_duration_s": duration, "max_angle_deg": math.degrees(angle), "peak_n": peak,
            "static_peak_n": static_peak}
