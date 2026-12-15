import { expect, test } from "@playwright/test";

import { email, expectNoSidewaysScroll, register } from "./helpers";

async function addLead(page: import("@playwright/test").Page, name: string, address: string) {
  await page.goto("/leads");
  await page.getByRole("button", { name: "Add lead" }).click();
  await page.getByLabel("Name").fill(name);
  await page.getByLabel("Email").fill(address);
  await page.getByRole("button", { name: "Save lead" }).click();
  await page.getByRole("link", { name: new RegExp(name) }).click();
  await expect(page.getByRole("heading", { name })).toBeVisible();
}

test("Email & SMS: consent, tags, audiences and the do-not-contact list", async ({ page }) => {
  await register(page, { name: "Bisi Adeyemi", email: email("msg"), org: "Mama Put Kitchen" });

  // Ada agrees and gets a tag; Bola does not agree.
  await addLead(page, "Ada Obi", "ada@example.ng");
  await expect(page.getByText("Has not agreed")).toBeVisible();
  await expect(page.getByRole("button", { name: "Record consent" })).toBeDisabled();
  await page.getByLabel("This person told us they want to receive our messages.").check();
  await page.getByRole("button", { name: "Record consent" }).click();
  await expect(page.getByText(/Agreed on .* recorded by your team/)).toBeVisible();
  await page.getByLabel("Tags (optional)").fill("VIP, Lagos");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText("Saved.")).toBeVisible();
  await expect(page.getByRole("listitem").filter({ hasText: /^Marketing consent/ })).toContainText("Agreed to marketing messages");

  await addLead(page, "Bola Ade", "bola@example.ng");

  // Build an audience and watch the live count.
  await page.goto("/messaging");
  await expect(page.getByRole("heading", { name: "Email & SMS" })).toBeVisible();
  await page.getByRole("tab", { name: "Audiences" }).click();
  await expect(page.getByText("1 of your 2 leads agreed to receive messages")).toBeVisible();
  await page.getByRole("button", { name: "New audience" }).click();
  await page.getByLabel("Name").fill("VIP customers");
  await page.getByRole("button", { name: "VIP" }).click();
  await expect(page.getByTestId("reach-email")).toContainText("1 will receive it");
  await expect(page.getByTestId("reach-email")).toContainText("For example: Ada Obi");
  await page.getByRole("button", { name: "Save audience" }).click();
  await expect(page.getByText("Email 1 · SMS 0")).toBeVisible();

  // Put Ada on the do-not-contact list: the audience now reaches nobody by email.
  await page.getByRole("tab", { name: /Do-not-contact list/ }).click();
  await page.getByLabel("Email addresses").fill("ADA@example.ng\nnot an email");
  await page.getByRole("button", { name: "Add to do-not-contact list" }).click();
  await expect(page.getByText("Added 1. Not understood: not an email")).toBeVisible();
  await expect(page.getByText("ada@example.ng")).toBeVisible();
  await expect(page.getByText("Added by your team")).toBeVisible();

  await page.getByRole("tab", { name: "Audiences" }).click();
  await expect(page.getByText("Email 0 · SMS 0")).toBeVisible();
  await expectNoSidewaysScroll(page);

  // The lead page warns about it too.
  await page.goto("/leads");
  await page.getByRole("link", { name: /Ada Obi/ }).click();
  await expect(page.getByText("On your do-not-contact list for email")).toBeVisible();
  await expectNoSidewaysScroll(page);
});
