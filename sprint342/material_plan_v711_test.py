"""Cut dimensions, roll limits and explicit rotation checks."""
import unittest
from sprint342.material_plan_v711 import (
    cut_position, plan_group, MaterialPlanInputError,
)


class MaterialPlanTests(unittest.TestCase):
    def row(self, width=1000, height=1000, quantity=1):
        return {
            "id": 7, "version": 2, "window_ref": "TEST-001",
            "width_mm": width, "height_mm": height,
            "quantity": quantity, "film_name": "Testfolie",
            "mounting_side": "outside",
        }

    def test_01_allowance_on_all_four_edges(self):
        result = cut_position(self.row(quantity=3), 1520)
        self.assertEqual(result["cut_width_mm"], 1040)
        self.assertEqual(result["cut_height_mm"], 1040)
        self.assertEqual(result["cut_area_mm2"], 3244800)
        self.assertTrue(result["fits_roll"])
        self.assertFalse(result["rotated_90"])

    def test_02_exact_roll_width_fits(self):
        result = cut_position(self.row(width=875), 915)
        self.assertEqual(result["planned_width_mm"], 915)
        self.assertTrue(result["fits_roll"])

    def test_03_one_millimetre_too_wide_is_rejected(self):
        result = cut_position(self.row(width=876), 915)
        self.assertFalse(result["fits_roll"])

    def test_04_no_automatic_90_degree_rotation(self):
        result = cut_position(self.row(width=1600, height=1000), 1520)
        self.assertFalse(result["fits_roll"])
        self.assertTrue(result["fits_only_with_90"])
        self.assertFalse(result["rotated_90"])

    def test_05_explicit_90_degree_permission(self):
        result = cut_position(
            self.row(width=1600, height=1000), 1520, allow_90=True
        )
        self.assertTrue(result["fits_roll"])
        self.assertTrue(result["rotated_90"])
        self.assertEqual(result["planned_width_mm"], 1040)
        self.assertEqual(result["planned_length_mm"], 1640)

    def test_06_roll_length_limit(self):
        self.assertTrue(cut_position(
            self.row(height=30460), 1520
        )["fits_roll"])
        self.assertFalse(cut_position(
            self.row(height=30461), 1520
        )["fits_roll"])

    def test_07_invalid_inputs(self):
        for arguments in (
            {"roll_width_mm": True},
            {"roll_width_mm": 0},
            {"roll_width_mm": 1520, "allowance_mm": -1},
            {"roll_width_mm": 1520, "allowance_mm": 1.5},
            {"roll_width_mm": 1520, "allow_90": "yes"},
            {"roll_width_mm": 1520, "roll_length_mm": 0},
        ):
            with self.subTest(arguments=arguments):
                with self.assertRaises(MaterialPlanInputError):
                    cut_position(self.row(), **arguments)

    def test_08_measurement_and_version_are_preserved(self):
        row = self.row()
        before = dict(row)
        result = cut_position(row, 1810)
        self.assertEqual(row, before)
        self.assertEqual(result["measurement_id"], 7)
        self.assertEqual(result["measurement_version"], 2)
        self.assertEqual(result["film_name"], "Testfolie")
        self.assertEqual(result["mounting_side"], "outside")



    def test_09_identical_cuts_share_roll_width(self):
        result = plan_group(
            [self.row(width=500, height=1000, quantity=5)], 1520
        )
        self.assertTrue(result["complete"])
        self.assertEqual(len(result["rolls"]), 1)
        self.assertEqual(result["used_length_mm"], 3120)
        lines = result["rolls"][0]["cut_rows"]
        self.assertEqual([line["count"] for line in lines], [2, 2, 1])
        self.assertEqual([line["offset_mm"] for line in lines], [0, 1040, 2080])
        self.assertEqual(result["cut_area_mm2"], 540 * 1040 * 5)
        self.assertEqual(
            result["cut_area_mm2"] + result["offcut_area_mm2"],
            result["used_roll_area_mm2"]
        )

    def test_10_new_roll_when_remaining_length_is_insufficient(self):
        result = plan_group(
            [self.row(width=500, height=1000, quantity=5)],
            1520, roll_length_mm=2000
        )
        self.assertEqual(len(result["rolls"]), 3)
        self.assertEqual(result["used_length_mm"], 3120)
        for roll in result["rolls"]:
            self.assertLessEqual(roll["used_length_mm"], 2000)
            for line in roll["cut_rows"]:
                self.assertLessEqual(
                    line["count"] * line["width_each_mm"], 1520
                )
                self.assertLessEqual(
                    line["offset_mm"] + line["length_mm"], 2000
                )

    def test_11_180_alignment_does_not_swap_dimensions(self):
        result = plan_group(
            [self.row(width=1200, height=1500)], 1520,
            reverse_180_ids={7}
        )
        line = result["rolls"][0]["cut_rows"][0]
        self.assertEqual(line["orientation_degrees"], 180)
        self.assertEqual(line["width_each_mm"], 1240)
        self.assertEqual(line["length_mm"], 1540)
        self.assertFalse(result["positions"][0]["rotated_90"])

    def test_12_blocked_position_prevents_complete_material_total(self):
        result = plan_group(
            [self.row(width=1600, height=1000)], 1520
        )
        self.assertFalse(result["complete"])
        self.assertEqual(len(result["blocked_positions"]), 1)
        self.assertEqual(result["rolls"], [])
        self.assertNotIn("used_roll_area_mm2", result)

    def test_13_different_films_and_open_assignments_are_rejected(self):
        first = self.row()
        other = dict(first, id=8, film_name="Andere Folie")
        for rows in (
            [first, other],
            [dict(first, film_name="")],
            [dict(first, mounting_side="unassigned")],
            [first, dict(first)],
        ):
            with self.subTest(rows=rows):
                with self.assertRaises(MaterialPlanInputError):
                    plan_group(rows, 1520)

    def test_14_orientation_permission_is_explicit(self):
        row = self.row(width=1600, height=1000)
        result = plan_group([row], 1520, allow_90_ids={7})
        self.assertTrue(result["complete"])
        self.assertEqual(
            result["rolls"][0]["cut_rows"][0]["orientation_degrees"], 90
        )
        for options in (
            {"allow_90_ids": {999}},
            {"allow_90_ids": {7}, "reverse_180_ids": {7}},
        ):
            with self.subTest(options=options):
                with self.assertRaises(MaterialPlanInputError):
                    plan_group([row], 1520, **options)


if __name__ == "__main__":
    unittest.main(verbosity=2)
