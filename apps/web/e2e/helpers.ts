import { existsSync, readFileSync } from "node:fs";

import { expect, type Page } from "@playwright/test";

export const PASSWORD = "E2e-Strong-Pass-2026";

/** Unique email per test run, so tests never collide. */
export function email(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.floor(Math.random() * 1e6)}@e2e-workflux.ng`;
}

export async function register(page: Page, opts: { name: string; email: string; org: string; agency?: boolean }) {
  await page.goto("/register");
  await page.getByLabel("Your full name").fill(opts.name);
  await page.getByLabel("Work email").fill(opts.email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByLabel("Business or agency name").fill(opts.org);
  if (opts.agency) await page.getByText("Agency", { exact: true }).click();
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/overview$/);
}

export async function signOut(page: Page) {
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login$/);
}

export async function signIn(page: Page, address: string) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(address);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
}

/** Fails if the page is wider than the screen (sideways scrolling on phones). */
export async function expectNoSidewaysScroll(page: Page) {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow).toBeLessThanOrEqual(1);
}

/** Our message boxes (Next.js adds its own empty role="alert" route announcer). */
export function errorBox(page: Page) {
  return page.locator('[role="alert"]:not(#__next-route-announcer__)');
}

/** Newest link of this kind ("verify", "reset", "invite") emailed to this address.
 *  The test backend writes emails to E2E_EMAIL_FILE (EMAIL_BACKEND=file). */
export async function emailLink(to: string, kind: string): Promise<string> {
  const file = process.env.E2E_EMAIL_FILE ?? "/tmp/wmhq-e2e-emails.jsonl";
  for (let i = 0; i < 50; i++) {
    if (existsSync(file)) {
      const lines = readFileSync(file, "utf8").trim().split("\n").filter(Boolean).reverse();
      for (const line of lines) {
        const m = JSON.parse(line) as { to: string; links: Record<string, string> };
        if (m.to.toLowerCase() === to.toLowerCase() && m.links[kind]) {
          const u = new URL(m.links[kind]);
          return u.pathname + u.search; // relative, so it opens on the test web server
        }
      }
    }
    await new Promise((r) => setTimeout(r, 100));
  }
  throw new Error(`No ${kind} email to ${to}`);
}

/** The 6-digit two-step login code from the newest code email to this address.
 *  `after` = how many code emails to this address existed before (wait for a new one). */
export async function emailCode(to: string, after = 0): Promise<string> {
  const file = process.env.E2E_EMAIL_FILE ?? "/tmp/wmhq-e2e-emails.jsonl";
  for (let i = 0; i < 50; i++) {
    if (existsSync(file)) {
      const mine = readFileSync(file, "utf8")
        .trim()
        .split("\n")
        .filter(Boolean)
        .map((l) => JSON.parse(l) as { to: string; template: string; subject: string })
        .filter((m) => m.to.toLowerCase() === to.toLowerCase() && m.template === "login_code");
      if (mine.length > after) return mine[mine.length - 1].subject.match(/\b(\d{6})\b/)![1];
    }
    await new Promise((r) => setTimeout(r, 100));
  }
  throw new Error(`No code email to ${to}`);
}

export function codeEmailsSent(to: string): number {
  const file = process.env.E2E_EMAIL_FILE ?? "/tmp/wmhq-e2e-emails.jsonl";
  if (!existsSync(file)) return 0;
  return readFileSync(file, "utf8")
    .trim()
    .split("\n")
    .filter(Boolean)
    .map((l) => JSON.parse(l) as { to: string; template: string })
    .filter((m) => m.to.toLowerCase() === to.toLowerCase() && m.template === "login_code").length;
}

/** Open the confirmation link from the sign-up email. */
export async function confirmEmail(page: Page, address: string) {
  await page.goto(await emailLink(address, "verify"));
  await expect(page.getByRole("heading", { name: "Email confirmed" })).toBeVisible();
}
