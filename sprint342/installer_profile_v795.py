"""Installer permissions for disposable test fixtures only."""

INSTALLER_PERMISSIONS = frozenset({
    "projects.read",
    "measurements.read",
    "measurements.write",
    "reports.read",
    "reports.write",
    "photos.read",
    "documents.read",
    "documents.upload",
})


def configure_installer_profile(environment):
    if not getattr(environment, "owns_fixture", False):
        raise RuntimeError("Owned disposable test fixture required")

    with environment.connect() as conn:
        role = conn.execute(
            "SELECT id FROM ifc_roles "
            "WHERE code='installer' AND active=TRUE FOR UPDATE"
        ).fetchone()
        if role is None:
            raise RuntimeError("Active installer role required")

        rows = conn.execute(
            "SELECT id,code FROM ifc_permissions WHERE code=ANY(%s)",
            (sorted(INSTALLER_PERMISSIONS),)
        ).fetchall()
        if {row[1] for row in rows} != INSTALLER_PERMISSIONS:
            raise RuntimeError("Required test permissions unavailable")

        current = {
            row[0] for row in conn.execute(
                "SELECT p.code FROM ifc_role_permissions rp "
                "JOIN ifc_permissions p ON p.id=rp.permission_id "
                "WHERE rp.role_id=%s",
                (role[0],)
            ).fetchall()
        }
        if not current <= INSTALLER_PERMISSIONS:
            raise RuntimeError("Unexpected installer permissions")

        for permission_id, code in rows:
            conn.execute(
                "INSERT INTO ifc_role_permissions(role_id,permission_id) "
                "VALUES(%s,%s) ON CONFLICT DO NOTHING",
                (role[0], permission_id)
            )

        actual = {
            row[0] for row in conn.execute(
                "SELECT p.code FROM ifc_role_permissions rp "
                "JOIN ifc_permissions p ON p.id=rp.permission_id "
                "WHERE rp.role_id=%s",
                (role[0],)
            ).fetchall()
        }
        if actual != INSTALLER_PERMISSIONS:
            raise RuntimeError("Installer test profile incomplete")
