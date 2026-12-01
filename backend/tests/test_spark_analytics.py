"""Unit tests for the real SparkAnalyticsService class with mocked Spark runtime."""

from unittest.mock import MagicMock, patch

from app.core.config import settings
from app.services.spark_analytics_service import SparkAnalyticsService


def test_build_jdbc_url_and_credentials(monkeypatch):
    """Verify JDBC URL, username, and password extraction from DATABASE_URL."""
    monkeypatch.setattr(settings, "DATABASE_URL", "postgresql://legal_user:s3cr3t@db.host.internal:5432/legaldb")
    svc = SparkAnalyticsService()
    assert svc._build_jdbc_url() == "jdbc:postgresql://db.host.internal:5432/legaldb"
    assert svc._extract_user() == "legal_user"
    assert svc._extract_password() == "s3cr3t"


def test_build_jdbc_url_fallback_on_sqlite(monkeypatch):
    """Verify non-Postgres URLs safely default to standard JDBC placeholder."""
    monkeypatch.setattr(settings, "DATABASE_URL", "sqlite:///local.db")
    svc = SparkAnalyticsService()
    assert svc._build_jdbc_url() == "jdbc:postgresql://localhost:5432/legal"
    assert svc._extract_password() == ""


def test_generate_corpus_summary_and_shutdown():
    """Verify generate_corpus_summary aggregates sub-reports and uses timezone-aware UTC timestamp."""
    svc = SparkAnalyticsService()
    with (
        patch.object(svc, "analyze_risk_distribution", return_value=[{"risk_level": "HIGH", "count": 2}]),
        patch.object(svc, "analyze_clause_frequency", return_value=[{"clause_type": "Indemnification", "occurrence_count": 3}]),
        patch.object(svc, "analyze_risk_trends_by_month", return_value=[{"month_year": "2026-11", "doc_count": 2}]),
        patch.object(svc, "analyze_cross_document_patterns", return_value=[]),
        patch.object(svc, "analyze_user_portfolio_risk", return_value=[]),
    ):
        summary = svc.generate_corpus_summary()

    assert summary["risk_distribution"] == [{"risk_level": "HIGH", "count": 2}]
    assert summary["clause_frequency"][0]["clause_type"] == "Indemnification"
    assert "+00:00" in summary["generated_at"]

    mock_spark = MagicMock()
    svc._spark = mock_spark
    svc.shutdown()
    mock_spark.stop.assert_called_once()
    assert svc._spark is None


def test_spark_methods_return_empty_safely_when_pyspark_unavailable(monkeypatch):
    """Verify analytics methods degrade cleanly when PySpark is absent."""
    import app.services.spark_analytics_service as mod

    monkeypatch.setattr(mod, "PYSPARK_AVAILABLE", False)
    svc = SparkAnalyticsService()
    assert svc.analyze_risk_distribution() == []
    assert svc.analyze_clause_frequency() == []
    assert svc.analyze_risk_trends_by_month() == []
    assert svc.analyze_cross_document_patterns() == []
    assert svc.analyze_user_portfolio_risk() == []
