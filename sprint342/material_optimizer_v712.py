"""Optional row optimization with fixed piece orientations."""
from bisect import bisect_left, insort

from sprint342.material_plan_v711 import MaterialPlanInputError


def optimized_layout(plan):
    """Combine equal-length pieces; return only a better layout.

    Input is a complete, validated plan_group result.
    No piece is rotated here. This heuristic does not promise an optimum.
    """
    if not plan["complete"]:
        return None

    width = plan["roll_width_mm"]
    capacity = plan["roll_length_mm"]
    positions = plan["positions"]
    if not positions or sum(p["quantity"] for p in positions) > 20000:
        raise MaterialPlanInputError("Invalid optimization size")

    groups = {}
    for position in positions:
        length = position["planned_length_mm"]
        piece_width = position["planned_width_mm"]
        if not (0 < piece_width <= width and 0 < length <= capacity):
            raise MaterialPlanInputError("Piece exceeds roll dimensions")
        groups.setdefault(length, []).append(position)

    rows = []
    for length in sorted(groups, reverse=True):
        available = []
        ordered = sorted(
            groups[length],
            key=lambda p: (
                -p["planned_width_mm"], p["measurement_id"]
            ),
        )
        for position in ordered:
            piece_width = position["planned_width_mm"]
            for piece_number in range(1, position["quantity"] + 1):
                slot = bisect_left(available, (piece_width, -1))
                if slot == len(available):
                    row_id = len(rows)
                    rows.append({
                        "length_mm": length,
                        "occupied_width_mm": 0,
                        "pieces": [],
                    })
                    remaining_width = width
                else:
                    remaining_width, row_id = available.pop(slot)

                row = rows[row_id]
                row["pieces"].append({
                    "measurement_id": position["measurement_id"],
                    "measurement_version": position["measurement_version"],
                    "window_ref": position["window_ref"],
                    "piece_number": piece_number,
                    "x_mm": row["occupied_width_mm"],
                    "width_mm": piece_width,
                    "length_mm": length,
                    "orientation_degrees": position["orientation_degrees"],
                })
                row["occupied_width_mm"] += piece_width
                insort(
                    available,
                    (remaining_width - piece_width, row_id),
                )

    rolls = []
    available_lengths = []
    for row in rows:
        length = row["length_mm"]
        slot = bisect_left(available_lengths, (length, -1))
        if slot == len(available_lengths):
            roll_id = len(rolls)
            rolls.append({
                "number": roll_id + 1,
                "used_length_mm": 0,
                "placements": [],
                "free_rectangles": [],
            })
            remaining_length = capacity
        else:
            remaining_length, roll_id = available_lengths.pop(slot)

        roll = rolls[roll_id]
        offset = roll["used_length_mm"]
        for piece in row["pieces"]:
            placed = dict(piece)
            placed["y_mm"] = offset
            roll["placements"].append(placed)

        occupied = row["occupied_width_mm"]
        if occupied < width:
            roll["free_rectangles"].append({
                "x_mm": occupied,
                "y_mm": offset,
                "width_mm": width - occupied,
                "length_mm": length,
            })
        roll["used_length_mm"] += length
        insort(
            available_lengths,
            (remaining_length - length, roll_id),
        )

    used = sum(roll["used_length_mm"] for roll in rolls)
    previous = (len(plan["rolls"]), plan["used_length_mm"])
    candidate = (len(rolls), used)

    # Accept only when neither roll count nor used length increases,
    # and at least one of them improves.
    if (
        candidate[0] > previous[0]
        or candidate[1] > previous[1]
        or candidate == previous
    ):
        return None

    cut_area = sum(
        piece["width_mm"] * piece["length_mm"]
        for roll in rolls for piece in roll["placements"]
    )
    if cut_area != plan["cut_area_mm2"]:
        raise MaterialPlanInputError("Optimization area mismatch")

    return {
        "method": "equal_length_cross_position_best_fit",
        "rolls": rolls,
        "used_length_mm": used,
        "cut_area_mm2": cut_area,
        "used_roll_area_mm2": width * used,
        "offcut_area_mm2": width * used - cut_area,
        "saved_length_mm": plan["used_length_mm"] - used,
        "saved_roll_count": len(plan["rolls"]) - len(rolls),
    }
