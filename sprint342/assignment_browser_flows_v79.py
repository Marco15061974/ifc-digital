"""Browser scenarios for V7.9 assignments."""
from playwright.sync_api import expect
from sprint342.browser_v75 import BrowserFlows as LegacyBrowserFlows


class AssignmentBrowserFlows(LegacyBrowserFlows):
    def ready_assignments(self):
        self.login()
        self.nav("users")
        expect(self.page.locator("#usersList tbody tr")).to_have_count(5)
        self.page.locator("#assignmentUser").select_option(
            str(self.env.ids["monteur"])
        )
        self.action(
            "#loadAssignments",
            "/api/v1/users/assignments/details", "POST", 200
        )
        expect(self.page.locator("#assignmentEditor")).to_be_visible()
        expect(self.page.locator("#assignmentStatus")).to_have_text(
            "Zuweisungen geladen."
        )

    def assignment_state(self):
        with self.env.connect() as conn:
            version = conn.execute(
                "SELECT session_version FROM ifc_users WHERE id=%s",
                (self.env.ids["monteur"],)
            ).fetchone()[0]
            audits = conn.execute(
                "SELECT count(*) FROM ifc_access_audit "
                "WHERE action IN "
                "('user.role_changed_v79','user.project_changed_v79')"
            ).fetchone()[0]
        return version, audits

    def test_79_01_overview_and_protected_user_selection(self):
        self.ready_assignments()
        expect(self.page.locator("#assignmentRole")).to_have_value(
            "installer"
        )
        expect(self.page.locator("#assignmentSummary")).to_contain_text(
            "Fassadenfolie Bürokomplex"
        )
        for account in ("admin", "extern", "inaktiv"):
            expect(self.page.locator(
                '#assignmentUser option[value="' +
                str(self.env.ids[account]) + '"]'
            )).to_have_count(0)
        expect(self.page.locator(
            '#assignmentProject option[value="PRJ-DEMO-002"]'
        )).to_have_count(0)
        self.assertEqual(self.assignment_state()[1], 0)

    def test_79_02_role_change_is_saved_and_reloadable(self):
        self.ready_assignments()
        before = self.assignment_state()
        self.page.locator("#assignmentRole").select_option("office")
        self.action(
            "#saveAssignmentRole",
            "/api/v1/users/assignments/role", "POST", 200
        )
        expect(self.page.locator("#assignmentStatus")).to_contain_text(
            "Der betroffene Benutzer muss sich neu anmelden."
        )
        expect(self.page.locator("#assignmentRole")).to_have_value(
            "office"
        )
        self.assertEqual(
            self.assignment_state(), (before[0] + 1, before[1] + 1)
        )
        self.action(
            "#loadAssignments",
            "/api/v1/users/assignments/details", "POST", 200
        )
        expect(self.page.locator("#assignmentStatus")).to_have_text(
            "Zuweisungen geladen."
        )
        expect(self.page.locator("#assignmentRole")).to_have_value(
            "office"
        )

    def test_79_03_project_change_and_revocation(self):
        self.ready_assignments()
        before = self.assignment_state()
        self.page.locator("#assignmentProject").select_option(
            "PRJ-DEMO-001"
        )
        self.page.locator("#assignmentProjectRole").select_option(
            "viewer"
        )
        self.action(
            "#saveAssignmentProject",
            "/api/v1/users/assignments/project", "POST", 200
        )
        expect(self.page.locator("#assignmentStatus")).to_contain_text(
            "Der betroffene Benutzer muss sich neu anmelden."
        )
        expect(self.page.locator("#assignmentSummary")).to_contain_text(
            "viewer"
        )
        self.assertEqual(
            self.assignment_state(), (before[0] + 1, before[1] + 1)
        )

        self.page.locator("#assignmentProject").select_option(
            "PRJ-DEMO-001"
        )
        expect(self.page.locator("#removeAssignmentProject")).to_be_enabled()
        self.action(
            "#removeAssignmentProject",
            "/api/v1/users/assignments/project", "POST", 200
        )
        expect(self.page.locator("#assignmentStatus")).to_contain_text(
            "Der betroffene Benutzer muss sich neu anmelden."
        )
        expect(self.page.locator("#assignmentSummary")).to_contain_text(
            "Keine Projektzuweisungen vorhanden."
        )
        self.assertEqual(
            self.assignment_state(), (before[0] + 2, before[1] + 2)
        )
        with self.env.connect() as conn:
            current = conn.execute(
                "SELECT count(*) FROM ifc_project_access "
                "WHERE user_id=%s AND revoked_at IS NULL",
                (self.env.ids["monteur"],)
            ).fetchone()[0]
        self.assertEqual(current, 0)

    def test_79_04_invalid_expiration_sends_no_request(self):
        self.ready_assignments()
        before = self.assignment_state()
        self.page.locator("#assignmentProject").select_option(
            "PRJ-DEMO-001"
        )
        self.page.locator("#assignmentExpiry").fill(
            "2000-01-01T12:00"
        )
        requests = []
        self.page.on(
            "request",
            lambda request: requests.append(request.url)
            if request.method == "POST" and request.url.endswith(
                "/api/v1/users/assignments/project"
            ) else None
        )
        self.press("#saveAssignmentProject")
        expect(self.page.locator("#assignmentStatus")).to_have_text(
            "Bitte ein gültiges Ablaufdatum in der Zukunft wählen."
        )
        self.assertEqual(requests, [])
        self.assertEqual(self.assignment_state(), before)

    def test_79_05_permission_withdrawal_blocks_save(self):
        self.ready_assignments()
        before = self.assignment_state()
        with self.env.connect() as conn:
            conn.execute(
                "INSERT INTO ifc_user_permissions "
                "(user_id,permission_id,allowed) "
                "SELECT %s,id,FALSE FROM ifc_permissions "
                "WHERE code='roles.manage' "
                "ON CONFLICT(user_id,permission_id) "
                "DO UPDATE SET allowed=FALSE",
                (self.env.ids["admin"],)
            )
        self.page.locator("#assignmentRole").select_option("office")
        self.action(
            "#saveAssignmentRole",
            "/api/v1/users/assignments/role", "POST", 403
        )
        expect(self.page.locator("#assignmentEditor")).to_be_hidden()
        expect(self.page.locator("#assignmentStatus")).to_contain_text(
            "Keine Berechtigung"
        )
        expect(self.page.locator("#saveAssignmentRole")).to_be_disabled()
        self.assertEqual(self.assignment_state(), before)

    def test_79_06_logout_clears_assignment_data(self):
        self.ready_assignments()
        before = self.assignment_state()
        self.nav("login")
        expect(self.page.locator("#assignmentEditor")).to_be_hidden()
        expect(self.page.locator("#assignmentSummary")).to_be_empty()
        self.action("#signOut", "/api/v1/auth/logout", "POST", 200)
        expect(self.page.locator("#loginStatus")).to_have_text(
            "Erfolgreich und serverseitig abgemeldet."
        )
        expect(self.page.locator("#assignmentIdentity")).to_be_empty()
        expect(self.page.locator("#assignmentRole")).to_be_empty()
        expect(self.page.locator("#assignmentProject")).to_be_empty()
        expect(self.page.locator("#assignmentUser")).to_be_disabled()
        expect(self.page.locator("#loadAssignments")).to_be_disabled()
        self.assertEqual(self.assignment_state(), before)

    def test_79_07_network_failure_has_no_success(self):
        self.ready_assignments()
        before = self.assignment_state()
        self.page.route(
            "**/api/v1/users/assignments/role",
            lambda route: route.abort()
        )
        self.page.locator("#assignmentRole").select_option("office")
        self.press("#saveAssignmentRole")
        expect(self.page.locator("#assignmentStatus")).to_contain_text(
            "Speicherung nicht bestätigt"
        )
        expect(self.page.locator("#assignmentEditor")).to_be_hidden()
        expect(self.page.locator("#saveAssignmentRole")).to_be_disabled()
        expect(self.page.locator("#loadAssignments")).to_be_enabled()
        self.assertEqual(self.assignment_state(), before)

    def test_79_08_logout_ignores_delayed_details(self):
        self.ready_assignments()
        before = self.assignment_state()
        held = []
        self.page.route(
            "**/api/v1/users/assignments/details",
            lambda route: held.append(route)
        )
        self.press("#loadAssignments")
        expect(self.page.locator("#assignmentStatus")).to_have_text(
            "Zuweisungen werden geladen ..."
        )
        expect(self.page.locator("#loadAssignments")).to_be_disabled()
        from time import monotonic
        deadline = monotonic() + 5
        while not held and monotonic() < deadline:
            self.page.wait_for_timeout(50)
        self.assertEqual(
            len(held), 1,
            "Die Detailanfrage wurde nicht rechtzeitig abgefangen"
        )
        response = held[0].fetch()
        self.assertEqual(response.status, 200)
        data = response.json()

        self.nav("login")
        self.action("#signOut", "/api/v1/auth/logout", "POST", 200)
        expect(self.page.locator("#loginStatus")).to_have_text(
            "Erfolgreich und serverseitig abgemeldet."
        )
        with self.page.expect_response(
            lambda result: result.url.endswith(
                "/api/v1/users/assignments/details"
            )
        ):
            held[0].fulfill(json=data)

        expect(self.page.locator("#assignmentEditor")).to_be_hidden()
        expect(self.page.locator("#assignmentIdentity")).to_be_empty()
        expect(self.page.locator("#assignmentSummary")).to_be_empty()
        expect(self.page.locator("#assignmentUser")).to_be_disabled()
        self.assertEqual(self.assignment_state(), before)

    def enable_installer_test_profile(self):
        from sprint342.installer_profile_v795 import (
            configure_installer_profile,
        )
        with self.env.connect() as conn:
            before = set(conn.execute(
                "SELECT role_id,permission_id FROM ifc_role_permissions"
            ).fetchall())

        def restore():
            with self.env.connect() as conn:
                after = set(conn.execute(
                    "SELECT role_id,permission_id FROM ifc_role_permissions"
                ).fetchall())
                for pair in after - before:
                    conn.execute(
                        "DELETE FROM ifc_role_permissions "
                        "WHERE role_id=%s AND permission_id=%s", pair
                    )

        self.addCleanup(restore)
        configure_installer_profile(self.env)

    def check_measurement_write(self, project, expected):
        self.nav("projects")
        self.page.locator("#projectSelect").select_option(project)
        self.page.locator("#permissionSelect").select_option(
            "measurements.write"
        )
        with self.page.expect_response(
            lambda response: "/api/v1/project-permissions/check?"
            in response.url and response.request.method == "GET"
        ) as pending:
            self.press("#checkAccess")
        self.assertEqual(pending.value.status, expected)
        expect(self.page.locator("#permissionStatus")).to_contain_text(
            "Server bestätigt Zugriff (200)" if expected == 200
            else "Zugriff vom Server verweigert (403)"
        )

    def test_79_09_installer_edits_only_assigned_project(self):
        self.enable_installer_test_profile()
        self.ready_assignments()
        expect(
            self.page.locator("#assignmentRolePermissions")
        ).to_contain_text("measurements.write")
        self.nav("login")
        self.action("#signOut", "/api/v1/auth/logout", "POST", 200)
        self.login("monteur")
        self.check_measurement_write("PRJ-DEMO-001", 200)
        self.check_measurement_write("PRJ-DEMO-002", 403)

    def test_79_10_viewer_cannot_edit_measurements(self):
        self.enable_installer_test_profile()
        self.ready_assignments()
        self.page.locator("#assignmentProject").select_option(
            "PRJ-DEMO-001"
        )
        self.page.locator("#assignmentProjectRole").select_option(
            "viewer"
        )
        self.action(
            "#saveAssignmentProject",
            "/api/v1/users/assignments/project", "POST", 200
        )
        expect(self.page.locator("#assignmentStatus")).to_contain_text(
            "Der betroffene Benutzer muss sich neu anmelden."
        )
        self.nav("login")
        self.action("#signOut", "/api/v1/auth/logout", "POST", 200)
        self.login("monteur")
        self.check_measurement_write("PRJ-DEMO-001", 403)
