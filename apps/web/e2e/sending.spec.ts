import { expect, test, type Page } from "@playwright/test";

import { email, expectNoSidewaysScroll, register } from "./helpers";

async function approvedCampaign(page: Page) {
  await page.goto("/leads");
  await page.getByRole("button", { name: "Add lead" }).click();
  await page.getByLabel("Name").fill("Ada Obi");
  await page.getByLabel("Email").fill("ada@example.ng");
  await page.getByRole("button", { name: "Save lead" }).click();
  await page.getByRole("link", { name: /Ada Obi/ }).click();
  await page.getByLabel("This person told us they want to receive our messages.").check();
  await page.getByRole("button", { name: "Record consent" }).click();
  await expect(page.getByText("Consent recorded.")).toBeVisible();

  // A sending account whose server cannot be found (no real email leaves the test).
  await page.goto("/messaging");
  await page.getByRole("tab", { name: "Sending accounts" }).click();
  await page.getByRole("button", { name: "Add email account" }).click();
  await page.getByLabel("Sender email").fill("hello@mamaput.ng");
  await page.getByLabel("Server").fill("smtp.mamaput.invalid");
  await page.getByLabel("Username").fill("hello@mamaput.ng");
  await page.getByLabel("Password").fill("app-password");
  await page.getByRole("button", { name: "Save account" }).click();
  await expect(page.getByText("Not tested yet")).toBeVisible();

  await page.getByRole("tab", { name: "Audiences" }).click();
  await page.getByRole("button", { name: "New audience" }).click();
  await page.getByLabel("Name").fill("Everyone");
  await page.getByRole("button", { name: "Save audience" }).click();
  await expect(page.getByText("Email 1 · SMS 0")).toBeVisible();

  await page.getByRole("tab", { name: "Campaigns" }).click();
  await page.getByRole("button", { name: "New campaign" }).click();
  await page.getByLabel("Campaign name").fill("December offer");
  await page.getByRole("button", { name: "Create and write" }).click();
  await page.getByLabel("Who gets it").selectOption({ label: "Everyone (1 can get email)" });
  await page.getByLabel("Subject").fill("20% off");
  await page.getByLabel("Email text").fill("Hi {{first_name|there}}, order at https://mamaput.ng");
  await expect(page.getByText("1 person will get it.")).toBeVisible();
  await page.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByRole("heading", { name: "Send" })).toBeVisible();
}

test("schedule, then remove the schedule", async ({ page }) => {
  await register(page, { name: "Bisi Adeyemi", email: email("sched"), org: "Mama Put Kitchen" });
  await approvedCampaign(page);
  await page.getByLabel("Schedule for later").check();
  await page.getByRole("button", { name: "Schedule…" }).click();
  await page.getByRole("button", { name: "Yes, schedule it" }).click();
  await expect(page.getByText("Scheduled", { exact: true }).first()).toBeVisible();
  await expect(page.getByText(/Scheduled for .*It starts by itself/)).toBeVisible();
  await page.getByRole("button", { name: "Remove schedule" }).click();
  await page.getByRole("button", { name: "Yes, remove the schedule" }).click();
  await expect(page.getByRole("heading", { name: "Send" })).toBeVisible();
  await expect(page.getByText("Schedule removed")).toBeVisible();
  await expectNoSidewaysScroll(page);
});

test("send now: a broken account pauses sending with a clear reason, then stop", async ({ page }) => {
  await register(page, { name: "Bisi Adeyemi", email: email("send"), org: "Mama Put Kitchen" });
  await approvedCampaign(page);
  await page.getByRole("button", { name: "Send now…" }).click();
  await expect(page.getByText("Send this email to 1 people now?")).toBeVisible();
  await page.getByRole("button", { name: "Yes, send now" }).click();
  // The background worker starts it; the account's server does not exist, so it waits.
  await expect(page.getByText(/Your sending account has a problem: The server .smtp\.mamaput\.invalid. could not be found/)).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/1 still to send/)).toBeVisible();
  await page.getByRole("button", { name: "Stop sending" }).click();
  await page.getByRole("button", { name: "Yes, stop sending" }).click();
  await expect(page.getByText("Stopped", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "See skipped" }).click();
  await expect(page.getByTestId("rows-skipped").getByText("Cancelled")).toBeVisible();
});

test("unsubscribe page", async ({ page }) => {
  let done = false;
  await page.route("**/api/public/u/**", async (route) => {
    if (route.request().method() === "POST") done = true;
    await route.fulfill({ json: { business: "Mama Put Kitchen", unsubscribed: done } });
  });
  await page.goto("/u/abc.def");
  await expect(page.getByRole("heading", { name: "Unsubscribe?" })).toBeVisible();
  await expect(page.getByText("Stop getting marketing messages from Mama Put Kitchen.")).toBeVisible();
  await page.getByRole("button", { name: "Unsubscribe" }).click();
  await expect(page.getByRole("heading", { name: "You are unsubscribed" })).toBeVisible();
  await expectNoSidewaysScroll(page);
});
