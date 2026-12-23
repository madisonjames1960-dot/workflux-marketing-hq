"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { Logo } from "@/components/ui/Logo";
import { ApiError } from "@/lib/api";
import { LoadingOrWaking } from "@/components/ServerWake";
import { api, type Session } from "@/lib/api";
import { BillingBanner } from "@/components/BillingBanner";
import { WaitingForApproval } from "@/components/WaitingForApproval";
import { WorkspaceSwitcher } from "@/components/WorkspaceSwitcher";
import { ADMIN_NAV, NAV, SETTINGS_NAV, type NavItem } from "@/lib/nav";
import { homeFor, useSession } from "@/lib/session";

function NavLink({ item, active, onClick }: { item: NavItem; active: boolean; onClick?: () => void }) {
  if (!item.href) {
    return (
      <span
        className="flex min-h-10 items-center justify-between rounded-lg px-3 text-sm text-slate-500"
        title={`Coming in phase ${item.phase}`}
      >
        {item.label}
        <span className="text-[10px] uppercase tracking-wide">Phase {item.phase}</span>
      </span>
    );
  }
  return (
    <Link
      href={item.href}
      onClick={onClick}
      aria-current={active ? "page" : undefined}
      className={`flex min-h-10 items-center rounded-lg px-3 text-sm font-medium ${active ? "bg-brand-50 text-brand-300" : "text-slate-700 hover:bg-slate-100"}`}
    >
      {item.label}
    </Link>
  );
}

function VerifyBanner({ email }: { email: string }) {
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  return (
    <div role="status" className="border-b border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900 sm:px-6">
      <span>
        Please confirm your email address. We sent a link to <strong>{email}</strong>.
      </span>{" "}
      {msg ? (
        <span className="font-medium">{msg}</span>
      ) : (
        <button
          disabled={busy}
          className="font-semibold underline disabled:opacity-60"
          onClick={async () => {
            setBusy(true);
            try {
              const r = await api<{ detail: string }>("/api/auth/resend-verification", { method: "POST" });
              setMsg(r.detail);
            } catch (e) {
              setMsg(e instanceof ApiError ? e.message : "Could not send the link");
            } finally {
              setBusy(false);
            }
          }}
        >
          Send a new link
        </button>
      )}
    </div>
  );
}

