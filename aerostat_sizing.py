"""系留浮空器协同选型引擎（与界面无关）：缆绳大类筛选、尺寸↔缆绳内环收敛、多方案联合寻优。"""
import dataclasses
import math
import sqlite3
from dataclasses import dataclass
from typing import Callable, List, Optional

from aerostat_model import CableSpec, analyze, unchecked_in_case
from aerostat_physics import KGF_PER_KN, kn_to_kg
from resource_path import get_resource_path

CAT_ALL_SYNTHETIC = "全部合成纤维绳（不含钢丝绳）"
CAT_ALL = "全部缆绳（不限材质）"


@dataclass(frozen=True)
class CableEntry:
    material: str
    diameter_mm: float
    unit_weight_kg_m: float
    breaking_force_kn: float

    @property
    def label(self) -> str:
        return f"{self.material} Ø{self.diameter_mm:g}mm"

    @property
    def short_label(self) -> str:
        short = self.material.replace("双编迪尼玛(带护套)", "双编迪尼玛").replace("钢丝绳-", "钢丝")
        return f"{short}Ø{self.diameter_mm:g}"

    def to_spec(self, drag_coeff: float, strength_factor: float) -> CableSpec:
        return CableSpec(
            diameter_m=self.diameter_mm / 1000.0,
            unit_weight_kg_m=self.unit_weight_kg_m,
            drag_coeff=drag_coeff,
            breaking_force_kn=self.breaking_force_kn,
            strength_factor=strength_factor,
        )


@dataclass(frozen=True)
class FilmEntry:
    manufacture: str
    material: str
    unit_weight_kg_m2: float
    strength_n5cm: float

    @property
    def label(self) -> str:
        return f"{self.manufacture}/{self.material} ({self.unit_weight_kg_m2:g} kg/m²)"


def load_cable_catalog(db_path: Optional[str] = None) -> List[CableEntry]:
    """从 Cable.db 读取所有有效缆绳规格，按单重由轻到重排序。"""
    path = db_path or get_resource_path("Cable.db")
    conn = sqlite3.connect(path)
    try:
        rows = conn.execute(
            "SELECT material, diameter, unitWeight, breakingForce FROM CableTable"
        ).fetchall()
    finally:
        conn.close()
    items = []
    for mat, dia, wt, brk in rows:
        try:
            d_val, w_val, b_val = float(dia), float(wt), float(brk)
        except (TypeError, ValueError):
            continue
        if mat and d_val > 0 and w_val > 0 and b_val > 0:
            items.append(CableEntry(str(mat).strip(), d_val, w_val, b_val))
    items.sort(key=lambda c: (c.unit_weight_kg_m, c.diameter_mm, -c.breaking_force_kn))
    return items


def list_cable_categories(db_path: Optional[str] = None) -> List[str]:
    """返回可选的缆绳大类列表（先汇总类，再按合成纤维绳→钢丝绳排列）。"""
    catalog = load_cable_catalog(db_path)
    mats = sorted(
        {c.material for c in catalog},
        key=lambda m: (1 if "钢丝" in m else 0, 0 if "迪尼玛" in m else 1, m),
    )
    return [CAT_ALL_SYNTHETIC, CAT_ALL] + mats


def filter_cables(catalog: List[CableEntry], category: Optional[str]) -> List[CableEntry]:
    """按缆绳大类筛选候选规格，保持由轻到重顺序。"""
    if not category or category == CAT_ALL:
        return list(catalog)
    if category == CAT_ALL_SYNTHETIC:
        return [c for c in catalog if "钢丝" not in c.material]
    exact = [c for c in catalog if c.material == category]
    return exact if exact else list(catalog)


def load_film_catalog(db_path: Optional[str] = None) -> List[FilmEntry]:
    """从 Film.db 读取带面密度和有效断裂强力的膜材规格，按面密度由轻到重排序。"""
    path = db_path or get_resource_path("Film.db")
    conn = sqlite3.connect(path)
    try:
        rows = conn.execute(
            "SELECT manufacture, material, unitWeight, breakingForceWarp, breakingForceWeft FROM FilmTable"
        ).fetchall()
    finally:
        conn.close()
    items = []
    for mfg, mat, wt, warp, weft in rows:
        try:
            w_val = float(wt)
            strengths = [float(v) for v in (warp, weft) if v is not None and float(v) > 0]
        except (TypeError, ValueError):
            continue
        if w_val > 0 and strengths:
            items.append(FilmEntry(str(mfg or "").strip(), str(mat or "").strip(), w_val, min(strengths)))
    items.sort(key=lambda f: (f.unit_weight_kg_m2, -f.strength_n5cm))
    return items


