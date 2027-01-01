"""Versioned cutting plan snapshots for the test preview."""
import json

from sprint342.material_settings_v7111 import MaterialSettingsV7111
from sprint342.measurements_v710 import (
    MeasurementInputError, MeasurementConflict,
)


class MaterialPlansV713:
    COLUMNS = (
        "id,project_id,film_name,mounting_side,version,variant,"
        "planner_version,planning_input,measurement_versions,"
        "plan_snapshot,created_by,created_at"
    )

    def __init__(self, authentication_service):
        self.auth = authentication_service
        self.settings = MaterialSettingsV7111(authentication_service)
        self.measurements = self.settings.measurements

    def _key(self, token, project_id, film_name, mounting_side, permission):
        return self.settings._key(
            token, project_id, film_name, mounting_side, permission
        )

    @staticmethod
    def _result(row):
        result = dict(zip((
            "id", "project_id", "film_name", "mounting_side",
            "version", "variant", "planner_version", "planning_input",
            "measurement_versions", "plan_snapshot",
            "created_by", "created_at",
        ), row))
        result["created_at"] = result["created_at"].isoformat()
        result["saved"] = True
        return result

    def load(self, token, project_id, film_name, mounting_side,
             version=None):
        _, key = self._key(
            token, project_id, film_name, mounting_side,
            "measurements.read"
        )
        if version is not None and (
            type(version) is not int
            or not 1 <= version <= 9223372036854775807
        ):
            raise MeasurementInputError("Invalid plan version")

        with self.auth.connect() as conn:
            conn.execute(
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
            )
            latest = conn.execute(
                "SELECT COALESCE(MAX(version),0) "
                "FROM ifc_material_plan_versions "
                "WHERE project_id=%s AND film_name=%s AND mounting_side=%s",
                key
            ).fetchone()[0]
            requested = latest if version is None else version
            row = conn.execute(
                "SELECT " + self.COLUMNS +
                " FROM ifc_material_plan_versions "
                "WHERE project_id=%s AND film_name=%s AND mounting_side=%s "
                "AND version=%s",
                key + (requested,)
            ).fetchone()
            current = conn.execute(
                "SELECT id,version FROM ifc_measurements "
                "WHERE project_id=%s AND film_name=%s AND mounting_side=%s "
                "ORDER BY id",
                key
            ).fetchall()
            self._key(
                token, project_id, film_name, mounting_side,
                "measurements.read"
            )

        if row is None:
            if version is not None:
                raise MeasurementConflict("Requested plan version not found")
            return {
                "saved": False, "version": 0, "latest_version": latest
            }

        result = self._result(row)
        stored = result["measurement_versions"]
        active = {str(uid): number for uid, number in current}
        added = sorted(int(uid) for uid in active if uid not in stored)
        removed = sorted(int(uid) for uid in stored if uid not in active)
        changed = sorted(
            int(uid) for uid in active
            if uid in stored and active[uid] != stored[uid]
        )
        result.update({
            "latest_version": latest,
            "is_latest": result["version"] == latest,
            "added_measurement_ids": added,
            "removed_measurement_ids": removed,
            "changed_measurement_ids": changed,
            "requires_review": bool(added or removed or changed),
        })
        return result

    def list_versions(self, token, project_id, film_name, mounting_side,
                      before_version=None):
        _, key = self._key(
            token, project_id, film_name, mounting_side, "measurements.read"
        )
        if before_version is not None and (
            type(before_version) is not int
            or not 1 <= before_version <= 9223372036854775807
        ):
            raise MeasurementInputError("Invalid plan cursor")
        with self.auth.connect() as conn:
            conn.execute(
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
            )
            latest = conn.execute(
                "SELECT COALESCE(MAX(version),0) "
                "FROM ifc_material_plan_versions "
                "WHERE project_id=%s AND film_name=%s AND mounting_side=%s",
                key
            ).fetchone()[0]
            cursor = "" if before_version is None else " AND p.version < %s"
            arguments = key if before_version is None else key + (before_version,)
            rows = conn.execute(
                "SELECT p.version,p.variant,p.created_at,p.created_by,"
                "u.display_name,p.measurement_versions "
                "FROM ifc_material_plan_versions p "
                "LEFT JOIN ifc_users u ON u.id=p.created_by "
                "WHERE p.project_id=%s AND p.film_name=%s "
                "AND p.mounting_side=%s" + cursor +
                " ORDER BY p.version DESC LIMIT 51",
                arguments
            ).fetchall()
            current = conn.execute(
                "SELECT id,version FROM ifc_measurements "
                "WHERE project_id=%s AND film_name=%s AND mounting_side=%s "
                "ORDER BY id", key
            ).fetchall()
            self._key(token, *key, "measurements.read")
        active = {str(uid): version for uid, version in current}
        versions = []
        for version, variant, created_at, actor, name, stored in rows[:50]:
            versions.append({
                "version": version, "variant": variant,
                "created_at": created_at.isoformat(), "created_by": actor,
                "created_by_name": name or "Benutzer #" + str(actor),
                "is_latest": version == latest,
                "requires_review": stored != active,
                "measurement_versions": stored,
            })
        return {
            "project_id": key[0], "film_name": key[1],
            "mounting_side": key[2], "latest_version": latest,
            "versions": versions,
            "next_before_version": versions[-1]["version"]
                if len(rows) > 50 else None,
        }

    def save(self, token, project_id, film_name, mounting_side,
             roll_width_mm, roll_length_mm, allowance_mm,
             orientation_state, variant, expected_version):
        from sprint342.material_plan_v711 import plan_group
        from sprint342.material_optimizer_v712 import optimized_layout

        actor_id, key = self._key(
            token, project_id, film_name, mounting_side,
            "measurements.write"
        )
        if type(expected_version) is not int or not (
            0 <= expected_version <= 9223372036854775806
        ):
            raise MeasurementInputError("Invalid expected plan version")
        if not isinstance(variant, str) or variant not in (
            "standard", "optimized"
        ):
            raise MeasurementInputError("Invalid plan variant")

        with self.auth.connect() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(713155434)")
            # Prevent corrections, additions and assignment changes
            # while the measurement snapshot is calculated and saved.
            conn.execute("LOCK TABLE ifc_measurements IN SHARE MODE")
            previous = conn.execute(
                "SELECT " + self.COLUMNS +
                " FROM ifc_material_plan_versions "
                "WHERE project_id=%s AND film_name=%s AND mounting_side=%s "
                "ORDER BY version DESC LIMIT 1",
                key
            ).fetchone()
            version = 0 if previous is None else previous[4]
            if expected_version != version:
                raise MeasurementConflict("Saved plan changed; reload")

            rows = conn.execute(
                "SELECT " + self.measurements.COLUMNS +
                " FROM ifc_measurements "
                "WHERE project_id=%s AND film_name=%s AND mounting_side=%s "
                "ORDER BY id",
                key
            ).fetchall()
            current = [self.measurements._result(row) for row in rows]
            values = self.settings._validate_settings(
                current, roll_width_mm, roll_length_mm,
                allowance_mm, orientation_state
            )
            state = values["orientation_state"]
            rotate = sorted(
                int(uid) for uid, entry in state.items()
                if entry["orientation"] == 90
            )
            reverse = sorted(
                int(uid) for uid, entry in state.items()
                if entry["orientation"] == 180
            )
            baseline = plan_group(
                current, roll_width_mm, allowance_mm, roll_length_mm,
                rotate, reverse
            )
            if not baseline["complete"]:
                raise MeasurementInputError(
                    "Only complete cutting plans can be saved"
                )

            total = conn.execute(
                "SELECT count(*) FROM ifc_measurements WHERE project_id=%s",
                (key[0],)
            ).fetchone()[0]
            baseline.update({
                "project_id": key[0],
                "excluded_position_count": total - len(current),
                "method": "same_position_rows_without_cross_position_optimization",
                "optimized": False,
            })
            snapshot = baseline
            if variant == "optimized":
                improvement = optimized_layout(baseline)
                if improvement is None:
                    raise MeasurementInputError(
                        "No improved layout; save the standard variant"
                    )
                snapshot = {
                    **baseline, **improvement,
                    "optimized": True,
                    "comparison_baseline": baseline,
                }

            inputs = {
                "project_id": key[0],
                "film_name": key[1],
                "mounting_side": key[2],
                **values,
            }
            versions = {
                str(row["id"]): row["version"] for row in current
            }
            self._key(
                token, project_id, film_name, mounting_side,
                "measurements.write"
            )

            unchanged = previous is not None and (
                previous[5] == variant
                and previous[6] == "v7.12.equal-length.v1"
                and previous[7] == inputs
                and previous[8] == versions
                and previous[9] == snapshot
            )
            if unchanged:
                saved = previous
            else:
                saved = conn.execute(
                    "INSERT INTO ifc_material_plan_versions "
                    "(project_id,film_name,mounting_side,version,variant,"
                    "planner_version,planning_input,measurement_versions,"
                    "plan_snapshot,created_by) "
                    "VALUES(%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s::jsonb,%s) "
                    "RETURNING " + self.COLUMNS,
                    key + (
                        version + 1, variant, "v7.12.equal-length.v1",
                        json.dumps(inputs), json.dumps(versions),
                        json.dumps(snapshot), actor_id,
                    )
                ).fetchone()

            result = self._result(saved)
            result.update({
                "changed": not unchanged,
                "latest_version": result["version"],
                "is_latest": True,
                "added_measurement_ids": [],
                "removed_measurement_ids": [],
                "changed_measurement_ids": [],
                "requires_review": False,
            })
        return result
