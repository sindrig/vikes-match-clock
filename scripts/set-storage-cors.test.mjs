import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import {
  mkdtempSync,
  readFileSync,
  rmSync,
  symlinkSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const script = fileURLToPath(new URL("./set-storage-cors.sh", import.meta.url));
const policy = fileURLToPath(new URL("./storage-cors.json", import.meta.url));

function stubGcloud(t) {
  const [bash, dirname] = execFileSync(
    "bash",
    ["-c", "type -P bash && type -P dirname"],
    { encoding: "utf8", env: { PATH: process.env.PATH } },
  )
    .trimEnd()
    .split("\n");
  const directory = mkdtempSync(path.join(tmpdir(), "storage-cors-"));
  t.after(() => rmSync(directory, { recursive: true, force: true }));
  const calls = path.join(directory, "calls");
  symlinkSync(dirname, path.join(directory, "dirname"));
  writeFileSync(
    path.join(directory, "gcloud"),
    String.raw`#!/bin/sh
printf '%s\0' "$@" >> "$GCLOUD_CALLS"
`,
    { mode: 0o700 },
  );

  return (...args) => {
    writeFileSync(calls, "");
    const result = spawnSync(bash, [script, ...args], {
      cwd: directory,
      encoding: "utf8",
      env: { PATH: directory, GCLOUD_CALLS: calls },
    });
    if (result.error) throw result.error;
    return { ...result, calls: readFileSync(calls, "utf8") };
  };
}

for (const [target, bucket, origin] of [
  [
    "staging",
    "gs://vikes-match-clock-staging.appspot.com",
    "https://staging-klukka.irdn.is",
  ],
  [
    "prod",
    "gs://vikes-match-clock-firebase.appspot.com",
    "https://klukka.irdn.is",
  ],
]) {
  test(`applies CORS only to ${target} and prints verification for it`, (t) => {
    const run = stubGcloud(t);
    const result = run(target);

    assert.equal(result.status, 0, result.stderr);
    assert.deepEqual(result.calls.split("\0"), [
      "storage",
      "buckets",
      "update",
      bucket,
      `--cors-file=${policy}`,
      "",
    ]);
    assert.ok(
      result.stdout.includes(`gcloud storage buckets describe '${bucket}'`),
    );
    assert.ok(result.stdout.includes(`check for ${origin}.`));
    assert.doesNotMatch(result.stdout, /token=/i);
  });
}

test("rejects invalid arguments before calling gcloud", (t) => {
  const run = stubGcloud(t);
  for (const args of [
    [],
    [""],
    ["both"],
    ["unknown"],
    ["staging", "prod"],
    ["prod", ""],
    ["prod", "--quiet"],
  ]) {
    const result = run(...args);
    const invocation = JSON.stringify(args);

    assert.equal(result.status, 1, invocation);
    assert.match(result.stderr, /^Usage: .* <staging\|prod>\n$/, invocation);
    assert.equal(result.calls, "", invocation);
  }
});