def _required_cable_breaking_kn(inp, res) -> float:
    """按工作风与生存风峰值拉力及安全系数，反算所需最小缆绳破断力（kN）。"""
    eta = max(inp.cable.strength_factor, 1e-6)
    req_w = inp.requirements.cable_sf
    req_s = inp.requirements.survival_sf
    t_w = res["work"]["peak_tension"] or 0.0
    t_s = res["survival"]["peak_tension"] or 0.0
    need = max(t_w * req_w / eta, t_s * req_s / eta)
    return need if math.isfinite(need) else 0.0


def min_engineering_cable_diameter_mm(volume_m3: float) -> float:
    """按囊体体积给定工程最小主缆直径（mm），避免低风速下按静破断力误选过细、不耐磨/不适于绞车卷绕的细绳。"""
    v = max(float(volume_m3 or 0.0), 0.0)
    if v >= 750.0:
        return 6.0
    if v >= 350.0:
        return 5.0
    if v >= 120.0:
        return 4.0
    return 3.0


def match_lightest_cable(
    build_inp_fn: Callable[[CableSpec, Optional[FilmEntry]], object],
    candidates: List[CableEntry],
    base_cable: CableSpec,
    film_entry: Optional[FilmEntry] = None,
    max_iters: int = 6,
):
    """给定几何与候选缆绳列表，做固定点迭代求解最轻合格缆绳。

    返回 (inp, res, chosen_cable, converged)。
    """
    if not candidates:
        inp = build_inp_fn(base_cable, film_entry)
        res = analyze(inp, compute_max_wind=False, compute_deficit=False)
        return inp, res, None, True

    # 按破断力准备最强后备（当所有候选都不够强时使用）
    strongest = max(candidates, key=lambda c: (c.breaking_force_kn, -c.unit_weight_kg_m))
    current = candidates[0]
    seen = []
    inp = res = None
    converged = False

    for _ in range(max_iters):
        spec = current.to_spec(base_cable.drag_coeff, base_cable.strength_factor)
        inp = build_inp_fn(spec, film_entry)
        res = analyze(inp, compute_max_wind=False, compute_deficit=False)
        need_kn = _required_cable_breaking_kn(inp, res)

        # 挑选满足所需破断力且单重最轻的规格（预留 0.2% 数值裕量避免边界抖动）
        picked = next((c for c in candidates if c.breaking_force_kn >= need_kn * 1.002), None)
        if picked is None:
            if current == strongest:
                break
            current = strongest
            continue
        if picked == current:
            converged = True
            break
        if picked in seen:
            # 偶发两档相邻规格震荡时，取较强的一档确保安全系数满足
            stronger = max((picked, current), key=lambda c: c.breaking_force_kn)
            if stronger != current:
                current = stronger
                spec = current.to_spec(base_cable.drag_coeff, base_cable.strength_factor)
                inp = build_inp_fn(spec, film_entry)
                res = analyze(inp, compute_max_wind=False, compute_deficit=False)
            converged = True
            break
        seen.append(current)
        current = picked

    return inp, res, current, converged


def match_lightest_cable_and_film(
    build_inp_fn: Callable[[CableSpec, Optional[FilmEntry]], object],
    cable_candidates: List[CableEntry],
    film_candidates: List[FilmEntry],
    base_cable: CableSpec,
    auto_film: bool = False,
):
    """联动匹配最轻合格缆绳；当 auto_film=True 时同时匹配最轻合格膜材。"""
    if not auto_film or not film_candidates:
        inp, res, cable, conv = match_lightest_cable(build_inp_fn, cable_candidates, base_cable, None)
        return inp, res, cable, None, conv

    best = None
    for film in film_candidates:
        inp, res, cable, conv = match_lightest_cable(build_inp_fn, cable_candidates, base_cable, film)
        best = (inp, res, cable, film, conv)
        w_sf = res["work"]["film"]["sf"]
        s_sf = res["survival"]["film"]["sf"]
        film_ok = (
            (w_sf is not None and w_sf >= inp.requirements.film_sf)
            and (s_sf is not None and s_sf >= inp.requirements.survival_sf)
        )
        if film_ok:
            return best
    return best


