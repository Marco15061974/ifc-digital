"""V7.14 version catalogue checks using the owned V7.13 HTTP fixture."""
import unittest
from unittest.mock import patch

from sprint342.material_plans_v713_http_test import PlanHttpTests
from sprint342.measurements_v710_db_test import PROJECT
from sprint342.user_invitations_v78_db_test import PASSWORD


class VersionCatalogueHttpTests(PlanHttpTests):
    def catalogue(self, **extra):
        status, data = self.saved_request(
            "list", {**self.plan_key(), **extra}, self.token
        )
        self.assertEqual(status, 200)
        return data["saved_plan"]

    def test_versions_01_empty(self):
        result = self.catalogue()
        self.assertEqual(result["versions"], [])
        self.assertEqual(result["latest_version"], 0)
        self.assertIsNone(result["next_before_version"])

    def test_versions_02_metadata_and_history(self):
        self.save_plan()
        self.save_plan(1, allowance=10)
        result = self.catalogue()
        self.assertEqual([r["version"] for r in result["versions"]], [2, 1])
        for row in result["versions"]:
            self.assertEqual(row["created_by"], self.uid)
            self.assertTrue(row["created_by_name"])
            self.assertTrue(row["created_at"])
            self.assertFalse(row["requires_review"])
            self.assertNotIn("plan_snapshot", row)
        self.assertTrue(result["versions"][0]["is_latest"])
        self.assertFalse(result["versions"][1]["is_latest"])

    def test_versions_03_changed_measurement(self):
        self.save_plan()
        row = self.plan_rows[0]
        self.measurements.correct(
            self.token, PROJECT, row["id"], row["version"],
            row["window_ref"], row["location_label"],
            1100, row["height_mm"], row["quantity"],
            "V7.14 Aufmasskorrektur pruefen"
        )
        self.assertTrue(self.catalogue()["versions"][0]["requires_review"])

    def test_versions_04_pagination(self):
        for index in range(52):
            self.save_plan(index, allowance=10 if index % 2 else 20)
        page = self.catalogue()
        self.assertEqual(len(page["versions"]), 50)
        self.assertEqual(page["next_before_version"], 3)
        older = self.catalogue(before_version=3)
        self.assertEqual([r["version"] for r in older["versions"]], [2, 1])
        self.assertIsNone(older["next_before_version"])

    def test_versions_05_permissions_and_validation(self):
        self.save_plan()
        for cursor in (True, 0, "1", -1):
            self.assertEqual(self.saved_request(
                "list", {**self.plan_key(), "before_version": cursor}, self.token
            )[0], 400)
        self.assertEqual(self.saved_request(
            "list", {**self.plan_key(), "version": 1}, self.token
        )[0], 400)
        self.assertEqual(self.saved_request("list", self.plan_key())[0], 401)
        self.assertEqual(self.saved_request(
            "list", {**self.plan_key(), "project_id": "PRJ-DEMO-002"}, self.token
        )[0], 403)
        with patch.dict("os.environ", {"IFC_V713_PLANS_TEST_ONLY": "0"}):
            self.assertEqual(self.saved_request(
                "list", self.plan_key(), self.token
            )[0], 404)
        self.assignments.set_project(self.admin, self.uid, PROJECT, "viewer")
        self.token = self.auth.login("einladung@ifc.example", PASSWORD)["token"]
        self.assertEqual(self.catalogue()["latest_version"], 1)


def main():
    names = [name for name in unittest.defaultTestLoader.getTestCaseNames(
        VersionCatalogueHttpTests
    ) if name.startswith("test_versions_")]
    result = unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(
        VersionCatalogueHttpTests(name) for name in names
    ))
    return 0 if (result.wasSuccessful() and result.testsRun == 5
                 and not result.skipped) else 1


if __name__ == "__main__":
    raise SystemExit(main())
