"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { PageSpinner } from "@/components/ui/Spinner";
import { homeFor, useSession } from "@/lib/session";

export default function Home() {
  const { session, loading } = useSession();
  const router = useRouter();
  useEffect(() => {
    if (!loading) router.replace(session ? homeFor(session) : "/login");
  }, [loading, session, router]);
  return <PageSpinner />;
}
