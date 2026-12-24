"""V7.8 invitation browser scenarios."""
from urllib.parse import urlsplit
from playwright.sync_api import expect
from sprint342.browser_v77 import BrowserFlows

PASSWORD = "Fiktives-Browser-V78-Passwort!"
EMAIL = "einladung-browser@ifc.example"


class InvitationBrowserFlows(BrowserFlows):
    def prepare_invitation(self):
        self.admin_token = self.login()
        self.users()
        self.form(email=EMAIL, name="Browser Einladung")
        response = self.action(
            "#saveNewUser", "/api/v1/users", "POST", 201)
        self.invited_id = response.json()["user"]["id"]
        expect(self.page.locator(
            '#inviteUser option[value="' + str(self.invited_id) + '"]'
        )).to_have_count(1)
        return self.issue_link()

    def issue_link(self):
        self.page.locator("#inviteUser").select_option(str(self.invited_id))
        self.action(
            "#createInvitation", "/api/v1/users/invitations", "POST", 201)
        expect(self.page.locator("#invitationOutput")).to_be_visible()
        link = self.page.locator("#invitationLink").input_value()
        self.assertEqual(urlsplit(link).netloc, urlsplit(self.env.origin).netloc)
        self.assertEqual(urlsplit(link).query, "")
        self.assertTrue(urlsplit(link).fragment.startswith("invite="))
        self.assertEqual(
            self.page.locator("#openInvitationLink").get_attribute("href"),
            link)
        return link

    def open_page(self, link):
        page = self.context.new_page()
        page.set_default_timeout(10000)
        page.on("pageerror", lambda error: self.js_errors.append(str(error)))
        page.goto(link)
        return page

    def press_page(self, page, selector):
        target = page.locator(selector)
        if self.profile[3]:
            target.tap()
        else:
            target.click()

    def action_page(self, page, selector, path, status):
        with page.expect_response(lambda response:
                urlsplit(response.url).path == path and
                response.request.method == "POST") as event:
            self.press_page(page, selector)
        response = event.value
        self.assertEqual(response.status, status)
        return response

    def submit_password(self, page, status=200):
        page.locator("#invitationPassword").fill(PASSWORD)
        page.locator("#invitationPasswordConfirm").fill(PASSWORD)
        response = self.action_page(
            page, "#acceptInvitation", "/api/v1/invitations/accept", status)
        expect(page.locator("#invitationPassword")).to_have_value("")
        expect(page.locator("#invitationPasswordConfirm")).to_have_value("")
        return response

    def invitation_state(self):
        with self.env.connect() as conn:
            return conn.execute(
                "SELECT password_hash,active,session_version "
                "FROM ifc_users WHERE id=%s", (self.invited_id,)
            ).fetchone()

    def test_78_01_password_approval_and_first_login(self):
        link = self.prepare_invitation()
        page = self.open_page(link)
        expect(page.locator("#acceptInvitationForm")).to_be_visible()
        self.assertEqual(urlsplit(page.url).fragment, "")
        self.submit_password(page)
        expect(page.locator("#invitationAcceptStatus")).to_contain_text(
            "wartet auf die Freigabe")
        expect(page.locator("#acceptInvitation")).to_be_disabled()
        expect(page.locator("#userTag")).to_have_text("Nicht angemeldet")
        self.assertEqual(self.invitation_state()[1:], (False, 1))

        self.press_page(page, "#cancelInvitation")
        page.locator("#email").fill(EMAIL)
        page.locator("#password").fill(PASSWORD)
        self.action_page(page, "#signIn", "/api/v1/auth/login", 401)
        expect(page.locator("#loginStatus")).to_have_text(
            "Anmeldung abgelehnt (401).")

        self.users()
        self.press('[data-user-status="' + str(self.invited_id) + '"]')
        self.action("#confirmUserStatus",
                    "/api/v1/users/reactivate", "POST", 200)

        page.locator("#email").fill(EMAIL)
        page.locator("#password").fill(PASSWORD)
        self.action_page(page, "#signIn", "/api/v1/auth/login", 200)
        expect(page.locator("#loginStatus")).to_have_text(
            "Staging-Anmeldung erfolgreich.")
        with self.env.connect() as conn:
            roles = conn.execute(
                "SELECT count(*) FROM ifc_user_roles WHERE user_id=%s",
                (self.invited_id,)).fetchone()[0]
            projects = conn.execute(
                "SELECT count(*) FROM ifc_project_access WHERE user_id=%s",
                (self.invited_id,)).fetchone()[0]
        self.assertEqual((roles, projects), (0, 0))

        replay = self.open_page(link)
        self.submit_password(replay, 400)
        expect(replay.locator("#invitationAcceptStatus")).to_contain_text(
            "bereits verwendet")

    def test_78_02_password_mismatch_sends_no_request(self):
        page = self.open_page(self.prepare_invitation())
        requests = []
        page.on("request", lambda r: requests.append(r.url)
                if r.url.endswith("/api/v1/invitations/accept") else None)
        page.locator("#invitationPassword").fill(PASSWORD)
        page.locator("#invitationPasswordConfirm").fill(PASSWORD + "-anders")
        self.press_page(page, "#acceptInvitation")
        expect(page.locator("#invitationAcceptStatus")).to_contain_text(
            "stimmen nicht überein")
        expect(page.locator("#invitationPassword")).to_have_value("")
        expect(page.locator("#invitationPasswordConfirm")).to_have_value("")
        self.assertEqual(requests, [])
        self.assertEqual(self.invitation_state(), (None, False, 0))

    def test_78_03_new_link_replaces_old_link(self):
        old = self.prepare_invitation()
        new = self.issue_link()
        self.assertNotEqual(old, new)
        old_page = self.open_page(old)
        self.submit_password(old_page, 400)
        expect(old_page.locator("#invitationAcceptStatus")).to_contain_text(
            "ungültig")
        self.assertEqual(self.invitation_state(), (None, False, 0))
        new_page = self.open_page(new)
        self.submit_password(new_page)
        expect(new_page.locator("#invitationAcceptStatus")).to_contain_text(
            "Passwort festgelegt")

    def test_78_04_expired_invitation_is_rejected(self):
        link = self.prepare_invitation()
        with self.env.connect() as conn:
            conn.execute(
                "UPDATE ifc_user_invitations "
                "SET created_at=clock_timestamp()-INTERVAL '48 hours', "
                "expires_at=clock_timestamp()-INTERVAL '24 hours' "
                "WHERE user_id=%s", (self.invited_id,))
        page = self.open_page(link)
        self.submit_password(page, 400)
        expect(page.locator("#invitationAcceptStatus")).to_contain_text(
            "abgelaufen")
        expect(page.locator("#acceptInvitation")).to_be_disabled()
        self.assertEqual(self.invitation_state(), (None, False, 0))

    def test_78_05_malformed_link_is_removed_and_disabled(self):
        requests = []
        self.context.on("request", lambda r: requests.append(r.url)
                        if r.url.endswith("/api/v1/invitations/accept")
                        else None)
        page = self.open_page(self.env.origin + "/premium#invite=ungueltig")
        expect(page.locator("#invitationAcceptStatus")).to_contain_text(
            "Einladungslink ist ungültig")
        expect(page.locator("#acceptInvitation")).to_be_disabled()
        expect(page.locator("#invitationPassword")).to_be_disabled()
        self.assertEqual(urlsplit(page.url).fragment, "")
        self.assertEqual(requests, [])

    def test_78_06_pending_submission_is_not_duplicated(self):
        page = self.open_page(self.prepare_invitation())
        held = []
        page.route("**/api/v1/invitations/accept",
                   lambda route: held.append(route))
        page.locator("#invitationPassword").fill(PASSWORD)
        page.locator("#invitationPasswordConfirm").fill(PASSWORD)
        self.press_page(page, "#acceptInvitation")
        expect(page.locator("#invitationAcceptStatus")).to_have_text(
            "Passwort wird festgelegt ...")
        expect(page.locator("#acceptInvitation")).to_be_disabled()
        self.assertEqual(len(held), 1)
        page.locator("#acceptInvitationForm").evaluate(
            "form => form.requestSubmit()")
        self.assertEqual(len(held), 1)
        with page.expect_response(lambda response:
                urlsplit(response.url).path ==
                "/api/v1/invitations/accept") as event:
            held[0].continue_()
        self.assertEqual(event.value.status, 200)
        expect(page.locator("#invitationAcceptStatus")).to_contain_text(
            "Passwort festgelegt")
        self.assertEqual(len(held), 1)

    def test_78_07_logout_clears_invitation_link(self):
        self.prepare_invitation()
        self.assertTrue(self.page.locator("#invitationLink").input_value())
        self.nav("login")
        self.action("#signOut", "/api/v1/auth/logout", "POST", 200)
        expect(self.page.locator("#loginStatus")).to_have_text(
            "Erfolgreich und serverseitig abgemeldet.")
        expect(self.page.locator("#invitationLink")).to_have_value("")
        self.assertIsNone(self.page.locator(
            "#openInvitationLink").get_attribute("href"))
        self.nav("users")
        expect(self.page.locator("#invitationOutput")).to_be_hidden()
        expect(self.page.locator("#createInvitation")).to_be_disabled()
        expect(self.page.locator("#inviteUser")).to_be_disabled()

    def test_78_08_permission_withdrawal_clears_output(self):
        self.prepare_invitation()
        with self.env.connect() as conn:
            conn.execute(
                "INSERT INTO ifc_user_permissions "
                "(user_id,permission_id,allowed) "
                "SELECT %s,id,FALSE FROM ifc_permissions "
                "WHERE code='users.manage'", (self.env.ids["admin"],))
        self.action("#createInvitation",
                    "/api/v1/users/invitations", "POST", 403)
        expect(self.page.locator("#usersStatus")).to_have_text(
            "Keine Berechtigung.")
        expect(self.page.locator("#invitationLink")).to_have_value("")
        expect(self.page.locator("#invitationOutput")).to_be_hidden()
        expect(self.page.locator("#createInvitation")).to_be_disabled()
        expect(self.page.locator("#usersList")).to_be_empty()

    def test_78_09_connection_failure_shows_no_old_link(self):
        self.prepare_invitation()
        self.page.route("**/api/v1/users/invitations",
                        lambda route: route.abort())
        self.press("#createInvitation")
        expect(self.page.locator("#invitationAdminStatus")).to_have_text(
            "Einladung nicht bestätigt. Bitte erneut versuchen.")
        expect(self.page.locator("#invitationLink")).to_have_value("")
        expect(self.page.locator("#invitationOutput")).to_be_hidden()
        expect(self.page.locator("#createInvitation")).to_be_enabled()
        self.assertEqual(self.invitation_state(), (None, False, 0))

    def test_78_10_installer_has_no_invitation_controls(self):
        self.login("monteur")
        self.users(403)
        expect(self.page.locator("#inviteUser")).to_be_disabled()
        expect(self.page.locator("#createInvitation")).to_be_disabled()
        expect(self.page.locator("#invitationLink")).to_have_value("")
        expect(self.page.locator("#invitationOutput")).to_be_hidden()

    def test_78_11_code_removed_and_not_stored(self):
        link = self.prepare_invitation()
        code = urlsplit(link).fragment.split("=", 1)[1]
        urls = []
        self.context.on("request", lambda request: urls.append(request.url))
        page = self.open_page(link)
        expect(page.locator("#invitationPassword")).to_be_enabled()
        self.assertEqual(urlsplit(page.url).fragment, "")
        self.assertEqual(urlsplit(page.url).query, "")
        self.submit_password(page)
        expect(page.locator("#invitationAcceptStatus")).to_contain_text(
            "Passwort festgelegt")
        stored = page.evaluate(
            "JSON.stringify([Object.entries(localStorage),"
            "Object.entries(sessionStorage)])")
        self.assertNotIn(code, stored)
        self.assertNotIn(PASSWORD, stored)
        for url in urls:
            self.assertNotIn(code, url)
            self.assertNotIn(PASSWORD, url)

    def test_78_12_storage_failure_has_no_success_message(self):
        page = self.open_page(self.prepare_invitation())
        with self.env.connect() as conn:
            conn.execute("""
                CREATE FUNCTION ifc_v78_browser_reject_audit() RETURNS trigger
                LANGUAGE plpgsql AS $$
                BEGIN
                    IF NEW.action='user.invitation_accepted_v78' THEN
                        RAISE EXCEPTION 'intentional browser audit failure';
                    END IF;
                    RETURN NEW;
                END;
                $$;
                CREATE TRIGGER ifc_v78_browser_audit_failure BEFORE INSERT
                ON ifc_access_audit FOR EACH ROW
                EXECUTE FUNCTION ifc_v78_browser_reject_audit();
            """)
        try:
            self.submit_password(page, 503)
            expect(page.locator("#invitationAcceptStatus")).to_have_text(
                "Passwortvergabe nicht bestätigt. Bitte beim Büro nachfragen.")
            expect(page.locator("#acceptInvitation")).to_be_enabled()
            self.assertEqual(self.invitation_state(), (None, False, 0))
            with self.env.connect() as conn:
                consumed = conn.execute(
                    "SELECT consumed_at FROM ifc_user_invitations "
                    "WHERE user_id=%s", (self.invited_id,)
                ).fetchone()[0]
            self.assertIsNone(consumed)
        finally:
            with self.env.connect() as conn:
                conn.execute(
                    "DROP TRIGGER ifc_v78_browser_audit_failure "
                    "ON ifc_access_audit")
                conn.execute("DROP FUNCTION ifc_v78_browser_reject_audit()")
        self.submit_password(page)
        expect(page.locator("#invitationAcceptStatus")).to_contain_text(
            "Passwort festgelegt")
