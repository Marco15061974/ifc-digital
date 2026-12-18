"""IFC Digital V6.7 - Benutzer deaktivieren.
Nur Entwicklungs- und Testumgebung.
"""

from sprint342.user_management_service import (
    UserManagementForbidden,
)


class UserDeactivationError(ValueError):
    pass


class UserDeactivationNotFound(LookupError):
    pass


class UserManagementDeactivateV67:

    def __init__(self, authentication_service):
        self.auth = authentication_service

    def deactivate_internal_user(self, token, user_id):
        actor = self.auth.authenticate(token)

        if actor is None:
            raise UserManagementForbidden("Invalid session")

        if not self.auth.has_permission(
            actor["id"], "users.manage"
        ):
            raise UserManagementForbidden("Access denied")

        if type(user_id) is not int or user_id <= 0:
            raise UserDeactivationError("Invalid user ID")

        if actor["id"] == user_id:
            raise UserManagementForbidden(
                "Self-deactivation forbidden"
            )

        if self.auth.has_permission(
            user_id, "users.manage"
        ):
            raise UserManagementForbidden(
                "Privileged account protected"
            )

        with self.auth.connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT email, account_type, active
                    FROM ifc_users
                    WHERE id = %s
                    FOR UPDATE
                    """,
                    (user_id,),
                )
                row = cur.fetchone()

                if row is None or row[1] != "internal":
                    raise UserDeactivationNotFound(
                        "Internal user not found"
                    )

                if not row[2]:
                    raise UserDeactivationError(
                        "User already inactive"
                    )

                cur.execute(
                    """
                    SELECT 1
                    FROM ifc_user_roles ur
                    JOIN ifc_roles r ON r.id = ur.role_id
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
                        updated_at = NOW()
                    WHERE id = %s AND active = TRUE
                    RETURNING id
                    """,
                    (user_id,),
                )

                if cur.fetchone() is None:
                    raise UserDeactivationError(
                        "Deactivation failed"
                    )

                cur.execute(
                    """
                    INSERT INTO ifc_access_audit
                    (actor_user_id, target_user_id, action)
                    VALUES (%s, %s, %s)
                    """,
                    (
                        actor["id"],
                        user_id,
                        "user.deactivated_v67",
                    ),
                )

        return {
            "id": user_id,
            "active": False,
        }
