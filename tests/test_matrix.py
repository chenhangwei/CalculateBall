"""校核矩阵与总结论的一致性。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from test_model import sphere_inputs  # noqa: E402
from aerostat_model import CableSpec, MooringSpec, Requirements, RopeStage, analyze, overall_status  # noqa: E402
from aerostat_physics import KGF_PER_KN  # noqa: E402
import aerostat_wind as aw  # noqa: E402
import check_matrix  # noqa: E402
import guidance  # noqa: E402

STRONG = CableSpec(diameter_m=0.008, unit_weight_kg_m=0.04, breaking_force_kn=200.0)


def states(matrix):
    return {(key, case): cell.state for key, _, by_case in matrix["rows"] for case, cell in by_case.items()}


class CheckMatrixTests(unittest.TestCase):
    def test_only_a_large_blow_down_is_flagged(self):
        def lift_cell(survival_speed):
            wind = aw.WindProfile(aw.MODE_REF10, sphere_inputs().terrain, 100.0, speed=survival_speed)
            inp = sphere_inputs(cable=STRONG, survival_wind=wind)
            res = analyze(inp)
            matrix = check_matrix.build_matrix(inp, res)
            cell = {key: by_case for key, _, by_case in matrix["rows"]}["lift"]["survival"]
            return res, cell, guidance.how_to_fix("lift", "survival", cell, inp, res, {})

        res, cell, steps = lift_cell(9.0)
        self.assertTrue(res["survival"]["blown_down"])
        self.assertGreater(res["survival"]["height"], 90.0)
        self.assertEqual((cell.state, steps), ("ok", []))
        self.assertIn("降到", " ".join(cell.detail))

        res, cell, steps = lift_cell(20.0)
        self.assertLess(res["survival"]["height"], 90.0)
        self.assertEqual(cell.state, "warn")
        self.assertIn("可以接受则不用改设计", steps[0])

    def test_fan_that_cannot_overcome_hull_pressure_fails_the_design(self):
        inp = sphere_inputs(climb_speed=0.5)
        inp.fan_q_max_m3_h, inp.fan_p_max_kpa = 5000.0, 0.01
        res = analyze(inp)
        self.assertEqual(overall_status(res)["state"], "fail")
        matrix = check_matrix.build_matrix(inp, res)
        self.assertEqual(states(matrix)[("fan", "work")], "fail")
        actions = guidance.next_actions(matrix, inp, res)
        self.assertTrue(any(a["row"] == "fan" and a["steps"] for a in actions))

        inp.fan_p_max_kpa = 20.0
        res = analyze(inp)
        self.assertEqual(states(check_matrix.build_matrix(inp, res))[("fan", "work")], "ok")
        self.assertFalse(any("风机" in text for text in overall_status(res)["failures"]))

    def check(self, **kwargs):
        inp = sphere_inputs(**kwargs)
        return check_matrix.build_matrix(inp, analyze(inp))

    def test_missing_strength_is_shown_as_unchecked_not_passed(self):
        matrix = self.check(cable=STRONG)
        self.assertEqual(matrix["status"]["state"], "pending")
        cells = states(matrix)
        self.assertEqual(cells[("film", "work")], "unchecked")
        self.assertEqual(cells[("cable", "work")], "ok")
        self.assertNotIn("fail", cells.values())

    def test_failure_appears_in_its_cell_and_controls(self):
        matrix = self.check(cable=STRONG, film_strength_n5cm=100.0, overpressure_kpa=0.8)
        self.assertEqual(matrix["status"]["state"], "fail")
        self.assertEqual(states(matrix)[("film", "work")], "fail")
        label, case, cell = matrix["controlling"]
        self.assertEqual(label, "膜材强度")
        self.assertLess(cell.margin, 0.0)

    def test_excursion_failures_show_in_their_own_rows_with_advice(self):
        inp = sphere_inputs(cable=STRONG,
                            requirements=Requirements(min_angle_deg=89.0, max_drift_m=1.0, survival_min_height_m=200.0))
        res = analyze(inp)
        matrix = check_matrix.build_matrix(inp, res)
        cells = states(matrix)
        for key in (("lift", "work"), ("lift", "survival"), ("drift", "work"), ("drift", "survival")):
            self.assertEqual(cells[key], "fail", key)
        self.assertNotIn(("other", "work"), cells)
        rows = {a["row"] for a in guidance.next_actions(matrix, inp, res) if a["steps"]}
        self.assertLessEqual({"lift", "drift"}, rows)

    def test_every_status_message_lands_in_a_cell(self):
        inp = sphere_inputs(pending_notes=["目标高度超过 50 m 须加装快速放气装置"])
        res = analyze(inp)
        matrix = check_matrix.build_matrix(inp, res)
        detail = [text for _, _, by_case in matrix["rows"] for cell in by_case.values() for text in cell.detail]
        for text in res["work"]["failures"] + res["survival"]["failures"] + res["pending_notes"]:
            self.assertIn(text, detail)
        self.assertEqual(states(matrix)[("law", "work")], "unchecked")


    def test_entering_the_suggested_strengths_clears_every_strength_check(self):
        def build(need):
            cable = CableSpec(diameter_m=0.008, unit_weight_kg_m=0.04,
                              breaking_force_kn=need.get("CableBreakingForce", 0) / KGF_PER_KN)
            rope = RopeStage("TetherRope1", "系留支绳1", 8, need.get("TetherRope1Break", 0) / KGF_PER_KN,
                             legs_per_rope=2)
            moor = [RopeStage("MoorMainRope", "锚泊主绳", 8, need.get("MoorMainRopeBreak", 0) / KGF_PER_KN),
                    RopeStage("MoorPullPoint", "锚泊拉点", 16, need.get("MoorPullRating", 0) / KGF_PER_KN, True)]
            return sphere_inputs(
                cable=cable, film_strength_n5cm=float(need.get("FilmStrength", 0)), tether_stages=[rope],
                pull_points=16, pull_point_rating_kn=need.get("PullRating", 0) / KGF_PER_KN,
                mooring=MooringSpec(wind=aw.WindProfile(aw.MODE_REF10, "B", 100.0, speed=20.0), stages=moor))

        empty = build({})
        before = analyze(empty)
        self.assertEqual(overall_status(before)["state"], "pending")
        need = guidance.required_strengths(empty, before)
        actions = guidance.next_actions(check_matrix.build_matrix(empty, before), empty, before)
        self.assertTrue(all(a["steps"] and a["field_key"] for a in actions if a["state"] == "unchecked"))
        after = build(need)
        self.assertEqual(overall_status(analyze(after))["unchecked"], [])
        self.assertEqual(overall_status(analyze(after))["failures"], [])


if __name__ == "__main__":
    unittest.main()
