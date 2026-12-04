import { usePerimeter } from "../contexts/FirebaseStateContext";
import useScreenReportActivity from "./useScreenReportActivity";

/**
 * Counts responding scoreboard and perimeter sessions for this venue.
 */
export default function useConnectedScreens(listenPrefix: string): number {
  const { getServerTime } = usePerimeter();
  return useScreenReportActivity(listenPrefix, getServerTime).responding.length;
}
