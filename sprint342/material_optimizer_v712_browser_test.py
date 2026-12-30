"""Tablet checks for the optional optimization comparison."""
import unittest
from unittest.mock import patch
from playwright.sync_api import expect

from sprint342.material_plan_v711_browser_test import MaterialBrowserTests
from sprint342.measurements_v710_db_test import PROJECT


class OptimizationBrowserTests(MaterialBrowserTests):
    def setUp(self):
        super().setUp()
        from sprint342 import server_staging_v712
        self.httpd.RequestHandlerClass = server_staging_v712.Handler
        flags = patch.dict(
            "os.environ", {"IFC_V712_OPTIMIZATION_TEST_ONLY": "1"}
        )
        flags.start()
        self.addCleanup(flags.stop)

    def select_pair(self):
        self.pair_rows = []
        for reference, width in (("OPT-A", 1000), ("OPT-B", 400)):
            self.pair_rows.append(self.measurements.create(
                self.token, PROJECT, reference, "Optimierungsbereich",
                width, 1000, 1, "Optimierung im Browser testen",
                film_name="Optimierungsfolie", mounting_side="outside"
            ))
        self.page.locator("#loadMeasurements").click()
        self.page.locator("#materialGroup").select_option(
            label="Optimierungsfolie · Außen"
        )
        expect(self.page.locator("#optimizeMaterial")).to_be_enabled()
        self.page.locator(
            "#materialOrientation-" + str(self.pair_rows[0]["id"])
        ).select_option("180")

    def optimize(self):
        self.page.locator("#optimizeMaterial").click()
        expect(self.page.locator("#materialStatus")).to_have_text(
            "Materialplanung berechnet."
        )

    def test_optimizer_browser_01_savings_graph_and_pdf(self):
        self.select_pair()
        self.optimize()
        comparison = self.page.locator("#materialComparison")
        expect(comparison).to_contain_text("2,08 lfm")
        expect(comparison).to_contain_text("1,04 lfm")
        expect(comparison).to_contain_text("Einsparung: 1,04")
        expect(self.page.locator("#materialTotals")).to_contain_text(
            "1,04 lfm"
        )
        graph = self.page.locator("#materialResult svg")
        expect(graph).to_have_count(1)
        expect(graph).to_have_attribute("viewBox", "0 0 1520 1040")
        expect(graph.locator('rect[data-kind="cut"]')).to_have_count(2)
        expect(graph.locator(
            'rect[data-kind="cut"][data-orientation="180"]'
        )).to_have_count(1)
        expect(graph.locator(
            'rect[data-kind="cut"][data-orientation="0"]'
        )).to_have_count(1)
        expect(graph).to_contain_text("40 × 1040 mm")
        self.page.evaluate("() => { window.print = () => {}; }")
        self.page.locator("#printMeasurements").click()
        printed = self.page.locator("#measurementPrint")
        expect(printed).to_contain_text("Vergleich der Zuschnittplanung")
        expect(printed).to_contain_text("Einsparung: 1,04")
        expect(printed.locator("svg")).to_have_count(1)
        self.assertTrue(
            self.page.pdf(prefer_css_page_size=True).startswith(b"%PDF-")
        )
        self.assertEqual(self.page_errors, [])

    def test_optimizer_browser_02_no_improvement(self):
        expect(self.page.locator("#optimizeMaterial")).to_be_enabled()
        self.optimize()
        expect(self.page.locator("#materialComparison")).to_contain_text(
            "Keine Verbesserung gefunden"
        )
        expect(self.page.locator("#materialTotals")).to_contain_text(
            "3,12 lfm"
        )
        expect(self.page.locator(
            '#materialResult rect[data-kind="cut"]'
        )).to_have_count(5)
        self.assertEqual(self.page_errors, [])

    def test_optimizer_browser_03_changes_and_standard_plan(self):
        self.select_pair()
        self.optimize()
        self.page.locator("#materialAllowance").fill("10")
        expect(self.page.locator("#materialResult")).to_be_empty()
        self.optimize()
        expect(self.page.locator("#materialTotals")).to_contain_text(
            "1,02 lfm"
        )
        self.calculate()
        expect(self.page.locator("#materialComparison")).to_have_count(0)
        expect(self.page.locator("#materialTotals")).to_contain_text(
            "2,04 lfm"
        )
        self.page.locator("#projectSelect").select_option("PRJ-DEMO-002")
        expect(self.page.locator("#materialResult")).to_be_empty()
        expect(self.page.locator("#optimizeMaterial")).to_be_disabled()
        self.assertEqual(self.page_errors, [])

    def test_optimizer_browser_04_changed_measurement_requires_reload(self):
        self.select_pair()
        row = self.pair_rows[0]
        self.measurements.correct(
            self.token, PROJECT, row["id"], row["version"],
            row["window_ref"], row["location_label"],
            1100, row["height_mm"], row["quantity"],
            "Aufmass vor Optimierung nachgemessen"
        )
        self.page.locator("#optimizeMaterial").click()
        expect(self.page.locator("#materialStatus")).to_have_text(
            "Aufmaße inzwischen geändert. Bitte erneut laden."
        )
        expect(self.page.locator("#materialResult")).to_be_empty()
        self.assertEqual(self.page_errors, [])


def main():
    names = [
        name for name in unittest.defaultTestLoader.getTestCaseNames(
            OptimizationBrowserTests
        )
        if name.startswith("test_optimizer_browser_")
    ]
    if len(names) != 4:
        raise RuntimeError("Expected four optimization browser tests")
    suite = unittest.TestSuite(
        OptimizationBrowserTests(name) for name in names
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    success = (
        result.wasSuccessful() and result.testsRun == 4
        and not result.skipped and not result.expectedFailures
    )
    print("V7.12 Optimierungs-Tablet-Tests: " +
          ("PASS (4/4)" if success else "FAIL"))
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
