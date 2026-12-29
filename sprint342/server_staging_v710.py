
"""V7.10 measurement API, explicitly enabled for testing only."""
import logging
import os
from urllib.parse import urlsplit

import psycopg

from sprint342 import server_staging_v79 as v79
from sprint342 import server_staging_v69 as v69
from sprint342.measurements_v710 import (
    MeasurementsV710, MeasurementInputError,
    MeasurementConflict, MeasurementForbidden,
)

BASE = "/api/v1/measurements/"
PATHS = {BASE + name for name in (
    "list", "history", "create", "correct"
)}


class Handler(v79.Handler):
    def log_request(self, code="-", size="-"):
        if urlsplit(self.path).path in PATHS:
            self.log_message("Measurement request: %s", str(code))
            return
        return super().log_request(code, size)

    def measurement_error(self, status, code):
        return self.send_json(status, {
            "status": "error",
            "code": code,
            "message": "Measurement request not completed",
        })

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in PATHS:
            return super().do_POST()
        return self.handle_measurement(path)

    def handle_measurement(self, path):
        if os.environ.get("IFC_V710_MEASUREMENTS_TEST_ONLY") != "1":
            return self.measurement_error(404, "unavailable")

        origin = self.headers.get("Origin")
        host = self.headers.get("Host", "")
        if origin is not None and origin not in (
            "http://" + host, "https://" + host
        ):
            return self.measurement_error(403, "forbidden_origin")

        content_type = self.headers.get("Content-Type", "")
        if content_type.split(";")[0].strip().lower() != "application/json":
            return self.measurement_error(415, "json_required")

        token = self.bearer()
        if not token:
            return self.measurement_error(401, "unauthorized")

        try:
            auth = v69.authentication_service()
            if auth.authenticate(token) is None:
                return self.measurement_error(401, "unauthorized")
            return self.dispatch_measurement(path, token, auth)
        except MeasurementForbidden as exc:
            unauthorized = str(exc) == "Invalid session"
            return self.measurement_error(
                401 if unauthorized else 403,
                "unauthorized" if unauthorized else "forbidden",
            )
        except MeasurementInputError:
            return self.measurement_error(400, "invalid_data")
        except MeasurementConflict:
            return self.measurement_error(409, "measurement_conflict")
        except (psycopg.Error, RuntimeError, ValueError, TypeError, KeyError):
            logging.error("V7.10 measurement service unavailable")
            return self.measurement_error(503, "unavailable")

    def dispatch_measurement(self, path, token, auth):
        data = self.read_json_object()
        if data is None:
            return

        value_fields = {
            "window_ref", "location_label", "width_mm",
            "height_mm", "quantity", "reason",
        }
        expected = {
            BASE + "list": {"project_id"},
            BASE + "history": {"project_id", "measurement_id"},
            BASE + "create": {"project_id"} | value_fields,
            BASE + "correct": {
                "project_id", "measurement_id", "expected_version",
            } | value_fields,
        }[path]
        optional_fields = {"film_name", "mounting_side"} if path in (
            BASE + "create", BASE + "correct"
        ) else set()
        if not expected <= set(data) or set(data) - expected - optional_fields:
            return self.measurement_error(400, "invalid_data")
        if "film_name" in data and not isinstance(data["film_name"], str):
            return self.measurement_error(400, "invalid_data")
        if "mounting_side" in data and (
            not isinstance(data["mounting_side"], str)
            or data["mounting_side"] not in ("unassigned", "inside", "outside")
        ):
            return self.measurement_error(400, "invalid_data")

        service = MeasurementsV710(auth)
        project_id = data["project_id"]

        if path == BASE + "list":
            result = service.list_measurements(token, project_id)
            response_key = "measurements"
        elif path == BASE + "history":
            result = service.history(
                token, project_id, data["measurement_id"]
            )
            response_key = "history"
        else:
            values = (
                data["window_ref"], data["location_label"],
                data["width_mm"], data["height_mm"],
                data["quantity"], data["reason"],
            )
            if path == BASE + "create":
                result = service.create(
                    token, project_id, *values,
                    film_name=data.get("film_name", ""),
                    mounting_side=data.get("mounting_side", "unassigned"),
                )
            else:
                result = service.correct(
                    token, project_id, data["measurement_id"],
                    data["expected_version"], *values,
                    film_name=data.get("film_name"),
                    mounting_side=data.get("mounting_side"),
                )
            response_key = "measurement"

        return self.send_json(
            201 if path == BASE + "create" else 200,
            {"status": "ok", response_key: result},
        )
