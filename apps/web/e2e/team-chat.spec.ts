import { expect, test } from "@playwright/test";

import { email, expectNoSidewaysScroll, register } from "./helpers";

test("Team Chat: start a chat, pick someone with @, owner settings", async ({ page }) => {
  await register(page, { name: "Bisi Adeyemi", email: email("chat"), org: "Mama Put Kitchen" });
  await page.goto("/chat");
  await expect(page.getByRole("heading", { name: "Team Chat" })).toBeVisible();
  await page.getByRole("button", { name: "Start a chat" }).click();

  const box = page.getByLabel("Message your AI team");
  await box.click();
  await box.pressSequentially("@ama");
  const options = page.getByRole("option");
  await expect(options).toHaveCount(1);
  await expect(options.first()).toContainText("Amaka");
  await page.keyboard.press("Enter");
  await box.pressSequentially("write a blog intro");
  await expect(box).toHaveValue("@Amaka write a blog intro");

  // Without an AI key the team cannot answer; the reason is shown plainly.
  await page.getByRole("button", { name: "Send", exact: true }).click();
  await expect(page.getByText(/AI is not set up yet/)).toBeVisible();

  await page.getByRole("button", { name: "Settings" }).click();
  await expect(page.getByRole("heading", { name: "Team Chat settings" })).toBeVisible();
  await page.getByLabel(/Chidi/).uncheck();
  await page.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByText("Saved.")).toBeVisible();
  await expectNoSidewaysScroll(page);
});

test("Social accounts can be added by username", async ({ page }) => {
  await register(page, { name: "Bisi Adeyemi", email: email("social"), org: "Mama Put Kitchen" });
  await page.goto("/integrations");
  await page.getByLabel("Username or profile link").fill("https://www.instagram.com/MamaPut.Kitchen/");
  await page.getByRole("button", { name: "Add account" }).click();
  await expect(page.getByRole("link", { name: "@mamaput.kitchen" })).toBeVisible();
  await page.getByLabel("Platform").selectOption("x");
  await page.getByLabel("Username or profile link").fill("this_name_is_far_too_long");
  await page.getByRole("button", { name: "Add account" }).click();
  await expect(page.getByText(/doesn't look like a X \(Twitter\) username/)).toBeVisible();
});

test("sleeping server: the front page shows at once and its light turns ready", async ({ page }) => {
  let calls = 0;
  await page.route("**/api/health", async (route) => {
    calls += 1;
    if (calls <= 2) {
      await new Promise((r) => setTimeout(r, 1800));
      return route.fulfill({ status: 503, contentType: "text/html", body: "<html>host loading page</html>" });
    }
    return route.continue();
  });
  // A new visitor sees the front page straight away, while the server wakes.
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("A full marketing team");
  await expect(page.getByRole("heading", { name: "Meet your team", exact: true })).toBeVisible();
  await expect(page.getByText(/Waking up the server/).first()).toBeVisible({ timeout: 5_000 });
  await expect(page.getByText("host loading page")).toHaveCount(0);
  // One message only: the corner banner stays hidden behind the status light.
  await expect(page.getByText(/Connecting to the server/)).toHaveCount(0);
  // Once the server answers, the light turns green.
  await expect(page.getByText("Server ready").first()).toBeVisible({ timeout: 20_000 });
  // Sign in goes on to the login form, which shows the same light.
  await page.getByRole("link", { name: "Sign in" }).first().click();
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByLabel("Email")).toBeVisible();
  await expect(page.getByText("Server ready")).toBeVisible();
});

test("sleeping server: signed-in pages show our own wake-up screen, then the app", async ({ page }) => {
  await register(page, { name: "Bisi Adeyemi", email: email("wake"), org: "Mama Put Kitchen" });
  let calls = 0;
  await page.route("**/api/health", async (route) => {
    calls += 1;
    if (calls <= 2) {
      await new Promise((r) => setTimeout(r, 1800));
      return route.fulfill({ status: 503, contentType: "text/html", body: "<html>host loading page</html>" });
    }
    return route.continue();
  });
  // The server last answered long ago (it has gone back to sleep).
  await page.evaluate(() => sessionStorage.clear());
  await page.goto("/overview");
  await expect(page.getByRole("heading", { name: "Waking up your marketing team…" })).toBeVisible();
  await expect(page.getByText(/Connecting to the server/)).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible({ timeout: 20_000 });
});

test("installable on the home screen", async ({ page }) => {
  const res = await page.request.get("/manifest.webmanifest");
  const manifest = await res.json();
  expect(manifest.display).toBe("standalone");
  expect(manifest.start_url).toBe("/chat");
  expect((await page.request.get("/sw.js")).ok()).toBeTruthy();
  expect((await page.request.get("/icons/icon-512.png")).ok()).toBeTruthy();
});
