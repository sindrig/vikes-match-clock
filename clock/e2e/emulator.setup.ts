import { expect, test } from "@playwright/test";

import { checkEmulatorReadiness } from "./fixtures/emulator-readiness";

test("Database, Auth, Storage and listUsers are ready", async ({ request }) => {
  test.setTimeout(120000);
  await expect(() => checkEmulatorReadiness(request)).toPass({
    timeout: 110000,
    intervals: [1000],
  });
});
