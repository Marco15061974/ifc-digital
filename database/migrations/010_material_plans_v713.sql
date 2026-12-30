-- IFC Digital V7.13: versioned saved cutting plans.
-- Apply first through the disposable development/test setup.

BEGIN;

CREATE TABLE ifc_material_plan_versions (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id TEXT NOT NULL
        CHECK (length(trim(project_id)) BETWEEN 1 AND 120),
    film_name TEXT NOT NULL
        CHECK (length(trim(film_name)) BETWEEN 1 AND 160),
    mounting_side TEXT NOT NULL
        CHECK (mounting_side IN ('inside', 'outside')),
    version BIGINT NOT NULL CHECK (version > 0),
    variant TEXT NOT NULL
        CHECK (variant IN ('standard', 'optimized')),
    planner_version TEXT NOT NULL
        CHECK (length(trim(planner_version)) BETWEEN 1 AND 80),

    planning_input JSONB NOT NULL
        CHECK (jsonb_typeof(planning_input) = 'object'),
    measurement_versions JSONB NOT NULL
        CHECK (jsonb_typeof(measurement_versions) = 'object'),
    plan_snapshot JSONB NOT NULL
        CHECK (
            jsonb_typeof(plan_snapshot) = 'object'
            AND plan_snapshot ? 'complete'
            AND plan_snapshot ->> 'complete' = 'true'
        ),

    created_by BIGINT NOT NULL REFERENCES ifc_users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),

    UNIQUE (project_id, film_name, mounting_side, version)
);

CREATE TRIGGER ifc_material_plan_versions_immutable
BEFORE UPDATE OR DELETE ON ifc_material_plan_versions
FOR EACH ROW EXECUTE FUNCTION ifc_measurement_history_protect();

COMMIT;
