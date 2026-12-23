import Link from "next/link";

import { ServerStatus } from "@/components/ServerStatus";
import { Logo } from "@/components/ui/Logo";

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center px-4 py-10">
      <Link href="/" className="mb-5" aria-label="Workflux Marketing HQ home">
        <Logo />
      </Link>
      <ServerStatus className="mb-5" />
      <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-surface p-6 shadow-sm sm:p-8">{children}</div>
      <p className="mt-6 text-center text-xs text-muted">© Workflux · Smarter Operations. Greater Growth.</p>
    </main>
  );
}
