import { useEffect, useState } from "react";
import { partitionScreenReports } from "../lib/screenPresence";
import useScreenReports from "./useScreenReports";

const REFRESH_INTERVAL_MS = 30_000;

export default function useScreenReportActivity(
  listenPrefix: string,
  getServerTime: () => number,
) {
  const reports = useScreenReports(listenPrefix);
  const [now, setNow] = useState(getServerTime);
  const hasReports = reports.length > 0;

  // Expiry must work even when all writers have gone silent and there are no
  // further Firebase snapshots. Both operator views use the same time basis.
  useEffect(() => {
    if (!hasReports) return;
    const tick = () => setNow(getServerTime());
    tick();
    const interval = setInterval(tick, REFRESH_INTERVAL_MS);
    return () => clearInterval(interval);
  }, [hasReports, getServerTime]);

  return partitionScreenReports(reports, now);
}
