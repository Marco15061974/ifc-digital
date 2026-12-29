
"""Measurement integration tests using an isolated database."""
import unittest
from pathlib import Path

from sprint342.installer_profile_v795_db_test import (
    InstallerProfileDatabaseTests,
)
from sprint342.user_invitations_v78_db_test import PASSWORD
from sprint342.measurements_v710 import (
    MeasurementsV710, MeasurementConflict,
    MeasurementForbidden, MeasurementInputError,
)

PROJECT = "PRJ-DEMO-001"


class MeasurementDatabaseTests(InstallerProfileDatabaseTests):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not cls.env.owns_fixture:
            raise RuntimeError("Owned disposable database required")
        migration = (
            Path(__file__).resolve().parent.parent
            / "database/migrations/007_measurements_v710.sql"
        )
        with cls.env.connect() as conn:
            conn.execute(migration.read_text())
            conn.execute(
                (migration.parent / "008_measurement_film_v7108.sql").read_text()
            )

    def setUp(self):
        super().setUp()
        self.assignments.set_role(self.admin, self.uid, "installer")
        self.assignments.set_project(
            self.admin, self.uid, PROJECT, "editor"
        )
        self.token = self.auth.login(
            "einladung@ifc.example", PASSWORD
        )["token"]
        self.measurements = MeasurementsV710(self.auth)

    def create_measurement(self):
        return self.measurements.create(
            self.token, PROJECT, "F-001", "Fassade Nord",
            1200, 1500, 2, "Erstes Aufmass"
        )

    def correct_measurement(self, row, version=None):
        return self.measurements.correct(
            self.token, PROJECT, row["id"],
            row["version"] if version is None else version,
            "F-001", "Fassade Nord", 1250, 1500, 2,
            "Breite vor Ort nachgemessen"
        )

    def test_measurement_01_creation_and_history(self):
        row = self.create_measurement()
        self.assertEqual(row["version"], 1)
        self.assertEqual(row["area_m2"], "3.6")
        self.assertTrue(row["changed"])
        self.assertEqual(
            self.measurements.list_measurements(self.token, PROJECT),
            [
                {k: v for k, v in row.items() if k != "changed"}
            ]
        )
        history = self.measurements.history(
            self.token, PROJECT, row["id"]
        )
        self.assertEqual(len(history), 1)
        self.assertIsNone(history[0]["before_state"])
        self.assertEqual(history[0]["actor_user_id"], self.uid)
        self.assertEqual(history[0]["after_state"]["width_mm"], 1200)

    def test_measurement_02_correction_keeps_old_values(self):
        row = self.create_measurement()
        updated = self.correct_measurement(row)
        self.assertEqual(updated["version"], 2)
        self.assertEqual(updated["width_mm"], 1250)
        self.assertEqual(updated["area_m2"], "3.75")
        history = self.measurements.history(
            self.token, PROJECT, row["id"]
        )
        self.assertEqual(len(history), 2)
        self.assertEqual(history[1]["before_state"]["width_mm"], 1200)
        self.assertEqual(history[1]["after_state"]["width_mm"], 1250)
        self.assertEqual(
            history[1]["reason"], "Breite vor Ort nachgemessen"
        )

    def test_measurement_03_stale_version_is_rejected(self):
        row = self.create_measurement()
        self.correct_measurement(row)
        with self.assertRaises(MeasurementConflict):
            self.correct_measurement(row)
        self.assertEqual(len(self.measurements.history(
            self.token, PROJECT, row["id"]
        )), 2)

    def test_measurement_04_foreign_project_is_denied(self):
        row = self.create_measurement()
        with self.assertRaises(MeasurementForbidden):
            self.measurements.list_measurements(
                self.token, "PRJ-DEMO-002"
            )
        with self.assertRaises(MeasurementForbidden):
            self.measurements.history(
                self.token, "PRJ-DEMO-002", row["id"]
            )
        with self.assertRaises(MeasurementForbidden):
            self.measurements.create(
                self.token, "PRJ-DEMO-002", "F-002", "",
                1000, 1000, 1, "Neues Aufmass"
            )

    def test_measurement_05_viewer_can_read_but_not_correct(self):
        row = self.create_measurement()
        self.assignments.set_project(
            self.admin, self.uid, PROJECT, "viewer"
        )
        self.token = self.auth.login(
            "einladung@ifc.example", PASSWORD
        )["token"]
        self.assertEqual(len(
            self.measurements.list_measurements(self.token, PROJECT)
        ), 1)
        self.assertEqual(len(self.measurements.history(
            self.token, PROJECT, row["id"]
        )), 1)
        with self.assertRaises(MeasurementForbidden):
            self.correct_measurement(row)
        with self.assertRaises(MeasurementForbidden):
            self.create_measurement()

    def test_measurement_06_invalid_dimensions_are_rejected(self):
        for width in (0, -1, True, 1.5, "1200", 100001):
            with self.subTest(width=width):
                with self.assertRaises(MeasurementInputError):
                    self.measurements.create(
                        self.token, PROJECT, "F-001", "",
                        width, 1500, 1, "Erstes Aufmass"
                    )
        self.assertEqual(
            self.measurements.list_measurements(self.token, PROJECT),
            []
        )

    def test_measurement_07_duplicate_reference_is_rejected(self):
        row = self.create_measurement()
        with self.assertRaises(MeasurementConflict):
            self.create_measurement()
        self.assertEqual(len(
            self.measurements.list_measurements(self.token, PROJECT)
        ), 1)
        self.assertEqual(len(self.measurements.history(
            self.token, PROJECT, row["id"]
        )), 1)

    def test_measurement_08_unchanged_values_keep_version(self):
        row = self.create_measurement()
        result = self.measurements.correct(
            self.token, PROJECT, row["id"], row["version"],
            "F-001", "Fassade Nord", 1200, 1500, 2,
            "Werte vor Ort bestaetigt"
        )
        self.assertFalse(result["changed"])
        self.assertEqual(result["version"], 1)
        self.assertEqual(len(self.measurements.history(
            self.token, PROJECT, row["id"]
        )), 1)

    def test_measurement_09_error_rolls_back_everything(self):
        from unittest.mock import patch
        row = self.create_measurement()
        original = self.measurements._history

        def fail_after_history(*args):
            original(*args)
            raise RuntimeError("Simulated storage failure")

        with patch.object(
            self.measurements, "_history", side_effect=fail_after_history
        ):
            with self.assertRaises(RuntimeError):
                self.correct_measurement(row)
        current = self.measurements.list_measurements(
            self.token, PROJECT
        )[0]
        self.assertEqual(current["width_mm"], 1200)
        self.assertEqual(current["version"], 1)
        self.assertEqual(len(self.measurements.history(
            self.token, PROJECT, row["id"]
        )), 1)

    def test_measurement_10_history_cannot_be_modified(self):
        import psycopg
        row = self.create_measurement()
        statements = (
            "UPDATE ifc_measurement_history SET reason='Changed' "
            "WHERE measurement_id=%s",
            "DELETE FROM ifc_measurement_history "
            "WHERE measurement_id=%s",
        )
        for statement in statements:
            with self.subTest(statement=statement):
                with self.assertRaises(
                    psycopg.errors.ObjectNotInPrerequisiteState
                ):
                    with self.env.connect() as conn:
                        conn.execute(statement, (row["id"],))
        self.assertEqual(len(self.measurements.history(
            self.token, PROJECT, row["id"]
        )), 1)

    def test_measurement_11_concurrent_corrections(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        row = self.create_measurement()
        barrier = Barrier(2)

        def attempt(width):
            barrier.wait(timeout=10)
            try:
                self.measurements.correct(
                    self.token, PROJECT, row["id"], 1,
                    "F-001", "Fassade Nord", width, 1500, 2,
                    "Breite erneut gemessen"
                )
                return "saved"
            except MeasurementConflict:
                return "conflict"

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, (1250, 1300)))
        self.assertCountEqual(results, ["saved", "conflict"])
        current = self.measurements.list_measurements(
            self.token, PROJECT
        )[0]
        self.assertEqual(current["version"], 2)
        self.assertIn(current["width_mm"], (1250, 1300))
        self.assertEqual(len(self.measurements.history(
            self.token, PROJECT, row["id"]
        )), 2)



    def test_measurement_12_film_creation_and_history(self):
        row = self.measurements.create(
            self.token, PROJECT, "FILM-001", "Fassade Nord",
            1200, 1500, 2, "Folie beim Aufmass festgelegt",
            film_name="3M Prestige 70 Exterior", mounting_side="outside"
        )
        self.assertEqual(row["film_name"], "3M Prestige 70 Exterior")
        self.assertEqual(row["mounting_side"], "outside")
        self.assertEqual(row["version"], 1)
        history = self.measurements.history(self.token, PROJECT, row["id"])
        self.assertEqual(
            history[0]["after_state"]["film_name"], row["film_name"]
        )
        self.assertEqual(
            history[0]["after_state"]["mounting_side"], "outside"
        )

    def test_measurement_13_assignment_correction_is_versioned(self):
        row = self.create_measurement()
        self.assertEqual(row["film_name"], "")
        self.assertEqual(row["mounting_side"], "unassigned")
        updated = self.measurements.correct(
            self.token, PROJECT, row["id"], 1,
            row["window_ref"], row["location_label"],
            row["width_mm"], row["height_mm"], row["quantity"],
            "Folienzuordnung nach Planung",
            film_name="Milchglasfolie", mounting_side="inside"
        )
        self.assertEqual(updated["version"], 2)
        self.assertEqual(updated["area_m2"], row["area_m2"])
        history = self.measurements.history(self.token, PROJECT, row["id"])
        self.assertEqual(history[1]["before_state"]["film_name"], "")
        self.assertEqual(
            history[1]["before_state"]["mounting_side"], "unassigned"
        )
        self.assertEqual(
            history[1]["after_state"]["film_name"], "Milchglasfolie"
        )
        self.assertEqual(
            history[1]["after_state"]["mounting_side"], "inside"
        )

    def test_measurement_14_omitted_assignment_is_preserved(self):
        row = self.measurements.create(
            self.token, PROJECT, "F-001", "Fassade Nord",
            1200, 1500, 2, "Folie festgelegt",
            film_name="Testfolie", mounting_side="outside"
        )
        updated = self.correct_measurement(row)
        self.assertEqual(updated["film_name"], "Testfolie")
        self.assertEqual(updated["mounting_side"], "outside")
        unchanged = self.measurements.correct(
            self.token, PROJECT, row["id"], updated["version"],
            "F-001", "Fassade Nord", 1250, 1500, 2,
            "Zuordnung erneut geprueft",
            film_name="Testfolie", mounting_side="outside"
        )
        self.assertFalse(unchanged["changed"])
        self.assertEqual(unchanged["version"], updated["version"])

    def test_measurement_15_invalid_assignment_is_rejected(self):
        for film, side in (
            ("x" * 161, "inside"),
            ("Folie\nmit Umbruch", "inside"),
            ("Testfolie", "roof"),
            ("Testfolie", True),
        ):
            with self.subTest(film=film, side=side):
                with self.assertRaises(MeasurementInputError):
                    self.measurements.create(
                        self.token, PROJECT, "FILM-INVALID", "",
                        1000, 1000, 1, "Ungueltige Zuordnung",
                        film_name=film, mounting_side=side
                    )
        self.assertEqual(
            self.measurements.list_measurements(self.token, PROJECT), []
        )


def main():
    names = [
        name for name in unittest.defaultTestLoader.getTestCaseNames(
            MeasurementDatabaseTests
        )
        if name.startswith("test_measurement_")
    ]
    if len(names) != 15:
        raise RuntimeError("Expected fifteen measurement tests")
    suite = unittest.TestSuite(
        MeasurementDatabaseTests(name) for name in names
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    success = (
        result.wasSuccessful() and result.testsRun == 15
        and not result.skipped and not result.expectedFailures
    )
    print("V7.10.8 Aufmass-Datenbanktests: " +
          ("PASS (15/15)" if success else "FAIL"))
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
