"""V7.9 role and project assignments. Development and tests only."""
import json
from datetime import datetime, timezone

from project_permissions import ProjectPermissionService
from sprint342.auth_service_v68 import AuthenticationServiceV68
from sprint342.user_management_service import UserManagementForbidden


OPERATIONAL_ROLES = frozenset({"installer", "surveyor", "office"})
PROJECT_ROLES = frozenset({"viewer", "editor", "approver"})
DEMO_PROJECTS = {
    "PRJ-DEMO-001": "Fassadenfolie Bürokomplex",
    "PRJ-DEMO-002": "Sonnenschutz Schulzentrum",
    "PRJ-DEMO-003": "Sicherheitsfolie Klinik",
    "PRJ-DEMO-004": "Designfolie Showroom",
}


class AssignmentInputError(ValueError):
    pass


class AssignmentConflict(ValueError):
    pass


class UserAssignmentsV79:
    def __init__(self, authentication_service):
        if not isinstance(authentication_service, AuthenticationServiceV68):
            raise TypeError("V6.8 authentication required")
        self.auth = authentication_service
        self.projects = ProjectPermissionService(self.auth)

    def _actor(self, token, permission):
        actor = self.auth.authenticate(token)
        if actor is None:
            raise UserManagementForbidden("Invalid session")
        if not self.auth.has_permission(actor["id"], permission):
            raise UserManagementForbidden("Access denied")
        return actor["id"]

    @staticmethod
    def _target(conn, user_id, actor_id):
        if type(user_id) is not int or user_id <= 0:
            raise AssignmentInputError("Invalid user ID")
        if user_id == actor_id:
            raise UserManagementForbidden("Self-assignment forbidden")
        row = conn.execute("""
            SELECT account_type, active,
                   (password_hash IS NOT NULL AND password_hash <> ''),
                   session_version
            FROM ifc_users WHERE id=%s FOR UPDATE
        """, (user_id,)).fetchone()
        if row is None or row[:3] != ("internal", True, True):
            raise AssignmentConflict("Active internal account required")

        roles = [item[0] for item in conn.execute("""
            SELECT r.code FROM ifc_user_roles ur
            JOIN ifc_roles r ON r.id=ur.role_id
            WHERE ur.user_id=%s ORDER BY r.code
        """, (user_id,)).fetchall()]
        if any(role not in OPERATIONAL_ROLES for role in roles):
            raise UserManagementForbidden("Protected account")

        privileged = conn.execute("""
            SELECT p.code FROM ifc_user_roles ur
            JOIN ifc_role_permissions rp ON rp.role_id=ur.role_id
            JOIN ifc_permissions p ON p.id=rp.permission_id
            WHERE ur.user_id=%s
              AND p.code IN ('users.manage','roles.manage','assignments.manage')
            UNION
            SELECT p.code FROM ifc_user_permissions up
            JOIN ifc_permissions p ON p.id=up.permission_id
            WHERE up.user_id=%s AND up.allowed=TRUE
              AND p.code IN ('users.manage','roles.manage','assignments.manage')
        """, (user_id, user_id)).fetchone()
        if privileged is not None:
            raise UserManagementForbidden("Protected account")
        return roles

    @staticmethod
    def _changed(conn, actor_id, user_id, action, details):
        row = conn.execute("""
            UPDATE ifc_users
            SET session_version=session_version+1,
                updated_at=clock_timestamp()
            WHERE id=%s AND session_version < 9223372036854775807
            RETURNING session_version
        """, (user_id,)).fetchone()
        if row is None:
            raise AssignmentConflict("Session version unavailable")
        conn.execute("""
            INSERT INTO ifc_access_audit
                (actor_user_id,target_user_id,action,details)
            VALUES (%s,%s,%s,%s::jsonb)
        """, (actor_id, user_id, action, json.dumps(details)))
        return row[0]

    def set_role(self, token, user_id, role_code):
        actor_id = self._actor(token, "roles.manage")
        if role_code is not None and (
                not isinstance(role_code, str) or
                role_code not in OPERATIONAL_ROLES):
            raise AssignmentInputError("Unsupported operational role")

        with self.auth.connect() as conn:
            before = self._target(conn, user_id, actor_id)
            self._actor(token, "roles.manage")
            role_id = None
            if role_code is not None:
                role = conn.execute("""
                    SELECT id FROM ifc_roles
                    WHERE code=%s AND active=TRUE FOR SHARE
                """, (role_code,)).fetchone()
                if role is None:
                    raise AssignmentConflict("Role unavailable")
                role_id = role[0]
                privileged = conn.execute("""
                    SELECT p.code FROM ifc_role_permissions rp
                    JOIN ifc_permissions p ON p.id=rp.permission_id
                    WHERE rp.role_id=%s AND p.code IN (
                        'users.manage','roles.manage','assignments.manage')
                """, (role_id,)).fetchone()
                if privileged is not None:
                    raise UserManagementForbidden("Privileged role protected")

            after = [] if role_code is None else [role_code]
            if before == after:
                return {
                    "user_id": user_id, "roles": after,
                    "changed": False, "login_required": False,
                }

            conn.execute(
                "DELETE FROM ifc_user_roles WHERE user_id=%s", (user_id,))
            if role_id is not None:
                conn.execute("""
                    INSERT INTO ifc_user_roles (user_id,role_id)
                    VALUES (%s,%s)
                """, (user_id, role_id))
            version = self._changed(
                conn, actor_id, user_id, "user.role_changed_v79",
                {"before": before, "after": after})

        return {
            "user_id": user_id, "roles": after, "changed": True,
            "session_version": version, "login_required": True,
        }

    def _project_actor(self, token, project_id):
        actor_id = self._actor(token, "assignments.manage")
        if not isinstance(project_id, str) or project_id not in DEMO_PROJECTS:
            raise AssignmentInputError("Unknown demo project")
        if not self.projects.can_access(
                actor_id, project_id, "assignments.manage"):
            raise UserManagementForbidden("Project assignment access denied")
        return actor_id

    def set_project(self, token, user_id, project_id,
                    access_role, expires_at=None):
        actor_id = self._project_actor(token, project_id)
        if access_role is not None and (
                not isinstance(access_role, str) or
                access_role not in PROJECT_ROLES):
            raise AssignmentInputError("Unsupported project role")
        if access_role is None and expires_at is not None:
            raise AssignmentInputError("Revocation has no expiration")
        if expires_at is not None:
            if (not isinstance(expires_at, datetime) or
                    expires_at.tzinfo is None or
                    expires_at.utcoffset() is None or
                    expires_at <= datetime.now(timezone.utc)):
                raise AssignmentInputError("Invalid expiration")
            expires_at = expires_at.astimezone(timezone.utc)

        after = {
            "access_role": access_role,
            "expires_at": expires_at.isoformat() if expires_at else None,
        }
        with self.auth.connect() as conn:
            self._target(conn, user_id, actor_id)
            self._project_actor(token, project_id)
            row = conn.execute("""
                SELECT id,access_role,expires_at
                FROM ifc_project_access
                WHERE user_id=%s AND project_id=%s AND revoked_at IS NULL
                FOR UPDATE
            """, (user_id, project_id)).fetchone()
            before = None if row is None else {
                "access_role": row[1],
                "expires_at": row[2].isoformat() if row[2] else None,
            }
            if (before == after or
                    (row is None and access_role is None)):
                return {
                    "user_id": user_id, "project_id": project_id,
                    **after, "changed": False, "login_required": False,
                }

            if access_role is None:
                conn.execute("""
                    UPDATE ifc_project_access SET revoked_at=clock_timestamp()
                    WHERE id=%s
                """, (row[0],))
            else:
                conn.execute("""
                    INSERT INTO ifc_project_access
                        (user_id,project_id,access_role,expires_at)
                    VALUES (%s,%s,%s,%s)
                    ON CONFLICT (user_id,project_id) WHERE revoked_at IS NULL
                    DO UPDATE SET access_role=EXCLUDED.access_role,
                        expires_at=EXCLUDED.expires_at,
                        granted_at=clock_timestamp()
                """, (user_id, project_id, access_role, expires_at))

            version = self._changed(
                conn, actor_id, user_id, "user.project_changed_v79",
                {"project_id": project_id, "before": before, "after": after})

        return {
            "user_id": user_id, "project_id": project_id, **after,
            "changed": True, "session_version": version,
            "login_required": True,
        }

    def get_options(self, token):
        actor_id = self._actor(token, "roles.manage")
        self._actor(token, "assignments.manage")
        with self.auth.connect() as conn:
            rows = conn.execute("""
                SELECT r.code,r.label,
                    COALESCE(array_agg(p.code ORDER BY p.code)
                        FILTER (WHERE p.code IS NOT NULL),ARRAY[]::text[])
                FROM ifc_roles r
                LEFT JOIN ifc_role_permissions rp ON rp.role_id=r.id
                LEFT JOIN ifc_permissions p ON p.id=rp.permission_id
                WHERE r.active=TRUE AND r.code=ANY(%s)
                  AND NOT EXISTS (
                    SELECT 1 FROM ifc_role_permissions guard
                    JOIN ifc_permissions gp ON gp.id=guard.permission_id
                    WHERE guard.role_id=r.id AND gp.code IN (
                        'users.manage','roles.manage','assignments.manage'))
                GROUP BY r.id,r.code,r.label ORDER BY r.label
            """, (sorted(OPERATIONAL_ROLES),)).fetchall()

        projects = [
            {"id": project_id, "name": name}
            for project_id, name in DEMO_PROJECTS.items()
            if self.projects.can_access(
                actor_id, project_id, "assignments.manage")
        ]
        return {
            "roles": [
                {"code": row[0], "label": row[1], "permissions": row[2]}
                for row in rows
            ],
            "projects": projects,
            "project_roles": sorted(PROJECT_ROLES),
        }

    def describe(self, token, user_id):
        actor_id = self._actor(token, "roles.manage")
        self._actor(token, "assignments.manage")
        visible = [
            project_id for project_id in DEMO_PROJECTS
            if self.projects.can_access(
                actor_id, project_id, "assignments.manage")
        ]
        with self.auth.connect() as conn:
            roles = self._target(conn, user_id, actor_id)
            user = conn.execute("""
                SELECT email,display_name,session_version
                FROM ifc_users WHERE id=%s
            """, (user_id,)).fetchone()
            rows = conn.execute("""
                SELECT project_id,access_role,expires_at,
                    (expires_at IS NOT NULL AND expires_at<=clock_timestamp())
                FROM ifc_project_access
                WHERE user_id=%s AND revoked_at IS NULL
                  AND project_id=ANY(%s)
                ORDER BY project_id
            """, (user_id, visible)).fetchall()
            permissions = self.auth.get_permissions(user_id)

        return {
            "user_id": user_id, "email": user[0],
            "display_name": user[1], "session_version": user[2],
            "roles": roles, "permissions": permissions,
            "projects": [
                {
                    "project_id": row[0], "access_role": row[1],
                    "expires_at": row[2].isoformat() if row[2] else None,
                    "expired": row[3],
                }
                for row in rows
            ],
        }
