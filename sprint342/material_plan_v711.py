"""Cut dimensions and roll fit checks for measurement planning."""


class MaterialPlanInputError(ValueError):
    pass


def positive_integer(value, name, maximum):
    if type(value) is not int or not 1 <= value <= maximum:
        raise MaterialPlanInputError("Invalid " + name)
    return value


def cut_position(row, roll_width_mm, allowance_mm=20,
                 allow_90=False, roll_length_mm=30500):
    positive_integer(roll_width_mm, "roll width", 100000)
    positive_integer(roll_length_mm, "roll length", 1000000)
    if type(allowance_mm) is not int or not 0 <= allowance_mm <= 100:
        raise MaterialPlanInputError("Invalid edge allowance")
    if type(allow_90) is not bool:
        raise MaterialPlanInputError("Explicit rotation choice required")

    width = positive_integer(row["width_mm"], "width", 100000)
    height = positive_integer(row["height_mm"], "height", 100000)
    quantity = positive_integer(row["quantity"], "quantity", 10000)
    cut_width = width + 2 * allowance_mm
    cut_height = height + 2 * allowance_mm

    normal_fits = (
        cut_width <= roll_width_mm and cut_height <= roll_length_mm
    )
    rotated_fits = (
        cut_height <= roll_width_mm and cut_width <= roll_length_mm
    )
    rotated = not normal_fits and allow_90 and rotated_fits
    planned_width, planned_length = (
        (cut_height, cut_width) if rotated else (cut_width, cut_height)
    )
    fits = normal_fits or rotated

    return {
        "measurement_id": row["id"],
        "measurement_version": row["version"],
        "window_ref": row["window_ref"],
        "film_name": row.get("film_name", ""),
        "mounting_side": row.get("mounting_side", "unassigned"),
        "quantity": quantity,
        "allowance_per_edge_mm": allowance_mm,
        "cut_width_mm": cut_width,
        "cut_height_mm": cut_height,
        "planned_width_mm": planned_width,
        "planned_length_mm": planned_length,
        "rotated_90": rotated,
        "fits_roll": fits,
        "fits_only_with_90": not normal_fits and rotated_fits,
        "cut_area_mm2": cut_width * cut_height * quantity,
    }


