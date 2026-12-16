import { expect, test } from "@playwright/test";

import { email, expectNoSidewaysScroll, register } from "./helpers";

test("billing: a new account starts a 14-day free trial and sees the plans", async ({ page }) => {
  await register(page, { name: "Kemi Owner", email: email("billing"), org: "Kemi Bakes" });

  // Nothing nags during most of the trial.
  await expect(page.getByText(/view-only/)).toHaveCount(0);

  // The sidebar link is there for everyone (on phones it sits behind the menu button).
  await expect(page.locator('a[href="/billing"]').first()).toBeAttached();
  await page.goto("/billing");
  await expect(page.getByRole("heading", { name: "Billing", level: 1 })).toBeVisible();
  await expect(page.getByText(/Free trial: 1[34] days left/)).toBeVisible();

  await expect(page.getByTestId("plan-starter")).toContainText("₦15,000");
  await expect(page.getByTestId("plan-growth")).toContainText("₦25,000");
  await expect(page.getByTestId("plan-business")).toContainText("₦35,000");
  await expect(page.getByTestId("plan-business")).toContainText("Unlimited people");

  await page.getByRole("radio", { name: "Yearly" }).click();
  await expect(page.getByTestId("plan-starter")).toContainText("₦165,000");
  await expect(page.getByTestId("plan-starter")).toContainText("/ year");

  // The test backend has no Paystack key, so paying is switched off and says so plainly.
  await expect(page.getByText("Online payment is not set up yet. Please try again later.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Choose Starter" })).toBeDisabled();

  // Customers never see the platform admin page.
  await expect(page.getByRole("link", { name: "Customers and trials" })).toHaveCount(0);
  await expectNoSidewaysScroll(page);
});
