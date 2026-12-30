"""Saved cutting plan API checks with HTTP and PostgreSQL."""
import json
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from sprint342.material_plans_v713_db_test import PlanDatabaseTests, FILM
from sprint342.measurements_v710_db_test import PROJECT
from sprint342.user_invitations_v78_db_test import PASSWORD


class PlanHttpTests(PlanDatabaseTests):
    def setUp(self):
        super().setUp()
        from sprint342 import server_staging_v713
        flags = patch.dict("os.environ", {
            "IFC_V710_MEASUREMENTS_TEST_ONLY": "1",
            "IFC_V711_MATERIAL_TEST_ONLY": "1",
            "IFC_V7111_SETTINGS_TEST_ONLY": "1",
            "IFC_V712_OPTIMIZATION_TEST_ONLY": "1",
            "IFC_V713_PLANS_TEST_ONLY": "1",
        })
        flags.start()
        self.addCleanup(flags.stop)
        self.httpd = ThreadingHTTPServer(
            ("127.0.0.1", 0), server_staging_v713.Handler
        )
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

    def plan_key(self):
        return {
            "project_id": PROJECT,
            "film_name": FILM,
            "mounting_side": "outside",
        }

    def save_payload(self, version=0, variant="optimized"):
        return {
            **self.plan_key(),
            "roll_width_mm": 1520,
            "roll_length_mm": 30500,
            "allowance_mm": 20,
            "orientation_state": self.plan_state(),
            "variant": variant,
            "expected_version": version,
        }

    def http_request(self, path, data, token=None, extra_headers=None):
        headers = {"Content-Type": "application/json"}
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        if extra_headers:
            headers.update(extra_headers)
        conn = HTTPConnection(
            "127.0.0.1", self.httpd.server_port, timeout=15
        )
        try:
            conn.request("POST", path, json.dumps(data), headers)
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    def saved_request(self, action, data, token=None, extra_headers=None):
        return self.http_request(
            "/api/v1/material/plans/" + action,
            data, token, extra_headers
        )

    def test_saved_http_01_save_and_reload(self):
        before = self.measurements.list_measurements(self.token, PROJECT)
        status, body = self.saved_request(
            "save", self.save_payload(), self.token
        )
        self.assertEqual(status, 200)
        saved = body["saved_plan"]
        self.assertEqual(saved["version"], 1)
        self.assertEqual(saved["variant"], "optimized")
        self.assertEqual(saved["plan_snapshot"]["used_length_mm"], 1040)
        status, body = self.saved_request(
            "load", self.plan_key(), self.token
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            body["saved_plan"]["plan_snapshot"], saved["plan_snapshot"]
        )
        self.assertFalse(body["saved_plan"]["requires_review"])
        self.assertEqual(
            self.measurements.list_measurements(self.token, PROJECT), before
        )

    def test_saved_http_02_archive_noop_and_conflict(self):
        data = self.save_payload()
        self.assertEqual(self.saved_request("save", data, self.token)[0], 200)
        data["expected_version"] = 1
        status, body = self.saved_request("save", data, self.token)
        self.assertEqual(status, 200)
        self.assertFalse(body["saved_plan"]["changed"])
        data["allowance_mm"] = 10
        status, body = self.saved_request("save", data, self.token)
        self.assertEqual(status, 200)
        self.assertEqual(body["saved_plan"]["version"], 2)
        status, body = self.saved_request("save", data, self.token)
        self.assertEqual(status, 409)
        status, body = self.saved_request(
            "load", {**self.plan_key(), "version": 1}, self.token
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["saved_plan"]["planning_input"]["allowance_mm"], 20)
        self.assertFalse(body["saved_plan"]["is_latest"])

    def test_saved_http_03_changed_measurement(self):
        data = self.save_payload()
        self.assertEqual(self.saved_request("save", data, self.token)[0], 200)
        row = self.plan_rows[0]
        self.measurements.correct(
            self.token, PROJECT, row["id"], row["version"],
            row["window_ref"], row["location_label"],
            1100, row["height_mm"], row["quantity"],
            "Aufmass nach gespeichertem Plan korrigiert"
        )
        data["expected_version"] = 1
        status, _ = self.saved_request("save", data, self.token)
        self.assertEqual(status, 409)
        status, body = self.saved_request("load", self.plan_key(), self.token)
        self.assertEqual(status, 200)
        self.assertTrue(body["saved_plan"]["requires_review"])
        self.assertEqual(
            body["saved_plan"]["changed_measurement_ids"], [row["id"]]
        )
        self.assertEqual(
            body["saved_plan"]["plan_snapshot"]["used_length_mm"], 1040
        )

    def test_saved_http_04_invalid_fields(self):
        for change in (
            {"expected_version": True},
            {"variant": "unknown"},
            {"roll_width_mm": 999},
            {"plan_snapshot": {"complete": True}},
        ):
            with self.subTest(change=change):
                data = self.save_payload()
                data.update(change)
                status, _ = self.saved_request("save", data, self.token)
                self.assertEqual(status, 400)
        for version in (True, 0, "1"):
            status, _ = self.saved_request(
                "load", {**self.plan_key(), "version": version}, self.token
            )
            self.assertEqual(status, 400)
        self.assertEqual(self.plan_count(), 0)

    def test_saved_http_05_session_and_flags(self):
        for token in (None, "invalid-session"):
            for action, data in (
                ("save", self.save_payload()), ("load", self.plan_key())
            ):
                status, _ = self.saved_request(action, data, token)
                self.assertEqual(status, 401)
        for flag in (
            "IFC_V713_PLANS_TEST_ONLY", "IFC_V710_MEASUREMENTS_TEST_ONLY"
        ):
            with patch.dict("os.environ", {flag: "0"}):
                status, _ = self.saved_request(
                    "load", self.plan_key(), self.token
                )
            self.assertEqual(status, 404)

    def test_saved_http_06_project_and_viewer_permissions(self):
        self.save_plan()
        data = self.plan_key()
        data["project_id"] = "PRJ-DEMO-002"
        self.assertEqual(
            self.saved_request("load", data, self.token)[0], 403
        )
        self.assignments.set_project(
            self.admin, self.uid, PROJECT, "viewer"
        )
        self.token = self.auth.login(
            "einladung@ifc.example", PASSWORD
        )["token"]
        self.assertEqual(
            self.saved_request("load", self.plan_key(), self.token)[0], 200
        )
        self.assertEqual(
            self.saved_request("save", self.save_payload(1), self.token)[0],
            403
        )

    def test_saved_http_07_origin_and_json(self):
        for headers, expected in (
            ({"Origin": "https://foreign.example"}, 403),
            ({"Content-Type": "text/plain"}, 415),
        ):
            status, _ = self.saved_request(
                "save", self.save_payload(), self.token, headers
            )
            self.assertEqual(status, expected)
        self.assertEqual(self.plan_count(), 0)

    def test_saved_http_08_existing_material_routes(self):
        data = {
            **self.plan_key(), "roll_width_mm": 1520,
            "roll_length_mm": 30500, "allowance_mm": 20,
            "allow_90_ids": [],
            "reverse_180_ids": [self.plan_rows[0]["id"]],
        }
        for path in ("/api/v1/material/plan", "/api/v1/material/optimize"):
            status, body = self.http_request(path, data, self.token)
            self.assertEqual(status, 200)
            self.assertTrue(body["plan"]["complete"])
            self.assertEqual(body["saved_plan_version"], 0)

        self.save_plan()
        for path in ("/api/v1/material/plan", "/api/v1/material/optimize"):
            status, body = self.http_request(path, data, self.token)
            self.assertEqual(status, 200)
            self.assertEqual(body["saved_plan_version"], 1)

        status, body = self.http_request(
            "/api/v1/material/settings/load", self.plan_key(), self.token
        )
        self.assertEqual(status, 200)
        self.assertFalse(body["settings"]["saved"])


def main():
    names = [
        name for name in unittest.defaultTestLoader.getTestCaseNames(
            PlanHttpTests
        )
        if name.startswith("test_saved_http_")
    ]
    if len(names) != 8:
        raise RuntimeError("Expected eight saved plan HTTP tests")
    suite = unittest.TestSuite(PlanHttpTests(name) for name in names)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    success = (
        result.wasSuccessful() and result.testsRun == 8
        and not result.skipped and not result.expectedFailures
    )
    print("V7.13 Zuschnittplan-HTTP-Tests: " +
          ("PASS (8/8)" if success else "FAIL"))
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