def _verdict_kind(res) -> str:
    if res["gas"]["alarms"]:
        return "fail"
    if not res["work"]["ok"] or (res.get("weather") or {}).get("failures"):
        return "fail"
    if not res["survival"]["ok"]:
        return "survival"
    mw = res.get("max_wind")
    if mw is not None and mw["scale"] <= 0:
        return "still"
    return "ok"


def _candidate_record(kind, size, dl_ratio, inp, res, cable, film):
    work = res["work"]
    surv = res["survival"]
    mw = res.get("max_wind") or {}
    mean = work["mean"]
    weather_failures = list((res.get("weather") or {}).get("failures", []))
    return {
        "kind": kind,
        "size": float(size),
        "dl_ratio": None if dl_ratio is None else float(dl_ratio),
        "volume": float(inp.volume),
        "surface": float(inp.surface_area),
        "static_net_kg": float(res["static_net_kg"]),
        "net_buoyancy_kg": kn_to_kg(mean["net_buoyancy"]) if mean["flyable"] else None,
        "work_drift": float(mean["drift"]) if mean["flyable"] else None,
        "work_angle": float(mean["angle_deg"]) if mean["flyable"] else None,
        "work_cable_sf": work["cable_sf"],
        "surv_cable_sf": surv["cable_sf"],
        "work_film_sf": work["film"]["sf"],
        "surv_film_sf": surv["film"]["sf"],
        "work_peak_kgf": (work["peak_tension"] or 0.0) * KGF_PER_KN,
        "surv_peak_kgf": (surv["peak_tension"] or 0.0) * KGF_PER_KN,
        "surv_height": float(surv["height"]),
        "max_wind_10": float(mw.get("speed_10", 0.0)) if mw.get("scale", 0.0) > 0 else 0.0,
        "wind_scale": float(mw.get("scale", 0.0)),
        "verdict": _verdict_kind(res),
        "work_ok": bool(work["ok"] and not res["gas"]["alarms"] and not weather_failures),
        "surv_ok": bool(surv["ok"] and not res["gas"]["alarms"]),
        "failures": list(res["gas"]["alarms"]) + list(work["failures"]) + list(surv["failures"])
        + weather_failures,
        "cable": cable,
        "film": film,
        "inp": inp,
        "res": res,
    }


def _grid_values(low: float, high: float, count: int, anchor: Optional[float] = None) -> List[float]:
    if count <= 1 or high <= low:
        return [round(low, 2)]
    vals = [round(low + (high - low) * i / (count - 1), 2) for i in range(count)]
    if anchor is not None and low <= anchor <= high:
        if all(abs(v - anchor) > (high - low) / (count * 2.5) for v in vals):
            vals.append(round(anchor, 2))
            vals.sort()
    return sorted(set(vals))


