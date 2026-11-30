import { chromium } from "@playwright/test";

// Use a blank page: this measures Chromium network state independently of
// Firebase, application clocks, test ordering, and external connectivity.
const browser = await chromium.launch();
try {
  const context = await browser.newContext();
  const page = await context.newPage();
  await page.evaluate(() => {
    window.networkEvents = [];
    for (const name of ["online", "offline"]) {
      window.addEventListener(name, () => window.networkEvents.push(name));
    }
  });
  const snapshot = () =>
    page.evaluate(() => ({
      online: navigator.onLine,
      events: [...window.networkEvents],
    }));
  const initial = await snapshot();
  const samples = [];
  for (const offline of [true, false]) {
    await context.setOffline(offline);
    const event = offline ? "offline" : "online";
    try {
      await page.waitForFunction(
        (type) => window.networkEvents.includes(type),
        event,
        { timeout: 3000 },
      );
    } catch (error) {
      if (error.name !== "TimeoutError") throw error;
    }
    samples.push(await snapshot());
  }
  console.log(
    JSON.stringify({ chromium: browser.version(), initial, samples }),
  );
} finally {
  await browser.close();
}
