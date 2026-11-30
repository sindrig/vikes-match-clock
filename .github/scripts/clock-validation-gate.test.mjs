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
      assert.throws(() => validatedBuild(needs, sha), { message: `Required lane did not succeed: ${lane}` });
    }
    const needs = success();
    delete needs[lane];
    assert.throws(() => validatedBuild(needs, sha), { message: `Required lane did not succeed: ${lane}` });
  });
}

test("rejects an unrecognized dependency", () => {
  assert.throws(() => validatedBuild({ ...success(), extra: { result: "success" } }, sha), /Unexpected validation lane/);
});

test("rejects an invalid ID or revision even when all four jobs succeeded", () => {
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
