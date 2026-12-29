"""Read-only material planning API for the test preview."""
import os
from urllib.parse import urlsplit

from sprint342 import server_staging_v710 as v710
from sprint342 import server_staging_v69 as v69
from sprint342.material_plan_v711 import (
    plan_saved_measurements, MaterialPlanInputError,
)
from sprint342.measurements_v710 import MeasurementInputError

PLAN_PATH = "/api/v1/material/plan"


class Handler(v710.Handler):
    def log_request(self, code="-", size="-"):
        if urlsplit(self.path).path == PLAN_PATH:
            self.log_message("Material planning request: %s", str(code))
            return
        return super().log_request(code, size)

    def do_POST(self):
        path = urlsplit(self.path).path
        if path != PLAN_PATH:
            return super().do_POST()
        if os.environ.get("IFC_V711_MATERIAL_TEST_ONLY") != "1":
            return self.measurement_error(404, "unavailable")
        return self.handle_measurement(path)

    def dispatch_measurement(self, path, token, auth):
        if path != PLAN_PATH:
            return super().dispatch_measurement(path, token, auth)
        data = self.read_json_object()
        if data is None:
            return
        try:
            result = plan_saved_measurements(auth, token, data)
        except MaterialPlanInputError as error:
            raise MeasurementInputError("Invalid material plan") from error
        return self.send_json(200, {
            "status": "ok",
            "plan": result,
        })
