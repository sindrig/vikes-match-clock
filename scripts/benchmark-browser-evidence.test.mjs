import assert from "node:assert/strict";
import test from "node:test";

import { comparePair, testIdentity } from "./benchmark-browser-evidence.mjs";

const origin = {
  repository: "example/clock",
  sha: "a".repeat(40),
  runId: "123",
  attempt: "2",
};

function pair() {
  const passed = {
    file: "e2e/clock.spec.ts",
    id: testIdentity("clock"),
    line: 20,
    column: 3,
    repeat: 0,
    expected: "passed",
    outcome: "expected",
    attempts: [{ retry: 0, status: "passed" }],
  };
  const skipped = {
    ...passed,
    id: testIdentity("details"),
    line: 32,
    expected: "skipped",
    outcome: "skipped",
    attempts: [],
  };
  const system = {
    used: [
      {
        familyName: "Fixture Sans",
        postScriptName: "FixtureSans",
        isCustomFont: false,
        glyphCount: 19,
      },
    ],
  };
  const bundled = (weight) => ({
    loaded: true,
    sha256: testIdentity(weight),
    used: [
      {
        familyName: "Fixture Bundle",
        postScriptName: `Fixture${weight}`,
        isCustomFont: true,
        glyphCount: 19,
      },
    ],
  });
  const renderer = (version) => ({
    version,
    vendor: "Browser",
    renderer: "WebGL",
    unmasked: { vendor: "Vendor", renderer: "Fixture Renderer" },
    maxTextureSize: 8192,
  });
  const timing = { ms: 100, exitCode: 0 };
  const stock = {
    origin: {
      ...origin,
      schema: 2,
      variant: "ubuntu-install",
      image: `mcr.microsoft.com/playwright@sha256:${"b".repeat(64)}`,
      runner: { os: "ubuntu24", version: "20261122.1.0", arch: "x64" },
    },
    cache: { browserCache: "empty", aptCache: "unknown", osCache: "unknown" },
    first: { ...timing, ms: 500 },
    warm: timing,
    provision: timing,
    prepare: timing,
    check: timing,
    playwright: { status: "passed", errors: 0, cases: [passed, skipped] },
    rules: {
      status: "passed",
      errors: 0,
      suites: [
        ["audit-rules.test.ts", 13],
        ["perimeter-overlay-rules.test.ts", 20],
        ["scorer-storage-rules.test.ts", 10],
        ["storage-rules.test.ts", 3],
      ].map(([name, length]) => ({
        file: `src/__tests__/${name}`,
        status: "passed",
        cases: Array.from({ length }, (_, index) => ({
          id: testIdentity([name, index]),
          status: "passed",
          retries: 0,
          repeats: 0,
        })),
      })),
    },
    render: {
      chromium: "143.0.7499.4",
      fonts: { system, regular: bundled("Regular"), bold: bundled("Bold") },
      webgl: { webgl: renderer("WebGL 1"), webgl2: renderer("WebGL 2") },
    },
  };
  const image = structuredClone(stock);
  image.origin.variant = "playwright-image";
  image.cache = {
    exactImagePresent: false,
    layerCache: "unknown",
    osCache: "unknown",
  };
  return [stock, image];
}

test("compares reordered case and suite records, including matching Playwright skips", () => {
  const [stock, image] = pair();
  image.playwright.cases.reverse();
  for (const { cases } of image.rules.suites) cases.reverse();
  image.rules.suites.reverse();
  assert.doesNotThrow(() => comparePair(stock, image, origin, "success"));
});

test("rejects a historical schema 1 pair with three passing rules suites", () => {
  const [stock, image] = pair();
  for (const evidence of [stock, image]) {
    evidence.origin.schema = 1;
    evidence.rules.suites.pop();
  }
  assert.throws(
    () => comparePair(stock, image, origin, "success"),
    /requires benchmark evidence schema 2/,
  );
});

test("rejects the same omitted rules case in both variants", () => {
  const [stock, image] = pair();
  for (const evidence of [stock, image]) {
    evidence.rules.suites[0].cases.pop();
  }
  assert.throws(
    () => comparePair(stock, image, origin, "success"),
    /ubuntu-install: Rules inventory mismatch for src\/__tests__\/audit-rules\.test\.ts: expected 13 cases, reported 12/,
  );
});

