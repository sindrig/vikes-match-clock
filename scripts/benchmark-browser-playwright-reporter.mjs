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
