"""Tablet checks for saved standard and optimized cutting plans."""
import unittest
from pathlib import Path
from unittest.mock import patch
from playwright.sync_api import expect

from sprint342.material_optimizer_v712_browser_test import (
    OptimizationBrowserTests,
)
from sprint342.material_plans_v713 import MaterialPlansV713
from sprint342.measurements_v710_db_test import PROJECT
from sprint342.user_invitations_v78_db_test import PASSWORD

FILM = "Optimierungsfolie"


class PlanBrowserTests(OptimizationBrowserTests):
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
        from sprint342 import server_staging_v713
        self.httpd.RequestHandlerClass = server_staging_v713.Handler
        flags = patch.dict(
            "os.environ", {"IFC_V713_PLANS_TEST_ONLY": "1"}
        )
        flags.start()
        self.addCleanup(flags.stop)
        self.select_pair()

    def save_current_plan(self, version):
        expect(self.page.locator("#saveCuttingPlan")).to_be_enabled()
        self.page.locator("#saveCuttingPlan").click()
        expect(self.page.locator("#cuttingPlanStatus")).to_have_text(
            "Zuschnittplan gespeichert · Version " + str(version)
        )
        expect(self.page.locator("#saveCuttingPlan")).to_be_disabled()

    def print_saved_plan(self):
        self.page.evaluate("() => { window.print = () => {}; }")
        self.page.locator("#printMeasurements").click()
        self.assertTrue(
            self.page.pdf(prefer_css_page_size=True).startswith(b"%PDF-")
        )
        return self.page.locator("#measurementPrint")

    def test_saved_browser_01_optimized_plan_survives_login(self):
        self.optimize()
        self.save_current_plan(1)
        self.page.locator('[data-view="login"]').click()
        self.page.locator("#signOut").click()
        expect(self.page.locator("#loginStatus")).to_contain_text(
            "Erfolgreich und serverseitig abgemeldet"
        )
        self.page.locator("#email").fill("einladung@ifc.example")
        self.page.locator("#password").fill(PASSWORD)
        self.page.locator("#signIn").click()
        expect(self.page.locator("#loginStatus")).to_contain_text(
            "Staging-Anmeldung erfolgreich"
        )
        self.page.locator('[data-view="projects"]').click()
        self.page.locator("#loadMeasurements").click()
        self.page.locator("#materialGroup").select_option(
            label=FILM + " · Außen"
        )
        self.page.locator("#loadCuttingPlan").click()
        expect(self.page.locator("#cuttingPlanStatus")).to_have_text(
            "Gespeicherter Zuschnittplan geladen · Version 1"
        )
        expect(self.page.locator("#savedCuttingPlanStamp")).to_contain_text(
            "Optimiert"
        )
        expect(self.page.locator("#materialTotals")).to_contain_text(
            "1,04 lfm"
        )
        expect(self.page.locator(
            '#materialResult rect[data-orientation="180"]'
        )).to_have_count(1)
        printed = self.print_saved_plan()
        expect(printed).to_contain_text("Gespeicherter Zuschnittplan")
        expect(printed).to_contain_text("Version 1")
        expect(printed).to_contain_text("Einsparung: 1,04")
        self.assertEqual(self.page_errors, [])

    def test_saved_browser_02_standard_and_historical_version(self):
        self.calculate()
        self.save_current_plan(1)
        self.page.locator("#materialAllowance").fill("10")
        self.calculate()
        self.save_current_plan(2)
        self.page.locator("#cuttingPlanVersion").select_option("1")
        self.page.locator("#loadCuttingPlan").click()
        stamp = self.page.locator("#savedCuttingPlanStamp")
        expect(stamp).to_contain_text("Version 1 · Standard")
        expect(stamp).to_contain_text("Historische Planversion")
        expect(stamp).to_contain_text("neueste Version: 2")
        expect(self.page.locator("#materialTotals")).to_contain_text(
            "2,08 lfm"
        )
        expect(self.page.locator("#saveCuttingPlan")).to_be_disabled()
        expect(self.print_saved_plan()).to_contain_text(
            "Historische Planversion"
        )
        self.assertEqual(self.page_errors, [])

    def test_saved_browser_03_changed_measurement_warning_and_replan(self):
        self.optimize()
        self.save_current_plan(1)
        row = self.pair_rows[0]
        self.measurements.correct(
            self.token, PROJECT, row["id"], row["version"],
            row["window_ref"], row["location_label"],
            1100, row["height_mm"], row["quantity"],
            "Aufmass nach gespeichertem Zuschnittplan korrigiert"
        )
        self.page.locator("#loadMeasurements").click()
        self.page.locator("#materialGroup").select_option(
            label=FILM + " · Außen"
        )
        self.page.locator("#loadCuttingPlan").click()
        expect(self.page.locator("#cuttingPlanStatus")).to_contain_text(
            "Aufmaßstand geändert"
        )
        expect(self.page.locator("#savedCuttingPlanStamp")).to_contain_text(
            "AUFMASSSTAND GEÄNDERT"
        )
        expect(self.page.locator("#materialCutList")).to_contain_text(
            "1040 × 1040"
        )
        expect(self.page.locator("#saveCuttingPlan")).to_be_disabled()
        expect(self.print_saved_plan()).to_contain_text(
            "AUFMASSSTAND GEÄNDERT"
        )
        self.calculate()
        expect(self.page.locator("#savedCuttingPlanStamp")).to_have_count(0)
        expect(self.page.locator("#materialCutList")).to_contain_text(
            "1140 × 1040"
        )
        self.save_current_plan(2)
        self.assertEqual(self.page_errors, [])

    def test_saved_browser_04_concurrent_plan_requires_reload(self):
        self.optimize()
        service = MaterialPlansV713(self.auth)
        state = {
            str(row["id"]): {
                "measurement_version": row["version"],
                "orientation": 180 if index == 0 else 0,
            }
            for index, row in enumerate(self.pair_rows)
        }
        service.save(
            self.token, PROJECT, FILM, "outside",
            1520, 30500, 20, state, "standard", 0
        )
        self.page.locator("#saveCuttingPlan").click()
        expect(self.page.locator("#cuttingPlanStatus")).to_contain_text(
            "Planversion oder Aufmaßstand geändert"
        )
        expect(self.page.locator("#saveCuttingPlan")).to_be_disabled()
        self.page.locator("#loadCuttingPlan").click()
        expect(self.page.locator("#savedCuttingPlanStamp")).to_contain_text(
            "Version 1 · Standard"
        )
        self.optimize()
        self.save_current_plan(2)
        self.assertEqual(self.page_errors, [])

    def test_saved_browser_05_empty_load_and_changes_clear_plan(self):
        self.page.locator("#loadCuttingPlan").click()
        expect(self.page.locator("#cuttingPlanStatus")).to_contain_text(
            "Noch kein Zuschnittplan gespeichert"
        )
        self.optimize()
        expect(self.page.locator("#saveCuttingPlan")).to_be_enabled()
        self.page.locator("#materialAllowance").fill("10")
        expect(self.page.locator("#materialResult")).to_be_empty()
        expect(self.page.locator("#saveCuttingPlan")).to_be_disabled()
        self.page.locator("#projectSelect").select_option("PRJ-DEMO-002")
        expect(self.page.locator("#loadCuttingPlan")).to_be_disabled()
        expect(self.page.locator("#cuttingPlanVersion")).to_have_value("")
        self.assertEqual(self.page_errors, [])


def main():
    names = [
        name for name in unittest.defaultTestLoader.getTestCaseNames(
            PlanBrowserTests
        )
        if name.startswith("test_saved_browser_")
    ]
    if len(names) != 5:
        raise RuntimeError("Expected five saved plan browser tests")
    suite = unittest.TestSuite(PlanBrowserTests(name) for name in names)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    success = (
        result.wasSuccessful() and result.testsRun == 5
        and not result.skipped and not result.expectedFailures
    )
    print("V7.13 Zuschnittplan-Tablet-Tests: " +
          ("PASS (5/5)" if success else "FAIL"))
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
