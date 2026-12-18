"""IFC Digital V6.8 - Sichere Wiederaktivierung.
Nur Entwicklungs- und Testumgebung.
"""

from sprint342.auth_service_v68 import AuthenticationServiceV68
from sprint342.user_management_service import UserManagementForbidden


class UserReactivationError(ValueError):
    pass


class UserReactivationNotFound(LookupError):
    pass


class UserManagementReactivateV68:

    def __init__(self, authentication_service):
        if not isinstance(
            authentication_service, AuthenticationServiceV68
        ):
            raise TypeError("V6.8 authentication required")
        self.auth = authentication_service

    def reactivate_internal_user(self, token, user_id):
        actor = self.auth.authenticate(token)

        if actor is None:
            raise UserManagementForbidden("Invalid session")

        if not self.auth.has_permission(
            actor["id"], "users.manage"
        ):
            raise UserManagementForbidden("Access denied")

        if type(user_id) is not int or user_id <= 0:
            raise UserReactivationError("Invalid user ID")

        with self.auth.connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT account_type, active,
                           password_hash, session_version
                    FROM ifc_users
                    WHERE id = %s
                    FOR UPDATE
                    """,
                    (user_id,),
                )
                row = cur.fetchone()

                if row is None or row[0] != "internal":
                    raise UserReactivationNotFound(
                        "Internal user not found"
                    )

                if row[1]:
                    raise UserReactivationError(
                        "User already active"
                    )

                if not row[2]:
                    raise UserReactivationError(
                        "Account credentials missing"
                    )

                cur.execute(
                    """
                    SELECT EXISTS (
                        SELECT 1
                        FROM ifc_user_roles ur
                        JOIN ifc_roles r ON r.id = ur.role_id
                        WHERE ur.user_id = %s
                          AND r.code = 'admin'
                    ) OR EXISTS (
                        SELECT 1
                        FROM ifc_user_roles ur
                        JOIN ifc_roles r ON r.id = ur.role_id
                        JOIN ifc_role_permissions rp
                          ON rp.role_id = r.id
                        JOIN ifc_permissions p
                          ON p.id = rp.permission_id
                        WHERE ur.user_id = %s
                          AND p.code IN (
                              'users.manage', 'roles.manage'
                          )
                    ) OR EXISTS (
                        SELECT 1
                        FROM ifc_user_permissions up
                        JOIN ifc_permissions p
                          ON p.id = up.permission_id
                        WHERE up.user_id = %s
                          AND up.allowed = TRUE
                          AND p.code IN (
                              'users.manage', 'roles.manage'
                          )
                    )
                    """,
                    (user_id, user_id, user_id),
                )

                if cur.fetchone()[0]:
                    raise UserManagementForbidden(
                        "Privileged account protected"
                    )

                cur.execute(
                    """
                    UPDATE ifc_users
                    SET active = TRUE,
                        session_version = session_version + 1,
                        updated_at = NOW()
                    WHERE id = %s
                      AND active = FALSE
                      AND session_version < 9223372036854775807
                    RETURNING session_version
                    """,
                    (user_id,),
                )
                updated = cur.fetchone()

                if updated is None:
                    raise UserReactivationError(
                        "Reactivation failed"
                    )

                version = updated[0]

                cur.execute(
                    """
                    INSERT INTO ifc_access_audit
                    (actor_user_id, target_user_id, action, details)
                    VALUES (
                        %s, %s, %s,
                        jsonb_build_object(
                            'session_version', %s
                        )
                    )
                    """,
                    (
                        actor["id"],
                        user_id,
                        "user.reactivated_v68",
                        version,
                    ),
                )

        return {
            "id": user_id,
            "active": True,
            "session_version": version,
        }
