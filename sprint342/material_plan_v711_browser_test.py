"""Tablet checks for material planning with the real API."""
import unittest
from unittest.mock import patch
from playwright.sync_api import expect

from sprint342.measurements_v710_browser_test import MeasurementBrowserTests
from sprint342.measurements_v710_db_test import PROJECT


class MaterialBrowserTests(MeasurementBrowserTests):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from pathlib import Path
        migration = (
            Path(__file__).resolve().parent.parent
            / "database/migrations/009_material_settings_v7111.sql"
        )
        if not cls.env.owns_fixture:
            raise RuntimeError("Owned disposable database required")
        with cls.env.connect() as conn:
            conn.execute(migration.read_text())


    def setUp(self):
        super().setUp()
        from sprint342 import server_staging_v7111 as server_staging_v711
        self.httpd.RequestHandlerClass = server_staging_v711.Handler
        flags = patch.dict(
            "os.environ", {
                "IFC_V711_MATERIAL_TEST_ONLY": "1",
                "IFC_V7111_SETTINGS_TEST_ONLY": "1",
            }
        )
        flags.start()
        self.addCleanup(flags.stop)
        self.row = self.measurements.create(
            self.token, PROJECT, "PLAN-001", "Fassade West",
            500, 1000, 5, "Materialplanung im Browser",
            film_name="Testfolie", mounting_side="outside"
        )
        self.page.locator("#loadMeasurements").click()
        expect(self.page.locator("#measurementStatus")).to_contain_text(
            "Aufmaße geladen"
        )
        self.page.locator("#materialGroup").select_option(
            label="Testfolie · Außen"
        )

    def calculate(self):
        self.page.locator("#calculateMaterial").click()
        expect(self.page.locator("#materialStatus")).to_have_text(
            "Materialplanung berechnet."
        )

    def test_material_browser_01_length_orientation_and_pdf(self):
        expect(self.page.locator("#materialAllowance")).to_have_value("20")
        expect(self.page.locator("#materialRollWidth")).to_have_value("1520")
        self.page.locator(
            "#materialOrientation-" + str(self.row["id"])
        ).select_option("180")
        self.calculate()
        expect(self.page.locator("#materialTotals")).to_contain_text(
            "3,12 lfm"
        )
        expect(self.page.locator("#materialCutList")).to_contain_text(
            "540 × 1040"
        )
        expect(self.page.locator("#materialCutList")).to_contain_text("180°")
        self.page.evaluate("() => { window.print = () => {}; }")
        self.page.locator("#printMeasurements").click()
        printed = self.page.locator("#measurementPrint").text_content()
        self.assertIn("Materialplanung", printed)
        self.assertIn("3,12 lfm", printed)
        self.assertIn("180°", printed)
        pdf = self.page.pdf(prefer_css_page_size=True)
        self.assertTrue(pdf.startswith(b"%PDF-"))
        self.assertEqual(self.page_errors, [])

    def test_material_browser_02_rotation_requires_permission(self):
        wide = self.measurements.create(
            self.token, PROJECT, "WIDE-001", "",
            1600, 1000, 1, "Breites Teil im Browser",
            film_name="Breite Folie", mounting_side="outside"
        )
        self.page.locator("#loadMeasurements").click()
        self.page.locator("#materialGroup").select_option(
            label="Breite Folie · Außen"
        )
        self.page.locator("#calculateMaterial").click()
        expect(self.page.locator("#materialStatus")).to_contain_text(
            "Planung unvollständig"
        )
        expect(self.page.locator("#materialCutList")).to_contain_text(
            "90° nicht freigegeben"
        )
        expect(self.page.locator("#materialTotals")).to_have_count(0)
        self.page.locator(
            "#materialOrientation-" + str(wide["id"])
        ).select_option("90")
        expect(self.page.locator("#materialResult")).to_be_empty()
        self.calculate()
        expect(self.page.locator("#materialTotals")).to_contain_text("1,64 lfm")
        expect(self.page.locator("#materialCutList")).to_contain_text(
            "90° ausdrücklich freigegeben"
        )
        self.assertEqual(self.page_errors, [])

    def test_material_browser_03_changes_clear_previous_plan(self):
        self.calculate()
        expect(self.page.locator("#materialTotals")).to_be_visible()
        self.page.locator("#materialAllowance").fill("10")
        expect(self.page.locator("#materialResult")).to_be_empty()
        self.calculate()
        expect(self.page.locator("#materialCutList")).to_contain_text(
            "520 × 1020"
        )
        expect(self.page.locator("#materialTotals")).to_contain_text(
            "3,06 lfm"
        )
        self.page.locator("#materialRollWidth").select_option("1810")
        expect(self.page.locator("#materialResult")).to_be_empty()
        self.calculate()
        expect(self.page.locator("#materialTotals")).to_contain_text(
            "2,04 lfm"
        )
        self.page.locator("#projectSelect").select_option("PRJ-DEMO-002")
        expect(self.page.locator("#materialTools")).to_be_hidden()
        expect(self.page.locator("#materialResult")).to_be_empty()
        expect(self.page.locator("#materialGroup option")).to_have_count(0)
        self.assertEqual(self.page_errors, [])

    def test_material_browser_04_changed_measurement_requires_reload(self):
        row = self.row
        self.measurements.correct(
            self.token, PROJECT, row["id"], row["version"],
            row["window_ref"], row["location_label"],
            600, row["height_mm"], row["quantity"],
            "Aufmass in anderer Sitzung korrigiert"
        )
        self.page.locator("#calculateMaterial").click()
        expect(self.page.locator("#materialStatus")).to_have_text(
            "Aufmaße inzwischen geändert. Bitte erneut laden."
        )
        expect(self.page.locator("#materialResult")).to_be_empty()
        self.page.locator("#loadMeasurements").click()
        self.page.locator("#materialGroup").select_option(
            label="Testfolie · Außen"
        )
        self.calculate()
        expect(self.page.locator("#materialCutList")).to_contain_text(
            "640 × 1040"
        )
        self.assertEqual(self.page_errors, [])


    def test_material_browser_05_graph(self):
        self.page.locator(
            "#materialOrientation-" + str(self.row["id"])
        ).select_option("180")
        self.calculate()

        graph = self.page.locator(
            "#materialResult svg.material-roll-svg"
        )
        expect(graph).to_have_count(1)
        expect(graph).to_have_attribute("viewBox", "0 0 1520 3120")
        expect(graph.locator('rect[data-kind="cut"]')).to_have_count(5)
        expect(graph.locator('rect[data-kind="rest"]')).to_have_count(3)
        expect(graph.locator(
            'rect[data-kind="cut"][data-orientation="180"]'
        )).to_have_count(5)

        shapes = graph.locator("rect").evaluate_all("""
            nodes => nodes.map(node => ({
                kind: node.getAttribute('data-kind'),
                x: Number(node.getAttribute('x')),
                y: Number(node.getAttribute('y')),
                w: Number(node.getAttribute('width')),
                h: Number(node.getAttribute('height'))
            }))
        """)
        self.assertEqual(
            sum(s["w"] * s["h"] for s in shapes), 1520 * 3120
        )
        self.assertEqual(
            sum(s["w"] * s["h"] for s in shapes if s["kind"] == "cut"),
            5 * 540 * 1040
        )
        for index, shape in enumerate(shapes):
            self.assertGreater(shape["w"], 0)
            self.assertGreater(shape["h"], 0)
            self.assertGreaterEqual(shape["x"], 0)
            self.assertGreaterEqual(shape["y"], 0)
            self.assertLessEqual(shape["x"] + shape["w"], 1520)
            self.assertLessEqual(shape["y"] + shape["h"], 3120)
            for other in shapes[index + 1:]:
                overlap = (
                    shape["x"] < other["x"] + other["w"]
                    and other["x"] < shape["x"] + shape["w"]
                    and shape["y"] < other["y"] + other["h"]
                    and other["y"] < shape["y"] + shape["h"]
                )
                self.assertFalse(overlap, "Overlapping graphic rectangles")

        expect(self.page.locator(
            "#materialResult .material-roll-tail"
        )).to_contain_text("27,38")

        self.page.evaluate("() => { window.print = () => {}; }")
        self.page.locator("#printMeasurements").click()
        expect(self.page.locator(
            "#measurementPrint svg.material-roll-svg"
        )).to_have_count(1)
        pdf = self.page.pdf(prefer_css_page_size=True)
        self.assertTrue(pdf.startswith(b"%PDF-"))
        self.assertEqual(self.page_errors, [])


def main():
    names = [
        name for name in unittest.defaultTestLoader.getTestCaseNames(
            MaterialBrowserTests
        )
        if name.startswith("test_material_browser_")
    ]
    if len(names) != 5:
        raise RuntimeError("Expected five material tablet tests")
    suite = unittest.TestSuite(MaterialBrowserTests(name) for name in names)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    success = (
        result.wasSuccessful() and result.testsRun == 5
        and not result.skipped and not result.expectedFailures
    )
    print("V7.11 Material-Tablet-Tests: " +
          ("PASS (5/5)" if success else "FAIL"))
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
