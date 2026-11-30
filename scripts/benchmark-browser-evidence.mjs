import { createHash } from "node:crypto";
import { readFileSync, statSync, writeFileSync } from "node:fs";
import { isAbsolute, join, relative } from "node:path";
import { pathToFileURL } from "node:url";
import { isDeepStrictEqual } from "node:util";

const byteLimit = 512 * 1024;
const evidenceSchema = 2;
const variants = ["ubuntu-install", "playwright-image"];
const phases = ["first", "provision", "prepare", "check", "warm"];
// Reviewed from the four #237 suite sources independently of both reports.
// Re-review this inventory against the source declarations whenever they change.
const ruleCaseCounts = {
  "src/__tests__/audit-rules.test.ts": 13,
  "src/__tests__/perimeter-overlay-rules.test.ts": 20,
  "src/__tests__/scorer-storage-rules.test.ts": 10,
  "src/__tests__/storage-rules.test.ts": 3,
};
const ruleFiles = Object.keys(ruleCaseCounts).sort();
const evidenceFiles = [
  "origin",
  "cache",
  ...phases,
  "playwright",
  "rules",
  "render",
];

function requireEvidence(condition, message) {
  if (!condition) throw new Error(message);
}

const count = (value) => Number.isSafeInteger(value) && value >= 0;
const hash = (value) =>
  typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
const token = (value) =>
  typeof value === "string" && /^[\w./-]{1,240}$/.test(value);
const label = (value) =>
  typeof value === "string" &&
  value.length <= 300 &&
  !/[\u0000-\u001f\u007f]/.test(value);

export function testFile(path, directory) {
  const file = relative(process.cwd(), path);
  requireEvidence(
    !isAbsolute(file) && file.startsWith(`${directory}/`) && token(file),
    "Reporter encountered a path outside its test directory or an unsupported filename",
  );
  return file;
}

export function testIdentity(value) {
  requireEvidence(
    value !== undefined,
    "Reporter did not receive a test identity",
  );
  return createHash("sha256").update(JSON.stringify(value)).digest("hex");
}

export function writeEvidence(name, data) {
  const json = JSON.stringify(data) + "\n";
  requireEvidence(
    Buffer.byteLength(json) <= byteLimit,
    `${name} evidence exceeds ${byteLimit} bytes`,
  );
  writeFileSync(
    join(process.env.VIKES_BENCH_DIR, "evidence", `${name}.json`),
    json,
    {
      flag: "wx",
    },
  );
}

function stamp(sha) {
  const {
    GITHUB_SHA,
    BENCHMARK_VARIANT,
    BENCHMARK_IMAGE,
    ImageOS,
    ImageVersion,
  } = process.env;
  requireEvidence(
    sha === GITHUB_SHA,
    "Checked-out SHA differs from the dispatch SHA",
  );
  writeEvidence("origin", {
    schema: evidenceSchema,
    ...runIdentity(),
    sha,
    variant: BENCHMARK_VARIANT,
    image: BENCHMARK_IMAGE,
    runner: { os: ImageOS, version: ImageVersion, arch: process.arch },
  });
}

function runIdentity() {
  const { GITHUB_REPOSITORY, GITHUB_RUN_ID, GITHUB_RUN_ATTEMPT, GITHUB_SHA } =
    process.env;
  return {
    repository: GITHUB_REPOSITORY,
    runId: GITHUB_RUN_ID,
    attempt: GITHUB_RUN_ATTEMPT,
    sha: GITHUB_SHA,
  };
}

function validateOrigin(origin, expected, variant) {
  requireEvidence(
    origin?.schema === evidenceSchema,
    `Four-suite parity requires benchmark evidence schema ${evidenceSchema}`,
  );
  requireEvidence(
    token(expected.repository) &&
      /^\d+$/.test(expected.runId) &&
      /^\d+$/.test(expected.attempt) &&
      /^[a-f0-9]{40}$/.test(expected.sha) &&
      Object.entries(expected).every(
        ([key, value]) => origin?.[key] === value,
      ) &&
      origin.variant === variant,
    "Evidence does not match the current repository, SHA, run, attempt and variant",
  );
  requireEvidence(
    /^mcr\.microsoft\.com\/playwright@sha256:[a-f0-9]{64}$/.test(
      origin.image,
    ) &&
      origin.runner?.os === "ubuntu24" &&
      token(origin.runner.version) &&
      origin.runner.arch === "x64",
    "Pinned image or hosted Ubuntu 24.04 x64 runner identity is missing",
  );
}

