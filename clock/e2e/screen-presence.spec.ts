import { expect, type Page } from "@playwright/test";
import { SCREEN_HEARTBEAT_STALE_MS } from "../src/lib/screenPresence";
import { minimalPerimeterDisplay } from "../src/lib/venue.fixtures";
import {
  clearEmulatorData,
  emulatorFixture,
  ensureEmulatorUser,
  getOwnedScreenButton,
  loginWithEmulatorUser,
  test,
  TEST_LISTEN_PREFIX,
  TEST_LOCATION_LABEL,
  verifyServedEmulators,
} from "./fixtures/test-helpers";

const presencePath = `presence/${TEST_LISTEN_PREFIX}`;

async function presenceRows() {
  const raw = await emulatorFixture.database("GET", presencePath);
  if (raw === null) return {};
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    throw new Error("Expected a presence records map");
  }
  return raw as Record<string, unknown>;
}

async function openDisplay(page: Page, name: string) {
  await page.goto("/");
  await page.locator(".initial-screen-select").selectOption({
    label: `${TEST_LOCATION_LABEL} ${name}`,
  });
  await page.getByRole("button", { name: "Birta skjá" }).click();
}

test("counts one responding perimeter with twelve old rows and replaces its presence on repeated remote restarts", async ({
  page,
  browser,
  baseURL,
}) => {
  test.setTimeout(60_000);
  await clearEmulatorData();
  await ensureEmulatorUser();
  await emulatorFixture.database("PATCH", `locations/${TEST_LISTEN_PREFIX}`, {
    perimeterDisplay: minimalPerimeterDisplay,
  });
  const statePath = `states/${TEST_LISTEN_PREFIX}`;
  await emulatorFixture.database("PATCH", `${statePath}/match`, {
    homeTeamId: -1,
    awayTeamId: -1,
  });
  await emulatorFixture.database("PATCH", `${statePath}/controller`, {
    view: "match",
  });
  await emulatorFixture.database("PUT", `${statePath}/perimeter`, {
    enabled: true,
    state: "off",
    refreshToken: "baseline",
  });

  const displayContext = await browser.newContext({ baseURL });
  const displayPage = await displayContext.newPage();
  const staleKeys = Array.from(
    { length: 12 },
    (_, index) => `old-perimeter-${index}`,
  );
  const currentKeys = async () =>
    Object.keys(await presenceRows()).filter((key) => !staleKeys.includes(key));
  try {
    await verifyServedEmulators(displayPage);
    await openDisplay(displayPage, "Perimeter");
    await expect(displayPage.getByTestId("perimeter-canvas")).toBeVisible();
    await expect.poll(currentKeys).toHaveLength(1);
    let [previousKey] = await currentKeys();
    if (!previousKey) throw new Error("Expected a responding perimeter key");
    const original = (await presenceRows())[previousKey];
    expect(original).toMatchObject({
      displayKind: "perimeter",
      label: expect.stringMatching(/^Skjár /),
      resolution: expect.stringMatching(/^\d+x\d+$/),
      connectedAt: expect.any(Number),
    });
    const { connectedAt, label, resolution } = original as {
      connectedAt: number;
      label: string;
      resolution: string;
    };
    const oldTime = connectedAt - SCREEN_HEARTBEAT_STALE_MS - 60_000;
    const staleRows = Object.fromEntries(
      staleKeys.map((key, index) => [
        key,
        {
          displayKind: "perimeter",
          label,
          resolution,
          connectedAt: oldTime - index,
          ...(index !== 11 && { lastHeartbeat: oldTime }),
          ...(index === 0 && { error: "Old deck failure", errorAt: oldTime }),
        },
      ]),
    );
    await emulatorFixture.database("PATCH", presencePath, staleRows);

    await page.goto("/");
    await loginWithEmulatorUser(page);
    await expect(
      page.getByTitle(/^\d+ (skjár tengdur|skjáir tengdir)$/),
    ).toHaveAttribute("title", "1 skjár tengdur");
    await page.getByRole("button", { name: "Aftengjast skjá" }).click();
    await expect(getOwnedScreenButton(page)).toHaveAccessibleName(
      `${TEST_LOCATION_LABEL} Display 1 1 tengd`,
    );
    await page
      .getByRole("button", { name: `${TEST_LOCATION_LABEL} Perimeter` })
      .click();

    const reports = page.getByRole("region", { name: "Skjáarvillur" });
    const stale = reports.getByText("Ósvöruð (12)");
    await expect(reports.getByText("1 tengdur", { exact: true })).toBeVisible();
    await expect(stale).toBeVisible();
    await expect(reports.getByText(/Old deck failure/)).toBeHidden();
    await stale.click();
    await expect(
      reports.getByText(/Síðast tilkynnt villa: Old deck failure/),
    ).toBeVisible();
    await stale.click();

    for (let restart = 0; restart < 2; restart++) {
      await Promise.all([
        displayPage.waitForEvent("load"),
        page.getByRole("button", { name: "Endurræsa alla jaðarskjá" }).click(),
      ]);
      await expect(displayPage.getByTestId("perimeter-canvas")).toBeVisible();
      await expect
        .poll(async () => {
          const keys = await currentKeys();
          return keys.length === 1 && keys[0] !== previousKey;
        })
        .toBe(true);
      [previousKey] = await currentKeys();
      if (!previousKey) throw new Error("Expected a replacement perimeter key");
      expect((await presenceRows())[previousKey]).toMatchObject({
        displayKind: "perimeter",
        label,
        lastHeartbeat: expect.any(Number),
      });
      await expect(
        reports.getByText("1 tengdur", { exact: true }),
      ).toBeVisible();
    }

    await displayContext.close();
    await expect.poll(currentKeys).toEqual([]);
    await expect(reports.getByText("0 tengdir", { exact: true })).toBeVisible();
    await expect(reports.getByText(/Enginn jaðarskjár svarar/)).toBeVisible();
    const remaining = await presenceRows();
    expect(remaining).toEqual(staleRows);
  } finally {
    await displayContext.close();
    await emulatorFixture.database(
      "PATCH",
      presencePath,
      Object.fromEntries(staleKeys.map((key) => [key, null])),
    );
  }
});

