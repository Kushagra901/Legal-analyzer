"use client";

/**
 * @file page.tsx
 * @description Admin page for system audits, logging, and pipeline monitor dashboard.
 */

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { supabase } from "@/lib/supabase";
import { apiClient, AuditLogItemResponse } from "@/lib/api";
import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from "@/components/ui/table";
import { EmptyState } from "@/components/ui/empty-state";
import { Button } from "@/components/ui/button";

export default function AdminPage() {
  const router = useRouter();
  const [logs, setLogs] = useState<AuditLogItemResponse[]>([]);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [accessDenied, setAccessDenied] = useState<boolean>(false);

  useEffect(() => {
    const checkSessionAndFetch = async () => {
      const { data } = await supabase.auth.getSession();
      if (!data.session) {
        router.push("/login");
        return;
      }

      const role = data.session.user.user_metadata?.role || data.session.user.app_metadata?.role || "user";
      if (role !== "admin") {
        setAccessDenied(true);
        setIsLoading(false);
        return;
      }

      try {
        setIsLoading(true);
        const dataLogs = await apiClient.getAuditLogs();
        setLogs(dataLogs.items || (Array.isArray(dataLogs) ? dataLogs : []));
        setError(null);
      } catch (err: unknown) {
        const errorMsg = err instanceof Error ? err.message : "Failed to load audit logs.";
        if (errorMsg.includes("403") || errorMsg.toLowerCase().includes("access denied")) {
          setAccessDenied(true);
        } else {
          setError(errorMsg);
        }
      } finally {
        setIsLoading(false);
      }
    };
    checkSessionAndFetch();
  }, [router]);

  if (accessDenied) {
    return (
      <div className="min-h-screen bg-[var(--bg-page)] text-[var(--text-main)] p-8 flex flex-col items-center justify-center">
        <div className="bg-[var(--bg-surface)] border border-[var(--border-subtle)] p-8 max-w-md w-full text-center space-y-4 rounded-none">
          <div className="p-3 bg-[var(--risk-high-bg)] border border-[var(--risk-high)] text-[var(--risk-high)] font-bold text-sm">
            Access Denied
          </div>
          <p className="text-xs text-[var(--text-muted)] leading-relaxed">
            Administrator privileges are required to view audit logs and system monitoring reports.
          </p>
          <Button variant="primary" onClick={() => router.push("/dashboard")}>
            Return to Dashboard
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-[var(--bg-page)] text-[var(--text-main)] font-sans">
      <header className="border-b border-[var(--border-subtle)] bg-[var(--bg-surface)] px-8 py-4 flex justify-between items-center">
        <div className="flex items-center space-x-3">
          <Link href="/dashboard" className="text-xs text-[var(--text-muted)] hover:underline uppercase tracking-wider font-semibold">
            &larr; Dashboard
          </Link>
          <h1 className="font-serif text-xl font-bold text-[var(--accent-primary)]">System Administration</h1>
        </div>
      </header>

      <main className="max-w-7xl mx-auto p-8 space-y-8">
        <section className="border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 rounded-none">
          <h2 className="font-serif text-lg text-[var(--accent-primary)] font-bold mb-2">Audit Logs</h2>
          <p className="text-xs text-[var(--text-muted)] mb-6">
            Review history logs, uploads, and critical administrative activities on documents.
          </p>

          {error && (
            <div className="mb-4 p-3 bg-[var(--risk-high-bg)] border border-[var(--risk-high)] text-[var(--risk-high)] text-xs flex items-center justify-between">
              <span>{error}</span>
              <button 
                onClick={() => setError(null)} 
                className="text-xs font-bold hover:underline cursor-pointer"
              >
                Dismiss
              </button>
            </div>
          )}

          {isLoading ? (
            <div className="space-y-4">
              <div className="border-b border-[var(--border-subtle)] pb-4 flex justify-between items-center animate-pulse">
                <div className="h-4 bg-[var(--border-subtle)] w-1/4"></div>
                <div className="h-4 bg-[var(--border-subtle)] w-1/3"></div>
                <div className="h-4 bg-[var(--border-subtle)] w-1/6"></div>
              </div>
            </div>
          ) : logs.length === 0 ? (
            <EmptyState 
              title="No logs recorded" 
              description="Upload a document or trigger an action to populate the system audit trail."
            />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="py-2">Log ID</TableHead>
                  <TableHead className="py-2">Actor</TableHead>
                  <TableHead className="py-2">Action Description</TableHead>
                  <TableHead className="py-2">Document ID</TableHead>
                  <TableHead className="py-2 text-right">Timestamp</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {logs.map((log) => (
                  <TableRow key={log.id}>
                    <TableCell className="py-3 font-mono">{log.id}</TableCell>
                    <TableCell className="py-3 text-xs text-[var(--text-muted)]">
                      {log.user || "system"}
                    </TableCell>
                    <TableCell className="py-3 font-semibold text-[var(--accent-primary)]">
                      {log.action}
                    </TableCell>
                    <TableCell className="py-3 font-mono">
                      {log.document_id || "—"}
                    </TableCell>
                    <TableCell className="py-3 text-right text-[var(--text-muted)] font-mono">
                      {log.timestamp || log.created_at || "—"}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </section>
      </main>
    </div>
  );
}
