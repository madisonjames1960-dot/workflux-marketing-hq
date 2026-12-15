import { expect, test } from "@playwright/test";

import { email, expectNoSidewaysScroll, register } from "./helpers";

// No real Monid calls here: a wrong-looking key is refused before anything is sent.
test("find new leads: asks for the business's own Monid key first", async ({ page }) => {
  await register(page, { name: "Ngozi Owner", email: email("finder"), org: "Finder Foods" });
  await page.goto("/leads?tab=find");
  await expect(page.getByRole("tab", { name: "Find new leads" })).toHaveAttribute("aria-selected", "true");
  await page.getByRole("link", { name: "Go to Integrations" }).click();

  await expect(page.getByRole("heading", { name: "Monid (find new leads)" })).toBeVisible();
  await page.getByLabel("Monid key").fill("sk_live_not_a_monid_key");
  await page.getByRole("button", { name: "Connect Monid" }).click();
  await expect(page.getByText("A Monid key starts with monid_live_")).toBeVisible();
  await expectNoSidewaysScroll(page);

  await page.goto("/ai-team/crm");
  await expect(page.getByRole("link", { name: "Find new leads" })).toHaveAttribute("href", "/leads?tab=find");
});
