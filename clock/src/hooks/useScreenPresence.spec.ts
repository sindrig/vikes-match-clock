import type { Mock } from "vitest";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { renderHook } from "@testing-library/react";
import useScreenPresence, {
  ScreenPresenceDiagnostics,
} from "./useScreenPresence";

const disconnectHandler = vi.hoisted(() => ({ remove: vi.fn() }));

vi.mock("firebase/database", () => ({
  getDatabase: vi.fn(() => ({})),
  ref: vi.fn((_db: unknown, path: string) => ({ path })),
  push: vi.fn(),
  set: vi.fn(),
  update: vi.fn(),
  onDisconnect: vi.fn(() => disconnectHandler),
  onValue: vi.fn(),
  serverTimestamp: vi.fn(() => 1_700_000_000_000),
  off: vi.fn(),
}));

import {
  ref,
  push,
  set,
  update,
  onDisconnect,
  onValue,
  serverTimestamp,
} from "firebase/database";

const mockedOnValue = onValue as unknown as Mock;
const mockedPush = push as unknown as Mock;
const mockedSet = set as unknown as Mock;
const mockedUpdate = update as unknown as Mock;
const mockedOnDisconnect = onDisconnect as unknown as Mock;

// Captures the `.info/connected` callback so tests can simulate connect and
// disconnect transitions.
type ConnectedCallback = (snap: { val: () => unknown }) => void;
let connectedCallback: ConnectedCallback | null = null;

