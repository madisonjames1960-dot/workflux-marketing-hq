import { expect, test } from "@playwright/test";

import { email, errorBox, expectNoSidewaysScroll, PASSWORD, register, signIn, signOut, totp } from "./helpers";

test("sign up, invite a colleague, they join, roles show correctly", async ({ page, browser, isMobile }) => {
  const owner = email("owner");
  await register(page, { name: "Ada Owner", email: owner, org: "Bright Agency", agency: true });
  await expect(page.getByRole("heading", { name: "Welcome, Ada" })).toBeVisible();
  await expectNoSidewaysScroll(page);

  // Go to Team (on phones through the menu).
  if (isMobile) {
    await page.getByRole("button", { name: "Open menu" }).click();
    await expect(page.getByRole("dialog", { name: "Menu" })).toBeVisible();
  }
  await page.getByRole("link", { name: "Team", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Team" })).toBeVisible();
  await expectNoSidewaysScroll(page);

  // Invite a new member.
  const kemi = email("kemi");
  await page.getByLabel("Email").fill(kemi);
  await page.getByRole("button", { name: "Create invite" }).click();
  const link = await page.getByLabel("Invitation link").inputValue();
  expect(link).toContain("/invite?token=");
  await expect(page.getByText(kemi)).toBeVisible(); // in "Open invitations"

  // Kemi opens the link in a separate browser and creates her account.
  const kemiContext = await browser.newContext();
  const kemiPage = await kemiContext.newPage();
  await kemiPage.goto(link);
  await expect(kemiPage.getByRole("heading", { name: "Join Bright Agency" })).toBeVisible();
  await kemiPage.getByLabel("Your full name").fill("Kemi Member");
  await kemiPage.getByLabel("Choose a password").fill(PASSWORD);
  await kemiPage.getByRole("button", { name: "Create account and join" }).click();
  await expect(kemiPage).toHaveURL(/\/overview$/);
  await expect(kemiPage.getByText("agency · member")).toBeVisible();
  await kemiContext.close();

  // Owner sees two members.
  await page.reload();
  await expect(page.getByRole("heading", { name: "Members (2)" })).toBeVisible();
  await expect(page.getByLabel("Role for Kemi Member")).toHaveValue("member");
});

test("invitation link cannot be used twice", async ({ page, browser }) => {
  await register(page, { name: "Bola Owner", email: email("bola"), org: "Bola Bakes" });
  await page.goto("/team");
  await page.getByLabel("Email").fill(email("guest"));
  await page.getByRole("button", { name: "Create invite" }).click();
  const link = await page.getByLabel("Invitation link").inputValue();

  const ctx = await browser.newContext();
  const p = await ctx.newPage();
  await p.goto(link);
  await p.getByLabel("Your full name").fill("Guest One");
  await p.getByLabel("Choose a password").fill(PASSWORD);
  await p.getByRole("button", { name: "Create account and join" }).click();
  await expect(p).toHaveURL(/\/overview$/);
  await ctx.close();

  const again = await (await browser.newContext()).newPage();
  await again.goto(link);
  await expect(errorBox(again)).toContainText("invalid or has expired");
});

test("two-step login: turn on, then password alone is not enough", async ({ page }) => {
  const address = email("mfa");
  await register(page, { name: "Tunde Secure", email: address, org: "Tunde Shop" });
  await page.goto("/settings/security");
  await page.getByRole("button", { name: "Turn on two-step login" }).click();
  await expect(page.getByAltText("QR code for your authenticator app")).toBeVisible();
  const secret = (await page.getByTestId("mfa-secret").textContent())!.trim();

  await page.getByLabel("6-digit code").fill(totp(secret));
  await page.getByRole("button", { name: "Confirm and turn on" }).click();
  const codes = page.getByRole("list", { name: "Backup codes" }).getByRole("listitem");
  await expect(codes).toHaveCount(10);
  const backup = (await codes.first().textContent())!.trim();
  await page.getByRole("button", { name: "I have saved them" }).click();
  await expect(page.getByText(/On · 10 backup code/)).toBeVisible();
  await expectNoSidewaysScroll(page);

  // Sign out and back in: a code is now required.
  await signOut(page);
  await signIn(page, address);
  await expect(page.getByRole("heading", { name: "Two-step login" })).toBeVisible();
  // Going straight to a page without the code does not work.
  await page.goto("/overview");
  await expect(page).toHaveURL(/\/login$/);

  // Wrong code, then a backup code.
  await signIn(page, address);
  await page.getByLabel("Code").fill("000000");
  await page.getByRole("button", { name: "Verify" }).click();
  await expect(errorBox(page)).toContainText("not correct");
  await page.getByLabel("Code").fill(backup);
  await page.getByRole("button", { name: "Verify" }).click();
  await expect(page).toHaveURL(/\/overview$/);
});

test("wrong password shows a plain message", async ({ page }) => {
  await signIn(page, email("nobody"));
  await expect(errorBox(page)).toHaveText("Email or password is incorrect");
});

test("signed-out visitors are sent to sign in", async ({ page }) => {
  for (const path of ["/overview", "/team", "/settings/security"]) {
    await page.goto(path);
    await expect(page).toHaveURL(/\/login$/);
  }
});
