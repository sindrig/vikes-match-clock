import { describe, expect, it, vi } from "vitest";

import { checkEmulatorReadiness } from "../e2e/fixtures/emulator-readiness";

function response(status = 200, body: unknown = null) {
  return {
    ok: () => status >= 200 && status < 300,
    status: () => status,
    json: vi.fn().mockResolvedValue(body),
  };
}

function requestContext() {
  const fetch = vi
    .fn<Parameters<typeof checkEmulatorReadiness>[0]["fetch"]>()
    .mockResolvedValue(response());
  return { fetch };
}

function callableContext(callableResponse: ReturnType<typeof response>) {
  const context = requestContext();
  context.fetch
    .mockResolvedValueOnce(response())
    .mockResolvedValueOnce(response())
    .mockResolvedValueOnce(response())
    .mockResolvedValueOnce(callableResponse);
  return context;
}

describe("emulator readiness", () => {
  const probeFailures = [
    [0, "9000/locations.json", 503],
    [1, "9099/emulator/v1/projects/vikes-match-clock-test/config", 503],
    [2, "9199/v0/b/vikes-match-clock-test.appspot.com/o", 302],
    [3, "5001/vikes-match-clock-test/us-central1/listUsers", 404],
    [3, "5001/vikes-match-clock-test/us-central1/listUsers", 200],
  ] as const;
  it.each(probeFailures)(
    "fails at probe %i (%s, HTTP %i)",
    async (index, path, status) => {
      const context = requestContext();
      for (let i = 0; i < index; i++) {
        context.fetch.mockResolvedValueOnce(response());
      }
      context.fetch.mockResolvedValueOnce(response(status));

      await expect(checkEmulatorReadiness(context)).rejects.toThrow(
        `127.0.0.1:${path} returned HTTP ${status}`,
      );
      expect(context.fetch).toHaveBeenCalledTimes(index + 1);
    },
  );

  it("uses bounded local probes and calls listUsers without auth", async () => {
    const context = callableContext(
      response(401, { error: { status: "UNAUTHENTICATED" } }),
    );

    await expect(checkEmulatorReadiness(context)).resolves.toBeUndefined();
    const bounded = { timeout: 5000, maxRedirects: 0, failOnStatusCode: false };
    const owner = { Authorization: "Bearer owner" };
    expect(context.fetch.mock.calls).toEqual([
      [
        "http://127.0.0.1:9000/locations.json?ns=vikes-match-clock-test",
        { ...bounded, method: "GET", headers: owner },
      ],
      [
        "http://127.0.0.1:9099/emulator/v1/projects/vikes-match-clock-test/config",
        { ...bounded, method: "GET", headers: undefined },
      ],
      [
        "http://127.0.0.1:9199/v0/b/vikes-match-clock-test.appspot.com/o",
        { ...bounded, method: "GET", headers: owner },
      ],
      [
        "http://127.0.0.1:5001/vikes-match-clock-test/us-central1/listUsers",
        { ...bounded, method: "POST", data: { data: {} } },
      ],
    ]);
  });

  it.each([{ error: { status: "INTERNAL" } }, null])(
    "rejects an unexpected callable error payload %j",
    async (body) => {
      const context = callableContext(response(401, body));

      await expect(checkEmulatorReadiness(context)).rejects.toThrow(
        /listUsers.*HTTP 401 without UNAUTHENTICATED/,
      );
    },
  );

  it("reports malformed callable JSON without exposing the body", async () => {
    const invalid = response(401);
    invalid.json.mockRejectedValueOnce(new Error("sensitive response"));
    const context = callableContext(invalid);

    const failure = checkEmulatorReadiness(context);
    await expect(failure).rejects.toThrow(/listUsers.*invalid JSON.*HTTP 401/);
    await expect(failure).rejects.not.toThrow(/sensitive response/);
  });

  it("reports sanitized transport failures", async () => {
    const context = requestContext();
    context.fetch.mockRejectedValueOnce(
      new Error("Authorization: secret-token ECONNRESET"),
    );

    const failure = checkEmulatorReadiness(context);
    await expect(failure).rejects.toThrow(/GET.*locations\.json.*ECONNRESET/);
    await expect(failure).rejects.not.toThrow(/ns=|secret-token/);
    expect(context.fetch).toHaveBeenCalledTimes(1);
  });
});
