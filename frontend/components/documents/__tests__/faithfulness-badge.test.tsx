/**
 * @file faithfulness-badge.test.tsx
 * @description Verifies FaithfulnessBadge neutral styling, status labels, and issue tooltips.
 */

import React from "react";
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { FaithfulnessBadge } from "../faithfulness-badge";

describe("FaithfulnessBadge", () => {
  afterEach(() => cleanup());

  it("renders Verified, Needs review, and Unverified text labels without risk colors", () => {
    const { container } = render(
      <div>
        <FaithfulnessBadge status="verified" score={0.95} />
        <FaithfulnessBadge status="needs_review" score={0.75} />
        <FaithfulnessBadge status="unverified" score={0.3} issues={["number_not_in_source:60"]} />
      </div>
    );

    expect(screen.getByText(/Verified \(95%\)/)).toBeDefined();
    expect(screen.getByText(/Needs review \(75%\)/)).toBeDefined();
    expect(screen.getByText(/Unverified \(30%\)/)).toBeDefined();

    const html = container.innerHTML;
    expect(html).not.toContain("--risk-low");
    expect(html).not.toContain("--risk-medium");
    expect(html).not.toContain("--risk-high");

    const unverifiedEl = screen.getByText(/Unverified \(30%\)/);
    expect(unverifiedEl.getAttribute("title")).toContain("number_not_in_source:60");
  });
});
