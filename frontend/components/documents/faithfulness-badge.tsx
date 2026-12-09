"use client";

import React from "react";
import type { FaithfulnessStatus } from "@/lib/api/types-comprehension";

export interface FaithfulnessBadgeProps {
  status: FaithfulnessStatus;
  score?: number;
  issues?: string[];
  className?: string;
}

const STATUS_LABELS: Record<FaithfulnessStatus, string> = {
  verified: "Verified",
  needs_review: "Needs review",
  unverified: "Unverified",
};

const STATUS_STYLES: Record<FaithfulnessStatus, string> = {
  verified: "bg-[var(--bg-surface)] text-[var(--text-main)] border-[var(--border-dark)]",
  needs_review: "bg-[var(--bg-page)] text-[var(--text-main)] border-[var(--border-subtle)]",
  unverified: "bg-[var(--bg-page)] text-[var(--text-muted)] border-[var(--border-subtle)] border-dashed",
};

export const FaithfulnessBadge = ({
  status,
  score,
  issues = [],
  className = "",
}: FaithfulnessBadgeProps) => {
  const label = STATUS_LABELS[status];
  const scorePct = typeof score === "number" ? ` (${Math.round(score * 100)}%)` : "";
  const tooltipText =
    issues.length > 0
      ? `Checks flagged: ${issues.join("; ")}`
      : `${label}${scorePct}: deterministic fact, modal, and negation checks passed.`;

  return (
    <span
      title={tooltipText}
      aria-label={`${label}${scorePct}. ${tooltipText}`}
      className={`inline-flex items-center border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider rounded-none ${STATUS_STYLES[status]} ${className}`}
    >
      {label}
      {scorePct}
    </span>
  );
};

export default FaithfulnessBadge;
