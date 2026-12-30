"""Saved cutting plans in an owned disposable database."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

import psycopg

from sprint342.material_settings_v7111_db_test import SettingsDatabaseTests
from sprint342.material_plans_v713 import MaterialPlansV713
from sprint342.measurements_v710_db_test import PROJECT
from sprint342.measurements_v710 import (
    MeasurementConflict, MeasurementForbidden,
)
from sprint342.user_invitations_v78_db_test import PASSWORD

FILM = "Planfolie"


class PlanDatabaseTests(SettingsDatabaseTests):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not cls.env.owns_fixture:
            raise RuntimeError("Owned disposable database required")
        migration = (
            Path(__file__).resolve().parent.parent
            / "database/migrations/010_material_plans_v713.sql"
        )
        with cls.env.connect() as conn:
            conn.execute(migration.read_text())

    def setUp(self):
        super().setUp()
        self.plans = MaterialPlansV713(self.auth)
        self.plan_rows = []
        for reference, width in (("SAVE-A", 1000), ("SAVE-B", 400)):
            self.plan_rows.append(self.measurements.create(
                self.token, PROJECT, reference, "Planbereich",
                width, 1000, 1, "Gespeicherten Zuschnittplan testen",
                film_name=FILM, mounting_side="outside"
            ))

    def plan_state(self):
        return {
            str(row["id"]): {
                "measurement_version": row["version"],
                "orientation": 180 if index == 0 else 0,
            }
            for index, row in enumerate(self.plan_rows)
        }

    def save_plan(self, version=0, variant="standard", allowance=20):
        return self.plans.save(
            self.token, PROJECT, FILM, "outside",
            1520, 30500, allowance, self.plan_state(),
            variant, version
        )

    def load_plan(self, version=None):
        return self.plans.load(
            self.token, PROJECT, FILM, "outside", version
        )

    def plan_count(self):
        with self.env.connect() as conn:
            return conn.execute(
                "SELECT count(*) FROM ifc_material_plan_versions"
            ).fetchone()[0]

    def test_plan_01_standard_reload_with_new_service(self):
        self.assertFalse(self.load_plan()["saved"])
        saved = self.save_plan()
        loaded = MaterialPlansV713(self.auth).load(
            self.token, PROJECT, FILM, "outside"
        )
        self.assertEqual(saved["version"], 1)
        self.assertEqual(loaded["plan_snapshot"], saved["plan_snapshot"])
        self.assertEqual(loaded["plan_snapshot"]["used_length_mm"], 2080)
        self.assertEqual(loaded["created_by"], self.uid)
        self.assertTrue(loaded["created_at"])
        self.assertEqual(loaded["measurement_versions"], {
            str(row["id"]): row["version"] for row in self.plan_rows
        })
        self.assertFalse(loaded["requires_review"])

    def test_plan_02_optimized_snapshot_and_orientations(self):
        saved = self.save_plan(variant="optimized")
        snapshot = self.load_plan()["plan_snapshot"]
        self.assertTrue(snapshot["optimized"])
        self.assertEqual(snapshot["used_length_mm"], 1040)
        self.assertEqual(
            snapshot["comparison_baseline"]["used_length_mm"], 2080
        )
        self.assertEqual(
            {p["measurement_id"]: p["orientation_degrees"]
             for p in snapshot["rolls"][0]["placements"]},
            {self.plan_rows[0]["id"]: 180, self.plan_rows[1]["id"]: 0}
        )
        self.assertEqual(saved["variant"], "optimized")

    def test_plan_03_noop_and_stale_version(self):
        self.save_plan()
        repeated = self.save_plan(version=1)
        self.assertFalse(repeated["changed"])
        self.assertEqual(repeated["version"], 1)
        self.assertEqual(self.plan_count(), 1)
        with self.assertRaises(MeasurementConflict):
            self.save_plan(version=0, allowance=10)
        self.assertEqual(self.plan_count(), 1)

    def test_plan_04_old_versions_remain_available(self):
        first = self.save_plan()
        second = self.save_plan(version=1, allowance=10)
        self.assertEqual(second["version"], 2)
        old = self.load_plan(version=1)
        self.assertEqual(old["plan_snapshot"], first["plan_snapshot"])
        self.assertFalse(old["is_latest"])
        self.assertEqual(old["latest_version"], 2)
        self.assertFalse(old["requires_review"])
        self.assertEqual(self.load_plan()["planning_input"]["allowance_mm"], 10)
        with self.assertRaises(MeasurementConflict):
            self.load_plan(version=999)

    def test_plan_05_measurement_changes_are_detected(self):
        saved = self.save_plan()
        row = self.plan_rows[0]
        changed = self.measurements.correct(
            self.token, PROJECT, row["id"], row["version"],
            row["window_ref"], row["location_label"],
            1100, row["height_mm"], row["quantity"],
            "Aufmass nach gespeichertem Plan korrigiert"
        )
        loaded = self.load_plan()
        self.assertTrue(loaded["requires_review"])
        self.assertEqual(loaded["changed_measurement_ids"], [row["id"]])
        self.assertEqual(loaded["plan_snapshot"], saved["plan_snapshot"])
        with self.assertRaises(MeasurementConflict):
            self.save_plan(version=1)
        self.plan_rows[0] = changed
        self.save_plan(version=1)

        extra = self.measurements.create(
            self.token, PROJECT, "SAVE-C", "", 200, 1000, 1,
            "Neue Position nach Planung", film_name=FILM,
            mounting_side="outside"
        )
        self.assertEqual(
            self.load_plan()["added_measurement_ids"], [extra["id"]]
        )
        row = self.plan_rows[1]
        self.measurements.correct(
            self.token, PROJECT, row["id"], row["version"],
            row["window_ref"], row["location_label"],
            row["width_mm"], row["height_mm"], row["quantity"],
            "Position anderer Folie zugeordnet",
            film_name="Andere Folie", mounting_side="outside"
        )
        self.assertEqual(
            self.load_plan()["removed_measurement_ids"], [row["id"]]
        )

    def test_plan_06_permissions(self):
        self.save_plan()
        with self.assertRaises(MeasurementForbidden):
            self.plans.load(
                self.token, "PRJ-DEMO-002", FILM, "outside"
            )
        self.assignments.set_project(
            self.admin, self.uid, PROJECT, "viewer"
        )
        self.token = self.auth.login(
            "einladung@ifc.example", PASSWORD
        )["token"]
        self.assertTrue(self.load_plan()["saved"])
        with self.assertRaises(MeasurementForbidden):
            self.save_plan(version=1)
        self.assertEqual(self.plan_count(), 1)

    def test_plan_07_concurrent_save_has_one_winner(self):
        barrier = Barrier(2)

        def attempt():
            barrier.wait(timeout=10)
            try:
                return self.save_plan()["version"]
            except MeasurementConflict:
                return "conflict"

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(attempt) for _ in range(2)]
            results = [future.result(timeout=30) for future in futures]
        self.assertEqual(results.count(1), 1)
        self.assertEqual(results.count("conflict"), 1)
        self.assertEqual(self.plan_count(), 1)

    def test_plan_08_immutable_and_transaction_rollback(self):
        self.save_plan()
        for statement in (
            "UPDATE ifc_material_plan_versions SET variant='optimized'",
            "DELETE FROM ifc_material_plan_versions",
        ):
            with self.subTest(statement=statement):
                with self.assertRaises(psycopg.Error) as caught:
                    with self.env.connect() as conn:
                        conn.execute(statement)
                self.assertEqual(caught.exception.sqlstate, "55000")
        with patch.object(
            self.plans, "_result", side_effect=RuntimeError("Test rollback")
        ):
            with self.assertRaises(RuntimeError):
                self.save_plan(version=1, allowance=10)
        self.assertEqual(self.plan_count(), 1)
        self.assertEqual(self.load_plan()["version"], 1)


def main():
    names = [
        name for name in unittest.defaultTestLoader.getTestCaseNames(
            PlanDatabaseTests
        )
        if name.startswith("test_plan_")
    ]
    if len(names) != 8:
        raise RuntimeError("Expected eight saved plan database tests")
    suite = unittest.TestSuite(PlanDatabaseTests(name) for name in names)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    success = (
        result.wasSuccessful() and result.testsRun == 8
        and not result.skipped and not result.expectedFailures
    )
    print("V7.13 Zuschnittplan-Datenbanktests: " +
          ("PASS (8/8)" if success else "FAIL"))
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
