import { expect, test, type Page } from "@playwright/test";

import { email, expectNoSidewaysScroll, register } from "./helpers";

async function addLeadWithConsent(page: Page, name: string, address: string) {
  await page.goto("/leads");
  await page.getByRole("button", { name: "Add lead" }).click();
  await page.getByLabel("Name").fill(name);
  await page.getByLabel("Email").fill(address);
  await page.getByLabel("Phone").fill("0803 123 4567");
  await page.getByRole("button", { name: "Save lead" }).click();
  await page.getByRole("link", { name: new RegExp(name) }).click();
  await page.getByLabel("This person told us they want to receive our messages.").check();
  await page.getByRole("button", { name: "Record consent" }).click();
  await expect(page.getByText("Consent recorded.")).toBeVisible();
}

test("campaign builder: write with auto-fill, preview for real people, approve", async ({ page }) => {
  await register(page, { name: "Bisi Adeyemi", email: email("camp"), org: "Mama Put Kitchen" });
  await addLeadWithConsent(page, "Ada Obi", "ada@example.ng");

  await page.goto("/messaging");
  await page.getByRole("tab", { name: "Audiences" }).click();
  await page.getByRole("button", { name: "New audience" }).click();
  await page.getByLabel("Name").fill("Everyone");
  await page.getByRole("button", { name: "Save audience" }).click();
  await expect(page.getByText("Email 1 · SMS 1")).toBeVisible();

  // New campaign.
  await page.getByRole("tab", { name: "Campaigns" }).click();
  await page.getByRole("button", { name: "New campaign" }).click();
  await page.getByLabel("Campaign name").fill("December offer");
  await page.getByRole("button", { name: "Create and write" }).click();
  await expect(page.getByRole("heading", { name: "December offer" })).toBeVisible();
  await expect(page.getByText("Choose who should get it (an audience).")).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve" })).toBeDisabled();

  // Write it, with auto-fill.
  await page.getByLabel("Who gets it").selectOption({ label: "Everyone (1 can get email)" });
  await page.getByLabel("Subject").fill("{{first_name|Friend}}, 20% off jollof");
  await page.getByLabel("Email text").fill("Hi ");
  await page.getByRole("button", { name: "First name", exact: true }).click();
  await page.getByLabel("Email text").press("End");
  await page.getByLabel("Email text").pressSequentially(", order at https://mamaput.ng/menu");
  await expect(page.getByLabel("Email text")).toHaveValue("Hi {{first_name|there}}, order at https://mamaput.ng/menu");
  await expect(page.getByTestId("preview-subject")).toHaveText("Ada, 20% off jollof");
  await expect(page.getByText("1 person will get it.")).toBeVisible();
  const frame = page.frameLocator('iframe[title="Email as Ada Obi will see it"]');
  await expect(frame.getByText("Hi Ada, order at")).toBeVisible();
  await expect(frame.getByRole("link", { name: "https://mamaput.ng/menu" })).toBeVisible();
  await expect(frame.getByText(/agreed to hear from Mama Put Kitchen/)).toBeVisible();

  // A typo in a field is caught before anything can be approved.
  await page.getByLabel("Subject").fill("{{frist_name}}, 20% off");
  await expect(page.getByText(/is not a known field/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve" })).toBeDisabled();
  await page.getByLabel("Subject").fill("{{first_name|Friend}}, 20% off jollof");

  // AI is not set up in this test: the reason is shown plainly.
  await page.getByRole("button", { name: "✨ Write with AI" }).click();
  await page.getByLabel("What is it about?").fill("20% off jollof this weekend");
  await page.getByRole("button", { name: "Write it" }).click();
  await expect(page.getByText(/AI is not set up/)).toBeVisible();
  await page.getByRole("button", { name: "Close" }).click();

  // Approve (owners can approve directly). Saving happens first.
  await page.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText("Approved.", { exact: true })).toBeVisible();
  await expect(page.getByText("Approved", { exact: true }).first()).toBeVisible();

  // Changing the message needs approval again.
  await page.getByLabel("Email text").fill("Hi {{first_name|there}}, new price at https://mamaput.ng/menu");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Draft", { exact: true })).toBeVisible();
  await expect(page.getByText("Edited after review (needs approval again)")).toBeVisible();

  // SMS: opt-out line and length shown.
  await page.getByRole("button", { name: "SMS", exact: true }).click();
  await page.getByLabel("SMS text").fill("Hi {{first_name|there}}, jollof tray now ₦2,500");
  await expect(page.getByTestId("sms-bubble")).toHaveText("Hi Ada, jollof tray now ₦2,500 Reply STOP to opt out.");
  await expect(page.getByText(/1 SMS part per person \(Unicode\)/)).toBeVisible();
  await expect(page.getByText(/These characters make each SMS part shorter/)).toBeVisible();
  await expectNoSidewaysScroll(page);
});
