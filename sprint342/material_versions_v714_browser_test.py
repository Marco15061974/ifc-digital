"""V7.14 tablet selection and catalogue lifecycle checks."""
import unittest
from playwright.sync_api import expect

from sprint342.material_plans_v713_browser_test import PlanBrowserTests, FILM
from sprint342.measurements_v710_db_test import PROJECT


class VersionSelectionBrowserTests(PlanBrowserTests):
    def test_versions_browser_01_select_history_and_refresh(self):
        expect(self.page.locator("#cuttingPlanListStatus")).to_contain_text(
            "Noch kein Zuschnittplan gespeichert"
        )
        self.optimize()
        self.save_current_plan(1)
        select = self.page.locator("#cuttingPlanVersion")
        expect(select).to_have_value("1")
        self.page.locator("#materialAllowance").fill("10")
        self.calculate()
        self.save_current_plan(2)
        expect(select).to_have_value("2")
        expect(select.locator('option[value="2"]')).to_contain_text("Neueste")
        expect(select.locator('option[value="1"]')).to_contain_text(
            "Passt zum aktuellen Aufmaß"
        )
        select.select_option("1")
        self.page.locator("#loadCuttingPlan").click()
        expect(self.page.locator("#savedCuttingPlanStamp")).to_contain_text(
            "Version 1"
        )
        expect(select).to_have_value("1")
        self.page.locator("#refreshCuttingPlans").click()
        expect(self.page.locator("#cuttingPlanListStatus")).to_contain_text(
            "2 gespeicherte Planversionen"
        )
        expect(select).to_have_value("1")
        self.assertEqual(self.page_errors, [])

    def test_versions_browser_02_project_change_clears_catalogue(self):
        self.optimize()
        self.save_current_plan(1)
        self.page.locator("#projectSelect").select_option("PRJ-DEMO-002")
        expect(self.page.locator("#cuttingPlanVersion option")).to_have_count(1)
        expect(self.page.locator("#cuttingPlanVersion")).to_have_value("")
        expect(self.page.locator("#refreshCuttingPlans")).to_be_disabled()
        self.assertEqual(self.page_errors, [])

    def test_versions_browser_03_measurement_change_marks_old_version(self):
        self.optimize()
        self.save_current_plan(1)
        row = self.pair_rows[0]
        self.measurements.correct(
            self.token, PROJECT, row["id"], row["version"],
            row["window_ref"], row["location_label"],
            1100, row["height_mm"], row["quantity"],
            "V7.14 Versionsstatus pruefen"
        )
        self.page.locator("#loadMeasurements").click()
        self.page.locator("#materialGroup").select_option(label=FILM + " · Außen")
        option = self.page.locator('#cuttingPlanVersion option[value="1"]')
        expect(option).to_contain_text("Veraltet")
        self.assertEqual(self.page_errors, [])


def main():
    names = [name for name in unittest.defaultTestLoader.getTestCaseNames(
        VersionSelectionBrowserTests
    ) if name.startswith("test_versions_browser_")]
    result = unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(
        VersionSelectionBrowserTests(name) for name in names
    ))
    return 0 if (result.wasSuccessful() and result.testsRun == 3
                 and not result.skipped) else 1


if __name__ == "__main__":
    raise SystemExit(main())
