-- V14.6a (continued): continuous (regression) targets for feature mappings.
-- Forward-only; 0009 is not modified. Adds target_kind 'continuous' (numeric target,
-- e.g. a score) next to 'binary'. A continuous target has no positive label.
-- External training stays disabled.
BEGIN;

ALTER TABLE ml_feature_mapping
    DROP CONSTRAINT ml_feature_mapping_target_kind_check,
    DROP CONSTRAINT ml_feature_mapping_positive_label_check,
    ALTER COLUMN positive_label DROP NOT NULL,
    ADD CONSTRAINT ml_feature_mapping_target_kind_check
        CHECK (target_kind IN ('binary', 'continuous')),
    ADD CONSTRAINT ml_feature_mapping_target_label_check
        CHECK ((target_kind = 'binary' AND positive_label IN ('1', 'true'))
            OR (target_kind = 'continuous' AND positive_label IS NULL));

-- Same policy as 0009 plus the target kind and its profiled type.
CREATE OR REPLACE FUNCTION ml_feature_mapping_violations(
    p_version_id uuid, p_document jsonb, p_target_column text
) RETURNS TABLE (code text)
LANGUAGE plpgsql STABLE AS $$
DECLARE
    v_target text;
    v_target_type text;
    v_kind text := p_document->'target'->>'kind';
BEGIN
    SELECT CASE WHEN d.target_column IS NULL THEN NULL
                ELSE (SELECT c.normalized_name FROM ml_dataset_column c
                       WHERE c.dataset_version_id = d.id
                         AND d.target_column IN (c.source_name, c.normalized_name)
                       ORDER BY (c.normalized_name = d.target_column) DESC LIMIT 1)
           END
      INTO v_target
      FROM ml_external_dataset_version d WHERE d.id = p_version_id;
    SELECT c.inferred_type::text INTO v_target_type
      FROM ml_dataset_column c
     WHERE c.dataset_version_id = p_version_id AND c.normalized_name = v_target;

    RETURN QUERY
    WITH entries AS (
        SELECT e->>'column' AS col, e->>'role' AS role
          FROM jsonb_array_elements(p_document->'columns') e
    ),
    profiled AS (
        SELECT normalized_name FROM ml_dataset_column WHERE dataset_version_id = p_version_id
    ),
    classes AS (
        SELECT e.col, e.role, ml_column_training_class(p_version_id, e.col) AS class
          FROM entries e WHERE e.col IN (SELECT normalized_name FROM profiled)
    )
    SELECT 'mapping.column_unknown' WHERE EXISTS (
        SELECT 1 FROM entries WHERE col IS NULL OR col NOT IN (SELECT normalized_name FROM profiled))
    UNION ALL
    SELECT 'mapping.column_duplicate' WHERE EXISTS (
        SELECT 1 FROM entries GROUP BY col HAVING count(*) > 1)
    UNION ALL
    SELECT 'mapping.column_missing' WHERE EXISTS (
        SELECT 1 FROM profiled WHERE normalized_name NOT IN (SELECT col FROM entries WHERE col IS NOT NULL))
    UNION ALL
    SELECT 'mapping.role_invalid' WHERE EXISTS (
        SELECT 1 FROM entries
         WHERE role IS NULL OR role NOT IN ('feature', 'target', 'identifier', 'group', 'time', 'ignore'))
    UNION ALL
    SELECT 'mapping.target_count' WHERE (SELECT count(*) FROM entries WHERE role = 'target') <> 1
    UNION ALL
    SELECT 'mapping.feature_count' WHERE (SELECT count(*) FROM entries WHERE role = 'feature') NOT BETWEEN 1 AND 32
    UNION ALL
    SELECT 'mapping.group_count' WHERE (SELECT count(*) FROM entries WHERE role = 'group') > 1
    UNION ALL
    SELECT 'mapping.time_count' WHERE (SELECT count(*) FROM entries WHERE role = 'time') > 1
    UNION ALL
    SELECT 'mapping.target_mismatch' WHERE v_target IS NULL OR p_target_column IS DISTINCT FROM v_target
        OR EXISTS (SELECT 1 FROM entries WHERE role = 'target' AND col IS DISTINCT FROM v_target)
    UNION ALL
    SELECT 'mapping.target_kind_invalid' WHERE v_kind IS NULL OR v_kind NOT IN ('binary', 'continuous')
    UNION ALL
    SELECT 'mapping.target_type_incompatible' WHERE v_target_type IS NOT NULL AND (
        (v_kind = 'continuous' AND v_target_type NOT IN ('integer', 'number'))
        OR (v_kind = 'binary' AND v_target_type NOT IN ('integer', 'boolean', 'string')))
    UNION ALL
    SELECT 'mapping.sensitive_column_role' WHERE EXISTS (
        SELECT 1 FROM classes
         WHERE (class = 'secret' AND role <> 'ignore')
            OR (class = 'restricted' AND role NOT IN ('ignore', 'identifier', 'group'))
            OR (class IN ('personal', 'leakage') AND role NOT IN ('ignore', 'identifier', 'group'))
            OR (role = 'target' AND class <> 'none'));
END;
$$;

GRANT EXECUTE ON FUNCTION ml_feature_mapping_violations(uuid, jsonb, text) TO aegis_app;

INSERT INTO schema_migrations (version, description)
VALUES ('0010', 'V14.6a continuous mapping targets')
ON CONFLICT (version) DO NOTHING;

COMMIT;
