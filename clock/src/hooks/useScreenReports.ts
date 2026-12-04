import { useEffect, useMemo, useState } from "react";
import { ref, onValue } from "firebase/database";
import { database } from "../firebase";
import type { ScreenReportEntry } from "../lib/screenPresence";

const EMPTY_REPORTS: ScreenReportEntry[] = [];

const asString = (value: unknown): string =>
  typeof value === "string" ? value : "";

const asTimestamp = (value: unknown): number =>
  typeof value === "number" && Number.isFinite(value) && value > 0 ? value : 0;

export const parseScreenReportEntry = (
  connectionId: string,
  raw: unknown,
): ScreenReportEntry | null => {
  if (!raw || typeof raw !== "object") return null;
  const record = raw as Record<string, unknown>;
  const connectedAt = asTimestamp(record.connectedAt);
  if (!connectedAt) return null;
  return {
    connectionId,
    displayKind: asString(record.displayKind) || "scoreboard",
    label: asString(record.label),
    resolution: asString(record.resolution),
    error: asString(record.error),
    errorAt: asTimestamp(record.errorAt),
    connectedAt,
    lastHeartbeat: asTimestamp(record.lastHeartbeat),
  };
};

/**
 * Reads validated presence records in label order. A stored record alone is
 * not evidence that a screen is still responding.
 */
export default function useScreenReports(
  listenPrefix: string,
): ScreenReportEntry[] {
  const scope = useMemo(() => ({ listenPrefix }), [listenPrefix]);
  const [result, setResult] = useState<{
    scope: typeof scope;
    entries: ScreenReportEntry[];
  }>();

  useEffect(() => {
    if (!scope.listenPrefix) return;

    let receiving = true;
    const reportsRef = ref(database, `presence/${scope.listenPrefix}`);
    const unsubscribe = onValue(reportsRef, (snapshot) => {
      if (!receiving) return;
      const raw: unknown = snapshot.val();
      const list: ScreenReportEntry[] = [];
      if (raw && typeof raw === "object") {
        for (const [connectionId, value] of Object.entries(
          raw as Record<string, unknown>,
        )) {
          const entry = parseScreenReportEntry(connectionId, value);
          if (entry) list.push(entry);
        }
      }
      list.sort((a, b) =>
        (a.label || a.connectionId).localeCompare(b.label || b.connectionId),
      );
      setResult({ scope, entries: list });
    });

    return () => {
      receiving = false;
      unsubscribe();
    };
  }, [scope]);

  return result?.scope === scope ? result.entries : EMPTY_REPORTS;
}
