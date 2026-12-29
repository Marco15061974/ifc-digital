-- IFC Digital V7.10.8: film and installation side per measurement.
-- Apply only through the selected development/test setup.

BEGIN;

ALTER TABLE ifc_measurements
ADD COLUMN film_name TEXT NOT NULL DEFAULT ''
    CHECK (
        film_name = trim(film_name)
        AND length(film_name) <= 160
        AND film_name !~ '[[:cntrl:]]'
    ),
ADD COLUMN mounting_side TEXT NOT NULL DEFAULT 'unassigned'
    CHECK (mounting_side IN ('unassigned', 'inside', 'outside'));

COMMIT;
