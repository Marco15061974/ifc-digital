"""Versioned cutting plan API for the test preview."""
import os
from urllib.parse import urlsplit

from sprint342 import server_staging_v712 as v712
from sprint342 import server_staging_v69 as v69
from sprint342.material_plans_v713 import MaterialPlansV713

LOAD_PATH = "/api/v1/material/plans/load"
SAVE_PATH = "/api/v1/material/plans/save"
LIST_PATH = "/api/v1/material/plans/list"
PLAN_PATHS = {LOAD_PATH, SAVE_PATH, LIST_PATH}


class Handler(v712.Handler):
    def log_request(self, code="-", size="-"):
        if urlsplit(self.path).path in PLAN_PATHS:
            self.log_message("Saved cutting plan request: %s", str(code))
            return
        return super().log_request(code, size)

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in PLAN_PATHS:
            return super().do_POST()
        if os.environ.get("IFC_V713_PLANS_TEST_ONLY") != "1":
            return self.measurement_error(404, "unavailable")
        return self.handle_measurement(path)

    def dispatch_measurement(self, path, token, auth):
        if path in ("/api/v1/material/plan", "/api/v1/material/optimize"):
            from sprint342.material_plan_v711 import (
                plan_saved_measurements, MaterialPlanInputError,
            )
            from sprint342.material_optimizer_v712 import optimized_layout
            from sprint342.measurements_v710 import MeasurementInputError

            data = self.read_json_object()
            if data is None:
                return
            try:
                baseline = plan_saved_measurements(auth, token, data)
                optimization = (
                    optimized_layout(baseline)
                    if path.endswith("/optimize") else None
                )
            except MaterialPlanInputError as error:
                raise MeasurementInputError("Invalid material plan") from error

            service = MaterialPlansV713(auth)
            _, key = service._key(
                token, baseline["project_id"], baseline["film_name"],
                baseline["mounting_side"], "measurements.read"
            )
            with auth.connect() as conn:
                version = conn.execute(
                    "SELECT COALESCE(MAX(version),0) "
                    "FROM ifc_material_plan_versions "
                    "WHERE project_id=%s AND film_name=%s AND mounting_side=%s",
                    key
                ).fetchone()[0]
            service._key(token, *key, "measurements.read")
            response = {
                "status": "ok",
                "plan": baseline,
                "saved_plan_version": version,
            }
            if path.endswith("/optimize"):
                response["optimization"] = optimization
            return self.send_json(200, response)

        if path not in PLAN_PATHS:
            return super().dispatch_measurement(path, token, auth)
        data = self.read_json_object()
        if data is None:
            return

        key_fields = {"project_id", "film_name", "mounting_side"}
        if path == LIST_PATH:
            if set(data) not in (key_fields, key_fields | {"before_version"}):
                return self.measurement_error(400, "invalid_data")
        elif path == LOAD_PATH:
            if set(data) not in (key_fields, key_fields | {"version"}):
                return self.measurement_error(400, "invalid_data")
        else:
            expected = key_fields | {
                "roll_width_mm", "roll_length_mm", "allowance_mm",
                "orientation_state", "variant", "expected_version",
            }
            if set(data) != expected:
                return self.measurement_error(400, "invalid_data")

        if any(not isinstance(data[name], str) for name in key_fields):
            return self.measurement_error(400, "invalid_data")

        service = MaterialPlansV713(auth)
        key = (
            token, data["project_id"],
            data["film_name"], data["mounting_side"],
        )
        if path == LIST_PATH:
            saved = service.list_versions(
                *key, before_version=data.get("before_version")
            )
        elif path == LOAD_PATH:
            saved = service.load(*key, version=data.get("version"))
        else:
            saved = service.save(
                *key,
                data["roll_width_mm"],
                data["roll_length_mm"],
                data["allowance_mm"],
                data["orientation_state"],
                data["variant"],
                data["expected_version"],
            )

        return self.send_json(200, {
            "status": "ok",
            "saved_plan": saved,
        })