const emitConnected = () => {
  connectedCallback?.({ val: () => true });
};
function deferred() {
  let resolve!: () => void;
  const promise = new Promise<void>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

const settleWrites = async () => {
  await Promise.resolve();
  await Promise.resolve();
};
const connect = async () => {
  emitConnected();
  await settleWrites();
};
const disconnect = () => {
  connectedCallback?.({ val: () => false });
};

const diagnostics = (
  error: string | null,
  label = "Skjár ABCD",
  resolution = "1920x1080",
): ScreenPresenceDiagnostics => ({ error, label, resolution });

describe("useScreenPresence", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
    connectedCallback = null;
    let nextConnection = 0;
    mockedPush.mockImplementation((parent: { path: string }) => ({
      path: `${parent.path}/conn-${++nextConnection}`,
      key: `conn-${nextConnection}`,
    }));
    disconnectHandler.remove.mockReset().mockResolvedValue(undefined);
    mockedSet.mockReset().mockResolvedValue(undefined);
    mockedUpdate.mockReset().mockResolvedValue(undefined);
    mockedOnValue.mockImplementation(
      (_infoRef: unknown, callback: ConnectedCallback) => {
        connectedCallback = callback;
        return () => undefined;
      },
    );
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("does nothing without a listenPrefix", () => {
    renderHook(() => useScreenPresence("", "perimeter"));
    expect(mockedOnValue).not.toHaveBeenCalled();
  });

  it("writes presence with an immediate heartbeat, display kind and diagnostics", async () => {
    renderHook(() =>
      useScreenPresence("vikuti", "perimeter", diagnostics(null)),
    );

    await connect();

    expect(mockedPush).toHaveBeenCalledTimes(1);
    expect(mockedOnDisconnect).toHaveBeenCalledWith(
      expect.objectContaining({ key: "conn-1" }),
    );
    expect(disconnectHandler.remove).toHaveBeenCalled();
    expect(mockedSet).toHaveBeenCalledWith(expect.anything(), {
      connectedAt: 1_700_000_000_000,
      lastHeartbeat: 1_700_000_000_000,
      displayKind: "perimeter",
      label: "Skjár ABCD",
      resolution: "1920x1080",
    });
  });

  it("omits empty label and resolution and includes the error with errorAt", async () => {
    renderHook(() =>
      useScreenPresence(
        "vikuti",
        "perimeter",
        diagnostics("Deck failed", "", ""),
      ),
    );

    await connect();

    expect(mockedSet).toHaveBeenCalledWith(expect.anything(), {
      connectedAt: 1_700_000_000_000,
      lastHeartbeat: 1_700_000_000_000,
      displayKind: "perimeter",
      error: "Deck failed",
      errorAt: 1_700_000_000_000,
    });
  });

  it("truncates over-long error messages", async () => {
    renderHook(() =>
      useScreenPresence("vikuti", "perimeter", diagnostics("x".repeat(400))),
    );

    await connect();

    expect(mockedSet).toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({ error: "x".repeat(300) }),
    );
  });

  it("merges an error into the live record when the error changes", async () => {
    const { rerender } = renderHook(
      ({ error }: { error: string | null }) =>
        useScreenPresence("vikuti", "perimeter", diagnostics(error)),
      { initialProps: { error: null as string | null } },
    );

    await connect();
    mockedUpdate.mockClear();

    rerender({ error: "Media missing" });

    expect(mockedUpdate).toHaveBeenCalledWith(expect.anything(), {
      error: "Media missing",
      errorAt: 1_700_000_000_000,
    });
  });

  it("clears the error fields when the error resolves to null", async () => {
    const { rerender } = renderHook(
      ({ error }: { error: string | null }) =>
        useScreenPresence("vikuti", "perimeter", diagnostics(error)),
      { initialProps: { error: "Media missing" as string | null } },
    );

    await connect();
    mockedUpdate.mockClear();

    rerender({ error: null });

    expect(mockedUpdate).toHaveBeenCalledWith(expect.anything(), {
      error: null,
      errorAt: null,
    });
  });

  it("does not write an error change while offline, and includes it on reconnect", async () => {
    const { rerender } = renderHook(
      ({ error }: { error: string | null }) =>
        useScreenPresence("vikuti", "perimeter", diagnostics(error)),
      { initialProps: { error: null as string | null } },
    );

    await connect();
    disconnect();
    mockedUpdate.mockClear();
    mockedSet.mockClear();

    rerender({ error: "Media missing" });
    expect(mockedUpdate).not.toHaveBeenCalled();

    await connect();

    // Reconnect creates a fresh presence record carrying the current error.
    expect(mockedPush).toHaveBeenCalledTimes(2);
    expect(mockedSet).toHaveBeenCalledWith(expect.anything(), {
      connectedAt: 1_700_000_000_000,
      lastHeartbeat: 1_700_000_000_000,
      displayKind: "perimeter",
      label: "Skjár ABCD",
      resolution: "1920x1080",
      error: "Media missing",
      errorAt: 1_700_000_000_000,
    });
  });

  it("refreshes lastHeartbeat once per minute while connected", async () => {
    renderHook(() =>
      useScreenPresence("vikuti", "perimeter", diagnostics(null)),
    );

    await connect();
    mockedUpdate.mockClear();

    vi.advanceTimersByTime(59_999);
    expect(mockedUpdate).not.toHaveBeenCalled();

    vi.advanceTimersByTime(1);
    expect(mockedUpdate).toHaveBeenCalledWith(expect.anything(), {
      lastHeartbeat: 1_700_000_000_000,
    });
  });

  it("stops the heartbeat and removes the record on unmount", async () => {
    const { unmount } = renderHook(() =>
      useScreenPresence("vikuti", "perimeter", diagnostics(null)),
    );

    await connect();
    unmount();

    expect(mockedSet).toHaveBeenLastCalledWith(expect.anything(), null);

    mockedUpdate.mockClear();
    vi.advanceTimersByTime(120_000);
    expect(mockedUpdate).not.toHaveBeenCalled();
  });

  it("stops the heartbeat when the connection drops and resumes on reconnect", async () => {
    renderHook(() =>
      useScreenPresence("vikuti", "perimeter", diagnostics(null)),
    );

    await connect();
    disconnect();
    mockedUpdate.mockClear();

    vi.advanceTimersByTime(120_000);
    expect(mockedUpdate).not.toHaveBeenCalled();

    await connect();
    vi.advanceTimersByTime(60_000);
    expect(mockedUpdate).toHaveBeenCalledWith(expect.anything(), {
      lastHeartbeat: 1_700_000_000_000,
    });
  });

  it("uses the scoreboard display kind by default", async () => {
    renderHook(() => useScreenPresence("vikinni"));

    await connect();

    expect(mockedSet).toHaveBeenCalledWith(expect.anything(), {
      connectedAt: 1_700_000_000_000,
      lastHeartbeat: 1_700_000_000_000,
      displayKind: "scoreboard",
    });
    expect(ref).toHaveBeenCalledWith(expect.anything(), "presence/vikinni");
    expect(serverTimestamp).toHaveBeenCalled();
  });

  it("does not publish before disconnect cleanup is acknowledged", async () => {
    const registration = deferred();
    disconnectHandler.remove.mockReturnValueOnce(registration.promise);
    renderHook(() => useScreenPresence("vikuti", "perimeter"));

    emitConnected();
    emitConnected();
    expect(disconnectHandler.remove).toHaveBeenCalledTimes(1);
    expect(mockedSet).not.toHaveBeenCalled();

    registration.resolve();
    await settleWrites();
    expect(mockedSet).toHaveBeenCalledTimes(1);
  });

  it("never publishes a retired attempt even if its registration completes later", async () => {
    const registration = deferred();
    disconnectHandler.remove.mockReturnValueOnce(registration.promise);
    const { rerender } = renderHook(
      ({ prefix }) => useScreenPresence(prefix, "perimeter"),
      { initialProps: { prefix: "vikuti" } },
    );
    emitConnected();
    rerender({ prefix: "virkid" });
    await connect();

    registration.resolve();
    await settleWrites();
    expect(mockedSet).toHaveBeenCalledTimes(1);
    expect(mockedSet).toHaveBeenCalledWith(
      expect.objectContaining({ path: "presence/virkid/conn-2" }),
      expect.objectContaining({ displayKind: "perimeter" }),
    );
  });

  it("queues deletion of the exact old key with an unacknowledged write before publishing the new key", async () => {
    const firstWrite = deferred();
    mockedSet.mockReturnValueOnce(firstWrite.promise);
    renderHook(() =>
      useScreenPresence("vikuti", "perimeter", diagnostics(null)),
    );

    await connect();
    disconnect();
    await connect();
    firstWrite.resolve();
    await settleWrites();

    expect(mockedSet.mock.calls).toEqual([
      [expect.objectContaining({ key: "conn-1" }), expect.any(Object)],
      [expect.objectContaining({ key: "conn-1" }), null],
      [expect.objectContaining({ key: "conn-2" }), expect.any(Object)],
    ]);
    vi.advanceTimersByTime(60_000);
    expect(mockedUpdate.mock.calls).toEqual([
      [
        expect.objectContaining({ key: "conn-2" }),
        { lastHeartbeat: 1_700_000_000_000 },
      ],
    ]);
  });

  it("publishes the latest error after the initial write is acknowledged", async () => {
    const firstWrite = deferred();
    mockedSet.mockReturnValueOnce(firstWrite.promise);
    const { rerender } = renderHook(
      ({ error }) =>
        useScreenPresence("vikuti", "perimeter", diagnostics(error)),
      { initialProps: { error: "Cold start failed" as string | null } },
    );
    await connect();
    rerender({ error: null });
    expect(mockedUpdate).not.toHaveBeenCalled();

    firstWrite.resolve();
    await settleWrites();
    expect(mockedUpdate).toHaveBeenCalledWith(
      expect.objectContaining({ key: "conn-1" }),
      { error: null, errorAt: null },
    );
  });

  it("re-registers after a rejected registration or heartbeat without a transport drop", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    try {
      disconnectHandler.remove.mockRejectedValueOnce(
        new Error("registration denied"),
      );
      mockedUpdate.mockRejectedValueOnce(new Error("missing presence record"));
      renderHook(() => useScreenPresence("vikuti", "perimeter"));

      await connect();
      expect(mockedSet).not.toHaveBeenCalled();
      await vi.advanceTimersByTimeAsync(60_000);
      expect(mockedSet).toHaveBeenLastCalledWith(
        expect.objectContaining({ key: "conn-2" }),
        expect.any(Object),
      );
      await vi.advanceTimersByTimeAsync(60_000);
      expect(mockedSet).toHaveBeenLastCalledWith(
        expect.objectContaining({ key: "conn-2" }),
        null,
      );
      await vi.advanceTimersByTimeAsync(60_000);
      expect(mockedSet).toHaveBeenLastCalledWith(
        expect.objectContaining({ key: "conn-3" }),
        expect.any(Object),
      );
    } finally {
      warn.mockRestore();
    }
  });
});
