import { Badge } from "rsuite";
import { usePerimeter } from "../contexts/FirebaseStateContext";
import { useLocalState } from "../contexts/LocalStateContext";
import useScreenReportActivity from "../hooks/useScreenReportActivity";
import {
  lastScreenReportAt,
  type ScreenReportEntry,
} from "../lib/screenPresence";

const formatClock = (at: number): string =>
  at > 0
    ? new Date(at).toLocaleTimeString("is-IS", {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      })
    : "";

type ReportStatus = "error" | "stale" | "ok";

const STATUS_LABELS: Record<ReportStatus, string> = {
  error: "Villa",
  stale: "Ósvöruð",
  ok: "Í lagi",
};

const formatLastSeen = (at: number) =>
  new Date(at).toLocaleString("is-IS", {
    dateStyle: "medium",
    timeStyle: "medium",
  });

function ReportRow({
  report,
  stale = false,
}: {
  report: ScreenReportEntry;
  stale?: boolean;
}) {
  const status: ReportStatus = stale ? "stale" : report.error ? "error" : "ok";
  return (
    <div className={`perimeter-display-report status-${status}`}>
      <div className="perimeter-display-report-header">
        <span className="perimeter-display-report-name">
          {report.label || "Jaðarskjár"}
        </span>
        {report.resolution && (
          <span className="perimeter-display-report-resolution">
            {report.resolution}
          </span>
        )}
        <Badge
          content={STATUS_LABELS[status]}
          className={`perimeter-display-report-badge status-${status}`}
        />
      </div>
      {stale && (
        <div className="perimeter-display-report-time">
          Síðasta merki: {formatLastSeen(lastScreenReportAt(report))}
        </div>
      )}
      {report.error && (
        <div
          className={
            stale
              ? "perimeter-display-report-time"
              : "perimeter-display-report-error"
          }
        >
          {stale && "Síðast tilkynnt villa: "}
          {report.error}
          {report.errorAt > 0 && (
            <span className="perimeter-display-report-time">
              {stale
                ? ` (${formatLastSeen(report.errorAt)})`
                : ` kl. ${formatClock(report.errorAt)}`}
            </span>
          )}
        </div>
      )}
    </div>
  );
}

export default function PerimeterDisplayReports() {
  const { getServerTime } = usePerimeter();
  const { listenPrefix } = useLocalState();
  const { responding, stale } = useScreenReportActivity(
    listenPrefix,
    getServerTime,
  );
  const perimeterScreens = responding.filter(
    (report) => report.displayKind === "perimeter",
  );
  const stalePerimeterScreens = stale
    .filter((report) => report.displayKind === "perimeter")
    .sort((a, b) => lastScreenReportAt(b) - lastScreenReportAt(a));

  return (
    <section className="perimeter-display-reports" aria-label="Skjáarvillur">
      <div className="perimeter-display-reports-header">
        <span className="perimeter-display-reports-title">
          Skjáarvillur (jaðarskjáir)
        </span>
        <span className="perimeter-display-reports-count">
          {perimeterScreens.length}{" "}
          {perimeterScreens.length === 1 ? "tengdur" : "tengdir"}
        </span>
      </div>
      {perimeterScreens.length === 0 ? (
        <div className="perimeter-display-reports-empty">
          Enginn jaðarskjár svarar. Athugaðu hvort kveikt sé á tölvunni sem
          birtir jaðarskjáinn og hvort hún sé tengd netinu.
          {stalePerimeterScreens[0] && (
            <div>
              Síðasta merki:{" "}
              {formatLastSeen(lastScreenReportAt(stalePerimeterScreens[0]))}
            </div>
          )}
        </div>
      ) : (
        perimeterScreens.map((report) => (
          <ReportRow key={report.connectionId} report={report} />
        ))
      )}
      {stalePerimeterScreens.length > 0 && (
        <details className="perimeter-display-reports-stale">
          <summary>Ósvöruð ({stalePerimeterScreens.length})</summary>
          {stalePerimeterScreens.map((report) => (
            <ReportRow key={report.connectionId} report={report} stale />
          ))}
        </details>
      )}
    </section>
  );
}
