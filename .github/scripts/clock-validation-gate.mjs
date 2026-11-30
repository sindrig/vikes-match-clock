// Input is the Actions `needs` object of the required aggregate.
const lanes = [
  "static-build",
  "unit-coverage",
  "api-contract",
  "browser-rules",
  "gateway-tests",
];

export function validatedBuild(needs, testedSha) {
  for (const lane of lanes) {
    if (!Object.hasOwn(needs, lane) || needs[lane]?.result !== "success") {
      throw new Error(`Required lane did not succeed: ${lane}`);
    }
  }
  if (Object.keys(needs).length !== lanes.length) {
    throw new Error("Unexpected validation lane");
  }
  const { artifact_id, revision } = needs["static-build"].outputs ?? {};
  if (typeof artifact_id !== "string" || !/^[1-9][0-9]*$/.test(artifact_id)) {
    throw new Error("Missing or invalid build artifact ID");
  }
  if (
    typeof testedSha !== "string" ||
    !/^[a-f0-9]{40}$/.test(testedSha) ||
    revision !== testedSha
  ) {
    throw new Error("Build revision does not match the tested commit");
  }
  const gateway = needs["gateway-tests"].outputs ?? {};
  const accepted =
    (gateway.decision === "run" && gateway.outcome === "passed") ||
    (gateway.decision === "skip" && gateway.outcome === "not-applicable");
  if (gateway.revision !== revision || !accepted) {
    throw new Error("Gateway receipt is missing or inconsistent");
  }
  return { artifact_id, revision };
}
