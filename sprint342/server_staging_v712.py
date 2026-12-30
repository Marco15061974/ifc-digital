"""Optional material optimization API for the test preview."""
import os
from urllib.parse import urlsplit

from sprint342 import server_staging_v7111 as v7111
from sprint342 import server_staging_v69 as v69
from sprint342.material_plan_v711 import (
    plan_saved_measurements, MaterialPlanInputError,
)
from sprint342.material_optimizer_v712 import optimized_layout
from sprint342.measurements_v710 import MeasurementInputError

OPTIMIZE_PATH = "/api/v1/material/optimize"


class Handler(v7111.Handler):
    def log_request(self, code="-", size="-"):
        if urlsplit(self.path).path == OPTIMIZE_PATH:
            self.log_message("Material optimization request: %s", str(code))
            return
        return super().log_request(code, size)

    def do_POST(self):
        path = urlsplit(self.path).path
        if path != OPTIMIZE_PATH:
            return super().do_POST()
        required_flags = (
            "IFC_V711_MATERIAL_TEST_ONLY",
            "IFC_V712_OPTIMIZATION_TEST_ONLY",
        )
        if any(os.environ.get(flag) != "1" for flag in required_flags):
            return self.measurement_error(404, "unavailable")
        return self.handle_measurement(path)

    def dispatch_measurement(self, path, token, auth):
        if path != OPTIMIZE_PATH:
            return super().dispatch_measurement(path, token, auth)
        data = self.read_json_object()
        if data is None:
            return

        try:
            baseline = plan_saved_measurements(auth, token, data)
            optimization = optimized_layout(baseline)
        except MaterialPlanInputError as error:
            raise MeasurementInputError(
                "Invalid material optimization"
            ) from error

        return self.send_json(200, {
            "status": "ok",
            "plan": baseline,
            "optimization": optimization,
        })
