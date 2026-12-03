import { expect, test } from "@playwright/test";

import { email, expectNoSidewaysScroll, register } from "./helpers";

test("content goes through approval, scheduling and publishing", async ({ page }) => {
  await register(page, { name: "Funke Owner", email: email("content"), org: "Funke Foods" });

  // A campaign to put it in.
  await page.goto("/campaigns");
  await page.getByRole("button", { name: "New campaign" }).click();
  await page.getByLabel("Campaign name").fill("December Feast");
  await page.getByLabel("Goal").selectOption("sales");
  await page.getByRole("button", { name: /^Instagram/ }).click();
  await page.getByRole("button", { name: "Create campaign" }).click();
  await expect(page.getByRole("link", { name: /December Feast/ })).toBeVisible();

  // New content in the studio.
  await page.goto("/content");
  await page.getByRole("button", { name: "New content" }).click();
  await page.getByLabel("Title").fill("Amala Friday");
  await page.getByLabel("Text").fill("Hot amala every Friday!");
  await page.getByLabel("Campaign (optional)").selectOption({ label: "December Feast" });
  await page.getByRole("button", { name: "Create draft" }).click();
  await expect(page.getByRole("heading", { name: "Amala Friday" })).toBeVisible();

  await page.getByRole("button", { name: "Send for approval" }).click();
  await expect(page.getByText("Sent for approval.")).toBeVisible();

  // The approval centre: ask for a change.
  await page.goto("/approvals");
  await expect(page.getByRole("link", { name: "Amala Friday" })).toBeVisible();
  await page.getByPlaceholder("What should change?").fill("Add the price");
  await page.getByRole("button", { name: "Request changes" }).click();
  await expect(page.getByText("Nothing is waiting for approval.")).toBeVisible();

  // Fix it and send again, then approve on the content page.
  await page.goto("/content");
  await page.getByRole("tab", { name: /Changes requested/ }).click();
  await page.getByRole("link", { name: /Amala Friday/ }).click();
  await expect(page.getByText("Changes requested: Add the price")).toBeVisible();
  await page.getByLabel("Text", { exact: true }).fill("Hot amala every Friday! ₦3,500 a plate.");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Saved.")).toBeVisible();
  await page.getByRole("button", { name: "Send for approval" }).click();
  await page.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText("Approved.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Schedule" }).click();
  await expect(page.getByText("Scheduled.", { exact: true })).toBeVisible();
  await expectNoSidewaysScroll(page);

  // It shows on the calendar.
  await page.goto("/content");
  await page.getByRole("tab", { name: "Calendar" }).click();
  await expect(page.getByRole("link", { name: /Amala Friday/ })).toBeVisible();
  await page.getByRole("link", { name: /Amala Friday/ }).click();
  await page.getByRole("button", { name: "Mark as published" }).click();
  await expect(page.getByText("Marked as published.")).toBeVisible();
  for (const step of ["Sent for approval", "Changes requested", "Approved", "Scheduled", "Marked as published"]) {
    await expect(page.locator("ol li", { hasText: step }).first()).toBeVisible();
  }

  // The campaign lists it.
  await page.goto("/campaigns");
  await page.getByRole("link", { name: /December Feast/ }).click();
  await expect(page.getByRole("link", { name: /Amala Friday/ })).toBeVisible();

  await page.goto("/strategy");
  await expect(page.getByText("No plans saved yet.")).toBeVisible();
  await expectNoSidewaysScroll(page);
});