function validatePlaywright(report) {
  requireEvidence(
    report?.status === "passed" &&
      report.errors === 0 &&
      Array.isArray(report.cases),
    "Playwright did not finish successfully",
  );
  requireEvidence(
    report.cases.every((test) => {
      const { file, id, line, column, repeat, attempts, expected, outcome } =
        test;
      return (
        token(file) &&
        file.startsWith("e2e/") &&
        hash(id) &&
        count(line) &&
        count(column) &&
        count(repeat) &&
        ["passed", "failed", "skipped"].includes(expected) &&
        Array.isArray(attempts) &&
        attempts.length <= 3 &&
        attempts.every(
          ({ status, retry }, index) =>
            retry === index &&
            ["passed", "failed", "timedOut", "skipped"].includes(status),
        ) &&
        (outcome === "skipped"
          ? (attempts.length === 0 && expected === "skipped") ||
            (attempts.length > 0 &&
              attempts.every(({ status }) => status === "skipped"))
          : ["expected", "flaky"].includes(outcome) &&
            attempts.length > 0 &&
            attempts.at(-1).status === expected)
      );
    }) &&
      report.cases.some(({ attempts }) =>
        attempts.some(({ status }) => status === "passed"),
      ),
    "Playwright case evidence is incomplete or contains a failed or interrupted case",
  );
}

function validateRules(report) {
  requireEvidence(
    report?.status === "passed" &&
      report.errors === 0 &&
      Array.isArray(report.suites),
    "Vitest rules run did not finish successfully",
  );
  requireEvidence(
    isDeepStrictEqual(
      report.suites.map(({ file }) => file).sort(),
      ruleFiles,
    ) &&
      report.suites.every(
        ({ status, cases }) =>
          status === "passed" &&
          Array.isArray(cases) &&
          cases.every(
            (test) =>
              hash(test.id) &&
              test.status === "passed" &&
              count(test.retries) &&
              count(test.repeats),
          ),
      ),
    "Rules evidence requires all four suites with every case passing",
  );
  for (const { file, cases } of report.suites) {
    const expectedCount = ruleCaseCounts[file];
    requireEvidence(
      cases.length === expectedCount,
      `Rules inventory mismatch for ${file}: expected ${expectedCount} cases, reported ${cases.length}`,
    );
  }
}

function validateRender(render) {
  requireEvidence(
    render?.chromium === "143.0.7499.4",
    "Chromium version is missing or unexpected",
  );
  for (const face of ["system", "regular", "bold"]) {
    const font = render.fonts?.[face];
    requireEvidence(
      Array.isArray(font?.used) &&
        font.used.length > 0 &&
        font.used.every(
          ({ familyName, postScriptName, isCustomFont, glyphCount }) =>
            label(familyName) &&
            familyName.length > 0 &&
            label(postScriptName) &&
            isCustomFont === (face !== "system") &&
            count(glyphCount) &&
            glyphCount > 0,
        ) &&
        (face === "system" || (font.loaded === true && hash(font.sha256))),
      `Missing or mixed glyph sources in the ${face} font probe`,
    );
  }
  for (const api of ["webgl", "webgl2"]) {
    const gl = render.webgl?.[api];
    requireEvidence(
      [
        gl?.version,
        gl?.vendor,
        gl?.renderer,
        gl?.unmasked?.vendor,
        gl?.unmasked?.renderer,
      ].every((value) => label(value) && value.length > 0) &&
        count(gl.maxTextureSize) &&
        gl.maxTextureSize > 0,
      `${api} capability or unmasked renderer metadata is unavailable`,
    );
  }
}

function validateTiming(data, variant) {
  const { cache } = data;
  requireEvidence(
    cache?.osCache === "unknown" &&
      (variant === "ubuntu-install"
        ? cache.browserCache === "empty" && cache.aptCache === "unknown"
        : cache.exactImagePresent === false && cache.layerCache === "unknown"),
    "First-pass cache evidence is missing or the pinned image was already present",
  );
  requireEvidence(
    phases.every(
      (phase) => count(data[phase]?.ms) && data[phase].exitCode === 0,
    ) && data.first.ms >= data.provision.ms + data.prepare.ms + data.check.ms,
    "Timing evidence is incomplete or a timed command failed",
  );
}

function rulesCases(report) {
  return report.suites.flatMap(({ file, cases }) =>
    cases.map((test) => ({ file, ...test })),
  );
}

function compareCases(name, stock, image) {
  // Sort arrays without dropping repeated rows. Attempt order within each case is significant.
  const left = stock.map((test) => JSON.stringify(test)).sort();
  const right = image.map((test) => JSON.stringify(test)).sort();
  const index = left.findIndex((entry, i) => entry !== right[i]);
  if (index !== -1 || left.length !== right.length) {
    const difference = index === -1 ? left.length : index;
    throw new Error(
      `${name} outcome mismatch (${left.length} vs ${right.length} cases); first differing rows:\n` +
        `  ubuntu-install: ${left[difference] ?? "(absent)"}\n` +
        `  playwright-image: ${right[difference] ?? "(absent)"}`,
    );
  }
}

