export const SCREEN_HEARTBEAT_INTERVAL_MS = 60_000;
export const SCREEN_HEARTBEAT_STALE_MS = 3 * SCREEN_HEARTBEAT_INTERVAL_MS;

export interface ScreenReportEntry {
  connectionId: string;
  displayKind: string;
  label: string;
  resolution: string;
  error: string;
  errorAt: number;
  connectedAt: number;
  lastHeartbeat: number;
}

export function lastScreenReportAt(report: ScreenReportEntry): number {
  return report.lastHeartbeat || report.connectedAt;
}

export function partitionScreenReports(
  reports: ScreenReportEntry[],
  now: number,
) {
  const responding: ScreenReportEntry[] = [];
  const stale: ScreenReportEntry[] = [];
  for (const report of reports) {
    const lastSeen = lastScreenReportAt(report);
    const expired = now > 0 && now - lastSeen > SCREEN_HEARTBEAT_STALE_MS;
    (expired ? stale : responding).push(report);
  }
  return { responding, stale };
}
