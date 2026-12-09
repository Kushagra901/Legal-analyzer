"use client";

import React, { useCallback, useEffect, useState, use } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { apiClient, type ClauseExplanation } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader, CardTitle, CardContent } from "@/components/ui/card";
import { ClauseHighlight } from "@/components/documents/clause-highlight";
import { Skeleton } from "@/components/ui/skeleton";
import { DocumentChatDrawer } from "@/components/documents/document-chat-drawer";
import { DealTermsMatrix } from "@/components/documents/deal-terms-matrix";
import { RedlineWorkbench } from "@/components/documents/redline-workbench";
import { PlainEnglishPanel, type HighlightSpanSelection } from "@/components/documents/plain-english-panel";
import { OutlineRail } from "@/components/documents/outline-rail";

interface ClauseItem {
  id?: string;
  type: string;
  text: string;
  severity?: string;
  risk_level?: string;
  explanation?: string;
}

interface CitationItem {
  source: string;
  citation: string;
}

interface DocumentDetail {
  document_id: string;
  filename: string;
  status: string;
  error_message?: string;
  uploaded_at?: string;
  original_text?: string;
  extracted_text?: string;
  analysis?: {
    summary?: string | Record<string, unknown>;
    safety_score?: number;
    risk_level?: string;
    clauses?: ClauseItem[];
    citations?: CitationItem[];
    compliance_checks?: Array<{
      rule_set: string;
      violations: string[];
    }>;
    compliance_violations?: string[];
    extracted_text?: string;
    original_text?: string;
    document_overview?: string;
    parties?: string[] | unknown;
    key_dates?: Record<string, unknown>;
    key_terms?: string[] | unknown;
    missing_sections?: string[];
    plain_english_summary?: string;
    recommendations?: string[];
  };
}

