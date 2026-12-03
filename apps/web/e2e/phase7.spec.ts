import { expect, test } from "@playwright/test";

import { email, expectNoSidewaysScroll, register } from "./helpers";

test("leads: add, move through the pipeline, log activity; public form creates a lead", async ({ page, browser }) => {
  await register(page, { name: "Gbenga Owner", email: email("crm"), org: "Gbenga Catering" });
  await page.goto("/leads");
  await page.getByRole("button", { name: "Add lead" }).click();
  await page.getByLabel("Name").fill("Mrs Adeyemi");
  await page.getByLabel("Phone").fill("0803 123 4567");
  await page.getByLabel("What do they want?").fill("Wedding catering for 200");
  await page.getByRole("button", { name: "Save lead" }).click();
  await page.getByRole("link", { name: /Mrs Adeyemi/ }).click();

  await page.getByLabel("Stage").selectOption("qualified");
  await page.getByLabel("Deal value (optional)").fill("1500000");
  await page.getByLabel("Currency").selectOption("NGN");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText("Saved.")).toBeVisible();
  await page.getByLabel("What happened?").fill("Called her, sending a quote tomorrow");
  await page.getByRole("button", { name: "Add to activity" }).click();
  await expect(page.locator("ol li", { hasText: "sending a quote" })).toBeVisible();
  await expect(page.locator("ol li", { hasText: "New → Qualified" })).toBeVisible();
  await expectNoSidewaysScroll(page);

  // The public form.
  await page.goto("/leads");
  await page.getByRole("button", { name: "Create my form" }).click();
  const link = page.getByRole("link", { name: /\/f\// });
  await expect(link).toBeVisible();
  const url = new URL((await link.getAttribute("href"))!);
  const visitor = await browser.newPage();
  await visitor.goto(url.pathname);
  await expect(visitor.getByRole("heading", { name: "Contact us" })).toBeVisible();
  await visitor.getByLabel("Your name").fill("Visitor Tola");
  await visitor.getByLabel("Phone or WhatsApp").fill("08099998888");
  await visitor.getByLabel("How can we help?").fill("Small chops for 50 people");
  await visitor.getByRole("checkbox").check();
  await visitor.getByRole("button", { name: "Send" }).click();
  await expect(visitor.getByText("Thank you! We will contact you soon.")).toBeVisible();
  await expectNoSidewaysScroll(visitor);
  await visitor.close();

  await page.reload();
  await page.getByRole("link", { name: /Visitor Tola/ }).click();
  await expect(page.getByText("Website form · added")).toBeVisible();
  await expect(page.getByText("agreed to marketing messages")).toBeVisible();
});

test("integrations: honest set-up state and webhook address rules", async ({ page }) => {
  await register(page, { name: "Hauwa Owner", email: email("integ"), org: "Hauwa Shop" });
  await page.goto("/integrations");
  await expect(page.getByText("Nothing connected yet.")).toBeVisible();
  await expect(page.getByText("Not available yet: the platform owner must add the Meta app keys first.")).toBeVisible();
  await page.getByLabel("Webhook address (https://…)").fill("https://localhost/hook");
  await page.getByRole("button", { name: "Connect webhook" }).click();
  await expect(page.getByText("Local addresses are not allowed")).toBeVisible();
  await page.goto("/social");
  await expect(page.getByText("Nothing is connected, so posts are not sent automatically.")).toBeVisible();
  await expectNoSidewaysScroll(page);
});
