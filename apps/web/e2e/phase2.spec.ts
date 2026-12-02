import { deflateSync } from "node:zlib";

import { expect, test } from "@playwright/test";

import { email, expectNoSidewaysScroll, register } from "./helpers";

/** A real 8x8 orange PNG, built in code so no test files are needed. */
function png(): Buffer {
  const crcTable = Array.from({ length: 256 }, (_, n) => {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    return c >>> 0;
  });
  const crc = (buf: Buffer) => {
    let c = 0xffffffff;
    for (const b of buf) c = crcTable[(c ^ b) & 0xff] ^ (c >>> 8);
    return (c ^ 0xffffffff) >>> 0;
  };
  const chunk = (type: string, data: Buffer) => {
    const len = Buffer.alloc(4);
    len.writeUInt32BE(data.length);
    const td = Buffer.concat([Buffer.from(type), data]);
    const c = Buffer.alloc(4);
    c.writeUInt32BE(crc(td));
    return Buffer.concat([len, td, c]);
  };
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(8, 0);
  ihdr.writeUInt32BE(8, 4);
  ihdr[8] = 8;
  ihdr[9] = 2;
  const row = Buffer.concat([Buffer.from([0]), Buffer.from(Array(8).fill([194, 65, 12]).flat())]);
  const raw = Buffer.concat(Array(8).fill(row));
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", ihdr),
    chunk("IDAT", deflateSync(raw)),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

async function next(page: import("@playwright/test").Page, stepTitle: RegExp) {
  // Named step, so a failure report says exactly which wizard step stopped.
  await test.step(`save and go to ${stepTitle.source}`, async () => {
    const button = page.getByRole("button", { name: "Save and continue" });
    await expect(button).toBeEnabled();
    if (process.env.E2E_DEBUG_LAYOUT) {
      for (let i = 0; i < 5; i++) {
        const box = await button.boundingBox();
        const info = await page.evaluate(() => ({ y: window.scrollY, h: document.documentElement.scrollHeight, vh: window.innerHeight, w: document.documentElement.scrollWidth }));
        console.log("LAYOUT", i, JSON.stringify(box), JSON.stringify(info));
        await page.waitForTimeout(200);
      }
    }
    await button.click();
    await expect(page.getByRole("heading", { name: stepTitle })).toBeVisible({ timeout: 15_000 });
  });
}

test("onboarding wizard saves each step, resumes, and finishes", async ({ page }) => {
  await register(page, { name: "Ada Owner", email: email("onb"), org: "Mama Put Kitchen" });
  await expect(page.getByText("Your business profile is 0% complete.")).toBeVisible();
  await page.getByRole("link", { name: "Start onboarding" }).click();

  await expect(page.getByRole("heading", { name: /Step 1 of 8/ })).toBeVisible();
  await page.getByLabel("Business name").fill("Mama Put Kitchen");
  await page.getByLabel("Industry").selectOption("food_restaurants");
  await page.getByLabel("What does your business do?").fill("Home-style Nigerian food in Ibadan.");
  await next(page, /Step 2 of 8/);
  await page.getByLabel("Where are you based?").fill("Ibadan, Nigeria");
  await page.getByLabel("Where do you sell?").fill("Lagos");
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByRole("button", { name: "Remove Lagos" })).toBeVisible();
  await next(page, /Step 3 of 8/);

  // Leave and come back: earlier answers are kept and we resume at step 3.
  await page.goto("/overview");
  await page.getByRole("link", { name: "Continue onboarding" }).click();
  await expect(page.getByRole("heading", { name: /Step 3 of 8/ })).toBeVisible();

  await page.getByLabel("Product or service 1").fill("Amala and ewedu");
  await page.getByLabel("Price (optional)").fill("₦3,500");
  await next(page, /Step 4 of 8/);
  await page.getByLabel("Who are your customers?").fill("Office workers who want home food at lunch");
  await page.getByRole("button", { name: "25–34" }).click();
  await next(page, /Step 5 of 8/);
  await next(page, /Step 6 of 8/); // competitors are optional
  // The industry suggestions are marked; pick a goal and two channels.
  await page.getByRole("button", { name: /^Sell more/ }).click();
  await page.getByRole("button", { name: /^Instagram/ }).click();
  await page.getByRole("button", { name: /^WhatsApp/ }).click();
  await expect(page.getByRole("button", { name: /^Instagram/ })).toHaveAttribute("aria-pressed", "true");
  await next(page, /Step 7 of 8/);
  await page.getByLabel("Monthly marketing budget (optional)").fill("150000");
  await page.getByLabel("Currency").selectOption("NGN");
  await next(page, /Step 8 of 8/);

  // Competitors were skipped (optional), so 6 of 7 items are done.
  await expect(page.getByText("Progress:")).toContainText("86%");
  await expectNoSidewaysScroll(page);
  await page.getByRole("button", { name: "Finish onboarding" }).click();
  await expect(page).toHaveURL(/\/brand\?welcome=1$/);
  await expect(page.getByText("Onboarding complete.")).toBeVisible();
});

