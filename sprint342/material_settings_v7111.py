"""Persistent material settings with versioned measurement references."""
import json

from sprint342.measurements_v710 import (
    MeasurementsV710, MeasurementInputError, MeasurementConflict,
)


class MaterialSettingsV7111:
    COLUMNS = (
        "id,project_id,film_name,mounting_side,roll_width_mm,"
        "roll_length_mm,allowance_mm,orientation_state,version,"
        "updated_by,updated_at"
    )

    def __init__(self, authentication_service):
        self.measurements = MeasurementsV710(authentication_service)
        self.auth = authentication_service

    def _key(self, token, project_id, film_name, mounting_side, permission):
        actor_id = self.measurements._actor(token, project_id, permission)
        film_name = self.measurements._text(film_name, "film name", 1, 160)
        if mounting_side not in ("inside", "outside"):
            raise MeasurementInputError("Invalid mounting side")
        return actor_id, (project_id, film_name, mounting_side)

    @staticmethod
    def _result(row):
        result = dict(zip((
            "id", "project_id", "film_name", "mounting_side",
            "roll_width_mm", "roll_length_mm", "allowance_mm",
            "orientation_state", "version", "updated_by", "updated_at",
        ), row))
        result["updated_at"] = result["updated_at"].isoformat()
        return result

    def load(self, token, project_id, film_name, mounting_side):
        actor_id, key = self._key(
            token, project_id, film_name, mounting_side, "measurements.read"
        )
        with self.auth.connect() as conn:
            row = conn.execute(
                "SELECT " + self.COLUMNS + " FROM ifc_material_settings "
                "WHERE project_id=%s AND film_name=%s AND mounting_side=%s",
                key
            ).fetchone()
            current = conn.execute(
                "SELECT id,version FROM ifc_measurements "
                "WHERE project_id=%s AND film_name=%s AND mounting_side=%s "
                "ORDER BY id",
                key
            ).fetchall()
            self._key(
                token, project_id, film_name, mounting_side, "measurements.read"
            )

        if row is None:
            return {"saved": False, "version": 0}
        result = self._result(row)
        stored = result["orientation_state"]
        active = {}
        review = []
        current_ids = {str(uid) for uid, version in current}
        for uid, version in current:
            entry = stored.get(str(uid))
            if entry is not None and entry["measurement_version"] == version:
                active[str(uid)] = entry["orientation"]
            else:
                review.append(uid)
        removed = sorted(int(uid) for uid in stored if uid not in current_ids)
        result["saved"] = True
        result["active_orientations"] = active
        result["review_measurement_ids"] = review
        result["removed_measurement_ids"] = removed
        result["requires_review"] = bool(review or removed)
        return result

    @staticmethod
    def _validate_settings(rows, roll_width_mm, roll_length_mm,
                           allowance_mm, orientation_state):
        from sprint342.material_plan_v711 import (
            plan_group, MaterialPlanInputError,
        )

        if type(roll_width_mm) is not int or roll_width_mm not in (915, 1520, 1810):
            raise MeasurementInputError("Invalid roll width")
        if not isinstance(orientation_state, dict) or len(orientation_state) > 2000:
            raise MeasurementInputError("Invalid orientation state")
        current = {str(row["id"]): row for row in rows}
        if set(orientation_state) != set(current):
            raise MeasurementConflict("Measurement positions changed; reload")

        allow_90 = []
        reverse_180 = []
        for uid, entry in orientation_state.items():
            if not isinstance(entry, dict) or set(entry) != {
                "measurement_version", "orientation"
            }:
                raise MeasurementInputError("Invalid orientation entry")
            if type(entry["measurement_version"]) is not int:
                raise MeasurementInputError("Invalid measurement version")
            if entry["measurement_version"] != current[uid]["version"]:
                raise MeasurementConflict("Measurement version changed; reload")
            orientation = entry["orientation"]
            if type(orientation) is not int or orientation not in (0, 90, 180):
                raise MeasurementInputError("Invalid orientation")
            if orientation == 90:
                allow_90.append(current[uid]["id"])
            elif orientation == 180:
                reverse_180.append(current[uid]["id"])

        try:
            plan_group(
                rows, roll_width_mm, allowance_mm, roll_length_mm,
                allow_90, reverse_180
            )
        except MaterialPlanInputError as error:
            raise MeasurementInputError("Invalid planning settings") from error

        return {
            "roll_width_mm": roll_width_mm,
            "roll_length_mm": roll_length_mm,
            "allowance_mm": allowance_mm,
            "orientation_state": orientation_state,
        }

    @staticmethod
    def _record_history(conn, row, actor_id):
        snapshot = {
            "project_id": row[1],
            "film_name": row[2],
            "mounting_side": row[3],
            "roll_width_mm": row[4],
            "roll_length_mm": row[5],
            "allowance_mm": row[6],
            "orientation_state": row[7],
        }
        conn.execute(
            "INSERT INTO ifc_material_settings_history "
            "(settings_id,version,snapshot,actor_user_id) "
            "VALUES(%s,%s,%s::jsonb,%s)",
            (row[0], row[8], json.dumps(snapshot), actor_id)
        )

    def save(self, token, project_id, film_name, mounting_side,
             roll_width_mm, roll_length_mm, allowance_mm,
             orientation_state, expected_version):
        actor_id, key = self._key(
            token, project_id, film_name, mounting_side, "measurements.write"
        )
        if type(expected_version) is not int or not (
            0 <= expected_version <= 9223372036854775806
        ):
            raise MeasurementInputError("Invalid settings version")

        with self.auth.connect() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(711155434)")
            rows = conn.execute(
                "SELECT " + self.measurements.COLUMNS +
                " FROM ifc_measurements WHERE project_id=%s "
                "AND film_name=%s AND mounting_side=%s ORDER BY id FOR SHARE",
                key
            ).fetchall()
            current = [self.measurements._result(row) for row in rows]
            values = self._validate_settings(
                current, roll_width_mm, roll_length_mm,
                allowance_mm, orientation_state
            )
            previous = conn.execute(
                "SELECT " + self.COLUMNS + " FROM ifc_material_settings "
                "WHERE project_id=%s AND film_name=%s AND mounting_side=%s "
                "FOR UPDATE",
                key
            ).fetchone()
            version = 0 if previous is None else previous[8]
            if expected_version != version:
                raise MeasurementConflict("Settings changed; reload")
            self._key(
                token, project_id, film_name, mounting_side, "measurements.write"
            )
            if previous is not None and (
                previous[4], previous[5], previous[6], previous[7]
            ) == (
                roll_width_mm, roll_length_mm, allowance_mm, orientation_state
            ):
                result = self._result(previous)
                result["changed"] = False
                return result

            parameters = (
                roll_width_mm, roll_length_mm, allowance_mm,
                json.dumps(values["orientation_state"]), actor_id,
            )
            if previous is None:
                saved = conn.execute(
                    "INSERT INTO ifc_material_settings "
                    "(project_id,film_name,mounting_side,roll_width_mm,"
                    "roll_length_mm,allowance_mm,orientation_state,updated_by) "
                    "VALUES(%s,%s,%s,%s,%s,%s,%s::jsonb,%s) RETURNING "
                    + self.COLUMNS,
                    key + parameters
                ).fetchone()
            else:
                saved = conn.execute(
                    "UPDATE ifc_material_settings SET roll_width_mm=%s,"
                    "roll_length_mm=%s,allowance_mm=%s,"
                    "orientation_state=%s::jsonb,updated_by=%s,"
                    "updated_at=clock_timestamp(),version=version+1 "
                    "WHERE id=%s RETURNING " + self.COLUMNS,
                    parameters + (previous[0],)
                ).fetchone()
            self._record_history(conn, saved, actor_id)
            result = self._result(saved)

        result["changed"] = True
        return result