function Sidebar({
  pathname,
  onNavigate,
  isAdmin,
  billingOn,
}: {
  pathname: string;
  onNavigate?: () => void;
  isAdmin: boolean;
  billingOn: boolean;
}) {
  // While billing is switched off there is nothing to pay, so the Billing link is hidden.
  const items = billingOn ? NAV : NAV.filter((item) => item.href !== "/billing");
  return (
    <nav aria-label="Main" className="flex flex-col gap-6">
      <ul className="flex flex-col gap-0.5">
        {items.map((item) => (
          <li key={item.label}>
            <NavLink item={item} active={pathname === item.href} onClick={onNavigate} />
          </li>
        ))}
      </ul>
      <div>
        <p className="px-3 pb-1 text-xs font-semibold uppercase tracking-wide text-muted">Settings</p>
        <ul className="flex flex-col gap-0.5">
          {SETTINGS_NAV.map((item) => (
            <li key={item.label}>
              <NavLink item={item} active={pathname === item.href} onClick={onNavigate} />
            </li>
          ))}
        </ul>
      </div>
      {isAdmin && (
        <div>
          <p className="px-3 pb-1 text-xs font-semibold uppercase tracking-wide text-muted">Platform admin</p>
          <ul className="flex flex-col gap-0.5">
            {ADMIN_NAV.map((item) => (
              <li key={item.label}>
                <NavLink item={item} active={pathname === item.href} onClick={onNavigate} />
              </li>
            ))}
          </ul>
        </div>
      )}
    </nav>
  );
}

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const { session, loading, setSession, logout } = useSession();
  const router = useRouter();
  const pathname = usePathname();
  const [menuOpen, setMenuOpen] = useState(false);
  const [workspaceKey, setWorkspaceKey] = useState("");
  const [isAdmin, setIsAdmin] = useState(false);

  useEffect(() => {
    if (loading) return;
    if (!session) router.replace("/login");
    else if (session.mfa_required || !session.current_organization_id) router.replace(homeFor(session));
  }, [loading, session, router]);

  const userId = session?.user.id;
  useEffect(() => {
    if (!userId) return;
    // Customers get "not found" here; only platform admins see the admin links.
    api("/api/admin/me")
      .then(() => setIsAdmin(true))
      .catch(() => setIsAdmin(false));
  }, [userId]);

  if (loading || !session || !session.current_organization_id) return <LoadingOrWaking />;
  // Not approved yet (or declined, or access removed): only the waiting screen.
  if (session.approval) return <WaitingForApproval />;
  const billingOn = session.billing_enabled !== false;
  const current = session.organizations.find((o) => o.id === session.current_organization_id);

  async function switchTo(id: string) {
    const s = await api<Session>("/api/auth/switch-organization", { method: "POST", body: { organization_id: id } });
    setSession(s);
    router.replace("/overview");
  }

  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[260px_1fr]">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:rounded focus:bg-surface focus:p-2">
        Skip to content
      </a>
      <aside className="hidden border-r border-slate-200 bg-surface px-3 py-5 lg:block">
        <div className="mb-6 px-3">
          <Logo />
        </div>
        <Sidebar pathname={pathname} isAdmin={isAdmin} billingOn={billingOn} />
      </aside>

      {menuOpen && (
        <div className="fixed inset-0 z-40 lg:hidden" role="dialog" aria-modal="true" aria-label="Menu">
          <button aria-label="Close menu" className="absolute inset-0 bg-black/60" onClick={() => setMenuOpen(false)} />
          <div className="absolute inset-y-0 left-0 w-72 max-w-[85%] overflow-y-auto bg-surface px-3 py-5 shadow-xl">
            <div className="mb-6 px-3">
              <Logo />
            </div>
            <Sidebar pathname={pathname} isAdmin={isAdmin} billingOn={billingOn} onNavigate={() => setMenuOpen(false)} />
          </div>
        </div>
      )}

      <div className="flex min-w-0 flex-col">
        <header className="sticky top-0 z-30 flex items-center gap-3 border-b border-slate-200 bg-surface/95 px-4 py-3 backdrop-blur sm:px-6">
          <button
            className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-lg border border-slate-300 lg:hidden"
            aria-label="Open menu"
            onClick={() => setMenuOpen(true)}
          >
            <span aria-hidden className="text-lg">☰</span>
          </button>
          <div className="min-w-0 flex-1">
            {session.organizations.length > 1 ? (
              <label className="flex items-center gap-2">
                <span className="sr-only">Organisation</span>
                <select
                  value={session.current_organization_id}
                  onChange={(e) => switchTo(e.target.value)}
                  className="min-h-10 max-w-full truncate rounded-lg border border-slate-300 bg-surface px-2 text-sm font-semibold"
                >
                  {session.organizations.map((o) => (
                    <option key={o.id} value={o.id}>
                      {o.name}
                    </option>
                  ))}
                </select>
              </label>
            ) : (
              <p className="truncate text-sm font-semibold">{current?.name}</p>
            )}
            <p className="text-xs capitalize text-muted">
              {current?.kind} · {current?.role}
            </p>
          </div>
          <div className="hidden text-right sm:block">
            <p className="text-sm font-medium">{session.user.full_name}</p>
            <p className="text-xs text-muted">{session.user.email}</p>
          </div>
          <button
            onClick={() => logout().then(() => router.replace("/login"))}
            className="min-h-10 rounded-lg px-3 text-sm font-medium text-slate-700 hover:bg-slate-100"
          >
            Sign out
          </button>
        </header>
        {current?.kind === "agency" && (
          <WorkspaceSwitcher
            key={session.current_organization_id}
            canManage={current.role === "owner" || current.role === "admin"}
            onSwitched={setWorkspaceKey}
          />
        )}
        {!session.user.email_verified && <VerifyBanner email={session.user.email} />}
        {billingOn && <BillingBanner key={session.current_organization_id} pathname={pathname} />}
        <main key={`${session.current_organization_id}-${workspaceKey}`} id="main" className="mx-auto w-full max-w-5xl flex-1 px-4 py-6 sm:px-6 lg:py-8">
          {children}
        </main>
      </div>
    </div>
  );
}
