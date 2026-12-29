"""Persistent material settings in a disposable PostgreSQL fixture."""
import unittest
from pathlib import Path

from sprint342.measurements_v710_db_test import MeasurementDatabaseTests, PROJECT
from sprint342.measurements_v710 import (
    MeasurementConflict, MeasurementForbidden,
)
from sprint342.material_settings_v7111 import MaterialSettingsV7111


class SettingsDatabaseTests(MeasurementDatabaseTests):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not cls.env.owns_fixture:
            raise RuntimeError("Owned disposable database required")
        migration = (
            Path(__file__).resolve().parent.parent
            / "database/migrations/009_material_settings_v7111.sql"
        )
        with cls.env.connect() as conn:
            conn.execute(migration.read_text())

    def setUp(self):
        super().setUp()
        self.row = self.measurements.create(
            self.token, PROJECT, "SETTINGS-001", "Fassade West",
            500, 1000, 5, "Gespeicherte Planung testen",
            film_name="Testfolie", mounting_side="outside"
        )
        self.settings = MaterialSettingsV7111(self.auth)

    def orientation_state(self):
        return {str(self.row["id"]): {
            "measurement_version": self.row["version"],
            "orientation": 180,
        }}

    def save_settings(self, version=0, allowance=20, state=None):
        return self.settings.save(
            self.token, PROJECT, "Testfolie", "outside",
            1520, 30500, allowance,
            self.orientation_state() if state is None else state, version
        )

    def load_settings(self):
        return self.settings.load(
            self.token, PROJECT, "Testfolie", "outside"
        )

    def history_count(self):
        with self.env.connect() as conn:
            return conn.execute(
                "SELECT count(*) FROM ifc_material_settings_history"
            ).fetchone()[0]

    def test_settings_01_save_and_reload_with_new_service(self):
        self.assertEqual(self.load_settings(), {"saved": False, "version": 0})
        saved = self.save_settings()
        self.assertTrue(saved["changed"])
        self.assertEqual(saved["version"], 1)
        loaded = MaterialSettingsV7111(self.auth).load(
            self.token, PROJECT, "Testfolie", "outside"
        )
        self.assertEqual(loaded["roll_width_mm"], 1520)
        self.assertEqual(loaded["roll_length_mm"], 30500)
        self.assertEqual(loaded["allowance_mm"], 20)
        self.assertEqual(
            loaded["active_orientations"], {str(self.row["id"]): 180}
        )
        self.assertFalse(loaded["requires_review"])
        self.assertEqual(self.history_count(), 1)

    def test_settings_02_no_change_keeps_version(self):
        self.save_settings()
        result = self.save_settings(version=1)
        self.assertFalse(result["changed"])
        self.assertEqual(result["version"], 1)
        self.assertEqual(self.history_count(), 1)

    def test_settings_03_old_settings_version_cannot_overwrite(self):
        self.save_settings()
        updated = self.save_settings(version=1, allowance=10)
        self.assertEqual(updated["version"], 2)
        with self.assertRaises(MeasurementConflict):
            self.save_settings(version=1, allowance=30)
        self.assertEqual(self.load_settings()["allowance_mm"], 10)
        self.assertEqual(self.history_count(), 2)

    def test_settings_04_changed_measurement_requires_review(self):
        self.save_settings()
        row = self.row
        self.measurements.correct(
            self.token, PROJECT, row["id"], row["version"],
            row["window_ref"], row["location_label"],
            600, row["height_mm"], row["quantity"],
            "Breite nach Planung korrigiert"
        )
        loaded = self.load_settings()
        self.assertTrue(loaded["requires_review"])
        self.assertEqual(loaded["active_orientations"], {})
        self.assertEqual(loaded["review_measurement_ids"], [row["id"]])
        with self.assertRaises(MeasurementConflict):
            self.save_settings(version=1)

    def test_settings_05_viewer_can_load_but_not_save(self):
        from sprint342.user_invitations_v78_db_test import PASSWORD
        self.save_settings()
        self.assignments.set_project(
            self.admin, self.uid, PROJECT, "viewer"
        )
        self.token = self.auth.login(
            "einladung@ifc.example", PASSWORD
        )["token"]
        self.assertTrue(self.load_settings()["saved"])
        with self.assertRaises(MeasurementForbidden):
            self.save_settings(version=1, allowance=10)
        self.assertEqual(self.load_settings()["allowance_mm"], 20)

    def test_settings_06_foreign_project_is_forbidden(self):
        with self.assertRaises(MeasurementForbidden):
            self.settings.load(
                self.token, "PRJ-DEMO-002", "Testfolie", "outside"
            )
        with self.assertRaises(MeasurementForbidden):
            self.settings.save(
                self.token, "PRJ-DEMO-002", "Testfolie", "outside",
                1520, 30500, 20, self.orientation_state(), 0
            )
        self.assertEqual(self.history_count(), 0)

    def test_settings_07_concurrent_creation_has_one_winner(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        barrier = Barrier(2)

        def attempt(allowance):
            barrier.wait(timeout=10)
            try:
                self.save_settings(allowance=allowance)
                return "saved"
            except MeasurementConflict:
                return "conflict"

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(attempt, (10, 20)))
        self.assertCountEqual(outcomes, ["saved", "conflict"])
        self.assertEqual(self.load_settings()["version"], 1)
        self.assertEqual(self.history_count(), 1)

    def test_settings_08_failure_rolls_back_settings_and_history(self):
        from unittest.mock import patch
        self.save_settings()
        original = self.settings._record_history

        def fail_after_history(*args):
            original(*args)
            raise RuntimeError("Simulated storage failure")

        with patch.object(
            self.settings, "_record_history", side_effect=fail_after_history
        ):
            with self.assertRaises(RuntimeError):
                self.save_settings(version=1, allowance=10)
        loaded = self.load_settings()
        self.assertEqual(loaded["version"], 1)
        self.assertEqual(loaded["allowance_mm"], 20)
        self.assertEqual(self.history_count(), 1)


def main():
    names = [
        name for name in unittest.defaultTestLoader.getTestCaseNames(
            SettingsDatabaseTests
        )
        if name.startswith("test_settings_")
    ]
    if len(names) != 8:
        raise RuntimeError("Expected eight material settings tests")
    suite = unittest.TestSuite(SettingsDatabaseTests(name) for name in names)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    success = (
        result.wasSuccessful() and result.testsRun == 8
        and not result.skipped and not result.expectedFailures
    )
    print("V7.11.1 Materialeinstellungen-Datenbanktests: " +
          ("PASS (8/8)" if success else "FAIL"))
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
