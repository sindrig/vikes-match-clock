// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { queueData } from "../e2e/fixtures/queue-data";

const png = new Uint8Array([1, 2]);
const name = "audit243-a/images/selection.png";
const storage =
  "http://127.0.0.1:9199/v0/b/vikes-match-clock-test.appspot.com/o";

describe("queue fixture data requests", () => {
  beforeEach(() => {
    vi.stubEnv("VITE_USE_EMULATOR", "true");
  });
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("checks emulator selection before each request", async () => {
    const send = vi.fn<typeof fetch>();
    send.mockResolvedValueOnce(Response.json({}));
    const fixture = queueData(send);
    await fixture.rest("GET", ".settings/rules");
    vi.stubEnv("VITE_USE_EMULATOR", undefined);
    await expect(fixture.rest("PUT", ".settings/rules", {})).rejects.toThrow(
      /VITE_USE_EMULATOR=true/,
    );
    await expect(fixture.upload("images/selection.png", png)).rejects.toThrow(
      /VITE_USE_EMULATOR=true/,
    );
    await expect(fixture.storageObjects()).rejects.toThrow(/VITE_USE_EMULATOR/);
    expect(send).toHaveBeenCalledTimes(1);
  });

  it("refuses path traversal and namespace overrides", async () => {
    const send = vi.fn<typeof fetch>();
    const fixture = queueData(send);
    for (const path of ["states/../auth", "audit/a?ns=other", "states/"]) {
      await expect(fixture.rest("PUT", path, null)).rejects.toThrow(/path/);
    }
    await expect(fixture.upload("../x.png", png)).rejects.toThrow(/path/);
    expect(send).not.toHaveBeenCalled();
  });

  it("bounds requests and preserves null resets and PNG bytes", async () => {
    const send = vi.fn<typeof fetch>();
    send.mockResolvedValueOnce(Response.json(null));
    send.mockResolvedValueOnce(Response.json({ name }));
    send.mockResolvedValueOnce(Response.json({ items: [{ name }] }));
    const fixture = queueData(send);
    const reset = fixture.rest("PUT", "audit/audit243-a", null);
    await expect(reset).resolves.toBeNull();
    await fixture.upload("images/selection.png", png);
    await expect(fixture.storageObjects()).resolves.toEqual([{ name }]);
    expect(send.mock.calls.map(([url]) => url)).toEqual([
      "http://127.0.0.1:9000/audit/audit243-a.json?ns=vikes-match-clock-test",
      `${storage}?name=audit243-a%2Fimages%2Fselection.png`,
      `${storage}?prefix=audit243-a%2F`,
    ]);
    expect(send.mock.calls.map(([, init]) => init?.body)).toEqual([
      "null",
      png,
      undefined,
    ]);
    for (const [, init] of send.mock.calls) {
      expect(init?.redirect).toBe("manual");
      expect(init?.signal).toBeInstanceOf(AbortSignal);
    }
  });

  it.each([307, 403, 503])("redacts HTTP %i responses", async (status) => {
    const send = vi.fn<typeof fetch>();
    send.mockResolvedValueOnce(new Response("sensitive", { status }));
    const patch = queueData(send).rest("PATCH", "states/a", {});
    await expect(patch).rejects.toMatchObject({
      message: `Queue fixture PATCH states/a: HTTP ${status}`,
    });
    expect(send).toHaveBeenCalledTimes(1);
  });

  it("sanitizes transport and parse errors", async () => {
    const send = vi.fn<typeof fetch>();
    send.mockRejectedValueOnce(new Error("sensitive"));
    send.mockResolvedValueOnce(new Response("sensitive"));
    const fixture = queueData(send);
    await expect(fixture.upload("images/selection.png", png)).rejects.toThrow(
      new Error(`Queue fixture POST ${name}: transport failed`),
    );
    await expect(fixture.rest("GET", "states/a")).rejects.toThrow(
      new Error("Queue fixture GET states/a: HTTP 200: invalid response"),
    );
  });

  it("rejects a receipt for a different upload", async () => {
    const send = vi.fn<typeof fetch>();
    send.mockResolvedValueOnce(Response.json({ name: "unrelated" }));
    const upload = queueData(send).upload("images/selection.png", png);
    await expect(upload).rejects.toThrow(/invalid upload receipt/);
  });

  it("sorts names and retains metadata when available", async () => {
    const send = vi.fn<typeof fetch>();
    const player = {
      name: "audit243-a/players/10.png",
      generation: "4",
      size: "8",
    };
    send.mockResolvedValueOnce(Response.json({ items: [player, { name }] }));
    const stored = await queueData(send).storageObjects();
    expect(stored).toEqual([{ name }, player]);
  });

  it.each([
    {},
    { items: [{ name }], nextPageToken: "another" },
    { items: [{ name: "other/asset.png" }] },
    { items: [{ name: 1 }] },
  ])("rejects invalid Storage listings (case %#)", async (body) => {
    const send = vi.fn<typeof fetch>();
    send.mockResolvedValueOnce(Response.json(body));
    await expect(queueData(send).storageObjects()).rejects.toThrow(
      /Queue fixture GET Storage audit243-a\//,
    );
  });
});
