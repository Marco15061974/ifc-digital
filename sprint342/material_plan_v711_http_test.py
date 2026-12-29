"""Material planning API checks with real HTTP and PostgreSQL."""
import json
import unittest
from http.client import HTTPConnection
from unittest.mock import patch

from sprint342.measurements_v710_http_db_test import MeasurementHttpTests
from sprint342.measurements_v710_db_test import PROJECT


class MaterialHttpTests(MeasurementHttpTests):
    def setUp(self):
        super().setUp()
        from sprint342 import server_staging_v711
        self.httpd.RequestHandlerClass = server_staging_v711.Handler
        flags = patch.dict(
            "os.environ", {"IFC_V711_MATERIAL_TEST_ONLY": "1"}
        )
        flags.start()
        self.addCleanup(flags.stop)
        self.row = self.measurements.create(
            self.token, PROJECT, "PLAN-001", "Fassade West",
            500, 1000, 5, "Materialplanung testen",
            film_name="Testfolie", mounting_side="outside"
        )

    def payload(self):
        return {
            "project_id": PROJECT,
            "film_name": "Testfolie",
            "mounting_side": "outside",
            "roll_width_mm": 1520,
            "roll_length_mm": 30500,
            "allowance_mm": 20,
            "allow_90_ids": [],
            "reverse_180_ids": [],
        }

    def plan_request(self, data, token=None):
        headers = {"Content-Type": "application/json"}
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        conn = HTTPConnection(
            "127.0.0.1", self.httpd.server_port, timeout=15
        )
        try:
            conn.request(
                "POST", "/api/v1/material/plan",
                json.dumps(data), headers
            )
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    def test_material_01_plan_uses_saved_measurements(self):
        before = self.measurements.list_measurements(self.token, PROJECT)
        history = self.measurements.history(
            self.token, PROJECT, self.row["id"]
        )
        status, body = self.plan_request(self.payload(), self.token)
        self.assertEqual(status, 200)
        plan = body["plan"]
        self.assertTrue(plan["complete"])
        self.assertEqual(plan["used_length_mm"], 3120)
        self.assertEqual(plan["positions"][0]["cut_width_mm"], 540)
        self.assertEqual(plan["positions"][0]["cut_height_mm"], 1040)
        self.assertEqual(
            self.measurements.list_measurements(self.token, PROJECT), before
        )
        self.assertEqual(self.measurements.history(
            self.token, PROJECT, self.row["id"]
        ), history)

    def test_material_02_explicit_180_alignment(self):
        data = self.payload()
        data["reverse_180_ids"] = [self.row["id"]]
        status, body = self.plan_request(data, self.token)
        self.assertEqual(status, 200)
        line = body["plan"]["rolls"][0]["cut_rows"][0]
        self.assertEqual(line["orientation_degrees"], 180)
        self.assertEqual(line["width_each_mm"], 540)
        self.assertEqual(line["length_mm"], 1040)

    def test_material_03_invalid_and_unknown_fields(self):
        for change in (
            {"roll_width_mm": 999},
            {"allowance_mm": True},
            {"allow_90_ids": [999999]},
            {"reverse_180_ids": [True]},
            {"width_mm": 1},
        ):
            with self.subTest(change=change):
                data = self.payload()
                data.update(change)
                status, body = self.plan_request(data, self.token)
                self.assertEqual(status, 400)
                self.assertEqual(body["code"], "invalid_data")

    def test_material_04_foreign_project_is_forbidden(self):
        data = self.payload()
        data["project_id"] = "PRJ-DEMO-002"
        status, body = self.plan_request(data, self.token)
        self.assertEqual(status, 403)
        self.assertEqual(body["code"], "forbidden")

    def test_material_05_requires_valid_session_and_test_mode(self):
        for token in (None, "invalid-session"):
            with self.subTest(token=token):
                status, body = self.plan_request(self.payload(), token)
                self.assertEqual(status, 401)
                self.assertEqual(body["code"], "unauthorized")
        with patch.dict(
            "os.environ", {"IFC_V711_MATERIAL_TEST_ONLY": "0"}
        ):
            status, body = self.plan_request(self.payload(), self.token)
        self.assertEqual(status, 404)
        self.assertEqual(body["code"], "unavailable")

    def test_material_06_blocked_cut_and_explicit_rotation(self):
        row = self.measurements.create(
            self.token, PROJECT, "WIDE-001", "Fassade West",
            1600, 1000, 1, "Breites Teil fuer Planung",
            film_name="Breite Testfolie", mounting_side="outside"
        )
        data = self.payload()
        data["film_name"] = "Breite Testfolie"
        status, body = self.plan_request(data, self.token)
        self.assertEqual(status, 200)
        plan = body["plan"]
        self.assertFalse(plan["complete"])
        self.assertEqual(plan["rolls"], [])
        self.assertEqual(len(plan["blocked_positions"]), 1)
        self.assertTrue(plan["positions"][0]["fits_only_with_90"])

        data["allow_90_ids"] = [row["id"]]
        status, body = self.plan_request(data, self.token)
        self.assertEqual(status, 200)
        self.assertTrue(body["plan"]["complete"])
        line = body["plan"]["rolls"][0]["cut_rows"][0]
        self.assertEqual(line["orientation_degrees"], 90)
        self.assertEqual(line["width_each_mm"], 1040)
        self.assertEqual(line["length_mm"], 1640)

    def test_material_07_different_assignments_are_excluded(self):
        self.create_measurement()
        self.measurements.create(
            self.token, PROJECT, "OTHER-001", "",
            1000, 1000, 1, "Andere Folie separat",
            film_name="Andere Folie", mounting_side="inside"
        )
        status, body = self.plan_request(self.payload(), self.token)
        self.assertEqual(status, 200)
        plan = body["plan"]
        self.assertEqual(plan["excluded_position_count"], 2)
        self.assertEqual(len(plan["positions"]), 1)
        self.assertEqual(
            plan["positions"][0]["measurement_id"], self.row["id"]
        )
        self.assertEqual(plan["used_length_mm"], 3120)


def main():
    names = [
        name for name in unittest.defaultTestLoader.getTestCaseNames(
            MaterialHttpTests
        )
        if name.startswith("test_material_")
    ]
    if len(names) != 7:
        raise RuntimeError("Expected seven material HTTP tests")
    suite = unittest.TestSuite(MaterialHttpTests(name) for name in names)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    success = (
        result.wasSuccessful() and result.testsRun == 7
        and not result.skipped and not result.expectedFailures
    )
    print("V7.11 Material-HTTP-Tests: " +
          ("PASS (7/7)" if success else "FAIL"))
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
