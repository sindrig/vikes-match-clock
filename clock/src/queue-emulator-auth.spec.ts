// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { queueEmulatorUid } from "../e2e/fixtures/queue-auth";

const email = "queue@example.test";
const password = "secret-for-fixture";
const account = { email, localId: "synthetic_uid" };
const exists = { error: { message: "EMAIL_EXISTS" } };
const path = "/identitytoolkit.googleapis.com/v1/accounts:";
const label = `Queue fixture Auth POST ${path}`;
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status });
const authenticate = (post: typeof fetch) =>
  queueEmulatorUid(email, password, post);

describe("queue fixture Auth setup", () => {
  beforeEach(() => {
    vi.stubEnv("VITE_USE_EMULATOR", "true");
  });
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("refuses requests without explicit emulator selection", async () => {
    vi.stubEnv("VITE_USE_EMULATOR", undefined);
    const post = vi.fn<typeof fetch>();
    await expect(authenticate(post)).rejects.toThrow(/VITE_USE_EMULATOR=true/);
    expect(post).not.toHaveBeenCalled();
  });

  it("uses signup's UID without a second request", async () => {
    const post = vi.fn<typeof fetch>().mockResolvedValueOnce(json(account));
    await expect(authenticate(post)).resolves.toBe(account.localId);
    expect(post).toHaveBeenCalledTimes(1);
  });

  it("signs in once for the exact existing-account response", async () => {
    const post = vi.fn<typeof fetch>();
    post.mockResolvedValueOnce(json(exists, 400));
    post.mockResolvedValueOnce(json(account));
    await expect(authenticate(post)).resolves.toBe(account.localId);
    expect(post.mock.calls.map(([url]) => String(url))).toEqual(
      ["signUp", "signInWithPassword"].map(
        (action) => `http://127.0.0.1:9099${path}${action}?key=test-api-key`,
      ),
    );
    for (const [, init] of post.mock.calls) {
      expect(init?.method).toBe("POST");
      expect(init?.redirect).toBe("manual");
      expect(init?.signal).toBeInstanceOf(AbortSignal);
      expect(init?.body).toBe(
        JSON.stringify({ email, password, returnSecureToken: true }),
      );
    }
  });

  it.each([
    { status: 503, body: exists },
    { status: 400, body: { error: { message: "EMAIL_EXISTS: detail" } } },
    { status: 400, body: { error: null } },
    { status: 302, body: {} },
  ])("stops at signup (case %#)", async ({ status, body }) => {
    const post = vi.fn<typeof fetch>();
    post.mockResolvedValueOnce(json(body, status));
    await expect(authenticate(post)).rejects.toMatchObject({
      message: `${label}signUp: HTTP ${status}`,
    });
    expect(post).toHaveBeenCalledTimes(1);
  });

  it("redacts transport errors without attempting sign-in", async () => {
    const post = vi.fn<typeof fetch>();
    post.mockRejectedValueOnce(new Error(password));
    await expect(authenticate(post)).rejects.toMatchObject({
      message: `${label}signUp: transport failed`,
    });
    expect(post).toHaveBeenCalledTimes(1);
  });

  it("rejects a malformed signup error without exposing it", async () => {
    const post = vi.fn<typeof fetch>();
    post.mockResolvedValueOnce(new Response(password, { status: 400 }));
    await expect(authenticate(post)).rejects.toMatchObject({
      message: `${label}signUp: HTTP 400: invalid response`,
    });
    expect(post).toHaveBeenCalledTimes(1);
  });

  it("rejects a non-object response from sign-in", async () => {
    const post = vi.fn<typeof fetch>();
    post.mockResolvedValueOnce(json(exists, 400));
    post.mockResolvedValueOnce(json([account]));
    await expect(authenticate(post)).rejects.toMatchObject({
      message: `${label}signInWithPassword: HTTP 200: invalid response`,
    });
    expect(post).toHaveBeenCalledTimes(2);
  });

  it.each([
    { status: 400, body: exists },
    { status: 403, body: { error: password } },
    { status: 307, body: {} },
  ])("stops after one sign-in on HTTP $status", async ({ status, body }) => {
    const post = vi.fn<typeof fetch>();
    post.mockResolvedValueOnce(json(exists, 400));
    post.mockResolvedValueOnce(json(body, status));
    await expect(authenticate(post)).rejects.toMatchObject({
      message: `${label}signInWithPassword: HTTP ${status}`,
    });
    expect(post).toHaveBeenCalledTimes(2);
  });

  it.each([
    { ...account, localId: "bad/path" },
    { ...account, localId: "" },
    { ...account, localId: "x".repeat(129) },
    { ...account, email: "other@example.test" },
    { email },
  ])("rejects an unusable signup account (case %#)", async (body) => {
    const post = vi.fn<typeof fetch>().mockResolvedValueOnce(json(body));
    await expect(authenticate(post)).rejects.toMatchObject({
      message: `${label}signUp: HTTP 200: invalid account`,
    });
    expect(post).toHaveBeenCalledTimes(1);
  });

  it("also checks the identity returned by sign-in", async () => {
    const post = vi.fn<typeof fetch>();
    post.mockResolvedValueOnce(json(exists, 400));
    const other = { ...account, email: "other@example.test" };
    post.mockResolvedValueOnce(json(other));
    await expect(authenticate(post)).rejects.toMatchObject({
      message: `${label}signInWithPassword: HTTP 200: invalid account`,
    });
    expect(post).toHaveBeenCalledTimes(2);
  });
});
