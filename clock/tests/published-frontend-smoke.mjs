import assert from "node:assert/strict";
import { chromium, expect } from "@playwright/test";

const targets = new Map([
  ["staging", ["staging-klukka.irdn.is", "clock-api-staging.irdn.is"]],
  ["production", ["klukka.irdn.is", "clock-api.irdn.is"]],
]);
const target = targets.get(process.argv[2]);
assert.ok(target, "Select staging or production");
const [site, api] = target;
const origin = `https://${site}`;
const browser = await chromium.launch();
try {
  const context = await browser.newContext({ serviceWorkers: "block" });
  const page = await context.newPage();
  const pageErrors = [];
  page.on("pageerror", (error) => pageErrors.push(error.name));
  const response = await page.goto(origin, { waitUntil: "domcontentloaded" });
  assert.equal(response?.status(), 200);
  assert.equal(page.url(), `${origin}/`);
  await expect(page).toHaveTitle("VikesClock");
  await expect(page.getByPlaceholder("E-mail")).toBeVisible({ timeout: 20000 });
  await expect(
    page.getByRole("button", { name: "Innskrá", exact: true }),
  ).toBeVisible();
  const screens = page.getByRole("combobox");
  await expect(screens).toBeVisible({ timeout: 20000 });
  const choices = await screens.locator("option:not([disabled])").count();
  assert.ok(choices > 0, "Expected the public display list to load");
  await expect(screens).toHaveValue("");
  await expect(
    page.getByRole("button", { name: "Birta skjá" }),
  ).toBeDisabled();
  const health = await context.request.get(`https://${api}/v3/health`, {
    maxRedirects: 0,
    timeout: 10000,
  });
  assert.equal(health.status(), 200);
  assert.equal((await health.json()).status, "ok");
  assert.deepEqual(pageErrors, []);
  console.log(JSON.stringify({
    origin, chromium: browser.version(), choices, loginVisible: true,
    health: "ok", pageErrors,
  }));
} finally {
  await browser.close();
}
