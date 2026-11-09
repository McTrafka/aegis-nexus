BEGIN;

DO $$
BEGIN
    IF to_regclass('public.schema_migrations') IS NULL THEN
        RAISE EXCEPTION 'schema_migrations table is missing';
    END IF;
    IF to_regclass('public.ml_dataset') IS NULL
       OR to_regclass('public.ml_model_version') IS NULL
       OR to_regclass('public.ml_prediction') IS NULL THEN
        RAISE EXCEPTION 'V11 ML schema is incomplete';
    END IF;
    IF to_regclass('public.risk_register_entry') IS NULL
       OR to_regclass('public.risk_assessment') IS NULL
       OR to_regclass('public.risk_response_action') IS NULL THEN
        RAISE EXCEPTION 'V13 risk and response schema is incomplete';
    END IF;
END
$$;

INSERT INTO schema_migrations (version, description)
VALUES
    ('0002-ml-foundation', 'V11 local synthetic-only ML foundation'),
    ('0003-risk-response', 'V13 risk register, assessments and response workflow'),
    ('0004', 'Migration registry repair and forward-only numbering baseline')
ON CONFLICT (version) DO NOTHING;

COMMIT;