export default function DocumentDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const resolvedParams = use(params);
  const docId = resolvedParams.id;
  const router = useRouter();

  const [document, setDocument] = useState<DocumentDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedClauseText, setSelectedClauseText] = useState<string | null>(null);
  const [selectedSpan, setSelectedSpan] = useState<HighlightSpanSelection | null>(null);
  const [explanationsByClause, setExplanationsByClause] = useState<Record<string, ClauseExplanation>>({});
  const [escalated, setEscalated] = useState(false);
  const [escalateError, setEscalateError] = useState<string | null>(null);

  // Deletion state
  const [showDeleteModal, setShowDeleteModal] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<"analysis" | "dealTerms" | "redlines" | "chat">("analysis");

  const refreshExplanations = useCallback(async () => {
    if (typeof apiClient.getDocumentExplanations !== "function") return;
    try {
      const resp = await apiClient.getDocumentExplanations(docId);
      const map: Record<string, ClauseExplanation> = {};
      for (const item of resp.items || []) {
        map[item.clause_id] = item;
      }
      setExplanationsByClause(map);
    } catch {
      // Non-fatal: explanations can still be requested per clause
    }
  }, [docId]);

  useEffect(() => {
    let isMounted = true;
    let pollTimer: NodeJS.Timeout | null = null;

    async function loadDocument(isInitial = false) {
      if (isInitial) {
        setLoading(true);
      }
      try {
        const data = await apiClient.getDocument(docId);
        if (!isMounted) return;
        setDocument(data);
        if (data.status === "escalated" || data.status === "flagged") {
          setEscalated(true);
        }
        if (data.status === "completed") {
          refreshExplanations();
        }

        // If summary or overview is not yet generated, trigger quick-summary for instant overview
        if (!data.analysis?.summary || data.analysis.summary === "Summary generation pending." || data.status === "uploaded" || data.status === "processing") {
          apiClient.getQuickSummary(docId).then((quickData) => {
            if (!isMounted) return;
            if (quickData?.quick_summary) {
              setDocument((prev) => {
                if (!prev) return prev;
                return {
                  ...prev,
                  analysis: {
                    ...prev.analysis,
                    summary: prev.analysis?.summary && prev.analysis.summary !== "Summary generation pending." ? prev.analysis.summary : quickData.quick_summary,
                    document_overview: prev.analysis?.document_overview || quickData.quick_summary
                  }
                };
              });
            }
          }).catch((e) => console.error("Quick summary fetch error:", e));
        }

        // Poll every 2 seconds while document is processing
        if (data.status === "processing" || data.status === "uploaded" || data.status === "pending") {
          pollTimer = setTimeout(() => {
            if (isMounted) {
              loadDocument(false);
            }
          }, 2000);
        }
      } catch (err: unknown) {
        if (!isMounted) return;
        setError(err instanceof Error ? err.message : "Failed to load document analysis.");
      } finally {
        if (isMounted && isInitial) {
          setLoading(false);
        }
      }
    }
    loadDocument(true);

    return () => {
      isMounted = false;
      if (pollTimer) {
        clearTimeout(pollTimer);
      }
    };
  }, [docId, refreshExplanations]);

  const handleEscalate = async () => {
    setEscalateError(null);
    try {
      const res = await apiClient.escalateDocument(docId);
      if (res) {
        setEscalated(true);
        setDocument((prev) => (prev ? { ...prev, status: "escalated" } : prev));
      }
    } catch (e: unknown) {
      console.error("Failed to escalate document:", e);
      setEscalateError(
        e instanceof Error
          ? `${e.message} Retry or contact your workspace administrator.`
          : "Failed to escalate document for human review. Please retry."
      );
    }
  };

  const handleDeleteConfirm = async () => {
    setDeleting(true);
    setDeleteError(null);
    try {
      await apiClient.deleteDocument(docId);
      router.push("/dashboard");
    } catch (err: unknown) {
      console.error("Failed to delete document:", err);
      setDeleteError(err instanceof Error ? err.message : "Failed to delete document. Please try again.");
    } finally {
      setDeleting(false);
    }
  };

  if (loading) {
    return (
      <div className="space-y-6">
        {/* Header Skeleton */}
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-[var(--border-subtle)] pb-4">
          <div className="space-y-2">
            <div className="flex items-center space-x-3">
              <Skeleton className="h-7 w-64" />
              <Skeleton className="h-5 w-20" />
            </div>
            <Skeleton className="h-3 w-80" />
          </div>
          <div className="flex items-center space-x-3">
            <Skeleton className="h-9 w-40" />
            <Skeleton className="h-9 w-36" />
          </div>
        </div>

        {/* Split-Pane Skeleton */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 items-start">
          {/* Left Pane (Pane 1): 10 Skeleton Text Lines */}
          <Card className="h-[750px] flex flex-col">
            <CardHeader className="py-3 px-4 flex flex-row items-center justify-between">
              <Skeleton className="h-4 w-48" />
              <Skeleton className="h-3 w-28" />
            </CardHeader>
            <CardContent className="flex-1 p-4 space-y-4 bg-[var(--bg-page)] border-t border-[var(--border-subtle)] overflow-hidden">
              {[...Array(10)].map((_, i) => (
                <div key={i} className="flex items-center space-x-3">
                  <Skeleton className="h-3 w-6 shrink-0" />
                  <Skeleton className={`h-4 ${i % 3 === 0 ? "w-full" : i % 2 === 0 ? "w-5/6" : "w-3/4"}`} />
                </div>
              ))}
            </CardContent>
          </Card>

          {/* Right Pane (Pane 2): 3 Skeleton Clause Cards */}
          <div className="h-[750px] space-y-6">
            {/* Risk score summary card skeleton */}
            <Card>
              <CardHeader className="py-3 px-4">
                <Skeleton className="h-4 w-44" />
              </CardHeader>
              <CardContent className="p-4 flex items-center justify-between">
                <div className="space-y-2">
                  <Skeleton className="h-3 w-32" />
                  <Skeleton className="h-8 w-24" />
                </div>
                <div className="space-y-2">
                  <Skeleton className="h-3 w-28" />
                  <Skeleton className="h-4 w-48" />
                </div>
              </CardContent>
            </Card>

            {/* Identified Clauses List: 3 clause cards */}
            <Card>
              <CardHeader className="py-3 px-4">
                <Skeleton className="h-4 w-52" />
              </CardHeader>
              <CardContent className="p-4 space-y-4">
                {[1, 2, 3].map((cardIdx) => (
                  <div key={cardIdx} className="space-y-2 border border-[var(--border-subtle)] p-3">
                    <div className="flex items-center justify-between">
                      <Skeleton className="h-4 w-36" />
                      <Skeleton className="h-5 w-16" />
                    </div>
                    <Skeleton className="h-12 w-full" />
                    <Skeleton className="h-3 w-3/4" />
                  </div>
                ))}
              </CardContent>
            </Card>
          </div>
        </div>
      </div>
    );
  }

  if (error || !document) {
    return (
      <div className="p-8 max-w-xl mx-auto space-y-4">
        <div className="p-4 bg-[var(--risk-high-bg)] border border-[var(--risk-high)] text-[var(--risk-high)] text-xs">
          {error || "Document not found."}
        </div>
        <Link href="/dashboard">
          <Button variant="secondary">Back to Dashboard</Button>
        </Link>
      </div>
    );
  }

  const analysis = document.analysis || {};
  const clauses = analysis.clauses || [];
  const citations = analysis.citations || [];
  const compliance =
    analysis.compliance_checks && analysis.compliance_checks.length > 0
      ? analysis.compliance_checks
      : analysis.compliance_violations !== undefined
      ? [
          {
            rule_set: "policy_compliance",
            violations: analysis.compliance_violations,
          },
        ]
      : [];
  const extractedText =
    document.extracted_text ||
    document.original_text ||
    analysis.extracted_text ||
    analysis.original_text ||
    "";
  const isProcessing =
    document.status === "processing" ||
    document.status === "uploaded" ||
    document.status === "pending";
  const riskLevel = (analysis.risk_level?.toLowerCase() || "neutral") as "low" | "medium" | "high" | "neutral";

  const handleSelectSnippet = (snippetText: string) => {
    if (!snippetText) return;
    setSelectedSpan(null);
    setSelectedClauseText(snippetText);

    // Find matching line in extractedText
    const lines = extractedText.split("\n");
    const cleanSnippet = snippetText.trim().toLowerCase();

    // Find index of first matching line
    const matchingIdx = lines.findIndex((line) => {
      const cleanLine = line.trim().toLowerCase();
      if (!cleanLine || cleanLine.length < 4) return false;
      return cleanSnippet.includes(cleanLine) || cleanLine.includes(cleanSnippet.slice(0, 30));
    });

    if (matchingIdx !== -1) {
      const targetElem = typeof window !== "undefined" ? window.document.getElementById(`doc-line-${matchingIdx}`) : null;
      if (targetElem) {
        targetElem.scrollIntoView({ behavior: "smooth", block: "center" });
      }
    }
  };

  const handleHighlightSpan = (span: HighlightSpanSelection | null) => {
    setSelectedSpan(span);
    if (!span) {
      return;
    }
    setSelectedClauseText(span.quote);
    if (!extractedText) {
      return;
    }
    if (span.start !== null && span.end !== null) {
      let cursor = 0;
      const lines = extractedText.split("\n");
      const matchingIdx = lines.findIndex((line) => {
        const lineStart = cursor;
        const lineEnd = lineStart + line.length;
        cursor = lineEnd + 1;
        return span.end! > lineStart && span.start! < lineEnd;
      });
      if (matchingIdx !== -1) {
        const targetElem =
          typeof window !== "undefined" ? window.document.getElementById(`doc-line-${matchingIdx}`) : null;
        targetElem?.scrollIntoView({ behavior: "smooth", block: "center" });
      }
      return;
    }
    handleSelectSnippet(span.quote);
  };

  return (
    <div className="space-y-6">
      {/* Header Bar */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-[var(--border-subtle)] pb-4">
        <div>
          <div className="flex items-center space-x-3">
            <h1 className="font-serif text-2xl font-bold text-[var(--accent-primary)]">
              {document.filename}
            </h1>
            <Badge variant={riskLevel}>{analysis.risk_level || "Neutral"} Risk</Badge>
            {escalated && (
              <Badge variant="high">Flagged for Human Review</Badge>
            )}
          </div>
          <p className="text-xs text-[var(--text-muted)] mt-1">
            Document ID: <span className="font-mono">{document.document_id}</span> | Status: <span className="uppercase font-semibold">{document.status}</span>
          </p>
        </div>

        <div className="flex items-center space-x-3">
          <Button
            variant={escalated ? "secondary" : "outline"}
            onClick={handleEscalate}
            disabled={escalated}
          >
            {escalated ? "Escalated for Partner Review" : "Escalate to Human Review"}
          </Button>
          <Link href={`/reports/${docId}`}>
            <Button variant="primary">Export Memo Report</Button>
          </Link>
          <Button
            variant="outline"
            className="border-[var(--risk-high)] text-[var(--risk-high)] hover:bg-[var(--risk-high-bg)]"
            onClick={() => setShowDeleteModal(true)}
          >
            Delete Document
          </Button>
        </div>
      </div>

      {/* Escalation Error Banner */}
      {escalateError && (
        <div className="p-4 bg-[var(--risk-high-bg)] border border-[var(--risk-high)] text-[var(--risk-high)] text-xs flex items-center justify-between">
          <span>{escalateError}</span>
          <button
            onClick={() => setEscalateError(null)}
            className="font-bold underline cursor-pointer text-xs ml-4"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Failure Alert Banner */}
      {document.status === "failed" && (
        <div className="p-4 bg-[var(--risk-high-bg)] border border-[var(--risk-high)] text-[var(--risk-high)] text-xs">
          {document.error_message || "Document analysis failed. Please retry."}
        </div>
      )}

      {/* Confirmation Dialog Overlay */}
      {showDeleteModal && (
        <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4 no-print">
          <div className="bg-[var(--bg-surface)] border border-[var(--border-subtle)] p-6 max-w-md w-full rounded-none space-y-4">
            <h3 className="font-serif text-lg font-bold text-[var(--risk-high)]">
              Confirm Document Deletion
            </h3>
            <p className="text-xs text-[var(--text-main)] leading-relaxed">
              Permanently delete <strong className="font-semibold">{document.filename}</strong>? This will remove all analysis results, clauses, and audit records.
            </p>

            {deleteError && (
              <div className="p-3 text-xs bg-[var(--risk-high-bg)] border border-[var(--risk-high)] text-[var(--risk-high)]">
                {deleteError}
              </div>
            )}

            <div className="flex items-center justify-end space-x-3 pt-2">
              <Button
                variant="secondary"
                onClick={() => {
                  setShowDeleteModal(false);
                  setDeleteError(null);
                }}
                disabled={deleting}
              >
                Cancel
              </Button>
              <Button
                variant="outline"
                className="border-[var(--risk-high)] text-white bg-[var(--risk-high)] hover:bg-red-700"
                onClick={handleDeleteConfirm}
                disabled={deleting}
              >
                {deleting ? "Deleting..." : "Permanently Delete"}
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Tabs Navigation */}
      <div className="flex border-b border-[#e0dfdb] mb-6">
        <button
          onClick={() => setActiveTab("analysis")}
          className={`px-4 py-2 text-sm transition-colors ${
            activeTab === "analysis"
              ? "border-b-2 border-[#0d1b2a] font-bold text-[#0d1b2a]"
              : "text-[#8a8985] hover:text-[#0d1b2a]"
          }`}
        >
          Review &amp; Q&amp;A (3-Pane)
        </button>
        <button
          onClick={() => setActiveTab("dealTerms")}
          className={`px-4 py-2 text-sm transition-colors ${
            activeTab === "dealTerms"
              ? "border-b-2 border-[#0d1b2a] font-bold text-[#0d1b2a]"
              : "text-[#8a8985] hover:text-[#0d1b2a]"
          }`}
        >
          Deal Terms
        </button>
        <button
          onClick={() => setActiveTab("redlines")}
          className={`px-4 py-2 text-sm transition-colors ${
            activeTab === "redlines"
              ? "border-b-2 border-[#0d1b2a] font-bold text-[#0d1b2a]"
              : "text-[#8a8985] hover:text-[#0d1b2a]"
          }`}
        >
          Redlines
        </button>
        <button
          onClick={() => setActiveTab("chat")}
          className={`px-4 py-2 text-sm transition-colors ${
            activeTab === "chat"
              ? "border-b-2 border-[#0d1b2a] font-bold text-[#0d1b2a]"
              : "text-[#8a8985] hover:text-[#0d1b2a]"
          }`}
        >
          Full Chat
        </button>
      </div>

      {activeTab === "analysis" && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 items-start">
          {/* Left Pane (Pane 1): Document Viewer / Original Text */}
          <Card className="h-[750px] flex flex-col" data-testid="pane-1-extracted-document">
            <CardHeader className="py-3 px-4 flex flex-row items-center justify-between">
              <CardTitle className="text-sm font-semibold">
                Pane 1: Extracted Document Text
              </CardTitle>
              <span className="text-[10px] text-[var(--text-muted)] uppercase tracking-wider font-mono">
                {isProcessing && !extractedText ? "Processing OCR..." : "OCR Parsing Verified"}
              </span>
            </CardHeader>
            <CardContent className="flex-1 p-4 overflow-y-auto font-mono text-xs leading-relaxed bg-[var(--bg-page)] space-y-2 border-t border-[var(--border-subtle)]">
              {isProcessing && !extractedText ? (
                <div className="py-12 space-y-4 text-center">
                  <p className="text-xs text-[var(--text-muted)] animate-pulse">
                    Extracting document text via OCR pipeline...
                  </p>
                  <div className="space-y-2 max-w-md mx-auto px-4">
                    <Skeleton className="h-3 w-full" />
                    <Skeleton className="h-3 w-5/6 mx-auto" />
                    <Skeleton className="h-3 w-4/6 mx-auto" />
                    <Skeleton className="h-3 w-3/4 mx-auto" />
                  </div>
                </div>
              ) : extractedText ? (
                (() => {
                  let offsetCursor = 0;
                  return extractedText.split("\n").map((line, idx) => {
                    const lineStart = offsetCursor;
                    const lineEnd = lineStart + line.length;
                    offsetCursor = lineEnd + 1;

                    const hasExactRange =
                      selectedSpan !== null &&
                      selectedSpan.start !== null &&
                      selectedSpan.end !== null &&
                      selectedSpan.end > lineStart &&
                      selectedSpan.start < lineEnd;

                    const cleanLine = line.trim().toLowerCase();
                    const cleanSelected = (selectedClauseText || "").trim().toLowerCase();
                    const isSelected =
                      hasExactRange ||
                      Boolean(
                        !selectedSpan?.start &&
                          cleanSelected &&
                          cleanLine.length > 0 &&
                          (cleanLine.includes(cleanSelected.slice(0, 30)) || cleanSelected.includes(cleanLine))
                      );

                    let renderedLine: React.ReactNode = line;
                    if (hasExactRange && selectedSpan?.start !== null && selectedSpan?.end !== null) {
                      const localStart = Math.max(0, selectedSpan.start - lineStart);
                      const localEnd = Math.min(line.length, selectedSpan.end - lineStart);
                      renderedLine = (
                        <>
                          {line.slice(0, localStart)}
                          <mark
                            data-testid="pane-1-span-highlight"
                            className="bg-[var(--highlight-clause)] text-[var(--text-main)] px-0.5 font-semibold"
                          >
                            {line.slice(localStart, localEnd)}
                          </mark>
                          {line.slice(localEnd)}
                        </>
                      );
                    }

                    return (
                      <div
                        key={idx}
                        id={`doc-line-${idx}`}
                        className={`flex items-start space-x-3 p-1 rounded-none transition-colors duration-150 ${
                          isSelected
                            ? "bg-[var(--highlight-clause)]/60 text-[var(--text-main)] border-l-2 border-[var(--accent-primary)] font-semibold"
                            : "hover:bg-[var(--bg-surface)] text-[var(--text-main)]"
                        }`}
                      >
                        <span className="text-[10px] text-[var(--text-muted)] select-none w-8 text-right shrink-0">
                          {idx + 1}
                        </span>
                        <span className="flex-1 whitespace-pre-wrap select-text">
                          {renderedLine}
                        </span>
                      </div>
                    );
                  });
                })()
              ) : (
                <div className="py-12 text-center text-xs text-[var(--text-muted)]">
                  Extracted contract text unavailable.
                </div>
              )}
            </CardContent>
          </Card>

          {/* Middle Pane (Pane 2): Identified Clauses & Risk Analysis */}
          <div className="h-[750px] overflow-y-auto space-y-6 pr-1">
            {/* Safety Score Card */}
            <Card>
              <CardHeader className="py-3 px-4">
                <CardTitle className="text-sm font-semibold">
                  Contract Risk Score Summary
                </CardTitle>
              </CardHeader>
              <CardContent className="p-4 flex items-center justify-between">
                <div>
                  <p className="text-xs text-[var(--text-muted)]">Calculated Safety Metric</p>
                  <p className="font-serif text-3xl font-bold text-[var(--accent-primary)] mt-1">
                    {analysis.safety_score !== undefined ? `${analysis.safety_score} / 100` : "N/A"}
                  </p>
                </div>
                <div className="text-right max-w-xs">
                  <p className="text-xs text-[var(--text-muted)] font-semibold uppercase tracking-wider">Executive Overview</p>
                  <p className="text-xs text-[var(--text-main)] mt-1 leading-snug">
                    {typeof analysis.summary === "object" && analysis.summary !== null
                      ? (String((analysis.summary as Record<string, unknown>).risk_posture || "Summary generation pending."))
                      : (analysis.summary || "Summary generation pending.")}
                  </p>
                </div>
              </CardContent>
            </Card>

            {/* Guided Reading Outline & Batch Simplification */}
            {!isProcessing && (
              <OutlineRail
                documentId={docId}
                onSelectClause={(clauseId) => {
                  const target =
                    typeof window !== "undefined" ? window.document.getElementById(`clause-${clauseId}`) : null;
                  target?.scrollIntoView({ behavior: "smooth", block: "center" });
                }}
                onBatchCompleted={refreshExplanations}
              />
            )}

            {/* Identified Clauses List */}
            <Card>
              <CardHeader className="py-3 px-4">
                <CardTitle className="text-sm font-semibold">
                  Identified Clauses &amp; Risk Flags ({clauses.length})
                </CardTitle>
              </CardHeader>
              <CardContent className="p-4 space-y-4">
                {clauses.length === 0 ? (
                  <p className="text-xs text-[var(--text-muted)]">No distinct clauses parsed yet.</p>
                ) : (
                  clauses.map((c, i) => {
                    const rawLevel = (c.severity || c.risk_level || "low").toLowerCase();
                    const level = (
                      rawLevel === "high" || rawLevel === "medium" || rawLevel === "low"
                        ? rawLevel
                        : "low"
                    ) as "low" | "medium" | "high";
                    return (
                      <div
                        key={c.id || i}
                        id={c.id ? `clause-${c.id}` : undefined}
                        onClick={() => handleSelectSnippet(c.text)}
                        className="cursor-pointer"
                      >
                        <ClauseHighlight
                          title={c.type}
                          riskLevel={level}
                          text={c.text}
                        />
                        {c.explanation && (
                          <p className="text-[11px] text-[var(--text-muted)] mt-1.5 px-2 border-l-2 border-[var(--border-dark)]">
                            <strong>Risk Rationale:</strong> {c.explanation}
                          </p>
                        )}
                        <PlainEnglishPanel
                          documentId={docId}
                          clauseId={c.id}
                          clauseText={c.text}
                          initialExplanation={c.id ? explanationsByClause[c.id] || null : null}
                          onHighlightSpan={handleHighlightSpan}
                          onExplanationLoaded={(exp) =>
                            setExplanationsByClause((prev) => ({
                              ...prev,
                              [exp.clause_id]: exp,
                            }))
                          }
                        />
                      </div>
                    );
                  })
                )}
              </CardContent>
            </Card>

            {/* Standard Compliance Audit Results */}
            {compliance.length > 0 && (
              <Card>
                <CardHeader className="py-3 px-4">
                  <CardTitle className="text-sm font-semibold">
                    Standard NDA Compliance Audit
                  </CardTitle>
                </CardHeader>
                <CardContent className="p-4 space-y-2">
                  {compliance.map((item, i) => (
                    <div key={i} className="space-y-1">
                      <p className="text-xs font-semibold uppercase text-[var(--text-muted)]">
                        Rule Set: {item.rule_set}
                      </p>
                      {item.violations.length === 0 ? (
                        <p className="text-xs text-[var(--risk-low)] font-semibold">
                          COMPLIANT: Aligns with standard review criteria.
                        </p>
                      ) : (
                        item.violations.map((v, vIdx) => (
                          <div
                            key={vIdx}
                            className="p-2 text-xs bg-[var(--risk-high-bg)] border border-[var(--risk-high)] text-[var(--risk-high)]"
                          >
                            VIOLATION: {v}
                          </div>
                        ))
                      )}
                    </div>
                  ))}
                </CardContent>
              </Card>
            )}

            {/* Precedent Citations */}
            {citations.length > 0 && (
              <Card>
                <CardHeader className="py-3 px-4">
                  <CardTitle className="text-sm font-semibold">
                    Legal Citations &amp; Precedents
                  </CardTitle>
                </CardHeader>
                <CardContent className="p-4 space-y-3">
                  {citations.map((cite, idx) => (
                    <div key={idx} className="border-b border-[var(--border-subtle)] pb-2 last:border-0">
                      <p className="text-xs font-bold text-[var(--accent-primary)]">{cite.source}</p>
                      <p className="text-xs text-[var(--text-muted)] mt-0.5">{cite.citation}</p>
                    </div>
                  ))}
                </CardContent>
              </Card>
            )}
          </div>

          {/* Right Pane (Pane 3): Document Q&A Assistant / Chat Panel */}
          <div className="h-[750px]">
            <DocumentChatDrawer
              documentId={docId}
              onSelectSnippet={handleSelectSnippet}
              activeSnippet={selectedClauseText}
            />
          </div>
        </div>
      )}

      {activeTab === "dealTerms" && (
        <DealTermsMatrix documentId={docId} />
      )}

      {activeTab === "redlines" && (
        <RedlineWorkbench documentId={docId} />
      )}

      {activeTab === "chat" && (
        <div className="h-[750px]">
          <DocumentChatDrawer
            documentId={docId}
            onSelectSnippet={handleSelectSnippet}
            activeSnippet={selectedClauseText}
          />
        </div>
      )}
    </div>
  );
}
