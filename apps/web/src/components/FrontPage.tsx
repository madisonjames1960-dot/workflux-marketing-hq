"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { LoadingOrWaking } from "@/components/ServerWake";
import { ServerStatus, ServerStatusNote } from "@/components/ServerStatus";
import { Logo } from "@/components/ui/Logo";
import { startWaking } from "@/lib/serverWake";
import { homeFor, useSession, wasSignedIn } from "@/lib/session";

const primaryLink =
  "inline-flex min-h-11 items-center justify-center rounded-lg bg-brand-500 px-5 py-2 text-sm font-semibold text-white transition-colors hover:bg-brand-600";
const secondaryLink =
  "inline-flex min-h-11 items-center justify-center rounded-lg border border-slate-300 bg-surface px-5 py-2 text-sm font-semibold text-ink transition-colors hover:bg-slate-50";

const TEAM: { name: string; role: string }[] = [
  { name: "Ade", role: "Marketing Director" },
  { name: "Kemi", role: "Brand Manager" },
  { name: "Tunde", role: "Market Researcher" },
  { name: "Amaka", role: "Content Writer" },
  { name: "Zainab", role: "Social Media Manager" },
  { name: "Chidi", role: "Ads Specialist" },
  { name: "Ifeoma", role: "SEO Specialist" },
  { name: "Bola", role: "Email & WhatsApp Marketer" },
  { name: "Segun", role: "Creative Designer" },
  { name: "Ngozi", role: "Lead & CRM Assistant" },
  { name: "Femi", role: "Analytics Analyst" },
  { name: "Bayo", role: "Digital Supervisor" },
];

// Outline icons, 24x24 stroke paths.
const FEATURES: { title: string; text: string; icon: string }[] = [
  {
    title: "Team Chat",
    text: "Ask your Marketing Director for anything. Ade brings in the right specialist and reports back.",
    icon: "M8 10h8M8 14h5M21 12c0 4.4-4 8-9 8-1.4 0-2.8-.3-4-.8L3 20l1.3-3.9C3.5 14.9 3 13.5 3 12c0-4.4 4-8 9-8s9 3.6 9 8z",
  },
  {
    title: "Strategy and campaigns",
    text: "A marketing plan built from your business profile, then campaigns with goals and dates.",
    icon: "M4 19V5m0 14h16M8 15l3-4 3 2 5-6",
  },
  {
    title: "Content Studio",
    text: "Posts, articles, ads and captions written in your brand voice, kept on one calendar.",
    icon: "M4 20h4L19 9l-4-4L4 16v4zM13.5 6.5l4 4",
  },
  {
    title: "Email and SMS",
    text: "Campaigns sent from your own sending accounts, with consent and unsubscribe handled for you.",
    icon: "M3 7l9 6 9-6M5 5h14a2 2 0 012 2v10a2 2 0 01-2 2H5a2 2 0 01-2-2V7a2 2 0 012-2z",
  },
  {
    title: "Social media",
    text: "Plan and schedule posts. Publish to a Facebook Page or your own webhook, and share links for the rest.",
    icon: "M8 12a2 2 0 11-4 0 2 2 0 014 0zm12-6a2 2 0 11-4 0 2 2 0 014 0zm0 12a2 2 0 11-4 0 2 2 0 014 0zM7.8 11l8.4-4M7.8 13l8.4 4",
  },
  {
    title: "Leads and CRM",
    text: "A lead form for your site, a simple pipeline, and follow-ups so no customer is forgotten.",
    icon: "M17 20v-1a4 4 0 00-4-4H7a4 4 0 00-4 4v1M10 11a4 4 0 100-8 4 4 0 000 8zm11 9v-1a4 4 0 00-3-3.9M16 3.1a4 4 0 010 7.8",
  },
  {
    title: "Brand Centre",
    text: "Your logo, colours, voice and documents in one place, so every piece looks and sounds like you.",
    icon: "M12 3a9 9 0 100 18c1 0 1.5-.7 1.5-1.5 0-1.2-1-1.5-1-2.5s.8-1.5 2-1.5H17a4 4 0 004-4c0-4.7-4-8.5-9-8.5zM7.5 11.5h.01M10 7.5h.01M15 7.5h.01",
  },
  {
    title: "Brand Protection",
    text: "Bayo looks out for fake copies of your business online and helps you write takedown requests.",
    icon: "M12 3l8 3v6c0 4.5-3.4 8.3-8 9-4.6-.7-8-4.5-8-9V6l8-3zm-3 9l2 2 4-4",
  },
  {
    title: "Analytics and reports",
    text: "Real numbers counted from your own work, never made up, plus a weekly website health check.",
    icon: "M5 21V10m7 11V4m7 17v-7",
  },
];

