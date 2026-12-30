"""Checks for optional cross-position row optimization."""
import unittest
from collections import Counter
from copy import deepcopy

from sprint342.material_plan_v711 import plan_group
from sprint342.material_optimizer_v712 import optimized_layout


def position(identity, width, height=1000, quantity=1):
    return {
        "id": identity, "version": 2,
        "window_ref": "OPT-" + str(identity),
        "width_mm": width, "height_mm": height,
        "quantity": quantity,
        "film_name": "Testfolie",
        "mounting_side": "outside",
    }


class OptimizerTests(unittest.TestCase):
    def make_plan(self, rows, length=30500, reverse=(), rotate=()):
        return plan_group(
            rows, 1520, 20, length,
            allow_90_ids=rotate, reverse_180_ids=reverse,
        )

    def assert_layout(self, baseline, result):
        self.assertIsNotNone(result)
        expected = Counter()
        for item in baseline["positions"]:
            for number in range(1, item["quantity"] + 1):
                expected[(
                    item["measurement_id"],
                    item["measurement_version"],
                    number,
                    item["orientation_degrees"],
                    item["planned_width_mm"],
                    item["planned_length_mm"],
                )] += 1

        actual = Counter()
        for roll in result["rolls"]:
            self.assertLessEqual(
                roll["used_length_mm"], baseline["roll_length_mm"]
            )
            rectangles = []
            for item in roll["placements"]:
                actual[(
                    item["measurement_id"],
                    item["measurement_version"],
                    item["piece_number"],
                    item["orientation_degrees"],
                    item["width_mm"],
                    item["length_mm"],
                )] += 1
                rectangles.append(item)
            rectangles.extend(roll["free_rectangles"])

            area = 0
            for index, rect in enumerate(rectangles):
                x, y = rect["x_mm"], rect["y_mm"]
                w, h = rect["width_mm"], rect["length_mm"]
                self.assertGreater(w, 0)
                self.assertGreater(h, 0)
                self.assertGreaterEqual(x, 0)
                self.assertGreaterEqual(y, 0)
                self.assertLessEqual(x + w, baseline["roll_width_mm"])
                self.assertLessEqual(y + h, roll["used_length_mm"])
                area += w * h
                for other in rectangles[index + 1:]:
                    overlap = (
                        x < other["x_mm"] + other["width_mm"]
                        and other["x_mm"] < x + w
                        and y < other["y_mm"] + other["length_mm"]
                        and other["y_mm"] < y + h
                    )
                    self.assertFalse(overlap, "Overlapping rectangles")
            self.assertEqual(
                area,
                baseline["roll_width_mm"] * roll["used_length_mm"],
            )

        self.assertEqual(actual, expected)
        self.assertLessEqual(len(result["rolls"]), len(baseline["rolls"]))
        self.assertLessEqual(
            result["used_length_mm"], baseline["used_length_mm"]
        )
        self.assertEqual(result["cut_area_mm2"], baseline["cut_area_mm2"])
        self.assertEqual(
            result["offcut_area_mm2"],
            result["used_roll_area_mm2"] - result["cut_area_mm2"],
        )

    def test_01_narrow_piece_uses_remaining_width(self):
        plan = self.make_plan([position(1, 1000), position(2, 400)])
        result = optimized_layout(plan)
        self.assert_layout(plan, result)
        self.assertEqual(plan["used_length_mm"], 2080)
        self.assertEqual(result["used_length_mm"], 1040)
        self.assertEqual(result["saved_length_mm"], 1040)
        self.assertEqual(result["offcut_area_mm2"], 40 * 1040)

    def test_02_orientation_180_and_versions_preserved(self):
        plan = self.make_plan(
            [position(1, 1000), position(2, 400)], reverse=(1,)
        )
        self.assert_layout(plan, optimized_layout(plan))

    def test_03_explicit_90_orientation_preserved(self):
        plan = self.make_plan(
            [position(1, 1600, 500), position(2, 900, 1600)],
            rotate=(1,),
        )
        self.assertTrue(plan["positions"][0]["rotated_90"])
        self.assert_layout(plan, optimized_layout(plan))

    def test_04_reduces_roll_count(self):
        plan = self.make_plan(
            [position(1, 1000, quantity=2),
             position(2, 400, quantity=2)],
            length=2500,
        )
        result = optimized_layout(plan)
        self.assert_layout(plan, result)
        self.assertEqual(len(plan["rolls"]), 2)
        self.assertEqual(len(result["rolls"]), 1)
        self.assertEqual(result["saved_roll_count"], 1)

    def test_05_no_improvement_keeps_existing_plan(self):
        plan = self.make_plan(
            [position(1, 1000), position(2, 500, quantity=5)]
        )
        self.assertIsNone(optimized_layout(plan))

    def test_06_blocked_piece_is_not_optimized(self):
        plan = self.make_plan([position(1, 2000)])
        self.assertFalse(plan["complete"])
        self.assertIsNone(optimized_layout(plan))

    def test_07_different_lengths_not_combined(self):
        plan = self.make_plan(
            [position(1, 1000, 1000), position(2, 400, 800)]
        )
        self.assertIsNone(optimized_layout(plan))

    def test_08_repeatable_without_changing_original(self):
        plan = self.make_plan(
            [position(1, 1000, quantity=3),
             position(2, 400, quantity=3)],
            length=2500, reverse=(1,),
        )
        before = deepcopy(plan)
        first = optimized_layout(plan)
        second = optimized_layout(plan)
        self.assert_layout(plan, first)
        self.assertEqual(first, second)
        self.assertEqual(plan, before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