test("rejects the same extra copy of a rules case in both variants", () => {
  const [stock, image] = pair();
  for (const evidence of [stock, image]) {
    const { cases } = evidence.rules.suites[2];
    cases.push(cases[0]);
  }
  assert.throws(
    () => comparePair(stock, image, origin, "success"),
    /ubuntu-install: Rules inventory mismatch for src\/__tests__\/scorer-storage-rules\.test\.ts: expected 10 cases, reported 11/,
  );
});

test("rejects matching rules reports with 46 cases distributed across the wrong suites", () => {
  const [stock, image] = pair();
  for (const evidence of [stock, image]) {
    const perimeter = evidence.rules.suites[1];
    const storage = evidence.rules.suites[3];
    storage.cases.push(perimeter.cases.pop());
  }
  assert.throws(
    () => comparePair(stock, image, origin, "success"),
    /ubuntu-install: Rules inventory mismatch for src\/__tests__\/perimeter-overlay-rules\.test\.ts: expected 20 cases, reported 19/,
  );
});

const mismatches = [
  [
    "repeated case",
    (image) => image.playwright.cases.push(image.playwright.cases[0]),
    /Playwright outcome mismatch/,
  ],
  [
    "retry history",
    (image) => {
      Object.assign(image.playwright.cases[0], {
        outcome: "flaky",
        attempts: [
          { retry: 0, status: "failed" },
          { retry: 1, status: "passed" },
        ],
      });
    },
    /Playwright outcome mismatch/,
  ],
  [
    "unexecuted case",
    (image) => {
      image.playwright.cases[0].attempts = [];
    },
    /incomplete/,
  ],
  [
    "failed Playwright run",
    (image) => {
      image.playwright.status = "timedout";
    },
    /Playwright did not finish/,
  ],
  [
    "skipped rules case",
    (image) => {
      image.rules.suites.at(-1).cases[0].status = "skipped";
    },
    /all four/,
  ],
  [
    "missing Storage rules suite",
    (image) => image.rules.suites.pop(),
    /all four/,
  ],
  [
    "a duplicate suite in place of the Storage rules suite",
    (image) => {
      image.rules.suites[3] = image.rules.suites[2];
    },
    /all four/,
  ],
  [
    "a missing Storage rules case in the image variant",
    (image) => image.rules.suites.at(-1).cases.pop(),
    /playwright-image: Rules inventory mismatch for src\/__tests__\/storage-rules\.test\.ts: expected 3 cases, reported 2/,
  ],
  [
    "different Storage rules case identity",
    (image) => {
      image.rules.suites.at(-1).cases[0].id =
        testIdentity("other Storage case");
    },
    /Firebase rules outcome mismatch/,
  ],
  [
    "a replaced Storage rules case that duplicates another identity",
    (image) => {
      const { cases } = image.rules.suites.at(-1);
      cases[0] = cases[1];
    },
    /Firebase rules outcome mismatch/,
  ],
  [
    "wrong attempt",
    (image) => {
      image.origin.attempt = "1";
    },
    /run, attempt/,
  ],
  [
    "different runner image",
    (image) => {
      image.origin.runner.version = "other";
    },
    /runner image versions/,
  ],
  [
    "unmasked renderer missing",
    (image) => {
      image.render.webgl.webgl.unmasked = null;
    },
    /unmasked/,
  ],
  [
    "different system font",
    (image) => {
      image.render.fonts.system.used[0].familyName = "Other Sans";
    },
    /glyph sources or WebGL/,
  ],
  [
    "warm command failure",
    (image) => {
      image.warm = { ms: 100, exitCode: 1 };
    },
    /timed command failed/,
  ],
  [
    "preexisting image",
    (image) => {
      image.cache.exactImagePresent = true;
    },
    /already present/,
  ],
];

for (const [name, mutate, error] of mismatches) {
  test(`rejects ${name}`, () => {
    const [stock, image] = pair();
    mutate(image);
    assert.throws(() => comparePair(stock, image, origin, "success"), error);
  });
}

test("rejects failed matrix even when both evidence files appear complete", () => {
  const [stock, image] = pair();
  assert.throws(
    () => comparePair(stock, image, origin, "failure"),
    /matrix did not succeed/,
  );
});
