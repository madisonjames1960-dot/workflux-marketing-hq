import { expect, test } from "@playwright/test";

import { email, expectNoSidewaysScroll, register } from "./helpers";

test("brand protection: set up, report a fake site, close the case", async ({ page }) => {
  await register(page, { name: "Kola Owner", email: email("guard"), org: "Kola Foods" });
  await page.goto("/brand-protection");
  await expect(page.getByText("Add your website address below to start.")).toBeVisible();
  await page.getByLabel("Your website addresses (up to 5)").fill("https://www.kolafoods.ng");
  await page.getByRole("button", { name: "Add", exact: true }).first().click();
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText("Saved. The first check starts in about a minute.")).toBeVisible();
  await expect(page.getByText("The first check is waiting to run.")).toBeVisible();

  await page.getByLabel("Website address", { exact: true }).fill("https://kolafoods-promo.com/pay");
  await page.getByLabel("What did you notice? (optional)").fill("Sent to customers on WhatsApp");
  await page.getByRole("button", { name: "Report", exact: true }).click();
  await expect(page.getByText("Added to your findings.")).toBeVisible();
  // Shown safely: not a link, dots replaced.
  const finding = page.getByRole("button", { name: /kolafoods-promo\[\.\]com/ });
  await expect(finding).toBeVisible();
  await expect(page.getByRole("link", { name: /kolafoods-promo/ })).toHaveCount(0);
  await finding.click();
  await expect(page.getByText("Reported by your team")).toBeVisible();
  await page.getByRole("button", { name: "Mark: Reported" }).click();
  await expect(page.getByText("Marked as reported.")).toBeVisible();
  await expectNoSidewaysScroll(page);

  await page.goto("/ai-team");
  await expect(page.getByRole("link", { name: /Digital Supervisor/ })).toBeVisible();
});
