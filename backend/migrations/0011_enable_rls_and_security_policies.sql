-- 0011_enable_rls_and_security_policies.sql
-- Adds documents.storage_path, revokes overly broad anon grants,
-- and enables Row-Level Security (RLS) owner policies across all Supabase tables.

ALTER TABLE public.documents
ADD COLUMN IF NOT EXISTS storage_path TEXT;

REVOKE ALL ON public.organizations FROM anon;
REVOKE ALL ON public.users FROM anon;
REVOKE ALL ON public.documents FROM anon;
REVOKE ALL ON public.extracted_text FROM anon;
REVOKE ALL ON public.clauses FROM anon;
REVOKE ALL ON public.risk_flags FROM anon;
REVOKE ALL ON public.compliance_checks FROM anon;
REVOKE ALL ON public.legal_references FROM anon;
REVOKE ALL ON public.reports FROM anon;
REVOKE ALL ON public.notifications FROM anon;
REVOKE ALL ON public.audit_logs FROM anon;
REVOKE ALL ON public.automation_runs FROM anon;
REVOKE ALL ON public.clause_reviews FROM anon;
REVOKE ALL ON public.document_chunks FROM anon;
REVOKE ALL ON public.chat_messages FROM anon;
REVOKE ALL ON public.deep_extractions FROM anon;
REVOKE ALL ON public.fact_document_analyses FROM anon;
REVOKE ALL ON public.fact_clause_risks FROM anon;
REVOKE ALL ON public.dim_documents_scd2 FROM anon;
REVOKE ALL ON public.v_document_risk_trends FROM anon;
REVOKE ALL ON public.v_clause_category_distribution FROM anon;
REVOKE ALL ON public.v_user_activity_metrics FROM anon;
REVOKE ALL ON public.v_compliance_violation_cumulative FROM anon;

ALTER TABLE public.organizations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.users ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.extracted_text ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.clauses ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.risk_flags ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.compliance_checks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.legal_references ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.reports ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.notifications ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.audit_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.automation_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.clause_reviews ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.document_chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.chat_messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.deep_extractions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.fact_document_analyses ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.fact_clause_risks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.dim_documents_scd2 ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS users_own_profile ON public.users;
CREATE POLICY users_own_profile ON public.users
    FOR ALL TO authenticated USING (id = auth.uid()) WITH CHECK (id = auth.uid());

DROP POLICY IF EXISTS documents_owner_policy ON public.documents;
CREATE POLICY documents_owner_policy ON public.documents
    FOR ALL TO authenticated USING (user_id = auth.uid()) WITH CHECK (user_id = auth.uid());

DROP POLICY IF EXISTS notifications_owner_policy ON public.notifications;
CREATE POLICY notifications_owner_policy ON public.notifications
    FOR ALL TO authenticated USING (user_id = auth.uid()) WITH CHECK (user_id = auth.uid());
