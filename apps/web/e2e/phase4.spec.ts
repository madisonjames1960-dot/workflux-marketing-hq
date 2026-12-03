import { expect, test } from "@playwright/test";

import { email, expectNoSidewaysScroll, register } from "./helpers";

test("AI team: eleven employees, settings, and honest 'not set up' state", async ({ page }) => {
  await register(page, { name: "Efe Owner", email: email("team"), org: "Efe Foods" });
  await page.goto("/ai-team");
  await expect(page.getByRole("heading", { name: "AI Employees" })).toBeVisible();
  await expect(page.locator("main li a")).toHaveCount(11);
  await expect(page.getByText("AI is not set up yet.")).toBeVisible();
  await expectNoSidewaysScroll(page);

  await page.getByRole("link", { name: /Social Media Manager/ }).click();
  await expect(page.getByRole("heading", { name: /Social Media Manager/ })).toBeVisible();
  // Without AI the form is shown but cannot be started.
  await expect(page.getByRole("button", { name: "Start" })).toBeDisabled();
  await page.getByRole("button", { name: "One-week content calendar" }).click();
  await expect(page.getByText("Seven days of posts")).toBeVisible();

  // Owner settings: standing instructions and switching off.
  await page.getByLabel("Standing instructions (optional)").fill("Always mention free delivery.");
  await page.getByRole("button", { name: "Save instructions" }).click();
  await expect(page.getByText("Saved.")).toBeVisible();
  await page.getByLabel(/is switched on for this workspace/).uncheck();
  await expect(page.getByText("This AI employee is switched off for this workspace.")).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Standing instructions (optional)")).toHaveValue("Always mention free delivery.");
  await expectNoSidewaysScroll(page);

  await page.goto("/ai-team");
  await expect(page.getByText("Switched off")).toBeVisible();
  await page.goto("/tasks");
  await expect(page.getByText("No AI work yet.")).toBeVisible();
});