// Let the emulator accept the real SDK registration, then lose its reply.
// Park the next socket until server-side onDisconnect removal is observable;
// otherwise late removal on the old socket could hide a resurrection bug.
test("removes a retired row even when the real SDK replays its unacknowledged registration", async ({
  page,
}) => {
  test.setTimeout(60_000);
  await clearEmulatorData();
  await emulatorFixture.database(
    "PATCH",
    `states/${TEST_LISTEN_PREFIX}/match`,
    { homeTeamId: -1, awayTeamId: -1 },
  );
  await emulatorFixture.database(
    "PATCH",
    `states/${TEST_LISTEN_PREFIX}/controller`,
    { view: "match" },
  );

  type Frame = {
    d?: { r?: number; a?: string; b?: { p?: string; d?: unknown; s?: string } };
  };
  let firstKey: string | undefined;
  let replayed = false;
  let cut: (() => Promise<void>) | undefined;
  let pauseReconnect = false;
  let resume!: () => void;
  const reconnect = new Promise<void>((resolve) => {
    resume = resolve;
  });

  await page.routeWebSocket(/^ws:\/\/127\.0\.0\.1:9000\//, async (socket) => {
    if (pauseReconnect) await reconnect;
    const server = socket.connectToServer();
    let holdRequest: number | undefined;
    socket.onMessage((message) => {
      const { d } = JSON.parse(String(message)) as Frame;
      const path = d?.b?.p?.replace(/^\//, "");
      if (d?.a === "p" && d.b?.d && path?.startsWith(`${presencePath}/`)) {
        const key = path.slice(presencePath.length + 1);
        if (firstKey === undefined) {
          firstKey = key;
          holdRequest = d.r;
        } else if (firstKey === key) {
          replayed = true;
        }
      }
      server.send(message);
    });
    server.onMessage((message) => {
      const { d } = JSON.parse(String(message)) as Frame;
      if (
        holdRequest !== undefined &&
        d?.r === holdRequest &&
        d.b?.s === "ok"
      ) {
        cut = async () => {
          await server.close({ code: 1000 });
          await socket.close({ code: 1000 });
        };
        return;
      }
      socket.send(message);
    });
  });

  await openDisplay(page, "Display 1");
  await expect.poll(() => Boolean(cut), { timeout: 15_000 }).toBe(true);
  if (!cut || !firstKey) {
    throw new Error(
      "Did not intercept the successful registration acknowledgement",
    );
  }
  const retiredKey = firstKey;
  expect(Object.keys(await presenceRows())).toEqual([retiredKey]);
  pauseReconnect = true;
  try {
    await cut();
    await expect
      .poll(async () => Object.keys(await presenceRows()))
      .toEqual([]);
  } finally {
    resume();
  }

  await expect.poll(() => replayed, { timeout: 15_000 }).toBe(true);
  await expect
    .poll(
      async () => {
        const keys = Object.keys(await presenceRows());
        return {
          count: keys.length,
          containsRetired: keys.includes(retiredKey),
        };
      },
      { timeout: 15_000 },
    )
    .toEqual({ count: 1, containsRetired: false });
  await page.getByRole("button", { name: "Aftengja skjá" }).click();
  await expect.poll(async () => Object.keys(await presenceRows())).toEqual([]);
});
