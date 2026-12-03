import { expect, test } from "@playwright/test";

import { email, expectNoSidewaysScroll, register } from "./helpers";

test("analytics counts real records and keeps typed-in channel numbers", async ({ page }) => {
  await register(page, { name: "Ife Owner", email: email("stats"), org: "Ife Bakery" });
  await page.goto("/leads");
  await page.getByRole("button", { name: "Add lead" }).click();
  await page.getByLabel("Name").fill("Mr Bello");
  await page.getByLabel("Phone").fill("08031112233");
  await page.getByLabel("Where did they come from?").selectOption("instagram");
  await page.getByRole("button", { name: "Save lead" }).click();
  await expect(page.getByRole("link", { name: /Mr Bello/ })).toBeVisible();

  await page.goto("/analytics");
  await expect(page.getByRole("heading", { name: "Analytics and Reports" })).toBeVisible();
  const newLeads = page.locator("div", { has: page.getByText("New leads", { exact: true }) }).locator("p.text-2xl").first();
  await expect(newLeads).toHaveText("1");
  await expect(page.getByTitle("Instagram: 1")).toBeVisible();
  await page.getByRole("button", { name: "Show as table" }).first().click();
  await expect(page.getByRole("columnheader", { name: "Week starting" })).toBeVisible();

  await page.getByLabel("Followers").fill("1250");
  await page.getByLabel("Reach").fill("9800");
  await page.getByRole("button", { name: "Save numbers" }).click();
  await expect(page.getByText("Saved.")).toBeVisible();
  await expect(page.getByRole("cell", { name: "9,800" })).toBeVisible();
  await expectNoSidewaysScroll(page);
});
