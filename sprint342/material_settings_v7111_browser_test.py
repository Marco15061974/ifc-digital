"""Tablet persistence checks for material planning settings."""
import unittest
from playwright.sync_api import expect

from sprint342.material_plan_v711_browser_test import MaterialBrowserTests
from sprint342.measurements_v710_db_test import PROJECT
from sprint342.user_invitations_v78_db_test import PASSWORD
from sprint342.material_settings_v7111 import MaterialSettingsV7111


class SettingsBrowserTests(MaterialBrowserTests):
    def wait_settings(self):
        expect(self.page.locator("#saveMaterialSettings")).to_be_enabled()

    def save_current(self):
        self.page.locator("#saveMaterialSettings").click()
        expect(self.page.locator("#materialSettingsStatus")).to_contain_text(
            "Einstellungen gespeichert"
        )

    def test_persistence_01_settings_survive_new_login(self):
        self.wait_settings()
        self.page.locator("#materialRollWidth").select_option("1810")
        self.page.locator("#materialAllowance").fill("10")
        self.page.locator("#materialRollLength").fill("12.5")
        orientation = "#materialOrientation-" + str(self.row["id"])
        self.page.locator(orientation).select_option("180")
        self.save_current()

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
        expect(self.page.locator("#measurementStatus")).to_contain_text(
            "Aufmaße geladen"
        )
        self.page.locator("#materialGroup").select_option(
            label="Testfolie · Außen"
        )
        expect(self.page.locator("#materialSettingsStatus")).to_contain_text(
            "Gespeicherte Einstellungen geladen"
        )
        expect(self.page.locator("#materialRollWidth")).to_have_value("1810")
        expect(self.page.locator("#materialAllowance")).to_have_value("10")
        expect(self.page.locator("#materialRollLength")).to_have_value("12.5")
        expect(self.page.locator(orientation)).to_have_value("180")
        self.calculate()
        expect(self.page.locator("#materialTotals")).to_contain_text(
            "2,04 lfm"
        )
        self.assertEqual(self.page_errors, [])

    def test_persistence_02_changed_measurement_requires_confirmation(self):
        self.wait_settings()
        orientation = "#materialOrientation-" + str(self.row["id"])
        self.page.locator(orientation).select_option("180")
        self.save_current()
        row = self.row
        self.measurements.correct(
            self.token, PROJECT, row["id"], row["version"],
            row["window_ref"], row["location_label"],
            600, row["height_mm"], row["quantity"],
            "Aufmass nach gespeicherter Planung korrigiert"
        )
        self.page.locator("#loadMeasurements").click()
        self.page.locator("#materialGroup").select_option(
            label="Testfolie · Außen"
        )
        expect(self.page.locator("#materialSettingsStatus")).to_contain_text(
            "Aufmaßstand geändert"
        )
        expect(self.page.locator(orientation)).to_have_value("0")
        expect(self.page.locator("#calculateMaterial")).to_be_disabled()
        expect(self.page.locator("#saveMaterialSettings")).to_be_disabled()
        self.page.locator(orientation).select_option("180")
        self.page.locator("#confirmMaterialReview").click()
        self.save_current()
        expect(self.page.locator("#materialSettingsStatus")).to_contain_text(
            "Version 2"
        )
        self.calculate()
        expect(self.page.locator("#materialCutList")).to_contain_text(
            "640 × 1040"
        )
        expect(self.page.locator("#materialCutList")).to_contain_text("180°")
        self.assertEqual(self.page_errors, [])

    def test_persistence_03_conflict_requires_reload(self):
        self.wait_settings()
        self.save_current()
        service = MaterialSettingsV7111(self.auth)
        service.save(
            self.token, PROJECT, "Testfolie", "outside",
            1810, 30500, 10,
            {str(self.row["id"]): {
                "measurement_version": self.row["version"],
                "orientation": 180,
            }},
            1
        )
        self.page.locator("#materialAllowance").fill("30")
        self.page.locator("#saveMaterialSettings").click()
        expect(self.page.locator("#materialSettingsStatus")).to_contain_text(
            "Speicherung nicht bestätigt"
        )
        expect(self.page.locator("#saveMaterialSettings")).to_be_disabled()
        self.page.locator("#reloadMaterialSettings").click()
        expect(self.page.locator("#materialSettingsStatus")).to_contain_text(
            "Gespeicherte Einstellungen geladen · Version 2"
        )
        expect(self.page.locator("#materialRollWidth")).to_have_value("1810")
        expect(self.page.locator("#materialAllowance")).to_have_value("10")
        expect(self.page.locator(
            "#materialOrientation-" + str(self.row["id"])
        )).to_have_value("180")
        expect(self.page.locator("#saveMaterialSettings")).to_be_enabled()
        self.assertEqual(self.page_errors, [])


def main():
    names = [
        name for name in unittest.defaultTestLoader.getTestCaseNames(
            SettingsBrowserTests
        )
        if name.startswith("test_persistence_")
    ]
    if len(names) != 3:
        raise RuntimeError("Expected three settings tablet tests")
    suite = unittest.TestSuite(SettingsBrowserTests(name) for name in names)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    success = (
        result.wasSuccessful() and result.testsRun == 3
        and not result.skipped and not result.expectedFailures
    )
    print("V7.11.1 Materialeinstellungen-Tablet-Tests: " +
          ("PASS (3/3)" if success else "FAIL"))
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
