import { expect, test } from "@playwright/test";

import { email, expectNoSidewaysScroll, register } from "./helpers";

test("website health: set up, check, type the domain expiry date", async ({ page }) => {
  await register(page, { name: "Kola Owner", email: email("health"), org: "Kola Foods" });
  await page.goto("/brand-protection?tab=health");
  await expect(page.getByRole("tab", { name: "Website health" })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByText("Add your website first")).toBeVisible();
  await page.getByRole("button", { name: "Add my website address" }).click();

  // A name that can never exist on the internet, so the test needs no network.
  await page.getByLabel("Your website addresses (up to 5)").fill("kolafoods.invalid");
  await page.getByRole("button", { name: "Add", exact: true }).first().click();
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText("Saved. The first check starts in about a minute.")).toBeVisible();

  await page.getByRole("tab", { name: "Website health" }).click();
  await expect(page.getByText(/Safe checks only/)).toBeVisible();
  await page.getByRole("button", { name: "Check now" }).click();
  const result = page.getByTestId("health-kolafoods.invalid");
  await expect(result).toBeVisible({ timeout: 45_000 });
  await expect(result.getByText("Website online")).toBeVisible();
  await expect(result.getByText("This domain does not point to a public website.")).toBeVisible();
  await expect(result.getByText("Allowed senders (SPF)")).toBeVisible();

  // No public expiry date: the owner types it and gets reminders.
  const soon = new Date(Date.now() + 40 * 86_400_000).toISOString().slice(0, 10);
  await result.getByLabel("Domain expiry date (from your registrar)").fill(soon);
  await result.getByRole("button", { name: "Save date" }).click();
  await expect(page.getByText("Saved. You will be reminded 60, 30 and 7 days before.")).toBeVisible();
  await expect(result.getByText("40 days left")).toBeVisible();
  await expect(result.getByText(/date you entered/).first()).toBeVisible();
  await expectNoSidewaysScroll(page);
});
