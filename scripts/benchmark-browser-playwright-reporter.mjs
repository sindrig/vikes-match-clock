import {
  writeEvidence,
  testFile,
  testIdentity,
} from "./benchmark-browser-evidence.mjs";

export default class BenchmarkPlaywrightReporter {
  errors = 0;
  tests = [];

  printsToStdio() {
    return true;
  }

  onBegin(_config, suite) {
    this.tests = suite.allTests();
    console.log(`Playwright collected ${this.tests.length} cases`);
  }

  onTestEnd(test, result) {
    const file = testFile(test.location.file, "e2e");
    if (process.env.DIAGNOSE_SESSION === "true") {
      for (const error of result.errors) {
        // Print only repository source coordinates, never assertion payloads.
        const source = `${error.location?.file ?? ""}:${error.location?.line ?? 0}:${error.location?.column ?? 0}\n${error.stack ?? ""}`;
        const frames =
          source.match(/\be2e\/(?:fixtures\/)?[\w.-]+\.tsx?:\d+:\d+/g) ?? [];
        const summary = [...new Set(frames)].slice(0, 6).join(", ");
        console.log(`Diagnostic frames: ${summary || "unavailable"}`);
      }
    }
    console.log(
      `Playwright ${file}:${test.location.line}:${test.location.column} ` +
        `[${testIdentity(test.id).slice(0, 12)}] ${result.status} ` +
        `(expected ${test.expectedStatus}, retry ${result.retry}, ${result.errors.length} errors)`,
    );
  }

  onError() {
    this.errors++;
    console.log(`Playwright global error ${this.errors}`);
  }

  onEnd({ status }) {
    const cases = this.tests.map((test) => ({
      file: testFile(test.location.file, "e2e"),
      id: testIdentity(test.id),
      line: test.location.line,
      column: test.location.column,
      repeat: test.repeatEachIndex,
      expected: test.expectedStatus,
      outcome: test.outcome(),
      attempts: test.results.map(({ retry, status }) => ({ retry, status })),
    }));
    writeEvidence("playwright", { status, errors: this.errors, cases });
    console.log(`Playwright ${status}; ${this.errors} global errors`);
  }
}
