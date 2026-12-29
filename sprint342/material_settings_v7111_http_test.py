"""Persistent material settings API integration tests."""
import json
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from sprint342.material_settings_v7111_db_test import SettingsDatabaseTests, PROJECT


class SettingsHttpTests(SettingsDatabaseTests):
    def setUp(self):
        super().setUp()
        from sprint342 import server_staging_v7111
        flags = patch.dict("os.environ", {
            "IFC_V710_MEASUREMENTS_TEST_ONLY": "1",
            "IFC_V7111_SETTINGS_TEST_ONLY": "1",
        })
        flags.start()
        self.addCleanup(flags.stop)
        self.httpd = ThreadingHTTPServer(
            ("127.0.0.1", 0), server_staging_v7111.Handler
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

    def key(self):
        return {
            "project_id": PROJECT,
            "film_name": "Testfolie",
            "mounting_side": "outside",
        }

    def payload(self):
        return dict(self.key(), **{
            "roll_width_mm": 1520, "roll_length_mm": 30500,
            "allowance_mm": 20,
            "orientation_state": self.orientation_state(),
            "expected_version": 0,
        })

    def request_settings(self, action, data, token=None):
        headers = {"Content-Type": "application/json"}
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        conn = HTTPConnection(
            "127.0.0.1", self.httpd.server_port, timeout=15
        )
        try:
            conn.request(
                "POST", "/api/v1/material/settings/" + action,
                json.dumps(data), headers
            )
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    def test_settings_http_01_save_and_reload(self):
        status, body = self.request_settings("save", self.payload(), self.token)
        self.assertEqual(status, 200)
        self.assertEqual(body["settings"]["version"], 1)
        status, body = self.request_settings("load", self.key(), self.token)
        self.assertEqual(status, 200)
        loaded = body["settings"]
        self.assertEqual(loaded["roll_width_mm"], 1520)
        self.assertEqual(loaded["allowance_mm"], 20)
        self.assertEqual(
            loaded["active_orientations"], {str(self.row["id"]): 180}
        )

    def test_settings_http_02_invalid_data(self):
        for change in (
            {"roll_width_mm": 999},
            {"allowance_mm": True},
            {"expected_version": -1},
            {"unexpected": "field"},
        ):
            with self.subTest(change=change):
                data = self.payload()
                data.update(change)
                status, body = self.request_settings("save", data, self.token)
                self.assertEqual(status, 400)
                self.assertEqual(body["code"], "invalid_data")
        self.assertEqual(self.history_count(), 0)

    def test_settings_http_03_old_version_returns_conflict(self):
        status, _ = self.request_settings("save", self.payload(), self.token)
        self.assertEqual(status, 200)
        data = self.payload()
        data["allowance_mm"] = 10
        status, body = self.request_settings("save", data, self.token)
        self.assertEqual(status, 409)
        self.assertEqual(body["code"], "measurement_conflict")
        self.assertEqual(self.load_settings()["allowance_mm"], 20)

    def test_settings_http_04_foreign_project_is_forbidden(self):
        for action, data in (("load", self.key()), ("save", self.payload())):
            data["project_id"] = "PRJ-DEMO-002"
            status, body = self.request_settings(action, data, self.token)
            self.assertEqual(status, 403)
            self.assertEqual(body["code"], "forbidden")

    def test_settings_http_05_requires_session_and_test_mode(self):
        for token in (None, "invalid-session"):
            status, body = self.request_settings("load", self.key(), token)
            self.assertEqual(status, 401)
            self.assertEqual(body["code"], "unauthorized")
        with patch.dict(
            "os.environ", {"IFC_V7111_SETTINGS_TEST_ONLY": "0"}
        ):
            status, body = self.request_settings("load", self.key(), self.token)
        self.assertEqual(status, 404)
        self.assertEqual(body["code"], "unavailable")

    def test_settings_http_06_viewer_can_load_but_not_save(self):
        from sprint342.user_invitations_v78_db_test import PASSWORD
        self.save_settings()
        self.assignments.set_project(
            self.admin, self.uid, PROJECT, "viewer"
        )
        self.token = self.auth.login(
            "einladung@ifc.example", PASSWORD
        )["token"]
        status, body = self.request_settings("load", self.key(), self.token)
        self.assertEqual(status, 200)
        self.assertTrue(body["settings"]["saved"])
        data = self.payload()
        data["expected_version"] = 1
        data["allowance_mm"] = 10
        status, body = self.request_settings("save", data, self.token)
        self.assertEqual(status, 403)
        self.assertEqual(body["code"], "forbidden")

    def test_settings_http_07_changed_measurement_requires_review(self):
        self.save_settings()
        row = self.row
        self.measurements.correct(
            self.token, PROJECT, row["id"], row["version"],
            row["window_ref"], row["location_label"],
            600, row["height_mm"], row["quantity"],
            "Aufmass nach gespeicherter Planung geaendert"
        )
        status, body = self.request_settings("load", self.key(), self.token)
        self.assertEqual(status, 200)
        settings = body["settings"]
        self.assertTrue(settings["requires_review"])
        self.assertEqual(settings["active_orientations"], {})
        self.assertEqual(settings["review_measurement_ids"], [row["id"]])
        data = self.payload()
        data["expected_version"] = 1
        status, body = self.request_settings("save", data, self.token)
        self.assertEqual(status, 409)
        self.assertEqual(body["code"], "measurement_conflict")


def main():
    names = [
        name for name in unittest.defaultTestLoader.getTestCaseNames(
            SettingsHttpTests
        )
        if name.startswith("test_settings_http_")
    ]
    if len(names) != 7:
        raise RuntimeError("Expected seven settings HTTP tests")
    suite = unittest.TestSuite(SettingsHttpTests(name) for name in names)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    success = (
        result.wasSuccessful() and result.testsRun == 7
        and not result.skipped and not result.expectedFailures
    )
    print("V7.11.1 Materialeinstellungen-HTTP-Tests: " +
          ("PASS (7/7)" if success else "FAIL"))
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
