import { expect, test } from "@playwright/test";

import { email, expectNoSidewaysScroll, register } from "./helpers";

test("sending accounts: add SMTP, test it, add a backup, backup takes over", async ({ page }) => {
  await register(page, { name: "Bisi Adeyemi", email: email("send"), org: "Mama Put Kitchen" });
  await page.goto("/messaging");
  await page.getByRole("tab", { name: "Sending accounts" }).click();
  await expect(page.getByText("No email account yet.")).toBeVisible();
  await expect(page.getByText("Add your main account first.")).toHaveCount(2); // email and SMS

  // Main account: SMTP, filled in with the quick-fill list.
  await page.getByRole("button", { name: "Add email account" }).click();
  await page.getByLabel("Sender name").fill("Mama Put Kitchen");
  await page.getByLabel("Sender email").fill("mamaput@gmail.com");
  await page.getByLabel("Quick fill (optional)").selectOption("Zoho Mail");
  await expect(page.getByLabel("Server")).toHaveValue("smtp.zoho.com");
  await expect(page.getByLabel("Port")).toHaveValue("465");
  // A server name that can never exist, so the test needs no real mail server.
  await page.getByLabel("Server").fill("smtp.mamaput.invalid");
  await page.getByLabel("Username").fill("hello@mamaput.ng");
  await page.getByLabel("Password").fill("app-password-123");
  await page.getByRole("button", { name: "Save account" }).click();

  const main = page.getByTestId("email-account-primary");
  await expect(main.getByText("Not tested yet")).toBeVisible();
  await expect(main.getByText("Mama Put Kitchen <mamaput@gmail.com>")).toBeVisible();
  await expect(main.getByText(/Free mailboxes/)).toBeVisible();
  await expect(main.getByText(/different domain/)).toBeVisible();
  await expect(page.getByText("app-password-123")).toHaveCount(0);

  await main.getByRole("button", { name: "Test connection" }).click();
  await expect(main.getByText(/could not be found/)).toBeVisible({ timeout: 20_000 });
  await expect(main.getByText("Problem")).toBeVisible();

  // Editing keeps the saved password when the box is left empty.
  await main.getByRole("button", { name: "Edit" }).click();
  await expect(page.getByLabel("Password")).toHaveAttribute("placeholder", "Saved (leave empty to keep)");
  await page.getByLabel("Sender email").fill("hello@mamaput.ng");
  await page.getByRole("button", { name: "Save account" }).click();
  await expect(main.getByText("Saved. Now test it.")).toBeVisible();
  await expect(main.getByText(/Free mailboxes/)).toHaveCount(0);

  // Backup: any HTTP email API; private addresses are refused.
  await page.getByRole("button", { name: "Add backup account" }).click();
  await page.getByRole("button", { name: "HTTP API", exact: true }).click();
  await page.getByLabel("Sender email").fill("hello@mamaput.ng");
  await page.getByLabel("API address").fill("https://localhost/send");
  await page.getByRole("button", { name: "Save account" }).click();
  await expect(page.getByText(/Local addresses are not allowed/)).toBeVisible();
  await page.getByRole("button", { name: "Resend", exact: true }).click();
  await page.getByLabel("Resend API key").fill("re_test_key");
  await page.getByRole("button", { name: "Save account" }).click();
  await expect(page.getByTestId("email-account-backup").getByText("Resend")).toBeVisible();
  await expectNoSidewaysScroll(page);

  // Removing the main account: the backup takes over.
  await main.getByRole("button", { name: "Remove" }).click();
  await main.getByRole("button", { name: "Yes, remove" }).click();
  await expect(page.getByTestId("email-account-primary").getByText("Resend")).toBeVisible();
  await expect(page.getByText("No backup yet (optional).")).toBeVisible();
});

test("SMS account: Twilio with a local sender, and a test SMS needs a number", async ({ page }) => {
  await register(page, { name: "Bisi Adeyemi", email: email("sms"), org: "Mama Put Kitchen" });
  await page.goto("/messaging");
  await page.getByRole("tab", { name: "Sending accounts" }).click();
  await page.getByRole("button", { name: "Add SMS account" }).click();
  await page.getByLabel("Sender").fill("Mama Put Kitchen");
  await page.getByLabel("Account SID").fill("AC" + "a".repeat(32));
  await page.getByLabel("Auth Token").fill("b".repeat(32));
  await page.getByRole("button", { name: "Save account" }).click();
  await expect(page.getByText(/sender name of up to 11 letters/)).toBeVisible();
  await page.getByLabel("Sender").fill("0809 000 1111");
  await page.getByRole("button", { name: "Save account" }).click();

  const card = page.getByTestId("sms-account-primary");
  await expect(card.getByText("Twilio", { exact: true })).toBeVisible();
  await expect(card.getByTestId("reply-link")).toContainText("Let people reply STOP");
  await expect(card.getByLabel("Link for incoming SMS")).toHaveValue(/\/api\/public\/sms\/twilio\//);
  await expect(card.getByText("+2348090001111")).toBeVisible();
  await expect(page.getByText("b".repeat(32))).toHaveCount(0);
  await expect(card.getByRole("button", { name: "Send a test SMS" })).toBeDisabled();
  await card.getByLabel("Phone for a test SMS").fill("0803 123 4567");
  await expect(card.getByRole("button", { name: "Send a test SMS" })).toBeEnabled();

  // Backup: another SMS company, with its key inside the message data and a fixed field.
  await page.getByRole("button", { name: "Add backup account" }).last().click();
  await page.getByRole("button", { name: "Other SMS company (HTTP API)" }).click();
  await page.getByLabel("API address").fill("http://not-secure.example/sms");
  await page.getByLabel("Where does the API key go?").selectOption("body");
  await page.getByLabel("Key field name").fill("api_key");
  await page.getByRole("button", { name: "Add a fixed field" }).click();
  await page.getByLabel("Name", { exact: true }).fill("type");
  await page.getByLabel("Value", { exact: true }).fill("plain");
  await page.getByRole("button", { name: "Save account" }).click();
  await expect(page.getByText(/must start with https/)).toBeVisible();
  await expectNoSidewaysScroll(page);
});
