"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { LoadingOrWaking } from "@/components/ServerWake";
import { homeFor, useSession, wasSignedIn } from "@/lib/session";

export default function Home() {
  const { session, loading } = useSession();
  const router = useRouter();
  useEffect(() => {
    // New visitors go straight to the login page: no waiting for a sleeping server.
    if (!wasSignedIn()) {
      router.replace("/login");
      return;
    }
    if (!loading) router.replace(session ? homeFor(session) : "/login");
  }, [loading, session, router]);
  return <LoadingOrWaking />;
}
