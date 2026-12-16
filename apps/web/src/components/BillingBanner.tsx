"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import { bannerFor, type Overview } from "@/lib/billing";

/** Shown at the top of every page when the trial is nearly over, a payment failed, or the
 * account is view-only. Silent when everything is fine. */
export function BillingBanner({ pathname }: { pathname: string }) {
  const [overview, setOverview] = useState<Overview | null>(null);

  useEffect(() => {
    let live = true;
    api<Overview>("/api/billing/overview")
      .then((o) => live && setOverview(o))
      .catch(() => undefined); // never block the page because of the banner
    return () => {
      live = false;
    };
  }, [pathname]);

  if (!overview || pathname === "/billing") return null;
  const banner = bannerFor(overview.access);
  if (!banner) return null;
  const colours =
    banner.tone === "error" ? "border-red-200 bg-red-50 text-red-900" : "border-amber-200 bg-amber-50 text-amber-900";
  return (
    <div role="status" className={`border-b px-4 py-3 text-sm sm:px-6 ${colours}`}>
      <span>{banner.text}</span>{" "}
      {overview.can_manage ? (
        <Link href="/billing" className="font-semibold underline">
          Open Billing
        </Link>
      ) : (
        <span>Ask the owner of this account to choose a plan.</span>
      )}
    </div>
  );
}
