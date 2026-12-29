"""Persistent material planning settings API for the test preview."""
import os
from urllib.parse import urlsplit

from sprint342 import server_staging_v711 as v711
from sprint342 import server_staging_v69 as v69
from sprint342.material_settings_v7111 import MaterialSettingsV7111

LOAD_PATH = "/api/v1/material/settings/load"
SAVE_PATH = "/api/v1/material/settings/save"
SETTINGS_PATHS = {LOAD_PATH, SAVE_PATH}


class Handler(v711.Handler):
    def log_request(self, code="-", size="-"):
        if urlsplit(self.path).path in SETTINGS_PATHS:
            self.log_message("Material settings request: %s", str(code))
            return
        return super().log_request(code, size)

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in SETTINGS_PATHS:
            return super().do_POST()
        if os.environ.get("IFC_V7111_SETTINGS_TEST_ONLY") != "1":
            return self.measurement_error(404, "unavailable")
        return self.handle_measurement(path)

    def dispatch_measurement(self, path, token, auth):
        if path not in SETTINGS_PATHS:
            return super().dispatch_measurement(path, token, auth)
        data = self.read_json_object()
        if data is None:
            return
        expected = {"project_id", "film_name", "mounting_side"}
        if path == SAVE_PATH:
            expected |= {
                "roll_width_mm", "roll_length_mm", "allowance_mm",
                "orientation_state", "expected_version",
            }
        if set(data) != expected:
            return self.measurement_error(400, "invalid_data")
        if not isinstance(data["project_id"], str) or not isinstance(
            data["film_name"], str
        ):
            return self.measurement_error(400, "invalid_data")
        if not isinstance(data["mounting_side"], str):
            return self.measurement_error(400, "invalid_data")

        service = MaterialSettingsV7111(auth)
        key = (
            token, data["project_id"], data["film_name"], data["mounting_side"]
        )
        if path == LOAD_PATH:
            result = service.load(*key)
        else:
            result = service.save(
                *key,
                data["roll_width_mm"], data["roll_length_mm"],
                data["allowance_mm"], data["orientation_state"],
                data["expected_version"],
            )
        return self.send_json(200, {
            "status": "ok",
            "settings": result,
        })