export function comparePair(stock, image, expected, matrixResult) {
  requireEvidence(
    matrixResult === "success",
    "Measurement matrix did not succeed",
  );
  for (const [index, data] of [stock, image].entries()) {
    const variant = variants[index];
    try {
      validateOrigin(data.origin, expected, variant);
      validatePlaywright(data.playwright);
      validateRules(data.rules);
      validateRender(data.render);
      validateTiming(data, variant);
    } catch (error) {
      throw new Error(`${variant}: ${error.message}`);
    }
  }
  requireEvidence(
    stock.origin.image === image.origin.image &&
      isDeepStrictEqual(stock.origin.runner, image.origin.runner),
    "Variants used different registry pins or hosted runner image versions",
  );
  compareCases("Playwright", stock.playwright.cases, image.playwright.cases);
  compareCases(
    "Firebase rules",
    rulesCases(stock.rules),
    rulesCases(image.rules),
  );
  requireEvidence(
    isDeepStrictEqual(stock.render, image.render),
    "Font glyph sources or WebGL metadata differ; inspect both render.json files",
  );
}

function readVariant(root, variant, attempt) {
  const directory = join(root, `browser-benchmark-${attempt}-${variant}`);
  const data = {};
  for (const name of evidenceFiles) {
    const path = join(directory, `${name}.json`);
    try {
      const size = statSync(path).size;
      requireEvidence(size <= byteLimit, "Artifact exceeds size limit");
      data[name] = JSON.parse(readFileSync(path, "utf8"));
    } catch {
      console.log(
        `- ${variant} ${name}.json is missing, invalid or oversized.`,
      );
    }
  }
  return data;
}

function summarize(variant, data) {
  console.log(`\n### ${variant}\n`);
  for (const phase of phases) {
    const timing = data[phase];
    if (count(timing?.ms) && count(timing?.exitCode)) {
      console.log(
        `- ${phase}: ${timing.ms / 1000} s (exit ${timing.exitCode})`,
      );
    }
  }
  if (data.cache?.browserCache === "empty") {
    console.log(
      "- Browser cache empty before install. APT and OS cache state unknown.",
    );
  }
  if (typeof data.cache?.exactImagePresent === "boolean") {
    console.log(
      `- Exact image present before pull: ${data.cache.exactImagePresent}. Shared Docker layers and OS cache state unknown.`,
    );
  }
  if (Array.isArray(data.playwright?.cases)) {
    const cases = data.playwright.cases;
    const skipped = cases.filter((test) => test?.outcome === "skipped").length;
    const retries = cases.reduce(
      (sum, test) => sum + Math.max(0, (test?.attempts?.length ?? 0) - 1),
      0,
    );
    const { status, errors } = data.playwright;
    if (token(status) && count(errors)) {
      console.log(
        `- Playwright: ${status}, ${cases.length} cases, ${skipped} skipped, ${retries} retries, ${errors} global errors`,
      );
    }
  }
  if (Array.isArray(data.rules?.suites)) {
    for (const suite of data.rules.suites) {
      if (
        !ruleFiles.includes(suite?.file) ||
        !token(suite.status) ||
        !Array.isArray(suite.cases)
      )
        continue;
      const skipped = suite.cases.filter(
        (test) => test?.status === "skipped",
      ).length;
      const retries = suite.cases.reduce(
        (sum, test) => sum + (count(test?.retries) ? test.retries : 0),
        0,
      );
      console.log(
        `- ${suite.file}: ${suite.status}, ${suite.cases.length} cases, ${skipped} skipped, ${retries} retries`,
      );
    }
  }
}

function compare(root) {
  const expected = runIdentity();
  const [stock, image] = variants.map((variant) => {
    const data = readVariant(root, variant, expected.attempt);
    summarize(variant, data);
    return data;
  });
  comparePair(stock, image, expected, process.env.BENCHMARK_MATRIX_RESULT);

  console.log("\n### Matched pair\n");
  console.log(
    "Case outcomes and sampled font/WebGL metadata match. Pixel identity requires separate evidence.\n",
  );
  const firstDelta = (image.first.ms - stock.first.ms) / 1000;
  console.log(`First-pass delta (image minus stock): ${firstDelta} s.`);
  console.log(
    "This dispatch supplies one pair. Warm provisioning is listed separately.",
  );
}

if (
  process.argv[1] &&
  import.meta.url === pathToFileURL(process.argv[1]).href
) {
  try {
    const [, , command, input] = process.argv;
    if (command === "stamp") stamp(input);
    else if (command === "compare") compare(input);
    else throw new Error("Expected stamp or compare");
  } catch (error) {
    console.log(`\nBenchmark pair rejected. ${error.message}`);
    process.exitCode = 1;
  }
}
