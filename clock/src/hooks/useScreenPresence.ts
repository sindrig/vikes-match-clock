import { useEffect, useRef } from "react";
import {
  onDisconnect,
  onValue,
  push,
  ref,
  serverTimestamp,
  set,
  update,
  type DatabaseReference,
} from "firebase/database";
import { database } from "../firebase";
import { SCREEN_HEARTBEAT_INTERVAL_MS } from "../lib/screenPresence";

const ERROR_MESSAGE_LIMIT = 300;

/**
 * Diagnostics the screen reports alongside its presence record: the label the
 * admin sees, the physical resolution, and the current renderer error
 * (null = healthy). Identity is written on connect; error changes are merged
 * into that connection's record.
 */
export interface ScreenPresenceDiagnostics {
  error: string | null;
  label: string;
  resolution: string;
}

interface ConnectionAttempt {
  target: DatabaseReference;
  submitted: boolean;
  busy: boolean;
  heartbeatDue: boolean;
  error: string | null;
}

/**
 * Reports this screen's presence to Firebase at `presence/{listenPrefix}/{connectionId}`.
 *
 * Each transport connection owns a new key. Never let a retired attempt
 * publish to it, and queue deletion of any previously submitted write.
 */
export default function useScreenPresence(
  listenPrefix: string,
  displayKind: "scoreboard" | "perimeter" = "scoreboard",
  diagnostics?: ScreenPresenceDiagnostics,
): void {
  const diagnosticsRef = useRef(diagnostics);
  const flushRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    diagnosticsRef.current = diagnostics;
    flushRef.current?.();
  }, [diagnostics]);

  useEffect(() => {
    if (!listenPrefix) return;

    const currentError = () =>
      diagnosticsRef.current?.error?.slice(0, ERROR_MESSAGE_LIMIT) || null;
    const presence = ref(database, `presence/${listenPrefix}`);
    let current: ConnectionAttempt | undefined;
    let stopped = false;
    let timer: ReturnType<typeof setInterval> | undefined;

    const retire = () => {
      const retired = current;
      current = undefined;
      if (retired?.submitted) {
        // RTDB resends unacknowledged sets and updates in order on reconnect.
        // Queue this exact-key deletion even while offline: it follows any
        // replay of the retired row, which the old onDisconnect can't remove
        // a second time. Other live tabs/installations have distinct keys.
        void set(retired.target, null).catch((error: unknown) => {
          console.warn("Could not remove retired screen presence", error);
        });
      }
    };

    const failed = (attempt: ConnectionAttempt, error: unknown) => {
      if (current !== attempt) return;
      console.warn("Could not report screen presence", error);
      retire();
      // The heartbeat timer retries registration with a new key. In
      // particular, a pulse can't patch a row deleted while we were asleep.
    };

    const flush = async (attempt: ConnectionAttempt) => {
      if (current !== attempt || attempt.busy) return;
      const error = currentError();
      const errorChanged = error !== attempt.error;
      if (!attempt.heartbeatDue && !errorChanged) return;

      const patch = {
        ...(attempt.heartbeatDue && { lastHeartbeat: serverTimestamp() }),
        ...(errorChanged && {
          error,
          errorAt: error ? serverTimestamp() : null,
        }),
      };
      attempt.heartbeatDue = false;
      attempt.busy = true;
      try {
        await update(attempt.target, patch);
        attempt.error = error;
        attempt.busy = false;
        // Coalesce changes (including a heartbeat) while the write was pending.
        void flush(attempt);
      } catch (error) {
        failed(attempt, error);
      }
    };

    const register = async () => {
      const attempt: ConnectionAttempt = {
        target: push(presence),
        submitted: false,
        busy: true,
        heartbeatDue: false,
        error: null,
      };
      current = attempt;
      try {
        await onDisconnect(attempt.target).remove();
        if (current !== attempt) return;

        const { label, resolution } = diagnosticsRef.current ?? {};
        attempt.error = currentError();
        attempt.submitted = true;
        await set(attempt.target, {
          connectedAt: serverTimestamp(),
          lastHeartbeat: serverTimestamp(),
          displayKind,
          ...(label && { label }),
          ...(resolution && { resolution }),
          ...(attempt.error && {
            error: attempt.error,
            errorAt: serverTimestamp(),
          }),
        });
        attempt.busy = false;
        void flush(attempt);
      } catch (error) {
        failed(attempt, error);
      }
    };

    flushRef.current = () => {
      if (current) void flush(current);
    };

    const disconnect = () => {
      clearInterval(timer);
      timer = undefined;
      retire();
    };
    const unsubscribe = onValue(ref(database, ".info/connected"), (snap) => {
      if (stopped) return;
      if (snap.val() !== true) {
        disconnect();
      } else if (timer === undefined) {
        timer = setInterval(() => {
          if (!current) {
            void register();
          } else {
            current.heartbeatDue = true;
            void flush(current);
          }
        }, SCREEN_HEARTBEAT_INTERVAL_MS);
        void register();
      }
    });

    return () => {
      stopped = true;
      unsubscribe();
      flushRef.current = null;
      disconnect();
    };
  }, [listenPrefix, displayKind]);
}
