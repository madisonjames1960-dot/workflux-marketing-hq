import { expect, test } from "@playwright/test";

import {
  confirmEmail,
  email,
  emailLink,
  errorBox,
  expectNoSidewaysScroll,
  PASSWORD,
  register,
  signIn,
  signOut,
  emailCode,
} from "./helpers";

test("sign up, invite a colleague, they join, roles show correctly", async ({ page, browser, isMobile }) => {
  const owner = email("owner");
  await register(page, { name: "Ada Owner", email: owner, org: "Bright Agency", agency: true });
  await expect(page.getByRole("heading", { name: "Welcome, Ada" })).toBeVisible();
  await expect(page.getByText("Please confirm your email address")).toBeVisible();
  await confirmEmail(page, owner);
  await page.goto("/overview");
  await expect(page.getByText("Please confirm your email address")).toHaveCount(0);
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
  await expect(page.getByText(`Invitation emailed to ${kemi}`)).toBeVisible();
  await expect(page.getByRole("heading", { name: "Open invitations" })).toBeVisible();

  // Kemi opens the link in a separate browser and creates her account.
  const kemiContext = await browser.newContext();
  const kemiPage = await kemiContext.newPage();
  await kemiPage.goto(await emailLink(kemi, "invite")); // the link from the invitation email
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
  const bola = email("bola");
  await register(page, { name: "Bola Owner", email: bola, org: "Bola Bakes" });
  await confirmEmail(page, bola);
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

test("two-step login by email: turn on, then password alone is not enough", async ({ page }) => {
  const address = email("mfa");
  await register(page, { name: "Tunde Secure", email: address, org: "Tunde Shop" });
  await confirmEmail(page, address);
  await page.goto("/settings/security");
  await page.getByRole("button", { name: "Turn on two-step login" }).click();
  await expect(page.getByText(/We emailed a 6-digit code to/)).toBeVisible();
  await page.getByLabel("Code from your email").fill(await emailCode(address));
  await page.getByRole("button", { name: "Turn on", exact: true }).click();
  await expect(page.getByText("Two-step login is on.")).toBeVisible();
  await expect(page.getByText(/Each time you sign in, we email a 6-digit code/)).toBeVisible();
  await expectNoSidewaysScroll(page);

  // Sign out and back in: a code is now required.
  await signOut(page);
  await signIn(page, address);
  await expect(page.getByRole("heading", { name: "Two-step login" })).toBeVisible();
  await expect(page.getByText(/We emailed a 6-digit code to/)).toBeVisible();
  // Going straight to a page without the code does not work.
  await page.goto("/overview");
  await expect(page).toHaveURL(/\/login$/);

  // Wrong code, then the emailed one. (Signing in again within 30 seconds sends no new
  // email; the code already sent keeps working.)
  await signIn(page, address);
  const code = await emailCode(address);
  await page.getByLabel("Code from your email").fill(code === "000000" ? "111111" : "000000");
  await page.getByRole("button", { name: "Verify" }).click();
  await expect(errorBox(page)).toContainText("not correct");
  await page.getByLabel("Code from your email").fill(code);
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

test("unconfirmed owner is asked to confirm before inviting", async ({ page }) => {
  await register(page, { name: "Uche New", email: email("uche"), org: "Uche Co" });
  await page.goto("/team");
  await expect(page.getByText("Confirm your own email address first")).toBeVisible();
  await expect(page.getByRole("button", { name: "Create invite" })).toBeDisabled();
});

test("forgot password: email link sets a new password and old one stops working", async ({ page }) => {
  const address = email("forgot");
  await register(page, { name: "Funke Forgetful", email: address, org: "Funke Foods" });
  await signOut(page);

  await page.getByRole("link", { name: "Forgot password?" }).click();
  await expect(page.getByRole("heading", { name: "Reset your password" })).toBeVisible();
  await page.getByLabel("Email").fill(address);
  await page.getByRole("button", { name: "Send reset link" }).click();
  await expect(page.getByText(/If an account uses that email/)).toBeVisible();

  await page.goto(await emailLink(address, "reset"));
  const newPassword = "Fresh-Start-Pass-77";
  await page.getByLabel("New password").fill(newPassword);
  await page.getByLabel("Type it again").fill(newPassword);
  await page.getByRole("button", { name: "Save new password" }).click();
  await expect(page.getByRole("heading", { name: "Password changed" })).toBeVisible();

  await signIn(page, address); // old password
  await expect(errorBox(page)).toHaveText("Email or password is incorrect");
  await page.getByLabel("Password").fill(newPassword);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/overview$/);
});

test("forgot password gives the same answer for unknown emails", async ({ page }) => {
  await page.goto("/forgot-password");
  await page.getByLabel("Email").fill(email("ghost"));
  await page.getByRole("button", { name: "Send reset link" }).click();
  await expect(page.getByText(/If an account uses that email/)).toBeVisible();
});