def recommend_designs(
    kind: str,
    base_size: float,
    base_dl_ratio: Optional[float],
    make_inp_for_geom: Callable[[float, Optional[float], CableSpec, Optional[FilmEntry]], object],
    base_cable: CableSpec,
    cable_category: str = CAT_ALL_SYNTHETIC,
    auto_film: bool = False,
    sweep_dl_ratio: bool = True,
    db_cable_path: Optional[str] = None,
    db_film_path: Optional[str] = None,
    progress_cb: Optional[Callable[[int, int], None]] = None,
):
    """协同搜索尺寸（飞艇含径长比）× 缆绳（可选联动膜材），输出三套推荐方案与完整候选表。"""
    cables = filter_cables(load_cable_catalog(db_cable_path), cable_category)
    films = load_film_catalog(db_film_path) if auto_film else []

    if kind == "sphere":
        lo = max(2.0, base_size * 0.5)
        hi = min(60.0, max(base_size * 2.0, base_size + 8.0))
        grid = [(d, None) for d in _grid_values(lo, hi, 15, anchor=base_size)]
    else:
        lo = max(3.0, base_size * 0.55)
        hi = min(80.0, max(base_size * 1.85, base_size + 12.0))
        lengths = _grid_values(lo, hi, 9 if sweep_dl_ratio else 13, anchor=base_size)
        if sweep_dl_ratio:
            ratios = [0.25, 0.28, 0.31, 0.35]
            if base_dl_ratio is not None and 0.20 <= base_dl_ratio <= 0.45:
                if all(abs(r - base_dl_ratio) > 0.012 for r in ratios):
                    ratios.append(round(base_dl_ratio, 3))
                    ratios.sort()
        else:
            ratios = [base_dl_ratio or 0.30]
        grid = [(L, r) for L in lengths for r in ratios]

    total = len(grid)
    prelim = []
    for idx, (sz, ratio) in enumerate(grid):
        if progress_cb:
            progress_cb(idx + 1, total)

        def _build(c_spec, f_ent, _s=sz, _r=ratio):
            return make_inp_for_geom(_s, _r, c_spec, f_ent)

        probe_inp = _build(base_cable, None)
        d_min = min_engineering_cable_diameter_mm(getattr(probe_inp, "volume", 0.0))
        geom_cables = [c for c in cables if c.diameter_mm >= d_min - 1e-9] or cables
        inp, res, cable, film, _ = match_lightest_cable_and_film(_build, geom_cables, films, base_cable, auto_film)
        prelim.append((sz, ratio, inp, res, cable, film))

    # 对所有初步合格（工作风+生存风均合格）的候选点补算完整最大允许风速
    ok_prelim = [p for p in prelim if _verdict_kind(p[3]) == "ok"]
    work_only = [p for p in prelim if _verdict_kind(p[3]) == "survival"]

    full_records = []
    eval_pool = ok_prelim if ok_prelim else (work_only[:8] if work_only else prelim[:6])
    for sz, ratio, inp, _, cable, film in eval_pool:
        full_res = analyze(inp, compute_max_wind=True, compute_deficit=False)
        full_records.append(_candidate_record(kind, sz, ratio, inp, full_res, cable, film))

    feasible = [r for r in full_records if r["verdict"] == "ok"]
    feasible.sort(key=lambda r: (r["volume"], -r["max_wind_10"]))

    schemes = []
    if feasible:
        # 方案 A：最小体积（最省气/低成本）
        scheme_a = dict(feasible[0], tag="方案 A · 最小体积", subtitle="满足全部校核的最小尺寸，充气量与成本最低")
        schemes.append(scheme_a)

        # 方案 C：高抗风优先（最大允许风速最高）
        best_wind = max(feasible, key=lambda r: (r["max_wind_10"], -r["volume"]))
        scheme_c = dict(best_wind, tag="方案 C · 高抗风优先", subtitle="可行域内最大允许风速最高，抗风裕度最大")

        # 方案 B：综合推荐（兼顾风速裕度 ≥15% 且体积相对克制）
        margin_pool = [r for r in feasible if r["wind_scale"] >= 1.15]
        if margin_pool:
            pick_b = min(margin_pool, key=lambda r: r["volume"])
        elif len(feasible) >= 3:
            pick_b = feasible[len(feasible) // 2]
        else:
            pick_b = feasible[-1]
        scheme_b = dict(pick_b, tag="方案 B · 综合推荐", subtitle="兼顾 ≥15% 抗风裕度与合理体积，工程性价比均衡")
        schemes.append(scheme_b)
        schemes.append(scheme_c)
        advice = (f"共评估 {total} 个组合，找到 {len(feasible)} 个全部合格方案。"
                  f"最小合格体积 {scheme_a['volume']:.0f} m³，最高最大允许风速 {scheme_c['max_wind_10']:.1f} m/s（离地 10 m）。")
        unchecked = unchecked_in_case(scheme_a["res"]["work"])
        if unchecked:
            advice += "注意：“合格”仅指已输入数据的项目，" + "、".join(unchecked) + "。"
    else:
        full_records.sort(key=lambda r: (0 if r["work_ok"] else 1, len(r["failures"]), r["volume"]))
        advice = ("当前扫描范围与所选缆绳大类下暂无同时满足工作风与生存风的方案。"
                  "建议：切换到更高比强度的缆绳大类（如迪尼玛/Vectran）、勾选自动匹配膜材、适当减轻设备负载或降低目标高度。")

    return {
        "schemes": schemes,
        "candidates": feasible if feasible else full_records,
        "feasible_count": len(feasible),
        "total_count": total,
        "cable_category": cable_category,
        "auto_film": auto_film,
        "advice": advice,
    }
