import { createHmac } from "node:crypto";

import { expect, type Page } from "@playwright/test";

export const PASSWORD = "E2e-Strong-Pass-2026";

/** Unique email per test run, so tests never collide. */
export function email(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.floor(Math.random() * 1e6)}@e2e-workflux.ng`;
}

/** Same algorithm as authenticator apps (RFC 6238), for typing codes in tests. */
export function totp(secretBase32: string, offsetSteps = 0): string {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const c of secretBase32.replace(/=+$/, "")) bits += alphabet.indexOf(c).toString(2).padStart(5, "0");
  const key = Buffer.from(bits.match(/.{8}/g)!.map((b) => parseInt(b, 2)));
  const step = Math.floor(Date.now() / 30000) + offsetSteps;
  const msg = Buffer.alloc(8);
  msg.writeBigUInt64BE(BigInt(step));
  const digest = createHmac("sha1", key).update(msg).digest();
  const offset = digest[digest.length - 1] & 0x0f;
  const n = (digest.readUInt32BE(offset) & 0x7fffffff) % 1_000_000;
  return String(n).padStart(6, "0");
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
