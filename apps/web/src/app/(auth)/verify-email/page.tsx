"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { PageSpinner } from "@/components/ui/Spinner";
import { ApiError, api } from "@/lib/api";
import { useSession } from "@/lib/session";

function VerifyInner() {
  const token = useSearchParams().get("token") ?? "";
  const { session, refresh } = useSession();
  const [state, setState] = useState<"working" | "done" | "error">("working");
  const [error, setError] = useState("");
  const sent = useRef(false);

  useEffect(() => {
    if (sent.current) return; // the link works once: never send it twice
    sent.current = true;
    if (!token) {
      setError("This link is incomplete.");
      setState("error");
      return;
    }
    api("/api/auth/verify-email", { method: "POST", body: { token } })
      .then(() => {
        setState("done");
        refresh().catch(() => undefined);
      })
      .catch((e) => {
        setError(e instanceof ApiError ? e.message : "Could not confirm your email");
        setState("error");
      });
  }, [token, refresh]);

  if (state === "working") return <PageSpinner label="Confirming your email" />;
  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-xl font-semibold">{state === "done" ? "Email confirmed" : "Could not confirm"}</h1>
      {state === "done" ? (
        <Alert tone="success">Thank you. Your email address is confirmed.</Alert>
      ) : (
        <Alert tone="error">{error}</Alert>
      )}
      <Link href={session ? "/overview" : "/login"} className="text-sm font-medium text-brand-400 hover:underline">
        {session ? "Go to your dashboard →" : "Sign in →"}
      </Link>
    </div>
  );
}

export default function VerifyEmailPage() {
  return (
    <Suspense fallback={<PageSpinner />}>
      <VerifyInner />
    </Suspense>
  );
}