const STEPS = [
  { title: "Tell us about your business", text: "Answer a short set of questions about what you sell, who buys it and how you sound." },
  { title: "Your team gets to work", text: "Ade and the specialists plan, write and design. Ask for more in Team Chat at any time." },
  { title: "You approve, then it goes out", text: "Check each piece in Approvals. Track what worked in Analytics." },
];

const SAFETY = [
  "Nothing is sent or published until you approve it.",
  "Two-step login, and each business's data is kept apart from every other.",
  "AI use stays inside a monthly budget, so there are no surprise costs.",
  "Agencies can run separate workspaces for each client.",
];

function Icon({ path }: { path: string }) {
  return (
    <svg aria-hidden viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" className="h-5 w-5">
      <path d={path} />
    </svg>
  );
}

/** Opens the app for people who were signed in last time (the old "/" behaviour). */
function ToApp() {
  const { session, loading } = useSession();
  const router = useRouter();
  useEffect(() => {
    if (!loading) router.replace(session ? homeFor(session) : "/login");
  }, [loading, session, router]);
  return <LoadingOrWaking />;
}

/**
 * The public front page. It explains what Marketing HQ does while the server wakes in the
 * background, and shows a light that turns green once the server is ready to sign in.
 */
export function FrontPage() {
  const [signedIn, setSignedIn] = useState(false);

  useEffect(() => {
    startWaking();
    if (wasSignedIn()) setSignedIn(true);
  }, []);

  if (signedIn) return <ToApp />;

  return (
    <div className="min-h-screen bg-canvas [.wmhq-in_&]:hidden">
      <header className="sticky top-0 z-20 border-b border-slate-200/80 bg-surface/90 backdrop-blur">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <Logo />
          <nav className="flex items-center gap-2">
            <Link href="/login" className="rounded-lg px-3 py-2 text-sm font-semibold text-brand-400 hover:bg-brand-50">
              Sign in
            </Link>
            <Link href="/register" className={primaryLink.replace("inline-flex", "hidden sm:inline-flex")}>
              Request access
            </Link>
          </nav>
        </div>
      </header>

      <main>
        <section className="bg-gradient-to-b from-navy-900 to-canvas">
          <div className="mx-auto max-w-6xl px-4 pb-14 pt-12 sm:px-6 sm:pt-20">
            <div className="max-w-3xl">
              <span className="inline-flex items-center rounded-full bg-surface px-3 py-1 text-xs font-semibold text-brand-300 shadow-sm ring-1 ring-brand-100">
                Your AI marketing department
              </span>
              <h1 className="mt-5 text-3xl font-bold leading-tight tracking-tight sm:text-5xl">
                A full marketing team for your business, with <span className="text-brand-400">you in charge</span>.
              </h1>
              <p className="mt-5 text-base leading-relaxed text-muted sm:text-lg">
                Marketing HQ gives you twelve AI employees: a Marketing Director and eleven specialists who plan, write, design
                and track your marketing. They draft the work. You approve it before anything goes out.
              </p>

              <div className="mt-7 flex flex-col gap-2">
                <ServerStatus className="self-start" />
                <ServerStatusNote />
              </div>

              <div className="mt-6 flex flex-col gap-3 sm:flex-row">
                <Link href="/login" className={primaryLink}>
                  Sign in
                </Link>
                <Link href="/register" className={secondaryLink}>
                  Request access
                </Link>
                <a href="#features" className="inline-flex min-h-11 items-center justify-center px-2 text-sm font-semibold text-brand-400 hover:underline">
                  See what it does
                </a>
              </div>
            </div>
          </div>
        </section>

        <section className="mx-auto max-w-6xl px-4 py-14 sm:px-6" aria-labelledby="team-heading">
          <h2 id="team-heading" className="text-2xl font-bold tracking-tight sm:text-3xl">
            Meet your team
          </h2>
          <p className="mt-2 max-w-2xl text-muted">Each employee has one job and works with the others through Ade, your Marketing Director.</p>
          <ul className="mt-8 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
            {TEAM.map((m) => (
              <li key={m.name} className="flex items-center gap-3 rounded-xl border border-slate-200 bg-surface p-3">
                <span
                  aria-hidden
                  className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-gradient-to-br from-brand-500 to-accent-500 text-sm font-bold text-white"
                >
                  {m.name[0]}
                </span>
                <span className="min-w-0">
                  <span className="block text-sm font-semibold">{m.name}</span>
                  <span className="block text-xs text-muted">{m.role}</span>
                </span>
              </li>
            ))}
          </ul>
        </section>

        <section id="features" className="scroll-mt-20 bg-slate-50 py-14" aria-labelledby="features-heading">
          <div className="mx-auto max-w-6xl px-4 sm:px-6">
            <h2 id="features-heading" className="text-2xl font-bold tracking-tight sm:text-3xl">
              What it does
            </h2>
            <p className="mt-2 max-w-2xl text-muted">Everything your marketing needs, in one place.</p>
            <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {FEATURES.map((f) => (
                <div key={f.title} className="rounded-2xl border border-slate-200 bg-surface p-5">
                  <span className="grid h-10 w-10 place-items-center rounded-lg bg-brand-50 text-brand-400">
                    <Icon path={f.icon} />
                  </span>
                  <h3 className="mt-4 font-semibold">{f.title}</h3>
                  <p className="mt-1 text-sm leading-relaxed text-muted">{f.text}</p>
                </div>
              ))}
            </div>
          </div>
        </section>

        <section className="mx-auto max-w-6xl px-4 py-14 sm:px-6" aria-labelledby="how-heading">
          <h2 id="how-heading" className="text-2xl font-bold tracking-tight sm:text-3xl">
            How it works
          </h2>
          <ol className="mt-8 grid gap-4 md:grid-cols-3">
            {STEPS.map((s, i) => (
              <li key={s.title} className="rounded-2xl border border-slate-200 p-5">
                <span className="grid h-8 w-8 place-items-center rounded-full bg-brand-500 text-sm font-bold text-white">{i + 1}</span>
                <h3 className="mt-4 font-semibold">{s.title}</h3>
                <p className="mt-1 text-sm leading-relaxed text-muted">{s.text}</p>
              </li>
            ))}
          </ol>
        </section>

        <section className="bg-slate-50 py-14" aria-labelledby="safe-heading">
          <div className="mx-auto max-w-6xl px-4 sm:px-6">
            <h2 id="safe-heading" className="text-2xl font-bold tracking-tight sm:text-3xl">
              You stay in control
            </h2>
            <ul className="mt-6 grid gap-3 sm:grid-cols-2">
              {SAFETY.map((line) => (
                <li key={line} className="flex items-start gap-3 rounded-xl border border-slate-200 bg-surface p-4 text-sm">
                  <span aria-hidden className="mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full bg-emerald-100 text-emerald-700">
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={3} className="h-3 w-3">
                      <path d="M5 13l4 4L19 7" strokeLinecap="round" strokeLinejoin="round" />
                    </svg>
                  </span>
                  <span>{line}</span>
                </li>
              ))}
            </ul>
          </div>
        </section>

        <section className="mx-auto max-w-6xl px-4 py-14 text-center sm:px-6">
          <h2 className="text-2xl font-bold tracking-tight sm:text-3xl">Ready to meet your team?</h2>
          <p className="mx-auto mt-2 max-w-xl text-muted">Create an account and we will email you once it is approved, or sign in if you already have one.</p>
          <div className="mt-5 flex justify-center">
            <ServerStatus />
          </div>
          <div className="mt-5 flex flex-col justify-center gap-3 sm:flex-row">
            <Link href="/register" className={primaryLink}>
              Request access
            </Link>
            <Link href="/login" className={secondaryLink}>
              Sign in
            </Link>
          </div>
        </section>
      </main>

      <footer className="border-t border-slate-200 py-6 text-center text-xs text-muted">© Workflux · Smarter Operations. Greater Growth.</footer>
    </div>
  );
}
