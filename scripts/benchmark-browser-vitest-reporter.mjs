import {
  writeEvidence,
  testFile,
  testIdentity,
} from "./benchmark-browser-evidence.mjs";

export default class BenchmarkVitestReporter {
  onTestRunEnd(modules, errors, status) {
    const suites = modules.map((module) => {
      const file = testFile(module.moduleId, "src/__tests__");
      const state = module.state();
      const cases = Array.from(module.children.allTests(), (test, index) => {
        const diagnostic = test.diagnostic();
        const result = test.result();
        const outcome = {
          id: testIdentity([test.id, test.fullName]),
          status: result.state,
          retries: diagnostic?.retryCount ?? 0,
          repeats: diagnostic?.repeatCount ?? 0,
        };
        if (outcome.status !== "passed" || outcome.retries > 0) {
          console.log(
            `Rules ${file} case ${index + 1} [${outcome.id.slice(0, 12)}] ${outcome.status} ` +
              `(${outcome.retries} retries, ${result.errors?.length ?? 0} errors)`,
          );
        }
        return outcome;
      });
      console.log(`Rules ${file}: ${state}, ${cases.length} cases`);
      return { file, status: state, cases };
    });
    writeEvidence("rules", { status, errors: errors.length, suites });
    console.log(`Rules ${status}; ${errors.length} unhandled errors`);
  }
}
