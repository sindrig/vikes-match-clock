import type { APIRequestContext, APIResponse } from "@playwright/test";

type RequestArgs = Parameters<APIRequestContext["fetch"]>;
type ReadinessResponse = Pick<APIResponse, "ok" | "status" | "json">;
type ReadinessContext = {
  fetch(...args: RequestArgs): Promise<ReadinessResponse>;
};

const project = "vikes-match-clock-test";
const ownerHeaders = { Authorization: "Bearer owner" };

async function probe(
  context: ReadinessContext,
  method: "GET" | "POST",
  url: string,
  options: RequestArgs[1] = {},
) {
  const { origin, pathname } = new URL(url);
  const label = `Emulator readiness: ${method} ${origin}${pathname}`;
  try {
    const response = await context.fetch(url, {
      ...options,
      method,
      timeout: 5000,
      maxRedirects: 0,
      failOnStatusCode: false,
    });
    return { response, label };
  } catch (error: unknown) {
    // Raw request errors may include headers and payloads.
    const code =
      error instanceof Error
        ? error.message.match(
            /\b(?:ECONNREFUSED|ECONNRESET|ETIMEDOUT|ENOTFOUND)\b/,
          )?.[0]
        : undefined;
    throw new Error(`${label} failed (${code ?? "transport error"})`);
  }
}

export async function checkEmulatorReadiness(context: ReadinessContext) {
  const services = [
    {
      url: `http://127.0.0.1:9000/locations.json?ns=${project}`,
      headers: ownerHeaders,
    },
    {
      url: `http://127.0.0.1:9099/emulator/v1/projects/${project}/config`,
    },
    {
      url: `http://127.0.0.1:9199/v0/b/${project}.appspot.com/o`,
      headers: ownerHeaders,
    },
  ];
  for (const { url, headers } of services) {
    const { response, label } = await probe(context, "GET", url, { headers });
    if (!response.ok()) {
      throw new Error(`${label} returned HTTP ${response.status()}`);
    }
  }

  // A loaded callable rejects a request with no Firebase Auth token.
  const { response, label } = await probe(
    context,
    "POST",
    `http://127.0.0.1:5001/${project}/us-central1/listUsers`,
    { data: { data: {} } },
  );
  const status = response.status();
  if (status !== 401) {
    throw new Error(`${label} returned HTTP ${status}, expected 401`);
  }

  let body: unknown;
  try {
    body = await response.json();
  } catch {
    throw new Error(`${label} returned invalid JSON (HTTP 401)`);
  }
  if (
    typeof body !== "object" ||
    body === null ||
    !("error" in body) ||
    typeof body.error !== "object" ||
    body.error === null ||
    !("status" in body.error) ||
    body.error.status !== "UNAUTHENTICATED"
  ) {
    throw new Error(`${label} returned HTTP 401 without UNAUTHENTICATED`);
  }
}