test("finish is blocked until required steps are done", async ({ page }) => {
  await register(page, { name: "Bo Owner", email: email("onb2"), org: "Half Done Ltd" });
  await page.goto("/onboarding");
  await page.getByRole("button", { name: /8\. Finish/ }).click();
  await expect(page.getByRole("button", { name: "Finish onboarding" })).toBeDisabled();
});

test("brand centre: identity, logo upload, knowledge approval and guide", async ({ page }) => {
  await register(page, { name: "Chi Owner", email: email("brand"), org: "Sparkle Fix" });
  await page.goto("/brand");
  await expect(page.getByRole("heading", { name: "Brand Centre" })).toBeVisible();

  // Identity with the brand builder.
  await page.getByRole("button", { name: /No — help me build my brand/ }).click();
  await page.getByRole("button", { name: "Fill empty fields with suggestions" }).click();
  await expect(page.getByText("Suggestions added to empty fields.")).toBeVisible();
  await page.getByLabel("Tagline").fill("Clean homes, happy lives");
  await page.getByRole("button", { name: "Save brand" }).click();
  await expect(page.getByText("Brand saved.")).toBeVisible();

  // Logo upload becomes the main logo automatically.
  await page.getByRole("tab", { name: /Files/ }).click();
  await page.locator("#asset-file").setInputFiles({ name: "logo.png", mimeType: "image/png", buffer: png() });
  await expect(page.getByText("logo.png uploaded.")).toBeVisible();
  await expect(page.getByText("Main logo")).toBeVisible();
  const img = page.getByRole("img", { name: "logo.png" });
  await expect(img).toBeVisible();
  expect(await img.evaluate((el: HTMLImageElement) => el.naturalWidth)).toBe(8);

  // A fake image (a web page renamed .png) is refused with a plain message.
  await page.locator("#asset-file").setInputFiles({ name: "evil.png", mimeType: "image/png", buffer: Buffer.from("<html><script>x()</script></html>") });
  await expect(page.getByText("Images must be PNG, JPG or WebP")).toBeVisible();

  // Knowledge: paste text, it waits for approval, approve, then search.
  await page.getByRole("tab", { name: /Knowledge/ }).click();
  await page.getByRole("button", { name: "Type or paste text" }).click();
  await page.getByLabel("Title").fill("Price list");
  await page.getByLabel("Text", { exact: true }).fill("Deep cleaning for a 3-bedroom flat costs 45,000 naira. We also clean offices.");
  await page.getByRole("button", { name: "Add text" }).click();
  await expect(page.getByText("Waiting for approval")).toBeVisible();
  await page.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText("Approved — AI can use it")).toBeVisible();
  await page.getByPlaceholder("Search your knowledge…").fill("offices");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.getByRole("heading", { name: "1 result" })).toBeVisible();
  await expect(page.locator("mark", { hasText: "offices" })).toBeVisible();

  // Brand guide pulls everything together.
  await page.getByRole("tab", { name: "Brand guide" }).click();
  await expect(page.getByText("Clean homes, happy lives")).toBeVisible();
  await expect(page.getByRole("img", { name: "Logo" })).toBeVisible();
  await expectNoSidewaysScroll(page);
});

test("agency keeps each client's brand separate", async ({ page }) => {
  await register(page, { name: "Dee Boss", email: email("agency"), org: "Bright Agency", agency: true });
  await page.goto("/brand");
  await page.getByLabel("Tagline").fill("Agency tagline");
  await page.getByRole("button", { name: "Save brand" }).click();
  await expect(page.getByText("Brand saved.")).toBeVisible();

  await page.getByLabel("Client:").selectOption("__new");
  await page.getByLabel("Client name").fill("Amala Ibadan");
  await page.getByRole("button", { name: "Add client" }).click();
  await expect(page.getByLabel("Client:")).toHaveValue(/[0-9a-f-]{36}/);
  await expect(page.getByLabel("Tagline")).toHaveValue("");
  await page.getByLabel("Tagline").fill("Taste of Ibadan");
  await page.getByRole("button", { name: "Save brand" }).click();
  await expect(page.getByText("Brand saved.")).toBeVisible();

  await page.getByLabel("Client:").selectOption({ label: "Agency HQ (your agency)" });
  await expect(page.getByLabel("Tagline")).toHaveValue("Agency tagline");
  await expectNoSidewaysScroll(page);
});
