"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { Button } from "@/components/ui/Button";
import { Logo } from "@/components/ui/Logo";
import { useSession } from "@/lib/session";

/** Shown instead of the app while an organisation waits for approval, or after it was
 * declined or its access was removed. Nothing else in the app works until it is approved. */
export function WaitingForApproval() {
  const { session, refresh, logout } = useSession();
  const router = useRouter();
  const [checking, setChecking] = useState(false);
  const approval = session?.approval;
  if (!approval) return null;

  const title =
    approval.status === "pending"
      ? "Your account is waiting for approval"
      : approval.status === "declined"
        ? "Your sign-up was not approved"
        : "Access has been turned off";

  return (
    <main className="grid min-h-screen place-items-center bg-slate-50 px-4">
      <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-surface p-6 text-center shadow-sm">
        <div className="mb-5 flex justify-center">
          <Logo />
        </div>
        <h1 className="text-xl font-semibold">{title}</h1>
        <p className="mt-1 text-sm font-medium">{approval.organization_name}</p>
        <p className="mt-3 text-sm text-muted">{approval.message}</p>
        <div className="mt-6 flex flex-col gap-2 sm:flex-row sm:justify-center">
          {approval.status === "pending" && (
            <Button
              loading={checking}
              onClick={async () => {
                setChecking(true);
                try {
                  await refresh();
                } finally {
                  setChecking(false);
                }
              }}
            >
              Check again
            </Button>
          )}
          <Button variant="secondary" onClick={() => logout().then(() => router.replace("/login"))}>
            Sign out
          </Button>
        </div>
      </div>
    </main>
  );
}
