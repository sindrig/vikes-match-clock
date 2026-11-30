// Input is the Actions `needs` object of the proposed four-lane aggregate.
const lanes = ["static-build", "unit-coverage", "api-contract", "browser-rules"];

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
  if (typeof testedSha !== "string" || !/^[a-f0-9]{40}$/.test(testedSha) || revision !== testedSha) {
    throw new Error("Build revision does not match the tested commit");
  }
  return { artifact_id, revision };
}
