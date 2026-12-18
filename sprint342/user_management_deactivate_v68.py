"""IFC Digital V6.8 - Versionierte Deaktivierung.
Nur Entwicklungs- und Testumgebung.
"""

from sprint342.auth_service_v68 import (
    AuthenticationServiceV68,
)
from sprint342.user_management_service import (
    UserManagementForbidden,
)
from sprint342.user_management_deactivate_v67 import (
    UserDeactivationError,
    UserDeactivationNotFound,
)


class UserManagementDeactivateV68:

    def __init__(self, authentication_service):
        if not isinstance(
            authentication_service,
            AuthenticationServiceV68,
        ):
            raise TypeError(
                "V6.8 authentication service required"
            )
        self.auth = authentication_service

    def deactivate_internal_user(self, token, user_id):
        actor = self.auth.authenticate(token)

        if actor is None:
            raise UserManagementForbidden(
                "Invalid session"
            )

        if not self.auth.has_permission(
            actor["id"], "users.manage"
        ):
            raise UserManagementForbidden(
                "Access denied"
            )

        if type(user_id) is not int or user_id <= 0:
            raise UserDeactivationError(
                "Invalid user ID"
            )

        if actor["id"] == user_id:
            raise UserManagementForbidden(
                "Self-deactivation forbidden"
            )

        with self.auth.connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT account_type, active
                    FROM ifc_users
                    WHERE id = %s
                    FOR UPDATE
                    """,
                    (user_id,),
                )
                row = cur.fetchone()

                if row is None or row[0] != "internal":
                    raise UserDeactivationNotFound(
                        "Internal user not found"
                    )

                if not row[1]:
                    raise UserDeactivationError(
                        "User already inactive"
                    )

                if self.auth.has_permission(
                    user_id, "users.manage"
                ):
                    raise UserManagementForbidden(
                        "Privileged account protected"
                    )

                cur.execute(
                    """
                    SELECT 1
                    FROM ifc_user_roles ur
                    JOIN ifc_roles r
                      ON r.id = ur.role_id
                    WHERE ur.user_id = %s
                      AND r.code = 'admin'
                    LIMIT 1
                    """,
                    (user_id,),
                )

                if cur.fetchone() is not None:
                    raise UserManagementForbidden(
                        "Admin account protected"
                    )

                cur.execute(
                    """
                    UPDATE ifc_users
                    SET active = FALSE,
                        session_version =
                            session_version + 1,
                        updated_at = NOW()
                    WHERE id = %s
                      AND active = TRUE
                      AND session_version < 9223372036854775807
                    RETURNING session_version
                    """,
                    (user_id,),
                )

                updated = cur.fetchone()

                if updated is None:
                    raise UserDeactivationError(
                        "Deactivation failed"
                    )

                version = updated[0]

                cur.execute(
                    """
                    INSERT INTO ifc_access_audit
                    (actor_user_id, target_user_id,
                     action, details)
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
                        "user.deactivated_v68",
                        version,
                    ),
                )

        return {
            "id": user_id,
            "active": False,
            "session_version": version,
        }