def plan_group(rows, roll_width_mm, allowance_mm=20,
               roll_length_mm=30500, allow_90_ids=(),
               reverse_180_ids=()):
    rows = list(rows)
    positive_integer(roll_width_mm, "roll width", 100000)
    positive_integer(roll_length_mm, "roll length", 1000000)
    if not rows:
        raise MaterialPlanInputError("No measurement positions selected")
    if len(rows) > 2000 or sum(row["quantity"] for row in rows) > 20000:
        raise MaterialPlanInputError("Planning size limit exceeded")

    identities = [row["id"] for row in rows]
    if len(set(identities)) != len(identities):
        raise MaterialPlanInputError("Duplicate measurement positions")
    allow_90_ids = set(allow_90_ids)
    reverse_180_ids = set(reverse_180_ids)
    if not (allow_90_ids | reverse_180_ids) <= set(identities):
        raise MaterialPlanInputError("Unknown orientation position")
    if allow_90_ids & reverse_180_ids:
        raise MaterialPlanInputError("Choose either 90 permission or 180 alignment")

    groups = {
        (row.get("film_name", ""), row.get("mounting_side", "unassigned"))
        for row in rows
    }
    if len(groups) != 1:
        raise MaterialPlanInputError("Plan one film and mounting side at a time")
    film, side = next(iter(groups))
    if not film or side not in ("inside", "outside"):
        raise MaterialPlanInputError("Complete film and mounting side first")

    positions = [
        cut_position(
            row, roll_width_mm, allowance_mm,
            row["id"] in allow_90_ids, roll_length_mm
        )
        for row in rows
    ]
    blocked = [item for item in positions if not item["fits_roll"]]
    result = {
        "film_name": film, "mounting_side": side,
        "roll_width_mm": roll_width_mm,
        "roll_length_mm": roll_length_mm,
        "allowance_per_edge_mm": allowance_mm,
        "positions": positions, "blocked_positions": blocked,
        "complete": not blocked,
        "rolls": [], "used_length_mm": 0,
    }
    if blocked:
        return result

    rolls = []
    for item in positions:
        item["orientation_degrees"] = (
            180 if item["measurement_id"] in reverse_180_ids
            else 90 if item["rotated_90"] else 0
        )
        across = roll_width_mm // item["planned_width_mm"]
        remaining = item["quantity"]
        while remaining:
            count = min(across, remaining)
            length = item["planned_length_mm"]
            if not rolls or rolls[-1]["used_length_mm"] + length > roll_length_mm:
                rolls.append({
                    "number": len(rolls) + 1,
                    "used_length_mm": 0, "cut_rows": [],
                })
            roll = rolls[-1]
            roll["cut_rows"].append({
                "measurement_id": item["measurement_id"],
                "measurement_version": item["measurement_version"],
                "window_ref": item["window_ref"],
                "count": count,
                "width_each_mm": item["planned_width_mm"],
                "length_mm": length,
                "orientation_degrees": item["orientation_degrees"],
                "offset_mm": roll["used_length_mm"],
            })
            roll["used_length_mm"] += length
            remaining -= count

    result["rolls"] = rolls
    result["used_length_mm"] = sum(roll["used_length_mm"] for roll in rolls)
    result["cut_area_mm2"] = sum(item["cut_area_mm2"] for item in positions)
    result["used_roll_area_mm2"] = roll_width_mm * result["used_length_mm"]
    result["offcut_area_mm2"] = (
        result["used_roll_area_mm2"] - result["cut_area_mm2"]
    )
    return result


def plan_saved_measurements(auth, token, data):
    from sprint342.measurements_v710 import MeasurementsV710

    expected = {
        "project_id", "film_name", "mounting_side",
        "roll_width_mm", "roll_length_mm", "allowance_mm",
        "allow_90_ids", "reverse_180_ids",
    }
    if not isinstance(data, dict) or set(data) != expected:
        raise MaterialPlanInputError("Invalid planning fields")
    if data["roll_width_mm"] not in (915, 1520, 1810):
        raise MaterialPlanInputError("Unsupported roll width")
    positive_integer(data["roll_width_mm"], "roll width", 100000)
    positive_integer(data["roll_length_mm"], "roll length", 1000000)
    if type(data["allowance_mm"]) is not int or not 0 <= data["allowance_mm"] <= 100:
        raise MaterialPlanInputError("Invalid edge allowance")
    if not isinstance(data["film_name"], str) or not data["film_name"]:
        raise MaterialPlanInputError("Film selection required")
    if data["mounting_side"] not in ("inside", "outside"):
        raise MaterialPlanInputError("Mounting side required")
    for field in ("allow_90_ids", "reverse_180_ids"):
        values = data[field]
        if not isinstance(values, list) or len(values) > 2000:
            raise MaterialPlanInputError("Invalid orientation list")
        if any(type(value) is not int or value <= 0 for value in values):
            raise MaterialPlanInputError("Invalid orientation position")
        if len(set(values)) != len(values):
            raise MaterialPlanInputError("Duplicate orientation positions")

    rows = MeasurementsV710(auth).list_measurements(
        token, data["project_id"]
    )
    selected = [
        row for row in rows
        if row["film_name"] == data["film_name"]
        and row["mounting_side"] == data["mounting_side"]
    ]
    result = plan_group(
        selected, data["roll_width_mm"], data["allowance_mm"],
        data["roll_length_mm"], data["allow_90_ids"],
        data["reverse_180_ids"],
    )
    result["project_id"] = data["project_id"]
    result["excluded_position_count"] = len(rows) - len(selected)
    result["method"] = "same_position_rows_without_cross_position_optimization"
    return result
