
"""Measurement API tests with real HTTP and disposable PostgreSQL."""
import json
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from sprint342.measurements_v710_db_test import (
    MeasurementDatabaseTests, PROJECT,
)
api = None


class MeasurementHttpTests(MeasurementDatabaseTests):
    def setUp(self):
        super().setUp()
        global api
        from sprint342 import server_staging_v710
        api = server_staging_v710
        flags = patch.dict(
            "os.environ", {"IFC_V710_MEASUREMENTS_TEST_ONLY": "1"}
        )
        flags.start()
        self.addCleanup(flags.stop)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), api.Handler)
        self.httpd.daemon_threads = True
        self.addCleanup(self.close_http)
        self.thread = threading.Thread(
            target=self.httpd.serve_forever, daemon=True
        )
        self.thread.start()

    def close_http(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)

    def request(self, name, data, token=None, extra_headers=None):
        headers = {"Content-Type": "application/json"}
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        if extra_headers:
            headers.update(extra_headers)
        conn = HTTPConnection(
            "127.0.0.1", self.httpd.server_port, timeout=15
        )
        try:
            conn.request(
                "POST", api.BASE + name, json.dumps(data), headers
            )
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    def payload(self):
        return {
            "project_id": PROJECT,
            "window_ref": "HTTP-001",
            "location_label": "Fassade West",
            "width_mm": 1000,
            "height_mm": 1500,
            "quantity": 2,
            "reason": "Erfassung vor Ort",
        }

    def test_http_01_create_list_correct_and_history(self):
        data = self.payload()
        status, body = self.request("create", data, self.token)
        self.assertEqual(status, 201)
        row = body["measurement"]
        status, body = self.request(
            "list", {"project_id": PROJECT}, self.token
        )
        self.assertEqual(status, 200)
        self.assertEqual(len(body["measurements"]), 1)
        data.update({
            "measurement_id": row["id"],
            "expected_version": 1,
            "width_mm": 1100,
            "reason": "Breite nachgemessen",
        })
        status, body = self.request("correct", data, self.token)
        self.assertEqual(status, 200)
        self.assertEqual(body["measurement"]["version"], 2)
        status, body = self.request(
            "history",
            {"project_id": PROJECT, "measurement_id": row["id"]},
            self.token,
        )
        self.assertEqual(status, 200)
        self.assertEqual(len(body["history"]), 2)
        self.assertEqual(
            body["history"][1]["before_state"]["width_mm"], 1000
        )
        self.assertEqual(
            body["history"][1]["after_state"]["width_mm"], 1100
        )

    def test_http_02_missing_and_invalid_sessions(self):
        for token in (None, "invalid-session"):
            with self.subTest(token=token):
                status, body = self.request(
                    "list", {"project_id": PROJECT}, token
                )
                self.assertEqual(status, 401)
                self.assertEqual(body["code"], "unauthorized")

    def test_http_03_foreign_project_is_forbidden(self):
        data = self.payload()
        data["project_id"] = "PRJ-DEMO-002"
        status, body = self.request("create", data, self.token)
        self.assertEqual(status, 403)
        self.assertEqual(body["code"], "forbidden")

    def test_http_04_stale_version_returns_conflict(self):
        data = self.payload()
        status, body = self.request("create", data, self.token)
        self.assertEqual(status, 201)
        data.update({
            "measurement_id": body["measurement"]["id"],
            "expected_version": 1,
            "width_mm": 1100,
        })
        status, _ = self.request("correct", data, self.token)
        self.assertEqual(status, 200)
        status, body = self.request("correct", data, self.token)
        self.assertEqual(status, 409)
        self.assertEqual(body["code"], "measurement_conflict")

    def test_http_05_invalid_and_extra_fields(self):
        for change in ({"width_mm": True}, {"unexpected": "value"}):
            with self.subTest(change=change):
                data = self.payload()
                data.update(change)
                status, body = self.request("create", data, self.token)
                self.assertEqual(status, 400)
                self.assertEqual(body["code"], "invalid_data")
        self.assertEqual(
            self.measurements.list_measurements(self.token, PROJECT), []
        )

    def test_http_06_foreign_origin_is_rejected(self):
        status, body = self.request(
            "create", self.payload(), self.token,
            {"Origin": "https://foreign.example"}
        )
        self.assertEqual(status, 403)
        self.assertEqual(body["code"], "forbidden_origin")

    def test_http_07_requires_json_content_type(self):
        status, body = self.request(
            "create", self.payload(), self.token,
            {"Content-Type": "text/plain"}
        )
        self.assertEqual(status, 415)
        self.assertEqual(body["code"], "json_required")

    def test_http_08_requires_explicit_test_mode(self):
        with patch.dict(
            "os.environ", {"IFC_V710_MEASUREMENTS_TEST_ONLY": "0"}
        ):
            status, body = self.request(
                "list", {"project_id": PROJECT}, self.token
            )
        self.assertEqual(status, 404)
        self.assertEqual(body["code"], "unavailable")



    def test_http_09_film_assignment_and_correction(self):
        data = self.payload()
        data.update({
            "film_name": "Testfolie A",
            "mounting_side": "outside",
        })
        status, body = self.request("create", data, self.token)
        self.assertEqual(status, 201)
        row = body["measurement"]
        self.assertEqual(row["film_name"], "Testfolie A")
        self.assertEqual(row["mounting_side"], "outside")

        data.update({
            "measurement_id": row["id"],
            "expected_version": 1,
            "film_name": "Testfolie B",
            "mounting_side": "inside",
            "reason": "Folienplanung korrigiert",
        })
        status, body = self.request("correct", data, self.token)
        self.assertEqual(status, 200)
        self.assertEqual(body["measurement"]["version"], 2)

        status, body = self.request("history", {
            "project_id": PROJECT,
            "measurement_id": row["id"],
        }, self.token)
        self.assertEqual(status, 200)
        entry = body["history"][1]
        self.assertEqual(entry["before_state"]["film_name"], "Testfolie A")
        self.assertEqual(entry["after_state"]["film_name"], "Testfolie B")
        self.assertEqual(entry["before_state"]["mounting_side"], "outside")
        self.assertEqual(entry["after_state"]["mounting_side"], "inside")

    def test_http_10_invalid_film_fields_are_rejected(self):
        for change in (
            {"film_name": None},
            {"film_name": "x" * 161},
            {"mounting_side": None},
            {"mounting_side": "roof"},
        ):
            with self.subTest(change=change):
                data = self.payload()
                data.update(change)
                status, body = self.request("create", data, self.token)
                self.assertEqual(status, 400)
                self.assertEqual(body["code"], "invalid_data")
        self.assertEqual(
            self.measurements.list_measurements(self.token, PROJECT), []
        )

    def test_http_11_viewer_cannot_change_film(self):
        from sprint342.user_invitations_v78_db_test import PASSWORD
        status, body = self.request("create", self.payload(), self.token)
        self.assertEqual(status, 201)
        row = body["measurement"]
        self.assignments.set_project(
            self.admin, self.uid, PROJECT, "viewer"
        )
        self.token = self.auth.login(
            "einladung@ifc.example", PASSWORD
        )["token"]
        data = self.payload()
        data.update({
            "measurement_id": row["id"],
            "expected_version": 1,
            "film_name": "Nicht erlaubte Aenderung",
            "mounting_side": "inside",
        })
        status, body = self.request("correct", data, self.token)
        self.assertEqual(status, 403)
        self.assertEqual(body["code"], "forbidden")
        current = self.measurements.list_measurements(
            self.token, PROJECT
        )[0]
        self.assertEqual(current["film_name"], "")
        self.assertEqual(current["mounting_side"], "unassigned")
        self.assertEqual(current["version"], 1)


def main():
    names = [
        name for name in unittest.defaultTestLoader.getTestCaseNames(
            MeasurementHttpTests
        )
        if name.startswith("test_http_")
    ]
    if len(names) != 11:
        raise RuntimeError("Expected eleven HTTP tests")
    suite = unittest.TestSuite(
        MeasurementHttpTests(name) for name in names
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    success = (
        result.wasSuccessful() and result.testsRun == 11
        and not result.skipped and not result.expectedFailures
    )
    print("V7.10.8 Aufmass-HTTP-Tests: " +
          ("PASS (11/11)" if success else "FAIL"))
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
