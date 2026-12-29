
"""Tablet browser checks against the real measurement API."""
import unittest
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

from sprint342.measurements_v710_http_db_test import MeasurementHttpTests
from sprint342.user_invitations_v78_db_test import PASSWORD


class MeasurementBrowserTests(MeasurementHttpTests):
    def setUp(self):
        super().setUp()
        from sprint342 import server_staging_v74 as v74
        v74.v4.UI_FILE = (
            Path(__file__).resolve().parent
            / "ifc_premium_v710_staging.html"
        )
        v74.v4.load_ui()
        self.playwright = sync_playwright().start()
        self.addCleanup(self.playwright.stop)
        self.browser = self.playwright.chromium.launch(headless=True)
        self.addCleanup(self.browser.close)
        self.context = self.browser.new_context(
            viewport={"width": 1280, "height": 800},
            has_touch=True,
        )
        self.addCleanup(self.context.close)
        self.page = self.context.new_page()
        self.page_errors = []
        self.page.on("pageerror", lambda error: self.page_errors.append(str(error)))
        self.page.goto(
            "http://127.0.0.1:" + str(self.httpd.server_port) + "/premium"
        )
        self.page.locator("#email").fill("einladung@ifc.example")
        self.page.locator("#password").fill(PASSWORD)
        self.page.locator("#signIn").click()
        expect(self.page.locator("#loginStatus")).to_contain_text(
            "Staging-Anmeldung erfolgreich"
        )
        self.page.locator('[data-view="projects"]').click()
        self.page.locator("#loadMeasurements").click()
        expect(self.page.locator("#measurementStatus")).to_contain_text(
            "Aufmaße geladen"
        )

    def enter_measurement(self):
        self.page.locator("#newMeasurement").click()
        for field, value in {
            "measurementRef": "TABLET-001",
            "measurementLocation": "Fassade Nord",
            "measurementWidth": "1200",
            "measurementHeight": "1500",
            "measurementQuantity": "2",
            "measurementReason": "Erfassung beim Ortstermin",
        }.items():
            self.page.locator("#" + field).fill(value)
        self.page.locator("#saveMeasurement").click()
        expect(self.page.locator("#measurementStatus")).to_contain_text(
            "Aufmaß gespeichert"
        )

    def test_browser_01_create_correct_and_show_history(self):
        self.enter_measurement()
        expect(self.page.locator("#measurementList")).to_contain_text(
            "TABLET-001"
        )
        self.page.locator("#measurementList").get_by_role(
            "button", name="Korrigieren", exact=True
        ).click()
        self.page.locator("#measurementWidth").fill("1250")
        self.page.locator("#measurementReason").fill(
            "Breite bei Montage nachgemessen"
        )
        self.page.locator("#saveMeasurement").click()
        expect(self.page.locator("#measurementStatus")).to_contain_text(
            "Aufmaß gespeichert"
        )
        self.page.locator("#measurementList").get_by_role(
            "button", name="Historie", exact=True
        ).click()
        expect(self.page.locator("#measurementHistory")).to_be_visible()
        history = self.page.locator("#measurementHistoryList")
        expect(history).to_contain_text("Version 2")
        expect(history).to_contain_text("1200 × 1500")
        expect(history).to_contain_text("1250 × 1500")
        expect(history).to_contain_text("Breite bei Montage nachgemessen")
        self.assertEqual(self.page_errors, [])

    def test_browser_02_project_change_and_logout_clear_data(self):
        self.enter_measurement()
        self.page.locator("#projectSelect").select_option("PRJ-DEMO-002")
        expect(self.page.locator("#measurementList")).to_be_empty()
        expect(self.page.locator("#measurementForm")).to_be_hidden()
        self.page.locator("#loadMeasurements").click()
        expect(self.page.locator("#measurementStatus")).to_contain_text(
            "Keine Berechtigung"
        )
        expect(self.page.locator("#newMeasurement")).to_be_disabled()

        self.page.locator("#projectSelect").select_option("PRJ-DEMO-001")
        self.page.locator("#loadMeasurements").click()
        expect(self.page.locator("#measurementList")).to_contain_text(
            "TABLET-001"
        )
        self.page.locator('[data-view="login"]').click()
        self.page.locator("#signOut").click()
        expect(self.page.locator("#loginStatus")).to_contain_text(
            "Erfolgreich und serverseitig abgemeldet"
        )
        expect(self.page.locator("#measurementList")).to_be_empty()
        expect(self.page.locator("#measurementHistory")).to_be_hidden()
        expect(self.page.locator("#loadMeasurements")).to_be_disabled()
        self.assertEqual(self.page_errors, [])



    def test_browser_03_project_and_area_totals(self):
        self.enter_measurement()
        from sprint342.measurements_v710_db_test import PROJECT

        for reference, location, width, height, quantity in (
            ("SUM-002", "Fassade Nord", 500, 400, 2),
            ("SUM-003", "Fassade West", 1000, 1000, 1),
        ):
            self.measurements.create(
                self.token, PROJECT, reference, location,
                width, height, quantity, "Weitere Testposition"
            )

        self.page.locator("#loadMeasurements").click()
        totals = self.page.locator("#measurementTotals")
        expect(totals).to_have_text(
            "3 Positionen · 5 Elemente · 5,00 m² Glasfläche"
        )
        summary = self.page.locator("#measurementSummary")
        north = summary.get_by_role("row").filter(has_text="Fassade Nord")
        west = summary.get_by_role("row").filter(has_text="Fassade West")
        expect(north.locator("td")).to_have_text(
            ["Fassade Nord", "2", "4", "4,00"]
        )
        expect(west.locator("td")).to_have_text(
            ["Fassade West", "1", "1", "1,00"]
        )

        self.page.locator("#measurementList").get_by_role("row").filter(
            has_text="TABLET-001"
        ).get_by_role("button", name="Korrigieren", exact=True).click()
        self.page.locator("#measurementWidth").fill("1250")
        self.page.locator("#measurementReason").fill(
            "Breite fuer Summenpruefung korrigiert"
        )
        self.page.locator("#saveMeasurement").click()
        expect(totals).to_have_text(
            "3 Positionen · 5 Elemente · 5,15 m² Glasfläche"
        )
        expect(north.locator("td")).to_have_text(
            ["Fassade Nord", "2", "4", "4,15"]
        )
        self.page.locator("#projectSelect").select_option("PRJ-DEMO-002")
        expect(summary).to_be_hidden()
        expect(summary).to_be_empty()
        self.assertEqual(self.page_errors, [])



    def test_browser_04_print_overview_and_pdf(self):
        self.enter_measurement()
        self.page.evaluate("""() => {
            window.printCalls = 0;
            window.print = () => { window.printCalls++; };
        }""")
        self.page.locator("#printMeasurements").click()
        self.assertEqual(self.page.evaluate("window.printCalls"), 1)

        self.page.emulate_media(media="print")
        output = self.page.locator("#measurementPrint")
        expect(output).to_be_visible()
        expect(self.page.locator("main")).to_be_hidden()
        expect(output).to_contain_text("IFC Folientechnik")
        expect(output).to_contain_text("PRJ-DEMO-001")
        expect(output).to_contain_text("Fassadenfolie Bürokomplex")
        expect(output).to_contain_text("Daten zuletzt geladen")
        expect(output).to_contain_text("3,60 m² Glasfläche")
        expect(output).to_contain_text("Keine Freigabe zur Abrechnung")
        expect(output.locator("table").last.locator("tbody td")).to_have_text(
            ["TABLET-001", "Fassade Nord", "1200", "1500", "2", "3,60", "Nicht zugeordnet", "Noch offen", "1"]
        )
        expect(output.get_by_role("button")).to_have_count(0)
        expect(output.locator("input")).to_have_count(0)

        pdf = self.page.pdf(
            prefer_css_page_size=True,
            print_background=True,
        )
        self.assertTrue(pdf.startswith(b"%PDF-"))
        self.assertGreater(len(pdf), 1000)

        self.page.emulate_media(media="screen")
        self.page.locator("#projectSelect").select_option("PRJ-DEMO-002")
        expect(output).to_be_empty()
        expect(self.page.locator("#printMeasurements")).to_be_disabled()
        self.assertEqual(self.page_errors, [])



    def test_browser_05_duplicate_creates_independent_position(self):
        from sprint342.measurements_v710_db_test import PROJECT
        self.enter_measurement()
        before = self.measurements.list_measurements(self.token, PROJECT)
        original = before[0]
        original_history = self.measurements.history(
            self.token, PROJECT, original["id"]
        )

        self.assertEqual(self.page.locator(
            "#measurementLocations option"
        ).evaluate_all("(items)=>items.map(item=>item.value)"),
            ["Fassade Nord"])

        self.page.locator("#measurementList").get_by_role(
            "button", name="Duplizieren", exact=True
        ).click()
        expect(self.page.locator("#measurementRef")).to_have_value("")
        expect(self.page.locator("#measurementReason")).to_have_value("")
        expect(self.page.locator("#measurementLocation")).to_have_value(
            "Fassade Nord"
        )
        expect(self.page.locator("#measurementWidth")).to_have_value("1200")
        expect(self.page.locator("#measurementHeight")).to_have_value("1500")
        expect(self.page.locator("#measurementQuantity")).to_have_value("2")
        self.assertEqual(
            self.measurements.list_measurements(self.token, PROJECT), before
        )

        self.page.locator("#measurementRef").fill("TABLET-002")
        self.page.locator("#measurementReason").fill(
            "Weiteres Fenster nach Vorlage erfasst"
        )
        self.page.locator("#saveMeasurement").click()
        expect(self.page.locator("#measurementTotals")).to_have_text(
            "2 Positionen · 4 Elemente · 7,20 m² Glasfläche"
        )

        rows = self.measurements.list_measurements(self.token, PROJECT)
        self.assertEqual(len(rows), 2)
        self.assertEqual(
            next(row for row in rows if row["id"] == original["id"]),
            original
        )
        copied = next(row for row in rows if row["id"] != original["id"])
        self.assertEqual(copied["window_ref"], "TABLET-002")
        self.assertEqual(copied["version"], 1)
        history = self.measurements.history(
            self.token, PROJECT, copied["id"]
        )
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["action"], "created")
        self.assertEqual(self.measurements.history(
            self.token, PROJECT, original["id"]
        ), original_history)

        self.page.locator("#projectSelect").select_option("PRJ-DEMO-002")
        expect(self.page.locator("#measurementLocations option")).to_have_count(0)
        self.assertEqual(self.page_errors, [])



    def test_browser_06_search_and_area_filters(self):
        from sprint342.measurements_v710_db_test import PROJECT
        self.enter_measurement()
        for reference, location in (
            ("WEST-002", "Fassade West"),
            ("WEST-003", "Fassade West"),
        ):
            self.measurements.create(
                self.token, PROJECT, reference, location,
                1000, 1000, 1, "Filtertest weitere Position"
            )
        self.page.locator("#loadMeasurements").click()
        matches = self.page.locator("#measurementMatches")
        totals = self.page.locator("#measurementTotals")
        expect(matches).to_have_text("3 von 3 Positionen angezeigt.")
        expect(totals).to_have_text(
            "3 Positionen · 4 Elemente · 5,60 m² Glasfläche"
        )

        self.page.locator("#measurementAreaFilter").select_option(
            label="Fassade West"
        )
        expect(matches).to_have_text("2 von 3 Positionen angezeigt.")
        self.page.locator("#measurementSearch").fill("west-003")
        expect(matches).to_have_text("1 von 3 Positionen angezeigt.")
        expect(self.page.locator("#measurementList tbody tr")).to_have_count(1)
        expect(self.page.locator("#measurementList")).to_contain_text("WEST-003")
        expect(totals).to_have_text(
            "3 Positionen · 4 Elemente · 5,60 m² Glasfläche"
        )

        self.page.evaluate("""() => {
            window.print = () => {};
        }""")
        self.page.locator("#printMeasurements").click()
        printed = self.page.locator("#measurementPrint")
        self.assertIn("TABLET-001", printed.text_content())
        self.assertIn("WEST-002", printed.text_content())
        self.assertIn("WEST-003", printed.text_content())

        self.page.locator("#measurementSearch").fill("nicht-vorhanden")
        expect(matches).to_have_text("0 von 3 Positionen angezeigt.")
        expect(self.page.locator("#measurementList")).to_contain_text(
            "Keine Position passt"
        )
        self.page.locator("#resetMeasurementFilters").click()
        expect(matches).to_have_text("3 von 3 Positionen angezeigt.")
        expect(self.page.locator("#measurementSearch")).to_have_value("")
        expect(self.page.locator("#measurementAreaFilter")).to_have_value("")

        self.page.locator("#measurementSearch").fill("WEST")
        self.page.locator("#projectSelect").select_option("PRJ-DEMO-002")
        expect(self.page.locator("#measurementFilters")).to_be_hidden()
        expect(self.page.locator("#measurementSearch")).to_have_value("")
        expect(self.page.locator("#measurementAreaFilter")).to_have_value("")
        self.assertEqual(self.page_errors, [])



    def test_browser_07_film_assignment_history_duplicate_and_print(self):
        self.enter_measurement()
        self.page.locator("#measurementList").get_by_role(
            "button", name="Korrigieren", exact=True
        ).click()
        expect(self.page.locator("#measurementFilm")).to_have_value("")
        expect(self.page.locator("#measurementSide")).to_have_value("unassigned")
        self.page.locator("#measurementFilm").fill("Testfolie A")
        self.page.locator("#measurementSide").select_option("outside")
        self.page.locator("#measurementReason").fill("Folie nach Planung zugeordnet")
        self.page.locator("#saveMeasurement").click()
        expect(self.page.locator("#measurementStatus")).to_contain_text(
            "Aufmaß gespeichert"
        )
        expect(self.page.locator("#measurementList")).to_contain_text("Testfolie A")
        expect(self.page.locator("#measurementList")).to_contain_text("Außen")

        self.page.locator("#measurementList").get_by_role(
            "button", name="Korrigieren", exact=True
        ).click()
        expect(self.page.locator("#measurementFilm")).to_have_value("Testfolie A")
        expect(self.page.locator("#measurementSide")).to_have_value("outside")
        self.page.locator("#measurementFilm").fill("Testfolie B")
        self.page.locator("#measurementSide").select_option("inside")
        self.page.locator("#measurementReason").fill("Folienplanung korrigiert")
        self.page.locator("#saveMeasurement").click()
        expect(self.page.locator("#measurementStatus")).to_contain_text(
            "Aufmaß gespeichert"
        )
        self.page.locator("#measurementList").get_by_role(
            "button", name="Historie", exact=True
        ).click()
        expect(self.page.locator("#measurementHistory")).to_be_visible()
        history = self.page.locator("#measurementHistoryList")
        expect(history).to_contain_text("Version 3")
        expect(history).to_contain_text("Folie: Testfolie A")
        expect(history).to_contain_text("Folie: Testfolie B")
        expect(history).to_contain_text("Montageseite: Innen")

        self.page.evaluate("() => { window.print = () => {}; }")
        self.page.locator("#printMeasurements").click()
        printed = self.page.locator("#measurementPrint").text_content()
        self.assertIn("Testfolie B", printed)
        self.assertIn("Innen", printed)

        self.page.locator("#measurementList").get_by_role(
            "button", name="Duplizieren", exact=True
        ).click()
        expect(self.page.locator("#measurementFilm")).to_have_value("Testfolie B")
        expect(self.page.locator("#measurementSide")).to_have_value("inside")
        expect(self.page.locator("#measurementRef")).to_have_value("")
        self.page.locator("#measurementRef").fill("FILM-COPY")
        self.page.locator("#measurementReason").fill("Weitere Position mit gleicher Folie")
        self.page.locator("#saveMeasurement").click()
        expect(self.page.locator("#measurementStatus")).to_contain_text(
            "Aufmaß gespeichert"
        )
        from sprint342.measurements_v710_db_test import PROJECT
        rows = self.measurements.list_measurements(self.token, PROJECT)
        copied = next(row for row in rows if row["window_ref"] == "FILM-COPY")
        self.assertEqual(copied["film_name"], "Testfolie B")
        self.assertEqual(copied["mounting_side"], "inside")
        self.assertEqual(copied["version"], 1)
        self.assertEqual(self.page_errors, [])



    def test_browser_08_film_and_side_area_totals(self):
        from sprint342.measurements_v710_db_test import PROJECT
        self.enter_measurement()
        for reference, side, quantity in (
            ("FILM-IN", "inside", 1),
            ("FILM-OUT-1", "outside", 2),
            ("FILM-OUT-2", "outside", 1),
        ):
            self.measurements.create(
                self.token, PROJECT, reference, "Fassade West",
                1000, 1000, quantity, "Folienauswertung testen",
                film_name="Testfolie A", mounting_side=side
            )
        self.page.locator("#loadMeasurements").click()
        table = self.page.locator("#measurementFilmSummary")
        expect(table.locator("tbody tr")).to_have_count(3)

        def group(side):
            return table.locator("tbody tr").filter(
                has=self.page.get_by_role("cell", name=side, exact=True)
            )

        expect(group("Innen").locator("td")).to_have_text(
            ["Testfolie A", "Innen", "1", "1", "1,00"]
        )
        expect(group("Außen").locator("td")).to_have_text(
            ["Testfolie A", "Außen", "2", "3", "3,00"]
        )
        expect(group("Noch offen").locator("td")).to_have_text(
            ["Nicht zugeordnet", "Noch offen", "1", "2", "3,60"]
        )
        expect(self.page.locator("#measurementFilmOpen")).to_contain_text(
            "1 Positionen · 3,60 m²"
        )

        self.page.locator("#measurementSearch").fill("FILM-IN")
        expect(self.page.locator("#measurementMatches")).to_have_text(
            "1 von 4 Positionen angezeigt."
        )
        expect(group("Außen").locator("td")).to_have_text(
            ["Testfolie A", "Außen", "2", "3", "3,00"]
        )
        self.page.locator("#resetMeasurementFilters").click()

        rows = self.measurements.list_measurements(self.token, PROJECT)
        original = next(row for row in rows if row["window_ref"] == "TABLET-001")
        self.measurements.correct(
            self.token, PROJECT, original["id"], original["version"],
            original["window_ref"], original["location_label"],
            original["width_mm"], original["height_mm"], original["quantity"],
            "Offene Zuordnung vervollstaendigt",
            film_name="Testfolie A", mounting_side="outside"
        )
        self.page.locator("#loadMeasurements").click()
        expect(table.locator("tbody tr")).to_have_count(2)
        expect(group("Außen").locator("td")).to_have_text(
            ["Testfolie A", "Außen", "3", "5", "6,60"]
        )
        expect(self.page.locator("#measurementFilmOpen")).to_have_text(
            "Alle geladenen Positionen haben eine Folie und Montageseite."
        )

        self.page.evaluate("() => { window.print = () => {}; }")
        self.page.locator("#printMeasurements").click()
        printed = self.page.locator("#measurementPrint")
        self.assertIn("Glasflächen je Folie und Montageseite", printed.text_content())
        self.assertIn("6,60", printed.text_content())
        self.page.locator("#projectSelect").select_option("PRJ-DEMO-002")
        expect(self.page.locator("#measurementFilmSummary")).to_have_count(0)
        self.assertEqual(self.page_errors, [])


def main():
    names = [
        name for name in unittest.defaultTestLoader.getTestCaseNames(
            MeasurementBrowserTests
        )
        if name.startswith("test_browser_")
    ]
    if len(names) != 8:
        raise RuntimeError("Expected eight tablet browser tests")
    suite = unittest.TestSuite(
        MeasurementBrowserTests(name) for name in names
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    success = (
        result.wasSuccessful() and result.testsRun == 8
        and not result.skipped and not result.expectedFailures
    )
    print("V7.10.9 Tablet-Browsertests: " +
          ("PASS (8/8)" if success else "FAIL"))
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
