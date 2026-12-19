import dataclasses
import math
import unittest

import aerostat_drag
import aerostat_sizing as sizing
import aerostat_tail
from Airship import Airship
from Sphere import Sphere
from test_model import sphere_inputs


class SizingEngineTests(unittest.TestCase):
    def test_cable_categories_and_filtering(self):
        cats = sizing.list_cable_categories()
        self.assertEqual(cats[0], sizing.CAT_ALL_SYNTHETIC)
        self.assertEqual(cats[1], sizing.CAT_ALL)
        self.assertIn("迪尼玛", cats)

        catalog = sizing.load_cable_catalog()
        self.assertGreater(len(catalog), 20)
        # 确认按单重升序排列
        weights = [c.unit_weight_kg_m for c in catalog]
        self.assertEqual(weights, sorted(weights))

        syn = sizing.filter_cables(catalog, sizing.CAT_ALL_SYNTHETIC)
        self.assertTrue(syn)
        self.assertTrue(all("钢丝" not in c.material for c in syn))

        dyn = sizing.filter_cables(catalog, "迪尼玛")
        self.assertTrue(dyn)
        self.assertTrue(all(c.material == "迪尼玛" for c in dyn))

    def test_match_lightest_cable_converges_and_meets_sf(self):
        base = sphere_inputs()
        cables = sizing.filter_cables(sizing.load_cable_catalog(), "迪尼玛")

        def build(c_spec, _film):
            return dataclasses.replace(base, cable=c_spec)

        inp, res, chosen, converged = sizing.match_lightest_cable(build, cables, base.cable)
        self.assertTrue(converged)
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen.material, "迪尼玛")
        self.assertGreaterEqual(res["work"]["cable_sf"], inp.requirements.cable_sf)
        self.assertGreaterEqual(res["survival"]["cable_sf"], inp.requirements.survival_sf)

    def test_recommend_designs_sphere_returns_three_schemes(self):
        base = sphere_inputs()

        def make_sphere(d, _dl, c_spec, film_entry):
            f_unit = film_entry.unit_weight_kg_m2 if film_entry else 0.25
            f_str = film_entry.strength_n5cm if film_entry else base.film_strength_n5cm
            sp = Sphere(d, 1.0, 24, 0.02)
            vol, surf = sp.Calculate_volume(), sp.Calculate_surface_area()
            windw, sew = sp.Calculate_windwardArea(), sp.Calculate_sewArea()
            cd = aerostat_drag.sphere_design(d, 10.0, 1.2, 15.0, None, None, 60.0).cd
            return dataclasses.replace(
                base,
                volume=vol, surface_area=surf, max_radius=d / 2.0,
                aux_geometry=lambda r, s=sp: s.auxiliary_geometry(r, 60),
                fixed_mass=f_unit * (surf + sew) + 80.0,
                drag_area=cd * windw,
                cable=c_spec, film_strength_n5cm=f_str,
            )

        out = sizing.recommend_designs(
            kind="sphere", base_size=10.0, base_dl_ratio=None,
            make_inp_for_geom=make_sphere, base_cable=base.cable,
            cable_category="迪尼玛", auto_film=False,
        )
        self.assertGreater(out["feasible_count"], 0)
        self.assertEqual(len(out["schemes"]), 3)
        a, b, c = out["schemes"]
        self.assertIn("最小体积", a["tag"])
        self.assertIn("综合推荐", b["tag"])
        self.assertIn("高抗风", c["tag"])
        self.assertLessEqual(a["volume"], b["volume"] + 1e-6)
        self.assertGreaterEqual(c["max_wind_10"], a["max_wind_10"] - 1e-6)
        for s in out["schemes"]:
            self.assertEqual(s["verdict"], "ok")
            self.assertEqual(s["cable"].material, "迪尼玛")

    def test_recommend_designs_airship_sweeps_dl_ratio(self):
        base = sphere_inputs(shape="airship")

        def make_airship(L, dl, c_spec, film_entry):
            r_dl = dl or 0.30
            d = L * r_dl
            sh = Airship(L, r_dl, 0.30, 24, 0.02)
            vol, surf, sew = sh.calculate_volume(), sh.calculate_surface_area(), sh.calculate_sewArea()
            windw = (d / 2.0) ** 2 * math.pi
            cd = aerostat_drag.airship_design(L, d, surf, vol, 12.0, 1.2, 15.0, 0.3, None, None, 86.0).cd
            t_res = aerostat_tail.design_tail(vol, L, d, surf, surf * 0.31, 4, 1.0, 0.15, 12.0, 1.2, 15.0, cd * windw, 5.0)
            f_unit = film_entry.unit_weight_kg_m2 if film_entry else 0.25
            f_str = film_entry.strength_n5cm if film_entry else base.film_strength_n5cm
            return dataclasses.replace(
                base,
                volume=vol, surface_area=surf, max_radius=sh.b,
                membrane_shapes=[(sh.b, sh.a1), (sh.b, sh.a2)],
                aux_geometry=lambda r, s=sh: s.auxiliary_geometry(r, 80),
                fixed_mass=f_unit * (surf + sew) + 120.0,
                drag_area=cd * windw + t_res["profile_area"] + t_res["drag_extra_area"],
                lift_area=t_res["lift_area"],
                cable=c_spec, film_strength_n5cm=f_str,
            )

        out = sizing.recommend_designs(
            kind="airship", base_size=22.0, base_dl_ratio=0.30,
            make_inp_for_geom=make_airship, base_cable=base.cable,
            cable_category=sizing.CAT_ALL_SYNTHETIC, auto_film=False, sweep_dl_ratio=True,
        )
        self.assertGreater(out["feasible_count"], 0)
        self.assertEqual(len(out["schemes"]), 3)
        ratios_seen = {round(r["dl_ratio"], 2) for r in out["candidates"]}
        self.assertGreaterEqual(len(ratios_seen), 2)


if __name__ == "__main__":
    unittest.main()
