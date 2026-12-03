"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  apiClient,
  type DocumentOutlineResponse,
  type SimplifyStatusResponse,
} from "@/lib/api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";

export interface OutlineRailProps {
  documentId: string;
  onSelectClause?: (clauseId: string) => void;
  onBatchCompleted?: () => void;
}

export const OutlineRail = ({
  documentId,
  onSelectClause,
  onBatchCompleted,
}: OutlineRailProps) => {
  const [outline, setOutline] = useState<DocumentOutlineResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [collapsed, setCollapsed] = useState(false);
  const [batchStatus, setBatchStatus] = useState<SimplifyStatusResponse | null>(null);
  const [simplifying, setSimplifying] = useState(false);

  const loadOutline = useCallback(async () => {
    if (typeof apiClient.getDocumentOutline !== "function") {
      setLoading(false);
      return;
    }
    try {
      const data = await apiClient.getDocumentOutline(documentId);
      setOutline(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load document outline.");
    } finally {
      setLoading(false);
    }
  }, [documentId]);

  useEffect(() => {
    let active = true;
    const init = async () => {
      if (typeof apiClient.getDocumentOutline !== "function") {
        if (active) setLoading(false);
        return;
      }
      try {
        const outlineRes = await apiClient.getDocumentOutline(documentId);
        const statusRes =
          typeof apiClient.getSimplifyStatus === "function"
            ? await apiClient.getSimplifyStatus(documentId).catch(() => null)
            : null;
        if (!active) return;
        setOutline(outlineRes);
        if (statusRes) setBatchStatus(statusRes);
      } catch (err) {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Failed to load document outline.");
      } finally {
        if (active) setLoading(false);
      }
    };
    init();
    return () => {
      active = false;
    };
  }, [documentId]);

  useEffect(() => {
    if (!batchStatus || (batchStatus.state !== "queued" && batchStatus.state !== "running")) {
      return;
    }
    const timer = setInterval(async () => {
      if (typeof apiClient.getSimplifyStatus !== "function") {
        setSimplifying(false);
        return;
      }
      try {
        const nextStatus = await apiClient.getSimplifyStatus(documentId);
        setBatchStatus(nextStatus);
        if (nextStatus.state === "completed") {
          setSimplifying(false);
          await loadOutline();
          onBatchCompleted?.();
        } else if (nextStatus.state === "failed") {
          setSimplifying(false);
        }
      } catch {
        setSimplifying(false);
      }
    }, 2000);
    return () => clearInterval(timer);
  }, [batchStatus, documentId, loadOutline, onBatchCompleted]);

  const handleBatchSimplify = async () => {
    setSimplifying(true);
    setError(null);
    try {
      const triggerRes = await apiClient.triggerSimplifyDocument(documentId);
      setBatchStatus({
        state: triggerRes.state,
        done: 0,
        total: triggerRes.total,
      });
    } catch (err) {
      setSimplifying(false);
      setError(err instanceof Error ? err.message : "Unable to start batch simplification.");
    }
  };

  return (
    <Card>
      <CardHeader className="py-3 px-4 flex flex-row items-center justify-between gap-2">
        <div className="space-y-0.5">
          <CardTitle className="text-sm font-semibold">Guided Reading Outline</CardTitle>
          {outline && (
            <p className="text-[11px] text-[var(--text-muted)]">
              Estimated review time: {outline.total_reading_minutes} min
            </p>
          )}
        </div>
        <div className="flex items-center gap-2">
          <Button
            type="button"
            variant="secondary"
            className="px-2.5 py-1 text-[11px]"
            onClick={handleBatchSimplify}
            disabled={simplifying || batchStatus?.state === "running"}
          >
            {simplifying || batchStatus?.state === "running"
              ? "Simplifying..."
              : "Simplify key clauses"}
          </Button>
          <Button
            type="button"
            variant="outline"
            className="px-2.5 py-1 text-[11px]"
            aria-expanded={!collapsed}
            onClick={() => setCollapsed((prev) => !prev)}
          >
            {collapsed ? "Expand" : "Collapse"}
          </Button>
        </div>
      </CardHeader>

      <CardContent className="p-4 pt-2 space-y-3 border-t border-[var(--border-subtle)]">
        <div aria-live="polite" className="text-xs text-[var(--text-muted)]">
          {batchStatus && batchStatus.state !== "idle" && (
            <p>
              Batch simplification: {batchStatus.done} of {batchStatus.total} ({batchStatus.state})
            </p>
          )}
        </div>

        {error && (
          <div
            role="alert"
            className="border border-[var(--border-dark)] bg-[var(--bg-surface)] p-2 text-xs text-[var(--text-main)]"
          >
            {error}
          </div>
        )}

        {loading ? (
          <div className="space-y-2">
            <Skeleton className="h-8 w-full" />
            <Skeleton className="h-8 w-full" />
            <Skeleton className="h-8 w-5/6" />
          </div>
        ) : collapsed || !outline ? null : outline.sections.length === 0 ? (
          <p className="text-xs text-[var(--text-muted)]">
            No sections identified in this document yet.
          </p>
        ) : (
          <ul className="space-y-2">
            {outline.sections.map((section, idx) => (
              <li key={`${section.label}-${idx}`}>
                <button
                  type="button"
                  onClick={() => {
                    if (section.clause_ids[0]) {
                      onSelectClause?.(section.clause_ids[0]);
                    }
                  }}
                  className="w-full text-left border border-[var(--border-subtle)] bg-[var(--bg-page)] hover:bg-[var(--bg-surface)] p-2.5 transition-colors rounded-none"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-[var(--text-main)]">
                      {section.label}
                    </span>
                    <div className="flex items-center gap-2 shrink-0">
                      {section.severity && (
                        <Badge variant={section.severity}>
                          {section.severity}
                        </Badge>
                      )}
                      <span className="text-[10px] font-mono text-[var(--text-muted)]">
                        {section.reading_minutes} min
                      </span>
                    </div>
                  </div>
                  <p className="text-[11px] text-[var(--text-muted)] mt-1 line-clamp-2">
                    {section.summary}
                  </p>
                </button>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
};

export default OutlineRail;
