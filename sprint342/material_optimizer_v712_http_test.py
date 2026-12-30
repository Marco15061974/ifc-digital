"""Optimization API checks with HTTP and disposable PostgreSQL."""
import json
import unittest
from http.client import HTTPConnection
from unittest.mock import patch

from sprint342.material_plan_v711_http_test import MaterialHttpTests
from sprint342.measurements_v710_db_test import PROJECT


class OptimizationHttpTests(MaterialHttpTests):
    def setUp(self):
        super().setUp()
        from sprint342 import server_staging_v712
        self.httpd.RequestHandlerClass = server_staging_v712.Handler
        flags = patch.dict(
            "os.environ", {"IFC_V712_OPTIMIZATION_TEST_ONLY": "1"}
        )
        flags.start()
        self.addCleanup(flags.stop)

    def optimize_request(self, data, token=None, extra_headers=None):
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
                "POST", "/api/v1/material/optimize",
                json.dumps(data), headers
            )
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    def pair(self):
        rows = []
        for reference, width in (("OPT-A", 1000), ("OPT-B", 400)):
            rows.append(self.measurements.create(
                self.token, PROJECT, reference, "Testbereich",
                width, 1000, 1, "Optimierung per HTTP testen",
                film_name="Optimierungsfolie", mounting_side="outside"
            ))
        data = self.payload()
        data["film_name"] = "Optimierungsfolie"
        data["reverse_180_ids"] = [rows[0]["id"]]
        return data, rows

    def test_optimization_01_savings_without_database_changes(self):
        data, rows = self.pair()
        before = self.measurements.list_measurements(self.token, PROJECT)
        histories = [
            self.measurements.history(self.token, PROJECT, row["id"])
            for row in rows
        ]
        status, body = self.optimize_request(data, self.token)
        self.assertEqual(status, 200)
        self.assertEqual(body["plan"]["used_length_mm"], 2080)
        optimized = body["optimization"]
        self.assertEqual(optimized["used_length_mm"], 1040)
        self.assertEqual(optimized["saved_length_mm"], 1040)
        self.assertEqual(body["plan"]["excluded_position_count"], 1)
        placements = optimized["rolls"][0]["placements"]
        self.assertEqual(len(placements), 2)
        self.assertEqual(
            {p["measurement_id"]: p["orientation_degrees"]
             for p in placements},
            {rows[0]["id"]: 180, rows[1]["id"]: 0},
        )
        self.assertEqual(
            self.measurements.list_measurements(self.token, PROJECT), before
        )
        self.assertEqual([
            self.measurements.history(self.token, PROJECT, row["id"])
            for row in rows
        ], histories)

    def test_optimization_02_no_improvement_returns_original(self):
        status, body = self.optimize_request(self.payload(), self.token)
        self.assertEqual(status, 200)
        self.assertIsNone(body["optimization"])
        self.assertEqual(body["plan"]["used_length_mm"], 3120)

    def test_optimization_03_invalid_inputs(self):
        for change in (
            {"roll_width_mm": 999},
            {"allowance_mm": True},
            {"allow_90_ids": [999999]},
            {"reverse_180_ids": [True]},
            {"unexpected": "field"},
        ):
            with self.subTest(change=change):
                data = self.payload()
                data.update(change)
                status, body = self.optimize_request(data, self.token)
                self.assertEqual(status, 400)
                self.assertEqual(body["code"], "invalid_data")

    def test_optimization_04_foreign_project(self):
        data = self.payload()
        data["project_id"] = "PRJ-DEMO-002"
        status, body = self.optimize_request(data, self.token)
        self.assertEqual(status, 403)
        self.assertEqual(body["code"], "forbidden")

    def test_optimization_05_session_and_feature_flags(self):
        for token in (None, "invalid-session"):
            status, body = self.optimize_request(self.payload(), token)
            self.assertEqual(status, 401)
            self.assertEqual(body["code"], "unauthorized")
        for flag in (
            "IFC_V712_OPTIMIZATION_TEST_ONLY",
            "IFC_V711_MATERIAL_TEST_ONLY",
            "IFC_V710_MEASUREMENTS_TEST_ONLY",
        ):
            with self.subTest(flag=flag):
                with patch.dict("os.environ", {flag: "0"}):
                    status, body = self.optimize_request(
                        self.payload(), self.token
                    )
                self.assertEqual(status, 404)
                self.assertEqual(body["code"], "unavailable")

    def test_optimization_06_origin_and_content_type(self):
        for headers, expected in (
            ({"Origin": "https://foreign.example"}, 403),
            ({"Content-Type": "text/plain"}, 415),
        ):
            status, _ = self.optimize_request(
                self.payload(), self.token, headers
            )
            self.assertEqual(status, expected)

    def test_optimization_07_blocked_piece(self):
        self.measurements.create(
            self.token, PROJECT, "BLOCKED-OPT", "",
            2000, 1000, 1, "Nicht passendes Teil testen",
            film_name="Zu breit", mounting_side="outside"
        )
        data = self.payload()
        data["film_name"] = "Zu breit"
        status, body = self.optimize_request(data, self.token)
        self.assertEqual(status, 200)
        self.assertFalse(body["plan"]["complete"])
        self.assertIsNone(body["optimization"])

    def test_optimization_08_viewer_can_read_comparison(self):
        from sprint342.user_invitations_v78_db_test import PASSWORD
        data, _ = self.pair()
        self.assignments.set_project(
            self.admin, self.uid, PROJECT, "viewer"
        )
        token = self.auth.login(
            "einladung@ifc.example", PASSWORD
        )["token"]
        status, body = self.optimize_request(data, token)
        self.assertEqual(status, 200)
        self.assertEqual(body["optimization"]["saved_length_mm"], 1040)


def main():
    names = [
        name for name in unittest.defaultTestLoader.getTestCaseNames(
            OptimizationHttpTests
        )
        if name.startswith("test_optimization_")
    ]
    if len(names) != 8:
        raise RuntimeError("Expected eight optimization HTTP tests")
    suite = unittest.TestSuite(OptimizationHttpTests(name) for name in names)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    success = (
        result.wasSuccessful() and result.testsRun == 8
        and not result.skipped and not result.expectedFailures
    )
    print("V7.12 Optimierungs-HTTP-Tests: " +
          ("PASS (8/8)" if success else "FAIL"))
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
