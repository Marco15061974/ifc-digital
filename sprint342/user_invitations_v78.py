"""V7.8 invitation foundation. Development and tests only."""
import hashlib
import re
import secrets

from auth import hash_password
from sprint342.auth_service_v68 import AuthenticationServiceV68
from sprint342.user_management_service import UserManagementForbidden


class InvitationUnavailable(ValueError):
    pass


class InvitationPasswordError(ValueError):
    pass


class UserInvitationsV78:
    def __init__(self, authentication_service):
        if not isinstance(authentication_service, AuthenticationServiceV68):
            raise TypeError("V6.8 authentication required")
        self.auth = authentication_service

    def _actor(self, token):
        actor = self.auth.authenticate(token)
        if actor is None:
            raise UserManagementForbidden("Invalid session")
        if not self.auth.has_permission(actor["id"], "users.manage"):
            raise UserManagementForbidden("Access denied")
        return actor["id"]

    @staticmethod
    def _target(conn, user_id):
        row = conn.execute("""
            SELECT id, email, session_version FROM ifc_users u
            WHERE id=%s AND account_type='internal'
              AND active=FALSE AND password_hash IS NULL
              AND NOT EXISTS (
                  SELECT 1 FROM ifc_user_roles WHERE user_id=u.id)
              AND NOT EXISTS (
                  SELECT 1 FROM ifc_user_permissions WHERE user_id=u.id)
              AND NOT EXISTS (
                  SELECT 1 FROM ifc_project_access WHERE user_id=u.id)
            FOR UPDATE
        """, (user_id,)).fetchone()
        if row is None:
            raise InvitationUnavailable("Invitation unavailable")
        return row

    def issue(self, token, user_id):
        actor_id = self._actor(token)
        if type(user_id) is not int or user_id <= 0:
            raise InvitationUnavailable("Invitation unavailable")
        raw = secrets.token_urlsafe(32)
        digest = hashlib.sha256(raw.encode("ascii")).hexdigest()

        with self.auth.connect() as conn:
            target = self._target(conn, user_id)
            conn.execute("""
                UPDATE ifc_user_invitations SET revoked_at=clock_timestamp()
                WHERE user_id=%s AND consumed_at IS NULL AND revoked_at IS NULL
            """, (user_id,))
            invitation_id, expiry = conn.execute("""
                INSERT INTO ifc_user_invitations
                    (user_id, issued_by, email, session_version,
                     token_digest, expires_at)
                VALUES (%s,%s,%s,%s,%s,
                        clock_timestamp() + INTERVAL '24 hours')
                RETURNING id, expires_at
            """, (user_id, actor_id, target[1], target[2], digest)).fetchone()
            conn.execute("""
                INSERT INTO ifc_access_audit
                    (actor_user_id,target_user_id,action,details)
                VALUES (%s,%s,'user.invited_v78',
                        jsonb_build_object('invitation_id',%s))
            """, (actor_id, user_id, invitation_id))

        return {
            "id": invitation_id,
            "user_id": user_id,
            "invitation_token": raw,
            "expires_at": expiry.isoformat(),
        }

    def accept(self, invitation_token, password):
        if (not isinstance(invitation_token, str) or
                not re.fullmatch(r"[A-Za-z0-9_-]{43}", invitation_token)):
            raise InvitationUnavailable("Invitation unavailable")
        if not isinstance(password, str) or not 12 <= len(password) <= 128:
            raise InvitationPasswordError(
                "Password must have 12 to 128 characters")
        digest = hashlib.sha256(
            invitation_token.encode("ascii")).hexdigest()

        with self.auth.connect() as conn:
            found = conn.execute("""
                SELECT user_id FROM ifc_user_invitations WHERE token_digest=%s
            """, (digest,)).fetchone()
            if found is None:
                raise InvitationUnavailable("Invitation unavailable")

            # Gleiche Sperrreihenfolge wie issue(): Benutzer, dann Einladung.
            target = self._target(conn, found[0])
            invitation = conn.execute("""
                SELECT id, issued_by, email, session_version
                FROM ifc_user_invitations
                WHERE token_digest=%s AND consumed_at IS NULL
                  AND revoked_at IS NULL AND expires_at > clock_timestamp()
                FOR UPDATE
            """, (digest,)).fetchone()

            if (invitation is None or invitation[2] != target[1] or
                    invitation[3] != target[2] or
                    not self.auth.has_permission(invitation[1], "users.manage")):
                raise InvitationUnavailable("Invitation unavailable")

            updated = conn.execute("""
                UPDATE ifc_users SET password_hash=%s,
                    session_version=session_version+1,
                    updated_at=clock_timestamp()
                WHERE id=%s AND session_version < 9223372036854775807
                RETURNING id
            """, (hash_password(password), target[0])).fetchone()
            if updated is None:
                raise InvitationUnavailable("Invitation unavailable")

            conn.execute("""
                UPDATE ifc_user_invitations SET consumed_at=clock_timestamp()
                WHERE id=%s
            """, (invitation[0],))
            conn.execute("""
                INSERT INTO ifc_access_audit
                    (actor_user_id,target_user_id,action,details)
                VALUES (NULL,%s,'user.invitation_accepted_v78',
                        jsonb_build_object('invitation_id',%s))
            """, (target[0], invitation[0]))

        return {
            "user_id": target[0],
            "active": False,
            "approval_required": True,
        }
