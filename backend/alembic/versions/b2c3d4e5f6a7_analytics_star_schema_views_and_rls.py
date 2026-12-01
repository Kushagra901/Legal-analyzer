"""analytics_star_schema_views_and_rls

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-01 13:25:00.000000

Adds documents.storage_path, analytics star schema tables/views,
and Supabase Row-Level Security (RLS) tenant isolation policies.
"""

from collections.abc import Sequence

import sqlalchemy as sa

import app.models.database_models
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b2c3d4e5f6a7"
down_revision: str | Sequence[str] | None = "a1b2c3d4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add storage_path, analytics warehouse tables/views, and RLS policies."""
    conn = op.get_bind()
    dialect_name = conn.dialect.name
    inspector = sa.inspect(conn)

    # 1. Add documents.storage_path column
    doc_cols = {c["name"] for c in inspector.get_columns("documents")}
    if "storage_path" not in doc_cols:
        if dialect_name == "postgresql":
            conn.execute(sa.text("ALTER TABLE documents ADD COLUMN IF NOT EXISTS storage_path TEXT;"))
        else:
            op.add_column("documents", sa.Column("storage_path", sa.Text(), nullable=True))

    # 2. Ensure analytics star-schema tables exist on fresh DBs
    existing_tables = set(inspector.get_table_names())

    if "dim_document_types" not in existing_tables:
        op.create_table(
            "dim_document_types",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("type_name", sa.String(length=100), nullable=False, unique=True),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=True),
        )

    if "dim_clause_categories" not in existing_tables:
        op.create_table(
            "dim_clause_categories",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("category_name", sa.String(length=255), nullable=False, unique=True),
            sa.Column("description", sa.Text(), nullable=True),
        )

    if "dim_risk_levels" not in existing_tables:
        op.create_table(
            "dim_risk_levels",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("level_name", sa.String(length=50), nullable=False, unique=True),
            sa.Column("severity_order", sa.Integer(), nullable=False),
            sa.Column("color_code", sa.String(length=7), nullable=False),
        )

    if "dim_dates" not in existing_tables:
        op.create_table(
            "dim_dates",
            sa.Column("date_key", sa.Date(), primary_key=True),
            sa.Column("year", sa.Integer(), nullable=False),
            sa.Column("quarter", sa.Integer(), nullable=False),
            sa.Column("month", sa.Integer(), nullable=False),
            sa.Column("day", sa.Integer(), nullable=False),
            sa.Column("day_of_week", sa.Integer(), nullable=False),
            sa.Column("week_of_year", sa.Integer(), nullable=False),
            sa.Column("is_weekend", sa.Boolean(), nullable=False),
        )

    if "fact_document_analyses" not in existing_tables:
        op.create_table(
            "fact_document_analyses",
            sa.Column("id", app.models.database_models.GUID(), primary_key=True),
            sa.Column("document_id", app.models.database_models.GUID(), sa.ForeignKey("documents.id", ondelete="CASCADE")),
            sa.Column("user_id", app.models.database_models.GUID(), sa.ForeignKey("users.id", ondelete="CASCADE")),
            sa.Column("org_id", app.models.database_models.GUID(), sa.ForeignKey("organizations.id", ondelete="CASCADE")),
            sa.Column("document_type_id", sa.Integer(), sa.ForeignKey("dim_document_types.id")),
            sa.Column("analysis_date", sa.Date(), sa.ForeignKey("dim_dates.date_key")),
            sa.Column("risk_level_id", sa.Integer(), sa.ForeignKey("dim_risk_levels.id")),
            sa.Column("safety_score", sa.Integer(), nullable=True),
            sa.Column("clause_count", sa.Integer(), server_default="0"),
            sa.Column("high_risk_clause_count", sa.Integer(), server_default="0"),
            sa.Column("medium_risk_clause_count", sa.Integer(), server_default="0"),
            sa.Column("low_risk_clause_count", sa.Integer(), server_default="0"),
            sa.Column("compliance_violation_count", sa.Integer(), server_default="0"),
            sa.Column("processing_duration_seconds", sa.Float(), nullable=True),
            sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        )

    if "fact_clause_risks" not in existing_tables:
        op.create_table(
            "fact_clause_risks",
            sa.Column("id", app.models.database_models.GUID(), primary_key=True),
            sa.Column("clause_id", app.models.database_models.GUID(), sa.ForeignKey("clauses.id", ondelete="CASCADE")),
            sa.Column("document_id", app.models.database_models.GUID(), sa.ForeignKey("documents.id", ondelete="CASCADE")),
            sa.Column("category_id", sa.Integer(), sa.ForeignKey("dim_clause_categories.id")),
            sa.Column("risk_level_id", sa.Integer(), sa.ForeignKey("dim_risk_levels.id")),
            sa.Column("confidence_score", sa.Float(), nullable=True),
            sa.Column("analysis_date", sa.Date(), sa.ForeignKey("dim_dates.date_key")),
            sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        )

    if "dim_documents_scd2" not in existing_tables:
        op.create_table(
            "dim_documents_scd2",
            sa.Column("surrogate_key", app.models.database_models.GUID(), primary_key=True),
            sa.Column("document_id", app.models.database_models.GUID(), sa.ForeignKey("documents.id", ondelete="CASCADE")),
            sa.Column("filename", sa.String(length=255), nullable=True),
            sa.Column("status", sa.String(length=50), nullable=True),
            sa.Column("safety_score", sa.Integer(), nullable=True),
            sa.Column("risk_level", sa.String(length=50), nullable=True),
            sa.Column("effective_from", sa.DateTime(), server_default=sa.func.now(), nullable=False),
            sa.Column("effective_to", sa.DateTime(), nullable=True),
            sa.Column("is_current", sa.Boolean(), server_default=sa.text("true")),
        )

    if dialect_name != "postgresql":
        return

    # 3. Seed dimension tables, create analytics views, and harden RLS on PostgreSQL
    conn.execute(sa.text("""
        INSERT INTO dim_document_types (type_name, description) VALUES
        ('NDA', 'Non-Disclosure Agreement'),
        ('Employment Agreement', 'Employment Agreement'),
        ('Lease Agreement', 'Lease Agreement'),
        ('Franchise Agreement', 'Franchise Agreement'),
        ('SaaS Agreement', 'Software as a Service Agreement'),
        ('Commercial Agreement', 'Commercial Agreement'),
        ('Services Agreement', 'Services Agreement'),
        ('Unknown', 'Unknown Document Type')
        ON CONFLICT (type_name) DO NOTHING;

        INSERT INTO dim_clause_categories (category_name, description) VALUES
        ('Confidentiality & IP', 'Confidentiality and Intellectual Property'),
        ('Liability & Risk', 'Liability and Risk Allocation'),
        ('Dispute Resolution & Jurisdiction', 'Dispute Resolution and Jurisdiction'),
        ('Term & Termination', 'Term and Termination'),
        ('Restrictive Covenants', 'Restrictive Covenants'),
        ('Commercial Terms', 'Commercial Terms'),
        ('General & Boilerplate', 'General and Boilerplate Clauses')
        ON CONFLICT (category_name) DO NOTHING;

        INSERT INTO dim_risk_levels (level_name, severity_order, color_code) VALUES
        ('LOW', 1, '#22C55E'),
        ('MEDIUM', 2, '#F59E0B'),
        ('HIGH', 3, '#EF4444')
        ON CONFLICT (level_name) DO NOTHING;

        INSERT INTO dim_dates (date_key, year, quarter, month, day, day_of_week, week_of_year, is_weekend)
        SELECT
            datum::DATE AS date_key,
            EXTRACT(YEAR FROM datum)::INT,
            EXTRACT(QUARTER FROM datum)::INT,
            EXTRACT(MONTH FROM datum)::INT,
            EXTRACT(DAY FROM datum)::INT,
            EXTRACT(ISODOW FROM datum)::INT,
            EXTRACT(WEEK FROM datum)::INT,
            CASE WHEN EXTRACT(ISODOW FROM datum) IN (6, 7) THEN true ELSE false END
        FROM generate_series('2024-01-01'::DATE, '2028-12-31'::DATE, '1 day'::interval) AS datum
        ON CONFLICT (date_key) DO NOTHING;
    """))

    conn.execute(sa.text("""
        CREATE OR REPLACE VIEW v_document_risk_trends AS
        SELECT
            id AS document_id,
            user_id,
            uploaded_at,
            safety_score,
            risk_level,
            ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY uploaded_at) AS upload_sequence,
            AVG(safety_score) OVER (PARTITION BY user_id ORDER BY uploaded_at ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) AS rolling_avg_3,
            LAG(safety_score) OVER (PARTITION BY user_id ORDER BY uploaded_at) AS prev_score,
            safety_score - LAG(safety_score) OVER (PARTITION BY user_id ORDER BY uploaded_at) AS score_change,
            RANK() OVER (PARTITION BY risk_level ORDER BY safety_score ASC) AS risk_rank
        FROM documents;

        CREATE OR REPLACE VIEW v_clause_category_distribution AS
        WITH ClauseCounts AS (
            SELECT category, COUNT(*) AS category_count
            FROM clauses
            GROUP BY category
        )
        SELECT
            category,
            category_count AS category_total,
            SUM(category_count) OVER () AS grand_total,
            ROUND(category_count::NUMERIC / NULLIF(SUM(category_count) OVER (), 0)::NUMERIC * 100, 2) AS category_pct,
            DENSE_RANK() OVER (ORDER BY category_count DESC) AS popularity_rank
        FROM ClauseCounts;

        CREATE OR REPLACE VIEW v_user_activity_metrics AS
        WITH user_agg AS (
            SELECT user_id, COUNT(id) AS total_documents,
                   SUM(CASE WHEN risk_level = 'HIGH' THEN 1 ELSE 0 END) AS high_risk_count
            FROM documents
            GROUP BY user_id
        ),
        latest_docs AS (
            SELECT DISTINCT ON (user_id) user_id, filename AS latest_document
            FROM documents
            ORDER BY user_id, uploaded_at DESC
        )
        SELECT
            u.user_id,
            u.total_documents,
            u.high_risk_count,
            l.latest_document,
            NTILE(4) OVER (ORDER BY u.total_documents) AS activity_quartile
        FROM user_agg u
        LEFT JOIN latest_docs l ON u.user_id = l.user_id;

        CREATE OR REPLACE VIEW v_compliance_violation_cumulative AS
        WITH DailyViolations AS (
            SELECT analysis_date, SUM(compliance_violation_count) AS violation_count
            FROM fact_document_analyses
            GROUP BY analysis_date
        )
        SELECT
            analysis_date,
            violation_count,
            SUM(violation_count) OVER (ORDER BY analysis_date ROWS UNBOUNDED PRECEDING) AS cumulative_violations,
            PERCENT_RANK() OVER (ORDER BY violation_count) AS violation_percentile
        FROM DailyViolations;
    """))

    # 4. Enforce RLS and remove broad anon grants when auth schema (Supabase) exists
    has_auth = conn.execute(sa.text("SELECT 1 FROM pg_namespace WHERE nspname = 'auth'")).scalar()
    tables_to_protect = [
        "organizations",
        "users",
        "documents",
        "extracted_text",
        "clauses",
        "risk_flags",
        "compliance_checks",
        "legal_references",
        "reports",
        "notifications",
        "audit_logs",
        "automation_runs",
        "clause_reviews",
        "document_chunks",
        "chat_messages",
        "deep_extractions",
        "fact_document_analyses",
        "fact_clause_risks",
        "dim_documents_scd2",
    ]
    for tbl in tables_to_protect:
        conn.execute(sa.text(f"ALTER TABLE public.{tbl} ENABLE ROW LEVEL SECURITY;"))

    has_anon = conn.execute(sa.text("SELECT 1 FROM pg_roles WHERE rolname = 'anon'")).scalar()
    if has_anon:
        for tbl in tables_to_protect + [
            "v_document_risk_trends",
            "v_clause_category_distribution",
            "v_user_activity_metrics",
            "v_compliance_violation_cumulative",
        ]:
            conn.execute(sa.text(f"REVOKE ALL ON public.{tbl} FROM anon;"))

    if has_auth:
        conn.execute(sa.text("""
            DROP POLICY IF EXISTS users_own_profile ON public.users;
            CREATE POLICY users_own_profile ON public.users
                FOR ALL TO authenticated USING (id = auth.uid()) WITH CHECK (id = auth.uid());

            DROP POLICY IF EXISTS documents_owner_policy ON public.documents;
            CREATE POLICY documents_owner_policy ON public.documents
                FOR ALL TO authenticated USING (user_id = auth.uid()) WITH CHECK (user_id = auth.uid());

            DROP POLICY IF EXISTS notifications_owner_policy ON public.notifications;
            CREATE POLICY notifications_owner_policy ON public.notifications
                FOR ALL TO authenticated USING (user_id = auth.uid()) WITH CHECK (user_id = auth.uid());
        """))

        doc_child_tables = [
            "extracted_text",
            "clauses",
            "compliance_checks",
            "legal_references",
            "reports",
            "audit_logs",
            "automation_runs",
            "clause_reviews",
            "document_chunks",
            "chat_messages",
            "deep_extractions",
            "fact_document_analyses",
            "fact_clause_risks",
            "dim_documents_scd2",
        ]
        for child_tbl in doc_child_tables:
            conn.execute(sa.text(f"""
                DROP POLICY IF EXISTS {child_tbl}_doc_owner ON public.{child_tbl};
                CREATE POLICY {child_tbl}_doc_owner ON public.{child_tbl}
                    FOR ALL TO authenticated
                    USING (EXISTS (SELECT 1 FROM public.documents d WHERE d.id = {child_tbl}.document_id AND d.user_id = auth.uid()))
                    WITH CHECK (EXISTS (SELECT 1 FROM public.documents d WHERE d.id = {child_tbl}.document_id AND d.user_id = auth.uid()));
            """))

        conn.execute(sa.text("""
            DROP POLICY IF EXISTS risk_flags_doc_owner ON public.risk_flags;
            CREATE POLICY risk_flags_doc_owner ON public.risk_flags
                FOR ALL TO authenticated
                USING (
                    EXISTS (
                        SELECT 1 FROM public.clauses c
                        JOIN public.documents d ON d.id = c.document_id
                        WHERE c.id = risk_flags.clause_id AND d.user_id = auth.uid()
                    )
                );
        """))


def downgrade() -> None:
    """Revert storage_path and analytics tables."""
    conn = op.get_bind()
    if conn.dialect.name == "postgresql":
        for view_name in (
            "v_compliance_violation_cumulative",
            "v_user_activity_metrics",
            "v_clause_category_distribution",
            "v_document_risk_trends",
        ):
            conn.execute(sa.text(f"DROP VIEW IF EXISTS {view_name};"))
    op.drop_column("documents", "storage_path")
