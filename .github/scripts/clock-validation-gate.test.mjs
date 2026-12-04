import assert from "node:assert/strict";
import test from "node:test";
import { validatedBuild } from "./clock-validation-gate.mjs";

const sha = "1".repeat(40);
function success() {
  return {
    "static-build": { result: "success", outputs: { artifact_id: "123", revision: sha } },
    "unit-coverage": { result: "success" },
    "api-contract": { result: "success" },
    "browser-rules": { result: "success" },
    "gateway-tests": { result: "success", outputs: { decision: "run", outcome: "passed", revision: sha } },
  };
}

test("returns the exact producer ID and tested revision", () => {
  assert.deepEqual(validatedBuild(success(), sha), { artifact_id: "123", revision: sha });
});

for (const lane of Object.keys(success())) {
  test(`${lane} must be present and successful`, () => {
    for (const result of ["failure", "cancelled", "skipped", ""]) {
      const needs = success();
      needs[lane].result = result;
      assert.throws(() => validatedBuild(needs, sha), {
        message: `Required validation did not succeed: ${lane}=${result || "unknown"}`,
      });
    }
    const needs = success();
    delete needs[lane];
    assert.throws(() => validatedBuild(needs, sha), {
      message: `Required validation did not succeed: ${lane}=missing`,
    });
  });
}

test("rejects an unrecognized dependency", () => {
  assert.throws(() => validatedBuild({ ...success(), extra: { result: "success" } }, sha), /Unexpected validation lane/);
});

test("reports the failed API check as well as its skipped downstream build", () => {
  const needs = success();
  needs["api-contract"].result = "failure";
  needs["static-build"] = { result: "skipped", outputs: {} };
  assert.throws(() => validatedBuild(needs, sha), {
    message: "Required validation did not succeed: static-build=skipped, api-contract=failure",
  });
});

test("rejects an invalid ID or revision even when every job succeeded", () => {
  for (const artifact_id of [undefined, 123, "", "0", "01", "clock-build"]) {
    const needs = success();
    needs["static-build"].outputs.artifact_id = artifact_id;
    assert.throws(() => validatedBuild(needs, sha), /artifact ID/);
  }
  assert.throws(() => validatedBuild(success(), "2".repeat(40)), /revision/);
  const needs = success();
  needs["static-build"].outputs.revision = "abc";
  assert.throws(() => validatedBuild(needs, "abc"), /revision/);
});

test("gateway exemption requires a matching skip, outcome and revision", () => {
  const needs = success();
  const gateway = needs["gateway-tests"].outputs;
  gateway.decision = "skip";
  assert.throws(() => validatedBuild(needs, sha), /Gateway receipt/);
  gateway.outcome = "not-applicable";
  assert.equal(validatedBuild(needs, sha).revision, sha);
  gateway.revision = "2".repeat(40);
  assert.throws(() => validatedBuild(needs, sha), /Gateway receipt/);
  delete needs["gateway-tests"].outputs;
  assert.throws(() => validatedBuild(needs, sha), /Gateway receipt/);
});
