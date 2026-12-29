"""V7.10 stored measurements and traceable corrections."""
import json
from decimal import Decimal
from psycopg.errors import UniqueViolation

from project_permissions import ProjectPermissionService
from sprint342.auth_service_v68 import AuthenticationServiceV68


class MeasurementInputError(ValueError):
    pass


class MeasurementConflict(ValueError):
    pass


class MeasurementForbidden(PermissionError):
    pass


class MeasurementsV710:
    def __init__(self, authentication_service):
        if not isinstance(authentication_service, AuthenticationServiceV68):
            raise TypeError("V6.8 authentication required")
        self.auth = authentication_service
        self.projects = ProjectPermissionService(self.auth)

    def _actor(self, token, project_id, permission):
        actor = self.auth.authenticate(token)
        if actor is None:
            raise MeasurementForbidden("Invalid session")
        if not isinstance(project_id, str) or not (
            1 <= len(project_id.strip()) <= 120
        ):
            raise MeasurementInputError("Invalid project ID")
        if not self.projects.can_access(
            actor["id"], project_id, permission
        ):
            raise MeasurementForbidden("Project access denied")
        return actor["id"]

    @staticmethod
    def _integer(value, name, maximum):
        if type(value) is not int or not 1 <= value <= maximum:
            raise MeasurementInputError("Invalid " + name)
        return value

    @staticmethod
    def _text(value, name, minimum, maximum):
        if not isinstance(value, str):
            raise MeasurementInputError("Invalid " + name)
        value = value.strip()
        if not minimum <= len(value) <= maximum:
            raise MeasurementInputError("Invalid " + name)
        if any(ord(character) < 32 or ord(character) == 127
               for character in value):
            raise MeasurementInputError("Invalid " + name)
        return value

    @classmethod
    def _values(cls, window_ref, location_label, width_mm, height_mm, quantity):
        return {
            "window_ref": cls._text(window_ref, "window reference", 1, 80),
            "location_label": cls._text(location_label, "location", 0, 240),
            "width_mm": cls._integer(width_mm, "width", 100000),
            "height_mm": cls._integer(height_mm, "height", 100000),
            "quantity": cls._integer(quantity, "quantity", 10000),
        }

    @classmethod
    def _film_values(cls, film_name, mounting_side):
        film_name = cls._text(film_name, "film name", 0, 160)
        if not isinstance(mounting_side, str) or mounting_side not in (
            "unassigned", "inside", "outside"
        ):
            raise MeasurementInputError("Invalid mounting side")
        return {
            "film_name": film_name,
            "mounting_side": mounting_side,
        }

    @staticmethod
    def _result(row):
        keys = (
            "id", "project_id", "window_ref", "location_label",
            "width_mm", "height_mm", "quantity", "version",
            "created_by", "updated_by", "created_at", "updated_at",
            "film_name", "mounting_side",
        )
        result = dict(zip(keys, row))
        result["created_at"] = result["created_at"].isoformat()
        result["updated_at"] = result["updated_at"].isoformat()
        result["area_m2"] = str(
            Decimal(result["width_mm"]) * result["height_mm"]
            * result["quantity"] / Decimal(1000000)
        )
        return result

    COLUMNS = (
        "id,project_id,window_ref,location_label,width_mm,height_mm,"
        "quantity,version,created_by,updated_by,created_at,updated_at,"
        "film_name,mounting_side"
    )

    @staticmethod
    def _history(conn, measurement_id, version, action,
                 before, after, reason, actor_id):
        conn.execute(
            "INSERT INTO ifc_measurement_history "
            "(measurement_id,version,action,before_state,after_state,"
            "reason,actor_user_id) VALUES(%s,%s,%s,%s::jsonb,%s::jsonb,%s,%s)",
            (
                measurement_id, version, action,
                None if before is None else json.dumps(before),
                json.dumps(after), reason, actor_id,
            )
        )

    def create(self, token, project_id, window_ref, location_label,
               width_mm, height_mm, quantity, reason,
               film_name="", mounting_side="unassigned"):
        actor_id = self._actor(token, project_id, "measurements.write")
        values = self._values(
            window_ref, location_label, width_mm, height_mm, quantity
        )
        values.update(self._film_values(film_name, mounting_side))
        reason = self._text(reason, "reason", 3, 500)
        try:
            with self.auth.connect() as conn:
                self._actor(token, project_id, "measurements.write")
                row = conn.execute(
                    "INSERT INTO ifc_measurements "
                    "(project_id,window_ref,location_label,width_mm,"
                    "height_mm,quantity,created_by,updated_by,film_name,mounting_side) "
                    "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING "
                    + self.COLUMNS,
                    (
                        project_id, values["window_ref"],
                        values["location_label"], values["width_mm"],
                        values["height_mm"], values["quantity"],
                        actor_id, actor_id,
                        values["film_name"], values["mounting_side"],
                    )
                ).fetchone()
                self._history(
                    conn, row[0], row[7], "created",
                    None, values, reason, actor_id
                )
                result = self._result(row)
        except UniqueViolation as error:
            raise MeasurementConflict(
                "Window reference already exists in this project"
            ) from error
        result["changed"] = True
        return result

    def correct(self, token, project_id, measurement_id, expected_version,
                window_ref, location_label, width_mm, height_mm,
                quantity, reason, film_name=None, mounting_side=None):
        actor_id = self._actor(token, project_id, "measurements.write")
        self._integer(measurement_id, "measurement ID", 9223372036854775807)
        self._integer(expected_version, "version", 9223372036854775806)
        values = self._values(
            window_ref, location_label, width_mm, height_mm, quantity
        )
        reason = self._text(reason, "reason", 3, 500)
        try:
            with self.auth.connect() as conn:
                row = conn.execute(
                    "SELECT " + self.COLUMNS +
                    " FROM ifc_measurements "
                    "WHERE id=%s AND project_id=%s FOR UPDATE",
                    (measurement_id, project_id)
                ).fetchone()
                self._actor(token, project_id, "measurements.write")
                if row is None:
                    raise MeasurementConflict("Measurement unavailable")
                if row[7] != expected_version:
                    raise MeasurementConflict(
                        "Measurement changed; reload before correcting"
                    )
                before = dict(zip(
                    ("window_ref", "location_label", "width_mm",
                     "height_mm", "quantity"),
                    row[2:7]
                ))
                before.update({
                    "film_name": row[12],
                    "mounting_side": row[13],
                })
                values.update(self._film_values(
                    row[12] if film_name is None else film_name,
                    row[13] if mounting_side is None else mounting_side,
                ))
                if before == values:
                    result = self._result(row)
                    result["changed"] = False
                    return result
                updated = conn.execute(
                    "UPDATE ifc_measurements SET window_ref=%s,"
                    "location_label=%s,width_mm=%s,height_mm=%s,"
                    "quantity=%s,film_name=%s,mounting_side=%s,"
                    "version=version+1,updated_by=%s,"
                    "updated_at=clock_timestamp() "
                    "WHERE id=%s AND project_id=%s RETURNING "
                    + self.COLUMNS,
                    (
                        values["window_ref"], values["location_label"],
                        values["width_mm"], values["height_mm"],
                        values["quantity"], values["film_name"],
                        values["mounting_side"], actor_id,
                        measurement_id, project_id,
                    )
                ).fetchone()
                self._history(
                    conn, updated[0], updated[7], "corrected",
                    before, values, reason, actor_id
                )
                result = self._result(updated)
        except UniqueViolation as error:
            raise MeasurementConflict(
                "Window reference already exists in this project"
            ) from error
        result["changed"] = True
        return result

    def list_measurements(self, token, project_id):
        self._actor(token, project_id, "measurements.read")
        with self.auth.connect() as conn:
            rows = conn.execute(
                "SELECT " + self.COLUMNS +
                " FROM ifc_measurements WHERE project_id=%s ORDER BY id",
                (project_id,)
            ).fetchall()
            self._actor(token, project_id, "measurements.read")
        return [self._result(row) for row in rows]

    def history(self, token, project_id, measurement_id):
        self._actor(token, project_id, "measurements.read")
        self._integer(
            measurement_id, "measurement ID", 9223372036854775807
        )
        with self.auth.connect() as conn:
            exists = conn.execute(
                "SELECT id FROM ifc_measurements "
                "WHERE id=%s AND project_id=%s",
                (measurement_id, project_id)
            ).fetchone()
            if exists is None:
                raise MeasurementConflict("Measurement unavailable")
            rows = conn.execute(
                "SELECT h.version,h.action,h.before_state,h.after_state,"
                "h.reason,h.actor_user_id,h.changed_at "
                "FROM ifc_measurement_history h "
                "JOIN ifc_measurements m ON m.id=h.measurement_id "
                "WHERE m.id=%s AND m.project_id=%s ORDER BY h.version",
                (measurement_id, project_id)
            ).fetchall()
            self._actor(token, project_id, "measurements.read")
        result = []
        for row in rows:
            entry = dict(zip(
                ("version", "action", "before_state", "after_state",
                 "reason", "actor_user_id", "changed_at"),
                row
            ))
            entry["changed_at"] = entry["changed_at"].isoformat()
            result.append(entry)
        return result
